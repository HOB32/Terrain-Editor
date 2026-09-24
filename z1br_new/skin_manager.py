"""Z1BR (new) skin manager: what the Dev Hub "Z1BR skins" page does when a button is pressed.

Everything the command line could do, without typing names:
  state()                  catalogue + last hub build (what can be added) + pending/job/game status
  add_from_build(names, fixes=None)   import finished hub skins into the library (as new, or as a fix)
  set_fix / unfix / set_display / remove   change a library skin
  fix_targets(item)        existing in-game skins a skin may repaint (same customise category)
  start_job('apply'|'hub-build')      rebuild the client / the hub drafts in the background
  play()                   start Start-Z1BR-New.bat in its own console

The library (server/custom-skins) stays the single source of truth; skins/ is regenerated from it.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent
SERVER = HERE / 'server'
LIBRARY = SERVER / 'custom-skins'
KEY_PATTERN = re.compile(r'Skin_Custom_[A-Za-z0-9_]{1,80}$')


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def library():
    return _module(SERVER / 'custom-skins1315.py', 'z1br_custom_skins')


def catalog():
    return _module(HERE / 'skin_catalog.py', 'z1br_skin_catalog')


def client_root():
    return catalog().client_root()


# ------------------------------------------------------------------ the hub build
def hub_build_dir():
    return catalog().data_root() / 'build' / 'skins'


def _source_actor(actor):
    """The stock actor a hub build copied privately (Skin_<id>_Hub_<source>_<hash>_<Actor>)."""
    match = re.match(r'Skin_[0-9a-f]+_Hub_[A-Za-z0-9]+_[0-9a-f]+_(.+)$', actor or '')
    return match.group(1) if match else actor or ''


def build_entries():
    """The last hub build's skins, each with whether it can go in game and why not."""
    try:
        manifest = json.loads((hub_build_dir() / 'server_items.json').read_text(encoding='utf-8'))
        built_at = (hub_build_dir() / 'server_items.json').stat().st_mtime
    except (OSError, ValueError):
        return [], None
    out = []
    for entry in manifest:
        name = (entry.get('name') or '').strip()
        key = entry.get('material_effect_name') or ''
        actor = entry.get('actor') or ''
        source = _source_actor(actor).lower()
        reason = None
        if ' on Weapons_' in name or ' on Weapon_' in name:
            reason = "Transfer test: another item's finish on this model."
        elif entry.get('asset_only') or not entry.get('base_item_id') or not entry.get('image_set_id'):
            reason = 'Asset-only transfer: there is no in-game item to attach it to.'
        elif not KEY_PATTERN.match(key):
            reason = 'Built without an animated effect, which the importer needs to name the skin. Add an effect in Skin Maker and rebuild.'
        elif re.match(r'weapons?_', source) and '_3p' not in source:
            reason = 'Built on the first-person model. Pick the third-person gun in Skin Maker (3D model) and rebuild.'
        elif actor.startswith('Skin_') and '_Hub_' in actor:
            reason = 'Uses a private model copy, which the importer cannot carry into the game yet.'
        out.append({'name': name, 'key': key if KEY_PATTERN.match(key) else None, 'baseItem': entry.get('base_item_id'),
                    'actor': actor, 'importable': reason is None, 'reason': reason,
                    'fixesItem': entry.get('fixes_item_id')})
    return out, built_at


# ------------------------------------------------------------------ state for the page
def pending():
    """True when the library changed after the client was last built."""
    try:
        built = (client_root() / 'PreviewAssets' / 'preview-model-manifest.json').stat().st_mtime
    except OSError:
        return True
    newest = max((p.stat().st_mtime for p in [LIBRARY / 'registry.json', *LIBRARY.glob('*/skin.json')] if p.exists()), default=0)
    return newest > built


def game_running():
    exe = str(client_root() / 'H1Z1.exe').lower()
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-Command',
                              "Get-CimInstance Win32_Process -Filter \"Name='H1Z1.exe'\" | ForEach-Object { $_.ExecutablePath }"],
                             capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(line.strip().lower() == exe for line in out.splitlines())


def state():
    cat_module = catalog()
    cat = cat_module.write(cat_module.catalogue())
    entries, built_at = build_entries()
    in_library = {s['key'] for s in cat['skins'] if s.get('key')}
    by_name = {e['name'].lower(): e for e in entries}
    by_key = {re.sub(r'_[0-9a-f]{12}$', '', e['key'] or '').lower(): e for e in entries if e['key']}
    for skin in cat['skins']:
        skin.pop('icon', None)
        if skin['status'] != 'Hub only':
            continue
        entry = by_name.get(skin['name'].lower()) or by_key.get('skin_custom_' + re.sub(r'[^A-Za-z0-9]', '', skin['name']).lower())
        if entry and entry['key'] in in_library:
            entry = None
        skin['buildName'] = entry['name'] if entry else None
        skin['importable'] = bool(entry and entry['importable'])
        if entry and entry['reason']:
            skin['reason'] = entry['reason']
        elif not entry:
            skin['reason'] = 'Not in the last hub build. Press "Update hub build", then add it.'
            skin['importable'] = False
    return {**cat, 'hubBuildAt': built_at, 'pending': pending(), 'job': JOB.status(),
            'clientReady': (client_root() / '.z1br-local-copy').is_file()}


