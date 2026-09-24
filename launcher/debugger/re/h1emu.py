"""h1emu.py - run H1Z1.exe's own packet decoders on bytes, in Unicorn (no game needed).

    decode(decoder_rva, data, ctor_rva=None) -> dict(ok, consumed, length, error, fault, trace)

The client's stream reader state (seen in every decoder) is
    +0x00 data ptr, +0x08 length (u32), +0x10 cursor, +0x18 end, +0x20 error byte.
A decoder is called as decoder(rcx = packet object, rdx = stream); a constructor, when
given, first as ctor(rcx = packet object). Windows imports are stubbed (heap allocs come
from a bump allocator); anything else the decoder touches outside the image faults and is
reported.
"""
import struct
import sys
import pefile
from unicorn import Uc, UcError, UC_ARCH_X86, UC_MODE_64, UC_HOOK_CODE, UC_HOOK_MEM_INVALID, UC_PROT_ALL
from unicorn.x86_const import (UC_X86_REG_RSP, UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8, UC_X86_REG_R9,
                               UC_X86_REG_RAX, UC_X86_REG_RIP, UC_X86_REG_GS_BASE)

from h1dis import EXE  # the launcher's client detection (or H1Z1_EXE)
BASE = 0x140000000
STACK, STACK_SIZE = 0x10000000, 0x200000
HEAP, HEAP_SIZE = 0x20000000, 0x4000000
IO = 0x30000000            # stream struct + packet bytes + packet object
STUBS = 0x38000000         # one address per import
TEB = 0x39000000
RET_SENTINEL = 0x3a000000

_image = None
_imports = None


def _load():
    global _image, _imports
    if _image is None:
        pe = pefile.PE(EXE, fast_load=False)
        _image = pe.get_memory_mapped_image(ImageBase=BASE)
        _imports = []
        for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
            for imp in entry.imports:
                name = (imp.name or f"ord{imp.ordinal}".encode()).decode("latin1")
                _imports.append((imp.address - BASE, f"{entry.dll.decode().lower()}!{name}"))
    return _image, _imports


