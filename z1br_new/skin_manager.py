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
import io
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


# ------------------------------------------------------------------ game files an export need not carry
# A skin's private model copy (Skin_<id>_Hub_<source>_<hash>_<file>) holds many textures that are
# byte copies of the Steam game's own (normal and specular maps, detail cube, grey/white/black):
# 138 of the library's 385 MB. Every Z1BR (new) install has that game, so an export lists them
# instead ({name: {'from': game file, 'sha1': ...}}) and the import copies them back out of the
# local game - checked against the hash, so a different game build is refused, never guessed at.
EXPORT_LIMIT = 100 * 1024 * 1024
PRIVATE_NAME = re.compile(r'^Skin_[0-9a-f]{12}_Hub_[A-Za-z0-9]+_[0-9a-f]{8}_')
SAFE_NAME = re.compile(r'[A-Za-z0-9_. ()-]+$')
_STEAM = {}


def _steam_file(name):
    """A file of the Steam H1Z1 game, by name (None when the game has none)."""
    if 'index' not in _STEAM:
        import steam_paths
        pack = _module(SERVER / 'patch-preview-assets.py', 'z1br_patch_preview')
        index = {}
        for path in sorted(Path(steam_paths.find_assets()).glob('*.pack2')):
            for row in pack.index(path)[1]:
                index.setdefault(row[0], (path, row))
        _STEAM.update(index=index, pack=pack)
    pack = _STEAM['pack']
    hit = _STEAM['index'].get(pack.name_hash(name))
    return pack.decode(pack.stored(*hit)) if hit else None


def _game_copy(name, data):
    """{'from', 'sha1'} when `data` is a byte copy of the game file this name was made from."""
    import hashlib
    original = PRIVATE_NAME.sub('', name)
    stock = _steam_file(original)
    if stock is None or stock != data:
        return None
    return {'from': original, 'sha1': hashlib.sha1(data).hexdigest()}


def _restore_game_copies(listing, target):
    """Write each listed file into `target` from the local Steam game, checking its hash."""
    import hashlib
    missing = []
    for name, info in (listing or {}).items():
        if not SAFE_NAME.match(name) or not SAFE_NAME.match(str(info.get('from', ''))):
            raise ValueError('Unsafe file name in the .zip: ' + name)
        data = _steam_file(info['from'])
        if data is None or hashlib.sha1(data).hexdigest() != info.get('sha1'):
            missing.append(info['from'])
            continue
        target.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes(data)
    if missing:
        raise ValueError('This .zip leaves out files that are copies of the Steam H1Z1 game, and this PC\'s game '
                         'does not have the same ones: ' + ', '.join(sorted(missing)[:6]) +
                         ('...' if len(missing) > 6 else '') + '. Is the Steam H1Z1 client (1.0.326.439939) installed?')


def _check_size(data, what):
    if len(data) > EXPORT_LIMIT:
        raise ValueError(f'{what} would be {len(data) / 2**20:.0f} MB, over the {EXPORT_LIMIT // 2**20} MB limit. '
                         'Export fewer skins at a time.')
    return data


# ------------------------------------------------------------------ the hub build
def hub_build_dir():
    return catalog().data_root() / 'build' / 'skins'


def _source_actor(actor):
    """The stock actor a hub build copied privately (Skin_<id>_Hub_<source>_<hash>_<Actor>)."""
    match = re.match(r'Skin_[0-9a-f]+_Hub_[A-Za-z0-9]+_[0-9a-f]+_(.+)$', actor or '')
    return match.group(1) if match else actor or ''


def entry_key(entry):
    """The library key a build entry imports under: its effect name, or one made from its name.

    Must match custom-skins1315.import_build and install_skin_maker_export, so a re-import
    refreshes the same skin instead of adding a second one."""
    key = entry.get('material_effect_name') or ''
    if KEY_PATTERN.match(key):
        return key
    slug = re.sub(r'[^A-Za-z0-9]', '', (entry.get('name') or '').strip())[:60] or 'Skin'
    private = re.match(r'Skin_([0-9a-f]+)_', entry.get('actor') or '')
    if private:
        return f'Skin_Custom_{slug}_{private.group(1)}'
    import hashlib
    return f"Skin_Custom_{slug}_{hashlib.sha1((entry.get('name') or '').strip().encode()).hexdigest()[:12]}"


