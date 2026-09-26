#!/usr/bin/env python3
"""
pack2editor.py - browser-based asset reverse-engineering workbench for Forgelight .pack2 archives
(H1Z1, PlanetSide 2).

Usage:
  python pack2editor.py <archive.pack2 | folder> [more...] [--port 8765] [--no-browser]

Folders are scanned for *.pack2 (non-recursive); archives inside a folder are loaded lazily when
first opened in the UI.  Opens http://127.0.0.1:<port>/ in your browser.  Everything is local.

Editing model: changes (replace / add / delete / rename / text, table and JSON edits) are held in
memory per archive until you press Save.  Save rewrites the archive and keeps the previous version as
<name>.pack2.bak.  Every staged change and every save is appended to pack2_journal.json next to this
script; per-asset notes and to-do status live in pack2_notes.json.
"""
import argparse
import difflib
import shutil
import json
import os
import re
import struct
import sys
import threading
import signal
import subprocess
import time
from pathlib import Path
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pack1tool as p1  # noqa: E402
import pack2tool as p  # noqa: E402
import pack2formats as fmts  # noqa: E402
import pack2catalog as cat  # noqa: E402
import pack2pe as pe  # noqa: E402
import skinmaker  # noqa: E402
import steam_paths  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
# data-root.txt beside the code is synced by OneDrive to every PC, so a drive
# letter chosen on one machine was forced on all of them. The pointer written
# now lives in this machine's profile; the shared one is only read as a fallback.
SHARED_DATA_POINTER = os.path.join(HERE, "data-root.txt")
DATA_POINTER = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "h1z1-devhub", "data-root.txt")
LOCAL_DATA_DEFAULT = os.path.join(os.path.expanduser("~"), "h1z1-devhub-data")


def data_root():
    """Where the hub keeps projects, caches and builds - not where its code lives.

    The two were the same directory, so everything the hub produced landed on
    the system drive beside the source: extraction snapshots, build output and a
    project file that embeds texture pixels, with a compressed copy kept on
    every save. That reached 14 GB and left the system drive with no room to
    write the next save, which is the one file that cannot be regenerated. The
    location is a pointer file beside the code, or H1Z1_DEVHUB_DATA, so it
    survives restarts and the launcher without a flag having to be remembered.
    """
    chosen = (os.environ.get("H1Z1_DEVHUB_DATA") or "").strip()
    for pointer_file in (DATA_POINTER, SHARED_DATA_POINTER):
        if chosen:
            break
        try:
            with open(pointer_file, encoding="utf-8") as pointer:
                chosen = pointer.read().strip()
        except OSError:
            chosen = ""
    if chosen:
        chosen = os.path.abspath(os.path.expandvars(os.path.expanduser(chosen)))
        try:
            os.makedirs(chosen, exist_ok=True)
            return chosen
        except OSError as error:
            # Usually the shared pointer naming a drive another PC has. Keep the
            # data off the OneDrive code folder anyway: it grows to many GB.
            print(f"Data root {chosen} is not available on this PC ({error}).", flush=True)
    try:
        os.makedirs(LOCAL_DATA_DEFAULT, exist_ok=True)
        # remembered for this PC only, so the notice above is shown once
        os.makedirs(os.path.dirname(DATA_POINTER), exist_ok=True)
        with open(DATA_POINTER, "w", encoding="utf-8") as pointer:
            pointer.write(LOCAL_DATA_DEFAULT + chr(10))
    except OSError:
        return HERE
    return LOCAL_DATA_DEFAULT


DATA = data_root()
IMAGE_EXTS = {"dds", "tga", "png", "jpg", "jpeg", "bmp", "gif", "webp"}
TEXT_EXTS = {"txt", "xml", "adr", "lua", "ini", "json", "csv", "cfg", "def",
             "html", "htm", "tsv", "h", "fx", "hlsl", "vs", "ps", "log", "md"}
BINARY_EXTS = {"fxd", "zone", "srt", "eco", "cnk", "cdt", "dme", "dma", "dmv", "gfx", "apx", "mrn", "lzham", "cel", "tome", "ctg_pc"}
DEFAULT_EXTRACT_DIR = os.path.join(os.path.expanduser("~"), "Documents", "pack2_extracted")
# Current client: .pack2. PS3-era builds: .pack, .pack0, .pack1 … Which one a file
# actually is gets decided by its header, not by this pattern.
PACK_NAME = re.compile(r"\.pack\d*$", re.I)
NOTES_FILE = os.path.join(HERE, "pack2_notes.json")
JOURNAL_FILE = os.path.join(HERE, "pack2_journal.json")
MATERIAL_XML_LOADED = False
REF_RE = re.compile(rb"[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*\.(?:adr|dme|dmv|dma|dds|png|tga|jpg|gfx|xml|txt|apx|mrn|srt|fxd|cdt|zone|lua|cnk|eco|wav|ogg|fsb|bnk|swf)", re.I)


def sniff_kind(name, head):
    ext = (name or "").rsplit(".", 1)[-1].lower() if name and "." in name else ""
    if ext in IMAGE_EXTS or head[:4] in (b"DDS ", b"\x89PNG") or head[:3] == b"\xff\xd8\xff":
        return "image"
    if ext in BINARY_EXTS:
        return "bin"
    if ext in TEXT_EXTS:
        return "text"
    sample = head[:512]
    if not sample:
        return "bin"
    if sample.startswith(b"\xef\xbb\xbf"):
        sample = sample[3:]
    try:
        s = sample.decode("utf-8")
    except UnicodeDecodeError:
        return "bin"
    if all(ch >= " " or ch in "\t\r\n" for ch in s):
        return "text"
    return "bin"


def peek_payload(raw, n=512):
    if p.is_compressed(raw):
        import zlib
        try:
            return zlib.decompressobj().decompress(raw[8:], n)
        except zlib.error:
            return b""
    return raw[:n]


# ---------------------------------------------------------------- persistent side files
def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


NOTES = _load_json(NOTES_FILE, {})
JOURNAL = _load_json(JOURNAL_FILE, [])
JLOCK = threading.Lock()
Z1BR_JOBS = {}                      # Skin Maker's Z1BR builds, by job id
Z1BR_JOBS_LOCK = threading.Lock()


def journal(archive, action, asset=None, detail=None, **extra):
    with JLOCK:
        JOURNAL.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "archive": archive.name if archive else None,
                        "path": archive.path if archive else None, "action": action, "asset": asset, "detail": detail, **extra})
        _save_json(JOURNAL_FILE, JOURNAL[-5000:])


def ensure_material_xml(archive):
    global MATERIAL_XML_LOADED
    if MATERIAL_XML_LOADED:
        return True
    h = p.name_hash("materials_3.xml")
    candidates = [a for a in STATE.archives if a.loaded]
    folder = os.path.dirname(archive.path)
    for fn in os.listdir(folder) if os.path.isdir(folder) else []:
        if fn.lower().startswith("data_") and fn.lower().endswith(".pack2"):
            candidates.extend(STATE.add_path(os.path.join(folder, fn)))
    for a in candidates:
        try:
            a.load()
            if h in a.entries:
                MATERIAL_XML_LOADED = fmts.load_material_xml(a.get_data(h)) > 0
                return MATERIAL_XML_LOADED
        except Exception:  # noqa: BLE001
            continue
    return False