# ------------------------------------------------------------------ library changes
def add_from_build(names, fixes=None):
    """Import finished skins of the last hub build. `fixes`: repaint that existing item instead."""
    entries = {e['name'].lower(): e for e in build_entries()[0]}
    chosen = []
    for name in names:
        entry = entries.get(str(name).strip().lower())
        if not entry:
            raise ValueError(f'"{name}" is not in the last hub build; press "Update hub build" first.')
        if not entry['importable']:
            raise ValueError(f'"{name}" cannot go in game: {entry["reason"]}')
        chosen.append(entry['name'])
    lib = library()
    keys = lib.import_build(hub_build_dir(), chosen)
    if fixes:
        if len(keys) != 1:
            raise ValueError('Add one skin at a time when it fixes an existing skin.')
        lib.set_fix(keys[0], int(fixes))
    return keys


def set_fix(key, item):
    return library().set_fix(key, int(item))


def unfix(key):
    return library().set_fix(key, 0)


def set_display(key, name=None, description=None, rarity=None):
    return library().set_display(key, name or None, description or None, rarity)


def remove(key):
    """Take a skin out of the game. Its files move to custom-skins/_retired and its ids stay
    reserved, so a later skin never inherits them (saved outfits would show the wrong skin)."""
    lib = library()
    registry = lib.load_registry()
    if key not in registry['skins']:
        raise ValueError('Unknown skin: ' + key)
    if key == lib.MAGNUM_KEY:
        raise ValueError('The recovered Lightning Magnum is kept; it cannot be removed here.')
    ids = registry['skins'].pop(key)
    retired = registry.setdefault('retired', {})
    stamp = time.strftime('%Y-%m-%dT%H:%M:%S')
    # A key can be retired twice (re-added later with fresh ids): keep every id set reserved.
    slot = key if key not in retired else f'{key}@{stamp}'
    retired[slot] = dict(ids, retiredAt=stamp)
    folder = LIBRARY / key
    if folder.exists():
        target = LIBRARY / '_retired' / key
        target.parent.mkdir(exist_ok=True)
        if target.exists():
            target = target.with_name(f'{key}-{int(time.time())}')
        folder.replace(target)
    lib.save_registry(registry)
    return key


# ------------------------------------------------------------------ what a skin can fix
def fix_targets(item):
    """Existing in-game skins in the same customise category as `item` (a prototype or a skin)."""
    root = client_root() / 'PreviewAssets' / 'data_x64_0.pack2'
    if not root.is_file():
        raise ValueError('Build the client first (Apply to game).')
    pack = _module(SERVER / 'patch-preview-assets.py', 'z1br_patch_preview')
    rows = {r[0]: r for r in pack.index(root)[1]}
    read = lambda name: pack.table(pack.decode(pack.stored(root, rows[pack.name_hash(name)])))[2]
    inputs, mappings, conversions = read('AcctItemConversionInputItems.txt'), read('AcctItemConversionGroupMappings.txt'), read('AcctItemConversions.txt')
    item = int(item)
    groups = {int(r['CONVERSION_GROUP_ID']) for r in inputs if int(r['INPUT_ITEM_ID']) == item}
    if not groups:   # a skin: its conversion's category
        conv_ids = {int(c['ID']) for c in conversions if int(c['REWARD_ITEM_ID']) == item}
        groups = {int(m['INPUT_GROUP_ID']) for m in mappings if int(m['CONVERSION_ID']) in conv_ids}
    conv_ids = {int(m['CONVERSION_ID']) for m in mappings if int(m['INPUT_GROUP_ID']) in groups}
    ours = {v['reward'] for v in library().load_registry()['skins'].values()}
    # The plain gun is the category itself, not a skin: "fixing" it would restyle every default gun.
    # The category's first member is the gun itself (AR-15 10, Magnum 1718, AK-47 2229).
    members = [int(r['INPUT_ITEM_ID']) for r in inputs if int(r['CONVERSION_GROUP_ID']) in groups]
    names = catalog().Client(client_root())
    ours.add(item)
    plain = names.name(min(members)) if members else None
    fixed = {int(v['fixes']): k for k, v in library().load_registry()['skins'].items() if v.get('fixes')}
    out = {}
    for conversion in conversions:
        reward = int(conversion['REWARD_ITEM_ID'])
        if int(conversion['ID']) in conv_ids and reward not in ours and reward not in out:
            name = names.name(reward) or f'Item {reward}'
            if plain and name == plain:
                continue
            out[reward] = {'item': reward, 'name': name, 'fixedBy': fixed.get(reward)}
    return sorted(out.values(), key=lambda t: t['name'].lower())


# ------------------------------------------------------------------ .zip export / import
ZIP_FORMAT = 'z1br-new-skins'
CLIENT_NAME = 'Z1BR (new) - Steam H1Z1 client 1.0.326.439939 with the z1br_new server'
ZIP_README = """Z1BR skins export
=================

Made by the H1Z1 Dev Hub ("Z1BR skins" page). There is only one version: these skins are for
Z1BR (new), which runs on the Steam H1Z1 client (build 1.0.326.439939) with the z1br_new server.
They are not for the old 2017 KotK client, and they are not an overlay for plain Steam H1Z1.

What is inside
  manifest.json        every skin in this zip: name, status, category, what it fixes
  skins/               a readable view: <Created|Fixed>/<category>/<skin>/icon.png + info.json
  library/<key>/       the skin itself: skin.json, effects.xml, files/ (icons)
  library/_models/<key>/   the skin's own model and textures, when it has them

To put these skins in another Z1BR (new) install
  Dev Hub > Z1BR skins > Import .zip, then Apply to game.
  Skins already in that library are skipped; each imported skin gets its own ids there.
"""


