"""Z1BR debugger - inspect the running H1Z1 client (the depot build the launcher starts).

    py -3 launcher/z1br_debug.py watch                 live values from probes.json "watches" (read-only, safe)
    py -3 launcher/z1br_debug.py watch camera-position zone-name --every 1
    py -3 launcher/z1br_debug.py scan -518 237.3 -3698 find where float x,y,z sits in memory (e.g. the character)
    py -3 launcher/z1br_debug.py peek 0x1234abcd f32x3 read any address (hex) as a type
    py -3 launcher/z1br_debug.py attach                attach: crash reports + debug output (+ probes)
    py -3 launcher/z1br_debug.py attach --probe zone-load static-view

Add --wait to wait for the game to start. Everything is also appended to
%LOCALAPPDATA%\\z1br-launcher\\logs\\debugger.log. Watches and probes live in
launcher/debugger/probes.json (addresses are RVAs into H1Z1.exe)."""
import argparse
import json
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from debugger import memory  # noqa: E402
from debugger.attach import Debugger  # noqa: E402
import z1br_launcher  # noqa: E402

DEFS = HERE / "debugger" / "probes.json"
LOG = z1br_launcher.LOG_DIR / "debugger.log"


def logger():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    handle = open(LOG, "a", encoding="utf-8")
    lock = threading.Lock()

    def log(line):
        stamped = f"{time.strftime('%H:%M:%S')} {line}"
        with lock:
            print(stamped, flush=True)
            handle.write(stamped + "\n")
            handle.flush()
    return log


def definitions():
    data = json.loads(DEFS.read_text(encoding="utf-8"))
    return data.get("watches", {}), data.get("probes", {})


def game_pid(wait, log):
    pid = memory.find_pid()
    if pid or not wait:
        return pid
    log("waiting for H1Z1.exe ...")
    while not pid:
        time.sleep(1)
        pid = memory.find_pid()
    return pid


def cmd_watch(args, log):
    watches, _ = definitions()
    names = args.names or list(watches)
    unknown = [n for n in names if n not in watches]
    if unknown:
        sys.exit(f"unknown watch(es): {', '.join(unknown)}; known: {', '.join(watches)}")
    pid = game_pid(args.wait, log)
    if not pid:
        sys.exit("H1Z1.exe is not running (use --wait)")
    proc = memory.Process(pid)
    log(f"watching pid {pid} (base {proc.base:#x}): {', '.join(names)}")
    last = {}
    end = time.time() + args.duration if args.duration else None
    while True:
        if memory.find_pid() != pid:
            log("game exited")
            return
        for name in names:
            w = watches[name]
            addr = proc.resolve([int(str(x), 0) for x in w["chain"]])
            value = memory.fmt(proc.value(addr, w["type"])) if addr else "<unreadable>"
            if last.get(name) != value:
                last[name] = value
                log(f"{name:16} = {value}")
        if args.once or (end and time.time() > end):
            return
        time.sleep(args.every)


def cmd_scan(args, log):
    pid = game_pid(args.wait, log)
    if not pid:
        sys.exit("H1Z1.exe is not running (use --wait)")
    proc = memory.Process(pid)
    values = [float(v) for v in args.values]
    log(f"scanning pid {pid} for {values} (tolerance {args.tolerance}) ...")
    hits = proc.scan_floats(values, args.tolerance, args.limit)
    for addr in hits:
        near = proc.read(addr - 32, 96) or b""
        floats = [round(f, 2) for f in memory.struct.unpack_from(f"<{len(near) // 4}f", near)] if near else []
        in_exe = "H1Z1.exe+%#x" % (addr - proc.base) if proc.base <= addr < proc.base + 0x5000000 else "heap"
        log(f"hit {addr:#x} ({in_exe})  floats around: {floats}")
    log(f"{len(hits)} hit(s)")


def cmd_peek(args, log):
    pid = game_pid(args.wait, log)
    proc = memory.Process(pid)
    addr = int(args.address, 16)
    log(f"{addr:#x} {args.type} = {memory.fmt(proc.value(addr, args.type))}")


def cmd_attach(args, log):
    _, probes = definitions()
    chosen = []
    for name in args.probe or []:
        if name not in probes:
            sys.exit(f"unknown probe {name}; known: {', '.join(probes)}")
        chosen.append({"name": name, **probes[name]})
    if len(chosen) > 4:
        sys.exit("at most 4 probes at once (hardware breakpoints)")
    pid = game_pid(args.wait, log)
    if not pid:
        sys.exit("H1Z1.exe is not running (use --wait)")
    end = time.time() + args.duration if args.duration else None
    dbg = Debugger(pid, log, chosen, stop=lambda: bool(end and time.time() > end), max_hits=args.max_hits)
    try:
        dbg.run()
    except KeyboardInterrupt:
        log("stopping")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wait", action="store_true", help="wait for H1Z1.exe to start")
    sub = parser.add_subparsers(dest="cmd")
    w = sub.add_parser("watch", help="read-only live values")
    w.add_argument("names", nargs="*")
    w.add_argument("--every", type=float, default=2.0)
    w.add_argument("--for", dest="duration", type=float, default=0, help="seconds, 0 = until the game exits")
    w.add_argument("--once", action="store_true")
    s = sub.add_parser("scan", help="find float values in memory")
    s.add_argument("values", nargs="+")
    s.add_argument("--tolerance", type=float, default=0.05)
    s.add_argument("--limit", type=int, default=40)
    p = sub.add_parser("peek", help="read one address")
    p.add_argument("address")
    p.add_argument("type")
    a = sub.add_parser("attach", help="debugger: crashes, debug output, probes")
    a.add_argument("--probe", nargs="*")
    a.add_argument("--for", dest="duration", type=float, default=0)
    a.add_argument("--max-hits", type=int, default=20)
    args, rest = parser.parse_known_args()
    if args.cmd is None:
        args = parser.parse_args(["watch", *rest])
    elif rest:
        parser.error(f"unrecognised arguments: {' '.join(rest)}")
    log = logger()
    {"watch": cmd_watch, "scan": cmd_scan, "peek": cmd_peek, "attach": cmd_attach}[args.cmd](args, log)


if __name__ == "__main__":
    main()
