"""Attach-mode debugger for H1Z1.exe (Windows debug API via ctypes).

- Crash reports: exception, faulting RVA, registers, text near each register,
  module return addresses on the stack (the call chain).
- OutputDebugString capture.
- Up to four probes: hardware execute breakpoints (the client checksums its own
  code, so int3 breakpoints make it quit) that record registers, stack slots or
  memory each time they are hit.

Detaching leaves the game running. Attaching is more intrusive than watch mode;
use it when you need to see code run or catch a crash."""
import ctypes
import ctypes.wintypes as wt
import struct
import time

from .memory import decode, fmt

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.OpenThread.restype = wt.HANDLE
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.GetThreadContext.argtypes = [wt.HANDLE, ctypes.c_void_p]
k32.SetThreadContext.argtypes = [wt.HANDLE, ctypes.c_void_p]
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.ContinueDebugEvent.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD]

EXCEPTION, CREATE_THREAD, CREATE_PROCESS, EXIT_THREAD, EXIT_PROCESS, LOAD_DLL, UNLOAD_DLL, DEBUG_STRING = 1, 2, 3, 4, 5, 6, 7, 8
DBG_CONTINUE, DBG_NOT_HANDLED = 0x00010002, 0x80010001
REGS = ["rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi", "r8", "r9", "r10", "r11", "r12", "r13", "r14", "r15", "rip"]
EXCEPTION_NAMES = {0xC0000005: "access violation", 0xC0000094: "divide by zero", 0xC00000FD: "stack overflow",
                   0xC0000409: "stack buffer overrun", 0xC000001D: "illegal instruction", 0x80000003: "breakpoint"}
# Known client code (depot H1Z1.exe, 2017-03-07 build); shown next to addresses in reports.
KNOWN = {0x330EC0: "fatal-error handler (mov [0],0xbadbeef)"}


class _Proc:
    """Minimal process wrapper so memory.decode can read through the debugger's handle."""
    def __init__(self, h):
        self.h = h

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return None
        return buf.raw[:got.value]

    def u64(self, addr):
        b = self.read(addr, 8)
        return struct.unpack("<Q", b)[0] if b and len(b) == 8 else None


class Context:
    FLAGS = 0x100013  # CONTEXT_AMD64 | CONTROL | INTEGER | DEBUG_REGISTERS

    def __init__(self, tid):
        self.h = k32.OpenThread(0x001F03FF, False, tid)
        self.raw = (ctypes.c_byte * (0x4D0 + 16))()
        self.addr = (ctypes.addressof(self.raw) + 15) & ~15
        ctypes.c_uint32.from_address(self.addr + 0x30).value = self.FLAGS
        self.ok = bool(self.h) and bool(k32.GetThreadContext(self.h, ctypes.c_void_p(self.addr)))
        self.regs = dict(zip(REGS, struct.unpack_from("<17Q", ctypes.string_at(self.addr + 0x78, 17 * 8)))) if self.ok else {}

    def set_hw(self, addrs):
        dr7 = 0
        for i in range(4):
            a = addrs[i] if i < len(addrs) else 0
            ctypes.c_uint64.from_address(self.addr + 0x48 + 8 * i).value = a
            if a:
                dr7 |= 1 << (2 * i)
        ctypes.c_uint64.from_address(self.addr + 0x70).value = dr7

    def resume_past_hw(self):
        ctypes.c_uint64.from_address(self.addr + 0x68).value = 0          # DR6
        ctypes.c_uint32.from_address(self.addr + 0x44).value |= 0x10000   # EFLAGS.RF

    def apply(self):
        return bool(k32.SetThreadContext(self.h, ctypes.c_void_p(self.addr)))

    def close(self):
        if self.h:
            k32.CloseHandle(self.h)


def printable(b):
    return "".join(chr(c) if 32 <= c < 127 else "." for c in b)


def capture(proc, regs, spec):
    """One probe capture. spec: {"label", "from": register | "stack" | "[reg+0xOFF]", "offset", "type"}"""
    src, kind = spec["from"], spec.get("type", "u64")
    off = int(str(spec.get("offset", 0)), 0)
    if src == "stack":
        return decode(proc, regs["rsp"] + off, kind)
    if src.startswith("["):
        inner = src.strip("[]").replace(" ", "")
        sign = -1 if "-" in inner else 1
        reg, _, rest = inner.replace("-", "+").partition("+")
        return decode(proc, regs[reg] + sign * (int(rest, 0) if rest else 0) + off, kind)
    value = regs[src]
    if kind == "i32":
        return ctypes.c_int32(value & 0xFFFFFFFF).value
    if kind == "u32":
        return value & 0xFFFFFFFF
    if kind in ("str", "strptr", "f32", "f32x3", "f32x4") or kind.startswith("hex"):
        return decode(proc, value, "str" if kind == "strptr" else kind)
    return value