def export_zip(keys=None):
    """A .zip of skins (default: every library skin) with everything needed to import them again."""
    import io
    import zipfile
    lib = library()
    registry = lib.load_registry()
    cat_module = catalog()
    cat = cat_module.write(cat_module.catalogue())
    chosen = [k for k in registry['skins'] if not keys or k in keys]
    if keys and len(chosen) != len(set(keys)):
        raise ValueError('Unknown skin: ' + ', '.join(sorted(set(keys) - set(chosen))))
    if not chosen:
        raise ValueError('There are no skins to export.')
    by_key = {s['key']: s for s in cat['skins'] if s.get('key')}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('README.txt', ZIP_README)
        entries = []
        for key in chosen:
            ids = registry['skins'][key]
            info = {k: v for k, v in by_key.get(key, {}).items() if k != 'icon'}
            carry = {k: ids[k] for k in ('display', 'fixes', 'model', 'regionColours') if k in ids}
            entries.append({'key': key, 'name': info.get('name', key), 'status': info.get('status'),
                            'category': info.get('category'), 'fixes': info.get('fixes'),
                            'fixesName': info.get('fixesName'), 'registry': carry})
            for folder, prefix in ((LIBRARY / key, f'library/{key}'), (LIBRARY / '_models' / key, f'library/_models/{key}')):
                if folder.is_dir():
                    for path in sorted(folder.rglob('*')):
                        if path.is_file():
                            archive.write(path, f'{prefix}/{path.relative_to(folder).as_posix()}')
            view = HERE / (info.get('folder') or '')
            if info.get('folder') and view.is_dir():
                for path in sorted(view.iterdir()):
                    archive.write(path, f"{info['folder']}/{path.name}")
        archive.writestr('manifest.json', json.dumps({'format': ZIP_FORMAT, 'version': 1, 'client': CLIENT_NAME,
                                                      'exported': time.strftime('%Y-%m-%dT%H:%M:%S'), 'skins': entries}, indent=1))
    return buffer.getvalue()


# Category -> (menu prototype item, stock actor that files the skin under it, stock actor whose
# colour group a painted-texture skin starts from). The old actors this build uses for each gun.
EXPORT_CATEGORIES = {
    'AK-47': (2229, 'Weapons_AK47_3P.adr', 'Weapons_AK47_3P.adr'),
    # Item 10 (the plain AR-15) sits in three menu groups, so the category is anchored on an
    # AR-15 skin in exactly one: Vertigo AR-15 (4110), as GIRL AR is. 2230 would be the Ranch Rifle.
    'AR-15': (4110, 'Weapons_M16A4_3P.adr', 'Weapons_AR15_3P.adr'),
    'Shotgun': (1374, 'Weapons_PumpShotgun01_3P.adr', 'Weapons_RiotShotgun_3P.adr'),
    'Magnum': (1718, 'Weapons_Pistol_44Magnum01_3P.adr', 'Weapons_Magnum_3P.adr'),
    'Sniper Rifle': (1373, 'Weapon_M24_3P.adr', 'Weapons_M40Sniper_3P.adr'),
}
RARITY_TIERS = {'common': 5, 'uncommon': 6, 'rare': 7, 'ultra': 8}


