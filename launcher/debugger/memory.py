"""Read-only access to a running H1Z1.exe: find it, read memory, follow pointer
chains, scan for values. Nothing here attaches a debugger, so it cannot disturb
the game - use it first."""
import ctypes
import ctypes.wintypes as wt
import struct
import subprocess

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.CloseHandle.argtypes = [wt.HANDLE]

PROCESS_QUERY_INFORMATION, PROCESS_VM_READ = 0x0400, 0x0010
MEM_COMMIT = 0x1000
READABLE = {0x02, 0x04, 0x08, 0x20, 0x40, 0x80}  # PAGE_READONLY/READWRITE/WRITECOPY/EXECUTE_READ...


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_uint64), ("AllocationBase", ctypes.c_uint64), ("AllocationProtect", wt.DWORD),
                ("PartitionId", wt.WORD), ("RegionSize", ctypes.c_uint64), ("State", wt.DWORD), ("Protect", wt.DWORD),
                ("Type", wt.DWORD)]


def find_pid(image="H1Z1.exe"):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    for row in out.strip().splitlines():
        if row.startswith(f'"{image}"'):
            return int(row.split('","')[1])
    return None


class Process:
    def __init__(self, pid):
        self.pid = pid
        self.h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not self.h:
            raise OSError(f"cannot open pid {pid} (error {ctypes.get_last_error()})")
        self.base = self._module_base()

    def close(self):
        k32.CloseHandle(self.h)

    def _module_base(self):
        mods = (ctypes.c_void_p * 1)()
        need = wt.DWORD()
        if psapi.EnumProcessModulesEx(self.h, mods, ctypes.sizeof(mods), ctypes.byref(need), 3) and mods[0]:
            return mods[0]
        return 0x140000000

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return None
        return buf.raw[:got.value]

    def u64(self, addr):
        b = self.read(addr, 8)
        return struct.unpack("<Q", b)[0] if b and len(b) == 8 else None

    def resolve(self, chain):
        """chain: [rva, off1, off2, ...] - module+rva, then for each further offset:
        read a pointer at the current address and add the offset."""
        addr = self.base + chain[0]
        for off in chain[1:]:
            ptr = self.u64(addr)
            if not ptr:
                return None
            addr = ptr + off
        return addr

    def value(self, addr, kind):
        return decode(self, addr, kind)

    def regions(self, max_size=512 << 20):
        addr = 0
        mbi = MBI()
        while k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            if mbi.State == MEM_COMMIT and (mbi.Protect & 0xFF) in READABLE and not mbi.Protect & 0x100 and mbi.RegionSize <= max_size:
                yield mbi.BaseAddress, mbi.RegionSize
            addr = mbi.BaseAddress + mbi.RegionSize
            if addr >= 0x7FFFFFFFFFFF:
                break

    def scan_floats(self, values, tolerance=0.05, limit=50):
        """Addresses where consecutive float32s match values (first one exact to 4 bytes of
        float32, the rest within tolerance)."""
        first = struct.pack("<f", values[0])
        hits = []
        for base, size in self.regions():
            for off in range(0, size, 16 << 20):
                chunk = self.read(base + off, min(16 << 20, size - off) + 4 * len(values))
                if not chunk:
                    continue
                i = chunk.find(first)
                while i >= 0:
                    if i + 4 * len(values) <= len(chunk):
                        vals = struct.unpack_from(f"<{len(values)}f", chunk, i)
                        if all(abs(a - b) <= tolerance for a, b in zip(vals[1:], values[1:])):
                            hits.append(base + off + i)
                            if len(hits) >= limit:
                                return hits
                    i = chunk.find(first, i + 1)
        return hits


def decode(proc, addr, kind):
    """kind: i32 u32 u64 ptr f32 f64 f32xN f64xN str (inline C string) strptr (pointer to C string) hexN"""
    if addr is None:
        return None
    if kind in ("i32", "u32", "f32"):
        b = proc.read(addr, 4)
        return None if not b else struct.unpack("<" + {"i32": "i", "u32": "I", "f32": "f"}[kind], b)[0]
    if kind in ("u64", "ptr", "f64"):
        b = proc.read(addr, 8)
        return None if not b else (struct.unpack("<d", b)[0] if kind == "f64" else struct.unpack("<Q", b)[0])
    if kind.startswith(("f32x", "f64x")):
        n = int(kind[4:])
        w = 4 if kind.startswith("f32") else 8
        b = proc.read(addr, w * n)
        return None if not b else list(struct.unpack(f"<{n}{'f' if w == 4 else 'd'}", b))
    if kind in ("str", "strptr"):
        if kind == "strptr":
            addr = proc.u64(addr)
            if not addr:
                return None
        b = proc.read(addr, 256) or b""
        return b.split(b"\0")[0].decode("latin-1")
    if kind.startswith("hex"):
        b = proc.read(addr, int(kind[3:]))
        return None if not b else b.hex()
    raise ValueError(f"unknown kind {kind}")


def fmt(v):
    if isinstance(v, float):
        return f"{v:.3f}"
    if isinstance(v, list):
        return "(" + ", ".join(fmt(x) for x in v) + ")"
    if isinstance(v, int) and v > 0xFFFF:
        return hex(v)
    return str(v)
