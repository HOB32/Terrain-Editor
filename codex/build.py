"""Build (or refresh) the codex database from every source we have.

    py -3 -m codex.build                 everything
    py -3 -m codex.build packets tables  only some parts (see PARTS)

The database lands in <hub data root>/codex/codex.db (CODEX_DB overrides). Each part replaces
its own rows, so re-running is safe and a part can be refreshed on its own.
"""
from __future__ import annotations

import sys
import time

from . import db, effects, importers, knowledge, packets, gameplay, steam1315, zones

PARTS = ('packets', 'registry', 'tables', 'zones', 'server', 'captures', 'notes', 'tools', 'steam')


def build(parts=PARTS, log=print):
    con = db.connect()
    t0 = time.time()
    with con:
        if 'packets' in parts:
            importers.import_h1emu_packets(con, log)
        if 'registry' in parts:
            knowledge.import_registries(con, log)
        if 'tables' in parts:
            for client in ('kotk1087', 'steam1315'):
                got = importers.import_assets(con, client, log)
                if got:
                    sid, packs, names = got
                    importers.import_tables(con, client, packs, names, log)
            effects.import_effect_links(con, log)
        if 'zones' in parts:
            zones.import_zones(con, log)
        if 'server' in parts:
            gameplay.import_server_data(con, log)
        if 'tables' in parts or 'server' in parts:
            gameplay.import_labels(con, log)
        if 'registry' in parts:
            packets.import_1315(con, log)
        if 'captures' in parts:
            packets.import_captures(con, log)
        if {'packets', 'registry', 'captures'} & set(parts):
            packets.grade_1087(con, log)
        if 'notes' in parts:
            knowledge.import_notes(con, log)
        if 'tools' in parts:
            gameplay.import_tools(con, log)
        # the Steam client (Z1BR new): layouts, Lua API, commands, UI, install files, UI Lua, captures.
        # After 'registry' (it rebuilds the 1315 packet rows the layouts hang on) and 'notes'.
        if 'steam' in parts:
            steam1315.import_all(con, log)
        elif 'registry' in parts:
            steam1315.import_layouts(con, log)
        db.rebuild_search(con)
    counts = {t: con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
              for t in ('packets', 'packet_fields', 'opcode_map', 'rva', 'game_tables', 'table_rows', 'ids',
                        'assets', 'captures', 'notes', 'tools', 'search')}
    log(f'codex built in {time.time() - t0:.0f}s at {db.db_path()}: {counts}')
    return counts


if __name__ == '__main__':
    build(tuple(sys.argv[1:]) or PARTS)