def install_skin_maker_export(folder, fixes=None):
    """Install a Skin Maker export (a folder holding skin-maker/) that brings its own model.

    The skin keeps the hub's private model copy - third person, first person, on ground and its
    textures - under custom-skins/_models/<key>, exactly like the Patriotic forks. Its look is the
    colour set the hub made for it (e.g. Toxic's Electro tiling tint) or, for a painted texture,
    that texture with every tint layer off. Returns the library key."""
    folder = Path(folder)
    maker = folder / 'skin-maker'
    entry = json.loads((maker / 'build-entry.json').read_text(encoding='utf-8'))
    # "Fix skin" ticked in Skin Maker: repaint that existing skin instead of adding a new one.
    if fixes is None and entry.get('fixes_item_id'):
        fixes = int(entry['fixes_item_id'])
    # Exports keep the loose .pack2 files in pack2/ (older ones in skin-maker/files/).
    files_dir = folder / 'pack2' if (folder / 'pack2').is_dir() else maker / 'files'
    name = (entry.get('name') or folder.name).strip()
    appearance = entry.get('appearance') or {}
    files = {p.name: p for p in files_dir.iterdir() if p.is_file() and p.name not in PACK_TABLES + (EFFECT_TABLE,)}

    # The gun in hand is the third-person actor, whatever the draft pointed at.
    actor = entry.get('actor') or ''
    if not actor.lower().endswith('_3p.adr'):
        third = next((n for n in files if n.lower() == actor.lower()[:-4] + '_3p.adr'), None)
        if not third:
            raise ValueError(f'{name}: the export has no third-person model ({actor[:-4]}_3P.adr).')
        actor = third
    if actor not in files:
        raise ValueError(f'{name}: the export is missing its model {actor}.')
    prefix = re.match(r'(Skin_[0-9a-f]+_)', actor)
    if not prefix:
        raise ValueError(f'{name}: the model is not a Skin Maker private copy; use Export on a saved skin.')
    category = catalog().guess_category(_source_actor(actor))
    if category not in EXPORT_CATEGORIES:
        raise ValueError(f'{name}: could not tell which gun this is ({_source_actor(actor)}).')
    prototype, category_actor, donor = EXPORT_CATEGORIES[category]

    # Model files: everything but icons and the animation mask (no animated effect is installed).
    # The hub's shared Finish_WhiteMask.dds is a plain white paint mask; each gun points at its own
    # private white copy instead, so two installed guns never share (and collide on) one file.
    private_white = next((n for n in files if n.startswith(prefix.group(1)) and n.lower().endswith('_white.dds')), None)
    model_files = {}
    for file_name, path in files.items():
        if file_name.startswith('Icon_') or re.match(r'Finish_.*_Animation\.dds$', file_name) or file_name == 'Finish_WhiteMask.dds':
            continue
        data = path.read_bytes()
        if file_name.lower().endswith('.adr') and b'Finish_WhiteMask.dds' in data:
            if not private_white:
                raise ValueError(f'{name}: no private white texture to stand in for Finish_WhiteMask.dds.')
            data = data.replace(b'Finish_WhiteMask.dds', private_white.encode())
        model_files[file_name] = data

    # Look.
    if appearance.get('groups'):
        parameters = appearance['groups'][0]['parameters']
    elif appearance.get('parameters'):
        parameters = appearance['parameters']
    else:
        parameters = None
    model = {'actor': actor, 'files': sorted(model_files), 'forkedFrom': donor,
             'geometrySource': 'Dev Hub Skin Maker export', 'inGameValidated': False,
             'sourceActor': _source_actor(actor)}
    if parameters and appearance.get('method') != 'custom-color-texture':
        model['shaderParameters'] = parameters
    else:
        model['materialPolicy'] = 'baked-diffuse'

    # Icon: the in-game icon, not the kill-feed strip.
    icons = [n for n in files if n.startswith('Icon_') and 'killfeed' not in n.lower() and not n.endswith('_source.dds')]
    if not icons:
        raise ValueError(f'{name}: the export has no icon.')
    icon = sorted(icons, key=lambda n: (not n.endswith('_0.dds'), n))[0]

    key = entry.get('material_effect_name') or ''
    if not KEY_PATTERN.match(key):
        key = 'Skin_Custom_' + re.sub(r'[^A-Za-z0-9]', '', name)[:60] + '_' + prefix.group(1)[5:-1]
    lib = library()
    registry = lib.load_registry()
    ids = lib.allocate(registry, key, 1)
    record = {'version': 1, 'key': key,
              'entry': {'name': name, 'base_item_id': prototype, 'actor': category_actor, 'image_set_id': 1,
                        'material_effect_id': 0, 'material_effect_name': key, 'region_effects': [], 'icon_files': [icon]},
              'images': [{'ID': '1', 'FILE_NAME': icon, 'CONTENT_ID': '0', '': ''}],
              'imageSet': {'ID': '1', 'DESCRIPTION': 'Custom.' + re.sub(r'[^A-Za-z0-9]', '', name), '': ''},
              'mappings': [{'IMAGE_SET_ID': '1', '*IMAGE_TYPE': str(t), 'IMAGE_ID': '1', '': ''} for t in (4, 5, 6, 7)],
              'fitMagnumEffect': False, 'effects': [],
              'provenance': {'skinMakerExport': str(folder), 'category': category}}
    target = LIBRARY / key
    (target / 'files').mkdir(parents=True, exist_ok=True)
    (target / 'files' / icon).write_bytes(files[icon].read_bytes())
    (target / 'effects.xml').write_text("<?xml version='1.0' encoding='utf8'?>\n<ActorModelMaterialDefinitions />")
    (target / 'skin.json').write_text(json.dumps(record, indent=1))
    # Updated in place: OneDrive keeps synced folders open, so deleting and recreating the folder
    # is refused; stale files are removed one by one and read-only flags cleared before writing.
    models = LIBRARY / '_models' / key
    models.mkdir(parents=True, exist_ok=True)
    for old in models.iterdir():
        if old.is_file() and old.name not in model_files:
            os.chmod(old, 0o600)
            old.unlink()
    for file_name, data in model_files.items():
        path = models / file_name
        if path.exists():
            os.chmod(path, 0o600)
        path.write_bytes(data)
    ids['model'] = model
    # A re-import refreshes the files; a name chosen on the Z1BR skins page stays.
    display = dict(ids.get('display') or {})
    display.setdefault('name', name)
    rarity = RARITY_TIERS.get(str(entry.get('rarity') or '').lower())
    if rarity is not None:
        display['rarity'] = rarity
    ids['display'] = display
    if fixes:
        ids['fixes'] = int(fixes)
    lib.save_registry(registry)
    return key


def import_zip(data):
    """Add the skins of an exported .zip to this library. Skins already here are skipped."""
    import io
    import zipfile
    if len(data) > 512 * 1024 * 1024:
        raise ValueError('That .zip is larger than 512 MB.')
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError('That file is not a .zip.')
    with archive:
        names = archive.namelist()
        if 'manifest.json' not in names:
            # A Skin Maker export that was not game-ready (skin-maker/ only): install its own model.
            entries = [n for n in names if n.endswith('skin-maker/build-entry.json')]
            if len(entries) != 1:
                raise ValueError('This .zip is neither a Z1BR skins export nor a Skin Maker export.')
            import shutil
            import tempfile
            root = entries[0][:-len('skin-maker/build-entry.json')]
            scratch = Path(tempfile.mkdtemp(prefix='z1br-install-'))
            try:
                for member in names:
                    if not member.startswith((root + 'skin-maker/', root + 'pack2/')) or member.endswith('/'):
                        continue
                    relative = member[len(root):]
                    if not re.fullmatch(r'(skin-maker/(files/)?|pack2/)[A-Za-z0-9_. ()-]+', relative):
                        raise ValueError('Unsafe file name in the .zip: ' + member)
                    destination = scratch / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
                return {'added': [install_skin_maker_export(scratch)], 'skipped': []}
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        manifest = json.loads(archive.read('manifest.json'))
        if manifest.get('format') != ZIP_FORMAT:
            raise ValueError('This .zip is not a Z1BR skins export.')
        lib = library()
        registry = lib.load_registry()
        added, skipped = [], []
        for entry in manifest.get('skins', []):
            key = entry.get('key', '')
            if not KEY_PATTERN.match(key):
                raise ValueError('Invalid skin key in the .zip: ' + str(key))
            if key in registry['skins']:
                skipped.append(key)
                continue
            record_name = f'library/{key}/skin.json'
            if record_name not in archive.namelist():
                raise ValueError(f'{key} is missing its skin.json')
            record = json.loads(archive.read(record_name))
            for member in archive.namelist():
                for prefix, target in ((f'library/{key}/', LIBRARY / key), (f'library/_models/{key}/', LIBRARY / '_models' / key)):
                    if not member.startswith(prefix) or member.endswith('/'):
                        continue
                    relative = member[len(prefix):]
                    if not re.fullmatch(r'(files/)?[A-Za-z0-9_. ()-]+', relative):
                        raise ValueError('Unsafe file name in the .zip: ' + member)
                    destination = target / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
            ids = lib.allocate(registry, key, max(1, len(record.get('effects', []))))
            ids.update(entry.get('registry') or {})
            added.append(key)
        lib.save_registry(registry)
    return {'added': added, 'skipped': skipped}


