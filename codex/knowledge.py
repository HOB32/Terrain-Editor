"""Importers for what the clients themselves register and what we have written down:
packet registries, dispatcher maps, reverse-engineering notes and the addresses in them."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .db import HUB, source

MEMORY = Path.home() / '.claude' / 'projects' / 'C--Users-Respr-OneDrive-Desktop-Projects-h1z1-devhub' / 'memory'
IMAGE_BASE = 0x140000000


# ------------------------------------------------------------------ the clients' own registries
def import_registries(con, log=print):
    """Every packet each client registers, with the bytes it expects on the wire."""
    n = 0
    path = HUB / 'launcher' / 'server' / 'data' / 'client_packet_ids_1087.json'
    if path.is_file():
        sid = source(con, 'client-registry', 'H1Z1.exe packet registrar 0xadd2e0', path, 'kotk1087',
                     'client id packs the wire bytes as b0<<8 | b2<<16 | b1<<24 (protocol1087.js)')
        con.execute('DELETE FROM opcode_map WHERE client=?', ('kotk1087',))
        for cid, family, sub in json.loads(path.read_text()):
            if not family:
                continue
            wire = [(cid >> 8) & 0xFF, (cid >> 24) & 0xFF, (cid >> 16) & 0xFF]
            fam = re.sub(r'^.*cPacketId', '', family).removesuffix('Base')
            name = f"{fam}.{re.sub(r'^.*(PacketId|Packet)', '', sub)}" if sub else fam
            used = wire[:1] if not sub else (wire[:2] if not wire[2] else wire)
            con.execute('INSERT OR REPLACE INTO opcode_map VALUES (?,?,?,?,?,?)',
                        ('kotk1087', name, family, cid, bytes(used).hex(), sid))
            n += 1
    path = HUB / 'z1br_new' / 'server' / 'packet-registry1315.json'
    if path.is_file():
        reg = json.loads(path.read_text())
        sid = source(con, 'client-registry', 'H1Z1.exe (Steam 1315) packet registration table', path, 'steam1315',
                     'registryId packs the family byte (bits 8-15) and subtype byte (bits 24-31) - packet-names1315.cjs')
        con.execute('DELETE FROM opcode_map WHERE client=?', ('steam1315',))
        for p in reg['packets']:
            try:
                rid = int(p['registryId'], 16)
            except (TypeError, ValueError, KeyError):
                continue
            family, sub = (rid >> 8) & 0xFF, (rid >> 24) & 0xFF
            fam = re.sub(r'^.*cPacketId', '', p.get('name') or '').removesuffix('Base')
            subname = re.sub(r'^c\w*?Packet(Id)?', '', p.get('subtype') or '') if p.get('subtype') else ''
            name = f'{fam}.{subname}' if subname else fam
            wire = bytes([family, sub]) if p.get('subtype') else bytes([family])
            con.execute('INSERT OR REPLACE INTO opcode_map VALUES (?,?,?,?,?,?)',
                        ('steam1315', name, p.get('name'), rid, wire.hex(), sid))
            if p.get('registrationAddress'):
                va = int(p['registrationAddress'], 16) - IMAGE_BASE
                con.execute('INSERT OR REPLACE INTO rva VALUES (?,?,?,?,?,?,?)',
                            ('steam1315', va, f'0x{va:x}', 'registration', name,
                             f"{p.get('name')} / {p.get('subtype')}", sid))
            n += 1
    path = HUB / 'launcher' / 'debugger' / 're' / 'decoders_top.json'
    if path.is_file():
        sid = source(con, 're-notes', 'zone dispatcher 0x3fe560 opcode map', path, 'kotk1087')
        for op, e in json.loads(path.read_text()).items():
            case = int(e['case'], 16)
            con.execute('INSERT OR REPLACE INTO rva VALUES (?,?,?,?,?,?,?)',
                        ('kotk1087', case, f'0x{case:x}', 'handler', f'zone opcode {op}',
                         f"{e.get('kind')} case; calls {', '.join(e.get('calls', [])[:4])}", sid))
    log(f'registries: {n} client packet ids')
    return n


# ------------------------------------------------------------------ notes and addresses
RVA_RE = re.compile(r'(?<![0-9a-zA-Z_])(0x1?[0-9a-fA-F]{5,9})(?![0-9a-zA-Z_])')


def _client_of(path, text):
    s = f'{path} {text[:4000]}'.lower()
    if 'z1br_new' in s or 'br1315' in s or 'clientprotocol_1315' in s or 'steam h1z1 client' in s:
        return 'steam1315'
    return 'kotk1087'


def _topic(title, body):
    s = f'{title} {body[:600]}'.lower()
    for topic, words in (('packets', ('packet', 'opcode', 'protocol', 'decoder')),
                         ('maps', ('zone', 'terrain', 'map', 'cnk', 'areas')),
                         ('assets', ('pack', 'dds', 'adr', 'dme', 'texture', 'model')),
                         ('ui', ('menu', 'hud', 'gfx', 'screen')),
                         ('gameplay', ('weapon', 'loot', 'vehicle', 'combat', 'weather', 'skin'))):
        if any(w in s for w in words):
            return topic
    return 'general'


def _sections(text, level):
    parts, title, buf = [], None, []
    for line in text.splitlines():
        if line.startswith(level):
            if buf:
                parts.append((title, '\n'.join(buf).strip()))
            title, buf = line[len(level):].strip(), []
        else:
            buf.append(line)
    if buf:
        parts.append((title, '\n'.join(buf).strip()))
    return [(t or 'Introduction', b) for t, b in parts if b]


def _add_rvas(con, client, text, sid, title):
    n = 0
    for line in text.splitlines():
        for m in RVA_RE.finditer(line):
            v = int(m.group(1), 16)
            if v >= IMAGE_BASE:
                v -= IMAGE_BASE
            if not 0x1000 <= v < 0x5000000:
                continue
            con.execute('INSERT OR IGNORE INTO rva VALUES (?,?,?,?,?,?,?)',
                        (client, v, f'0x{v:x}', 'noted', title[:80], line.strip()[:300], sid))
            n += 1
    return n


def import_notes(con, log=print):
    con.execute("DELETE FROM notes WHERE source_id IS NULL OR source_id NOT IN (SELECT id FROM sources WHERE kind='steam1315')")
    con.execute("DELETE FROM rva WHERE kind='noted'")
    docs = [('memory', p, None) for p in sorted(MEMORY.glob('*.md')) if p.name != 'MEMORY.md']
    for rel in ('z1br_new/server/PROTOCOL-NOTES.md', 'launcher/debugger/re/README.md', 'lzham/FORMAT.md',
                'z1br_new/README.md', 'codex/README.md'):
        docs.append(('re-notes', HUB / rel, '## '))
    n_notes = n_rva = 0
    for kind, p, level in docs:
        if not p.is_file():
            continue
        text = p.read_text(encoding='utf-8', errors='replace')
        client = _client_of(p, text)
        sid = source(con, kind, p.name, p, client)
        if level:
            sections = [(f'{p.stem}: {t}', b) for t, b in _sections(text, level)]
        else:
            m = re.search(r'^description:\s*"?(.+?)"?\s*$', text, re.M)
            sections = [(m.group(1) if m else p.stem, text)]
        for title, body in sections:
            con.execute('INSERT INTO notes(client,topic,title,body,source_id) VALUES (?,?,?,?,?)',
                        (client, _topic(title, body), title[:300], body, sid))
            n_notes += 1
            n_rva += _add_rvas(con, client, body, sid, title)
    for rel in ('launcher/server/protocol1087.js', 'launcher/server/zoneserver.js', 'launcher/server/loginserver.js',
                'launcher/server/season.js', 'season_build.py', 'z1br_build.py'):
        p = HUB / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding='utf-8', errors='replace')
        body = '\n'.join(l.strip().lstrip('/#').strip() for l in text.splitlines()
                         if l.strip().startswith(('//', '#')) or re.search(r'0x[0-9a-f]{5,}', l))
        sid = source(con, 're-notes', p.name, p, 'kotk1087')
        con.execute('INSERT INTO notes(client,topic,title,body,source_id) VALUES (?,?,?,?,?)',
                    ('kotk1087', 'packets', f'{p.name}: code notes', body, sid))
        n_notes += 1
        n_rva += _add_rvas(con, 'kotk1087', body, sid, p.name)
    # module docstrings of the format code: what each file format is, as decoded
    import ast
    for rel in ('zone_format.py', 'zone_build.py', 'pack_slots.py', 'lzham/container.py', 'codex/zones.py'):
        p = HUB / rel
        if not p.is_file():
            continue
        doc = ast.get_docstring(ast.parse(p.read_text(encoding='utf-8', errors='replace')))
        if doc:
            sid = source(con, 'format-notes', p.name, p, None)
            con.execute('INSERT INTO notes(client,topic,title,body,source_id) VALUES (?,?,?,?,?)',
                        (None, _topic(p.name, doc), f'{p.name}: format', doc, sid))
            n_notes += 1
    # third-party docs (third_party/, cloned with permission): format write-ups and READMEs
    third = HUB / 'third_party'
    for p in sorted(list(third.glob('*/README.md')) + list(third.glob('*/docs/*.md'))):
        text = p.read_text(encoding='utf-8', errors='replace')
        repo = p.relative_to(third).parts[0]
        sid = source(con, 'third-party', f'{repo}/{p.name}', p, None)
        con.execute('INSERT INTO notes(client,topic,title,body,source_id) VALUES (?,?,?,?,?)',
                    (None, _topic(p.name, text), f'{repo}: {p.stem}', text[:200000], sid))
        n_notes += 1
    log(f'notes: {n_notes}, addresses noted: {n_rva}')
    return n_notes
