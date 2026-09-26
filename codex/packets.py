"""Packet knowledge per client: grade the 1087 table, list the 1315 packets, decode captures."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from .db import HUB, source
from .importers import NODE

norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())


def grade_1087(con, log=print):
    """ClientProtocol_1087 rows get a status from the evidence we have:
       client-registered  the client's own registrar knows the name (normalised like protocol1087.js)
       layout-verified    audit.py ran the bytes through the client's decoder and every byte was read
       captured           a real session carried it and the codex decoder read it without leftovers
    """
    registered = {norm(r['name']) for r in con.execute("SELECT name FROM opcode_map WHERE client='kotk1087'")}
    audit = {}
    path = HUB / 'launcher' / 'debugger' / 're' / 'audit_results.json'
    if path.is_file():
        for name, runs in json.loads(path.read_text()).items():
            statuses = {r.get('status') for r in (runs if isinstance(runs, list) else [runs]) if isinstance(r, dict)}
            audit[name] = 'ok' if statuses == {'ok'} else ','.join(sorted(s for s in statuses if s))
    captured = {r['name']: r['status'] for r in con.execute(
        "SELECT decoded_as AS name, MIN(status) AS status FROM captures WHERE client='kotk1087' GROUP BY decoded_as")}
    counts = {}
    for r in con.execute("SELECT id, name, status, notes FROM packets WHERE protocol='ClientProtocol_1087'").fetchall():
        if r['status'] == 'dropped':
            continue
        status = 'reference'
        notes = [r['notes']] if r['notes'] else []
        if norm(r['name']) in registered or norm(r['name'].split('.')[0]) in registered:
            status = 'client-registered'
        if audit.get(r['name']) == 'ok':
            status = 'layout-verified'
        elif r['name'] in audit:
            notes.append(f"audit: {audit[r['name']]}")
        if captured.get(r['name']) == 'ok' and status != 'layout-verified':
            status = 'captured'
        con.execute('UPDATE packets SET status=?, notes=? WHERE id=?', (status, '; '.join(notes) or None, r['id']))
        counts[status] = counts.get(status, 0) + 1
    log(f'1087 packets graded: {counts}')


def import_1315(con, log=print):
    """ClientProtocol_1315: the names and wire bytes the Steam client registers (no h1emu table
    exists for it). Layouts are hand-written in z1br_new/server/*1315.cjs."""
    sid = source(con, 'client-registry', 'ClientProtocol_1315 packets', HUB / 'z1br_new/server/packet-registry1315.json',
                 'steam1315')
    con.execute("DELETE FROM packets WHERE protocol='ClientProtocol_1315'")
    writers = {}
    for p in (HUB / 'z1br_new' / 'server').glob('*1315.cjs'):
        text = p.read_text(encoding='utf-8', errors='replace')
        # packets are built by wire bytes: new Writer(0x9b).uint8(0x24) -> '9b24', new Writer(0x63) -> '63'
        for m in re.finditer(r'new Writer\((0x[0-9a-fA-F]+|\d+)\)(?:\.uint8\((0x[0-9a-fA-F]+|\d+)\))?', text):
            wire = '%02x' % int(m.group(1), 0) + ('%02x' % int(m.group(2), 0) if m.group(2) else '')
            writers.setdefault(wire, set()).add(p.name)
    n = 0
    for r in con.execute("SELECT name, family, client_id, wire_hex FROM opcode_map WHERE client='steam1315'").fetchall():
        files = writers.get(r['wire_hex'].lower())
        con.execute('INSERT OR REPLACE INTO packets(protocol,client,name,family,opcode,opcode_hex,schema,field_count,status,'
                    'source_id,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    ('ClientProtocol_1315', 'steam1315', r['name'], r['name'].split('.')[0], int(r['wire_hex'], 16),
                     '0x' + r['wire_hex'], None, 0, 'hand-written' if files else 'client-registered', sid,
                     f"written by {', '.join(sorted(files))}" if files else None))
        n += 1
    log(f'1315 packets: {n}')


def decode_many(requests):
    """[{client, hex}] -> decoded dicts, through one Node process."""
    if not requests:
        return []
    proc = subprocess.run([NODE, str(HUB / 'codex' / 'decode_packet.cjs'), '--stdin'],
                          input='\n'.join(json.dumps({'id': i, **r}) for i, r in enumerate(requests)),
                          capture_output=True, text=True, cwd=str(HUB))
    out = {}
    for line in proc.stdout.splitlines():
        try:
            d = json.loads(line)
            out[d.get('id')] = d
        except ValueError:
            pass
    return [out.get(i, {'error': proc.stderr[-300:] or 'no answer'}) for i in range(len(requests))]


def import_captures(con, log=print):
    logs = Path(os.environ.get('LOCALAPPDATA', '')) / 'z1br-launcher' / 'logs'
    con.execute("DELETE FROM captures WHERE client='kotk1087'")
    rows = []
    for f in sorted(logs.glob('*-packets.json')):
        try:
            data = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        for name, hexes in data.items():
            for h in hexes:
                rows.append((f.name, name, h))
    results = decode_many([{'client': 'kotk1087', 'hex': h} for _, _, h in rows])
    counts = {}
    for (session, name, h), d in zip(rows, results):
        if name.startswith('raw '):
            status = 'raw'
        elif 'parser is not a function' in str(d.get('error')):
            status = 'no-parser'          # h1emu wrote this field pack-only (server to client)
        elif d.get('error'):
            status = 'error'
        elif d.get('leftover'):
            status = 'leftover'
        else:
            status = 'ok'
        counts[status] = counts.get(status, 0) + 1
        con.execute('INSERT INTO captures(client,session,name,hex,decoded_as,consumed,length,leftover,status,data) '
                    'VALUES (?,?,?,?,?,?,?,?,?,?)',
                    ('kotk1087', session, name, h, d.get('name'), d.get('consumed'), d.get('length'), d.get('leftover'),
                     status, json.dumps(d.get('data') if 'data' in d else {'error': d.get('error')})[:200000]))
    log(f'captures: {len(rows)} packets decoded {counts}')
