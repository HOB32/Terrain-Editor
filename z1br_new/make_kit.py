"""make_kit.py - one .zip that puts the Z1BR (new) custom skins into another copy of the game.

For handing the skins to someone else's client and server (e.g. to ship to all players):

  client/PreviewAssets/data_x64_0.pack2         the Steam data pack with every custom skin's
                                                 item, image, model and table rows added
  client/PreviewAssets/dynamic-appearance.bin   the skins' looks (appearance records + shader
                                                 groups); the BR1315 server sends it to players
  client/PreviewAssets/preview-model-manifest.json   what the build changed, for auditing
  server/custom-skins/                          the skin library the BR1315 server reads
  import/Z1BR-skins-library.zip                 the same skins in the Z1BR skins page's
                                                 Import .zip format (for another dev hub)
  checksums.sha256, README.txt

Everything comes from the last "Apply to game" build; the kit refuses to pack a build that is
older than the library, so what ships is what the library says.

    python z1br_new/make_kit.py [--out <folder>]
"""
import argparse
import hashlib
import importlib.util
import json
import os
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIENT_FILES = ('data_x64_0.pack2', 'dynamic-appearance.bin', 'preview-model-manifest.json')


def _manager():
    spec = importlib.util.spec_from_file_location('z1br_skin_manager_kit', HERE / 'skin_manager.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def make_kit(out_dir=None, log=print):
    m = _manager()
    client = m.client_root()
    assets = client / 'PreviewAssets'
    missing = [n for n in CLIENT_FILES if not (assets / n).is_file()]
    if missing:
        raise RuntimeError(f'No client build to pack ({", ".join(missing)} missing). Press "Apply to game" first.')
    if m.pending():
        raise RuntimeError('The skin library changed after the last "Apply to game". Apply first, so the kit '
                           'matches the library.')
    manifest = json.loads((assets / 'preview-model-manifest.json').read_text(encoding='utf-8'))
    try:
        season = json.loads((assets / 'season-packs.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        season = {}
    missing = [n for n in season if not (assets / n).is_file()]
    if missing:
        raise RuntimeError(f'season-packs.json lists {", ".join(missing)}, which is not in PreviewAssets.')
    registry = json.loads((m.LIBRARY / 'registry.json').read_text(encoding='utf-8'))
    skins = registry.get('skins') or {}
    built_at = time.strftime('%Y-%m-%d %H:%M', time.localtime((assets / 'data_x64_0.pack2').stat().st_mtime))

    out_dir = Path(out_dir) if out_dir else m.catalog().data_root() / 'build' / 'z1br-new-kit'
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f'Z1BR-new-skins-kit-{time.strftime("%Y%m%d-%H%M")}.zip'
    partial = target.with_suffix('.zip.partial')
    sums = []
    with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in CLIENT_FILES:
            log(f'client/PreviewAssets/{name}')
            z.write(assets / name, f'client/PreviewAssets/{name}')
            sums.append((_sha256(assets / name), f'client/PreviewAssets/{name}'))
        # Packs a season (e.g. Christmas, season1315.py) rebuilt: without them a client would get the
        # season's data rows but not its zone, so they travel with the skins.
        for name in season:
            log(f'client/PreviewAssets/{name} (season)')
            z.write(assets / name, f'client/PreviewAssets/{name}')
            sums.append((_sha256(assets / name), f'client/PreviewAssets/{name}'))
        files = sorted(p for p in m.LIBRARY.rglob('*') if p.is_file() and '_retired' not in p.relative_to(m.LIBRARY).parts)
        log(f'server/custom-skins ({len(files)} files)')
        for p in files:
            arc = f'server/custom-skins/{p.relative_to(m.LIBRARY).as_posix()}'
            z.write(p, arc)
            sums.append((_sha256(p), arc))
        log('import/Z1BR-skins-library.zip')
        library_zip = m.export_zip(None)
        z.writestr('import/Z1BR-skins-library.zip', library_zip)
        sums.append((hashlib.sha256(library_zip).hexdigest(), 'import/Z1BR-skins-library.zip'))
        z.writestr('checksums.sha256', ''.join(f'{h}  {n}\n' for h, n in sums))
        z.writestr('README.txt', _readme(manifest, skins, built_at, season))
    os.replace(partial, target)
    for old in out_dir.glob('Z1BR-new-skins-kit-*.zip'):
        if old != target:
            old.unlink(missing_ok=True)
    log(f'Kit: {target} ({target.stat().st_size / 1048576:.1f} MB)')
    return target


def _readme(manifest, skins, built_at, season=None):
    season = season or {}
    season_lines = []
    if season:
        season_lines = ['', 'SEASON PACKS (also every player)',
                        '  These packs were rebuilt for the current season (e.g. Christmas). Copy each over the',
                        '  client\'s own file of the same name, after checking the original matches:']
        season_lines += [f'  {name}: original SHA-256 {info.get("sha256")}  ({info.get("why", "")})'
                         for name, info in season.items()]
        season_lines += ['  To end the season, put the originals back (and use a kit built without it).']
    rows = []
    for key, s in sorted(skins.items(), key=lambda kv: kv[1].get('index', 0)):
        display = s.get('display') or {}
        model = (s.get('model') or {}).get('actor') or 'stock model'
        rows.append(f'  {display.get("name") or key:34} item {s.get("reward")}  recipe {s.get("recipe")}  '
                    f'rarity {display.get("rarity", "-")}  model {model}' + (f'  (repaints stock item {s["fixes"]})' if s.get('fixes') else ''))
    return '\r\n'.join([
        'Z1BR (new) custom skins - install kit',
        f'Built {built_at} from the dev hub library ({len(skins)} skins).',
        '',
        'WHAT IT IS FOR',
        '  The Steam H1Z1 client 1.0.326.439939 with the BR1315 server (the Z1BR (new) stack).',
        f'  data_x64_0.pack2 was built on the Steam data pack with SHA-256 {manifest.get("sourceSha256")}.',
        '  Use it only on a client whose original data_x64_0.pack2 has that checksum.',
        '',
        'INSTALL - CLIENT (every player)',
        '  1. Back up the client\'s Resources\\Assets\\data_x64_0.pack2.',
        '  2. Copy client\\PreviewAssets\\data_x64_0.pack2 over it (or into the folder ClientConfig.ini',
        '     PackFileDir points at, if the client loads packs from a separate folder).',
        '  Every other game file stays as Steam installed it' + (' (except the season packs below).' if season else '.'),
        *season_lines,
        '',
        'INSTALL - SERVER (BR1315)',
        '  1. Copy server\\custom-skins into the server folder (replacing its custom-skins).',
        '  2. Put client\\PreviewAssets\\dynamic-appearance.bin in the PreviewAssets folder of the client',
        '     the server reads (Z1BR_CLIENT); the server sends it to players at login.',
        '  3. Restart the server. Client and server must come from the same kit, or skins fall back.',
        '',
        'ANOTHER DEV HUB',
        '  import\\Z1BR-skins-library.zip goes in the "Z1BR skins" page: Import .zip, then Apply to game.',
        '',
        'CHECK',
        '  checksums.sha256 lists every file (sha256sum -c checksums.sha256).',
        '  data_x64_0.pack2 holds Steam game data plus the skins: share it only with people who own the game.',
        '',
        'SKINS',
        *rows,
        ''])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', help='folder for the .zip (default: <hub data>\\build\\z1br-new-kit)')
    args = parser.parse_args()
    try:
        make_kit(args.out)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
