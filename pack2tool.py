#!/usr/bin/env python3
"""
pack2tool.py - unpack / repack Forgelight .pack2 archives (H1Z1, PlanetSide 2, ...)

Usage:
  python pack2tool.py list   <archive.pack2>
  python pack2tool.py unpack <archive.pack2> <out_dir>
  python pack2tool.py pack   <in_dir> <archive.pack2> [--no-compress]

Format (little-endian):
  Header (0x200 bytes):
    0x00  magic       "PAK\\x01"
    0x04  asset_count uint32
    0x08  file_length uint64
    0x10  map_offset  uint64   -> asset table
    0x18  unknown     uint64   (0x100)
    0x20  checksum    16 bytes (often zero; preserved verbatim on repack)
    ...   padding to 0x200
  Asset table (32 bytes each, sorted by hash):
    name_hash   uint64  CRC-64 (reversed Jones poly, init/xorout all-ones) of the UPPERCASED name
    offset      uint64
    data_length uint64  (stored size, incl. zip header if compressed)
    zip_flag    uint32  H1Z1: 0x01 = zlib, 0x00 / 0x10 = raw.  Detect by payload magic, not flag.
    data_hash   uint32  CRC-32 of the stored bytes (compressed blob incl. its 8-byte header, or raw data)
  Compressed asset payload:
    "\\xa1\\xb2\\xc3\\xd4" + uncompressed_length (uint32 BE) + zlib stream
  The asset named "{NAMELIST}" holds newline-separated file names, which is
  how hashes are mapped back to names.
"""
import json
import os
import struct
import sys
import zlib

MAGIC = b"PAK\x01"
ZIP_MAGIC = b"\xa1\xb2\xc3\xd4"
NAMELIST = "{NAMELIST}"
HEADER_SIZE = 0x200
ALIGN = 0x100
MANIFEST = "_pack2_manifest.json"

# ---------------------------------------------------------------- CRC-64
_POLY = 0x95AC9329AC4BC9B5  # bit-reversed Jones polynomial 0xAD93D23594C935A9
_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ _POLY if _c & 1 else _c >> 1
    _TABLE.append(_c)


