"""Composite effects resolved: every <Effect> inside ActorCompositeEffectDefinitions.xml, with the
definition table its effectType points into and the target's name.

A composite is what a prop, a weapon, an area or a vehicle actually plays: e.g. EFX_Fire_Barrel =
FX 1320 + SOUND 6351. Lights, decals, particles and sounds are only ever reached through one, so
this table is how you find what switches a light on, or which composites a sound belongs to.
"""
from __future__ import annotations

import json
import re

from .db import source
from .importers import open_client

# effectType -> the definitions table (and ids namespace) its effectId indexes
TARGETS = {'FX': 'ActorFxDefinitions', 'SOUND': 'ActorSoundEmitterDefinitions',
           'DECAL': 'ActorDecalEmitterDefinitions', 'PARTICLE': 'ActorParticleEmitterDefinitions',
           'CAMERA': 'ActorCameraEffectDefinitions', 'LIGHT': 'ActorLightEmitterDefinitions',
           'MESH': 'ActorMeshEmitterDefinitions', 'MODELMATERIAL': 'ActorModelMaterialDefinitions',
           'MATERIALTYPETRIGGER': 'MaterialTypeTriggers'}

_DEF = re.compile(r'<EffectDefinition\b([^>]*)>(.*?)</EffectDefinition>', re.S)
_EFFECT = re.compile(r'<Effect\b([^>]*)>(.*?)</Effect>', re.S)
_ATTR = re.compile(r'(\w+)="([^"]*)"')


def links(text):
    """[(composite id, composite name, effect attrs, trigger attrs)] from the XML."""
    out = []
    for d in _DEF.finditer(text):
        da = dict(_ATTR.findall(d.group(1)))
        for e in _EFFECT.finditer(d.group(2)):
            ea = dict(_ATTR.findall(e.group(1)))
            t = re.search(r'<Trigger\b([^>]*)/?>', e.group(2))
            out.append((da.get('id'), da.get('name'), ea, dict(_ATTR.findall(t.group(1))) if t else {}))
    return out


def import_effect_links(con, log=print):
    for client in ('kotk1087', 'steam1315'):
        packs, _ = open_client(client)
        if packs is None or not packs.find('ActorCompositeEffectDefinitions.xml'):
            continue
        text = packs.read('ActorCompositeEffectDefinitions.xml').decode('utf-8', 'replace')
        names = {}
        for ns in set(TARGETS.values()):
            names[ns] = {r[0]: r[1] for r in con.execute('SELECT id, name FROM ids WHERE client=? AND namespace=?',
                                                         (client, ns))}
        rows, resolved = [], 0
        for cid, cname, ea, ta in links(text):
            kind = ea.get('effectType', '')
            ns = TARGETS.get(kind)
            try:
                tid = int(ea.get('effectId', ''))
            except ValueError:
                tid = None
            target = names.get(ns, {}).get(tid) if ns and tid is not None else None
            resolved += target is not None
            rows.append({'composite_id': cid, 'composite': cname, 'type': kind, 'target_id': tid,
                         'target': target, 'target_table': ns, 'trigger': ea.get('triggerName', ''),
                         'time': ta.get('time'), 'slot': ta.get('eventSlot'), 'scope': ea.get('contextScope')})
        sid = source(con, 'derived', f'{client} composite effect links', 'ActorCompositeEffectDefinitions.xml', client)
        name = 'ActorCompositeEffectDefinitions.xml:links'
        cols = list(rows[0]) if rows else []
        con.execute('INSERT OR REPLACE INTO game_tables(client,name,kind,pack,columns,row_count,bytes,source_id) '
                    'VALUES (?,?,?,?,?,?,?,?)', (client, name, 'derived', None, json.dumps(cols), len(rows), None, sid))
        tid = con.execute('SELECT id FROM game_tables WHERE client=? AND name=?', (client, name)).fetchone()[0]
        con.execute('DELETE FROM table_rows WHERE table_id=?', (tid,))
        con.executemany('INSERT INTO table_rows VALUES (?,?,?,?)',
                        [(tid, i, r['composite'], json.dumps(r)) for i, r in enumerate(rows)])
        by_type = {}
        for r in rows:
            by_type.setdefault(r['type'], [0, 0])
            by_type[r['type']][0] += 1
            by_type[r['type']][1] += r['target'] is not None
        log(f'{client} composite links: {len(rows)}, resolved {resolved} '
            + ', '.join(f'{k} {v[1]}/{v[0]}' for k, v in sorted(by_type.items())))
