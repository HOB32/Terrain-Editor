"""Everything the codex knows about the Steam H1Z1 client 1.0.326 (BR1315, "Z1BR (new)") beyond its
packs' tables: decoded packet layouts, the client's own Lua API and command table, the new UI's
widgets and ActionScript bindings, key bindings, client config, lighting, the UI Lua source, and
real packets captured from the z1br_new server's sessions.

Sources: codex/data/steam1315/*.json (distilled from static reverse engineering of the decrypted
exe; see z1br_new/server/PROTOCOL-NOTES.md), the Steam install (read only) and z1br_new/server/state.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .db import HUB, source
from .importers import open_client

DATA = HUB / 'codex' / 'data' / 'steam1315'
CLIENT = 'steam1315'
STATUS = {'proven': 'layout-verified', 'emulated': 'emulated', 'partial': 'emulated', 'guess': 'guessed'}


def _table(con, name, rows, sid, kind='derived', pack=None, key=None):
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    con.execute('INSERT OR REPLACE INTO game_tables(client,name,kind,pack,columns,row_count,bytes,source_id) '
                'VALUES (?,?,?,?,?,?,?,?)', (CLIENT, name, kind, pack, json.dumps(cols), len(rows), None, sid))
    tid = con.execute('SELECT id FROM game_tables WHERE client=? AND name=?', (CLIENT, name)).fetchone()[0]
    con.execute('DELETE FROM table_rows WHERE table_id=?', (tid,))
    con.executemany('INSERT INTO table_rows VALUES (?,?,?,?)',
                    [(tid, i, str(r.get(key)) if key and r.get(key) is not None else None,
                      json.dumps(r, ensure_ascii=False)) for i, r in enumerate(rows)])


def _note(con, title, body, sid, topic='ui'):
    con.execute('INSERT INTO notes(client,topic,title,body,source_id) VALUES (?,?,?,?,?)', (CLIENT, topic, title[:300], body, sid))


def _steam_root():
    import sys
    sys.path.insert(0, str(HUB))
    import steam_paths
    found = steam_paths.find_assets()
    return Path(found).parents[1] if found else None


# ------------------------------------------------------------------ packet layouts
def import_layouts(con, log=print):
    """layouts.json (proven / emulated by hand) and emulated_layouts.json (mass emulation, if present)
    become field tables on the ClientProtocol_1315 rows, matched by wire bytes."""
    con.execute("DELETE FROM packet_fields WHERE packet_id IN (SELECT id FROM packets WHERE protocol='ClientProtocol_1315')")
    con.execute("DELETE FROM packet_fields WHERE packet_id NOT IN (SELECT id FROM packets)")
    done, added = 0, 0
    for file, default_status in (('emulated_layouts.json', 'emulated'), ('layouts.json', None)):
        path = DATA / file
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding='utf-8'))
        sid = source(con, 'layouts', file, path, CLIENT, data.get('about') or data.get('method'))
        items = data.get('packets') or {}
        for key, p in items.items():
            wire = (p.get('wire') or key).lower().replace(' ', '')
            if not re.fullmatch(r'[0-9a-f]{2,8}', wire):
                continue
            row = con.execute("SELECT id, name FROM packets WHERE protocol='ClientProtocol_1315' AND opcode_hex=?", ('0x' + wire[:4],)).fetchone() \
                or con.execute("SELECT id, name FROM packets WHERE protocol='ClientProtocol_1315' AND name=?", (key,)).fetchone()
            if row is None:
                name = p.get('name') or key
                con.execute('INSERT OR IGNORE INTO packets(protocol,client,name,family,opcode,opcode_hex,schema,field_count,status,source_id,notes) '
                            'VALUES (?,?,?,?,?,?,?,?,?,?,?)', ('ClientProtocol_1315', CLIENT, name, name.split('.')[0],
                                                               int(wire[:4], 16), '0x' + wire[:4], None, 0, 'emulated', sid, None))
                row = con.execute("SELECT id, name FROM packets WHERE protocol='ClientProtocol_1315' AND name=?", (name,)).fetchone()
                added += 1
            fields = p.get('fields') or []
            flat = []

            def walk(items, prefix=''):
                for i, f in enumerate(items):
                    if isinstance(f, list):                         # layouts.json: [type, name]
                        flat.append((f'{prefix}{f[1] if len(f) > 1 else i}', f[0]))
                    elif isinstance(f, dict):                       # emulated: {type, note, of:[...]}
                        label = f.get('note') or f.get('name') or f'field{i}'
                        flat.append((f'{prefix}{label}', f.get('type')))
                        if f.get('of'):
                            walk(f['of'], prefix + label + '[].')
            walk(fields)
            if not flat:
                continue
            existing = con.execute('SELECT COUNT(*) FROM packet_fields WHERE packet_id=?', (row['id'],)).fetchone()[0]
            if existing and file == 'emulated_layouts.json':
                continue
            con.execute('DELETE FROM packet_fields WHERE packet_id=?', (row['id'],))
            con.executemany('INSERT OR IGNORE INTO packet_fields(packet_id,path,ord,name,type,default_value) VALUES (?,?,?,?,?,?)',
                            [(row['id'], path_, i, path_.split('.')[-1], typ, None) for i, (path_, typ) in enumerate(flat)])
            status = STATUS.get(p.get('status') or p.get('confidence') or default_status, 'emulated')
            bits = [f"reader {p['reader']}" if p.get('reader') else '', f"written by {p['writer']}" if p.get('writer') else '',
                    p.get('wire_note') or '', p.get('direction') or '', p.get('notes') or '']
            con.execute('UPDATE packets SET status=?, field_count=?, notes=? WHERE id=?',
                        (status, len(flat), '; '.join(b for b in bits if b) or None, row['id']))
            done += 1
    log(f'1315 layouts: {done} packets with fields ({added} not in the registry)')


# ------------------------------------------------------------------ Lua API and client commands
def import_lua_api(con, log=print):
    path = DATA / 'lua_api.json'
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding='utf-8'))
    sid = source(con, 'steam1315', 'Lua API', path, CLIENT)
    con.execute("DELETE FROM rva WHERE client=? AND kind='lua-native'", (CLIENT,))
    rows = []
    for t in data['tables']:
        for f in t['functions']:
            rows.append({'table': t['table'], 'function': f['name'], 'va': f['va'], 'registration': t['registration_rva']})
            con.execute('INSERT OR IGNORE INTO rva VALUES (?,?,?,?,?,?,?)',
                        (CLIENT, int(f['va'], 16), f['va'], 'lua-native', f"{t['table']}.{f['name']}", 'C++ function exposed to the UI Lua', sid))
    _table(con, 'Lua API (C++ functions exposed to Lua)', rows, sid, key='function')
    _note(con, 'Steam client Lua runtime', '\n'.join(data.get('notes', [])) + '\n\nTables: ' +
          ', '.join(f"{t['table']} ({len(t['functions'])})" for t in data['tables']), sid)
    log(f'Lua API: {len(rows)} functions in {len(data["tables"])} tables')


def import_client_commands(con, log=print):
    path = DATA / 'client_commands.json'
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding='utf-8'))
    sid = source(con, 'steam1315', 'client commands', path, CLIENT)
    rows = [{'command': '/' + c['name'], 'alias_of': c.get('alias_of'), 'usage': ' | '.join(c.get('usage') or []),
             'handlers': ', '.join(c.get('handlers_va') or [])} for c in data['commands']]
    _table(con, 'Client commands (local command table)', rows, sid, key='command')
    _note(con, 'Steam client commands and their help text', '\n'.join(data.get('notes', [])) + '\n\n' + '\n'.join(data.get('strings', [])), sid)
    log(f'client commands: {len(rows)}')


# ------------------------------------------------------------------ new UI: widgets, .gfx movies, ActionScript bindings
def import_ui(con, log=print):
    packs, _ = open_client(CLIENT)
    if packs is None:
        return
    sid = source(con, 'steam1315', 'new UI', None, CLIENT, 'BRWidgetDefinitions.xml, ConsoleWidgetDefinitions.xml, every .gfx')
    widgets, by_file = [], {}
    for defs in ('BRWidgetDefinitions.xml', 'ConsoleWidgetDefinitions.xml'):
        if not packs.find(defs):
            continue
        text = packs.read(defs).decode('utf-8', 'replace')
        for m in re.finditer(r'<widget\b([^>]*)/?>', text):
            a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
            a['set'] = defs.replace('WidgetDefinitions.xml', '')
            widgets.append(a)
            by_file.setdefault(a.get('file', '').lower().replace('.swf', '.gfx'), []).append(a.get('key'))
    _table(con, 'UI widgets (new UI)', widgets, sid, key='key')
    movies, bindings, all_events = [], {}, {}
    gfx = [r[0] for r in con.execute("SELECT name FROM assets WHERE client=? AND ext='gfx'", (CLIENT,))]
    for name in gfx:
        try:
            data = packs.read(name)
        except Exception:
            continue
        if data[:3] == b'CFX':                  # Scaleform CFX = zlib-compressed after the 8-byte header
            import zlib
            try:
                data = data[:8] + zlib.decompress(data[8:])
            except zlib.error:
                pass
        found = sorted(set(m.decode() for m in re.findall(rb'ui\.bindings:(UIBinding[A-Za-z]+)', data)))
        events = sorted(set(m.decode() for m in re.findall(rb'EVENT_[A-Z0-9_]{3,60}', data)))
        calls = sorted(set(m.decode() for m in re.findall(rb'(?<![A-Za-z])(?:CallLua|CallCommand|ProcessChatCommand|SendFSCommand|DispatchWallOfData)(?![A-Za-z])', data)))
        movies.append({'movie': name, 'widgets': ', '.join(k for k in by_file.get(name.lower(), []) if k), 'bytes': len(data),
                       'bindings': ', '.join(found), 'events': len(events), 'native_calls': ', '.join(calls)})
        for b in found:
            bindings.setdefault(b, []).append(name)
        for ev in events:
            all_events.setdefault(ev, []).append(name)
    _table(con, 'UI movies (.gfx)', movies, sid, key='movie')
    _table(con, 'ActionScript UI bindings', [{'binding': b, 'movies': len(v), 'used_by': ', '.join(sorted(v))} for b, v in sorted(bindings.items())],
           sid, key='binding')
    _table(con, 'UI game events (EVENT_*)', [{'event': e, 'movies': len(v), 'used_by': ', '.join(sorted(v)[:40])} for e, v in sorted(all_events.items())],
           sid, key='event')
    log(f'new UI: {len(widgets)} widgets, {len(movies)} movies, {len(bindings)} UI bindings, {len(all_events)} game events')


# ------------------------------------------------------------------ install files: key bindings, config, lighting
def import_install_files(con, log=print):
    root = _steam_root()
    packs, _ = open_client(CLIENT)
    n = 0
    if root and (root / 'InputProfile_Default.xml').is_file():
        path = root / 'InputProfile_Default.xml'
        sid = source(con, 'steam1315', 'InputProfile_Default.xml', path, CLIENT)
        text = path.read_text(encoding='utf-8', errors='replace')
        rows = []
        for s in re.finditer(r'<ActionSet name="([^"]+)">(.*?)</ActionSet>', text, re.S):
            for a in re.finditer(r'<Action\b([^>]*)>(.*?)</Action>', s.group(2), re.S):
                attrs = dict(re.findall(r'(\w+)="([^"]*)"', a.group(1)))
                rows.append({'set': s.group(1), 'action': attrs.get('name'), 'display': attrs.get('displayName'),
                             'keys': ', '.join(re.findall(r'<Trigger>([^<]+)</Trigger>', a.group(2))),
                             'events': attrs.get('events'), 'unbindable': attrs.get('unbindable')})
        _table(con, 'Key bindings (InputProfile_Default.xml)', rows, sid, kind='xml', key='action')
        n += 1
    if root and (root / 'ClientConfig.ini').is_file():
        path = root / 'ClientConfig.ini'
        sid = source(con, 'steam1315', 'ClientConfig.ini', path, CLIENT)
        rows, section = [], ''
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            line = line.strip()
            if line.startswith('[') and line.endswith(']'):
                section = line[1:-1]
            elif '=' in line and not line.startswith(('#', ';')):
                k, v = line.split('=', 1)
                rows.append({'section': section or '(top)', 'key': k.strip(), 'value': v.strip()})
        _table(con, 'ClientConfig.ini', rows, sid, kind='ini', key='key')
        n += 1
    if packs is not None and packs.find('Lighting.txt'):
        sid = source(con, 'steam1315', 'Lighting.txt', None, CLIENT)
        text = packs.read('Lighting.txt').decode('latin-1').replace('\r', '')
        rows = []
        for s in re.finditer(r'\[([^\]]+)\]\n(.*?)(?=\n\[|\Z)', text, re.S):
            for line in s.group(2).splitlines():
                if '=' in line:
                    k, v = line.split('=', 1)
                    rows.append({'section': s.group(1), 'key': k.strip(), 'value': v.strip()})
        _table(con, 'Lighting.txt (time-of-day lighting)', rows, sid, kind='txt', key='key')
        n += 1
    log(f'install files: {n} tables')


# ------------------------------------------------------------------ the UI Lua source, as searchable notes
def import_lua_sources(con, log=print):
    packs, _ = open_client(CLIENT)
    if packs is None:
        return
    sid = source(con, 'steam1315', 'UI Lua source', None, CLIENT,
                 'the pack copies; the client runs the precompiled client\\UI\\ScriptsBase.bin (same 36 scripts)')
    n = 0
    for (name,) in con.execute("SELECT name FROM assets WHERE client=? AND ext='lua' ORDER BY name", (CLIENT,)).fetchall():
        try:
            text = packs.read(name).decode('latin-1').replace('\r', '')
        except Exception:
            continue
        _note(con, f'{name} (UI Lua)', text, sid)
        n += 1
    log(f'UI Lua: {n} scripts')


# ------------------------------------------------------------------ captures from the z1br_new server
def import_captures(con, log=print):
    state = HUB / 'z1br_new' / 'server' / 'state'
    con.execute('DELETE FROM captures WHERE client=?', (CLIENT,))
    wires = {r['wire_hex'].lower(): r['name'] for r in con.execute('SELECT name, wire_hex FROM opcode_map WHERE client=?', (CLIENT,))}

    def name_of(hexdata):
        return wires.get(hexdata[:4]) or wires.get(hexdata[:2])
    kinds = {'client-request': 'data', 'admin-input': 'data', 'world-position-sample': 'data', 'world-login-request': 'data'}
    rows, seen = [], set()
    for f in sorted(state.glob('session-*.jsonl')):
        try:
            lines = f.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            if '"data"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            key = kinds.get(e.get('event'))
            h = e.get(key) if key else None
            if not h or not re.fullmatch(r'[0-9a-fA-F]+', h) or (e['event'], h[:64]) in seen:
                continue
            seen.add((e['event'], h[:64]))
            label = 'position update (channel 2)' if e['event'] == 'world-position-sample' else (e.get('name') or name_of(h.lower()))
            rows.append((CLIENT, f.name, e['event'], h, label, None, len(h) // 2, None, 'raw', json.dumps({'event': e['event']})))
    con.executemany('INSERT INTO captures(client,session,name,hex,decoded_as,consumed,length,leftover,status,data) VALUES (?,?,?,?,?,?,?,?,?,?)', rows)
    log(f'1315 captures: {len(rows)} distinct client packets from {len(list(state.glob("session-*.jsonl")))} sessions')


def import_all(con, log=print):
    import_layouts(con, log)
    con.execute("DELETE FROM notes WHERE source_id IN (SELECT id FROM sources WHERE kind='steam1315')")
    import_lua_api(con, log)
    import_client_commands(con, log)
    import_ui(con, log)
    import_install_files(con, log)
    import_lua_sources(con, log)
    import_captures(con, log)
