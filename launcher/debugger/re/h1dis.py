"""h1dis.py <rva hex> [before bytes] [after bytes] - disassemble the Z1BR client (H1Z1.exe) at an RVA.

Part of the offline reverse-engineering kit (launcher/debugger/re). The client is found the
same way the launcher finds it (settings client_dir, else the KotK depot); set H1Z1_EXE to
point at another copy. Needs capstone + pefile (pip install --user capstone pefile)."""
import os
import sys
from pathlib import Path
import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64


def _find_exe():
    if os.environ.get("H1Z1_EXE"):
        return os.environ["H1Z1_EXE"]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # launcher/
    import z1br_launcher
    settings = z1br_launcher.load_settings()
    client = z1br_launcher.find_client(settings)
    if not client:
        raise SystemExit("Z1BR client not found - set H1Z1_EXE")
    return str(Path(client, settings["client_exe"]))


EXE = _find_exe()
_pe = None


def pe():
    global _pe
    if _pe is None:
        _pe = pefile.PE(EXE, fast_load=True)
    return _pe


def read(rva, size):
    return pe().get_data(rva, size)


def dis(rva, before=0x40, after=0x60, mark=None):
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    start = rva - before
    code = read(start, before + after)
    base = pe().OPTIONAL_HEADER.ImageBase
    out = []
    for ins in md.disasm(code, base + start):
        r = ins.address - base
        tag = "=>" if r == (mark if mark is not None else rva) else "  "
        out.append(f"{tag} {r:08x}: {ins.mnemonic:8} {ins.op_str}")
    return out


if __name__ == "__main__":
    rva = int(sys.argv[1], 16)
    b = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x40
    a = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x60
    print(f"ImageBase {pe().OPTIONAL_HEADER.ImageBase:#x}")
    for s in pe().sections:
        print(s.Name.rstrip(b"\0").decode(errors="replace"), hex(s.VirtualAddress), hex(s.Misc_VirtualSize))
    print("\n".join(dis(rva, b, a)))