EXPORT_DIR = Path(os.environ.get('TEMP', HERE)) / 'z1br-skin-exports'
# Pack tables the Skin Maker build extends (game table + appended rows) and the effect list.
PACK_TABLES = ('ClientItemDefinitions.txt', 'Images.txt', 'ImageSets.txt', 'ImageSetMappings.txt', 'Models.txt')
EFFECT_TABLE = 'ActorModelMaterialDefinitions.xml'
_REFERENCE = re.compile(rb'[A-Za-z0-9_.\-]+\.(?:dds|dme|dma|adr|cdt|mrn|fxd|xml|png|gfx)', re.I)


def _game_tables(names):
    """The Steam H1Z1 client's own copies of pack tables, as text (what the build appended to)."""
    import steam_paths
    pack = _module(SERVER / 'patch-preview-assets.py', 'z1br_patch_preview')
    wanted = {pack.name_hash(n): n for n in names}
    out = {}
    for path in sorted(Path(steam_paths.find_assets()).glob('*.pack2')):
        for row in pack.index(path)[1]:
            if row[0] in wanted and wanted[row[0]] not in out:
                out[wanted[row[0]]] = pack.decode(pack.stored(path, row)).decode('utf-8')
    return out


def _skin_pack2(entry, root):
    """Every file of ONE skin's .pack2, loose: {name: bytes}, plus {table: this skin's rows}.

    The hub build packs all drafts together and appends every draft's rows to each game table. Here
    the tables get the game's rows plus only this skin's, and the files are found by following
    references from its build entry (model -> meshes -> textures, effect -> masks, image rows ->
    icons) rather than by name, so shared masks, layered paint and baked colour maps come along."""
    files_dir = root / 'files'
    built = {n: (files_dir / n).read_text(encoding='utf-8') for n in PACK_TABLES + (EFFECT_TABLE,) if (files_dir / n).is_file()}
    game = _game_tables(list(built))

    def appended(name):
        base, text = game.get(name, ''), built[name]
        head = base.rstrip('\r\n')
        extra = text[len(head):] if head and text.startswith(head) else text
        known = set(base.splitlines())
        return [line for line in extra.splitlines() if line.strip() and line not in known]

    def field(line, header, column):
        cells = line.split('^')
        return cells[header.index(column)] if column in header and header.index(column) < len(cells) else ''

    def header(name):
        return built[name].splitlines()[0].lstrip('#*').split('^')

    item = str(entry.get('item_id') or '')
    sets = {str(v) for v in (entry.get('image_set_id'), entry.get('hud_image_set_id')) if v}
    rows = {}
    if 'ClientItemDefinitions.txt' in built and item:
        rows['ClientItemDefinitions.txt'] = [l for l in appended('ClientItemDefinitions.txt') if l.split('^', 1)[0] == item]
    if 'ImageSets.txt' in built:
        rows['ImageSets.txt'] = [l for l in appended('ImageSets.txt') if l.split('^', 1)[0] in sets]
    if 'ImageSetMappings.txt' in built:
        h = header('ImageSetMappings.txt')
        rows['ImageSetMappings.txt'] = [l for l in appended('ImageSetMappings.txt') if field(l, h, 'IMAGE_SET_ID') in sets]
    # Only image rows that point at this skin's own icon files: two drafts can share a set id (an
    # older "Duplicate skin" copied the kill-feed one), and the other draft's rows must stay out.
    own_images = {f.lower() for f in (entry.get('icon_files') or [])} |                  {entry[k].lower() for k in ('killfeed_file', 'source_file', 'icon_file') if entry.get(k)}
    if 'Images.txt' in built:
        h_img = header('Images.txt')
        rows['Images.txt'] = [l for l in appended('Images.txt') if field(l, h_img, 'FILE_NAME').lower() in own_images]
    image_ids = {l.split('^', 1)[0] for l in rows.get('Images.txt', [])}
    if 'ImageSetMappings.txt' in rows:
        h_map = header('ImageSetMappings.txt')
        rows['ImageSetMappings.txt'] = list(dict.fromkeys(l for l in rows['ImageSetMappings.txt'] if field(l, h_map, 'IMAGE_ID') in image_ids))
    if 'ImageSets.txt' in rows:
        used_sets = {field(l, header('ImageSetMappings.txt'), 'IMAGE_SET_ID') for l in rows.get('ImageSetMappings.txt', [])}
        slug = re.sub(r'[^A-Za-z0-9]', '', entry.get('name') or '').lower()
        by_set = {}
        for line in rows['ImageSets.txt']:
            set_id = line.split('^', 1)[0]
            mine = slug and ('custom.' + slug + '^' in line.lower() or 'custom.' + slug + '.' in line.lower())
            if set_id in used_sets and (set_id not in by_set or mine):
                by_set[set_id] = line
        rows['ImageSets.txt'] = list(by_set.values())

    raw_ids = [entry.get('material_effect_id')] + [r.get('material_effect_id') for r in entry.get('region_effects') or []
                                                  if isinstance(r, dict)]
    effect_ids = {str(v) for v in raw_ids if isinstance(v, (int, str)) and str(v).isdigit()}
    effects = []
    if EFFECT_TABLE in built and effect_ids:
        effects = [m.group(0) for m in re.finditer(r'<EffectDefinition\b[^>]*?\bid="(\d+)"[^>]*>.*?</EffectDefinition>',
                                                   built[EFFECT_TABLE], re.S) if m.group(1) in effect_ids]

    # Follow references to a fixed point, starting from the entry, its rows and its effects.
    candidates = {p.name.lower(): p.name for p in files_dir.iterdir()
                  if p.is_file() and p.name not in built}
    seed = json.dumps(entry).encode() + '\n'.join(sum(rows.values(), []) + effects).encode()
    chosen, queue = set(), [seed]
    while queue:
        for token in _REFERENCE.findall(queue.pop()):
            name = candidates.get(token.decode('latin-1').lower())
            if name and name not in chosen:
                chosen.add(name)
                if name.lower().endswith(('.adr', '.dme', '.dma', '.cdt', '.xml', '.fxd')):
                    queue.append((files_dir / name).read_bytes())
    h = header('Models.txt') if 'Models.txt' in built else []
    if 'Models.txt' in built:
        lowered = {n.lower() for n in chosen}
        rows['Models.txt'] = [l for l in appended('Models.txt') if field(l, h, 'MODEL_FILE_NAME').lower() in lowered]

    out = {name: (files_dir / name).read_bytes() for name in sorted(chosen)}
    for name, own in rows.items():
        if own:   # a table the skin adds nothing to stays out, as in the hub's own build
            base = game.get(name, built[name].splitlines()[0] + '\r\n')
            nl = '\r\n' if '\r\n' in base else '\n'
            out[name] = (base.rstrip('\r\n') + nl + nl.join(own) + nl).encode('utf-8')
    if effects:
        base = game.get(EFFECT_TABLE, '')
        out[EFFECT_TABLE] = base.replace('</Definitions>', '\n'.join(effects) + '\n</Definitions>').encode('utf-8')
        rows[EFFECT_TABLE] = effects
    return out, {n: r for n, r in rows.items() if r}


