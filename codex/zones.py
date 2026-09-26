"""Every .zone of both clients, through zone_format: ground types, flora, placed actors (with
their counts and extents), decals and the tile grid, one game table each."""
from __future__ import annotations

import json

from .db import HUB, source
from .importers import open_client


def _table(con, client, name, pack, rows, sid, key=None):
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    con.execute('INSERT OR REPLACE INTO game_tables(client,name,kind,pack,columns,row_count,bytes,source_id) '
                'VALUES (?,?,?,?,?,?,?,?)', (client, name, 'zone', pack, json.dumps(cols), len(rows), None, sid))
    tid = con.execute('SELECT id FROM game_tables WHERE client=? AND name=?', (client, name)).fetchone()[0]
    con.execute('DELETE FROM table_rows WHERE table_id=?', (tid,))
    con.executemany('INSERT INTO table_rows VALUES (?,?,?,?)',
                    [(tid, i, str(r.get(key)) if key else None, json.dumps(r, ensure_ascii=False))
                     for i, r in enumerate(rows)])


def _r(v, n=2):
    return round(v, n)


def import_zones(con, log=print):
    import sys
    sys.path.insert(0, str(HUB))
    import zone_format
    for client in ('kotk1087', 'steam1315'):
        zones = con.execute("SELECT name, pack FROM assets WHERE client=? AND ext='zone' ORDER BY name",
                            (client,)).fetchall()
        if not zones:
            continue
        packs, _ = open_client(client)
        if packs is None:
            continue
        for row in zones:
            name, pack = row['name'], row['pack']
            try:
                data = packs.read(name)
                zone = zone_format.read(data)
            except Exception as error:          # a zone we cannot read is reported, not fatal
                log(f'{client} {name}: {error}')
                continue
            stem = name[:-5]
            sid = source(con, 'zone', f'{client} {name}', pack, client, f'ZONE v{zone["version"]}')
            _table(con, client, f'{stem}.zone:grid', pack, [dict(zone['grid'], version=zone['version'],
                                                                 unknown=zone['unknown'], bytes=len(data))], sid)
            _table(con, client, f'{stem}.zone:ecos', pack, [
                {'index': e['index'], 'name': e['name'], 'color_nx_map': e['color_nx_map'],
                 'spec_blend_ny_map': e['spec_blend_ny_map'], 'physics_material': e['physics_material'],
                 'detail_repeat': e['detail_repeat'], 'blend_strength': _r(e['blend_strength'], 3),
                 'floras': ', '.join(L['flora'] for L in e['layers']),
                 'layers': json.dumps([{k: (_r(v, 3) if isinstance(v, float) else v) for k, v in L.items()}
                                       for L in e['layers']])}
                for e in zone['ecos']], sid, key='index')
            _table(con, client, f'{stem}.zone:floras', pack, [
                {'name': f['name'], 'texture': f['texture'], 'model': f['model'], 'flag': f['flag'],
                 'values': ' '.join(f'{v:g}' for v in f['values'])} for f in zone['floras']], sid, key='name')
            actors = []
            for obj in zone['objects']:
                rows = obj['instances']
                xs = [r[0][0] for r in rows] or [0]
                zs = [r[0][2] for r in rows] or [0]
                ys = [r[0][1] for r in rows] or [0]
                actors.append({'actor': obj['actor'], 'count': obj['count'],
                               'render_distance': _r(obj['render_distance'], 1),
                               'x_min': _r(min(xs), 1), 'x_max': _r(max(xs), 1), 'z_min': _r(min(zs), 1),
                               'z_max': _r(max(zs), 1), 'y_min': _r(min(ys), 1), 'y_max': _r(max(ys), 1),
                               'scaled': sum(1 for r in rows if r[2][:3] != [1.0, 1.0, 1.0]),
                               'with_params': sum(1 for r in rows if r[7] or r[8] or r[10]),
                               'first_id': rows[0][3] if rows else None})
            actors.sort(key=lambda a: -a['count'])
            _table(con, client, f'{stem}.zone:actors', pack, actors, sid, key='actor')
            _table(con, client, f'{stem}.zone:decals', pack, [
                {'name': d['name'], 'x': _r(d['position'][0]), 'y': _r(d['position'][1]), 'z': _r(d['position'][2]),
                 'rotation': ' '.join(f'{v:.4g}' for v in d['rotation'][:3]), 'id': d['id'],
                 'normal': ' '.join(f'{v:.4g}' for v in d['normal'][:3])} for d in zone['decals']], sid, key='name')
            s = zone_format.summary(zone)
            log(f"{client} {name}: v{s['version']}, {s['ecos']} ecos, {s['floras']} floras, {s['actors']} actors / "
                f"{s['instances']} instances, {s['lights']} lights, {s['decals']} decals")
