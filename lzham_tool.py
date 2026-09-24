"""lzham_tool.py - inspect, verify, decode, encode and benchmark H1Z1 terrain LZHAM files.

    py -3 lzham_tool.py info    FILE...                    container, stream flags, ratio (+ --decode)
    py -3 lzham_tool.py verify  FILE|DIR|GLOB... [-j N]    decode everything, check adler32 + size
    py -3 lzham_tool.py decode  FILE... -o DIR [-j N]      write payloads (.bin; CTG also as .dds)
    py -3 lzham_tool.py encode  PAYLOAD -o FILE --magic CNK0 --version N
    py -3 lzham_tool.py recompress FILE... -o DIR [-j N]   decode, re-encode with lzcomp, verify
    py -3 lzham_tool.py bench   FILE                       reference vs fast decoder vs encoder

Folders are searched for *.cnk and *.ctg_pc. -j sets worker processes (default: cores - 1).
lzham/FORMAT.md explains the format.
"""
from __future__ import annotations

import argparse
import glob
import sys
import time
from pathlib import Path

from lzham import read_container, write_container, ctg_textures, decompress_stream, \
    decompress_stream_reference, compress_stream
from lzham.batch import decode_files, default_workers


def expand(items):
    out = []
    for item in items:
        p = Path(item)
        if p.is_dir():
            out += sorted(str(x) for x in p.rglob('*') if x.suffix.lower() in ('.cnk', '.ctg_pc'))
        elif any(ch in item for ch in '*?['):
            out += sorted(glob.glob(item, recursive=True))
        else:
            out.append(item)
    return out


def bar(done, total, path, cached):
    if done == total or done % max(1, total // 50) == 0:
        print(f'\r  {done}/{total} {"(cache) " if cached else ""}{Path(path).name[:40]:40s}', end='', flush=True)


def cmd_info(a):
    for f in expand(a.files):
        raw = Path(f).read_bytes()
        c = read_container(raw)
        s = c.stream
        flags = s[2] >> 6
        print(f'{Path(f).name}: {c.magic} v{c.version}  {c.compressed:,} -> {c.uncompressed:,} bytes '
              f'({c.compressed / max(1, c.uncompressed):.1%})  zlib {s[0]:02X} {s[1]:02X} '
              f'(window 2^{(s[0] >> 4) + 15})  fast_updating={flags >> 1} polar={flags & 1}  '
              f'first block: {("sync", "compressed", "raw", "eof")[(s[2] >> 4) & 3]}')
        if a.decode:
            t = time.time()
            payload = c.decode()
            print(f'   decoded {len(payload):,} bytes in {time.time() - t:.2f}s, adler32 ok')
            if c.magic.startswith('CTG'):
                for i, tex in enumerate(ctg_textures(payload)):
                    w, h = int.from_bytes(tex[16:20], 'little'), int.from_bytes(tex[12:16], 'little')
                    print(f'   texture {i}: {tex[84:88].decode("latin-1")} {w}x{h} '
                          f'{"colour" if i % 2 == 0 else "normal/spec"}  {len(tex):,} bytes')


def cmd_verify(a):
    files = expand(a.files)
    print(f'verifying {len(files)} files on {a.j or default_workers()} workers')
    bad, total_in, total_out, t = [], 0, 0, time.time()
    for path, payload in decode_files(files, a.j, a.cache, bar, on_error=lambda p, e: bad.append(f'{p}: {e}')):
        total_out += len(payload)
        total_in += Path(path).stat().st_size
    print(f'\n{len(files) - len(bad)} ok, {len(bad)} failed, {total_in:,} -> {total_out:,} bytes '
          f'in {time.time() - t:.1f}s')
    for b in bad:
        print('  FAILED', b)
    return 1 if bad else 0


def cmd_decode(a):
    out = Path(a.o)
    out.mkdir(parents=True, exist_ok=True)
    for path, payload in decode_files(expand(a.files), a.j, a.cache, bar):
        name = Path(path).name
        (out / f'{name}.bin').write_bytes(payload)
        if name.lower().endswith('.ctg_pc'):
            for i, tex in enumerate(ctg_textures(payload)):
                (out / f'{name}.{i}.dds').write_bytes(tex)
    print(f'\nwritten to {out}')


def cmd_encode(a):
    payload = Path(a.payload).read_bytes()
    t = time.time()
    data = write_container(a.magic, a.version, payload, compress=not a.store, chain=a.chain)
    Path(a.o).write_bytes(data)
    print(f'{a.o}: {len(payload):,} -> {len(data):,} bytes in {time.time() - t:.1f}s (verified)')


def _recompress(job):
    src, dst, chain = job
    raw = Path(src).read_bytes()
    c = read_container(raw)
    payload = c.decode()
    t = time.time()
    data = write_container(c.magic, c.version, payload, compress=True, chain=chain)
    Path(dst).write_bytes(data)
    return src, len(raw), len(data), time.time() - t


def cmd_recompress(a):
    from concurrent.futures import ProcessPoolExecutor, as_completed
    out = Path(a.o)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(f, str(out / Path(f).name), a.chain) for f in expand(a.files)]
    game = ours = 0
    with ProcessPoolExecutor(a.j or default_workers()) as pool:
        for fut in as_completed([pool.submit(_recompress, j) for j in jobs]):
            src, g, o, dt = fut.result()
            game += g
            ours += o
            print(f'  {Path(src).name:30s} game {g:>10,}  ours {o:>10,}  ({o / max(1, g):.0%})  {dt:5.1f}s')
    print(f'total game {game:,}  ours {ours:,}  ({ours / max(1, game):.0%})')


