"""Rebuild a readable H1Z1.exe (1.0.326 / BR1315) from the running client's memory.

The Steam exe's .text, .pdata and .didat are encrypted on disk (entropy ~7.9), so packet readers
cannot be disassembled from the file. The client decrypts itself once it runs; this reads the image
back out with ReadProcessMemory (no debugger attached, so the code integrity check is not tripped)
and writes it as a PE whose raw layout equals its virtual layout, with ImageBase set to the runtime
base. pefile / capstone / h1dis-style tools then read it like any other exe, at the same RVAs.

Run it several times in one session (menu, lobby, combat zone): pages that still match the
encrypted file are taken from an earlier dump when that one had them decrypted, so the output only
gets more complete.

    python dump-client-exe.py <pid> [out.exe]
    python dump-client-exe.py --watch [out.exe]    wait for the z1br-new client, snapshot every 30 s
                                                   while it runs, merging each pass
"""
import ctypes
import math
import os
import struct
import subprocess
import sys
import time
from collections import Counter
from ctypes import wintypes

PAGE = 0x1000
DEFAULT_OUT = os.path.join(os.environ.get('LOCALAPPDATA', '.'), 'z1br-new', 'unpacked', 'H1Z1.unpacked.exe')
CLIENT = os.environ.get('Z1BR_CLIENT') or os.path.join(os.environ.get('LOCALAPPDATA', '.'), 'z1br-new', 'client')

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)
k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]
k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                           ctypes.POINTER(wintypes.DWORD)]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
psapi.EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]


class ModuleInfo(ctypes.Structure):
    _fields_ = [('base', ctypes.c_void_p), ('size', wintypes.DWORD), ('entry', ctypes.c_void_p)]


psapi.GetModuleInformation.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(ModuleInfo), wintypes.DWORD]


def entropy(data):
    if not data:
        return 0.0
    n = len(data)
    return -sum(c / n * math.log2(c / n) for c in Counter(data).values())


def sections(image):
    pe = struct.unpack_from('<I', image, 0x3c)[0]
    count = struct.unpack_from('<H', image, pe + 6)[0]
    table = pe + 24 + struct.unpack_from('<H', image, pe + 20)[0]
    out = []
    for i in range(count):
        at = table + 40 * i
        name, vsize, va, rsize, raw = struct.unpack_from('<8sIIII', image, at)
        out.append({'at': at, 'name': name.rstrip(b'\0').decode(errors='replace'), 'va': va,
                    'vsize': vsize, 'rsize': rsize, 'raw': raw})
    return pe, out


def disk_virtual(path, size):
    """The on-disk exe laid out at its RVAs, to tell decrypted pages from still-encrypted ones."""
    data = open(path, 'rb').read()
    pe, secs = sections(data)
    image = bytearray(size)
    headers = struct.unpack_from('<I', data, pe + 24 + 60)[0]
    image[:headers] = data[:headers]
    for s in secs:
        chunk = data[s['raw']:s['raw'] + min(s['rsize'], s['vsize'] or s['rsize'])]
        image[s['va']:s['va'] + len(chunk)] = chunk
    return bytes(image)


def read_image(pid):
    handle = k32.OpenProcess(0x0400 | 0x0010, False, pid)  # QUERY_INFORMATION | VM_READ
    if not handle:
        raise SystemExit(f'OpenProcess({pid}) failed: error {ctypes.get_last_error()}')
    try:
        name = ctypes.create_unicode_buffer(1024)
        length = wintypes.DWORD(1024)
        k32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(length))
        modules = (ctypes.c_void_p * 1)()
        needed = wintypes.DWORD()
        if not psapi.EnumProcessModulesEx(handle, modules, ctypes.sizeof(modules), ctypes.byref(needed), 3):
            raise SystemExit(f'EnumProcessModulesEx failed: error {ctypes.get_last_error()}')
        info = ModuleInfo()
        psapi.GetModuleInformation(handle, modules[0], ctypes.byref(info), ctypes.sizeof(info))
        base, size = info.base, info.size
        image = bytearray(size)
        buf = ctypes.create_string_buffer(PAGE)
        got = ctypes.c_size_t()
        unreadable = 0
        for rva in range(0, size, PAGE):
            if k32.ReadProcessMemory(handle, base + rva, buf, PAGE, ctypes.byref(got)) and got.value == PAGE:
                image[rva:rva + PAGE] = buf.raw
            else:
                unreadable += 1
        return name.value, base, image, unreadable
    finally:
        k32.CloseHandle(handle)


def rebuild(pid, out):
    exe, base, image, unreadable = read_image(pid)
    disk = disk_virtual(exe, len(image))
    previous = open(out, 'rb').read() if os.path.isfile(out) else b''
    if len(previous) != len(image):
        previous = b''
    kept = 0
    for rva in range(0, len(image), PAGE):
        now = image[rva:rva + PAGE]
        if previous and now == disk[rva:rva + PAGE] and previous[rva:rva + PAGE] != now:
            image[rva:rva + PAGE] = previous[rva:rva + PAGE]
            kept += 1

    # Headers from disk (a protector may scrub the in-memory copy), then raw layout = virtual layout.
    pe, secs = sections(disk)
    headers = struct.unpack_from('<I', disk, pe + 24 + 60)[0]
    image[:headers] = disk[:headers]
    struct.pack_into('<Q', image, pe + 24 + 24, base)  # ImageBase = runtime base, relocations already applied
    for i, s in enumerate(secs):
        end = secs[i + 1]['va'] if i + 1 < len(secs) else len(image)
        struct.pack_into('<II', image, s['at'] + 16, end - s['va'], s['va'])  # SizeOfRawData, PointerToRawData

    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(image)
    os.replace(tmp, out)

    print(f'{exe} pid {pid} base {base:#x} size {len(image):#x} -> {out}')
    print(f'  unreadable pages {unreadable}, pages kept from the previous dump {kept}')
    print(f'  {"section":8} {"rva":>9} {"size":>9} {"disk H":>7} {"mem H":>6} {"changed":>8}')
    for s in secs:
        lo, hi = s['va'], s['va'] + s['vsize']
        pages = range(lo - lo % PAGE, hi, PAGE)
        changed = sum(image[p:p + PAGE] != disk[p:p + PAGE] for p in pages)
        print(f'  {s["name"]:8} {lo:#9x} {s["vsize"]:#9x} {entropy(disk[lo:hi][:4 << 20]):7.3f} '
              f'{entropy(image[lo:hi][:4 << 20]):6.3f} {changed:>4}/{len(pages)}')


def client_pid():
    exe = os.path.normcase(os.path.join(CLIENT, 'H1Z1.exe'))
    out = subprocess.run(['powershell', '-NoProfile', '-Command',
                          "Get-CimInstance Win32_Process -Filter \"Name='H1Z1.exe'\" | "
                          "ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        pid, _, path = line.partition('|')
        if os.path.normcase(path.strip()) == exe:
            return int(pid)
    return None


def watch(out, every=30):
    print(f'Waiting for {os.path.join(CLIENT, "H1Z1.exe")} ...')
    pid = None
    while pid is None:
        time.sleep(2)
        pid = client_pid()
    time.sleep(15)  # let the unpacker finish before the first pass
    while client_pid() == pid:
        try:
            rebuild(pid, out)
        except SystemExit as error:
            print(error)
        time.sleep(every)
    print('Client exited; dump complete.')


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    if args[0] == '--watch':
        watch(args[1] if len(args) > 1 else DEFAULT_OUT)
    else:
        rebuild(int(args[0]), args[1] if len(args) > 1 else DEFAULT_OUT)
