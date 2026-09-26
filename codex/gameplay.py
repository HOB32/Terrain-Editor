"""Gameplay data: h1emu's server tables (weapons, fire modes, items, loot, spawns, weather, enums),
item names from the clients' locale files, and the third-party tool research."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .db import HUB, source

H1S = HUB / 'launcher' / 'server' / 'node_modules' / 'h1z1-server'


def _table(con, client, name, rows, sid, kind='json', key=None):
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    con.execute('INSERT OR REPLACE INTO game_tables(client,name,kind,pack,columns,row_count,bytes,source_id) '
                'VALUES (?,?,?,?,?,?,?,?)', (client, name, kind, 'h1z1-server data', json.dumps(cols[:200]), len(rows),
                                             None, sid))
    tid = con.execute('SELECT id FROM game_tables WHERE client=? AND name=?', (client, name)).fetchone()[0]
    con.execute('DELETE FROM table_rows WHERE table_id=?', (tid,))
    con.executemany('INSERT INTO table_rows VALUES (?,?,?,?)',
                    [(tid, i, str(r.get(key)) if key and r.get(key) is not None else None,
                      json.dumps(r, ensure_ascii=False)[:100000]) for i, r in enumerate(rows)])
    return tid


def _flat(v):
    """Nested JSON rows -> one level (lists and dicts kept as JSON strings)."""
    return {k: (json.dumps(x) if isinstance(x, (list, dict)) else x) for k, x in v.items()} if isinstance(v, dict) else {'value': v}


def import_server_data(con, log=print):
    data = H1S / 'data' / '2016'
    if not data.is_dir():
        log('h1emu data not found, skipped')
        return
    sid = source(con, 'server-data', 'h1emu data/2016', data, 'js1080',
                 'h1z1-server reference data (Just Survive 2016) - gameplay values')
    n = 0
    ds = data / 'dataSources'
    for f in sorted(ds.glob('*.json')):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        if isinstance(d, dict) and all(isinstance(v, list) for v in d.values()) and len(d) < 20:
            for section, rows in d.items():     # ServerWeaponDefinitions: WEAPON_DEFINITIONS, FIRE_MODE_... sections
                rows = [_flat(r) for r in rows]
                key = next((k for k in ('ID', 'id', 'WEAPON_ID', 'FIRE_MODE_ID') if rows and k in rows[0]), None)
                _table(con, 'h1emu', f'{f.stem}.{section}', rows, sid, key=key)
                n += 1
        elif isinstance(d, dict):
            rows = [dict(_flat(v), _key=k) for k, v in d.items()]
            _table(con, 'h1emu', f.stem, rows, sid, key='_key')
            n += 1
        elif isinstance(d, list):
            rows = [_flat(r) for r in d]
            key = next((k for k in ('ID', 'id') if rows and isinstance(rows[0], dict) and k in rows[0]), None)
            _table(con, 'h1emu', f.stem, rows, sid, key=key)
            n += 1
    # items with names: ids namespace server_item
    items = ds / 'ServerItemDefinitions.json'
    if items.is_file():
        batch = []
        for k, v in json.loads(items.read_text(encoding='utf-8')).items():
            if str(k).isdigit():
                batch.append(('h1emu', 'server_item', int(k), v.get('NAME') or v.get('CODE_FACTORY_NAME'),
                              'ServerItemDefinitions.json', None))
        con.executemany('INSERT OR REPLACE INTO ids VALUES (?,?,?,?,?,?)', batch)
    # loot tables: one row per (spawner, pool, entry)
    loot = []
    for f in sorted((data / 'lootTables').rglob('*.json')):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        for pi, pool in enumerate(d.get('pools', []) if isinstance(d, dict) else []):
            for e in pool.get('entries', []):
                loot.append({'table': f.stem, 'kind': f.parent.name, 'spawnChance': d.get('spawnChance'), 'pool': pi,
                             'conditions': json.dumps(pool.get('conditions')), 'item': e.get('item'),
                             'weight': e.get('weight'), 'count': json.dumps(e.get('count'))})
    if loot:
        _table(con, 'h1emu', 'lootTables', loot, sid, key='item')
        n += 1
    # zone data: counts per section, spawn points and POIs as rows
    for f in sorted((data / 'zoneData').glob('*.json')):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        rows = d if isinstance(d, list) else [dict(_flat(v), _key=k) for k, v in d.items()] if isinstance(d, dict) else []
        rows = [r if isinstance(r, dict) else {'value': r} for r in rows][:20000]
        _table(con, 'h1emu', f'zoneData.{f.stem}', [_flat(r) for r in rows], sid)
        n += 1
    # weather templates
    w = ds / 'weather.json'
    if w.is_file():
        d = json.loads(w.read_text(encoding='utf-8'))
        _table(con, 'h1emu', 'weather', [dict(_flat(v), template=k) for k, v in d.items()], sid, key='template')
    # enums.ts: named ids for items, effects, models, vehicles, resources, strings...
    enums = H1S / 'src' / 'servers' / 'ZoneServer2016' / 'models' / 'enums.ts'
    if enums.is_file():
        text = enums.read_text(encoding='utf-8', errors='replace')
        batch = []
        for m in re.finditer(r'export\s+(?:const\s+)?enum\s+(\w+)\s*\{(.*?)\n\}', text, re.S):
            for k, v in re.findall(r'^\s*(\w+)\s*=\s*(-?\d+)\s*,?', m.group(2), re.M):
                batch.append(('h1emu', f'enum:{m.group(1)}', int(v), k, 'enums.ts', None))
        con.executemany('INSERT OR REPLACE INTO ids VALUES (?,?,?,?,?,?)', batch)
        log(f'h1emu enums: {len(batch)} named ids')
    log(f'h1emu server data: {n} tables')


def import_labels(con, log=print):
    """Localised names for everything with a NAME_ID (items, vehicles, stats, ...)."""
    import sys
    sys.path.insert(0, str(HUB))
    import steam_paths
    from asset_studio.localization import Labels
    roots = {'kotk1087': steam_paths.find_assets(steam_paths.KOTK_DEPOT), 'steam1315': steam_paths.find_assets()}
    for client, root in roots.items():
        if not root:
            continue
        labels = Labels(root)
        if not labels.strings:
            continue
        n = 0
        for t in con.execute("SELECT id, name, columns FROM game_tables WHERE client=? AND kind='txt'", (client,)).fetchall():
            cols = json.loads(t['columns'])
            if 'NAME_ID' not in cols:
                continue
            ns = Path(t['name']).stem
            for r in con.execute('SELECT key, data FROM table_rows WHERE table_id=?', (t['id'],)).fetchall():
                row = json.loads(r['data'])
                label = labels.get(row.get('NAME_ID'))
                if label and str(r['key'] or '').lstrip('-').isdigit():
                    extra = {'label': label}
                    desc = labels.get(row.get('DESCRIPTION_ID')) if row.get('DESCRIPTION_ID') else None
                    if desc:
                        extra['description'] = desc[:500]
                    con.execute('UPDATE ids SET name=COALESCE(NULLIF(name,""), ?), extra=? WHERE client=? AND namespace=? AND id=?',
                                (label, json.dumps(extra, ensure_ascii=False), client, ns, int(r['key'])))
                    n += 1
        log(f'{client}: {n} names from the locale ({len(labels.strings)} strings)')


def import_tools(con, log=print):
    path = HUB / 'codex' / 'tools.json'
    if not path.is_file():
        return
    rows = json.loads(path.read_text(encoding='utf-8'))
    con.execute('DELETE FROM tools')
    con.executemany('INSERT INTO tools VALUES (?,?,?,?,?,?,?,?)',
                    [(t['name'], t.get('url'), t.get('owner'), t.get('license'), t.get('offers'), t.get('targets'),
                      t.get('status', 'researched'), t.get('notes')) for t in rows])
    log(f'tools: {len(rows)}')