def export_draft(name, hub_build, draft=None, full_build=None):
    """Skin Maker's Export: one .zip with every file of this skin's .pack2, loose.

      pack2/        each file exactly as named inside the .pack2: models, textures, masks, icon,
                    kill-feed icon, source picture, effect XML, and the game tables with only this
                    skin's rows added
      pack2-rows/   this skin's rows alone, to paste into other tables
      preview/      the icons as PNG
      skin-maker/   the draft and its build entry
      manifest.json + library/   game-ready skins only: Import .zip on the Z1BR skins page

    `full_build` is accepted for older callers and not used: no packed .pack2/.pack files."""
    import shutil
    import tempfile
    import zipfile

    def work(log):
        log(f'Building "{name}"...')
        _hub_build(hub_build, 0.02, 0.8)
        root = hub_build_dir()
        manifest = json.loads((root / 'server_items.json').read_text(encoding='utf-8'))
        entry = next((e for e in manifest if (e.get('name') or '').strip().lower() == name.strip().lower()), None)
        if entry is None:
            raise RuntimeError(f'"{name}" was not in the build. Save it first.')
        status = next((e for e in build_entries()[0] if e['name'].lower() == name.strip().lower()), {})
        log('Collecting every file of its .pack2...')
        JOB.step(0.84, 'Collecting its files')
        files, rows = _skin_pack2(entry, root)
        JOB.step(0.9, 'Writing the .zip')
        EXPORT_DIR.mkdir(exist_ok=True)
        safe_name = re.sub(r'[^A-Za-z0-9 _()-]+', '', name).strip() or 'skin'
        target = EXPORT_DIR / f'{safe_name}.zip'
        partial = EXPORT_DIR / f'{safe_name}.zip.partial'
        ready = bool(status.get('importable'))
        previews = []
        with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for file_name, data in files.items():
                archive.writestr(f'pack2/{file_name}', data)
            for table, own in rows.items():
                archive.writestr(f'pack2-rows/{table}', '\r\n'.join(own) + '\r\n')
            try:
                from asset_studio.textures import dds_png
                labels = [(f, 'icon') for f in entry.get('icon_files') or []] + \
                         [(entry.get(k), k.split('_')[0]) for k in ('killfeed_file', 'source_file', 'icon_file') if entry.get(k)]
                for file_name, label in labels:
                    if file_name in files:
                        icons = sum(1 for _, l in labels if l == 'icon')
                        png = f'preview/{label}{"" if label != "icon" or icons == 1 else "-" + file_name[:-4]}.png'
                        archive.writestr(png, dds_png(files[file_name]))
                        previews.append(png)
            except Exception as error:   # a preview that will not decode must not stop the export
                log(f'(Previews skipped: {error})')
            if ready:   # the Z1BR skins format, made in a scratch library so the real one is untouched
                scratch = Path(tempfile.mkdtemp(prefix='z1br-export-'))
                try:
                    lib = library()
                    lib.LIBRARY = scratch
                    key = lib.import_build(root, [entry['name']])[0]
                    ids = lib.load_registry()['skins'][key]
                    for path in sorted((scratch / key).rglob('*')):
                        if path.is_file():
                            archive.write(path, f'library/{key}/{path.relative_to(scratch / key).as_posix()}')
                    carry = {'fixes': ids['fixes']} if ids.get('fixes') else {}
                    archive.writestr('manifest.json', json.dumps({'format': ZIP_FORMAT, 'version': 1, 'client': CLIENT_NAME,
                        'exported': time.strftime('%Y-%m-%dT%H:%M:%S'),
                        'skins': [{'key': key, 'name': entry['name'], 'registry': carry}]}, indent=1))
                finally:
                    shutil.rmtree(scratch, ignore_errors=True)
            archive.writestr('skin-maker/build-entry.json', json.dumps(entry, indent=1))
            if draft is not None:
                archive.writestr('skin-maker/draft.json', json.dumps(draft))
            kinds = {}
            for file_name in files:
                kind = ('table' if file_name in PACK_TABLES or file_name == EFFECT_TABLE else
                        'icon' if file_name.startswith('Icon_') else file_name.rsplit('.', 1)[-1].lower())
                kinds[kind] = kinds.get(kind, 0) + 1
            summary = ', '.join(f'{n} {k}' for k, n in sorted(kinds.items()))
            archive.writestr('README.txt', '\n'.join([
                name, '=' * len(name), '',
                f'Exported from the H1Z1 Dev Hub Skin Maker on {time.strftime("%Y-%m-%d %H:%M")}.', '',
                f'pack2/        all {len(files)} files of this skin\'s .pack2, loose, named exactly as in the pack',
                f'              ({summary}).',
                '              The tables are the game\'s own tables with only this skin\'s rows added -',
                '              pack these files as they are to get this skin\'s .pack2.',
                'pack2-rows/   just this skin\'s rows of each table, to paste into other tables',
                'preview/      ' + (', '.join(p.split('/')[-1] for p in previews) or 'no icon previews'),
                'skin-maker/   draft.json (the skin as saved in Skin Maker) and build-entry.json',
                ('manifest.json + library/   Z1BR (new): on the Dev Hub "Z1BR skins" page press Import .zip'
                 if ready else f'Z1BR (new): Import .zip on the "Z1BR skins" page installs it with its own model. '
                               f'({status.get("reason") or ""})'), '']))
        for old in EXPORT_DIR.glob('*.zip'):
            if old.stat().st_mtime < time.time() - 86400:
                old.unlink(missing_ok=True)
        os.replace(partial, target)
        log(f'Exported {len(files)} .pack2 files ({summary}).')
        return {'download': target.name}
    JOB.start(f'Export "{name}"', work)


