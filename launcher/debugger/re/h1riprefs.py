"""h1riprefs.py <target rva> [...] - rip-relative references (disp32 ending an instruction) to targets."""
import struct
import sys
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
import h1dis
import h1func

targets = [int(a, 16) for a in sys.argv[1:]]
pe = h1dis.pe()
md = Cs(CS_ARCH_X86, CS_MODE_64)
base = pe.OPTIONAL_HEADER.ImageBase
for s in pe.sections:
    if not s.Name.startswith(b".text"):
        continue
    data = s.get_data()
    va = s.VirtualAddress
    n = len(data) - 4
    # disp = target - (va + i + 4)  <=>  disp + i == target - va - 4 ; test each i cheaply via struct.iter_unpack on 4 shifted views
    for shift in range(4):
        view = data[shift:shift + ((len(data) - shift) // 4) * 4]
        for k, (disp,) in enumerate(struct.iter_unpack("<i", view)):
            i = shift + 4 * k
            t = va + i + 4 + disp
            if t in targets:
                for back in range(2, 5):
                    ins = next(md.disasm(h1dis.read(va + i - back, 16), base + va + i - back), None)
                    if ins and ins.size == back + 4 and "rip" in ins.op_str:
                        f = h1func.func_of(va + i - back)
                        print(f"{va + i - back:08x} {ins.mnemonic} {ins.op_str} -> {t:x}  func {f[0]:x}" if f else f"{va + i - back:08x} {ins.mnemonic} {ins.op_str}")
                        break
