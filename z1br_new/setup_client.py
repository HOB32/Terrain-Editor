"""Prepare the isolated Z1BR (new, BR1315) client from this PC's Steam H1Z1 install.

The Steam install is never modified. The client is built at %LOCALAPPDATA%\\z1br-new\\client
(outside OneDrive, it is a game install):

  1. Copy the Steam H1Z1 folder WITHOUT Resources\\Assets (~0.7 GB; the 16 GB of packs stay put).
  2. Swap in the Steam API shim (ROTK Launcher's steam_api64.dll) so the client runs without
     Steam/Daybreak auth, keeping steam_api64.original.dll.
  3. Point ClientConfig.ini at the loopback services (login 1115, HTTP 8090) like
     server/prepare-client.ps1 does.
  4. Build PreviewAssets with server/patch-preview-assets.py: one rebuilt data_x64_0.pack2
     carrying the recovered wardrobe + every skin in server/custom-skins, and links (hard links
     when symlinks are not allowed) to the other 65 unchanged Steam packs.

Re-run it after adding skins to the library (steps 1-3 are skipped once the client exists).
  python z1br_new/setup_client.py [--steam <H1Z1 folder>] [--shim <steam_api64.dll>] [--skins-only]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent
SERVER = HERE / 'server'
sys.path.insert(0, str(HUB))

# H1Z1.exe 1.0.326.439939, the build every RVA in server/PROTOCOL-NOTES.md was taken from.
KNOWN_EXE = '5F5A4922B0671E4ED8FD415E753BE096EF7A17E360AE80E025F11544C8DB9261'
MARKER = '.z1br-local-copy'


def client_root():
    if os.environ.get('Z1BR_CLIENT'):
        return Path(os.environ['Z1BR_CLIENT']).resolve()
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'), 'z1br-new', 'client')


def find_steam_h1z1():
    import steam_paths
    assets = steam_paths.find_assets()
    return Path(assets).parent.parent if assets else None


def find_shim():
    candidates = [Path(os.environ.get('ProgramFiles', r'C:\Program Files'), 'ROTK Launcher', 'resources', 'patches', 'steam_api64.dll'),
                  Path(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'ROTK Launcher', 'resources', 'patches', 'steam_api64.dll')]
    return next((p for p in candidates if p.is_file()), None)


def find_reference():
    from asset_studio.catalog import find_server_data
    data = find_server_data()
    ref = data and Path(data, 'dataSources', 'ServerItemDefinitions.json')
    if not ref or not ref.is_file() or not Path(data, 'sampleData', 'dynamicappearance.json').is_file():
        raise SystemExit('Emulator data/2016 (ServerItemDefinitions.json + sampleData/dynamicappearance.json) not found; '
                         'set H1Z1_SERVER_DATA.')
    return ref


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest().upper()


def game_running(exe):
    out = subprocess.run(['powershell', '-NoProfile', '-Command',
                          "Get-CimInstance Win32_Process -Filter \"Name='H1Z1.exe'\" | ForEach-Object { $_.ExecutablePath }"],
                         capture_output=True, text=True).stdout
    return any(line.strip().lower() == str(exe).lower() for line in out.splitlines())


def configure(config_path, steam_assets):
    text = config_path.read_text(encoding='ascii', errors='replace')
    rules = [(r'(?im)^Server=.*$', 'Server=127.0.0.1:1115'),
             (r'(?im)^SteamGatewayUrl=.*$', 'SteamGatewayUrl=http://127.0.0.1:8090/rest/auth/session/create'),
             (r'(?im)^SoeAuthTicketUrl=.*$', 'SoeAuthTicketUrl=http://127.0.0.1:8090/rest/client/session/create'),
             (r'(?im)^(motd_uri|cb_uri|eula_uri)=.*$', r'\1=http://127.0.0.1:8090/'),
             (r'(?im)^Url=https://lpj[^\r\n]*', 'Url=http://127.0.0.1:8090/h1z1xx/live/'),
             (r'(?im)^Address=recap[^\r\n]*', 'Address=127.0.0.1:15081'),
             (r'(?im)^BaseURI=.*$', 'BaseURI=127.0.0.1'),
             (r'(?im)^AutoInitializeSystemSupport=.*$', 'AutoInitializeSystemSupport=0'),
             # Until PreviewAssets exists the client reads the Steam packs directly.
             (r'(?im)^PackFileDir=.*$', 'PackFileDir=' + str(steam_assets))]
    for pattern, value in rules:
        text = re.sub(pattern, lambda m: m.expand(value) if '\\1' in value else value, text)
    config_path.write_text(text, encoding='ascii', newline='')


def prepare_copy(steam, client, shim):
    if (client / MARKER).is_file():
        print(f'Client already prepared: {client}')
        return
    if client.exists() and any(client.iterdir()):
        raise SystemExit(f'{client} exists but is not a prepared Z1BR client; move it away first.')
    exe_hash = sha256(steam / 'H1Z1.exe')
    if exe_hash != KNOWN_EXE:
        print(f'WARNING: H1Z1.exe is not build 1.0.326.439939 ({exe_hash[:12]}...); packet layouts may not match.')
    client.mkdir(parents=True, exist_ok=True)
    print(f'Copying {steam} -> {client} (without Resources\\Assets)...')
    result = subprocess.run(['robocopy', str(steam), str(client), '/E', '/COPY:DAT', '/DCOPY:DAT', '/R:1', '/W:1',
                             '/XJ', '/NFL', '/NDL', '/NJH', '/NP', '/XD', str(steam / 'Resources' / 'Assets')])
    if result.returncode >= 8:
        raise SystemExit(f'Client copy failed: robocopy exit {result.returncode}')
    shutil.copy2(client / 'steam_api64.dll', client / 'steam_api64.original.dll')
    shutil.copy2(shim, client / 'steam_api64.dll')
    shutil.copy2(client / 'ClientConfig.ini', client / 'ClientConfig.before-local.ini')
    configure(client / 'ClientConfig.ini', steam / 'Resources' / 'Assets')
    (client / MARKER).write_text('Isolated Z1BR (new) development client, prepared from the Steam H1Z1 install '
                                 f'{steam} by the dev hub. The Steam install is unchanged.\n', encoding='ascii')
    print('Client copy prepared.')


def build_skins(client, steam):
    reference = find_reference()
    cmd = [sys.executable, str(SERVER / 'patch-preview-assets.py'), '--client', str(client),
           '--assets', str(steam / 'Resources' / 'Assets'), '--reference', str(reference), '--wardrobe']
    print('Building PreviewAssets (wardrobe + custom skin library)...')
    subprocess.run(cmd, check=True, cwd=SERVER)
    # The Created / Fixed / Hub only tree (z1br_new/skins) follows every build.
    subprocess.run([sys.executable, str(HERE / 'skin_catalog.py')], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--steam', type=Path, help='Steam H1Z1 folder (auto-detected)')
    ap.add_argument('--shim', type=Path, help='steam_api64.dll shim (default: ROTK Launcher\'s)')
    ap.add_argument('--skins-only', action='store_true', help='only rebuild PreviewAssets')
    ap.add_argument('--check', action='store_true', help='report what is found and exit')
    args = ap.parse_args()
    steam = args.steam or find_steam_h1z1()
    client = client_root()
    shim = args.shim or find_shim()
    status = {'steam': str(steam) if steam else None, 'client': str(client), 'clientReady': (client / MARKER).is_file(),
              'previewAssets': (client / 'PreviewAssets' / 'data_x64_0.pack2').is_file(), 'shim': str(shim) if shim else None}
    if args.check:
        print(json.dumps(status, indent=2))
        return
    if not steam or not (steam / 'H1Z1.exe').is_file():
        raise SystemExit('Steam H1Z1 install not found; pass --steam <folder>.')
    if game_running(client / 'H1Z1.exe'):
        raise SystemExit('Close the Z1BR (new) game first.')
    if not args.skins_only:
        if not shim:
            raise SystemExit('Steam API shim not found (install ROTK Launcher or pass --shim).')
        prepare_copy(steam, client, shim)
    build_skins(client, steam)
    print(f'Ready: {client}')


if __name__ == '__main__':
    main()
