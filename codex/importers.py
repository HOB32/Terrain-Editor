"""Importers: each fills part of the codex from one kind of source."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from .db import HUB, source

sys.path.insert(0, str(HUB))

NODE = r'C:\Program Files\nodejs\node.exe'
MAX_TABLE_BYTES = 8 * 1024 * 1024      # larger text tables are indexed by name only


# ------------------------------------------------------------------ packets (h1emu)
def flatten(fields, prefix='', out=None):
    out = [] if out is None else out
    if not isinstance(fields, list):
        return out
    for i, f in enumerate(fields):
        if not isinstance(f, dict):
            continue
        name = str(f.get('name', f'#{i}'))
        path = f'{prefix}{name}'
        out.append((path, len(out), name, str(f.get('type', '')), json.dumps(f.get('defaultValue'))[:200]))
        if isinstance(f.get('fields'), list):
            flatten(f['fields'], path + ('[].' if f.get('type') == 'array' else '.'), out)
        if isinstance(f.get('variableTypes'), dict):
            for k, v in f['variableTypes'].items():
                flatten(v, f'{path}<{k}>.', out)
    return out


def import_h1emu_packets(con, log=print):
    dump = subprocess.run([NODE, str(HUB / 'codex' / 'dump_h1emu.cjs')], capture_output=True, text=True, cwd=str(HUB))
    if dump.returncode:
        raise RuntimeError(dump.stderr[-2000:])
    packets = json.loads(dump.stdout)
    sid = source(con, 'h1emu-packets', 'h1z1-server packet tables', HUB / 'launcher/server/node_modules/h1z1-server',
                 notes='h1emu (h1z1-server 0.49.1) packet definitions: the emulator reference')
    client_of = {'ClientProtocol_1080': 'js1080', 'ClientProtocol_860': 'h1z1_860', 'LoginUdp_11': None,
                 'LoginUdp_9': 'h1z1_860', 'Gateway': None, 'ClientProtocol_1087': 'kotk1087'}
    n = 0
    for p in packets:
        schema = p.get('schema')
        fields = schema if isinstance(schema, list) else (schema or {}).get('fields') if isinstance(schema, dict) else None
        con.execute('INSERT OR REPLACE INTO packets(protocol,client,name,family,opcode,opcode_hex,schema,field_count,'
                    'status,source_id,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    (p['protocol'], client_of.get(p['protocol']), p['name'], p['name'].split('.')[0], p['opcode'],
                     f"0x{p['opcode']:x}" if p['opcode'] >= 0 else None, json.dumps(schema), len(flatten(fields or [])),
                     'dropped' if p.get('dropped') else 'reference', sid,
                     '; '.join(filter(None, ['custom pack function (hand-written bytes)' if p.get('hasFn') else None,
                                             f"1080 opcode 0x{p['moved']:x}, remapped to the client's own id" if p.get('moved') else None,
                                             'dropped: the 1087 client registers no such packet' if p.get('dropped') else None])) or None))
        pid = con.execute('SELECT id FROM packets WHERE protocol=? AND name=?', (p['protocol'], p['name'])).fetchone()[0]
        con.execute('DELETE FROM packet_fields WHERE packet_id=?', (pid,))
        con.executemany('INSERT OR IGNORE INTO packet_fields VALUES (?,?,?,?,?,?)',
                        [(pid, *row) for row in flatten(fields or [])])
        n += 1
    log(f'h1emu packets: {n}')
    return n


# ------------------------------------------------------------------ client packs
def open_client(client):
    """The pack reader for a client: (packs, label)."""
    import steam_paths
    if client == 'kotk1087':
        from asset_studio.packs1 import Packs1
        root = steam_paths.find_assets(steam_paths.KOTK_DEPOT)
        return (Packs1(Path(root)) if root else None), root
    if client == 'steam1315':
        from asset_studio.packs import Packs
        root = steam_paths.find_assets()
        return (Packs(Path(root)) if root else None), root
    raise ValueError(client)


def _names(packs):
    """{name: (pack, size)} for every asset a reader knows by name. A .pack stores names;
    a .pack2 stores hashes plus a {NAMELIST} asset per archive, read here."""
    out = {}
    if getattr(packs, 'format', '') == 'pack2':
        import pack2tool
        for archive in packs.archives:
            info = pack2tool.read_archive(str(archive))
            with open(archive, 'rb') as f:
                try:
                    listed = pack2tool.load_names(f, info['entries'])
                except Exception:
                    listed = []
            by_hash = {e['hash']: e for e in info['entries']}
            for name in listed:
                e = by_hash.get(pack2tool.name_hash(name))
                if e is not None and name not in out:
                    out[name] = (archive.name, int(e['length']))
        return out
    for low, name in packs.names.items():
        row = packs.find(name)
        if row is not None and name not in out:
            out[name] = (Path(str(row.pack)).name, int(getattr(row, 'size', 0) or 0))
    return out


def import_assets(con, client, log=print):
    packs, root = open_client(client)
    if packs is None:
        log(f'{client}: client not found, skipped')
        return 0
    sid = source(con, 'client-assets', 'asset index', root, client)
    names = _names(packs)
    # the game's own packs only: our overlays (Assets_256+) are not game knowledge
    names = {n: v for n, v in names.items()
             if not (re.match(r'Assets_(\d+)\.pack$', v[0]) and int(re.match(r'Assets_(\d+)', v[0]).group(1)) >= 256)}
    con.execute('DELETE FROM assets WHERE client=?', (client,))
    con.executemany('INSERT OR REPLACE INTO assets VALUES (?,?,?,?,?)',
                    [(client, n, Path(n).suffix.lower().lstrip('.'), p, s) for n, (p, s) in names.items()])
    log(f'{client}: {len(names)} assets')
    return sid, packs, names


def parse_caret_table(text):
    lines = [l for l in text.replace('\r', '').split('\n') if l.strip()]
    if not lines:
        return [], []
    header_line = lines[0]
    if header_line.startswith('#'):
        cols = [c.lstrip('#*') for c in header_line.split('^')]
        body = [l for l in lines[1:] if not l.startswith('#')]
    else:
        return [], []
    while cols and cols[-1] == '':
        cols.pop()
    rows = []
    for l in body:
        vals = l.split('^')
        rows.append({c: vals[i] if i < len(vals) else '' for i, c in enumerate(cols)})
    return cols, rows


def parse_definitions_xml(text):
    rows = []
    for m in re.finditer(r'<EffectDefinition\b([^>]*?)(/?)>', text):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        rows.append(attrs)
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols, rows


def import_tables(con, client, packs, names, log=print):
    sid = source(con, 'game-table', 'client data tables', None, client)
    n_tables = n_rows = n_ids = 0
    for name, (pack, size) in sorted(names.items()):
        low = name.lower()
        kind = 'txt' if low.endswith('.txt') else 'xml' if low.endswith('definitions.xml') else None
        if not kind:
            continue
        try:
            raw = packs.read(name)
        except Exception:
            continue
        text = raw.decode('utf-8', 'replace') if kind == 'xml' else raw.decode('latin-1')
        cols, rows = parse_caret_table(text) if kind == 'txt' else parse_definitions_xml(text)
        if not cols:
            continue
        con.execute('INSERT OR REPLACE INTO game_tables(client,name,kind,pack,columns,row_count,bytes,source_id) '
                    'VALUES (?,?,?,?,?,?,?,?)', (client, name, kind, pack, json.dumps(cols), len(rows), len(raw), sid))
        tid = con.execute('SELECT id FROM game_tables WHERE client=? AND name=?', (client, name)).fetchone()[0]
        con.execute('DELETE FROM table_rows WHERE table_id=?', (tid,))
        n_tables += 1
        if len(raw) > MAX_TABLE_BYTES:
            continue
        key_col = 'id' if kind == 'xml' else cols[0]
        con.executemany('INSERT INTO table_rows VALUES (?,?,?,?)',
                        [(tid, i, r.get(key_col), json.dumps(r, ensure_ascii=False)) for i, r in enumerate(rows)])
        n_rows += len(rows)
        # ids: every table keyed by a numeric ID column, namespaced by the table
        ns = Path(name).stem
        name_col = next((c for c in ('name', 'NAME', 'MODEL_FILE_NAME', 'CODE_NAME', 'DESCRIPTION', 'FILE_NAME',
                                     'IMAGE_NAME', 'definitionName') if c in cols), None)
        batch = []
        for r in rows:
            k = r.get(key_col, '')
            if k.lstrip('-').isdigit():
                batch.append((client, ns, int(k), (r.get(name_col) or '')[:200] if name_col else None, name, None))
        con.executemany('INSERT OR REPLACE INTO ids VALUES (?,?,?,?,?,?)', batch)
        n_ids += len(batch)
    log(f'{client}: {n_tables} tables, {n_rows} rows, {n_ids} ids')
    return n_tables
