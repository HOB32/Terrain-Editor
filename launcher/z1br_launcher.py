"""Fast local launcher for H1Z1 Z1BR.

Follows the H1Emu flow (h1emu-launcher's LaunchLocalServer + LaunchClient, and
h1emu-server-template's login/zone split) but runs entirely from this machine:
no Steam login, no downloads, no update checks. Play = start the local login and
zone servers, wait until their UDP ports are bound, then start H1Z1.exe pointed
at the login server.

Pointing at a remote emulator later is one change: set the endpoint to that
host:port and the local servers are skipped.

    py -3 launcher/z1br_launcher.py            # window
    py -3 launcher/z1br_launcher.py --check    # preflight report only
    py -3 launcher/z1br_launcher.py --play     # no window: servers + client
"""
import argparse
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import steam_paths  # noqa: E402  (lives in the hub root)
import startup_guard  # noqa: E402
import locale_overlay  # noqa: E402

SETTINGS_FILE = Path(os.environ.get("LOCALAPPDATA", Path.home()), "z1br-launcher", "settings.json")
LOG_DIR = SETTINGS_FILE.parent / "logs"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

DEFAULTS = {
    "client_dir": "",          # folder holding H1Z1.exe; auto-detected when blank
    "client_exe": "H1Z1.exe",  # straight to the game, not LaunchPad/BattlEye
    "endpoint": "127.0.0.1:1115",
    # h1z1-server reads the session id as JSON; gameVersion 3 (H1Z1_KOTK_PS3) is the
    # Z1BR/KotK client. A bare id falls back to Just Survive 2016 and the client
    # sits on "trying to connect you with servers".
    "session_id": '{"sessionId":"0","gameVersion":3}',
    # Same arguments h1emu-launcher passes (LauncherWindow.LaunchClient).
    "client_args": "sessionid={session} server={endpoint}",
    # The client's own logs (LoadedAssets.log, SerializeBufferXmlErrors.log, ...) in
    # Logs under the client's working folder (the client folder, or with custom text
    # %LOCALAPPDATA%\z1br-launcher\client-root), for diagnosing assets offline; 0 = off.
    # At 6 the menu world's per-frame DestructibleTerrainObjectProcessor warnings (level 2,
    # ~3,000 lines/s) hung the client (AppHang, 2026-09-24); the zone servers no longer send the
    # Just Survive DTO list that caused them (zoneserver.js customizeDTO). 3 = errors such as
    # "#ActorDefinitionFailures.log" (logged at level 3, H1Z1.exe 0x14537f0), without the chatter.
    "client_log_level": 3,
    # Custom skin names/descriptions (server data/custom/locale_strings.json): the client is
    # started from a launcher folder with those strings merged into its locale (see
    # locale_overlay.py); the game's own files are not changed. False = start in client_dir.
    # Off in favour of locale_patch below. (The 2026-09-24 startup crashes first blamed on this
    # folder were Assets_261 entries sharing bytes - AV at H1Z1.exe+0x1579ca2 - now fixed.)
    "locale_overlay": False,
    # Instead the strings are merged into <client>\Locale itself at launch (the user's choice,
    # 2026-09-24): originals kept in %LOCALAPPDATA%\z1br-launcher\locale-backup and put back
    # when locale_strings.json is gone. Stock entries stay byte-identical.
    "locale_patch": True,
    "server_dir": str(HERE / "server"),
    "node": "",                # node.exe; auto-detected when blank
    # One entry per process, as in h1emu-server-template (start-login / start-zone).
    # {node} and {npm} expand to the detected runtime. A fork with its own
    # script can replace both with e.g. {"cmd": ["{npm}", "run", "start-2016"]}.
    # "env" on an entry adds to / overrides the shared env for that process only.
    "servers": [
        {"name": "login", "cmd": ["{node}", "loginserver.js"], "port": 1115},
        {"name": "zone", "cmd": ["{node}", "zoneserver.js"], "port": 1117},
        # Combat training world: PLAY -> TRAINING joins it (listed by the login server as
        # game mode 15). The KotK map, no saving, so it never touches the menu world's saves.
        {"name": "training", "cmd": ["{node}", "zoneserver.js"], "port": 1118,
         "env": {"ZONE_PORT": "1118", "WORLD_ID": "2", "Z1BR_ZONE": "Z2", "Z1BR_TRAINING": "1",
                 "ENABLE_SAVES": "false"}},
    ],
    # Empty MONGO_URL = h1z1-server solo mode. SERVER_GAME_MODE overrides the zone's
    # config.yaml (server.gameMode); battle royale makes it answer as KotK/Z1BR.
    # Z1BR_TIME_OF_DAY: every zone (menu LoginZone and the training world) holds this clock,
    # static ("HH:MM"; "season" lets the installed season set it, "off" runs config.yaml's cycle).
    "env": {"MONGO_URL": "", "WORLD_ID": "1", "SERVER_GAME_MODE": "BATTLE_ROYALE", "Z1BR_TIME_OF_DAY": "13:00"},
    "ready_timeout": 60,
    # Start launcher/z1br_debug.py with the game: "" off, "watch" (read-only live values),
    # "attach" (crash reports + debug output; add probes with debugger_args).
    "debugger": "",
    "debugger_args": [],
}
# Defaults written to settings.json by earlier versions, which saved every key.
STALE = {"session_id": "0", "env": {"MONGO_URL": "", "WORLD_ID": "1"}}