class Emu:
    def __init__(self):
        image, imports = _load()
        self.uc = uc = Uc(UC_ARCH_X86, UC_MODE_64)
        size = (len(image) + 0xfff) & ~0xfff
        uc.mem_map(BASE, size, UC_PROT_ALL)
        uc.mem_write(BASE, image)
        for addr, sz in ((STACK, STACK_SIZE), (HEAP, HEAP_SIZE), (IO, 0x2000000), (STUBS, 0x100000),
                         (TEB, 0x100000), (RET_SENTINEL, 0x1000)):
            uc.mem_map(addr, sz, UC_PROT_ALL)
        # imports -> stub addresses; a stub is a single RET, its name looked up in the hook
        self.stub_names = {}
        for i, (iat_rva, name) in enumerate(imports):
            stub = STUBS + i * 16
            uc.mem_write(BASE + iat_rva, struct.pack("<Q", stub))
            uc.mem_write(stub, b"\xc3")
            self.stub_names[stub] = name
        uc.mem_write(RET_SENTINEL, b"\xc3")
        # fake TEB: gs:[0x58] -> TLS slot array of zeroed pages
        uc.mem_write(TEB + 0x30, struct.pack("<Q", TEB))
        uc.mem_write(TEB + 0x58, struct.pack("<Q", TEB + 0x1000))
        for i in range(64):
            uc.mem_write(TEB + 0x1000 + i * 8, struct.pack("<Q", TEB + 0x2000 + i * 0x800))
        uc.reg_write(UC_X86_REG_GS_BASE, TEB)
        self.heap_next = HEAP + 0x1000
        self.trace = []
        self.fault = None
        uc.hook_add(UC_HOOK_CODE, self._on_stub, begin=STUBS, end=STUBS + 0x100000)
        uc.hook_add(UC_HOOK_MEM_INVALID, self._on_bad_mem)
        # rva -> return value: functions to short-circuit.
        #   0xd6e138 CRT try_get_function (encoded GetProcAddress cache) -> "not available"
        #   engine allocators used by decoders/constructors -> emulator heap
        #   (0x2ff660 / 0x332c30 allocate rcx bytes, 0x2ff680 / 0x332d00 free)
        self.skip = {0xd6e138: 0,
                     0x2ff660: lambda e: e.alloc(max(e.uc.reg_read(UC_X86_REG_RCX), 16)),
                     0x332c30: lambda e: e.alloc(max(e.uc.reg_read(UC_X86_REG_RCX), 16)),
                     0x2ff680: 0, 0x332d00: 0}
        self.recent = []
        self.tls = {}
        uc.hook_add(UC_HOOK_CODE, self._on_skip, begin=BASE, end=BASE + size)

    def alloc(self, n):
        n = (n + 15) & ~15
        p = self.heap_next
        self.heap_next += max(n, 16)
        if self.heap_next > HEAP + HEAP_SIZE:
            raise RuntimeError("emulated heap exhausted")
        return p

    def _ret(self, value):
        uc = self.uc
        rsp = uc.reg_read(UC_X86_REG_RSP)
        ret = struct.unpack("<Q", uc.mem_read(rsp, 8))[0]
        uc.reg_write(UC_X86_REG_RSP, rsp + 8)
        uc.reg_write(UC_X86_REG_RAX, value)
        uc.reg_write(UC_X86_REG_RIP, ret)

    def _on_stub(self, uc, address, size, _):
        name = self.stub_names.get(address, "?")
        rcx, rdx, r8 = (uc.reg_read(r) for r in (UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8))
        low = name.lower()
        value = 0
        if any(k in low for k in ("heapalloc", "!malloc", "!_malloc", "virtualalloc", "!calloc", "!_aligned_malloc",
                                  "!operator new", "rtlallocateheap")):
            n = r8 if "heapalloc" in low or "rtlallocateheap" in low else rcx
            if "virtualalloc" in low:
                n = rdx
            value = self.alloc(min(max(n, 16), 0x400000))
        elif any(k in low for k in ("heaprealloc", "!realloc")):
            old, n = (r8, uc.reg_read(UC_X86_REG_R9)) if "heaprealloc" in low else (rcx, rdx)
            value = self.alloc(min(max(n, 16), 0x400000))
            if old:
                uc.mem_write(value, bytes(uc.mem_read(old, min(n, 0x10000))))
        elif "getprocessheap" in low:
            value = 0x1234
        elif any(k in low for k in ("tlsalloc", "flsalloc")):
            self.tls_next = getattr(self, "tls_next", 1) + 1
            value = self.tls_next
        elif any(k in low for k in ("tlsgetvalue", "flsgetvalue")):
            value = self.tls.get(rcx, 0)
        elif any(k in low for k in ("tlssetvalue", "flssetvalue")):
            self.tls[rcx] = rdx
            value = 1
        elif "interlockedincrement" in low or "interlockeddecrement" in low:
            value = 1
        elif any(k in low for k in ("!create", "!open", "!initializecriticalsectionandspincount",
                                    "!initializecriticalsectionex", "!waitforsingleobject", "!releasemutex",
                                    "!setevent", "!resetevent", "!closehandle", "!queryperformance",
                                    "!initonceexecuteonce")):
            value = 0x100 if ("!create" in low or "!open" in low) else 0 if "waitfor" in low else 1
            if "queryperformance" in low and rcx:
                uc.mem_write(rcx, struct.pack("<Q", 1000000))
        self.trace.append(f"import {name} -> {value:#x}")
        self._ret(value)

    def _on_skip(self, uc, address, size, _):
        rva = address - BASE
        self.recent.append(rva)
        if len(self.recent) > 60:
            del self.recent[:20]
        if rva in self.skip:
            v = self.skip[rva]
            if callable(v):
                v = v(self)
            self.trace.append(f"skipped {rva:#x} -> {v:#x}")
            self._ret(v)

    def _on_bad_mem(self, uc, access, address, size, value, _):
        rip = uc.reg_read(UC_X86_REG_RIP)
        self.fault = f"bad memory access {address:#x} (size {size}) at rva {rip - BASE:#x}"
        return False

    def call(self, rva, rcx=0, rdx=0, r8=0, r9=0, limit=5_000_000):
        uc = self.uc
        rsp = STACK + STACK_SIZE - 0x1000
        rsp -= 8
        uc.mem_write(rsp, struct.pack("<Q", RET_SENTINEL))
        uc.reg_write(UC_X86_REG_RSP, rsp)
        for reg, v in ((UC_X86_REG_RCX, rcx), (UC_X86_REG_RDX, rdx), (UC_X86_REG_R8, r8), (UC_X86_REG_R9, r9)):
            uc.reg_write(reg, v)
        try:
            uc.emu_start(BASE + rva, RET_SENTINEL, count=limit)
        except UcError as e:
            if not self.fault:
                self.fault = f"{e} at rva {uc.reg_read(UC_X86_REG_RIP) - BASE:#x}"
        return uc.reg_read(UC_X86_REG_RAX)


