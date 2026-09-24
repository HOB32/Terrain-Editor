"""Function bounds from .pdata and an ordered list of stream reads / calls inside it."""
import struct
import sys
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
import h1dis

pe = h1dis.pe()
BASE = pe.OPTIONAL_HEADER.ImageBase
_pdata = None


def pdata():
    global _pdata
    if _pdata is None:
        d = pe.OPTIONAL_HEADER.DATA_DIRECTORY[3]  # exception directory
        raw = pe.get_data(d.VirtualAddress, d.Size)
        _pdata = [struct.unpack_from("<III", raw, i) for i in range(0, len(raw) - 11, 12)]
    return _pdata


def func_of(rva):
    """(begin, end) of the function chunk containing rva, following chained unwind to the primary."""
    for b, e, u in pdata():
        if b <= rva < e:
            begin, end = b, e
            # chained info: UNWIND_INFO flags & 4 -> RUNTIME_FUNCTION follows the codes
            info = pe.get_data(u & ~1, 4)
            flags = info[0] >> 3
            if flags & 4:
                count = info[2]
                off = (u & ~1) + 4 + ((count + 1) & ~1) * 2
                pb, pe_, _ = struct.unpack("<III", pe.get_data(off, 12))
                return (pb, pe_, (b, e))
            return (begin, end, None)
    return None


def chunks_of(primary):
    """All pdata chunks whose chain leads to primary begin."""
    out = []
    for b, e, u in pdata():
        f = func_of(b)
        if f and f[0] == primary:
            out.append((b, e))
    return sorted(out)


def insns(begin, end):
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = False
    return list(md.disasm(h1dis.read(begin, end - begin), BASE + begin))


if __name__ == "__main__":
    rva = int(sys.argv[1], 16)
    print(func_of(rva))
