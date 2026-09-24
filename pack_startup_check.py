"""pack_startup_check.py [pack ...] - replay the client's start-up pack checks on .pack files.

Mirrors H1Z1.exe, decoded statically:
  * 0x157db10: each chunk's file list is read with one 0x2000-byte read; entries past it are
    never indexed;
  * 0x157de80: a free-range map is built from the gaps between the entries' data (in list
    order, each gap = entry offset - end of the previous entry), then every chunk reserves
    [chunk offset, chunk offset + 0x2000) through 0x1579c30, which extends the map past the
    known end and looks up the free block holding the chunk offset - no block = null
    dereference at 0x1579ca2 (the start-up crash).
With no arguments, checks every Assets_*.pack of the Z1BR client.
"""
import struct
import sys
from pathlib import Path

BLOCK = 0x2000
WARNINGS = []


def check(path):
    data = Path(path).read_bytes()
    chunks, entries = [], []
    at = 0
    while True:
        nxt, count = struct.unpack_from('>II', data, at)
        chunks.append(at)
        cur, used = at + 8, 8
        for _ in range(count):
            ln = struct.unpack_from('>I', data, cur)[0]
            used += 16 + ln
            if used > BLOCK:  # the client stops indexing this chunk here (not a crash)
                WARNINGS.append(f'{Path(path).name}: chunk at {at:#x} lists files past its 0x2000 read; those never load')
                break
            off, size = struct.unpack_from('>II', data, cur + 4 + ln)
            entries.append((off, size))
            cur += 16 + ln
        if not nxt:
            break
        at = nxt
    # free blocks from gaps (list order, as the client walks it)
    free, end = [], 0
    for off, size in entries:
        if off - end > 0:
            free.append([end, off - end])
        end = off + size
    for chunk in chunks:
        if chunk + BLOCK > end:  # 0x157b1e0: the map grows to cover the reservation
            free.append([end, chunk + BLOCK - end])
            end = chunk + BLOCK
        block = next((b for b in free if b[0] <= chunk < b[0] + b[1]), None)
        if block is None:
            return f'chunk at {chunk:#x}: no free block holds it -> client crash (0x1579ca2)'
        start, size = block
        free.remove(block)
        if chunk > start:
            free.append([start, chunk - start])
        tail = start + size - (chunk + BLOCK)
        if tail > 0:
            free.append([chunk + BLOCK, tail])
    return None


if __name__ == '__main__':
    paths = sys.argv[1:]
    if not paths:
        sys.path.insert(0, str(Path(__file__).parent / 'launcher'))
        import z1br_launcher
        s = z1br_launcher.load_settings()
        paths = sorted(Path(z1br_launcher.find_client(s), 'Resources', 'Assets').glob('Assets_*.pack'))
    bad = 0
    for p in paths:
        problem = check(p)
        if problem:
            bad += 1
            print(f'{Path(p).name}: {problem}')
    for warning in WARNINGS:
        print('warning:', warning)
    print(f'{len(paths)} packs checked, {bad} would crash the client at start-up')
    sys.exit(1 if bad else 0)