def cmd_bench(a):
    raw = Path(a.file).read_bytes()
    c = read_container(raw)
    for label, fn in (('reference decoder', decompress_stream_reference), ('fast decoder', decompress_stream)):
        t = time.time()
        payload = fn(c.stream)
        dt = time.time() - t
        print(f'{label:18s} {dt:6.2f}s  {len(payload) / dt / 1e6:5.2f} MB/s out')
    t = time.time()
    s = compress_stream(payload, chain=a.chain)
    dt = time.time() - t
    print(f'{"encoder":18s} {dt:6.2f}s  {len(payload) / dt / 1e6:5.2f} MB/s in   {len(s):,} bytes '
          f'(game {len(c.stream):,}, {len(s) / len(c.stream):.0%})')
    assert decompress_stream(s) == payload
    print('round trip ok')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('info'); p.add_argument('files', nargs='+'); p.add_argument('--decode', action='store_true')
    p.set_defaults(fn=cmd_info)
    for name, fn in (('verify', cmd_verify), ('decode', cmd_decode)):
        p = sub.add_parser(name); p.add_argument('files', nargs='+'); p.add_argument('-j', type=int)
        p.add_argument('--cache', help='folder for decoded payloads, keyed by SHA-1')
        if name == 'decode':
            p.add_argument('-o', required=True)
        p.set_defaults(fn=fn)
    p = sub.add_parser('encode'); p.add_argument('payload'); p.add_argument('-o', required=True)
    p.add_argument('--magic', default='CNK0'); p.add_argument('--version', type=int, default=1)
    p.add_argument('--store', action='store_true', help='stored blocks, no compression')
    p.add_argument('--chain', type=int, default=24); p.set_defaults(fn=cmd_encode)
    p = sub.add_parser('recompress'); p.add_argument('files', nargs='+'); p.add_argument('-o', required=True)
    p.add_argument('-j', type=int); p.add_argument('--chain', type=int, default=24); p.set_defaults(fn=cmd_recompress)
    p = sub.add_parser('bench'); p.add_argument('file'); p.add_argument('--chain', type=int, default=24)
    p.set_defaults(fn=cmd_bench)
    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == '__main__':
    sys.exit(main())
