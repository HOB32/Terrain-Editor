"""The codex over HTTP, for the hub's /codex/ page (asset_bridge routes /api/codex/*)."""
from __future__ import annotations

import json
import re
import subprocess
import threading

from . import db
from .importers import NODE

_lock = threading.Lock()
_build = {'running': False, 'log': [], 'counts': None}


def _con():
    return db.connect(create=not db.db_path().is_file())


def _rows(cur):
    return [dict(r) for r in cur.fetchall()]


def _like(q):
    return f"%{q.replace('%', '').replace('_', '')}%"


def summary():
    con = _con()
    count = lambda sql, *a: con.execute(sql, a).fetchone()[0]
    protocols = _rows(con.execute('SELECT protocol, client, COUNT(*) AS packets, '
                                  "SUM(status='layout-verified') AS verified, SUM(status='captured') AS captured, "
                                  "SUM(status='client-registered') AS registered, SUM(status='hand-written') AS written, "
                                  "SUM(status='emulated') AS emulated "
                                  'FROM packets GROUP BY protocol ORDER BY protocol'))
    return {'db': str(db.db_path()), 'clients': _rows(con.execute('SELECT * FROM clients')), 'protocols': protocols,
            'counts': {t: count(f'SELECT COUNT(*) FROM {t}') for t in
                       ('packets', 'opcode_map', 'rva', 'game_tables', 'table_rows', 'ids', 'assets', 'captures', 'notes',
                        'tools')},
            'captures': _rows(con.execute('SELECT status, COUNT(*) AS n FROM captures GROUP BY status')),
            'build': {k: v for k, v in _build.items() if k != 'log'}}


def search(q, kind=None, client=None, limit=80):
    con = _con()
    q = (q or '').strip()
    if not q:
        return {'results': []}
    terms = ' '.join(f'"{t}"*' for t in re.findall(r'[\w.]+', q)[:8])
    sql = ('SELECT kind, client, name, snippet(search, 3, "[", "]", " … ", 12) AS snippet, ref '
           'FROM search WHERE search MATCH ?')
    args = [terms]
    if kind:
        sql += ' AND kind = ?'
        args.append(kind)
    if client:
        sql += ' AND client = ?'
        args.append(client)
    sql += ' ORDER BY rank LIMIT ?'
    args.append(int(limit))
    try:
        rows = _rows(con.execute(sql, args))
    except Exception as error:
        return {'results': [], 'error': str(error)}
    for r in rows:
        r['ref'] = json.loads(r['ref'])
    # an exact hex opcode / id also matches directly
    if re.fullmatch(r'(0x)?[0-9a-fA-F]{2,8}', q):
        v = int(q, 16)
        for p in _rows(con.execute('SELECT id, protocol, client, name, opcode_hex FROM packets WHERE opcode=? LIMIT 20', (v,))):
            rows.insert(0, {'kind': 'packet', 'client': p['client'], 'name': p['name'],
                            'snippet': f"{p['protocol']} opcode {p['opcode_hex']}", 'ref': {'packet': p['id']}})
    return {'results': rows}


def packets(protocol=None, status=None, q=None, limit=3000):
    con = _con()
    sql = 'SELECT id, protocol, client, name, family, opcode_hex, field_count, status, notes FROM packets WHERE 1=1'
    args = []
    if protocol:
        sql += ' AND protocol=?'
        args.append(protocol)
    if status:
        sql += ' AND status=?'
        args.append(status)
    if q:
        sql += ' AND (name LIKE ? OR opcode_hex LIKE ?)'
        args += [_like(q), _like(q)]
    sql += ' ORDER BY protocol, opcode LIMIT ?'
    args.append(int(limit))
    return {'packets': _rows(con.execute(sql, args))}


def packet(pid):
    con = _con()
    p = con.execute('SELECT * FROM packets WHERE id=?', (int(pid),)).fetchone()
    if not p:
        raise ValueError('no such packet')
    p = dict(p)
    p['fields'] = _rows(con.execute('SELECT path, name, type, default_value FROM packet_fields WHERE packet_id=? '
                                    'ORDER BY ord', (p['id'],)))
    norm = re.sub(r'[^a-z0-9]', '', p['name'].lower())
    p['same_name'] = [r for r in _rows(con.execute('SELECT id, protocol, client, opcode_hex, status FROM packets WHERE name=? '
                                                    'AND id<>?', (p['name'], p['id'])))]
    p['registry'] = [r for r in _rows(con.execute('SELECT client, name, family, client_id, wire_hex FROM opcode_map'))
                     if re.sub(r'[^a-z0-9]', '', r['name'].lower()) == norm][:4]
    p['captures'] = _rows(con.execute('SELECT session, hex, status, consumed, length, leftover, substr(data,1,4000) AS data '
                                      'FROM captures WHERE decoded_as=? LIMIT 5', (p['name'],)))
    return p


def tables(client=None, q=None):
    con = _con()
    sql = 'SELECT id, client, name, kind, pack, row_count, bytes FROM game_tables WHERE 1=1'
    args = []
    if client:
        sql += ' AND client=?'
        args.append(client)
    if q:
        sql += ' AND name LIKE ?'
        args.append(_like(q))
    return {'tables': _rows(con.execute(sql + ' ORDER BY client, name', args))}


