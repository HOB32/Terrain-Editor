"""h1fieldscan.py <disp> [<disp> ...] - functions (.pdata) whose code touches ALL the given
displacements ([reg + disp]), with the matching instructions. Scans the plain .text only."""
import re
import sys
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
import h1dis

want = [int(a, 16) for a in sys.argv[1:]]
pe = h1dis.pe()
base = pe.OPTIONAL_HEADER.ImageBase
text = next(s for s in pe.sections if s.Name.startswith(b".text"))
data = text.get_data()
md = Cs(CS_ARCH_X86, CS_MODE_64)
pdata = next(s for s in pe.sections if s.Name.startswith(b".pdata")).get_data()
import struct
funcs = []
for i in range(0, len(pdata) - 12, 12):
    b, e, _ = struct.unpack_from("<III", pdata, i)
    if b and text.VirtualAddress <= b < text.VirtualAddress + len(data):
        funcs.append((b, e))
pat = re.compile(r"\[r\w+ \+ (0x[0-9a-f]+)\]")
for b, e in funcs:
    code = data[b - text.VirtualAddress:e - text.VirtualAddress]
    hits = {}
    for x in md.disasm(code, base + b):
        for m in pat.finditer(x.op_str):
            d = int(m.group(1), 16)
            if d in want:
                hits.setdefault(d, []).append(f"{x.address - base:06x} {x.mnemonic} {x.op_str}")
    if all(d in hits for d in want):
        print(f"== func {b:x}-{e:x}")
        for d in want:
            for h in hits[d][:4]:
                print("  ", h)
