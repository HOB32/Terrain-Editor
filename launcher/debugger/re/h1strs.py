"""h1strs.py <begin> <end> - printable strings referenced rip-relative from a code range."""
import sys
import h1dis
import h1func

b, e = int(sys.argv[1], 16), int(sys.argv[2], 16)
for x in h1func.insns(b, e):
    if "rip +" in x.op_str or "rip -" in x.op_str:
        try:
            disp = int(x.op_str.split("rip ")[1][2:].split("]")[0], 16) * (1 if "rip +" in x.op_str else -1)
        except ValueError:
            continue
        t = x.address + x.size + disp - h1func.BASE
        try:
            raw = h1dis.read(t, 80)
        except Exception:
            continue
        s = raw.split(b"\0")[0]
        if len(s) >= 4 and all(32 <= c < 127 for c in s):
            print(f"{x.address - h1func.BASE:08x} {x.mnemonic} -> {t:x} '{s.decode()}'")
        elif raw[1:2] == b"\0" and raw[0:1].isascii() and raw[0] >= 32:
            w = raw.decode("utf-16-le", "ignore").split("\0")[0]
            if len(w) >= 4:
                print(f"{x.address - h1func.BASE:08x} {x.mnemonic} -> {t:x} L'{w}'")