def table(tid, q=None, offset=0, limit=200):
    con = _con()
    t = con.execute('SELECT * FROM game_tables WHERE id=?', (int(tid),)).fetchone()
    if not t:
        raise ValueError('no such table')
    sql, args = 'SELECT ord, key, data FROM table_rows WHERE table_id=?', [int(tid)]
    if q:
        sql += ' AND data LIKE ?'
        args.append(_like(q))
    total = con.execute(sql.replace('ord, key, data', 'COUNT(*)'), args).fetchone()[0]
    rows = [json.loads(r['data']) for r in con.execute(sql + ' ORDER BY ord LIMIT ? OFFSET ?', args + [int(limit), int(offset)])]
    return {'table': dict(t, columns=json.loads(t['columns'])), 'rows': rows, 'total': total, 'offset': int(offset)}


def ids(client=None, ns=None, q=None, limit=300):
    con = _con()
    sql, args = 'SELECT client, namespace, id, name, origin, extra FROM ids WHERE 1=1', []
    if client:
        sql += ' AND client=?'
        args.append(client)
    if ns:
        sql += ' AND namespace=?'
        args.append(ns)
    if q:
        if q.lstrip('-').isdigit():
            sql += ' AND id=?'
            args.append(int(q))
        else:
            sql += ' AND (name LIKE ? OR extra LIKE ?)'
            args += [_like(q), _like(q)]
    rows = _rows(con.execute(sql + ' ORDER BY namespace, id LIMIT ?', args + [int(limit)]))
    namespaces = _rows(con.execute('SELECT client, namespace, COUNT(*) AS n FROM ids GROUP BY client, namespace '
                                   'ORDER BY client, n DESC'))
    return {'ids': rows, 'namespaces': namespaces}


def rvas(client=None, q=None, limit=400):
    con = _con()
    sql, args = 'SELECT client, rva_hex, kind, name, note FROM rva WHERE 1=1', []
    if client:
        sql += ' AND client=?'
        args.append(client)
    if q:
        sql += ' AND (rva_hex LIKE ? OR name LIKE ? OR note LIKE ?)'
        args += [_like(q)] * 3
    return {'rva': _rows(con.execute(sql + ' ORDER BY client, rva LIMIT ?', args + [int(limit)]))}


def notes(nid=None, topic=None, q=None):
    con = _con()
    if nid:
        n = con.execute('SELECT n.*, s.location FROM notes n LEFT JOIN sources s ON s.id=n.source_id WHERE n.id=?',
                        (int(nid),)).fetchone()
        return dict(n) if n else {}
    sql, args = 'SELECT id, client, topic, title, length(body) AS size FROM notes WHERE 1=1', []
    if topic:
        sql += ' AND topic=?'
        args.append(topic)
    if q:
        sql += ' AND (title LIKE ? OR body LIKE ?)'
        args += [_like(q)] * 2
    return {'notes': _rows(con.execute(sql + ' ORDER BY topic, title', args))}


def tools():
    return {'tools': _rows(_con().execute('SELECT * FROM tools ORDER BY status, name'))}


def captures(status=None, q=None):
    con = _con()
    sql, args = 'SELECT id, client, session, name, decoded_as, status, consumed, length, leftover FROM captures WHERE 1=1', []
    if status:
        sql += ' AND status=?'
        args.append(status)
    if q:
        sql += ' AND name LIKE ?'
        args.append(_like(q))
    return {'captures': _rows(con.execute(sql + ' ORDER BY name LIMIT 500', args))}


def decode(client, hex_text):
    from .packets import decode_many
    hexes = [h for h in re.split(r'[\s,;]+', hex_text or '') if h]
    if len(hexes) > 1 and all(re.fullmatch(r'[0-9a-fA-F]{2}', h) for h in hexes):
        hexes = [''.join(hexes)]          # "0f 20 5e ..." pasted as bytes
    results = decode_many([{'client': client, 'hex': h} for h in hexes[:200]])
    con = _con()
    for r in results:
        if r.get('name'):
            p = con.execute('SELECT id, status FROM packets WHERE name=? AND protocol IN (?,?) ORDER BY protocol DESC LIMIT 1',
                            (r['name'], 'ClientProtocol_1087' if client == 'kotk1087' else 'ClientProtocol_1080',
                             'ClientProtocol_1080')).fetchone()
            if p:
                r['packet_id'], r['packet_status'] = p['id'], p['status']
    return {'results': results}


def rebuild(parts=None):
    from . import build
    with _lock:
        if _build['running']:
            return {'running': True}
        _build.update(running=True, log=[], counts=None)

    def run():
        try:
            _build['counts'] = build.build(tuple(parts) if parts else build.PARTS, log=_build['log'].append)
        except Exception as error:
            _build['log'].append(f'failed: {error}')
        finally:
            _build['running'] = False
    threading.Thread(target=run, daemon=True).start()
    return {'running': True}


def build_status():
    return dict(_build)


GET = {'summary': lambda q: summary(), 'search': lambda q: search(q.get('q'), q.get('kind'), q.get('client')),
       'packets': lambda q: packets(q.get('protocol'), q.get('status'), q.get('q')), 'packet': lambda q: packet(q['id']),
       'tables': lambda q: tables(q.get('client'), q.get('q')),
       'table': lambda q: table(q['id'], q.get('q'), q.get('offset', 0)),
       'ids': lambda q: ids(q.get('client'), q.get('ns'), q.get('q')), 'rva': lambda q: rvas(q.get('client'), q.get('q')),
       'notes': lambda q: notes(q.get('id'), q.get('topic'), q.get('q')), 'tools': lambda q: tools(),
       'captures': lambda q: captures(q.get('status'), q.get('q')), 'build': lambda q: build_status()}
POST = {'decode': lambda b: decode(b.get('client', 'kotk1087'), b.get('hex', '')),
        'rebuild': lambda b: rebuild(b.get('parts'))}
