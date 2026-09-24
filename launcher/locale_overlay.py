"""Custom text (skin names, descriptions) for the Z1BR client without changing the game's files.

The client reads its strings only from "./locale/<lang>_data.dir|.dat" under its WORKING
DIRECTORY (H1Z1.exe 0xdc8c90 formats "%s%s_data.dir" with the fixed prefix at 0xda48d0; the
setter 0xda48e0 is never called), never from packs. So the launcher can start the client from
a folder of its own: every top-level entry of the client folder linked in (directory junctions
and hard links, nothing copied or changed), except Locale, which is a real folder holding the
stock files plus the custom strings merged in.

Locale format (decoded from the files and the loader):
  .dat  UTF-8 with BOM, CRLF lines "<key>\\t<ucdt|ugdt>\\t<text>"
  .dir  "## Name:\\tvalue" header lines (the loader only reads Format / CidOutput), then CRLF
        lines "<key>\\t<byte offset into .dat>\\t<byte length>\\td", sorted by key (unsigned)
  key   Jenkins lookup2 (seed 0) of "Global.Text.<id>" - the id is an item's NAME_ID /
        DESCRIPTION_ID (matches 6,559 of the 8,254 en_us keys for ids 1-20000).

Strings come from <server>/data/custom/locale_strings.json: {"<id>": "text"}, written by the
H1Z1 Dev Hub's Z1BR skin build next to its other data/custom files.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

STRINGS_FILE = Path("data", "custom", "locale_strings.json")


def lookup2(data, initval=0):
    """Bob Jenkins' lookup2 hash, as the client keys its locale entries."""
    def mix(a, b, c):
        a = (a - b - c) & 0xffffffff; a ^= c >> 13
        b = (b - c - a) & 0xffffffff; b ^= (a << 8) & 0xffffffff
        c = (c - a - b) & 0xffffffff; c ^= b >> 13
        a = (a - b - c) & 0xffffffff; a ^= c >> 12
        b = (b - c - a) & 0xffffffff; b ^= (a << 16) & 0xffffffff
        c = (c - a - b) & 0xffffffff; c ^= b >> 5
        a = (a - b - c) & 0xffffffff; a ^= c >> 3
        b = (b - c - a) & 0xffffffff; b ^= (a << 10) & 0xffffffff
        c = (c - a - b) & 0xffffffff; c ^= b >> 15
        return a, b, c

    a = b = 0x9e3779b9
    c = initval
    k = data
    while len(k) >= 12:
        a = (a + int.from_bytes(k[0:4], "little")) & 0xffffffff
        b = (b + int.from_bytes(k[4:8], "little")) & 0xffffffff
        c = (c + int.from_bytes(k[8:12], "little")) & 0xffffffff
        a, b, c = mix(a, b, c)
        k = k[12:]
    c = (c + len(data)) & 0xffffffff
    # the tail: bytes 8-10 go to c shifted up one byte (c's low byte holds the length)
    for i, byte in enumerate(k):
        if i < 4:
            a = (a + (byte << (8 * i))) & 0xffffffff
        elif i < 8:
            b = (b + (byte << (8 * (i - 4)))) & 0xffffffff
        else:
            c = (c + (byte << (8 * (i - 7)))) & 0xffffffff
    return mix(a, b, c)[2]


def text_key(string_id):
    return lookup2(f"Global.Text.{int(string_id)}".encode("ascii"))


def load_strings(server_dir):
    path = Path(server_dir) / STRINGS_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {int(k): " ".join(str(v).split()) for k, v in raw.items() if str(k).isdigit() and str(v).strip()}


def merge(dir_bytes, dat_bytes, strings):
    """Stock .dir/.dat plus the strings -> new (.dir, .dat, added, skipped). Stock entries keep
    their bytes and offsets; a string whose key the stock file already has is left out."""
    lines = dir_bytes.split(b"\r\n")
    header = [l for l in lines if l.startswith(b"#")]
    entries = {}
    for line in lines:
        if line and not line.startswith(b"#"):
            key = int(line.split(b"\t", 1)[0])
            entries[key] = line
    dat = bytearray(dat_bytes)
    if not dat.endswith(b"\r\n"):
        dat += b"\r\n"
    added, skipped = [], []
    for string_id, text in sorted(strings.items()):
        key = text_key(string_id)
        if key in entries:
            skipped.append(string_id)
            continue
        record = f"{key}\tucdt\t{text}".encode("utf-8")
        entries[key] = f"{key}\t{len(dat)}\t{len(record)}\td".encode("ascii")
        dat += record + b"\r\n"
        added.append(string_id)
    header = [f"## Count:\t{len(entries)}".encode("ascii") if h.startswith(b"## Count:") else h for h in header]
    body = [entries[k] for k in sorted(entries)]
    return b"\r\n".join(header + body) + b"\r\n", bytes(dat), added, skipped