def export_file(file_name):
    """A finished export from EXPORT_DIR (the name only; nothing outside it is served)."""
    target = (EXPORT_DIR / Path(file_name).name)
    if target.suffix != '.zip' or not target.is_file():
        raise ValueError('That export is no longer available; export again.')
    return target


def send_from_skin_maker(name, hub_build, fixes=None):
    """Skin Maker's "Send to Z1BR skins": build the drafts, then add this one to the library."""
    def work(log):
        log(f'Building your Skin Maker drafts so "{name}" is up to date...')
        _hub_build(hub_build, 0.02, 0.8)
        JOB.step(0.84, f'Adding "{name}" to the Z1BR skins')
        entry = next((e for e in build_entries()[0] if e['name'].lower() == name.strip().lower()), None)
        if not entry:
            raise RuntimeError(f'"{name}" was not in the build. Save it in Skin Maker first.')
        if not entry['importable']:
            # A skin on its own model copy (painted, transferred, a "Fix a game skin" repaint) goes
            # in through install_skin_maker_export - the same path Import .zip takes for an export -
            # instead of being refused. Other reasons (asset-only, transfer test) still stop here.
            if 'private model copy' not in (entry['reason'] or '') and 'first-person model' not in (entry['reason'] or ''):
                raise RuntimeError(f'"{name}" cannot go in game yet: {entry["reason"]}')
            import shutil
            import tempfile
            root = hub_build_dir()
            manifest = json.loads((root / 'server_items.json').read_text(encoding='utf-8'))
            built = next(e for e in manifest if (e.get('name') or '').strip().lower() == name.strip().lower())
            scratch = Path(tempfile.mkdtemp(prefix='z1br-send-'))
            try:
                (scratch / 'skin-maker').mkdir()
                (scratch / 'skin-maker' / 'build-entry.json').write_text(json.dumps(built), encoding='utf-8')
                (scratch / 'pack2').mkdir()
                for file_name, data in _skin_pack2(built, root)[0].items():
                    (scratch / 'pack2' / file_name).write_bytes(data)
                JOB.step(0.9, 'Installing its model into the skin library')
                key = install_skin_maker_export(scratch, fixes)
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
            log(f'Added "{name}" with its own model ({key})' + (f' as a fix of item {fixes}' if fixes else '') + '.')
            log('Press "Apply to game" to put it in the game.')
            return {'key': key}
        registry = library().load_registry()['skins']
        if entry['key'] in registry:
            log(f'"{name}" is already in the library; its files were refreshed from this build.')
            library().import_build(hub_build_dir(), [entry['name']])
        else:
            keys = add_from_build([entry['name']], fixes)
            log(f'Added "{name}" ({keys[0]}){" as a fix of item " + str(fixes) if fixes else ""}.')
        log('Press "Apply to game" to put it in the game.')
    JOB.start(f'Send "{name}"', work)


