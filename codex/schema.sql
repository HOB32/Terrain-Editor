-- The H1Z1 / Z1BR codex: everything learned about the game, as tables.
-- Built by codex/build.py from the sources in the repo, the clients' own packs and the
-- server data; every row says where it came from (source_id) and how sure it is (status).

PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS clients (
  id              TEXT PRIMARY KEY,      -- kotk1087, steam1315, js1080, h1z1_860
  label           TEXT NOT NULL,
  build           TEXT,                  -- client build string
  zone_protocol   TEXT,                  -- ClientProtocol_1087 ...
  login_protocol  TEXT,                  -- LoginUdp_11 ...
  pack_format     TEXT,                  -- pack (v1) | pack2
  notes           TEXT
);

CREATE TABLE IF NOT EXISTS sources (
  id          INTEGER PRIMARY KEY,
  kind        TEXT NOT NULL,             -- h1emu-packets, client-registry, re-notes, game-table, server-data, memory, capture, third-party
  name        TEXT NOT NULL,
  location    TEXT,                      -- path or URL
  client      TEXT,
  imported_at TEXT,
  notes       TEXT,
  UNIQUE(kind, name, client)
);

-- Packets: one row per (client/protocol, packet name).
CREATE TABLE IF NOT EXISTS packets (
  id          INTEGER PRIMARY KEY,
  protocol    TEXT NOT NULL,             -- ClientProtocol_1080, LoginUdp_11, ...
  client      TEXT,                      -- which client speaks it (NULL = emulator reference only)
  name        TEXT NOT NULL,             -- e.g. Character.AddEffectTagCompositeEffect
  family      TEXT,                      -- text before the first '.'
  opcode      INTEGER,                   -- as the server writes it (h1z1-server packet type)
  opcode_hex  TEXT,
  schema      TEXT,                      -- JSON field tree (h1z1-dataschema style)
  field_count INTEGER,
  status      TEXT,                      -- reference | client-registered | layout-verified | patched | unknown
  source_id   INTEGER REFERENCES sources(id),
  notes       TEXT,
  UNIQUE(protocol, name)
);
CREATE INDEX IF NOT EXISTS packets_opcode ON packets(protocol, opcode);

CREATE TABLE IF NOT EXISTS packet_fields (
  packet_id  INTEGER REFERENCES packets(id) ON DELETE CASCADE,
  path       TEXT NOT NULL,              -- data.position, items[].itemId ...
  ord        INTEGER NOT NULL,
  name       TEXT,
  type       TEXT,
  default_value TEXT,
  PRIMARY KEY (packet_id, path, ord)
);

-- What a client itself registers (names and ids read off its own registrar).
CREATE TABLE IF NOT EXISTS opcode_map (
  client     TEXT NOT NULL,
  name       TEXT NOT NULL,              -- client-side name (cPacketId...) or normalised
  family     TEXT,
  client_id  INTEGER,                    -- the client's own id value
  wire_hex   TEXT,                       -- bytes as sent on the wire, when known
  source_id  INTEGER REFERENCES sources(id),
  PRIMARY KEY (client, name)
);

-- Addresses in a client exe: decoders, handlers, functions, data.
CREATE TABLE IF NOT EXISTS rva (
  client     TEXT NOT NULL,
  rva        INTEGER NOT NULL,
  rva_hex    TEXT NOT NULL,
  kind       TEXT,                       -- decoder | handler | function | data | string | patch
  name       TEXT,
  note       TEXT,
  source_id  INTEGER REFERENCES sources(id),
  PRIMARY KEY (client, rva, source_id)
);

-- Client data tables (.txt caret tables and definition .xml files).
CREATE TABLE IF NOT EXISTS game_tables (
  id         INTEGER PRIMARY KEY,
  client     TEXT NOT NULL,
  name       TEXT NOT NULL,
  kind       TEXT,                       -- txt | xml
  pack       TEXT,                       -- the pack the client reads it from
  columns    TEXT,                       -- JSON list
  row_count  INTEGER,
  bytes      INTEGER,
  source_id  INTEGER REFERENCES sources(id),
  UNIQUE(client, name)
);
CREATE TABLE IF NOT EXISTS table_rows (
  table_id   INTEGER REFERENCES game_tables(id) ON DELETE CASCADE,
  ord        INTEGER NOT NULL,
  key        TEXT,                       -- first column / id attribute
  data       TEXT NOT NULL,              -- JSON object
  PRIMARY KEY (table_id, ord)
);
CREATE INDEX IF NOT EXISTS table_rows_key ON table_rows(table_id, key);

-- Ids across the game: items, models, effects, lights, particles, sounds, images, ...
CREATE TABLE IF NOT EXISTS ids (
  client     TEXT NOT NULL,
  namespace  TEXT NOT NULL,              -- item, model, composite_effect, particle, light, fx, sound, image, image_set, string, loot, weapon, ...
  id         INTEGER NOT NULL,
  name       TEXT,
  origin     TEXT,                       -- table the id came from
  extra      TEXT,                       -- JSON
  PRIMARY KEY (client, namespace, id)
);
CREATE INDEX IF NOT EXISTS ids_name ON ids(name);

-- Every asset in each client's packs.
CREATE TABLE IF NOT EXISTS assets (
  client     TEXT NOT NULL,
  name       TEXT NOT NULL,
  ext        TEXT,
  pack       TEXT,
  bytes      INTEGER,
  PRIMARY KEY (client, name)
);
CREATE INDEX IF NOT EXISTS assets_ext ON assets(client, ext);

-- Findings in prose: reverse-engineering notes, formats, decisions (memory, notes files).
CREATE TABLE IF NOT EXISTS notes (
  id         INTEGER PRIMARY KEY,
  client     TEXT,
  topic      TEXT,                       -- packets | formats | maps | gameplay | assets | ui | tools
  title      TEXT NOT NULL,
  body       TEXT NOT NULL,
  source_id  INTEGER REFERENCES sources(id)
);

-- Third-party tools and data sources (researched; downloaded only with permission).
CREATE TABLE IF NOT EXISTS tools (
  name       TEXT PRIMARY KEY,
  url        TEXT,
  owner      TEXT,
  license    TEXT,
  offers     TEXT,
  targets    TEXT,
  status     TEXT,                       -- researched | downloaded | integrated | rejected
  notes      TEXT
);

-- Real packets from our servers' sessions, decoded with the codex tables.
CREATE TABLE IF NOT EXISTS captures (
  id         INTEGER PRIMARY KEY,
  client     TEXT NOT NULL,
  session    TEXT,                       -- capture file
  name       TEXT,                       -- name the server recorded
  hex        TEXT NOT NULL,
  decoded_as TEXT,                       -- name the decoder resolved
  consumed   INTEGER,
  length     INTEGER,
  leftover   INTEGER,
  status     TEXT,                       -- ok | leftover | error | raw
  data       TEXT                        -- decoded JSON
);

-- One search box over all of it.
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(kind, client, name, body, ref UNINDEXED, tokenize = 'unicode61');
