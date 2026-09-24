"""Search the extracted depot (extract_depot.py output) for text.

    py -3 search_extracted.py "StaticView|Lobby"              regex over txt/xml/gfx/lua (case-insensitive)
    py -3 search_extracted.py "Lobby" --types gfx,luac --max 20

Prints file, matching line (text tables) or the printable string around the hit
(binary files such as .gfx and .luac)."""
import argparse
import re
from pathlib import Path

from extract_depot import data_root

ROOT = data_root() / "extracted" / "z1br-depot"
TEXT = {"txt", "xml", "def", "lst", "crc"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pattern")
    parser.add_argument("--types", default="txt,xml,def,lst,gfx,lua")
    parser.add_argument("--max", type=int, default=40, help="hits per file")
    args = parser.parse_args()
    pat = re.compile(args.pattern.encode(), re.I)
    for ext in args.types.split(","):
        folder = ROOT / ext
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            data = path.read_bytes()
            hits = 0
            if ext in TEXT:
                for n, line in enumerate(data.split(b"\n"), 1):
                    if pat.search(line):
                        print(f"{path.name}:{n}: {line.strip()[:220].decode('latin-1')}")
                        hits += 1
                        if hits >= args.max:
                            break
            else:
                for m in pat.finditer(data):
                    s, e = m.start(), m.end()
                    while s > 0 and 32 <= data[s - 1] < 127 and m.start() - s < 120:
                        s -= 1
                    while e < len(data) and 32 <= data[e] < 127 and e - m.end() < 120:
                        e += 1
                    print(f"{path.name}@{m.start():#x}: {data[s:e].decode('latin-1')}")
                    hits += 1
                    if hits >= args.max:
                        break


if __name__ == "__main__":
    main()
