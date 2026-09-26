"""DXT5 DDS encoding for skin builds: byte-identical to the original encoder, fast.

Building every draft re-encoded every texture in pure Python, one pixel at a time
through ``min(range(n), key=lambda ...)``: 61 drafts took well over ten minutes.
Three things make it fast without changing a single output byte:

* each block resolves each distinct alpha and colour once (a 4x4 block usually
  holds a handful), with the same nearest-and-first-on-ties rule as before;
* a large texture's block rows are split across worker processes;
* the result is kept on disk under a hash of the pixels, so a texture that has
  not changed is never encoded again - rebuilding an untouched skin costs a hash.

Standard library only, like the rest of the hub.
"""
import hashlib
import os
import struct
import threading
from pathlib import Path

CACHE_DIR = None            # set by the hub: <data>/cache/dds; None = no disk cache
PARALLEL_MIN_TEXELS = 256 * 256
_pool = None
_pool_lock = threading.Lock()
_ENCODER_VERSION = b'dxt5-v1'


def _c565(v):
    return ((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31


def _to565(r, g, b):
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def _mip(cur, cw, ch):
    """Next mip level by a 2x2 box filter (edge texels repeated), as before."""
    nw, nh = max(1, cw // 2), max(1, ch // 2)
    nxt = bytearray(nw * nh * 4)
    for y in range(nh):
        r0 = min(ch - 1, y * 2) * cw * 4
        r1 = min(ch - 1, y * 2 + 1) * cw * 4
        o2 = y * nw * 4
        for x in range(nw):
            a = min(cw - 1, x * 2) * 4
            b = min(cw - 1, x * 2 + 1) * 4
            p, q, s, t = r0 + a, r0 + b, r1 + a, r1 + b
            nxt[o2] = (cur[p] + cur[q] + cur[s] + cur[t]) // 4
            nxt[o2 + 1] = (cur[p + 1] + cur[q + 1] + cur[s + 1] + cur[t + 1]) // 4
            nxt[o2 + 2] = (cur[p + 2] + cur[q + 2] + cur[s + 2] + cur[t + 2]) // 4
            nxt[o2 + 3] = (cur[p + 3] + cur[q + 3] + cur[s + 3] + cur[t + 3]) // 4
            o2 += 4
    return nw, nh, nxt


def _encode_rows(px, lw, lh, by0, by1, top):
    """DXT5 blocks for block rows by0..by1 of a level; `px` holds texel rows from `top`."""
    body = bytearray()
    pack = struct.pack
    for by in range(by0, by1):
        ys = [min(lh - 1, by * 4 + r) - top for r in range(4)]
        for bx in range((lw + 3) // 4):
            xs = [min(lw - 1, bx * 4 + c) * 4 for c in range(4)]
            offs = [(y * lw * 4) + x for y in ys for x in xs]
            al = [px[o + 3] for o in offs]
            a0, a1 = max(al), min(al)
            if a0 == a1:
                body += bytes((a0, a1)) + b'\0' * 6
            else:
                tab = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
                memo = {}
                bits = 0
                for i, a in enumerate(al):
                    k = memo.get(a)
                    if k is None:
                        best, bd = 0, abs(tab[0] - a)
                        for j in range(1, 8):
                            d = abs(tab[j] - a)
                            if d < bd:
                                best, bd = j, d
                        memo[a] = k = best
                    bits |= k << (3 * i)
                body += bytes((a0, a1)) + bits.to_bytes(6, 'little')
            rs = [px[o] for o in offs]
            gs = [px[o + 1] for o in offs]
            bs = [px[o + 2] for o in offs]
            c0, c1 = _to565(max(rs), max(gs), max(bs)), _to565(min(rs), min(gs), min(bs))
            if c0 < c1:
                c0, c1 = c1, c0
            if c0 == c1:
                body += pack('<HHI', c0, c1, 0)
                continue
            e0, e1 = _c565(c0), _c565(c1)
            pal = [e0, e1, tuple((2 * x + y) // 3 for x, y in zip(e0, e1)),
                   tuple((x + 2 * y) // 3 for x, y in zip(e0, e1))]
            memo = {}
            idx = 0
            for i in range(16):
                key = (rs[i], gs[i], bs[i])
                k = memo.get(key)
                if k is None:
                    r, g, b = key
                    best, bd = 0, None
                    for j in range(4):
                        pr, pg, pb = pal[j]
                        d = (pr - r) ** 2 + (pg - g) ** 2 + (pb - b) ** 2
                        if bd is None or d < bd:
                            best, bd = j, d
                    memo[key] = k = best
                idx |= k << (2 * i)
            body += pack('<HHI', c0, c1, idx)
    return bytes(body)


def _executor():
    global _pool
    with _pool_lock:
        if _pool is None:
            from concurrent.futures import ProcessPoolExecutor
            import multiprocessing
            _pool = ProcessPoolExecutor(max_workers=max(1, min(12, (os.cpu_count() or 2) - 1)),
                                        mp_context=multiprocessing.get_context('spawn'))
        return _pool


def _encode_level(px, lw, lh, parallel):
    rows = (lh + 3) // 4
    if not parallel or lw * lh < PARALLEL_MIN_TEXELS or rows < 8:
        return _encode_rows(px, lw, lh, 0, rows, 0)
    try:
        pool = _executor()
        step = max(4, rows // (pool._max_workers * 2))
        jobs = []
        for by0 in range(0, rows, step):
            by1 = min(rows, by0 + step)
            top, bottom = by0 * 4, min(lh, by1 * 4)
            jobs.append(pool.submit(_encode_rows, bytes(px[top * lw * 4:bottom * lw * 4]), lw, lh, by0, by1, top))
        # A wedged worker must not hold a build forever; 10 minutes is far past any real texture.
        return b''.join(job.result(timeout=600) for job in jobs)
    except Exception:           # no worker processes available here: encode in this one
        # A broken or wedged pool used to stay in place, so every later texture in this hub fell
        # back to encoding in one process (minutes each) until a restart: drop it and start a
        # fresh pool next time.
        _discard_pool()
        return _encode_rows(px, lw, lh, 0, rows, 0)


def _discard_pool():
    global _pool
    with _pool_lock:
        pool, _pool = _pool, None
    if pool is not None:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


def _header(w, h, levels):
    hdr = bytearray(128)
    hdr[0:4] = b'DDS '
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x80000 | (0x20000 if levels > 1 else 0)
    struct.pack_into('<IIIIII', hdr, 4, 124, flags, h, w, max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 16, 0)
    struct.pack_into('<I', hdr, 28, levels)
    struct.pack_into('<II', hdr, 76, 32, 0x4)
    hdr[84:88] = b'DXT5'
    struct.pack_into('<I', hdr, 108, 0x1000 | (0x400008 if levels > 1 else 0))
    return bytes(hdr)


def encode_dxt5(w, h, rgba, mips=False, parallel=True):
    """RGBA -> DXT5 DDS (bounding-box endpoints). mips=True adds a full mip chain (box filter)."""
    key = None
    if CACHE_DIR:
        digest = hashlib.sha1(_ENCODER_VERSION + struct.pack('<III', w, h, int(bool(mips))))
        digest.update(rgba)
        key = Path(CACHE_DIR) / digest.hexdigest()[:2] / (digest.hexdigest() + '.dds')
        try:
            return key.read_bytes()
        except OSError:
            pass
    levels = []
    cw, ch, cur = w, h, rgba
    while True:
        levels.append((cw, ch, cur))
        if not mips or (cw == 1 and ch == 1):
            break
        cw, ch, cur = _mip(cur, cw, ch)
    out = _header(w, h, len(levels)) + b''.join(_encode_level(px, lw, lh, parallel) for lw, lh, px in levels)
    if key is not None:
        try:
            key.parent.mkdir(parents=True, exist_ok=True)
            tmp = key.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
            tmp.write_bytes(out)
            os.replace(tmp, key)
        except OSError:
            pass
    return out