def lookup(dir_bytes, dat_bytes, string_id):
    """Read a string back the way the client does (for checks)."""
    key = text_key(string_id)
    for line in dir_bytes.split(b"\r\n"):
        if line.startswith(f"{key}\t".encode()):
            _, offset, length, _ = line.split(b"\t")
            record = dat_bytes[int(offset):int(offset) + int(length)].decode("utf-8")
            return record.split("\t", 2)[2]
    return None


def sync_in_place(client_dir, strings, backup_dir, log=print):
    """Keep <client>/Locale = the stock files (kept in backup_dir) plus the custom strings.

    The client only starts from its own folder (from any other working directory it dies at
    "Beginning Startup"), so its Locale files themselves carry the custom text. Every merge starts
    from the backed-up originals, so it is idempotent; with no strings the originals go back.
    Returns the number of strings in place."""
    locale, backup = Path(client_dir) / "Locale", Path(backup_dir)
    pairs = [p for p in sorted(locale.glob("*_data.dat")) if p.with_suffix(".dir").exists()]
    if not strings:
        restored = 0
        for dat in pairs:
            for f in (dat, dat.with_suffix(".dir")):
                original = backup / f.name
                if original.exists() and f.read_bytes() != original.read_bytes():
                    f.write_bytes(original.read_bytes())
                    restored += 1
        if restored:
            log(f"Custom text removed: restored {restored} original locale files")
        return 0
    backup.mkdir(parents=True, exist_ok=True)
    added_max = 0
    for dat in pairs:
        for f in (dat, dat.with_suffix(".dir")):
            if not (backup / f.name).exists():
                shutil.copy2(f, backup / f.name)  # the first time only: the game's own file
        new_dir, new_dat, added, skipped = merge((backup / dat.with_suffix(".dir").name).read_bytes(),
                                                 (backup / dat.name).read_bytes(), strings)
        for f, data in ((dat, new_dat), (dat.with_suffix(".dir"), new_dir)):
            if f.read_bytes() != data:
                f.write_bytes(data)
        added_max = max(added_max, len(added))
        if skipped:
            log(f"locale {dat.stem}: {len(skipped)} custom string ids already used by the game, left out: {skipped[:5]}")
    log(f"Custom text: {added_max} strings in the game's locale (originals kept in {backup})")
    return added_max


def _is_link(path):
    try:
        return path.is_symlink() or bool(os.lstat(path).st_file_attributes & 0x400)  # reparse point
    except OSError:
        return False


def _link(src, dst):
    if src.is_dir():
        subprocess.run(["cmd", "/c", "mklink", "/J", str(dst), str(src)], capture_output=True, check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)  # another volume: small top-level files only


def build_root(client_dir, root, strings, log=print):
    """Make <root> a working directory for the client: the client folder's entries linked in,
    Locale holding the merged strings. Returns root. Never deletes through a link: junctions
    are removed with rmdir (the link only), files with remove."""
    client_dir, root = Path(client_dir), Path(root)
    root.mkdir(parents=True, exist_ok=True)
    wanted = {p.name.lower(): p for p in client_dir.iterdir() if p.name.lower() not in ("locale", "logs")}
    for entry in root.iterdir():
        if entry.name.lower() in ("locale", "logs"):
            continue
        src = wanted.get(entry.name.lower())
        stale = src is None or (entry.is_dir() and not _is_link(entry))
        if stale:
            (os.rmdir if entry.is_dir() else os.remove)(entry)
    for name, src in wanted.items():
        dst = root / src.name
        if not dst.exists() and not _is_link(dst):
            _link(src, dst)
    locale_src, locale = client_dir / "Locale", root / "Locale"
    if locale.exists() and _is_link(locale):
        os.rmdir(locale)
    locale.mkdir(exist_ok=True)
    total = 0
    for entry in locale.iterdir():
        os.remove(entry)  # hard links / our own merged files
    for src in locale_src.iterdir():
        dst = locale / src.name
        paired = src.with_suffix(".dat" if src.suffix.lower() == ".dir" else ".dir")
        if src.suffix.lower() == ".dir" and paired.exists():
            continue  # written together with its .dat
        if src.suffix.lower() == ".dat" and paired.exists():
            new_dir, new_dat, added, skipped = merge(paired.read_bytes(), src.read_bytes(), strings)
            dst.write_bytes(new_dat)
            (locale / paired.name).write_bytes(new_dir)
            total = max(total, len(added))
            if skipped:
                log(f"locale {src.stem}: {len(skipped)} custom string ids already used by the game, left out: {skipped[:5]}")
            continue
        _link(src, dst)
    log(f"Custom text: {total} strings merged into the launcher's locale folder ({root})")
    return root