# ---------------------------------------------------------------- archive model
class Archive:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.name = os.path.basename(path)
        self.loaded = False
        self.lock = threading.RLock()
        self.entries = {}
        self.edits = {}
        self.deleted = set()
        self.name_order = []
        self.unknown = p.ALIGN
        self.checksum = b"\0" * 16
        self.nl_entry = None
        self.version = 2
        self.read_only = False
        self.aliases = None
        self.catalog = None
        self.refs = None
        self.refs_building = False

    def _writable(self):
        if self.read_only:
            raise ValueError(f'{self.name} is a first-generation .pack archive. The workbench reads and rips '
                             f'those; it does not write them. Reading is confirmed against real archives, but '
                             f'nothing this tool repacks has ever been handed back to the game to load.')

    def load(self):
        with self.lock:
            if self.loaded:
                return
            with open(self.path, 'rb') as probe:
                if probe.read(4) != b'PAK\x01':
                    return self._load_pack1()
            info = p.read_archive(self.path)
            self.unknown = info["unknown"]
            self.checksum = bytes.fromhex(info["checksum"])
            self.entries, self.edits, self.deleted = {}, {}, set()
            self.aliases = self.catalog = self.refs = None
            with open(self.path, "rb") as f:
                self.name_order = p.load_names(f, info["entries"])
                names = {p.name_hash(n): n for n in self.name_order}
                for e in info["entries"]:
                    f.seek(e["offset"])
                    raw_head = f.read(min(e["length"], 4096))
                    comp = p.is_compressed(raw_head)
                    usize = struct.unpack(">I", raw_head[4:8])[0] if comp else e["length"]
                    h = e["hash"]
                    name = p.NAMELIST if h == p.NAMELIST_HASH else names.get(h)
                    head = peek_payload(raw_head, 512)
                    ent = {"hash": h, "name": name, "offset": e["offset"], "length": e["length"],
                           "zip_flag": e["zip_flag"], "data_hash": e["data_hash"], "compressed": comp, "usize": usize,
                           "kind": sniff_kind(name, head), "magic": head[:4]}
                    self.entries[h] = ent
                    if h == p.NAMELIST_HASH:
                        self.nl_entry = ent
            self.loaded = True

    def _load_pack1(self):
        """The older PS3-era container: names stored as text, payloads uncompressed.

        Entries are keyed by the pack2 name hash so every screen in the workbench
        keeps working unchanged; for this format the stored name is what matters
        and the hash is only a handle.
        """
        info = p1.read_archive(self.path)
        self.version, self.read_only = 1, True
        self.unknown, self.checksum = 0, b'\0' * 16
        self.entries, self.edits, self.deleted = {}, {}, set()
        self.aliases = self.catalog = self.refs = None
        self.name_order = [e['name'] for e in info['entries']]
        with open(self.path, 'rb') as f:
            for e in info['entries']:
                f.seek(e['offset'])
                head = f.read(min(e['length'], 512))
                h = p.name_hash(e['name'])
                self.entries[h] = {'hash': h, 'name': e['name'], 'offset': e['offset'], 'length': e['length'],
                                   'zip_flag': 0, 'data_hash': e['crc'], 'compressed': False,
                                   'usize': e['length'], 'kind': sniff_kind(e['name'], head), 'magic': head[:4]}
        self.loaded = True

    def current(self):
        out = []
        for h, e in self.entries.items():
            if h in self.edits:
                continue
            d = dict(e)
            d["state"] = "deleted" if h in self.deleted else ""
            out.append(d)
        for h, ed in self.edits.items():
            out.append({"hash": h, "name": ed["name"], "offset": 0, "length": len(ed["data"]), "zip_flag": ed["zip_flag"],
                        "data_hash": 0, "compressed": ed["compressed"], "usize": len(ed["data"]),
                        "kind": sniff_kind(ed["name"], ed["data"][:512]), "magic": ed["data"][:4],
                        "state": "new" if ed.get("new") else "modified"})
        return out

    def to_json(self, e):
        note = NOTES.get(self.note_key(e["name"], e["hash"]))
        return {"h": f"{e['hash']:016x}", "name": e["name"], "off": e["offset"], "stored": e["length"], "size": e["usize"],
                "flag": e["zip_flag"], "zip": e["compressed"], "crc": e["data_hash"], "kind": e["kind"],
                "magic": e["magic"].decode("latin-1"), "state": e.get("state", ""),
                "note": note["note"] if note else "", "status": note["status"] if note else ""}

    def note_key(self, name, h):
        return f"{self.name}|{name or ('%016x' % h)}"

    def get_data(self, h):
        if h in self.edits:
            return self.edits[h]["data"]
        e = self.entries.get(h)
        if e is None:
            raise KeyError(f"asset {h:016x} not in {self.name}")
        with open(self.path, "rb") as f:
            return p1.read_asset(f, e) if self.version == 1 else p.read_asset(f, e)

    def display_name(self, h):
        if h in self.edits:
            return self.edits[h]["name"]
        e = self.entries.get(h)
        return e["name"] if e else None

    def _template_flag(self, compressed):
        for e in self.entries.values():
            if e["compressed"] == compressed and e["hash"] != p.NAMELIST_HASH:
                return e["zip_flag"]
        return 0x01 if compressed else 0x00

    # -- edits (each is journaled)
    def replace(self, h, data, how="replace"):
        self._writable()
        with self.lock:
            before = self.entries[h]["usize"] if h in self.entries else None
            if h in self.edits:
                self.edits[h]["data"] = data
            else:
                e = self.entries[h]
                self.deleted.discard(h)
                self.edits[h] = {"name": e["name"], "data": data, "compressed": e["compressed"], "zip_flag": e["zip_flag"], "new": False}
            journal(self, how, self.display_name(h), f"{before} -> {len(data)} bytes")
            self.refs = None

    def add(self, name, data, compress=True):
        self._writable()
        name = name.replace("\\", "/").strip("/")
        h = p.name_hash(name)
        with self.lock:
            if h in self.entries and h not in self.deleted:
                self.replace(h, data)
                return h
            self.deleted.discard(h)
            self.edits[h] = {"name": name, "data": data, "compressed": compress, "zip_flag": self._template_flag(compress), "new": h not in self.entries}
            journal(self, "add", name, f"{len(data)} bytes, {'zipped' if compress else 'raw'}")
            return h

    def delete(self, hashes):
        self._writable()
        with self.lock:
            for h in hashes:
                if h == p.NAMELIST_HASH:
                    continue
                nm = self.display_name(h)
                self.edits.pop(h, None)
                if h in self.entries:
                    self.deleted.add(h)
                journal(self, "delete", nm)

    def rename(self, h, new_name):
        self._writable()
        new_name = new_name.replace("\\", "/").strip("/")
        with self.lock:
            old = self.display_name(h)
            data = self.get_data(h)
            comp = self.edits[h]["compressed"] if h in self.edits else self.entries[h]["compressed"]
            zf = self.edits[h]["zip_flag"] if h in self.edits else self.entries[h]["zip_flag"]
            self.edits.pop(h, None)
            if h in self.entries:
                self.deleted.add(h)
            nh = p.name_hash(new_name)
            self.deleted.discard(nh)
            self.edits[nh] = {"name": new_name, "data": data, "compressed": comp, "zip_flag": zf, "new": nh not in self.entries}
            journal(self, "rename", old, f"-> {new_name}")
            return nh

    def revert(self, hashes):
        self._writable()
        with self.lock:
            for h in hashes:
                self.edits.pop(h, None)
                self.deleted.discard(h)
                journal(self, "revert", self.display_name(h))

    def set_compressed(self, h, compressed):
        self._writable()
        with self.lock:
            if h not in self.edits:
                self.replace(h, self.get_data(h), "recompress")
            self.edits[h]["compressed"] = compressed
            self.edits[h]["zip_flag"] = p.flag_for(compressed, self.edits[h]["zip_flag"])

    def pending(self):
        return len(self.edits) + len(self.deleted)

    def save(self, out_path=None):
        self._writable()
        with self.lock:
            out_path = os.path.abspath(out_path or self.path)
            in_place = os.path.normcase(out_path) == os.path.normcase(self.path)
            tmp = out_path + ".tmp"
            names, seen = [], set()
            for n in self.name_order:
                h = p.name_hash(n)
                if h in self.entries and h not in self.deleted and (h not in self.edits or self.edits[h]["name"] == n):
                    names.append(n)
                    seen.add(h)
            for h, ed in self.edits.items():
                if ed["name"] and h not in seen and h != p.NAMELIST_HASH:
                    names.append(ed["name"])
                    seen.add(h)
            changed = [self.display_name(h) for h in self.edits] + [self.entries[h]["name"] for h in self.deleted]

            def gen():
                with open(self.path, "rb") as f:
                    for h, e in self.entries.items():
                        if h in self.deleted or h in self.edits or h == p.NAMELIST_HASH:
                            continue
                        yield (h, p.read_asset(f, e), e["compressed"], e["zip_flag"])
                for h, ed in self.edits.items():
                    if h != p.NAMELIST_HASH:
                        yield (h, ed["data"], ed["compressed"], ed["zip_flag"])
                nl = self.nl_entry
                comp = nl["compressed"] if nl else True
                yield (p.NAMELIST_HASH, p.build_namelist(names), comp, nl["zip_flag"] if nl else p.flag_for(comp))

            file_len, count = p.write_archive(tmp, gen(), self.unknown, self.checksum)
            backup = None
            if in_place:
                backup = self.path + ".bak"
                if os.path.exists(backup):
                    os.remove(backup)
                os.replace(self.path, backup)
                os.replace(tmp, self.path)
                self.loaded = False
                self.load()
            else:
                os.replace(tmp, out_path)
            journal(self, "save", None, f"{count} assets, {file_len} bytes -> {out_path}", backup=backup, changed=changed[:200])
            return {"path": out_path, "bytes": file_len, "count": count, "backup": backup}

    # -- derived indexes
    def build_catalog(self):
        if self.catalog is not None:
            return self.catalog
        out = {}
        for e in self.current():
            if e["state"] == "deleted" or e["hash"] == p.NAMELIST_HASH:
                continue
            key = f"{e['hash']:016x}"
            if e["kind"] != "text":
                out[key] = cat.categorize_asset(e["name"] or key)
                continue
            try:
                text = self.get_data(e["hash"]).decode("utf-8", "replace")
                out[key] = cat.describe(e["name"], text)
            except Exception as ex:  # noqa: BLE001
                out[key] = {"category": "Other", "description": f"could not read: {ex}", "summary": "", "text_kind": "text", "stats": {}}
        self.catalog = out
        return out

    def build_refs(self, known):
        """known: lowercase name -> (archive_id, hash). Builds outgoing/incoming reference maps."""
        if self.refs is not None:
            return self.refs
        self.refs_building = True
        try:
            out, inc = {}, {}
            for e in self.current():
                if e["state"] == "deleted" or e["hash"] == p.NAMELIST_HASH:
                    continue
                if e["kind"] == "image":
                    continue
                try:
                    data = self.get_data(e["hash"])
                except Exception:  # noqa: BLE001
                    continue
                if data[:3] == b"CFX":
                    try:
                        data = fmts.gfx_inflate(data)[0]
                    except Exception:  # noqa: BLE001
                        pass
                found = set()
                self_name = (e["name"] or "").lower()
                for m in REF_RE.finditer(data[:64 * 1024 * 1024]):
                    tok = m.group(0).decode("latin-1").lower()
                    if tok != self_name and tok in known:
                        found.add(tok)
                key = f"{e['hash']:016x}"
                out[key] = sorted(found)
                for tok in found:
                    inc.setdefault(tok, []).append(key)
            self.refs = {"out": out, "in": inc}
        finally:
            self.refs_building = False
        return self.refs


