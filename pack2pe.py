#!/usr/bin/env python3
"""
pack2pe.py - static inspector for Windows PE executables / DLLs (no third-party modules).

Reports: headers, link timestamp, sections with entropy, imports, exports, version resource,
Authenticode certificate names, TLS callbacks, overlay size, printable strings, and a packing /
protection verdict derived from entropy, import count and string density.  Pure metadata:
nothing is executed.
"""
import collections
import datetime
import math
import re
import struct


def entropy(b):
    if not b:
        return 0.0
    c = collections.Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def inspect(path, max_strings=400):
    with open(path, "rb") as f:
        d = f.read()
    r = {"path": path, "size": len(d)}
    if d[:2] != b"MZ":
        r["error"] = "not a PE file (no MZ header)"
        return r
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    if d[pe:pe + 4] != b"PE\0\0":
        r["error"] = "not a PE file (no PE signature)"
        return r
    machine, nsec, ts, _, _, optsz, chars = struct.unpack_from("<HHIIIHH", d, pe + 4)
    magic = struct.unpack_from("<H", d, pe + 24)[0]
    is64 = magic == 0x20B
    r["machine"] = {0x8664: "x64", 0x14C: "x86", 0xAA64: "arm64"}.get(machine, hex(machine))
    r["pe_format"] = "PE32+" if is64 else "PE32"
    r["link_timestamp"] = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    r["characteristics"] = [n for bit, n in ((0x2, "executable"), (0x2000, "dll"), (0x20, "large-address-aware")) if chars & bit]
    entry = struct.unpack_from("<I", d, pe + 24 + 16)[0]
    r["entry_point_rva"] = f"{entry:#x}"
    r["image_base"] = f"{struct.unpack_from('<Q' if is64 else '<I', d, pe + 24 + (24 if is64 else 28))[0]:#x}"
    ddir = pe + 24 + (112 if is64 else 96)
    dirs = [struct.unpack_from("<II", d, ddir + 8 * i) for i in range(16)]
    sec = pe + 24 + optsz
    secs = []
    for i in range(nsec):
        nm = d[sec + 40 * i:sec + 40 * i + 8].rstrip(b"\0").decode("latin-1", "replace")
        vs, va, rs, ro = struct.unpack_from("<IIII", d, sec + 40 * i + 8)
        ch = struct.unpack_from("<I", d, sec + 40 * i + 36)[0]
        body = d[ro:ro + rs]
        flags = [n for bit, n in ((0x20, "code"), (0x40, "data"), (0x80, "bss"), (0x20000000, "exec"), (0x40000000, "read"), (0x80000000, "write")) if ch & bit]
        secs.append({"name": nm, "va": va, "vsize": vs, "raw_off": ro, "raw_size": rs, "flags": flags,
                     "entropy": round(entropy(body[:4_000_000]), 2),
                     "printable_strings": len(re.findall(rb"[\x20-\x7e]{8,}", body[:8_000_000])),
                     "has_entry": va <= entry < va + max(vs, rs)})

    def rva2off(rva):
        for s in secs:
            if s["va"] <= rva < s["va"] + max(s["vsize"], s["raw_size"]):
                return s["raw_off"] + (rva - s["va"])
        return None

    def cstr(off):
        e = d.index(b"\0", off)
        return d[off:e].decode("latin-1", "replace")

    r["sections"] = [{**s, "va": f"{s['va']:#x}", "vsize": f"{s['vsize']:#x}", "raw_off": f"{s['raw_off']:#x}", "raw_size": f"{s['raw_size']:#x}"} for s in secs]
    overlay = max((s["raw_off"] + s["raw_size"] for s in secs), default=0)
    r["overlay_bytes"] = max(0, len(d) - overlay)
    # imports
    imports = []
    irva = dirs[1][0]
    off = rva2off(irva) if irva else None
    if off:
        i = 0
        while True:
            ilt, _, _, name, iat = struct.unpack_from("<IIIII", d, off + 20 * i)
            i += 1
            if not ilt and not name:
                break
            no = rva2off(name)
            funcs = []
            o = rva2off(ilt or iat)
            if o:
                while True:
                    v = struct.unpack_from("<Q" if is64 else "<I", d, o)[0]
                    if not v:
                        break
                    if v & (1 << (63 if is64 else 31)):
                        funcs.append(f"ordinal {v & 0xFFFF}")
                    else:
                        ho = rva2off(v & 0x7FFFFFFF)
                        funcs.append(cstr(ho + 2) if ho else "?")
                    o += 8 if is64 else 4
            imports.append({"dll": cstr(no) if no else "?", "count": len(funcs), "functions": funcs[:300]})
    r["imports"] = imports
    r["import_function_total"] = sum(x["count"] for x in imports)
    # exports
    exports = []
    erva = dirs[0][0]
    eo = rva2off(erva) if erva else None
    if eo:
        _, _, _, _, name, base, nfunc, nnames, addrf, addrn, addro = struct.unpack_from("<IIHHIIIIIII", d, eo)
        no = rva2off(name)
        r["export_module_name"] = cstr(no) if no else ""
        for i in range(min(nnames, 2000)):
            nr = struct.unpack_from("<I", d, rva2off(addrn) + 4 * i)[0]
            o = rva2off(nr)
            exports.append(cstr(o) if o else "?")
    r["exports"] = exports
    # version resource
    rrva, rsz = dirs[2]
    ver = {}
    if rrva:
        ro = rva2off(rrva)
        rs = d[ro:ro + rsz] if ro else b""
        for key in ("CompanyName", "FileDescription", "FileVersion", "InternalName", "LegalCopyright", "OriginalFilename", "ProductName", "ProductVersion"):
            k = key.encode("utf-16-le") + b"\0\0"
            p = rs.find(k)
            if p >= 0:
                q = p + len(k)
                while q < len(rs) and rs[q:q + 2] == b"\0\0":
                    q += 2
                m = re.match(rb"(?:[\x20-\x7e]\x00){1,200}", rs[q:q + 400])
                if m:
                    ver[key] = m.group(0).decode("utf-16-le")
    r["version_info"] = ver
    # certificate
    srva, ssz = dirs[4]
    cert_names = []
    if srva and ssz:
        cert = d[srva:srva + ssz]
        for ln, s in re.findall(rb"\x06\x03\x55\x04\x03[\x0c\x13\x1e]([\x01-\xff])([\x20-\x7e]+)", cert):
            cert_names.append(s.decode()[:ord(ln)])
    r["certificate_names"] = list(dict.fromkeys(cert_names))
    r["signed"] = bool(srva and ssz)
    r["tls_directory"] = bool(dirs[9][0])
    r["debug_directory"] = bool(dirs[6][0])
    # strings sample
    strs = re.findall(rb"[\x20-\x7e]{6,}", d)
    r["string_count"] = len(strs)
    interesting = [s.decode() for s in strs if re.search(rb"[A-Za-z]{4,}", s) and re.search(rb"[\\/.:]|[a-z][A-Z]|_", s)]
    r["strings_sample"] = interesting[:max_strings]
    rtti = sorted({m.decode() for m in re.findall(rb"\.\?AV([A-Za-z0-9_@]{3,80})@@", d)})
    r["rtti_class_names"] = rtti[:500]
    r["rtti_count"] = len(rtti)
    # verdict
    code_secs = [s for s in secs if "code" in s["flags"] or "exec" in s["flags"]]
    code_ent = max((s["entropy"] for s in code_secs), default=0)
    reasons = []
    if code_ent >= 7.4:
        reasons.append(f"code section entropy {code_ent} (compiled x64 code is normally 6.0-6.8)")
    if len(d) > 5_000_000 and r["import_function_total"] < 800:
        reasons.append(f"only {r['import_function_total']} imported functions for a {len(d) // 1_000_000} MB binary")
    if len(d) > 5_000_000 and r["string_count"] / max(1, len(d) // 1024) < 0.1:
        reasons.append("almost no readable strings per KB")
    if len(d) > 5_000_000 and not rtti:
        reasons.append("no MSVC RTTI type names at all")
    names = [s["name"] for s in secs]
    if len(names) != len(set(names)):
        reasons.append("duplicate section names (a protector appended its own section)")
    if any(n.lower() in (".vmp0", ".vmp1", ".themida", ".winlice", ".enigma1", ".upx0", ".upx1", ".petite", ".aspack") for n in names):
        reasons.append("known packer section name present")
    r["packed_verdict"] = ("packed / protected: " + "; ".join(reasons)) if len(reasons) >= 2 else ("probably not packed" if not reasons else "inconclusive: " + reasons[0])
    return r
