"""The codex database: open/create, sources, and the full-text search index."""
from __future__ import annotations

import datetime
import json
import os
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent

CLIENTS = [
    ('kotk1087', 'Z1BR (KotK depot, 2017)', '0.23.4.161178 (2017-03-07)', 'ClientProtocol_1087', 'LoginUdp_11', 'pack',
     'The playable KotK depot client (steamapps/content/app_433850/depot_433851), run by launcher/. '
     'Packets: h1emu ClientProtocol_1080 tables + protocol1087.js patches + the client\'s own opcode registry.'),
    ('steam1315', 'Z1BR (new) - Steam H1Z1', '1.0.326.439939', 'ClientProtocol_1315', 'LoginUdp_16', 'pack2',
     'The Steam H1Z1 client run by z1br_new/ (BR1315 server). Exe .text is encrypted on disk; '
     '%LOCALAPPDATA%\\z1br-new\\unpacked holds a memory dump.'),
    ('js1080', 'Just Survive (Dec 2016) - h1emu reference', None, 'ClientProtocol_1080', 'LoginUdp_11', 'pack2',
     'The protocol h1emu (h1z1-server) implements; the base the 1087 tables are patched from.'),
    ('h1z1_860', 'H1Z1 (2015) - h1emu reference', None, 'ClientProtocol_860', 'LoginUdp_9', 'pack',
     'h1emu\'s older protocol tables.'),
]


def data_root() -> Path:
    try:
        import sys
        sys.path.insert(0, str(HUB))
        import pack2editor
        return Path(pack2editor.data_root())
    except Exception:
        return Path(os.environ.get('H1Z1_DEVHUB_DATA') or Path.home() / 'h1z1-devhub-data')


def db_path() -> Path:
    return Path(os.environ.get('CODEX_DB') or data_root() / 'codex' / 'codex.db')


def connect(path: Path | None = None, create=True) -> sqlite3.Connection:
    path = Path(path or db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    if create:
        con.executescript((HERE / 'schema.sql').read_text(encoding='utf-8'))
        con.executemany('INSERT OR REPLACE INTO clients VALUES (?,?,?,?,?,?,?)', CLIENTS)
    return con


def source(con, kind, name, location=None, client=None, notes=None) -> int:
    now = datetime.datetime.now().isoformat(timespec='seconds')
    con.execute('INSERT INTO sources(kind,name,location,client,imported_at,notes) VALUES (?,?,?,?,?,?) '
                'ON CONFLICT(kind,name,client) DO UPDATE SET location=excluded.location, '
                'imported_at=excluded.imported_at, notes=excluded.notes',
                (kind, name, str(location) if location else None, client, now, notes))
    return con.execute('SELECT id FROM sources WHERE kind=? AND name=? AND client IS ?', (kind, name, client)).fetchone()[0]


def index_search(con, kind, client, name, body, ref):
    con.execute('INSERT INTO search(kind,client,name,body,ref) VALUES (?,?,?,?,?)',
                (kind, client or '', name or '', body or '', json.dumps(ref)))


def rebuild_search(con):
    """Refill the full-text index from every table (fast: a few seconds)."""
    con.execute('DELETE FROM search')
    for r in con.execute('SELECT id, protocol, client, name, schema, notes, opcode_hex FROM packets'):
        body = ' '.join(filter(None, [r['protocol'], r['opcode_hex'], r['notes'], _field_names(r['schema'])]))
        index_search(con, 'packet', r['client'], r['name'], body, {'packet': r['id']})
    for r in con.execute('SELECT client, rva_hex, kind, name, note FROM rva'):
        index_search(con, 'rva', r['client'], f"{r['rva_hex']} {r['name'] or ''}", f"{r['kind'] or ''} {r['note'] or ''}",
                     {'rva': r['rva_hex'], 'client': r['client']})
    for r in con.execute('SELECT id, client, name, columns, row_count FROM game_tables'):
        index_search(con, 'table', r['client'], r['name'], r['columns'], {'table': r['id']})
    for r in con.execute('SELECT client, namespace, id, name, origin FROM ids'):
        index_search(con, 'id', r['client'], r['name'], f"{r['namespace']} {r['id']} {r['origin'] or ''}",
                     {'ns': r['namespace'], 'id': r['id'], 'client': r['client']})
    for r in con.execute('SELECT id, client, topic, title, body FROM notes'):
        index_search(con, 'note', r['client'], r['title'], r['body'], {'note': r['id']})
    for r in con.execute('SELECT name, url, offers, targets, status FROM tools'):
        index_search(con, 'tool', None, r['name'], f"{r['offers'] or ''} {r['targets'] or ''} {r['url'] or ''}",
                     {'tool': r['name']})


def _field_names(schema_json):
    if not schema_json:
        return ''
    names = []

    def walk(fields):
        if isinstance(fields, list):
            for f in fields:
                if isinstance(f, dict):
                    if f.get('name'):
                        names.append(str(f['name']))
                    walk(f.get('fields'))
                    if isinstance(f.get('variableTypes'), dict):
                        for v in f['variableTypes'].values():
                            walk(v)
    try:
        walk(json.loads(schema_json))
    except ValueError:
        pass
    return ' '.join(names)