def decode(decoder_rva, data, ctor_rva=None, obj_size=0x40000, skip=None):
    emu = Emu()
    if skip:
        emu.skip.update(skip)
    uc = emu.uc
    data_ptr = IO + 0x1000
    obj = IO + 0x800000
    stream = IO
    uc.mem_write(data_ptr, bytes(data))
    uc.mem_write(stream, struct.pack("<QQQQ", data_ptr, len(data), data_ptr, data_ptr + len(data)) + b"\0" * 16)
    if ctor_rva is not None:
        emu.call(ctor_rva, rcx=obj)
    result = emu.call(decoder_rva, rcx=obj, rdx=stream) if not emu.fault else 0
    cur, end = struct.unpack("<QQ", uc.mem_read(stream + 0x10, 16))
    error = uc.mem_read(stream + 0x20, 1)[0]
    consumed = cur - data_ptr
    return {"ok": not emu.fault and error == 0 and cur == end, "consumed": consumed, "length": len(data),
            "error": error, "fault": emu.fault, "result": result, "trace": emu.trace, "emu": emu, "obj": obj}


DUMMY = IO + 0x1000000     # self-referencing "game object" region for handler `this` pointers
CLIENT_VTABLE = 0x206fa10  # the zone client object's vtable (read live from [0x2b06af8])


ZEROED = IO + 0x1400000    # zeroed "game object" (empty containers) for handlers that walk trees


def decode_handler(handler_rva, data, this=None, limit=3_000_000, skip=None):
    """this: None = self-referencing dummy object, "zero" = zeroed object, or an address."""
    if this == "zero":
        this = ZEROED
    """Run a packet handler handler(rcx=this, rdx=data, r8=len) and find the stream the client
    builds over the bytes (a qword pair data..data+len stored in memory, cursor at +0x10). The
    handler goes on to apply the packet to game state the emulator does not have and usually
    faults there; by then the decoder has run. Returns the stream state."""
    from unicorn import UC_HOOK_MEM_WRITE
    emu = Emu()
    if skip:
        emu.skip.update(skip)
    uc = emu.uc
    data_ptr = IO + 0x1000
    uc.mem_write(data_ptr, bytes(data))
    uc.mem_write(DUMMY, struct.pack("<Q", DUMMY) * (0x100000 // 8))  # inside the IO mapping
    end = data_ptr + len(data)
    writes = {}

    def on_write(uc_, access, address, size, value, _):
        if size == 8 and value == end:
            writes[address] = True
    uc.hook_add(UC_HOOK_MEM_WRITE, on_write)
    emu.call(handler_rva, rcx=this if this is not None else DUMMY, rdx=data_ptr, r8=len(data), limit=limit)
    best = None
    for addr in writes:
        base = addr - 0x18
        try:
            start, _, cur, stop = struct.unpack("<QQQQ", uc.mem_read(base, 32))
            err = uc.mem_read(base + 0x20, 1)[0]
        except UcError:
            continue
        # a real stream struct starts at the packet (a lone end pointer on the stack, as in
        # decoders that walk the bytes directly, is not one)
        if stop == end and start == data_ptr and data_ptr <= cur <= end:
            cand = (cur - data_ptr, err, base)
            if best is None or cand[0] > best[0]:
                best = cand
    if best is None:
        return {"ok": False, "consumed": None, "length": len(data), "error": None, "fault": emu.fault,
                "note": "no stream over the packet found", "trace": emu.trace, "emu": emu}
    consumed, err, _ = best
    return {"ok": consumed == len(data) and err == 0, "consumed": consumed, "length": len(data), "error": err,
            "fault": emu.fault, "trace": emu.trace, "emu": emu}


if __name__ == "__main__":
    dec = int(sys.argv[1], 16)
    ctor = int(sys.argv[2], 16) if len(sys.argv) > 2 and sys.argv[2] != "-" else None
    data = bytes.fromhex(sys.argv[3]) if len(sys.argv) > 3 else b""
    r = decode(dec, data, ctor)
    print({k: v for k, v in r.items() if k not in ("trace", "emu", "obj")})
    for t in r["trace"][-20:]:
        print("  ", t)
    if r["fault"]:
        print("last rvas:", " ".join(f"{a:x}" for a in r["emu"].recent[-40:]))