def _install_with_model(built, fixes=None):
    """A build entry on its own model copy -> the library, via install_skin_maker_export."""
    import shutil
    import tempfile
    root = hub_build_dir()
    scratch = Path(tempfile.mkdtemp(prefix='z1br-send-'))
    try:
        (scratch / 'skin-maker').mkdir()
        (scratch / 'skin-maker' / 'build-entry.json').write_text(json.dumps(built), encoding='utf-8')
        (scratch / 'pack2').mkdir()
        for file_name, data in _skin_pack2(built, root)[0].items():
            (scratch / 'pack2' / file_name).write_bytes(data)
        return install_skin_maker_export(scratch, fixes)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _built_entry(name):
    manifest = json.loads((hub_build_dir() / 'server_items.json').read_text(encoding='utf-8'))
    return next((e for e in manifest if (e.get('name') or '').strip().lower() == name.strip().lower()), None)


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
        # A skin on its own model copy (painted, transferred, first-person) goes in with that model
        # through install_skin_maker_export; everything else through the library importer. An
        # animated effect is optional either way - without one the key comes from the name.
        via = 'model' if actor.startswith('Skin_') and '_Hub_' in actor else 'library'
        if reason is None and (entry.get('asset_only') or not entry.get('base_item_id') or not entry.get('image_set_id')):
            # No base item is fine for anything on its own model copy: the installer takes the
            # customise-menu slot from the model (menu_category) and that slot's stock icon when the
            # draft has none.
            if via != 'model':
                reason = 'Asset-only transfer: there is no in-game item to attach it to.'
            else:
                try:
                    menu_category(source, _source_item(entry))
                except (ValueError, OSError) as error:
                    reason = f'Asset-only transfer: {error}. Pick "Equip as" in Skin Maker, then press "Update from Skin Maker".'
        out.append({'name': name, 'key': entry_key(entry), 'baseItem': entry.get('base_item_id'),
                    'actor': actor, 'importable': reason is None, 'reason': reason, 'via': via,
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
    names = None
    for skin in cat['skins']:
        skin.pop('icon', None)
        for field, item_field in (('prototypeName', 'prototype'), ('fixesName', 'fixes')):
            if skin.get(field) and skin.get(item_field):
                names = names or cat_module.Client(client_root())
                model = (names.items.get(int(skin[item_field])) or {}).get('MODEL_NAME') or ''
                skin[field] = classic_label(skin[field], model)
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
            skin['reason'] = 'Not in the last hub build. Press "Update from Skin Maker" (top of this page), then add it.'
            skin['importable'] = False
    return {**cat, 'hubBuildAt': built_at, 'pending': pending(), 'job': JOB.status(),
            'clientReady': (client_root() / '.z1br-local-copy').is_file()}


# ------------------------------------------------------------------ library changes
def add_from_build(names, fixes=None):
    """Import finished skins of the last hub build. `fixes`: repaint that existing item instead."""
    entries = {e['name'].lower(): e for e in build_entries()[0]}
    chosen, with_model = [], []
    for name in names:
        entry = entries.get(str(name).strip().lower())
        if not entry:
            raise ValueError(f'"{name}" is not in the last hub build; press "Update from Skin Maker" (top of the Z1BR skins page) first.')
        if not entry['importable']:
            raise ValueError(f'"{name}" cannot go in game: {entry["reason"]}')
        (with_model if entry['via'] == 'model' else chosen).append(entry['name'])
    if fixes and len(chosen) + len(with_model) != 1:
        raise ValueError('Add one skin at a time when it fixes an existing skin.')
    lib = library()
    keys = lib.import_build(hub_build_dir(), chosen) if chosen else []
    if fixes and keys:
        lib.set_fix(keys[0], int(fixes))
    keys += [_install_with_model(_built_entry(name), fixes) for name in with_model]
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
def classic_label(name, model=''):
    """A game name as the page shows it: every shotgun is drawn as the classic pump shotgun (2016),
    but the item names still say "Riot Shotgun" (the 2018 gun). Display only; in-game text is not
    changed here."""
    if name and 'pumpshotgun01' in str(model).lower():
        return name.replace('Riot Shotgun', 'Pump Shotgun')
    return name


# The classic (2016) model each gun is drawn on, in words, for the default-gun entry.
CLASSIC_NAMES = {'weapons_pumpshotgun01_3p.adr': 'pump shotgun', 'weapons_m16a4_3p.adr': 'M16A4 AR-15',
                 'weapons_ak47legacy_3p.adr': 'classic AK-47', 'weapons_pistol_44magnum01_3p.adr': '.44 Magnum',
                 'weapons_m9auto_3p.adr': 'M9', 'weapon_m24_3p.adr': 'M24 sniper rifle'}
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
    # The category's first member is the gun itself (AR-15 10, Magnum 1718, Riot Shotgun 1374). It is
    # offered too - fixing it restyles every unskinned gun of that kind - labelled with the classic
    # model it is drawn on, because the game still calls the pump shotgun "Riot Shotgun".
    members = [int(r['INPUT_ITEM_ID']) for r in inputs if int(r['CONVERSION_GROUP_ID']) in groups]
    names = catalog().Client(client_root())
    plain_item = min(members) if members else None
    plain = names.name(plain_item) if plain_item else None
    fixed = {int(v['fixes']): k for k, v in library().load_registry()['skins'].items() if v.get('fixes')}
    out = {}
    for conversion in conversions:
        reward = int(conversion['REWARD_ITEM_ID'])
        if int(conversion['ID']) in conv_ids and reward not in ours and reward not in out:
            name = names.name(reward) or f'Item {reward}'
            model = (names.items.get(reward) or {}).get('MODEL_NAME') or ''
            default = reward == plain_item or (plain and name == plain and reward in members)
            if default:
                model = CLASSIC_NAMES.get(str((names.items.get(reward) or {}).get('MODEL_NAME') or '').lower())
                name = f"Default {model or name} (every unskinned {model or name})"
            elif plain and name == plain:
                continue   # another row of the plain gun that is not a menu entry of its own
            else:
                name = classic_label(name, model)
            out[reward] = {'item': reward, 'name': name, 'fixedBy': fixed.get(reward), 'default': bool(default)}
    return sorted(out.values(), key=lambda t: (not t['default'], t['name'].lower()))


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
  library/<key>/       the skin itself: skin.json, effects.xml, files/ (icons)
  library/_models/<key>/   the skin's own model and textures, when it has them

Files that are byte copies of the Steam H1Z1 game's own (normal and specular maps and the like) are
not in the zip: the import copies them out of your game, checked by hash. A file several skins share
is stored once. That keeps the zip under 100 MB.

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
    import hashlib
    buffer = io.BytesIO()
    stored = {}        # sha1 -> the zip path already holding those bytes
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr('README.txt', ZIP_README)
        entries = []
        for key in chosen:
            ids = registry['skins'][key]
            info = {k: v for k, v in by_key.get(key, {}).items() if k != 'icon'}
            carry = {k: ids[k] for k in ('display', 'fixes', 'model', 'regionColours') if k in ids}
            entry = {'key': key, 'name': info.get('name', key), 'status': info.get('status'),
                     'category': info.get('category'), 'fixes': info.get('fixes'),
                     'fixesName': info.get('fixesName'), 'registry': carry}
            restore, copies = {}, {}
            for folder, prefix in ((LIBRARY / key, f'library/{key}'), (LIBRARY / '_models' / key, f'library/_models/{key}')):
                if not folder.is_dir():
                    continue
                for path in sorted(folder.rglob('*')):
                    if not path.is_file():
                        continue
                    relative = path.relative_to(folder).as_posix()
                    data = path.read_bytes()
                    if prefix.startswith('library/_models/'):
                        game = _game_copy(path.name, data)
                        if game:
                            restore[relative] = game
                            continue
                    digest = hashlib.sha1(data).hexdigest()
                    if digest in stored:
                        copies[f'{prefix}/{relative}'] = stored[digest]
                        continue
                    stored[digest] = f'{prefix}/{relative}'
                    archive.writestr(f'{prefix}/{relative}', data)
            if restore:
                entry['restore'] = restore
            if copies:
                entry['copies'] = copies
            entries.append(entry)
        archive.writestr('manifest.json', json.dumps({'format': ZIP_FORMAT, 'version': 2, 'client': CLIENT_NAME,
                                                      'exported': time.strftime('%Y-%m-%dT%H:%M:%S'), 'skins': entries}, indent=1))
    return _check_size(buffer.getvalue(), 'This export')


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
# The classic (2016) third-person model each gun is shown on in Z1BR (new). A FIX of a game skin
# must be painted on this model - the stock skin it replaces is drawn on it in every mode.
CLASSIC_ACTORS = {'AK-47': 'Weapons_AK47Classic_3P.adr', 'AR-15': 'Weapons_M16A4_3P.adr',
                  'Shotgun': 'Weapons_PumpShotgun01_3P.adr', 'Magnum': 'Weapons_Pistol_44Magnum01_3P.adr',
                  'Sniper Rifle': 'Weapon_M24_3P.adr'}


_CLIENT = {}


def _client():
    """The built client's packs, item rows and customise-menu groups, cached per build."""
    import runpy
    from collections import defaultdict
    overlay = client_root() / 'PreviewAssets'
    stamp = (overlay / 'data_x64_0.pack2').stat().st_mtime
    if _CLIENT.get('stamp') == stamp:
        return _CLIENT
    pack = runpy.run_path(str(SERVER / 'patch-preview-assets.py'))
    entries = {}
    for path in sorted(overlay.glob('*.pack2')):
        for row in pack['index'](path)[1]:
            entries.setdefault(row[0], (path, row))
    # Stock = the Steam game's own files. The rebuilt data_x64_0.pack2 also holds every custom skin
    # installed so far, so it is replaced by the original it was built from (the other packs here
    # are links to the Steam packs).
    stock = {h for h, (path, _) in entries.items() if path.name.lower() != 'data_x64_0.pack2'}
    try:
        original = Path(json.loads((overlay / 'preview-model-manifest.json').read_text())['source'])
        stock.update(row[0] for row in pack['index'](original)[1])
    except (OSError, ValueError, KeyError):
        raise ValueError('Cannot tell game files from custom ones: the original data_x64_0.pack2 is unreadable')

    def read(name):
        found = entries.get(pack['name_hash'](name))
        return pack['decode'](pack['stored'](*found)) if found else None
    rows = lambda name: pack['table'](read(name))[2]
    items = {int(r['ID']): r for r in rows('ClientItemDefinitions.txt')}
    groups = defaultdict(set)
    for r in rows('AcctItemConversionInputItems.txt'):
        groups[int(r['INPUT_ITEM_ID'])].add(int(r['CONVERSION_GROUP_ID']))
    # Items the customise menu lists under exactly one category, by (gender-free) model.
    by_model = defaultdict(list)
    for item_id, row in sorted(items.items()):
        if len(groups.get(item_id, ())) == 1 and row.get('MODEL_NAME'):
            by_model[_model_key(row['MODEL_NAME'])].append(item_id)
    _CLIENT.clear()
    _CLIENT.update(stamp=stamp, read=read, rows=rows, items=items, by_model=by_model,
                   stock=lambda name: pack['name_hash'](name) in stock)
    return _CLIENT


def _model_key(model):
    return re.sub(r'^survivor(male|female|<gender>)_', 'survivor*_', (model or '').lower())


def menu_category(source_actor, source_item=None):
    """(prototype item, its stock model, how) for ANY model: the customise-menu slot a skin on
    `source_actor` belongs to. Guns keep their classic setup (EXPORT_CATEGORIES); everything else -
    helmets, masks, shirts, trousers, shoes, gloves, backpacks, armour, other weapons - is placed
    by the client's own tables:
      1. an item in exactly one menu category that wears the same model,
      2. the draft's source item (a Skin Maker catalogue id) when it is such an item,
      3. the same model under its current spelling (2016 `Weapon_X` -> `Weapons_X`),
      4. any such item of the same family (a Chest shirt goes with the chest items).
    Raises ValueError with the reason when none fits."""
    guess = catalog().guess_category(source_actor)
    if guess in EXPORT_CATEGORIES:
        prototype, category_actor, _ = EXPORT_CATEGORIES[guess]
        return prototype, category_actor, guess
    client = _client()
    by_model, items = client['by_model'], client['items']
    stock = lambda item: (item, items[item]['MODEL_NAME'], guess or 'item')
    same = by_model.get(_model_key(source_actor))
    if same:
        return stock(same[0])
    if source_item and any(int(source_item) in ids for ids in by_model.values()):
        return stock(int(source_item))
    alias = re.sub(r'^weapon_', 'weapons_', _model_key(source_actor))
    if by_model.get(alias):
        return stock(by_model[alias][0])
    if guess:
        family = sorted(i for model, ids in by_model.items() if catalog().guess_category(model) == guess for i in ids)
        if family:
            return stock(family[0])
    raise ValueError(f'no customise-menu category shows {source_actor}')


def _source_item(entry):
    """The stock item a Skin Maker draft was made from, when its catalogue id names one."""
    native = entry.get('native_import') or {}
    match = re.match(r'skin:(\d+):', native.get('sourceCatalogueId') or '')
    return int(match.group(1)) if match else entry.get('base_item_id')


def _stock_icon(item):
    """The DDS of an item's in-game icon (image type 4..7) in the built client, or None."""
    client = _client()
    image_set = (client['items'].get(int(item)) or {}).get('IMAGE_SET_ID')
    images = {r['ID']: r['FILE_NAME'] for r in client['rows']('Images.txt')}
    for mapping in sorted((m for m in client['rows']('ImageSetMappings.txt') if m['IMAGE_SET_ID'] == image_set),
                          key=lambda m: m.get('*IMAGE_TYPE', '')):
        data = images.get(mapping['IMAGE_ID']) and client['read'](images[mapping['IMAGE_ID']])
        if data and data[:4] == b'DDS ':
            return data
    return None


def _overlay_effect(files_dir, entry):
    """The draft's animated finish from its export: {'id', 'xml', 'textures'}, or None when it
    plays nothing (no effect, or both animated textures at zero brightness)."""
    import xml.etree.ElementTree as ET
    effect_id, effect_name = entry.get('material_effect_id'), entry.get('material_effect_name')
    table = Path(files_dir) / EFFECT_TABLE
    if not effect_id or not effect_name or not table.is_file():
        return None
    element = next((e for e in ET.fromstring(table.read_bytes()) if e.get('name') == effect_name), None)
    if element is None:
        return None
    values = {p.get('name'): p.get('value') for p in element}
    lit = lambda name: float(values.get(name) or 0) > 0
    if not (lit('brightness1') or lit('brightness2')):
        return None
    textures = [p.get('value') for p in element if p.get('type') == 'texture' and p.get('value')]
    return {'id': int(effect_id), 'xml': ET.tostring(element, encoding='unicode'), 'textures': textures}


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
    # Files the export left out because they are copies of the game's own: back from this PC's game.
    if (maker / 'restore.json').is_file():
        _restore_game_copies(json.loads((maker / 'restore.json').read_text(encoding='utf-8')), files_dir)
    name = (entry.get('name') or folder.name).strip()
    appearance = entry.get('appearance') or {}
    files = {p.name: p for p in files_dir.iterdir() if p.is_file() and p.name not in PACK_TABLES + (EFFECT_TABLE,)}

    actor = entry.get('actor') or ''
    if re.search(r'(^|_)weapons?_', _source_actor(actor), re.I):
        # The gun in hand is the third-person actor, whatever the draft pointed at.
        if not actor.lower().endswith('_3p.adr'):
            third = next((n for n in files if n.lower() == actor.lower()[:-4] + '_3p.adr'), None)
            if not third:
                raise ValueError(f'{name}: the export has no third-person model ({actor[:-4]}_3P.adr).')
            actor = third
        if actor not in files:
            raise ValueError(f'{name}: the export is missing its model {actor}.')
    else:
        # Worn items (helmets, masks, clothes, shoes, gloves, backpacks, armour) come as a male and
        # a female actor; the item names both as Survivor<gender>_..., which the build expands.
        if actor not in files:
            raise ValueError(f'{name}: the export is missing its model {actor}.')
        gendered = re.sub(r'Survivor(Male|Female)_', 'Survivor<gender>_', actor, count=1, flags=re.I)
        if gendered != actor:
            for gender in ('Male', 'Female'):
                concrete = gendered.replace('<gender>', gender)
                if concrete not in files:
                    raise ValueError(f'{name}: the export has no {gender.lower()} model ({concrete}). '
                                     'In Skin Maker, build it for both male and female.')
            actor = gendered
    prefix = re.match(r'(Skin_[0-9a-f]+_)', actor)
    if not prefix:
        raise ValueError(f'{name}: the model is not a Skin Maker private copy; use Export on a saved skin.')
    try:
        prototype, category_actor, category = menu_category(_source_actor(actor), _source_item(entry))
    except ValueError as error:
        raise ValueError(f'{name}: {error}.')
    donor = EXPORT_CATEGORIES[category][2] if category in EXPORT_CATEGORIES else category_actor
    classic = CLASSIC_ACTORS.get(category)
    if fixes and classic and _source_actor(actor).lower() != classic.lower():
        raise ValueError(f'{name}: it is painted on {_source_actor(actor)}, but the game shows {category} skins on the '
                         f'classic {classic}. In Skin Maker use "Fix a game skin" (it switches to the classic model), '
                         'repaint, and add it again.')

    # The animated finish, when the draft plays one: it goes in as an overlay on top of the skin's
    # own look (the look itself stays whatever the model and colour group make it).
    overlay = _overlay_effect(files_dir, entry)
    keep = set(overlay['textures']) if overlay else set()

    # Model files: everything but icons and animation masks the overlay does not use.
    # The hub's shared Finish_WhiteMask.dds is a plain white paint mask; each gun points at its own
    # private white copy instead, so two installed guns never share (and collide on) one file.
    private_white = next((n for n in files if n.startswith(prefix.group(1)) and n.lower().endswith('_white.dds')), None)
    model_files = {}
    if not private_white and 'Finish_WhiteMask.dds' in files:
        # Worn items come without one: the private copy is the shared mask's own bytes.
        private_white = prefix.group(1) + 'white.dds'
        model_files[private_white] = files['Finish_WhiteMask.dds'].read_bytes()
    stock = _client()['stock']
    for file_name, path in files.items():
        if file_name.startswith('Icon_') or file_name == 'Finish_WhiteMask.dds' or \
                (re.match(r'Finish_.*_Animation\.dds$', file_name) and file_name not in keep):
            continue
        # Never a game file: a Skin Maker export may carry the stock actor with a derived paint
        # mask (Xpm_*, for the overlay-pack builds); installed here it would restyle every such gun.
        if stock(file_name):
            continue
        data = path.read_bytes()
        if file_name.lower().endswith('.adr') and b'Finish_WhiteMask.dds' in data:
            if not private_white:
                raise ValueError(f'{name}: no private white texture to stand in for Finish_WhiteMask.dds.')
            data = data.replace(b'Finish_WhiteMask.dds', private_white.encode())
        model_files[file_name] = data
    # A derived mask whose only user was the stock actor dropped above is dead weight, and the same
    # name ships with every skin on that gun.
    used = b''.join(data for n, data in model_files.items() if n.lower().endswith(('.adr', '.dme', '.dma')))
    for file_name in [n for n in model_files if n.startswith('Xpm_') and n.encode() not in used]:
        del model_files[file_name]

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
    if overlay:
        # custom-wardrobe installs the effect exactly as authored (no refit of its values).
        model['overlayEffect'] = True

    # Icon: the in-game icon, not the kill-feed strip.
    icons = [n for n in files if n.startswith('Icon_') and 'killfeed' not in n.lower() and not n.endswith('_source.dds')]
    if icons:
        icon = sorted(icons, key=lambda n: (not n.endswith('_0.dds'), n))[0]
        icon_data = files[icon].read_bytes()
    else:
        # An asset-only draft has no icon of its own: it shows the gun's stock icon, under a
        # private name, until one is painted in Skin Maker.
        icon = f"Icon_Custom_{re.sub(r'[^A-Za-z0-9]', '', name)[:40] or 'Skin'}_{prefix.group(1)[5:-1]}_0.dds"
        icon_data = _stock_icon(prototype)
        if not icon_data:
            raise ValueError(f'{name}: the export has no icon and the {category} icon could not be read.')

    key = entry_key(entry)
    lib = library()
    registry = lib.load_registry()
    ids = lib.allocate(registry, key, 1)
    record = {'version': 1, 'key': key,
              'entry': {'name': name, 'base_item_id': prototype, 'actor': category_actor, 'image_set_id': 1,
                        'material_effect_id': overlay['id'] if overlay else 0, 'material_effect_name': key,
                        'region_effects': [], 'icon_files': [icon]},
              'images': [{'ID': '1', 'FILE_NAME': icon, 'CONTENT_ID': '0', '': ''}],
              'imageSet': {'ID': '1', 'DESCRIPTION': 'Custom.' + re.sub(r'[^A-Za-z0-9]', '', name), '': ''},
              'mappings': [{'IMAGE_SET_ID': '1', '*IMAGE_TYPE': str(t), 'IMAGE_ID': '1', '': ''} for t in (4, 5, 6, 7)],
              'fitMagnumEffect': False, 'effects': [overlay['id']] if overlay else [],
              'provenance': {'skinMakerExport': str(folder), 'category': category}}
    target = LIBRARY / key
    (target / 'files').mkdir(parents=True, exist_ok=True)
    (target / 'files' / icon).write_bytes(icon_data)
    # The kill-feed icon (Skin Maker "Kill-feed icon"), for the weapon's HUD image set.
    killfeed = entry.get('killfeed_file') if entry.get('killfeed_file') in files else \
        next((n for n in files if n.startswith('Icon_') and 'killfeed' in n.lower()), None)
    if killfeed:
        (target / 'files' / killfeed).write_bytes(files[killfeed].read_bytes())
        record['killfeed'] = {'file': killfeed}
    (target / 'effects.xml').write_text("<?xml version='1.0' encoding='utf8'?>\n<ActorModelMaterialDefinitions>"
                                        + (overlay['xml'] if overlay else '') + '</ActorModelMaterialDefinitions>')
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


def _game_files_info(archive):
    """The item info of a game-files export (its zip comment), or None for any other .zip."""
    try:
        info = json.loads(archive.comment.decode('utf-8')) if archive.comment else None
    except ValueError:
        return None
    return info if isinstance(info, dict) and info.get('format') == GAME_FILES_FORMAT else None


def _import_game_files(archive, info):
    """Install a game-files export: its files are flat at the top of the zip."""
    import shutil
    import tempfile
    members = [n for n in archive.namelist() if not n.endswith('/')]
    for member in members:
        if not SAFE_NAME.match(member):
            raise ValueError('Unsafe file name in the .zip: ' + member)
    # Files named after the skin go back to the build's names, which the install relies on.
    names = info.get('names') or {}
    if any(not SAFE_NAME.match(k) or not SAFE_NAME.match(str(v)) for k, v in names.items()):
        raise ValueError('Unsafe file name in the .zip')
    contents = {member: archive.read(member) for member in members}
    if names:
        contents = _rename_files(contents, names)
    members = sorted(contents)
    read = contents.__getitem__
    if info.get('item'):
        scratch = Path(tempfile.mkdtemp(prefix='z1br-install-'))
        try:
            (scratch / 'skin-maker').mkdir()
            (scratch / 'skin-maker' / 'build-entry.json').write_text(json.dumps(info['item']), encoding='utf-8')
            (scratch / 'pack2').mkdir()
            for member in members:
                (scratch / 'pack2' / member).write_bytes(read(member))
            return {'added': [install_skin_maker_export(scratch)], 'skipped': []}
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    record = info.get('library') or {}
    key = record.get('key', '')
    if not KEY_PATTERN.match(key) or not isinstance(record.get('skin'), dict):
        raise ValueError('This .zip is not a Z1BR skin export.')
    lib = library()
    registry = lib.load_registry()
    if key in registry['skins']:
        return {'added': [], 'skipped': [key]}
    skin = record['skin']
    wanted = {r.get('FILE_NAME') for r in skin.get('images', [])} | {(skin.get('killfeed') or {}).get('file')}
    folder = LIBRARY / key
    (folder / 'files').mkdir(parents=True, exist_ok=True)
    for member in members:
        if member in wanted:
            (folder / 'files' / member).write_bytes(read(member))
    (folder / 'effects.xml').write_text(record.get('effects') or '<ActorModelMaterialDefinitions />', encoding='utf-8')
    (folder / 'skin.json').write_text(json.dumps(skin, indent=1), encoding='utf-8')
    ids = lib.allocate(registry, key, max(1, len(skin.get('effects', []))))
    ids.update(record.get('registry') or {})
    lib.save_registry(registry)
    return {'added': [key], 'skipped': []}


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
        info = _game_files_info(archive)
        if info:
            return _import_game_files(archive, info)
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
            # A file several skins share is stored once in the zip; copies of the game's own files
            # are not stored at all and come back out of this PC's game (checked by hash).
            for path, source in (entry.get('copies') or {}).items():
                for prefix, target in ((f'library/{key}/', LIBRARY / key), (f'library/_models/{key}/', LIBRARY / '_models' / key)):
                    relative = path[len(prefix):] if path.startswith(prefix) else None
                    if relative is None:
                        continue
                    if not re.fullmatch(r'(files/)?[A-Za-z0-9_. ()-]+', relative) or not str(source).startswith('library/') \
                            or source not in archive.namelist():
                        raise ValueError('Unsafe file name in the .zip: ' + path)
                    (target / relative).parent.mkdir(parents=True, exist_ok=True)
                    (target / relative).write_bytes(archive.read(source))
            _restore_game_copies(entry.get('restore'), LIBRARY / '_models' / key)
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


GAME_FILES_FORMAT = 'z1br-skin-files'
# What Import .zip needs from a build entry and no game file holds: the name shown in game, which game
# skin it repaints, its rarity, its look (tint) parameters, its effect's id and the gun it came from.
ITEM_FIELDS = ('name', 'actor', 'appearance', 'fixes_item_id', 'killfeed_file', 'rarity', 'material_effect_id',
               'material_effect_name', 'base_item_id', 'icon_files')
RENDER_REFERENCE = re.compile(rb'[A-Za-z0-9_.\-]+\.(?:dds|dme|dma|cdt|mrn|fxd)', re.I)


def _game_dependencies(files, effects):
    """Game files the skin's files point at and does not carry (the animation's pattern textures,
    White_Mask, neutral maps, stock meshes...), followed through their own references: {name: bytes}.
    `effects` are this skin's own effect definitions - never the whole effect table, which names
    every texture of every finish in the game."""
    found, queue = {}, [data for name, data in files.items()
                        if name.lower().endswith(('.adr', '.dme', '.dma'))] + [e.encode('utf-8') for e in effects]
    known = {n.lower() for n in files}
    while queue:
        for match in RENDER_REFERENCE.findall(queue.pop()):
            name = match.decode('ascii', 'replace').rsplit('/', 1)[-1]
            if name.lower() in known:
                continue
            known.add(name.lower())
            data = _steam_file(name)
            if data is not None:
                found[name] = data
                if name.lower().endswith(('.dme', '.dma')):
                    queue.append(data)
    return found


def _label(name):
    """A file-name label from a skin's name: 'Toxic AK-47' -> 'ToxicAK47'."""
    words = re.findall(r'[A-Za-z0-9]+', name or '')
    label = ''.join(w[:1].upper() + w[1:] for w in words)[:40]
    return label or 'Skin'


def _export_names(files, label):
    """{build name: name after the skin} for every file the skin owns. Game files keep their names."""
    rename, taken, counters = {}, set(), {}
    kinds = {'Layers': 'Layers', 'Decal': 'Decal', 'Finish': 'Finish', 'Xpm': 'PaintMask', 'Xfer': 'Texture'}

    def claim(new):
        stem, dot, ext = new.rpartition('.')
        candidate, n = new, 2
        while candidate.lower() in taken:
            candidate, n = f'{stem}_{n}.{ext}', n + 1
        taken.add(candidate.lower())
        return candidate
    for name in sorted(files):
        if name in PACK_TABLES or name == EFFECT_TABLE or _steam_file(name) is not None:
            continue
        low = name.lower()
        custom = re.match(r'Custom_[0-9a-f]{32}_(.+)$', name)
        if PRIVATE_NAME.match(name):
            new = f'{label}_{PRIVATE_NAME.sub("", name)}'
        elif custom:
            new = f'{label}_{custom.group(1)}'
        elif name.startswith('Icon_'):
            new = f'{label}_KillFeed.dds' if 'killfeed' in low else \
                f'{label}_IconSource.dds' if low.endswith('_source.dds') else f'{label}_Icon.dds'
        elif name == 'Finish_WhiteMask.dds':
            new = f'{label}_WhiteMask.dds'
        elif name.split('_', 1)[0] in kinds:
            kind = kinds[name.split('_', 1)[0]]
            counters[kind] = counters.get(kind, 0) + 1
            new = f'{label}_{kind}{counters[kind]}{name[name.rfind("."):]}'
        else:
            new = f'{label}_{name}'
        rename[name] = claim(new)
    return rename


def _rename_files(files, rename):
    """The files under their new names, with every reference inside them (models' material and actor
    files, the tables, the effect) pointing at the new names. Raises if a material cannot be rewritten."""
    from native_import import rewrite
    lower = {old.lower(): new for old, new in rename.items()}
    pattern = re.compile(r'(?<![A-Za-z0-9_.\-])(' + '|'.join(re.escape(o) for o in sorted(rename, key=len, reverse=True))
                         + r')(?![A-Za-z0-9_.\-])', re.I) if rename else None
    out = {}
    for name, data in files.items():
        low = name.lower()
        if low.endswith(('.adr', '.dme', '.dma', '.dmv')):
            data = rewrite(data, lower)
        elif pattern and low.endswith(('.txt', '.xml')):
            text = data.decode('utf-8', 'surrogateescape')
            data = pattern.sub(lambda m: lower[m.group(1).lower()], text).encode('utf-8', 'surrogateescape')
        out[rename.get(name, name)] = data
    return out


def export_draft(name, hub_build, draft=None, full_build=None):
    """Skin Maker's Export: one .zip of Steam H1Z1 game files, unpacked and ready for the game.

    Every file of this skin's .pack2, named exactly as in the pack, at the top of the zip: its models
    (first person, third person, on the ground) and collision, its textures (colour, decals and paint
    layers baked in, normal, specular, masks), its icon and kill-feed icon, its animated finish in
    ActorModelMaterialDefinitions.xml, and the game tables with its rows - plus every game file those
    point at (the animation's pattern textures, White_Mask, the neutral maps, stock meshes), so it
    needs nothing else. No editor files. What Import .zip needs and no game file holds (the name,
    the skin it repaints, rarity, look) is the zip's comment, which the game never sees. A gun's
    sounds belong to the gun, not the skin: no skin file points at one. Always under EXPORT_LIMIT.
    `draft` and `full_build` are accepted for older callers and not used."""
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
        log('Collecting its game files...')
        _step(0.84, 'Collecting its game files')
        files, rows = _skin_pack2(entry, root)
        # A changed copy of a stock model (the hub's overlay-pack build gives Weapons_M16A4.adr a derived
        # Xpm_ paint mask) would restyle every such gun in the game, not just this skin: left out, with
        # the masks only it used. The skin's own private models carry its look.
        for file_name in [n for n in files if n.lower().endswith(('.adr', '.dme', '.dma'))]:
            stock = _steam_file(file_name)
            if stock is not None and stock != files[file_name]:
                del files[file_name]
        used = b''.join(d for n, d in files.items() if n.lower().endswith(('.adr', '.dme', '.dma'))) + \
            ''.join(rows.get(EFFECT_TABLE) or []).encode('utf-8')
        for file_name in [n for n in files if n.startswith(('Xpm_', 'Finish_')) and n != 'Finish_WhiteMask.dds']:
            if file_name.encode() not in used:
                del files[file_name]
        _step(0.88, 'Adding the game files it points at')
        extra = _game_dependencies(files, rows.get(EFFECT_TABLE) or [])
        info = {'format': GAME_FILES_FORMAT, 'version': 1, 'client': CLIENT_NAME,
                'exported': time.strftime('%Y-%m-%dT%H:%M:%S')}
        if status.get('via') == 'model' or not status.get('importable'):
            item = {k: entry[k] for k in ITEM_FIELDS if k in entry}
            source = (entry.get('native_import') or {}).get('sourceCatalogueId')
            if source:
                item['native_import'] = {'sourceCatalogueId': source}
            info['item'] = item
        else:
            # A skin with no model of its own goes in as a library record (custom-skins1315.import_build).
            scratch = Path(tempfile.mkdtemp(prefix='z1br-export-'))
            try:
                lib = library()
                lib.LIBRARY = scratch
                key = lib.import_build(root, [entry['name']])[0]
                ids = lib.load_registry()['skins'][key]
                info['library'] = {'key': key, 'name': entry['name'],
                                   'skin': json.loads((scratch / key / 'skin.json').read_text(encoding='utf-8')),
                                   'effects': (scratch / key / 'effects.xml').read_text(encoding='utf-8'),
                                   'registry': {'fixes': ids['fixes']} if ids.get('fixes') else {}}
                for path in (scratch / key / 'files').glob('*'):
                    if path.is_file() and path.name not in files:
                        files[path.name] = path.read_bytes()
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        # Every file the skin owns is named after it (ToxicAK47_Weapon_AK47_3P.adr, ToxicAK47_Icon.dds),
        # not the build's Skin_<id>_Hub_<source>_<hash>_ copies; Import .zip maps them back.
        rename = _export_names(files, _label(name))
        try:
            files = _rename_files(files, rename)
            info['names'] = {new: old for old, new in rename.items()}
        except ValueError as error:
            log(f'(Kept the build\'s file names: {error})')
        comment = json.dumps(info, separators=(',', ':')).encode('utf-8')
        if len(comment) > 65535:
            raise ValueError(f'"{name}": its item settings are too large to export ({len(comment)} bytes).')
        EXPORT_DIR.mkdir(exist_ok=True)
        safe_name = re.sub(r'[^A-Za-z0-9 _()-]+', '', name).strip() or 'skin'
        target = EXPORT_DIR / f'{safe_name}.zip'
        partial = EXPORT_DIR / f'{safe_name}.zip.partial'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for file_name, data in sorted({**extra, **files}.items()):
                archive.writestr(file_name, data)
            archive.comment = comment
        data = _check_size(buffer.getvalue(), f'The export of "{name}"')
        _step(0.95, 'Writing the .zip')
        partial.write_bytes(data)
        for old in EXPORT_DIR.glob('*.zip*'):
            if old != partial and old.stat().st_mtime < time.time() - 86400:
                old.unlink(missing_ok=True)
        os.replace(partial, target)
        log(f'Exported {len(files)} skin files and {len(extra)} game files they use ({len(data) / 2**20:.1f} MB).')
        return {'download': target.name}
    JOB.start(f'Export "{name}"', work)


def _texture_role(name):
    """What a skin's texture is, from the naming the hub build uses."""
    low = name.lower()
    if low.startswith('icon_'):
        return 'killfeed icon' if 'killfeed' in low else 'source picture' if low.endswith('_source.dds') else 'inventory icon'
    if low.startswith('layers_'):
        return 'colour map (your paint and layers)'
    if low.startswith('decal_'):
        return 'colour map (your paint, with overlays)'
    if low.startswith(('xfer_', 'custom_')):
        return 'colour map (your transferred or applied texture)'
    if low.startswith(('finish_', 'xpm_')):
        return 'finish / paint mask'
    for suffix, role in (('_c', 'colour map (game)'), ('_n', 'normal map (game)'), ('_s', 'specular map (game)'),
                         ('_pm', 'paint mask (game)'), ('_em', 'emissive map (game)'), ('_ds', 'detail map (game)')):
        if re.search(suffix + r'(_3p)?\.dds$', low):
            return role
    return 'helper texture (game)'


def export_textures(name, hub_build):
    """Skin Maker's "Extract my textures": build the draft, then one .zip with every texture of
    that weapon as it will look in game - full-size PNGs to edit, the DDS the game reads, and a
    list saying which are yours (paint, layers, transfers, icons) and which are the game's."""
    import zipfile
    from asset_studio.textures import decode_dds, png

    def work(log):
        log(f'Building "{name}" so its textures are up to date...')
        _hub_build(hub_build, 0.02, 0.7)
        entry = _built_entry(name)
        if entry is None:
            raise RuntimeError(f'"{name}" was not in the build. Save it in Skin Maker first.')
        _step(0.74, 'Finding its textures')
        files, _ = _skin_pack2(entry, hub_build_dir())
        textures = {n: d for n, d in files.items() if n.lower().endswith('.dds')}
        if not textures:
            raise RuntimeError(f'"{name}" has no textures of its own in the build.')
        EXPORT_DIR.mkdir(exist_ok=True)
        safe = re.sub(r'[^A-Za-z0-9 _()-]+', '', name).strip() or 'skin'
        target, partial = EXPORT_DIR / f'{safe} - textures.zip', EXPORT_DIR / f'{safe} - textures.zip.partial'
        rows = []
        with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for n, (file_name, data) in enumerate(sorted(textures.items())):
                _step(0.76 + 0.2 * n / len(textures), f'Converting {file_name} ({n + 1}/{len(textures)})')
                role = _texture_role(file_name)
                folder = 'masks' if 'mask' in role else 'game' if 'game' in role else 'yours'
                stem = file_name[:-4]
                archive.writestr(f'dds/{file_name}', data)
                try:
                    width, height, pixels = decode_dds(data, maximum=8192)[:3]
                    archive.writestr(f'{folder}/{stem}.png', png(width, height, pixels))
                    size = f'{width}x{height}'
                except Exception as error:   # a texture that will not decode still ships as DDS
                    size = f'PNG skipped ({error})'
                rows.append((folder, file_name, role, size))
            archive.writestr('README.txt', '\r\n'.join([
                f'{name} - textures', '=' * (len(name) + 11), '',
                f'Extracted from the H1Z1 Dev Hub Skin Maker on {time.strftime("%Y-%m-%d %H:%M")}.', '',
                'yours/   what you made: your painted colour map (paint + layers), transferred or applied',
                '         textures, the inventory icon, kill-feed icon and source picture - full size PNG',
                'masks/   paint and finish masks the hub generated for this weapon',
                'game/    the game\'s own maps this weapon still uses (normal, specular, helpers), for reference',
                'dds/     every one of them exactly as the game reads it', '',
                'To change the look: edit a PNG from yours/, then in Skin Maker use "Apply my texture".', '',
                'FILES', *[f'  {folder:5} {file_name:70} {role}  {size}' for folder, file_name, role, size in rows], '']))
        os.replace(partial, target)
        mine = sum(1 for r in rows if r[0] == 'yours')
        log(f'Extracted {len(rows)} textures: {mine} of yours, {len(rows) - mine} masks and game maps.')
        return {'download': target.name}
    JOB.start(f'Extract textures of "{name}"', work)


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
        _step(0.84, f'Adding "{name}" to the Z1BR skins')
        entry = next((e for e in build_entries()[0] if e['name'].lower() == name.strip().lower()), None)
        if not entry:
            raise RuntimeError(f'"{name}" was not in the build. Save it in Skin Maker first.')
        if not entry['importable']:
            raise RuntimeError(f'"{name}" cannot go in game yet: {entry["reason"]}')
        if entry['via'] == 'model':
            # A skin on its own model copy (painted, transferred, a "Fix a game skin" repaint) goes
            # in through install_skin_maker_export - the same path Import .zip takes for an export.
            _step(0.9, 'Installing its model into the skin library')
            key = _install_with_model(_built_entry(name), fixes)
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


def _step(fraction, stage=None):
    """Move the job's progress bar. The hub reloads this file without a restart and keeps the
    running Job object, which may come from before Job.step existed: then progress is skipped,
    never the job."""
    step = getattr(JOB, 'step', None)
    if step:
        step(fraction, stage)


def _hub_build(hub_build, low, high):
    """Run the hub's draft build, its per-draft progress mapped onto low..high of the job's bar.
    A hub_build without a `progress` parameter (tests, older callers) still runs, just silently."""
    import inspect
    def progress(fraction, stage):
        _step(low + (high - low) * fraction, stage)
    try:
        takes = 'progress' in inspect.signature(hub_build).parameters
    except (TypeError, ValueError):
        takes = False
    _step(low, 'Building your Skin Maker drafts')
    return hub_build(progress=progress) if takes else hub_build()


def _apply_timing():
    return catalog().data_root() / 'build' / 'z1br-apply-seconds.txt'


def _apply(log):
    _step(0.02, 'Checking the game is closed')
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
    _step(0.06, 'Starting the client rebuild')
    process = subprocess.Popen([sys.executable, '-u', str(HERE / 'setup_client.py'), '--skins-only'], cwd=HUB,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    stop = threading.Event()
    heard = [time.time()]      # when the rebuild last printed anything
    stalled = []
    # It prints only a few lines, so silence alone means little: stop it only after far longer than
    # a whole rebuild has ever taken (five times the last one, at least 10 minutes).
    SILENT_LIMIT = int(max(600, 5 * expected))

    def tick():
        while not stop.wait(1):
            if time.time() - heard[0] > SILENT_LIMIT and process.poll() is None:
                # A hung rebuild used to hold the bar at "taking longer than last time" for good.
                stalled.append(True)
                process.kill()
                return
            spent = time.time() - started
            left = expected - spent
            _step(0.08 + 0.78 * min(0.97, spent / expected),
                     f'Rebuilding the client packs (about {int(left)} s left)' if left > 1 else
                     'Rebuilding the client packs (taking longer than last time)')
    threading.Thread(target=tick, daemon=True).start()
    try:
        for line in process.stdout:
            heard[0] = time.time()
            # The build prints one very long JSON summary; the page only needs a readable tail.
            log(line if len(line) < 300 else line[:200] + ' ...')
            if line.startswith('{"source"'):
                _step(0.88, 'Writing the skin catalogue')
            elif line.startswith('{"written"'):
                _step(0.95, 'Finishing')
        code = process.wait()
    finally:
        stop.set()
    if stalled:
        raise RuntimeError(f'The rebuild printed nothing for {SILENT_LIMIT // 60} minutes and was stopped. '
                           'The game still has the previous skins; press Apply to game again.')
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
