"""h1reads.py <begin> <end> [full] - ordered stream reads (size), calls and field stores."""
import re
import sys
import h1dis
import h1func

begin, end = int(sys.argv[1], 16), int(sys.argv[2], 16)
full = len(sys.argv) > 3
ins = h1func.insns(begin, end)
base = h1func.BASE
for i, x in enumerate(ins):
    r = x.address - base
    s = f"{x.mnemonic} {x.op_str}"
    if full:
        print(f"{r:08x}: {s}")
        continue
    m = re.match(r"lea (\w+), \[(\w+) \+ (0x[0-9a-f]+|\d+)\]", s)
    if m and i + 1 < len(ins) and "cmp" == ins[i + 1].mnemonic and "+ 0x18]" in ins[i + 1].op_str:
        print(f"{r:08x}: READ {int(m.group(3), 0)} bytes  ({ins[i + 1].op_str})")
    elif x.mnemonic == "call":
        print(f"{r:08x}: CALL {x.op_str}")
    elif x.mnemonic.startswith("mov") and re.match(r"(byte|word|dword|qword) ptr \[r15 \+ 0x[0-9a-f]+\], ", x.op_str):
        print(f"{r:08x}:      store {x.op_str.split(',')[0]}")
