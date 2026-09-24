r"""Unpack the Z1BR / KotK depot client into a plain folder tree.

    py -3 extract_depot.py                    extract everything (skips files already extracted)
    py -3 extract_depot.py --out D:\somewhere --only txt,xml,gfx

Every file from Resources\\Assets\\Assets_000..255.pack (the shipped packs; overlay
packs added later are left out) is written to <out>\\<extension>\\<name>, CRC-checked,
and listed in <out>\\index.json with the pack it came from. Names that appear in more
than one pack keep the first copy; differing duplicates are listed in the index.
The loose game folders (UI, Locale, CommonData...) are copied too, and the Lua
scripts compiled into H1Z1.exe are saved as bytecode chunks under lua\\."""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pack1tool
import steam_paths

LOOSE = ("UI", "Locale", "CommonData", "GraphicsData")


def data_root():
    import os
    marker = Path(os.environ.get("LOCALAPPDATA", Path.home()), "h1z1-devhub", "data-root.txt")
    try:
        return Path(marker.read_text(encoding="utf-8").strip())
    except OSError:
        return Path.home() / "h1z1-devhub-data"


def extract_lua(exe, out):
    """Compiled Lua 5.1 chunks ("\\x1bLuaQ") embedded in the exe, named by their @source."""
    data = exe.read_bytes()
    lua = out / "lua"
    lua.mkdir(parents=True, exist_ok=True)
    starts = [m.start() for m in re.finditer(rb"\x1bLuaQ", data)]
    names = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else min(len(data), start + (4 << 20))
        chunk = data[start:end]
        m = re.search(rb"@([A-Za-z0-9_]+\.lua)", chunk[:512])
        name = m.group(1).decode() if m else f"chunk_{i:03d}.lua"
        (lua / (name + "c")).write_bytes(chunk)
        names.append(name)
    return names


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=data_root() / "extracted" / "z1br-depot")
    parser.add_argument("--only", help="comma-separated extensions to extract (default: all)")
    args = parser.parse_args()
    assets = steam_paths.find_assets(steam_paths.KOTK_DEPOT)
    if not assets:
        sys.exit("KotK depot (app_433850/depot_433851) not found")
    client = Path(assets).parent.parent
    packs = sorted(p for p in Path(assets).glob("Assets_*.pack") if re.fullmatch(r"Assets_\d{3}\.pack", p.name) and int(p.stem[7:]) <= 255)
    only = {e.strip().lower().lstrip(".") for e in args.only.split(",")} if args.only else None
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    index, dupes, bad = {}, [], []
    t0, total = time.time(), 0
    for n, pack in enumerate(packs, 1):
        info = pack1tool.read_archive(str(pack))
        with open(pack, "rb") as h:
            for e in info["entries"]:
                name = e["name"]
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else "noext"
                if only and ext not in only:
                    continue
                if name in index:
                    if index[name]["crc"] != e["crc"]:
                        dupes.append({"name": name, "kept": index[name]["pack"], "also": pack.name})
                    continue
                target = out / ext / name
                index[name] = {"pack": pack.name, "size": e["length"], "crc": e["crc"], "path": f"{ext}/{name}"}
                if target.is_file() and target.stat().st_size == e["length"]:
                    continue
                data = pack1tool.read_asset(h, e)
                if pack1tool.verify(e, data) is False:
                    bad.append(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                total += len(data)
        print(f"[{n}/{len(packs)}] {pack.name}  files so far {len(index)}  {total / 1e9:.2f} GB written  {time.time() - t0:.0f}s", flush=True)
    for folder in LOOSE:
        src = client / folder
        if src.is_dir() and not only:
            shutil.copytree(src, out / "_client" / folder, dirs_exist_ok=True)
    lua = [] if only else extract_lua(client / "H1Z1.exe", out)
    summary = {"source": str(client), "packs": len(packs), "files": len(index), "crcMismatches": bad,
               "differingDuplicates": dupes, "luaChunks": lua, "files_by_name": index}
    (out / "index.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    by_ext = {}
    for meta in index.values():
        ext = meta["path"].split("/", 1)[0]
        by_ext[ext] = by_ext.get(ext, 0) + 1
    print(f"done: {len(index)} files in {out}  ({len(bad)} CRC mismatches, {len(dupes)} differing duplicates, {len(lua)} Lua chunks)")
    print("by type:", ", ".join(f"{k} {v}" for k, v in sorted(by_ext.items(), key=lambda kv: -kv[1])))


if __name__ == "__main__":
    main()