def dds_thumb(data, max_dim=256):
    if len(data) < 128 or data[:4] != b"DDS ":
        return data
    height, width = struct.unpack_from("<II", data, 12)
    mips = max(1, struct.unpack_from("<I", data, 28)[0])
    pf_flags = struct.unpack_from("<I", data, 80)[0]
    fourcc = data[84:88]
    bitcount = struct.unpack_from("<I", data, 88)[0]
    caps2 = struct.unpack_from("<I", data, 112)[0]
    hdr_len = 128
    if fourcc == b"DX10":
        hdr_len = 148
        dxgi = struct.unpack_from("<I", data, 128)[0]
        block = {71: 8, 72: 8, 80: 8, 81: 8}.get(dxgi, 16 if dxgi in (74, 75, 77, 78, 83, 84, 98, 99) else 0)
        bpp = {28: 32, 29: 32, 87: 32, 91: 32, 61: 8}.get(dxgi, 0)
    elif pf_flags & 0x4:
        block = 8 if fourcc in (b"DXT1", b"ATI1", b"BC4U", b"BC4S") else 16
        bpp = 0
    else:
        block, bpp = 0, bitcount
    if caps2 & 0x200 or (block == 0 and bpp == 0) or max(width, height) <= max_dim or mips <= 1:
        return data

    def level_size(w, h):
        return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block if block else w * h * bpp // 8

    off, w, h = hdr_len, width, height
    for _ in range(mips):
        if max(w, h) <= max_dim:
            break
        off += level_size(w, h)
        w, h = max(1, w // 2), max(1, h // 2)
    size = level_size(w, h)
    if off + size > len(data):
        return data
    hdr = bytearray(data[:hdr_len])
    struct.pack_into("<II", hdr, 12, h, w)
    struct.pack_into("<I", hdr, 20, size)
    struct.pack_into("<I", hdr, 28, 1)
    return bytes(hdr) + data[off:off + size]


# ---------------------------------------------------------------- state
class State:
    def __init__(self):
        self.archives = []
        self.lock = threading.Lock()

    def add_path(self, path):
        path = os.path.abspath(path)
        if os.path.isdir(path):
            added = []
            for fn in sorted(os.listdir(path), key=str.lower):
                if PACK_NAME.search(fn):
                    added.extend(self.add_path(os.path.join(path, fn)))
            return added
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        with self.lock:
            for a in self.archives:
                if os.path.normcase(a.path) == os.path.normcase(path):
                    if getattr(a, "closed", False):
                        a.closed = False
                        a.loaded = False
                    return [a]
            a = Archive(path)
            self.archives.append(a)
            return [a]

    def get(self, idx):
        a = self.archives[int(idx)]
        a.load()
        return a

    def index_of(self, a):
        return self.archives.index(a)

    def summary(self):
        return [{"id": i, "name": a.name, "path": a.path, "loaded": a.loaded, "count": len(a.entries) if a.loaded else None,
                 "pending": a.pending(), "has_bak": os.path.exists(a.path + ".bak"), "bytes": os.path.getsize(a.path) if os.path.exists(a.path) else 0}
                for i, a in enumerate(self.archives) if not getattr(a, "closed", False)]

    def close(self, ids):
        """Drop archives from the workbench (ids stay stable for the remaining ones)."""
        n = 0
        for i in ids:
            a = self.archives[int(i)]
            a.closed = True
            a.loaded = False
            a.entries, a.edits, a.deleted = {}, {}, set()
            a.aliases = a.catalog = a.refs = None
            n += 1
        return n

    def merge(self, ids, out_path, parts=1, on_conflict="last"):
        """Write the assets of several archives into one new .pack2, or into `parts` files of similar size.
        Later archives in `ids` win name conflicts when on_conflict == "last"."""
        archives = [self.get(i) for i in ids]
        chosen = {}  # hash -> (archive, entry)
        conflicts = 0
        for a in archives:
            for e in a.current():
                if e["state"] == "deleted" or e["hash"] == p.NAMELIST_HASH:
                    continue
                if e["hash"] in chosen:
                    conflicts += 1
                    if on_conflict == "first":
                        continue
                chosen[e["hash"]] = (a, e)
        items = list(chosen.values())
        total = sum(e["usize"] for _, e in items)
        parts = max(1, min(int(parts), 50))
        target = total / parts if parts > 1 else None
        groups, cur, acc = [], [], 0
        for it in items:
            cur.append(it)
            acc += it[1]["usize"]
            if target and acc >= target and len(groups) < parts - 1:
                groups.append(cur)
                cur, acc = [], 0
        if cur:
            groups.append(cur)
        out_path = os.path.abspath(out_path)
        base, ext = os.path.splitext(out_path)
        if not ext:
            ext = ".pack2"
        results = []
        for gi, group in enumerate(groups):
            dest = f"{base}{ext}" if len(groups) == 1 else f"{base}_{gi}{ext}"
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            names = [e["name"] for _, e in group if e["name"]]

            def gen(group=group, names=names):
                for a, e in group:
                    yield (e["hash"], a.get_data(e["hash"]), e["compressed"], e["zip_flag"])
                yield (p.NAMELIST_HASH, p.build_namelist(names), True, 0x01)

            file_len, count = p.write_archive(dest + ".tmp", gen(), p.ALIGN, b"\0" * 16)
            os.replace(dest + ".tmp", dest)
            results.append({"path": dest, "assets": count, "bytes": file_len})
        journal(archives[0], "merge", None, f"{len(archives)} archives -> {len(results)} file(s), {len(items)} assets, {conflicts} name conflicts ({on_conflict} wins)",
                outputs=[r["path"] for r in results])
        return {"outputs": results, "assets": len(items), "conflicts": conflicts, "sources": [a.name for a in archives]}

    def known_names(self):
        known = {}
        for i, a in enumerate(self.archives):
            if not a.loaded:
                continue
            for e in a.current():
                if e["name"] and e["state"] != "deleted":
                    known.setdefault(e["name"].lower(), (i, f"{e['hash']:016x}"))
        return known


STATE = State()
skinmaker.DDS_THUMB = dds_thumb
from asset_bridge import AssetBridge


_Z1BR_MANAGER = None
_Z1BR_LOCK = threading.Lock()


def z1br_manager():
    """z1br_new/skin_manager.py, kept loaded so its background job outlives a request.

    Reloaded when the file changes (and no job is running), so a fix to it applies without
    restarting the hub."""
    global _Z1BR_MANAGER
    path = os.path.join(HERE, "z1br_new", "skin_manager.py")
    with _Z1BR_LOCK:
        stamp = os.path.getmtime(path)
        current = _Z1BR_MANAGER
        stale = current is None or (getattr(current, "_loaded_mtime", None) != stamp
                                    and current.JOB.status()["state"] != "running")
        if stale:
            import importlib.util
            spec = importlib.util.spec_from_file_location("z1br_skin_manager", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if current is not None:
                # Keep the last job's log and result across a reload - copied into the NEW Job class,
                # not by reusing the old object: new code calling a method the old class lacked
                # (Job.step, the progress bar) failed every job until the hub was restarted.
                for attr, value in vars(current.JOB).items():
                    if attr != 'lock':
                        setattr(module.JOB, attr, value)
            module._loaded_mtime = stamp
            _Z1BR_MANAGER = module
        return _Z1BR_MANAGER


def open_workspace(data):
    """Build the skin maker and bridge over one data root, and link them."""
    global DATA, SKINS, BRIDGE
    DATA = data
    SKINS = skinmaker.SkinMaker(STATE, data)
    BRIDGE = AssetBridge(STATE, SKINS, HERE, data)
    SKINS.source_exporter = BRIDGE.source_for_skin
    return SKINS, BRIDGE


SKINS, BRIDGE = open_workspace(DATA)


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/api/asset" not in str(args[0] if args else ""):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_OPTIONS(self):
        try:
            if BRIDGE.options(self, urlparse(self.path).path):
                return
        except Exception:  # noqa: BLE001 - fall back to the plain answer
            pass
        self.send_response(204)
        self.send_header("Allow", "GET, POST, HEAD, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _err(self, msg, code=400):
        self._send(code, {"error": str(msg)})

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0:
            raise ValueError('Invalid request Content-Length')
        data = self.rfile.read(n) if n else b""
        if len(data) != n:
            raise ValueError('The request was interrupted before all data arrived. Keep the editor open and retry.')
        return data

    def _json(self):
        b = self._body()
        return json.loads(b.decode("utf-8")) if b else {}

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if BRIDGE.get(self, u.path, q):
                return
            if u.path in ("/", "/index.html", "/hub"):
                with open(os.path.join(HERE, "hub.html"), "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
                return
            if u.path == "/workbench":
                with open(os.path.join(HERE, "pack2editor.html"), "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
                return
            if u.path == "/z1br-skins":
                with open(os.path.join(HERE, "z1br_new", "skins.html"), "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
                return
            if u.path.startswith("/swf/"):
                return self.serve_swf(u.path)
            route = getattr(self, "get_" + u.path[5:].replace("/", "_"), None) if u.path.startswith("/api/") else None
            if route:
                route(q)
            else:
                self._err("not found", 404)
        except Exception as ex:  # noqa: BLE001
            self._err(f"{type(ex).__name__}: {ex}", 500)

    def serve_swf(self, path):
        """/swf/<archive id>/<name>: serve a .gfx asset as a plain SWF so Ruffle can resolve ImportAssets URLs."""
        from urllib.parse import unquote
        parts = path.split("/", 3)
        a = STATE.get(parts[2])
        name = unquote(parts[3]) if len(parts) > 3 else ""
        cands = [name, re.sub(r"\.swf$", ".gfx", name, flags=re.I), name + ".gfx"]
        for c in cands:
            h = p.name_hash(c)
            if h in a.entries or h in a.edits:
                data = a.get_data(h)
                if data[:3] in (b"CFX", b"GFX", b"CWS", b"FWS"):
                    data = fmts.export_swf(data)
                return self._send(200, data, "application/x-shockwave-flash")
        self._err("no such movie", 404)

    def do_POST(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if BRIDGE.post(self, u.path, q):
                return
            route = getattr(self, "post_" + u.path[5:].replace("/", "_"), None) if u.path.startswith("/api/") else None
            if route:
                route(q)
            else:
                self._err("not found", 404)
        except Exception as ex:  # noqa: BLE001
            self._err(f"{type(ex).__name__}: {ex}", 500)

    # ---------------------------------------------------------- GET
    def get_archives(self, q):
        self._send(200, {"archives": STATE.summary(), "extract_dir": DEFAULT_EXTRACT_DIR,
                         "journal_count": len(JOURNAL), "notes_count": len(NOTES)})

    def get_list(self, q):
        a = STATE.get(q["a"])
        ents = sorted(a.current(), key=lambda e: (e["name"] or "￿").lower())
        self._send(200, {"id": int(q["a"]), "name": a.name, "path": a.path, "pending": a.pending(),
                         "entries": [a.to_json(e) for e in ents]})

    def get_asset(self, q):
        a = STATE.get(q["a"])
        h = int(q["h"], 16)
        data = a.get_data(h)
        name = a.display_name(h) or f"{h:016x}.bin"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if q.get("thumb") and data[:4] == b"DDS ":
            data = dds_thumb(data, int(q.get("max", 256)))
        total = len(data)
        if "off" in q or "len" in q:
            off, ln = int(q.get("off", 0)), int(q.get("len", 65536))
            data = data[off:off + ln]
        ctype = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
                 "webp": "image/webp", "txt": "text/plain; charset=utf-8", "xml": "text/xml; charset=utf-8"}.get(ext, "application/octet-stream")
        self._send(200, data, ctype, {"X-Asset-Size": str(total), "Content-Disposition": f'inline; filename="{os.path.basename(name)}"'})

    def get_search(self, q):
        needle = q.get("q", "").lower()
        out = []
        for i, a in enumerate(STATE.archives):
            if not a.loaded:
                if q.get("all"):
                    a.load()
                else:
                    continue
            for e in a.current():
                if e["state"] == "deleted":
                    continue
                if needle in (e["name"] or "").lower() or needle == f"{e['hash']:016x}":
                    d = a.to_json(e)
                    d["a"], d["aname"] = i, a.name
                    out.append(d)
                    if len(out) >= 5000:
                        break
        self._send(200, {"results": out})

    def get_parse(self, q):
        a = STATE.get(q["a"])
        h = int(q["h"], 16)
        data = a.get_data(h)
        if data[:4] == b"DMOD":
            ensure_material_xml(a)
        self._send(200, fmts.decode(a.display_name(h) or "", data))

    def get_export(self, q):
        a = STATE.get(q["a"])
        h = int(q["h"], 16)
        name = a.display_name(h) or f"{h:016x}"
        data = a.get_data(h)
        fmt = q.get("fmt", "")
        if fmt == "obj":
            ensure_material_xml(a)
            out = fmts.export_obj(data, name.rsplit("/", 1)[-1].rsplit(".", 1)[0])
        elif fmt == "swf":
            out = fmts.export_swf(data)
        elif fmt == "json":
            if data[:4] == b"DMOD":
                ensure_material_xml(a)
            out = json.dumps(fmts.decode(name, data), indent=1).encode("utf-8")
        elif fmt == "fxdraw":
            out = fmts.fxd_inflate(data)[0]
            fmt = "fxd.bin"
        elif fmt == "csv":
            t = cat.parse_table(data.decode("utf-8", "replace"))
            import csv
            import io
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(t["columns"])
            w.writerows(t["rows"])
            out = buf.getvalue().encode("utf-8")
        else:
            return self._err("unknown export format")
        base = name.rsplit(".", 1)[0] + "." + fmt
        if q.get("download"):
            return self._send(200, out, "application/octet-stream", {"Content-Disposition": f'attachment; filename="{os.path.basename(base)}"'})
        out_dir = q.get("out_dir") or os.path.join(DEFAULT_EXTRACT_DIR, a.name.rsplit(".", 1)[0])
        dest = os.path.join(out_dir, *base.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(out)
        self._send(200, {"path": dest, "bytes": len(out)})

    def get_aliases(self, q):
        a = STATE.get(q["a"])
        if a.aliases is None:
            aliases = {}
            for e in a.current():
                if e["state"] == "deleted" or not e["name"] or not e["name"].lower().endswith(".gfx"):
                    continue
                try:
                    info = fmts.decode_gfx(a.get_data(e["hash"]))
                except Exception:  # noqa: BLE001
                    continue
                movie = e["name"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
                classes = {s["id"]: s["class"] for s in info["symbol_classes"]}
                classes.update({s["id"]: s["name"] for s in info["export_assets"]})
                for im in info["external_images"]:
                    key = im["file"].lower()
                    label = im["export_name"] or classes.get(im["id"], "")
                    entry = aliases.setdefault(key, {"names": [], "movies": [], "size": f"{im['width']}x{im['height']}"})
                    if label and label not in entry["names"]:
                        entry["names"].append(label)
                    if movie not in entry["movies"]:
                        entry["movies"].append(movie)
            a.aliases = aliases
        self._send(200, {"aliases": a.aliases})

    def get_catalog(self, q):
        a = STATE.get(q["a"])
        self._send(200, {"catalog": a.build_catalog(), "categories": cat.CATEGORY_ORDER})

    def get_table(self, q):
        a = STATE.get(q["a"])
        h = int(q["h"], 16)
        text = a.get_data(h).decode("utf-8", "replace")
        kind = cat.detect_text_kind(text)
        if kind == "table":
            t = cat.parse_table(text)
            self._send(200, {"kind": "table", "columns": t["columns"], "keys": t["keys"], "rows": t["rows"], "comments": t["comments"],
                             "layout": t["layout"], "newline": t["newline"], "trailing_caret": t["trailing_caret"], "has_header": t["has_header"]})
        elif kind == "ini":
            self._send(200, {"kind": "ini", "sections": cat.parse_ini(text)})
        else:
            self._send(200, {"kind": kind})

    # ---------------------------------------------------------- Skin Maker
    def get_skin_bootstrap(self, q):
        BRIDGE.studio()
        self._send(200, {"weapons": SKINS.weapons(), "effects": SKINS.effects(), "textures": SKINS.textures(),
                         "project": BRIDGE.project_for_ui(), "studio_token": BRIDGE.studio().token,
                         "icon_tint_default": skinmaker.ICON_TINT_DEFAULT,
                         "assets_dir": SKINS.assets_dir(), "source_policy": "Original packs; generated custom overlay excluded", "installed": os.path.exists(os.path.join(SKINS.assets_dir(), skinmaker.CUSTOM_PACK))})

    def get_skin_get(self, q):
        self._send(200, {"skin": BRIDGE.skin_for_ui(q["id"])})

    def get_skin_texture(self, q):
        if q.get('source') not in (None, '', 'client'):
            from asset_studio.textures import decode_dds, png
            raw = SKINS.depot_for(q['source']).packs.read(q['name'])
            w, height, rgba = decode_dds(raw, maximum=max(16, min(2048, int(q.get('max', 256)))))
            return self._send(200, png(w, height, rgba), 'image/png')
        self._send(200, SKINS.texture_png(q["name"], int(q.get("max", 256))), "image/png", {"Cache-Control": "max-age=3600"})

    def get_skin_actors(self, q):
        self._send(200, {"actors": SKINS.weapon_actors(), "guess": SKINS.guess_actor(q["item"]) if q.get("item") else None})

    def get_skin_model(self, q):
        self._send(200, BRIDGE.skin_model(q["actor"], q.get("source"), int(q.get("regions") or 3), q.get('native') == '1'))

    def get_skin_raw(self, q):
        source = q.get("source")
        try:
            # A derived mask exists only in memory, whichever build it belongs to.
            return self._send(200, SKINS.mask_dds(q["name"]), "application/octet-stream",
                              {"Cache-Control": "max-age=3600"})
        except KeyError:
            pass
        if source and source != "client":
            raw = SKINS.depot_for(source).packs.read(q["name"])
            data = skinmaker.DDS_THUMB(raw, int(q.get("max", 1024))) if raw[:4] == b"DDS " else raw
            return self._send(200, data, "application/octet-stream", {"Cache-Control": "max-age=3600"})
        self._send(200, SKINS.raw_texture(q["name"], int(q.get("max", 1024))), "application/octet-stream", {"Cache-Control": "max-age=3600"})

    def post_skin_save(self, q):
        skin = SKINS.upsert_skin(self._json())
        if q.get('compact') == '1':
            from skin_protocol import metadata
            self._send(200, {'saved': True, 'skin_metadata': metadata(skin)})
        else:
            # An already-open old page cannot consume the new acknowledgement.
            # Commit its draft, then report how to upgrade without losing it.
            self._send(409, {'error': 'Your skin was saved successfully. Reload Skin Maker once to use the repaired save/build system.', 'saved': True})

    def post_skin_delete(self, q):
        SKINS.delete_skin(self._json()["id"])
        self._send(200, {"project": BRIDGE.project_for_ui()})

    def post_skin_build(self, q):
        body = self._json()
        r = SKINS.build(install=bool(body.get("install")))
        journal(None, "skin-build", None, f"{len(r['skins'])} skins -> {r['pack']}" + (f", installed to {r['installed']}" if r["installed"] else ""))
        if q.get('compact') == '1':
            from skin_protocol import build_reply
            r = build_reply(r, SKINS.load_project())
        self._send(200, r)

    def post_skin_uninstall(self, q):
        self._send(200, {"removed": SKINS.uninstall()})

    # ---------------------------------------------------------- Z1BR (new) skins manager
    def _z1brnew(self):
        return z1br_manager()

    def _z1br_guard(self):
        """Changing routes: same-origin page only (a custom header forces a CORS preflight that
        this server never answers, and a foreign Origin is refused outright)."""
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if self.headers.get("X-Z1BR") != "1" or (origin and urlparse(origin).netloc != host):
            raise PermissionError("Refused: this action is only accepted from the Dev Hub page.")

    def get_z1br_skins(self, q):
        """Catalogue (Created / Fixed / Hub only by category) plus build/job/pending state. Rewrites z1br_new/skins."""
        self._send(200, self._z1brnew().state())

    def get_z1br_job(self, q):
        m = self._z1brnew()
        self._send(200, {"job": m.JOB.status(), "pending": m.pending()})

    def get_z1br_fixtargets(self, q):
        self._send(200, {"targets": self._z1brnew().fix_targets(int(q["item"]))})

    def get_z1br_export(self, q):
        keys = [k for k in (q.get("keys") or "").split(",") if k]
        data = self._z1brnew().export_zip(keys or None)
        stamp = time.strftime("%Y-%m-%d")
        name = f"Z1BR-skins-{stamp}.zip" if len(keys) != 1 else f"Z1BR-skin-{re.sub(r'[^A-Za-z0-9]+', '', keys[0])[11:40] or 'skin'}-{stamp}.zip"
        self._send(200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})

    def get_z1br_download(self, q):
        """A finished Skin Maker export (.zip), by file name."""
        target = self._z1brnew().export_file(q.get("file", ""))
        self._send(200, target.read_bytes(), "application/zip",
                   {"Content-Disposition": f'attachment; filename="{target.name}"'})

    def post_z1br_importzip(self, q):
        self._z1br_guard()
        self._send(200, self._z1brnew().import_zip(self._body()))

    def post_z1br_action(self, q):
        self._z1br_guard()
        m, body = self._z1brnew(), self._json()
        action = body.get("action")
        hub_build = lambda progress=None: SKINS.build(install=False, progress=progress)
        if action == "add":
            result = m.add_from_build(body.get("names") or [], body.get("fixes"))
        elif action == "fix":
            result = m.set_fix(body["key"], body["item"])
        elif action == "unfix":
            result = m.unfix(body["key"])
        elif action == "display":
            rarity = body.get("rarity")
            result = m.set_display(body["key"], body.get("name"), body.get("description"),
                                   int(rarity) if rarity not in (None, "") else None)
        elif action == "remove":
            result = m.remove(body["key"])
        elif action == "apply":
            result = m.start_job("apply")
        elif action == "hub-build":
            result = m.start_job("hub-build", hub_build)
        elif action == "send":
            result = m.send_from_skin_maker(body["name"], hub_build, body.get("fixes"))
        elif action == "export":
            name = (body.get("name") or "").strip()
            # Only this draft's pixels: loading every draft's (about 1 GB) just to find one, on
            # top of the build the export runs, pushed the hub to 3-4 GB.
            draft = next((s for s in SKINS.load_project()["skins"]
                          if (s.get("name") or "").strip().lower() == name.lower()), None)
            if draft is not None:
                SKINS.hydrate(draft)
            result = m.export_draft(name, hub_build, draft)
        elif action == "textures":
            result = m.export_textures((body.get("name") or "").strip(), hub_build)
        elif action == "play":
            result = m.play()
        else:
            raise ValueError(f"Unknown action: {action}")
        self._send(200, {"ok": True, "result": result, "job": m.JOB.status(), "pending": m.pending()})

    def get_z1br_skinicon(self, q):
        """A generated icon.png under z1br_new/skins (and nowhere else)."""
        root = Path(HERE, "z1br_new", "skins").resolve()
        target = (Path(HERE, "z1br_new") / q.get("path", "")).resolve()
        if not target.is_relative_to(root) or target.name != "icon.png" or not target.is_file():
            return self._err("no such icon", 404)
        self._send(200, target.read_bytes(), "image/png")

    def get_skin_pack2(self, q):
        """The last Steam (pack2) build's overlay, as a download."""
        import skinmaker
        pack = Path(SKINS.build_dir) / skinmaker.CUSTOM_PACK
        if not pack.is_file():
            return self._err('Build the pack2 export first.', 404)
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Length', str(pack.stat().st_size))
        self.send_header('Content-Disposition', f'attachment; filename="{pack.name}"')
        self.end_headers()
        with pack.open('rb') as source:
            shutil.copyfileobj(source, self.wfile, 1 << 20)

    # ---- Z1BR: build into the local KotK depot client + launcher server, and a zip
    def _z1br(self):
        import z1br_build
        return z1br_build.Z1BRBuild(SKINS, BRIDGE, SKINS.hub, HERE)

    def post_skin_z1br(self, q):
        """Start a Z1BR build as a background job; the page polls get_skin_z1brjob."""
        body = self._json()
        with Z1BR_JOBS_LOCK:
            running = next((j for j in Z1BR_JOBS.values() if not j['done']), None)
            if running:
                return self._send(200, {'job': running['id'], 'alreadyRunning': True})
            job = {'id': os.urandom(6).hex(), 'stage': 'Starting', 'progress': 0.0, 'done': False,
                   'error': None, 'result': None, 'started': time.time()}
            Z1BR_JOBS[job['id']] = job

        def work():
            def progress(stage, fraction):
                job['stage'], job['progress'] = stage, round(fraction, 3)
            try:
                job['result'] = self._z1br().build(install=bool(body.get('install', True)), progress=progress)
                job['stage'], job['progress'] = 'Done', 1.0
                journal(None, "skin-build-z1br", None, f"{job['result']['built']} skins -> {job['result']['pack']}")
            except Exception as error:     # noqa: BLE001 - shown on the page
                job['error'] = f'{type(error).__name__}: {error}'
            finally:
                job['done'] = True
        threading.Thread(target=work, daemon=True, name='z1br-build').start()
        self._send(200, {'job': job['id']})

    def get_skin_z1brjob(self, q):
        job = Z1BR_JOBS.get(q.get('id', ''))
        if not job:
            return self._err('That build is no longer running; start it again.', 404)
        self._send(200, {**{k: job[k] for k in ('id', 'stage', 'progress', 'done', 'error', 'result')},
                         'seconds': round(time.time() - job['started'], 1)})

    def get_skin_z1brzip(self, q):
        """The last Z1BR build's install kit, as a download."""
        report = Path(SKINS.hub) / 'build' / 'z1br' / 'build-report.json'
        zip_path = Path(json.loads(report.read_text(encoding='utf-8'))['zip'])
        if not zip_path.is_file() or zip_path.parent != report.parent:
            return self._err('Build for Z1BR first.', 404)
        self.send_response(200)
        self.send_header('Content-Type', 'application/zip')
        self.send_header('Content-Length', str(zip_path.stat().st_size))
        self.send_header('Content-Disposition', f'attachment; filename="{zip_path.name}"')
        self.end_headers()
        with zip_path.open('rb') as source:
            shutil.copyfileobj(source, self.wfile, 1 << 20)

    def post_skin_z1bruninstall(self, q):
        self._send(200, {'removed': self._z1br().uninstall()})

    def get_notes(self, q):
        self._send(200, {"notes": NOTES})

    def get_browse(self, q):
        """File browser: drives when no path, else folders + interesting files
        (.pack2 and the older .pack/.pack0…, plus .exe, .dll, .bak)."""
        path = q.get("path", "")
        if not path:
            drives = [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]
            quick = []
            for cand in [steam_paths.find_assets(), os.path.expanduser("~")]:
                if cand and os.path.isdir(cand):
                    quick.append(cand)
            quick.extend(sorted({os.path.dirname(a.path) for a in STATE.archives}))
            return self._send(200, {"path": "", "parent": None, "drives": drives, "quick": list(dict.fromkeys(quick)), "dirs": [], "files": []})
        path = os.path.abspath(path)
        if not os.path.isdir(path):
            return self._err(f"not a folder: {path}")
        dirs, files = [], []
        show_all = q.get("all") == "1"
        try:
            for fn in sorted(os.listdir(path), key=str.lower):
                full = os.path.join(path, fn)
                try:
                    if os.path.isdir(full):
                        if not fn.startswith("$"):
                            dirs.append(fn)
                    else:
                        ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                        if show_all or PACK_NAME.search(fn) or ext in ("bak", "exe", "dll", "pak", "zip", "txt", "xml", "ini"):
                            files.append({"name": fn, "size": os.path.getsize(full), "ext": ext})
                except OSError:
                    continue
        except PermissionError:
            return self._err(f"no permission: {path}")
        parent = os.path.dirname(path.rstrip("\\/"))
        self._send(200, {"path": path, "parent": parent if parent and parent != path else "", "drives": [], "quick": [], "dirs": dirs, "files": files})

    def get_pe(self, q):
        self._send(200, pe.inspect(q["path"]))

    def get_journal(self, q):
        n = int(q.get("n", 500))
        self._send(200, {"journal": JOURNAL[-n:][::-1]})

    def get_hash(self, q):
        name = q.get("name", "")
        import zlib
        self._send(200, {"name": name, "crc64_upper": f"{p.name_hash(name):016x}", "crc64_exact": f"{p.crc64(name.encode('utf-8')):016x}",
                         "crc32": f"{zlib.crc32(name.encode('utf-8')) & 0xFFFFFFFF:08x}", "jenkins_oaat": f"{_jenkins(name.encode('utf-8')):08x}",
                         "found_in": [{"a": i, "name": a.display_name(p.name_hash(name))} for i, a in enumerate(STATE.archives)
                                      if a.loaded and p.name_hash(name) in a.entries]})

    def get_compare(self, q):
        a = STATE.get(q["a"])
        if q.get("b") is not None:
            b = STATE.get(q["b"])
        else:
            path = q.get("path") or a.path + ".bak"
            b = STATE.add_path(path)[0]
            b.load()
        by_name_a = {(e["name"] or f"{e['hash']:016x}"): e for e in a.current() if e["state"] != "deleted"}
        by_name_b = {(e["name"] or f"{e['hash']:016x}"): e for e in b.current() if e["state"] != "deleted"}
        added = sorted(set(by_name_a) - set(by_name_b), key=str.lower)
        removed = sorted(set(by_name_b) - set(by_name_a), key=str.lower)
        changed, same = [], 0
        for n in sorted(set(by_name_a) & set(by_name_b), key=str.lower):
            ea, eb = by_name_a[n], by_name_b[n]
            if ea["usize"] != eb["usize"]:
                differs = True
            elif not ea["state"] and not eb["state"] and ea["compressed"] == eb["compressed"] and ea["data_hash"] == eb["data_hash"]:
                differs = False  # same stored bytes (CRC covers the stored blob)
            else:
                differs = a.get_data(ea["hash"]) != b.get_data(eb["hash"])  # different storage or staged edits: compare content
            if differs:
                changed.append({"name": n, "h": f"{ea['hash']:016x}", "h2": f"{eb['hash']:016x}", "size": ea["usize"], "size2": eb["usize"], "kind": ea["kind"]})
            else:
                same += 1
        self._send(200, {"a": {"id": STATE.index_of(a), "name": a.name, "path": a.path}, "b": {"id": STATE.index_of(b), "name": b.name, "path": b.path},
                         "added": [{"name": n, "h": f"{by_name_a[n]['hash']:016x}", "size": by_name_a[n]["usize"], "kind": by_name_a[n]["kind"]} for n in added],
                         "removed": [{"name": n, "h": f"{by_name_b[n]['hash']:016x}", "size": by_name_b[n]["usize"], "kind": by_name_b[n]["kind"]} for n in removed],
                         "changed": changed, "unchanged": same})

    def get_difftext(self, q):
        a = STATE.get(q["a"])
        ta = a.get_data(int(q["h"], 16)).decode("utf-8", "replace").splitlines()
        if q.get("path"):
            with open(q["path"], "r", encoding="utf-8", errors="replace") as f:
                tb = f.read().splitlines()
            label_b = q["path"]
        else:
            b = STATE.get(q["b"])
            tb = b.get_data(int(q["h2"], 16)).decode("utf-8", "replace").splitlines()
            label_b = b.name
        ops = []
        sm = difflib.SequenceMatcher(None, tb, ta, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                ops.append({"op": "=", "old": tb[i1:i2], "new": ta[j1:j2], "o": i1, "n": j1})
            else:
                ops.append({"op": tag, "old": tb[i1:i2], "new": ta[j1:j2], "o": i1, "n": j1})
        self._send(200, {"ops": ops, "old_label": label_b, "new_label": a.name, "old_lines": len(tb), "new_lines": len(ta)})

    def get_refs(self, q):
        a = STATE.get(q["a"])
        known = STATE.known_names()
        refs = a.build_refs(known)
        h = q.get("h")
        if not h:
            return self._send(200, {"built": True, "assets": len(refs["out"])})
        name = (a.display_name(int(h, 16)) or "").lower()
        outgoing = [{"name": n, "a": known[n][0], "h": known[n][1], "aname": STATE.archives[known[n][0]].name} for n in refs["out"].get(h, [])]
        incoming = [{"h": k, "a": STATE.index_of(a), "name": a.display_name(int(k, 16)), "aname": a.name} for k in refs["in"].get(name, [])]
        # incoming from other archives that have an index built
        for i, other in enumerate(STATE.archives):
            if other is a or other.refs is None:
                continue
            for k in other.refs["in"].get(name, []):
                incoming.append({"h": k, "a": i, "name": other.display_name(int(k, 16)), "aname": other.name})
        self._send(200, {"outgoing": outgoing, "incoming": incoming, "indexed_archives": [x.name for x in STATE.archives if x.refs is not None]})

    # ---------------------------------------------------------- POST
    def post_open(self, q):
        added = STATE.add_path(self._json()["path"])
        self._send(200, {"added": len(added), "archives": STATE.summary()})

    def post_close(self, q):
        body = self._json()
        n = STATE.close(body["ids"])
        self._send(200, {"closed": n, "archives": STATE.summary()})

    def post_merge(self, q):
        body = self._json()
        self._send(200, STATE.merge(body["ids"], body["out_path"], body.get("parts", 1), body.get("on_conflict", "last")))

    def post_load_all(self, q):
        for a in STATE.archives:
            a.load()
        self._send(200, {"archives": STATE.summary()})

    def post_extract(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        out_dir = body.get("out_dir") or os.path.join(DEFAULT_EXTRACT_DIR, a.name.rsplit(".", 1)[0])
        hashes = body.get("hashes")
        targets = [int(x, 16) for x in hashes] if hashes else [e["hash"] for e in a.current() if e["state"] != "deleted"]
        n = 0
        for h in targets:
            name = a.display_name(h) or f"__unnamed_{h:016x}.bin"
            if h == p.NAMELIST_HASH:
                name = "_NAMELIST.txt"
            dest = os.path.join(out_dir, *name.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(a.get_data(h))
            n += 1
        journal(a, "extract", None, f"{n} files -> {out_dir}")
        self._send(200, {"count": n, "out_dir": out_dir})

    def post_replace(self, q):
        a = STATE.get(q["a"])
        a.replace(int(q["h"], 16), self._body(), q.get("how", "replace"))
        self._send(200, {"ok": True, "pending": a.pending()})

    def post_add(self, q):
        a = STATE.get(q["a"])
        h = a.add(q["name"], self._body(), q.get("compress", "1") == "1")
        self._send(200, {"h": f"{h:016x}", "pending": a.pending()})

    def post_delete(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        a.delete([int(x, 16) for x in body["hashes"]])
        self._send(200, {"ok": True, "pending": a.pending()})

    def post_rename(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        self._send(200, {"h": f"{a.rename(int(body['h'], 16), body['name']):016x}", "pending": a.pending()})

    def post_revert(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        a.revert([int(x, 16) for x in body["hashes"]])
        self._send(200, {"ok": True, "pending": a.pending()})

    def post_compress(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        a.set_compressed(int(body["h"], 16), bool(body["compressed"]))
        self._send(200, {"ok": True, "pending": a.pending()})

    def post_serialize(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        h = int(body["h"], 16)
        original = a.get_data(h)
        if original[:4] == b"DMAT":
            new = fmts.serialize_dmat(body["doc"])
        elif original[:4] == b"DMOD":
            dmat_len = struct.unpack_from("<I", original, 8)[0]
            new_dmat = fmts.serialize_dmat(body["doc"])
            new = original[:8] + struct.pack("<I", len(new_dmat)) + new_dmat + original[12 + dmat_len:]
        else:
            return self._err("this format has no serializer")
        a.replace(h, new, "json-edit")
        self._send(200, {"ok": True, "bytes": len(new), "pending": a.pending()})

    def post_table(self, q):
        """Write back an edited table document (from get_table) as text and stage it."""
        body = self._json()
        a = STATE.get(body["a"])
        h = int(body["h"], 16)
        text = cat.build_table(body["doc"])
        original = a.get_data(h)
        if original.startswith(b"\xef\xbb\xbf"):
            text = "﻿" + text
        a.replace(h, text.encode("utf-8"), "table-edit")
        a.catalog = None
        self._send(200, {"ok": True, "bytes": len(text), "pending": a.pending()})

    def post_note(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        h = int(body["h"], 16)
        key = a.note_key(a.display_name(h), h)
        if not body.get("note") and not body.get("status"):
            NOTES.pop(key, None)
        else:
            NOTES[key] = {"note": body.get("note", ""), "status": body.get("status", ""), "updated": time.strftime("%Y-%m-%d %H:%M")}
        _save_json(NOTES_FILE, NOTES)
        self._send(200, {"ok": True})

    def post_save(self, q):
        body = self._json()
        a = STATE.get(body["a"])
        self._send(200, a.save(body.get("out_path") or None))

    def post_savefile(self, q):
        path = q["path"]
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        data = self._body()
        with open(path, "wb") as f:
            f.write(data)
        self._send(200, {"path": os.path.abspath(path), "bytes": len(data)})


def _jenkins(s):
    h = 0
    for b in s:
        h = (h + b) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= h >> 6
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= h >> 11
    return (h + (h << 15)) & 0xFFFFFFFF


def _pids_holding(port):
    """Every process listening on `port`, asked of the OS - there can be more than
    one: Windows let a second hub share the port until the bind became exclusive."""
    try:
        listing = subprocess.run(['netstat', '-ano'], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    pids = []
    for line in listing.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == 'TCP' and parts[-2].upper() == 'LISTENING' \
                and parts[1].endswith(f':{port}'):
            try:
                pid = int(parts[-1])
            except ValueError:
                continue
            if pid not in pids:
                pids.append(pid)
    return pids


def _pid_holding(port):
    """Whoever is listening on `port`, asked of the OS. None if that cannot be told."""
    pids = _pids_holding(port)
    return pids[0] if pids else None


def _is_hub_process(pid):
    """Whether `pid` is a Python running this hub, read from its command line."""
    try:
        if os.name == 'nt':
            out = subprocess.run(['powershell', '-NoProfile', '-Command',
                                  f'(Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}").CommandLine'],
                                 capture_output=True, text=True, timeout=15).stdout
        else:
            out = Path(f'/proc/{int(pid)}/cmdline').read_bytes().replace(b'\0', b' ').decode('utf-8', 'replace')
    except (OSError, subprocess.SubprocessError):
        return False
    return 'pack2editor.py' in out and 'python' in out.lower()


class HubServer(ThreadingHTTPServer):
    """The hub's HTTP server, holding its port alone.

    ThreadingHTTPServer sets SO_REUSEADDR, and on Windows that lets a second
    process bind a port that is already listening. A hub started while an older
    one was too busy to answer its health check did exactly that: two hubs on
    8765, Chrome's requests split between them, the busy one leaving them hanging
    - Skin Maker loading slowly or not at all."""
    allow_reuse_address = os.name != 'nt'
    daemon_threads = True

    def server_bind(self):
        import socket
        if os.name == 'nt' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def stop_running_hub(port):
    """Stop a hub already listening on `port`, so a restart is actually a restart.

    A running process keeps the Python it imported at start-up no matter how many
    times the page is reloaded, and the launcher used to attach to it rather than
    replace it - so editing the tool and running the launcher again silently kept
    the old behaviour. Each hub records its own pid, and only that pid is stopped,
    and only after its own health endpoint has identified it as this application.
    """
    record = Path(DATA, 'projects', f'.hub-{port}.pid')
    # Who holds the port: the recorded pid and whatever the OS says is listening.
    # A hub too busy to answer its health check within a couple of seconds is
    # still a hub - skipping it on that account is how two ended up sharing 8765 -
    # so each candidate is identified by its command line instead.
    candidates = []
    try:
        candidates.append(int(record.read_text(encoding='utf-8').strip()))
    except (OSError, ValueError):
        pass
    candidates += [pid for pid in _pids_holding(port) if pid not in candidates]
    listening = set(_pids_holding(port))
    hubs = [pid for pid in candidates
            if pid != os.getpid() and pid in listening and _is_hub_process(pid)]
    if not hubs:
        if listening:
            print(f'Port {port} is held by something that is not the H1Z1 Dev Hub (pid '
                  f'{", ".join(map(str, sorted(listening)))}); leaving it alone.')
        return False
    for pid in hubs:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as error:
            print(f'Could not stop the hub on port {port} (pid {pid}): {error}')
    for _ in range(50):
        if not set(_pids_holding(port)) & set(hubs):
            record.unlink(missing_ok=True)
            return True
        time.sleep(0.2)
    print(f'The hub on port {port} did not stop; close its window and try again.')
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help=".pack2 files or folders containing them")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--restart", action="store_true",
                    help="stop a hub already running on this port before starting, instead of attaching to it")
    ap.add_argument("--server-data", help="Local emulator data/2016 for appearance mappings")
    ap.add_argument("--ps3-assets", help="KotK console-era Resources/Assets folder of .pack archives, for AS2")
    ap.add_argument("--js-assets", help="Just Survive Resources/Assets folder, for AS3")
    ap.add_argument("--data-root", help="folder for projects, caches and builds; remembered for next time")
    args = ap.parse_args()
    if args.data_root:
        chosen = os.path.abspath(os.path.expandvars(os.path.expanduser(args.data_root)))
        os.makedirs(chosen, exist_ok=True)
        os.makedirs(os.path.dirname(DATA_POINTER), exist_ok=True)
        with open(DATA_POINTER, "w", encoding="utf-8") as pointer:
            pointer.write(chosen + chr(10))
        if chosen != DATA:
            open_workspace(chosen)
        print(f"Projects, caches and builds are kept in {chosen}.")
    # Folders given on the command line are remembered for this PC's data root,
    # so the launcher never needs them repeated.
    if args.server_data:
        BRIDGE.server_data = Path(args.server_data)
    if args.ps3_assets:
        BRIDGE.depot_roots["/studio2"] = Path(args.ps3_assets)
    if args.js_assets:
        BRIDGE.depot_roots["/studio3"] = Path(args.js_assets)
    if args.server_data or args.ps3_assets or args.js_assets:
        BRIDGE.save_sources()
    print(f"KotK depot: {BRIDGE.depot_roots['/studio2']}" + ("" if Path(BRIDGE.depot_roots['/studio2']).is_dir() else "  (not found)"))
    print(f"Just Survive: {BRIDGE.depot_roots['/studio3']}" + ("" if Path(BRIDGE.depot_roots['/studio3']).is_dir() else "  (not found)"))
    print(f"Server appearance data: {BRIDGE.server_data}" + ("" if Path(BRIDGE.server_data).is_dir() else
          "  (not found - cosmetic variants unavailable; pass --server-data <emulator>\\data\\2016)"))
    if args.restart and stop_running_hub(args.port):
        print(f'Stopped the hub that was already running on port {args.port}.')
    if not args.no_browser:
        from urllib.request import urlopen
        try:
            with urlopen(f'http://127.0.0.1:{args.port}/api/health', timeout=1) as existing:
                health = json.load(existing)
            if health.get('application') == 'h1z1-devhub':
                # Attaching to a hub that is already up is only right when it is
                # running THIS code. Doing it regardless meant editing the tool and
                # running the launcher again quietly kept the old server, serving the
                # new page from disk on top of it - which breaks in ways that look
                # like the feature is broken rather than like the hub needs restarting.
                from asset_bridge import code_stamp
                if health.get('code') and health['code'] != code_stamp.current():
                    print('A H1Z1 Dev Hub is already running on port '
                          f'{args.port}, but it started before the current code was written.')
                    print('Re-run with --restart to stop it and start this code instead.')
                    print('It will keep serving the old behaviour no matter how often you reload the page,')
                    print('because only the page is read from disk - the Python is whatever it started with.')
                    print('')
                    print('Stop it first, then run this again:')
                    print(f'  PowerShell:  Get-NetTCPConnection -LocalPort {args.port} -State Listen | '
                          'ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force }}'.replace('{{', '{').replace('}}', '}'))
                    print('  or just close the window it is running in.')
                    return
                webbrowser.open(f'http://127.0.0.1:{args.port}/')
                print('Opened the running H1Z1 Dev Hub.')
                return
        except (OSError, ValueError):
            pass
    pid_file = Path(DATA, 'projects', f'.hub-{args.port}.pid')
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(os.getpid()), encoding='utf-8')
    except OSError:
        pass
    paths = [path for path in args.paths if os.path.exists(path)]
    for missing in [path for path in args.paths if not os.path.exists(path)]:
        print(f"Not on this PC, skipped: {missing}")
    if not paths:
        detected = steam_paths.find_assets()
        if detected:
            print(f"Found H1Z1 at {detected}")
            paths.append(detected)
        else:
            print("H1Z1 was not found in any Steam library. Open it from the hub's file browser, "
                  "or pass its Resources\\Assets folder on the command line.")
    print(f"Projects, caches and builds: {DATA}")
    for path in paths:
        print(f"registered {len(STATE.add_path(path))} archive(s) from {path}")
    try:
        srv = HubServer(("127.0.0.1", args.port), Handler)
    except OSError as error:
        print(f'Port {args.port} is already in use ({error}).')
        print('Another H1Z1 Dev Hub is probably running. Run Start-DevHub.bat again - it stops the old one - '
              'or close the window it is running in.')
        return
    url = f"http://127.0.0.1:{args.port}/"
    print(f"pack2 editor running at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
