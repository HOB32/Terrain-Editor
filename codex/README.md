# Codex: what we know about the game, in one database

The codex pulls together everything the hub has decoded about the two Z1BR clients: packets, packet
ids, game tables, ids and names, pack contents, client addresses, captured traffic, notes and the
third-party tools. It lives in one SQLite file so the hub, scripts and people all query the same
facts.

| Client id   | What                                 | Zone protocol         | Packs  |
|-------------|--------------------------------------|-----------------------|--------|
| `kotk1087`  | Z1BR, KotK depot 0.23.4 (2017)       | ClientProtocol_1087   | .pack  |
| `steam1315` | Z1BR (new), Steam 1.0.326.439939     | ClientProtocol_1315   | .pack2 |
| `js1080`    | h1emu reference (Just Survive 2016)  | ClientProtocol_1080   |        |
| `h1z1_860`  | h1emu reference (H1Z1 2015)          | ClientProtocol_860    |        |
| `h1emu`     | h1emu server data (data/2016)        |                       |        |

## Build

```
py -3 -m codex.build                 # everything, ~25 s
py -3 -m codex.build packets captures  # only some parts
```

The DB is written to `<data root>/codex/codex.db` (same data root as the rest of the hub), or to
`CODEX_DB` if that is set. It is a cache: delete it and rebuild at any time. The hub page has a
Rebuild button too.

| Part       | Source                                                                    |
|------------|---------------------------------------------------------------------------|
| `packets`  | h1emu packet tables (dumped via `dump_h1emu.cjs`) + derived 1087 table, graded |
| `registry` | each exe's own packet registration (1087 json, `packet-registry1315.json`), decoder/handler addresses, the 1315 list |
| `tables`   | caret `.txt` tables and `*Definitions.xml` from both clients' packs, the pack file list, composite effect links (`ActorCompositeEffectDefinitions.xml:links`: each FX/SOUND/LIGHT/DECAL/... entry resolved to its target) |
| `zones`    | every `.zone` of both clients through `zone_format.py`: `<Zone>.zone:grid / ecos / floras / actors / decals` |
| `server`   | h1emu `data/2016` (weapons, fire modes, items, loot, zone data, weather), `enums.ts`, locale names |
| `captures` | `%LOCALAPPDATA%/z1br-launcher/logs/*-packets.json`, decoded                |
| `notes`    | memory notes, PROTOCOL-NOTES, READMEs, FORMAT.md, RVA comments in code     |
| `tools`    | `tools.json` (third-party research)                                        |
| `steam`    | the Steam client (Z1BR new, `steam1315.py`): 1315 packet layouts (`data/steam1315/layouts.json` + `emulated_layouts.json`), the Lua API (C++ functions exposed to Lua, with addresses), the client command table and its help text, new-UI widgets, every .gfx movie's ActionScript bindings and `EVENT_*` game events, key bindings, `ClientConfig.ini`, `Lighting.txt`, the UI Lua source (as notes) and packets captured from `z1br_new/server/state` sessions |

## Packet grades (ClientProtocol_1087)

A packet's status is the strongest evidence we have for it:

- `layout-verified`: `launcher/debugger/re/audit.py` ran our bytes through the client's own decoder and
  every byte was read (`audit_results.json`).
- `captured`: a real session carried it and the codex decoder read it with nothing left over.
- `client-registered`: the client's registrar knows the name, so the id is right, but the layout is unproven.
- `reference`: only in h1emu's 1080 table.
- `dropped`: removed by `protocol1087.js`.

ClientProtocol_1315 has no public table. Its packets are listed from the client registry, and a packet
is `hand-written` when a `z1br_new/server/*1315.cjs` file builds its wire bytes (`new Writer(0x9b).uint8(0x24)`).
Layouts recovered from the client's own readers (`codex/data/steam1315/*.json`) add field tables:
`layout-verified` (proven and sent by our server) or `emulated` (the reader run in an emulator).
`codex/data/steam1315/` is distilled from static reverse engineering; keep it in the repo, it is not rebuilt.

## Decode packets

```
node codex/decode_packet.cjs kotk1087 <hex>
echo {"client":"kotk1087","hex":"..."} | node codex/decode_packet.cjs --stdin
```

The clients are `kotk1087` (the exact table the launcher server speaks), `js1080`, `h1z1_860`, `login11` and
`login9`. The output has the name, opcode, bytes consumed, leftover and the decoded data. Leftover bytes
mean the real layout is longer than the table. That is the place to look.

## HTTP (asset_bridge)

`/codex/` is the page. `GET /api/codex/<name>` covers summary, search, packets, packet, tables, table,
ids, rva, notes, tools, captures and build. `POST /api/codex/decode` and `/api/codex/rebuild` are local only.

## Schema

`schema.sql` holds the tables: clients, sources, packets, packet_fields, opcode_map, rva, game_tables,
table_rows, ids, assets, notes, tools and captures. There is also a full-text index, `search(kind, client,
name, body, ref)`. Every row keeps a `source_id`, so any fact can be traced back to the file it came from.

## Third-party sources

`third_party/` (git-ignored) holds cloned references: Mandible, h1emu-map-data-extraction, psemu
forgelight-zone / forgelight-chunk and cnkdec. Their READMEs and format docs are imported as notes. The
prebuilt `cnkdec.exe` files in two of them are unverified binaries and are never run. What came out of them:

- `zone_format.py`: the whole H1Z1 zone (v5 KotK, v7 Steam) read and written byte for byte, including
  decals. Tested by `test_zone_format.py` on all six shipped zones.
- `test_lzham_codec.ReferenceLibrary`: our LZHAM decoder gives the same bytes as the real library on
  forgelight-chunk's reference chunks.