def load_settings():
    settings = json.loads(json.dumps(DEFAULTS))
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    for key, value in saved.items():
        if STALE.get(key) == value:
            continue
        if isinstance(value, dict) and isinstance(settings.get(key), dict):
            settings[key].update(value)
        else:
            settings[key] = value
    return settings


def save_settings(settings):
    """Only what differs from DEFAULTS, so new defaults reach existing installs."""
    changed = {k: v for k, v in settings.items() if DEFAULTS.get(k) != v}
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(changed, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- detection

def find_client(settings):
    """The Z1BR client folder: the setting, else the KotK depot, else common/H1Z1."""
    exe = settings["client_exe"]
    candidates = [settings["client_dir"]]
    for game in (steam_paths.KOTK_DEPOT, steam_paths.H1Z1):
        assets = steam_paths.find_assets(game)
        if assets:
            candidates.append(str(Path(assets).parent.parent))
    for folder in filter(None, candidates):
        if Path(folder, exe).is_file():
            return folder
    return None


def find_node(settings):
    """A local node.exe: the setting, a portable copy under launcher/runtime or the
    server folder (H1Emu's node-v*-win-x64 layout), PATH, or Program Files."""
    server_dir = Path(settings["server_dir"])
    candidates = [settings["node"], HERE / "runtime" / "node" / "node.exe"]
    candidates += sorted(server_dir.glob("node-v*-win-x64/node.exe"), reverse=True)
    candidates += sorted(HERE.glob("runtime/node-v*-win-x64/node.exe"), reverse=True)
    candidates += [shutil.which("node"), Path(os.environ.get("ProgramFiles", r"C:\Program Files"), "nodejs", "node.exe")]
    for path in filter(None, candidates):
        if Path(path).is_file():
            return str(Path(path))
    return None


def parse_endpoint(endpoint):
    host, _, port = endpoint.strip().rpartition(":")
    if not host or not port.isdigit():
        raise ValueError(f"Endpoint must look like host:port, not '{endpoint}'")
    return host, int(port)


def is_local(settings):
    return parse_endpoint(settings["endpoint"])[0].lower() in LOCAL_HOSTS


def udp_port_in_use(port):
    """True once something has bound the UDP port (the servers bind 0.0.0.0)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("0.0.0.0", port))
        return False
    except OSError:
        return True
    finally:
        sock.close()


def udp_port_owner(port):
    """(pid, command line) of the process bound to a UDP port, or None."""
    script = (f"$e = Get-NetUDPEndpoint -LocalPort {port} -ErrorAction SilentlyContinue | Select-Object -First 1; "
              "if ($e) { $p = Get-CimInstance Win32_Process -Filter \"ProcessId=$($e.OwningProcess)\"; "
              "\"$($e.OwningProcess)`t$($p.CommandLine)\" }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                             timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out or "\t" not in out:
        return None
    pid, cmdline = out.split("\t", 1)
    return (int(pid), cmdline) if pid.isdigit() else None


def preflight(settings):
    """[(label, ok, detail)] for every piece Play needs; nothing touches the network."""
    rows = []
    client = find_client(settings)
    if client:
        # The Z1BR depot ships .pack files, later H1Z1 builds .pack2.
        packs = len([p for p in Path(client, "Resources", "Assets").glob("*.pack*") if p.suffix in (".pack", ".pack2")])
        rows.append(("Client", packs > 0, f"{client}  ({packs} asset packs)" if packs else f"{client}  (no asset packs in Resources\\Assets)"))
    else:
        rows.append(("Client", False, f"{settings['client_exe']} not found - set the client folder"))
    try:
        host, port = parse_endpoint(settings["endpoint"])
        rows.append(("Endpoint", True, f"{host}:{port}" + ("  (local servers)" if host.lower() in LOCAL_HOSTS else "  (remote - local servers skipped)")))
    except ValueError as error:
        rows.append(("Endpoint", False, str(error)))
        return rows
    if not is_local(settings):
        return rows
    node = find_node(settings)
    rows.append(("Node.js", bool(node), node or "no node.exe - put a portable Node in launcher\\runtime\\node\\ or install Node LTS"))
    server_dir = Path(settings["server_dir"])
    uses_node = any("{node}" in part or "{npm}" in part for s in settings["servers"] for part in s["cmd"])
    if not server_dir.is_dir():
        rows.append(("Server", False, f"{server_dir} does not exist"))
    elif uses_node and not (server_dir / "node_modules" / "h1z1-server").is_dir():
        rows.append(("Server", False, f"{server_dir}\\node_modules\\h1z1-server missing - see launcher\\README.md"))
    else:
        rows.append(("Server", True, str(server_dir)))
    return rows


# ---------------------------------------------------------------- running

class Launcher:
    def __init__(self, settings, log=print):
        self.settings = settings
        self.log = log
        self.servers = []  # (name, Popen, logfile)

    def _expand(self, cmd, node):
        npm = str(Path(node).parent / "npm.cmd") if node else "npm"
        return [part.replace("{node}", node or "node").replace("{npm}", npm) for part in cmd]

    def servers_running(self):
        return [name for name, proc, _ in self.servers if proc.poll() is None]

    def start_servers(self):
        node = find_node(self.settings)
        env = dict(os.environ, **{k: str(v) for k, v in self.settings["env"].items()})
        if node:
            env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        for spec in self.settings["servers"]:
            port = spec.get("port")
            if port and udp_port_in_use(port) and not self._replace_stale(spec):
                self.log(f"{spec['name']}: UDP {port} already bound by another program - reusing it")
                continue
            logfile = open(LOG_DIR / f"{spec['name']}.log", "w", encoding="utf-8", errors="replace")
            proc_env = dict(env, **{k: str(v) for k, v in spec.get("env", {}).items()})
            # first few real instances of every packet sent, for the offline decoder audit
            proc_env.setdefault("Z1BR_PACKET_CAPTURE", str(LOG_DIR / f"{spec['name']}-packets.json"))
            proc = subprocess.Popen(self._expand(spec["cmd"], node), cwd=self.settings["server_dir"], env=proc_env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.servers.append((spec["name"], proc, logfile))
            threading.Thread(target=self._pump, args=(spec["name"], proc, logfile), daemon=True).start()
            self.log(f"{spec['name']}: started (pid {proc.pid})")

    def _replace_stale(self, spec):
        """A port held by one of our own servers left over from an earlier launcher run is
        stopped so this run starts the current code (reusing it kept old server code live
        after every change). Anything else on the port is left alone. True = port is free."""
        owner = udp_port_owner(spec["port"])
        script = spec["cmd"][-1]
        if not owner or script not in owner[1] or "node" not in owner[1].lower():
            return False
        subprocess.run(["taskkill", "/PID", str(owner[0]), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(40):
            if not udp_port_in_use(spec["port"]):
                self.log(f"{spec['name']}: stopped the old server on UDP {spec['port']} (pid {owner[0]}) to start the current one")
                return True
            time.sleep(0.25)
        return False

    def _pump(self, name, proc, logfile):
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if "<- LoginRequest" in line:
                self.logins = getattr(self, "logins", 0) + 1
            logfile.write(line + "\n")
            logfile.flush()
            self.log(f"[{name}] {line}")
        logfile.close()
        self.log(f"{name}: exited with code {proc.wait()}")

    def wait_ready(self):
        ports = {s["name"]: s["port"] for s in self.settings["servers"] if s.get("port")}
        deadline = time.time() + self.settings["ready_timeout"]
        while time.time() < deadline:
            waiting = [n for n, p in ports.items() if not udp_port_in_use(p)]
            if not waiting:
                self.log("Servers ready: " + ", ".join(f"{n} UDP {p}" for n, p in ports.items()))
                return True
            dead = [n for n, proc, _ in self.servers if proc.poll() is not None and n in waiting]
            if dead:
                self.log(f"Server stopped before it was ready: {', '.join(dead)} - see {LOG_DIR}")
                return False
            time.sleep(0.25)
        self.log(f"Timed out waiting for: {', '.join(waiting)}")
        return False

    def launch_client(self):
        client = find_client(self.settings)
        if not client:
            raise RuntimeError("Client not found")
        args = self.settings["client_args"].format(session=self.settings["session_id"], endpoint=self.settings["endpoint"])
        if self.settings.get("client_log_level") and "LocalLogLevel" not in args:
            args += f" Logging:LocalLogLevel={int(self.settings['client_log_level'])}"
        exe = str(Path(client, self.settings["client_exe"]))
        cwd = client
        strings = locale_overlay.load_strings(self.settings["server_dir"])
        if self.settings.get("locale_overlay") and strings:
            try:
                cwd = str(locale_overlay.build_root(client, SETTINGS_FILE.parent / "client-root", strings, self.log))
            except (OSError, subprocess.CalledProcessError) as error:
                self.log(f"Custom text not applied ({error}); starting from the client folder")
                cwd = client
        elif self.settings.get("locale_patch") and not getattr(self, "_locale_off", False):
            try:  # no strings file (skins uninstalled) puts the original files back
                locale_overlay.sync_in_place(client, strings, SETTINGS_FILE.parent / "locale-backup", self.log)
            except OSError as error:
                self.log(f"Custom text not applied ({error})")
        self.log(f"Starting {exe} {args}")
        try:
            # startup_guard.launch_guarded patches before any game code runs; tested
            # 2026-09-23 it made 10/12 launches die (the protection's early integrity
            # check sees the patch), so it stays off until the timing is understood.
            if self.settings.get("startup_guard") and startup_guard.launch_guarded(exe, args, cwd, self.log):
                return
            subprocess.Popen([exe, *args.split()], cwd=cwd)
        except OSError as error:
            if getattr(error, "winerror", None) != 740:  # 740 = needs elevation
                raise
            self.log("Client needs administrator rights - asking Windows")
            result = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, cwd, 1)
            if result <= 32:
                raise RuntimeError(f"Windows refused to start the client (code {result})") from error

    def client_running(self):
        exe = self.settings["client_exe"]
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return exe.lower() in out.lower()

    def launch_with_retry(self):
        """The depot client dies at startup about 1 launch in 6 (access violation in its
        protection code, before it contacts the server; measured 2/12 on 2026-09-23). A
        relaunch clears it, so a client that disappears before logging in is restarted."""
        attempts = int(self.settings.get("startup_retries", 3)) + 1
        local = is_local(self.settings)
        for attempt in range(1, attempts + 1):
            before = getattr(self, "logins", 0)
            self.launch_client()
            start = time.time()
            while time.time() < start + 25:
                time.sleep(0.5)
                if local and getattr(self, "logins", 0) > before:
                    self.log("Client connected to the login server")
                    return True
                # Gone (or never showed up) without logging in = crashed at startup.
                if not self.client_running() and time.time() > start + 1.5:
                    break
            else:
                return True  # still running after 25 s (remote endpoint, or slow start)
            if attempt < attempts:
                self.log(f"Client closed during startup (known intermittent crash) - relaunching ({attempt}/{attempts - 1})")
                # Two startup deaths in a row with custom text merged into the game's Locale:
                # put the original files back for the remaining tries (names show stock).
                if attempt >= 2 and self.settings.get("locale_patch") and not getattr(self, "_locale_off", False):
                    self._locale_off = True
                    try:
                        locale_overlay.sync_in_place(find_client(self.settings), {},
                                                     SETTINGS_FILE.parent / "locale-backup", self.log)
                        self.log("Retrying without the custom skin names")
                    except OSError as error:
                        self.log(f"Could not restore the original locale files ({error})")
                time.sleep(1.5)
        self.log("Client kept crashing at startup - see Windows Event Viewer > Application for H1Z1.exe errors")
        return False

    def check_packs(self):
        """Overlay packs (Assets_256 and up, written by the dev hub's tools) must pass the
        client's start-up pack checks (pack_startup_check.py, decoded from H1Z1.exe) or the
        client dies at start-up (AV at +0x1579ca2). A failing pack is rewritten in the safe
        layout with the same files (pack_relayout.py) before the client starts."""
        try:
            import pack_startup_check
            import pack_relayout
        except ImportError as error:
            self.log(f"Pack check unavailable ({error})")
            return
        client = find_client(self.settings)
        for path in sorted(Path(client, "Resources", "Assets").glob("Assets_*.pack")):
            if not path.stem[7:].isdigit() or int(path.stem[7:]) < 256:
                continue
            problem = pack_startup_check.check(path)
            if not problem:
                continue
            self.log(f"{path.name} would crash the client ({problem}) - rewriting it in the safe layout")
            try:
                pack_relayout.relayout(path)
                self.log(f"{path.name} fixed")
            except (OSError, ValueError) as error:
                self.log(f"{path.name} could not be fixed: {error}")

    def play(self):
        problems = [f"{label}: {detail}" for label, ok, detail in preflight(self.settings) if not ok]
        if problems:
            for problem in problems:
                self.log("Cannot play - " + problem)
            return False
        if is_local(self.settings):
            self.start_servers()
            if not self.wait_ready():
                return False
        self.check_packs()
        ok = self.launch_with_retry()
        self.start_debugger()
        return ok

    def start_debugger(self):
        mode = self.settings.get("debugger")
        if mode not in ("watch", "attach"):
            return
        cmd = [sys.executable, str(HERE / "z1br_debug.py"), "--wait", mode, *self.settings.get("debugger_args", [])]
        self.debugger = subprocess.Popen(cmd, cwd=str(HERE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.log(f"debugger ({mode}) started - output in {LOG_DIR / 'debugger.log'}")

    def stop_servers(self):
        debugger = getattr(self, "debugger", None)
        if debugger and debugger.poll() is None:
            debugger.terminate()
            self.log("debugger: stopped")
        for name, proc, _ in self.servers:
            if proc.poll() is None:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                self.log(f"{name}: stopped")
        self.servers.clear()


# ---------------------------------------------------------------- window

def run_window(settings):
    import queue
    import tkinter as tk
    from tkinter import filedialog, scrolledtext

    bg, panel, fg, dim, accent, bad = "#14161a", "#1d2026", "#e7e9ee", "#8b92a1", "#e8a33d", "#e5534b"
    root = tk.Tk()
    root.title("Z1BR Local Launcher")
    root.configure(bg=bg)
    root.minsize(640, 460)
    lines = queue.Queue()
    launcher = Launcher(settings, log=lines.put)

    header = tk.Frame(root, bg=bg)
    header.pack(fill="x", padx=16, pady=(14, 6))
    tk.Label(header, text="H1Z1  Z1BR", bg=bg, fg=accent, font=("Segoe UI Semibold", 18)).pack(side="left")
    tk.Label(header, text="local launcher", bg=bg, fg=dim, font=("Segoe UI", 11)).pack(side="left", padx=8, pady=(6, 0))

    status = tk.Frame(root, bg=panel)
    status.pack(fill="x", padx=16)

    form = tk.Frame(root, bg=bg)
    form.pack(fill="x", padx=16, pady=8)
    fields = {}
    for row, (key, label) in enumerate([("endpoint", "Endpoint"), ("client_dir", "Client folder"), ("server_dir", "Server folder")]):
        tk.Label(form, text=label, bg=bg, fg=dim, font=("Segoe UI", 9)).grid(row=row, column=0, sticky="w", pady=2)
        var = tk.StringVar(value=settings[key])
        fields[key] = var
        tk.Entry(form, textvariable=var, bg=panel, fg=fg, insertbackground=fg, relief="flat",
                 font=("Consolas", 10)).grid(row=row, column=1, sticky="ew", padx=8, ipady=3)
        if key != "endpoint":
            tk.Button(form, text="…", bg=panel, fg=fg, relief="flat", width=3,
                      command=lambda v=var: v.set(filedialog.askdirectory(initialdir=v.get() or None) or v.get())
                      ).grid(row=row, column=2)
    form.columnconfigure(1, weight=1)

    def sync():
        for key, var in fields.items():
            settings[key] = var.get().strip()
        save_settings(settings)

    def refresh():
        sync()
        for child in status.winfo_children():
            child.destroy()
        for row, (label, ok, detail) in enumerate(preflight(settings)):
            tk.Label(status, text="●", bg=panel, fg="#57ab5a" if ok else bad).grid(row=row, column=0, padx=(10, 4), pady=3)
            tk.Label(status, text=label, bg=panel, fg=fg, font=("Segoe UI Semibold", 9), width=9, anchor="w").grid(row=row, column=1, sticky="w")
            tk.Label(status, text=detail, bg=panel, fg=dim, font=("Segoe UI", 9), anchor="w").grid(row=row, column=2, sticky="w", padx=(0, 10))

    buttons = tk.Frame(root, bg=bg)
    buttons.pack(fill="x", padx=16)
    play = tk.Button(buttons, text="PLAY", bg=accent, fg="#111", activebackground="#f0b75c", relief="flat",
                     font=("Segoe UI Black", 13), width=12)
    play.pack(side="left")

    def do_play():
        refresh()
        play.config(state="disabled")

        def work():
            try:
                launcher.play()
            except Exception as error:  # surfaced in the log, not a traceback window
                lines.put(f"Error: {error}")
            finally:
                root.after(0, lambda: play.config(state="normal"))
        threading.Thread(target=work, daemon=True).start()

    play.config(command=do_play)
    debug_var = tk.StringVar(value=settings.get("debugger") or "off")

    def set_debug(*_):
        settings["debugger"] = "" if debug_var.get() == "off" else debug_var.get()
        save_settings(settings)
    debug_var.trace_add("write", set_debug)
    tk.Label(buttons, text="Debugger", bg=bg, fg=dim, font=("Segoe UI", 9)).pack(side="right", padx=(8, 4))
    menu = tk.OptionMenu(buttons, debug_var, "off", "watch", "attach")
    menu.config(bg=panel, fg=fg, relief="flat", highlightthickness=0, font=("Segoe UI", 9))
    menu.pack(side="right")
    for text, cmd in [("Stop servers", launcher.stop_servers), ("Recheck", refresh),
                      ("Logs", lambda: os.startfile(LOG_DIR) if LOG_DIR.exists() else None)]:
        tk.Button(buttons, text=text, bg=panel, fg=fg, relief="flat", font=("Segoe UI", 9),
                  command=cmd).pack(side="left", padx=(8, 0), ipady=4, ipadx=6)

    log = scrolledtext.ScrolledText(root, bg="#0f1114", fg="#c9ced8", relief="flat", font=("Consolas", 9), height=12)
    log.pack(fill="both", expand=True, padx=16, pady=(10, 16))

    def drain():
        while not lines.empty():
            log.insert("end", lines.get() + "\n")
            log.see("end")
        root.after(100, drain)

    def close():
        sync()
        launcher.stop_servers()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    refresh()
    drain()
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="print the preflight report and exit")
    parser.add_argument("--play", action="store_true", help="start servers and client without the window")
    parser.add_argument("--endpoint", help="host:port of the login server (saved)")
    options = parser.parse_args()
    settings = load_settings()
    if options.endpoint:
        settings["endpoint"] = options.endpoint
        save_settings(settings)
    if options.check:
        rows = preflight(settings)
        for label, ok, detail in rows:
            print(f"[{'ok' if ok else '!!'}] {label:9} {detail}")
        sys.exit(0 if all(ok for _, ok, _ in rows) else 1)
    if options.play:
        launcher = Launcher(settings)
        if not launcher.play():
            sys.exit(1)
        if launcher.servers:
            print("Servers running - Ctrl+C to stop them.")
            try:
                while launcher.servers_running():
                    time.sleep(1)
            except KeyboardInterrupt:
                launcher.stop_servers()
        return
    run_window(settings)


if __name__ == "__main__":
    main()
