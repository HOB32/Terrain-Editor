"""Start the depot H1Z1.exe with its startup protection routine disabled.

The depot's dinput8.dll (the "ZEmu LIVE build" hook) neutralises H1Z1.exe+0xC10CA0
by writing RET over it, because that function jumps into the exe's obfuscated
protection section and crashes the client (its own log text: "the client will likely
crash"). It does this from a background thread after the game has started, so
sometimes the game gets there first and dies: the intermittent startup crash at
"unknown module" 0x28043a8f0 (the protection's runtime-built code), before login.

Here the process is created suspended, the same one-byte patch is applied in memory
before any game code runs, and only then is the game resumed. Nothing on disk
changes. The patch is only applied when the bytes match the build it was made for;
dinput8.dll then sees the RET and skips its own patch ("NOT patching")."""
import ctypes
import ctypes.wintypes as wt

GUARD_RVA = 0xC10CA0
IMAGE_BASE = 0x140000000  # the depot exe is not relocated (no ASLR observed)
EXPECTED = bytes.fromhex("895424104889")  # mov [rsp+10h],edx ; mov [rsp+8],rcx
CREATE_SUSPENDED = 0x4

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
                ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


k32.CreateProcessW.argtypes = [wt.LPCWSTR, wt.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL, wt.DWORD,
                               ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(STARTUPINFO), ctypes.POINTER(PROCESS_INFORMATION)]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.VirtualProtectEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.FlushInstructionCache.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t]
k32.ResumeThread.argtypes = [wt.HANDLE]
k32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
k32.CloseHandle.argtypes = [wt.HANDLE]


def _patch(hproc, log):
    addr = IMAGE_BASE + GUARD_RVA
    buf = ctypes.create_string_buffer(len(EXPECTED))
    got = ctypes.c_size_t()
    if not k32.ReadProcessMemory(hproc, ctypes.c_void_p(addr), buf, len(EXPECTED), ctypes.byref(got)) or got.value != len(EXPECTED):
        log("startup guard: could not read the client's code - starting without the fix")
        return False
    if buf.raw == b"\xc3" + EXPECTED[1:]:
        return True
    if buf.raw != EXPECTED:
        log(f"startup guard: unexpected bytes {buf.raw.hex()} (different H1Z1.exe build?) - not patching")
        return False
    old = wt.DWORD()
    if not k32.VirtualProtectEx(hproc, ctypes.c_void_p(addr), 1, 0x40, ctypes.byref(old)):
        log("startup guard: could not unprotect the code page - starting without the fix")
        return False
    ok = k32.WriteProcessMemory(hproc, ctypes.c_void_p(addr), b"\xc3", 1, ctypes.byref(got))
    k32.VirtualProtectEx(hproc, ctypes.c_void_p(addr), 1, old.value, ctypes.byref(old))
    k32.FlushInstructionCache(hproc, ctypes.c_void_p(addr), 1)
    return bool(ok)


def launch_guarded(exe, args, cwd, log):
    """True when the client was started (patched or not). False means the caller should
    fall back to its normal launch (e.g. the exe needs elevation)."""
    si = STARTUPINFO()
    si.cb = ctypes.sizeof(si)
    pi = PROCESS_INFORMATION()
    cmdline = ctypes.create_unicode_buffer(f'"{exe}" {args}')
    if not k32.CreateProcessW(exe, cmdline, None, None, False, CREATE_SUSPENDED, None, cwd, ctypes.byref(si), ctypes.byref(pi)):
        log(f"startup guard: CreateProcess failed (error {ctypes.get_last_error()}) - using the normal launch")
        return False
    try:
        if _patch(pi.hProcess, log):
            log("startup guard: protection routine disabled before start (fixes the random startup crash)")
        k32.ResumeThread(pi.hThread)
        return True
    except Exception as error:
        log(f"startup guard failed ({error}) - the client was stopped, using the normal launch")
        k32.TerminateProcess(pi.hProcess, 1)
        return False
    finally:
        k32.CloseHandle(pi.hThread)
        k32.CloseHandle(pi.hProcess)