class Debugger:
    def __init__(self, pid, log, probes=(), stop=None, max_hits=20):
        self.pid, self.log, self.probes, self.stop, self.max_hits = pid, log, list(probes)[:4], stop, max_hits
        self.base = self.size = 0
        self.threads = set()
        self.hits = {}

    def _arm(self, tid, addrs):
        c = Context(tid)
        if c.ok:
            c.set_hw(addrs)
            c.apply()
        c.close()

    def crash_report(self, proc, tid, code, addr, first):
        rva = addr - self.base if self.base <= addr < self.base + self.size else None
        where = f"H1Z1.exe+{rva:#x}" + (f" [{KNOWN[rva]}]" if rva in KNOWN else "") if rva is not None else f"{addr:#x} (outside H1Z1.exe)"
        self.log(f"CRASH {'(first chance) ' if first else ''}{EXCEPTION_NAMES.get(code, hex(code))} at {where}")
        c = Context(tid)
        if c.ok:
            self.log("  " + " ".join(f"{k}={v:#x}" for k, v in c.regs.items()))
            for k, v in c.regs.items():
                m = proc.read(v, 48) if v > 0x10000 else None
                if m and sum(32 <= ch < 127 for ch in m[:16]) >= 8:
                    self.log(f"  [{k}] |{printable(m)}|")
            stack = proc.read(c.regs["rsp"], 0x2000) or b""
            chain = []
            for i in range(0, len(stack) - 7, 8):
                v = struct.unpack_from("<Q", stack, i)[0]
                if self.base <= v < self.base + self.size:
                    chain.append(f"{v - self.base:#x}")
            self.log("  call chain (stack return addresses, newest first): " + " ".join(chain[:24]))
        c.close()

    def run(self, on_ready=None):
        if not k32.DebugActiveProcess(self.pid):
            self.log(f"attach failed (error {ctypes.get_last_error()}) - is another debugger attached, or the game elevated?")
            return
        k32.DebugSetProcessKillOnExit(False)
        hproc = k32.OpenProcess(0x1F0FFF, False, self.pid)
        proc = _Proc(hproc)
        ev = ctypes.create_string_buffer(176)
        armed = False
        hw = []
        self.log(f"attached to pid {self.pid}")
        try:
            while not (self.stop and self.stop()):
                if not k32.WaitForDebugEvent(ev, 500):
                    continue
                code, pid, tid = struct.unpack_from("<III", ev.raw, 0)
                status = DBG_CONTINUE
                if code == CREATE_PROCESS:
                    self.threads.add(tid)
                    self.base = struct.unpack_from("<Q", ev.raw, 40)[0]
                    pe = struct.unpack_from("<I", proc.read(self.base + 0x3C, 4))[0]
                    self.size = struct.unpack_from("<I", proc.read(self.base + pe + 0x50, 4))[0]
                elif code == CREATE_THREAD:
                    self.threads.add(tid)
                    if hw:
                        self._arm(tid, hw)
                elif code == EXIT_THREAD:
                    self.threads.discard(tid)
                elif code == DEBUG_STRING:
                    ptr, uni, length = struct.unpack_from("<QHH", ev.raw, 16)
                    data = proc.read(ptr, length * (2 if uni else 1)) or b""
                    text = data.decode("utf-16-le" if uni else "latin-1", "replace").rstrip("\0\r\n")
                    if text:
                        self.log(f"debug output: {text}")
                elif code == EXCEPTION:
                    exc, _flags, _rec, addr = struct.unpack_from("<IIQQ", ev.raw, 16)
                    first = struct.unpack_from("<I", ev.raw, 16 + 152)[0]
                    if exc == 0x80000003 and not armed:  # attach breakpoint
                        armed = True
                        hw = [self.base + int(str(p["rva"]), 0) for p in self.probes]
                        for t in list(self.threads):
                            self._arm(t, hw)
                        self.log(f"armed {len(hw)} probe(s) on {len(self.threads)} threads: " + ", ".join(p["name"] for p in self.probes))
                        if on_ready:
                            on_ready()
                    elif exc == 0x80000004 and addr in hw:
                        probe = self.probes[hw.index(addr)]
                        n = self.hits[probe["name"]] = self.hits.get(probe["name"], 0) + 1
                        c = Context(tid)
                        if n <= self.max_hits:
                            parts = []
                            for spec in probe.get("capture", []):
                                try:
                                    parts.append(f"{spec['label']}={fmt(capture(proc, c.regs, spec))}")
                                except Exception as error:  # a bad spec must not kill the game
                                    parts.append(f"{spec['label']}=<{error}>")
                            self.log(f"probe {probe['name']} #{n}: " + "  ".join(parts))
                        c.resume_past_hw()
                        c.apply()
                        c.close()
                    elif exc in (0x80000003, 0x4000001F):
                        pass
                    else:
                        status = DBG_NOT_HANDLED
                        if exc in EXCEPTION_NAMES and exc != 0x80000003 or exc >= 0xC0000000:
                            if not first or exc == 0xC0000005:
                                self.crash_report(proc, tid, exc, addr, bool(first))
                elif code == EXIT_PROCESS:
                    self.log("game exited")
                    k32.ContinueDebugEvent(pid, tid, DBG_CONTINUE)
                    return
                k32.ContinueDebugEvent(pid, tid, status)
        finally:
            if armed:
                for t in list(self.threads):
                    self._arm(t, [])
            k32.DebugActiveProcessStop(self.pid)
            self.log("detached")
            time.sleep(0.1)
