"""h1calls.py <target rva> [...] - direct call/jmp sites (E8/E9 rel32) to each target."""
import struct
import sys
import h1dis
import h1func

targets = {int(a, 16) for a in sys.argv[1:]}
pe = h1dis.pe()
for s in pe.sections:
    if not s.Name.startswith(b".text"):
        continue
    data = s.get_data()
    va = s.VirtualAddress
    for op in (0xE8, 0xE9):
        i = data.find(bytes([op]))
        while 0 <= i < len(data) - 5:
            rel = struct.unpack_from("<i", data, i + 1)[0]
            t = va + i + 5 + rel
            if t in targets:
                f = h1func.func_of(va + i)
                print(f"{'call' if op == 0xE8 else 'jmp '} {t:x} from {va + i:08x} in func {f[0]:x}" if f else f"{va + i:08x}")
            i = data.find(bytes([op]), i + 1)