def crc64(data: bytes) -> int:
    crc = 0xFFFFFFFFFFFFFFFF
    for b in data:
        crc = _TABLE[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFFFFFFFFFF


def name_hash(name: str) -> int:
    return crc64(name.upper().encode("utf-8"))  # names are hashed case-insensitively


NAMELIST_HASH = name_hash(NAMELIST)


# ---------------------------------------------------------------- reading
def read_archive(path):
    with open(path, "rb") as f:
        hdr = f.read(HEADER_SIZE)
        if hdr[:4] != MAGIC:
            raise SystemExit(f"{path}: not a .pack2 file (magic {hdr[:4]!r})")
        asset_count, file_len, map_off, unknown = struct.unpack_from("<IQQQ", hdr, 4)
        checksum = hdr[0x20:0x30]
        f.seek(map_off)
        table = f.read(asset_count * 32)
        entries = []
        for i in range(asset_count):
            h, off, ln, zf, dh = struct.unpack_from("<QQQII", table, i * 32)
            entries.append({"hash": h, "offset": off, "length": ln, "zip_flag": zf, "data_hash": dh})
        return {"unknown": unknown, "checksum": checksum.hex(), "entries": entries}


def is_compressed(raw: bytes) -> bool:
    """Compression is signalled by the payload magic, not reliably by zip_flag."""
    return len(raw) >= 10 and raw[:4] == ZIP_MAGIC and raw[8] == 0x78


def decode_payload(raw: bytes) -> bytes:
    if is_compressed(raw):
        (ulen,) = struct.unpack(">I", raw[4:8])
        data = zlib.decompress(raw[8:])
        if len(data) != ulen:
            raise ValueError("bad uncompressed length")
        return data
    return raw


def read_asset(f, e):
    f.seek(e["offset"])
    return decode_payload(f.read(e["length"]))


def load_names(f, entries):
    for e in entries:
        if e["hash"] == NAMELIST_HASH:
            text = read_asset(f, e).decode("utf-8", "replace")
            return [n for n in text.replace("\r", "").split("\n") if n]
    return []


def cmd_list(archive):
    info = read_archive(archive)
    with open(archive, "rb") as f:
        names = {name_hash(n): n for n in load_names(f, info["entries"])}
    names[NAMELIST_HASH] = NAMELIST
    print(f"{'hash':16}  {'offset':>10}  {'size':>10}  flag  name")
    for e in info["entries"]:
        n = names.get(e["hash"], "<unnamed>")
        print(f"{e['hash']:016x}  {e['offset']:10d}  {e['length']:10d}  0x{e['zip_flag']:02x}  {n}")
    print(f"{len(info['entries'])} assets")


def cmd_unpack(archive, out_dir):
    info = read_archive(archive)
    os.makedirs(out_dir, exist_ok=True)
    manifest = {"source": os.path.basename(archive), "unknown": info["unknown"],
                "checksum": info["checksum"], "assets": []}
    with open(archive, "rb") as f:
        names = {name_hash(n): n for n in load_names(f, info["entries"])}
        for e in info["entries"]:
            n = names.get(e["hash"])
            if e["hash"] == NAMELIST_HASH:
                n, fname = NAMELIST, None  # regenerated on pack
            elif n is None:
                fname = f"__unnamed_{e['hash']:016x}.bin"
            else:
                fname = n
            f.seek(e["offset"])
            raw = f.read(e["length"])
            compressed = is_compressed(raw)
            data = decode_payload(raw)
            if fname:
                dest = os.path.join(out_dir, fname)
                os.makedirs(os.path.dirname(dest) or out_dir, exist_ok=True)
                with open(dest, "wb") as o:
                    o.write(data)
            manifest["assets"].append({
                "hash": f"{e['hash']:016x}", "name": n, "file": fname,
                "zip_flag": e["zip_flag"], "compressed": compressed, "data_hash": e["data_hash"],
                "crc32_ok": (zlib.crc32(raw) & 0xFFFFFFFF) == e["data_hash"],
            })
    with open(os.path.join(out_dir, MANIFEST), "w") as m:
        json.dump(manifest, m, indent=1)
    unnamed = sum(1 for a in manifest["assets"] if a["name"] is None)
    print(f"unpacked {len(manifest['assets'])} assets to {out_dir} ({unnamed} unnamed)")


# ---------------------------------------------------------------- writing
def write_archive(path, assets, unknown=ALIGN, checksum=b"\0" * 16):
    """assets: iterable of (name_hash, data_bytes, compressed_bool, zip_flag).
    Payloads are 256-byte aligned; the table is sorted by hash (engine binary-searches it)."""
    with open(path, "wb") as out:
        out.write(b"\0" * HEADER_SIZE)
        table = []
        for h, data, compressed, zf in assets:
            out.write(b"\0" * ((-out.tell()) % ALIGN))
            off = out.tell()
            if compressed:
                blob = ZIP_MAGIC + struct.pack(">I", len(data)) + zlib.compress(data, 9)
            else:
                blob = data
            out.write(blob)
            table.append((h, off, len(blob), zf, zlib.crc32(blob) & 0xFFFFFFFF))  # CRC of stored bytes
        out.write(b"\0" * ((-out.tell()) % ALIGN))
        map_off = out.tell()
        table.sort(key=lambda t: t[0])
        for t in table:
            out.write(struct.pack("<QQQII", *t))
        out.write(b"\0" * ((-out.tell()) % ALIGN))
        file_len = out.tell()
        out.seek(0)
        out.write(MAGIC + struct.pack("<IQQQ", len(table), file_len, map_off, unknown)
                  + checksum[:16].ljust(16, b"\0"))
    return file_len, len(table)


def build_namelist(names):
    return ("\n".join(names) + "\n").encode("utf-8") if names else b"\n"


def flag_for(compressed, template=None):
    """Derive a zip_flag: keep the template's upper bits, bit 0 mirrors compression."""
    base = (template & ~0x1) if template is not None else 0x0
    return base | (0x1 if compressed else 0x0)


def cmd_pack(in_dir, archive, compress=True):
    mpath = os.path.join(in_dir, MANIFEST)
    manifest = {"unknown": ALIGN, "checksum": "00" * 16, "assets": []}
    if os.path.exists(mpath):
        with open(mpath) as m:
            manifest = json.load(m)
    known = {a["file"]: a for a in manifest["assets"] if a.get("file")}

    files = []
    for root, _, fns in os.walk(in_dir):
        for fn in fns:
            rel = os.path.relpath(os.path.join(root, fn), in_dir).replace("\\", "/")
            if rel != MANIFEST:
                files.append(rel)
    files.sort()

    assets, names = [], []
    for rel in files:
        with open(os.path.join(in_dir, rel), "rb") as fh:
            data = fh.read()
        prev = known.get(rel)
        if rel.startswith("__unnamed_") and rel.endswith(".bin"):
            h = int(rel[len("__unnamed_"):-4], 16)
        else:
            h = name_hash(rel)
            names.append(rel)
        if prev is not None:
            comp = prev.get("compressed", bool(prev["zip_flag"] & 1)) and compress
            zf = flag_for(comp, prev["zip_flag"])
        else:
            comp = compress
            zf = flag_for(comp)
        assets.append((h, data, comp, zf))

    nl_prev = next((a for a in manifest["assets"] if a["name"] == NAMELIST), None)
    nl_comp = (nl_prev.get("compressed", True) if nl_prev else True) and compress
    assets.append((NAMELIST_HASH, build_namelist(names), nl_comp,
                   flag_for(nl_comp, nl_prev["zip_flag"] if nl_prev else None)))

    file_len, n = write_archive(archive, assets, manifest.get("unknown", ALIGN),
                                bytes.fromhex(manifest.get("checksum", "00" * 16)))
    print(f"packed {n} assets -> {archive} ({file_len} bytes)")


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 1
    cmd = argv[1]
    if cmd == "list":
        cmd_list(argv[2])
    elif cmd == "unpack" and len(argv) >= 4:
        cmd_unpack(argv[2], argv[3])
    elif cmd == "pack" and len(argv) >= 4:
        cmd_pack(argv[2], argv[3], compress="--no-compress" not in argv)
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