# ------------------------------------------------------------------ background jobs
class Job:
    """One long task at a time (client rebuild or hub build), with its log for the page, and how
    far along it is (progress 0..1 plus the current stage) for the page's progress bar."""

    def __init__(self):
        self.lock = threading.Lock()
        self.kind, self.state, self.lines, self.started, self.ended, self.result = None, 'idle', [], None, None, None
        self.progress, self.stage = 0.0, ''

    def status(self):
        with self.lock:
            return {'kind': self.kind, 'state': self.state, 'log': self.lines[-60:],
                    'started': self.started, 'ended': self.ended, 'result': self.result,
                    'progress': round(self.progress, 3), 'stage': self.stage,
                    'elapsed': round((self.ended or time.time()) - self.started, 1) if self.started else 0}

    def step(self, fraction, stage=None):
        """Move the bar: never backwards while a job runs."""
        with self.lock:
            self.progress = max(self.progress, min(1.0, float(fraction)))
            if stage:
                self.stage = stage

    def _log(self, line):
        with self.lock:
            self.lines.append(line.rstrip()[:400])

    def start(self, kind, work):
        with self.lock:
            if self.state == 'running':
                raise ValueError(f'Already busy: {self.kind}. Wait for it to finish.')
            self.kind, self.state, self.lines, self.started, self.ended, self.result = kind, 'running', [], time.time(), None, None
            self.progress, self.stage = 0.0, 'Starting'
        threading.Thread(target=self._run, args=(work,), daemon=True).start()

    def _run(self, work):
        result = None
        try:
            result = work(self._log)
            outcome = 'done'
        except Exception as error:   # the page shows it; nothing else should die with it
            self._log(f'Failed: {error}')
            outcome = 'failed'
        with self.lock:
            self.state, self.ended, self.result = outcome, time.time(), result
            if outcome == 'done':
                self.progress, self.stage = 1.0, 'Done'
            else:
                self.stage = 'Failed'


JOB = Job()


def _hub_build(hub_build, low, high):
    """Run the hub's draft build, its per-draft progress mapped onto low..high of the job's bar.
    A hub_build without a `progress` parameter (tests, older callers) still runs, just silently."""
    import inspect
    def progress(fraction, stage):
        JOB.step(low + (high - low) * fraction, stage)
    try:
        takes = 'progress' in inspect.signature(hub_build).parameters
    except (TypeError, ValueError):
        takes = False
    JOB.step(low, 'Building your Skin Maker drafts')
    return hub_build(progress=progress) if takes else hub_build()


def _apply_timing():
    return catalog().data_root() / 'build' / 'z1br-apply-seconds.txt'


def _apply(log):
    JOB.step(0.02, 'Checking the game is closed')
    if game_running():
        raise RuntimeError('Close the Z1BR (new) game first; its files are in use.')
    log('Rebuilding the client with every library skin (about a minute)...')
    # setup_client prints only a few lines, so between them the bar moves on the time the last
    # rebuild took - and says so when this one runs longer.
    try:
        expected = max(20.0, float(_apply_timing().read_text()))
    except (OSError, ValueError):
        expected = 75.0
    started = time.time()
    JOB.step(0.06, 'Starting the client rebuild')
    process = subprocess.Popen([sys.executable, '-u', str(HERE / 'setup_client.py'), '--skins-only'], cwd=HUB,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    stop = threading.Event()

    def tick():
        while not stop.wait(1):
            spent = time.time() - started
            left = expected - spent
            JOB.step(0.08 + 0.78 * min(0.97, spent / expected),
                     f'Rebuilding the client packs (about {int(left)} s left)' if left > 1 else
                     'Rebuilding the client packs (taking longer than last time)')
    threading.Thread(target=tick, daemon=True).start()
    try:
        for line in process.stdout:
            # The build prints one very long JSON summary; the page only needs a readable tail.
            log(line if len(line) < 300 else line[:200] + ' ...')
            if line.startswith('{"source"'):
                JOB.step(0.88, 'Writing the skin catalogue')
            elif line.startswith('{"written"'):
                JOB.step(0.95, 'Finishing')
        code = process.wait()
    finally:
        stop.set()
    if code:
        raise RuntimeError('The rebuild stopped with an error (see above). The game still has the previous skins.')
    try:
        _apply_timing().write_text(str(round(time.time() - started, 1)))
    except OSError:
        pass
    log('Done. Your skins are in the game next time you press Play.')


def start_job(kind, hub_build=None):
    if kind == 'apply':
        JOB.start('Apply to game', _apply)
    elif kind == 'hub-build':
        if hub_build is None:
            raise ValueError('Hub build is not available here')

        def work(log):
            log('Building every Skin Maker draft (nothing is installed)...')
            result = _hub_build(hub_build, 0.02, 0.98)
            log(f"Built {len(result['skins'])} drafts into {result['build_dir']}.")
        JOB.start('Update hub build', work)
    else:
        raise ValueError('Unknown job: ' + kind)


def play():
    if game_running():
        raise ValueError('The game is already running.')
    if JOB.status()['state'] == 'running':
        raise ValueError('Wait for the current job to finish first.')
    bat = HUB / 'Start-Z1BR-New.bat'
    subprocess.Popen(['cmd', '/c', 'start', 'Z1BR (new)', str(bat)], cwd=HUB,
                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return True
