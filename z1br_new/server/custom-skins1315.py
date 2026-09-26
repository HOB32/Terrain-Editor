"""Permanent library of custom skins for the local Z1BR client.

The devhub skin builder rewrites `build/skins` on every run and numbers its output from 20000,
30000, 50000 and 9001 each time. Two consequences made a direct install unsafe:

* its ClientItemDefinitions.txt / image tables / material XML are WHOLE tables built from stock
  data, so dropping the pack in deletes every custom row already installed (the recovered
  wardrobe the saved character is wearing);
* a new build reuses the ids of the previous one (the Golden Pumpkin Helmet arrived as item 20000,
  which is the installed Lightning Magnum), and the previous build is gone from disk.

So builds are IMPORTED: each skin's own rows, icon and material effects are copied here under a
stable key, and ids are allocated once and never reused. The asset patcher then rebuilds the client
tables from the pristine packs plus every skin in this library.
"""
import copy
import hashlib
import json
from pathlib import Path
import re
import runpy
import shutil
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
LIBRARY = HERE / 'custom-skins'
XML_NAME = 'ActorModelMaterialDefinitions.xml'
IMAGE_TABLES = (('Images.txt', 'ID'), ('ImageSets.txt', 'ID'), ('ImageSetMappings.txt', 'IMAGE_SET_ID'))
MAGNUM_KEY = 'Skin_Custom_LightningMagnum'
# The Magnum was installed before this library existed; saved outfits reference these ids.
MAGNUM_IDS = {'index': 0, 'reward': 20000, 'recipe': 20001, 'number': 50, 'imageSet': 30000,
              'imageBase': 50000, 'shaderGroup': 40001}
# A skin attaches to the menu through a conversion input group. When the builder's base item is in
# none, the category is taken from an item that shares the actor's model; this table covers actors
# no BR1315 category uses. The pump shotgun is the Just Survive model - BR1315's shotgun category
# (prototype 1374) ships the Riot model - so the skin keeps its own model inside that category.
CATEGORY_PROTOTYPE = {'weapons_pumpshotgun01_3p.adr': 1374}
# The devhub builds a skin on whichever actor it was authored against. When BR1315's own item uses
# a different model, the skin has to follow it or it is painted on a weapon nobody carries: the
# pump shotgun is the Just Survive model and has no paint mask, so its pattern tint and animated
# effect had nothing to sit on. The Riot shotgun is this build's shotgun and ships
# Weapons_RiotShotgun_PM.dds, so the same skin data works natively there.
# Keep imported weapon skins on the same 2016/17 actors as stock weapons. The
# old actor files are present in the installed pack under their plural/specific
# names, so this is a real asset swap rather than a display-name change.
MODEL_SUBSTITUTE = {
    'weapons_pumpshotgun01_3p.adr': 'Weapons_PumpShotgun01_3P.adr',
    'weapons_riotshotgun_3p.adr': 'Weapons_PumpShotgun01_3P.adr',
    'weapons_ar15_3p.adr': 'Weapons_M16A4_3P.adr',
    'weapons_m40sniper_3p.adr': 'Weapon_M24_3P.adr',
    'weapons_magnum_3p.adr': 'Weapons_Pistol_44Magnum01_3P.adr',
    'weapons_m9_3p.adr': 'Weapons_M9Auto_3P.adr',
    # The old AK mesh (Weapons_AK47Classic) made skinnable by legacy-actors1315.py.
    'weapons_ak47_3p.adr': 'Weapons_AK47Legacy_3P.adr',
}
# ItemRarity.txt: 0 standard, 5 common, 6 uncommon, 7 rare, 8 yellow/gold, 12 legendary. The
# customise screen appends the rarity label itself, so a name must not repeat it.
RARITIES = (0, 5, 6, 7, 8, 12)
SAFE_FILE = re.compile(r'^[A-Za-z0-9_.-]+\.dds$')


def _pack():
    return runpy.run_path(str(HERE / 'patch-preview-assets.py'))


def _table(raw):
    return _pack()['table'](raw)


def load_registry():
    path = LIBRARY / 'registry.json'
    if not path.exists():
        return {'version': 1, 'skins': {}}
    registry = json.loads(path.read_text())
    if registry.get('version') != 1 or not isinstance(registry.get('skins'), dict):
        raise ValueError('Unrecognised custom skin registry')
    return registry


def save_registry(registry):
    LIBRARY.mkdir(parents=True, exist_ok=True)
    temporary = LIBRARY / 'registry.json.tmp'
    temporary.write_text(json.dumps(registry, indent=1) + '\n')
    temporary.replace(LIBRARY / 'registry.json')


def allocate(registry, key, effect_count):
    """Ids for a skin, fixed for life. Blocks are wide enough for eight images and effects."""
    if key in registry['skins']:
        return registry['skins'][key]
    if key == MAGNUM_KEY:
        ids = dict(MAGNUM_IDS)
    else:
        # Removed skins keep their ids reserved (registry 'retired'): saved outfits may still name them.
        taken = list(registry['skins'].values()) + list(registry.get('retired', {}).values())
        index = 1 + max([0] + [s['index'] for s in taken])
        if effect_count > 8:
            raise ValueError('Custom skin has more material effects than its id block')
        ids = {'index': index, 'reward': 20200 + index * 2, 'recipe': 20201 + index * 2,
               'number': 60 + index, 'imageSet': 30100 + index, 'imageBase': 50100 + index * 8,
               'effectBase': 9100 + index * 8, 'shaderGroup': 40001 + index}
    registry['skins'][key] = ids
    return ids


def _swap(temporary, folder):
    """Move `temporary` into place as `folder`, without a window where neither exists.

    The old `rmtree(folder); temporary.replace(folder)` lost data twice: on Windows a directory
    rename fails if the target still exists, and a file handle or scanner holding the tree for a
    moment after rmtree is enough. Both times it left `<key>.tmp` orphaned and the real folder
    gone. Here the existing tree is renamed aside first, so a failure leaves something to recover
    from, and the retired copy is only deleted once the new one is in place.
    """
    retired = folder.with_name(folder.name + '.retired')
    if retired.exists():
        shutil.rmtree(retired, ignore_errors=True)
    if folder.exists():
        for attempt in range(10):
            try:
                folder.replace(retired)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise OSError('Could not move the existing skin folder aside: ' + str(folder))
    try:
        temporary.replace(folder)
    except OSError:
        if retired.exists():            # put it back rather than leaving nothing
            retired.replace(folder)
        raise
    shutil.rmtree(retired, ignore_errors=True)


def _store(key, entry, images, image_set, mappings, effects, icons, provenance, fit_magnum=False):
    folder = LIBRARY / key
    temporary = LIBRARY / (key + '.tmp')
    if temporary.exists():
        shutil.rmtree(temporary)
    (temporary / 'files').mkdir(parents=True)
    for name, data in icons.items():
        if not SAFE_FILE.match(name) or not data.startswith(b'DDS '):
            raise ValueError('Invalid custom icon: ' + name)
        (temporary / 'files' / name).write_bytes(data)
    root = ET.Element('ActorModelMaterialDefinitions')
    for effect in effects:
        root.append(copy.deepcopy(effect))
    (temporary / 'effects.xml').write_bytes(ET.tostring(root, encoding='utf8'))
    (temporary / 'skin.json').write_text(json.dumps({'version': 1, 'key': key, 'entry': entry,
        'images': images, 'imageSet': image_set, 'mappings': mappings, 'fitMagnumEffect': fit_magnum,
        'effects': [int(e.get('id')) for e in effects], 'provenance': provenance}, indent=1) + '\n')
    _swap(temporary, folder)


def _effect_ids(entry):
    # An animated effect is optional: a skin without one lists no effect ids.
    ids = [entry.get('material_effect_id')] + [r.get('material_effect_id') for r in entry.get('region_effects') or []]
    return [i for i in ids if i]


def import_build(root, only=None):
    """Copy the skins of a devhub build into the library. Returns the imported keys.

    `only`: names or key fragments to import; the hub builds every draft (transfer experiments
    included), so this picks the finished skins out of it. Default: every entry."""
    root = Path(root).resolve()
    manifest = json.loads((root / 'server_items.json').read_text(encoding='utf-8'))
    if only:
        wanted_names = [w.lower() for w in only]
        manifest = [e for e in manifest if any(w == (e.get('name') or '').strip().lower()
                                                or w in (e.get('material_effect_name') or '').lower() for w in wanted_names)]
        if not manifest:
            raise ValueError('No build entry matches ' + ', '.join(only))
    files, archive = root / 'files', root / 'zz_custom_skins_x64_0.pack2'
    pack = _pack()
    packed = {r[0]: r for r in pack['index'](archive)[1]}
    # The loose files and the archive must describe the same build.
    for f in files.iterdir():
        if f.is_file():
            row = packed.get(pack['name_hash'](f.name))
            if row is None or pack['decode'](pack['stored'](archive, row)) != f.read_bytes():
                raise ValueError('Custom pack/loose-file mismatch: ' + f.name)
    tables = {name: _table((files / name).read_bytes())[2] for name, _ in IMAGE_TABLES}
    effects = {int(e.get('id')): e for e in ET.fromstring((files / XML_NAME).read_bytes()) if e.get('id')}
    registry, keys = load_registry(), []
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    for entry in manifest:
        # The key is the effect name when the skin has an animated effect; without one (an effect
        # is optional) it is made from the skin's name, the same rule skin_manager.entry_key uses.
        key = entry.get('material_effect_name') or ''
        if not re.fullmatch(r'Skin_Custom_[A-Za-z0-9_]{1,80}', key):
            slug = re.sub(r'[^A-Za-z0-9]', '', (entry.get('name') or '').strip())[:60] or 'Skin'
            key = f"Skin_Custom_{slug}_{hashlib.sha1((entry.get('name') or '').strip().encode()).hexdigest()[:12]}"
            entry = dict(entry, material_effect_name=key, material_effect_id=0)
        mappings = [r for r in tables['ImageSetMappings.txt'] if int(r['IMAGE_SET_ID']) == entry['image_set_id']]
        image_ids = {int(r['IMAGE_ID']) for r in mappings}
        images = [r for r in tables['Images.txt'] if int(r['ID']) in image_ids]
        image_set = [r for r in tables['ImageSets.txt'] if int(r['ID']) == entry['image_set_id']]
        if len(image_set) != 1 or not mappings or len(images) != len(image_ids) or len(images) > 8:
            raise ValueError('Incomplete custom image rows: ' + entry['name'])
        wanted = _effect_ids(entry)
        if any(i not in effects for i in wanted):
            raise ValueError('Missing custom material effect: ' + entry['name'])
        icons = {}
        for name in sorted({r['FILE_NAME'] for r in images} | set(entry.get('icon_files', []))):
            if Path(name).name != name:
                raise ValueError('Invalid custom icon path')
            icons[name] = (files / name).read_bytes()
        ids = allocate(registry, key, len(wanted))
        # The hub marks a skin that repaints an existing one ("Fix this skin"). A build that says
        # nothing either way (older hubs) leaves a --fix made on the command line alone.
        if 'fixes_item_id' in entry:
            if entry['fixes_item_id']:
                ids['fixes'] = int(entry['fixes_item_id'])
            else:
                ids.pop('fixes', None)
        _store(key, entry, images, image_set[0], mappings, [effects[i] for i in wanted], icons,
               {'root': str(root), 'archiveSha256': sha})
        keys.append(key)
    save_registry(registry)
    return keys


def recover_magnum(installed_pack, install_manifest):
    """Rebuild the Lightning Magnum's library entry from the client it is installed in.

    Its devhub build was overwritten, but the installed pack still holds its icon, image rows and
    material effects, and the install manifest recorded its region colours.
    """
    registry = load_registry()
    if MAGNUM_KEY in registry['skins'] and (LIBRARY / MAGNUM_KEY / 'skin.json').exists():
        return False
    report = json.loads(Path(install_manifest).read_text())['wardrobe']
    source = report.get('customSource') or {}
    item = next((i for i in report['items'] if i['reward'] == MAGNUM_IDS['reward']), None)
    if item is None or item['prototype'] != 1718 or not source.get('regionEffects'):
        raise ValueError('The installed client does not carry the Lightning Magnum')
    pack = _pack()
    rows = {r[0]: r for r in pack['index'](Path(installed_pack))[1]}

    def asset(name):
        return pack['decode'](pack['stored'](Path(installed_pack), rows[pack['name_hash'](name)]))
    mappings = [r for r in _table(asset('ImageSetMappings.txt'))[2] if int(r['IMAGE_SET_ID']) == item['imageSet']]
    image_ids = {int(r['IMAGE_ID']) for r in mappings}
    images = [r for r in _table(asset('Images.txt'))[2] if int(r['ID']) in image_ids]
    image_set = [r for r in _table(asset('ImageSets.txt'))[2] if int(r['ID']) == item['imageSet']]
    if len(image_set) != 1 or not images:
        raise ValueError('Installed Magnum image rows are missing')
    entry = {'name': item['name'], 'item_id': MAGNUM_IDS['reward'], 'base_item_id': 1718,
             'image_set_id': item['imageSet'], 'material_effect_id': item['materialEffect'],
             'material_effect_name': MAGNUM_KEY, 'actor': item['model'].lower(),
             'icon_files': sorted({r['FILE_NAME'] for r in images}),
             'region_effects': source['regionEffects']}
    installed = {int(e.get('id')): e for e in ET.fromstring(asset(XML_NAME)) if e.get('id')}
    wanted = _effect_ids(entry)
    if any(i not in installed for i in wanted):
        raise ValueError('Installed Magnum material effects are missing')
    icons = {name: asset(name) for name in entry['icon_files']}
    allocate(registry, MAGNUM_KEY, len(wanted))
    _store(MAGNUM_KEY, entry, images, image_set[0], mappings, [installed[i] for i in wanted], icons,
           {'recoveredFrom': str(installed_pack), 'originalArchiveSha256': source.get('archiveSha256')},
           fit_magnum=True)
    save_registry(registry)
    return True


def skins():
    """Every library skin with its allocated ids and id remapping, in allocation order."""
    registry, result = load_registry(), []
    for key, ids in sorted(registry['skins'].items(), key=lambda kv: kv[1]['index']):
        folder = LIBRARY / key
        record = json.loads((folder / 'skin.json').read_text())
        if record.get('version') != 1 or record.get('key') != key:
            raise ValueError('Damaged custom skin record: ' + key)
        # The Magnum keeps the ids it was installed with; later skins move into their own block.
        effect_map = ({i: i for i in record['effects']} if key == MAGNUM_KEY else
                      {old: ids['effectBase'] + n for n, old in enumerate(record['effects'])})
        image_map = {int(r['ID']): ids['imageBase'] + n for n, r in enumerate(record['images'])}
        # A build re-import overwrites skin.json, so anything meant to survive one lives in the
        # registry. Region colours do: they are a deliberate choice about how a painted paint mask
        # is coloured, not something the build knows about.
        override = ids.get('regionColours')
        if override:
            record['entry']['region_effects'] = [{'region': r, 'color': c}
                                                 for r, c in sorted(override.items())]
        result.append({'key': key, 'ids': ids, 'record': record, 'folder': folder,
                       'effectMap': effect_map, 'imageMap': image_map,
                       'effects': game_masks(list(ET.fromstring((folder / 'effects.xml').read_bytes())))})
    return result


# Masks the Skin Maker drew in UV space (Finish_*_Animation.dds, AnimMask_*). The game samples a
# finish mask at the model's projected position, not its UVs (Character.fxo Multiscroll, decoded
# 2026-09-25): with the zero scale these carry, every pixel reads the texel at (0,0) - black - and
# the animation vanishes. Skins exported before skin_finish stopped making them (older .zips) still
# have them, so they are swapped for the whole-model mask here, when the skin goes into the game.
UV_MASK = re.compile(r'^(Finish_[0-9a-f]{12}_Animation|AnimMask_\w+)\.dds$', re.I)


def game_masks(effects):
    for effect in effects:
        values = {p.get('name'): p for p in effect.iter('Parameter')}
        mask, scale = values.get('maskTexture'), values.get('maskScaleOffset')
        flat = scale is None or all(abs(float(v)) < 1e-6 for v in scale.get('value', '0').split()[:2])
        if mask is not None and UV_MASK.match(mask.get('value', '')) and flat:
            mask.set('value', 'White_Mask.dds')
    return effects


def _model_key(model):
    # Compare models without gender: tables spell it Survivormale_, SurvivorFemale_ or <gender>.
    value = (model or '').lower()
    # The local client may already have been rebased to the 2016/17 actor while
    # an imported skin record still carries the later actor name. Treat those
    # names as the same weapon family when finding its customization category.
    value = {
        'weapons_ar15_3p.adr': 'weapons_m16a4_3p.adr',
        'weapons_riotshotgun_3p.adr': 'weapons_pumpshotgun01_3p.adr',
        'weapons_magnum_3p.adr': 'weapons_pistol_44magnum01_3p.adr',
        'weapons_m40sniper_3p.adr': 'weapon_m24_3p.adr',
        'weapons_m9_3p.adr': 'weapons_m9auto_3p.adr',
        'weapons_ak47_3p.adr': 'weapons_ak47legacy_3p.adr',
    }.get(value, value)
    return re.sub(r'^survivor(male|female|<gender>)_', 'survivor*_', value)


def prototype_for(entry, by_id, input_groups):
    """The menu category a skin belongs to: (prototype id, how it was chosen).

    The skin's MODEL decides, not the builder's base item. The Golden Pumpkin Helmet was built on
    base 4951, a Face-slot bandana, which filed a Head-slot pumpkin mask under bandanas; the game's
    own pumpkin masks (2748, 3739) sit in the head-mask category. The base item is only trusted
    when it carries the same model, or when nothing else shares the model.
    """
    one = lambda item: len(input_groups.get(item, ())) == 1
    base, actor = entry['base_item_id'], _model_key(entry['actor'])
    if base in by_id and one(base) and _model_key(by_id[base].get('MODEL_NAME')) == actor:
        return base, 'base item'
    shared = sorted(i for i, r in by_id.items() if _model_key(r.get('MODEL_NAME')) == actor and one(i))
    if shared:
        return shared[0], 'item sharing the actor model'
    if base in by_id and one(base) and not by_id[base].get('MODEL_NAME'):
        return base, 'base item'
    fallback = CATEGORY_PROTOTYPE.get(entry['actor'].lower())
    if fallback in by_id and one(fallback):
        return fallback, 'category table'
    raise ValueError('No skin category accepts ' + entry['name'])


def supersede(old, new):
    """A rebuilt skin takes over the entry it replaces.

    The devhub derives a skin's key from its name, so renaming a skin there produces a new key
    for the same artwork. Importing that as-is lists the skin twice and orphans whatever saved
    outfits chose. The new key inherits the old one's ids and display text; the old files are
    kept under _retired/ rather than deleted.
    """
    registry = load_registry()
    if old not in registry['skins']:
        raise ValueError('Unknown custom skin: ' + old)
    if new in registry['skins']:
        raise ValueError('Replacement key is already registered: ' + new)
    if old == MAGNUM_KEY:
        raise ValueError('The recovered Magnum keeps its own key')
    if not re.fullmatch(r'Skin_Custom_[A-Za-z0-9_]{1,80}', new):
        raise ValueError('Invalid custom skin key')
    registry['skins'][new] = registry['skins'].pop(old)
    registry['skins'][new]['supersedes'] = registry['skins'][new].get('supersedes', []) + [old]
    folder = LIBRARY / old
    if folder.exists():
        retired = LIBRARY / '_retired'
        retired.mkdir(parents=True, exist_ok=True)
        target = retired / old
        if target.exists():
            shutil.rmtree(target)
        folder.replace(target)
    save_registry(registry)
    return registry['skins'][new]


def _find(registry, key):
    if key in registry['skins']:
        return key
    matches = [k for k in registry['skins'] if key.lower() in k.lower()]
    if len(matches) != 1:
        raise ValueError('Unknown or ambiguous custom skin: ' + key)
    return matches[0]


def set_fix(key, item=None):
    """Make a library skin repaint an existing menu skin instead of adding a new one.

    `item` is the existing skin's item (a conversion's REWARD_ITEM_ID, e.g. 4033 for an AK skin);
    it defaults to the item the skin was built on in the devhub. The fixed item keeps its id, name,
    icon, rarity and menu slot, so saved outfits keep it; only its model, textures, colours and
    effect become this skin's. `item=0` turns fixing off again (the skin becomes a new item)."""
    registry = load_registry()
    key = _find(registry, key)
    if key == MAGNUM_KEY:
        raise ValueError('The recovered Magnum is its own item')
    ids = registry['skins'][key]
    if item is None:
        record = json.loads((LIBRARY / key / 'skin.json').read_text())
        item = record['entry'].get('base_item_id')
        if not item:
            raise ValueError(key + ' does not record the skin it was built from; pass the item id')
    others = [k for k, v in registry['skins'].items() if k != key and item and v.get('fixes') == int(item)]
    if others:
        raise ValueError(f'Item {item} is already fixed by {others[0]}')
    if item:
        ids['fixes'] = int(item)
    else:
        ids.pop('fixes', None)
    save_registry(registry)
    return key, ids.get('fixes')


def set_display(key, name=None, description=None, rarity=None):
    """Menu name, the line under it and the rarity tier. Kept in the registry so a re-import
    cannot lose them. The screen prints the rarity label after the name, so a name that ends in
    "- Ultra Rare" comes out as "... - Ultra Rare - Ultra Rare"."""
    registry = load_registry()
    if key not in registry['skins']:
        matches = [k for k in registry['skins'] if key.lower() in k.lower()]
        if len(matches) != 1:
            raise ValueError('Unknown or ambiguous custom skin: ' + key)
        key = matches[0]
    display = dict(registry['skins'][key].get('display') or {})
    for field, value in (('name', name), ('description', description)):
        if value is None:
            continue
        # Table cells are caret separated and locale records are tab separated, one per line.
        if not value.strip() or len(value) > 80 or any(ord(c) < 32 or c == '^' for c in value):
            raise ValueError('Invalid display ' + field)
        display[field] = value.strip()
    if rarity is not None:
        if int(rarity) not in RARITIES:
            raise ValueError('Unknown rarity tier: ' + str(rarity))
        display['rarity'] = int(rarity)
    registry['skins'][key]['display'] = display
    save_registry(registry)
    return key, display


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--import-build', type=Path, help='devhub build/skins directory to import')
    parser.add_argument('--only', nargs='+', metavar='NAME', help='with --import-build: just these skins (name or key part)')
    parser.add_argument('--recover-magnum', type=Path, help='client root holding the installed Magnum')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--supersede', nargs=2, metavar=('OLD', 'NEW'), help='a rebuilt skin takes over an existing entry')
    parser.add_argument('--set-display', metavar='KEY', help='skin key (or unique part of it) to rename')
    parser.add_argument('--name')
    parser.add_argument('--description', help='line shown under the name')
    parser.add_argument('--rarity', type=int, help='0 standard, 7 rare, 8 yellow/gold, 12 legendary')
    parser.add_argument('--fix', nargs='+', metavar=('KEY', 'ITEM'),
                        help='repaint an existing skin item (default: the one the skin was built on) instead of adding a new one')
    parser.add_argument('--unfix', metavar='KEY', help='make a fixing skin its own new item again')
    arguments = parser.parse_args()
    if arguments.recover_magnum:
        overlay = arguments.recover_magnum / 'PreviewAssets'
        print(json.dumps({'magnumRecovered': recover_magnum(overlay / 'data_x64_0.pack2', overlay / 'preview-model-manifest.json')}))
    if arguments.supersede:
        print(json.dumps({'superseded': arguments.supersede[0], 'ids': supersede(*arguments.supersede)}))
    if arguments.import_build:
        print(json.dumps({'imported': import_build(arguments.import_build, arguments.only)}))
    if arguments.set_display:
        print(json.dumps(dict(zip(('key', 'display'), set_display(arguments.set_display, arguments.name, arguments.description, arguments.rarity)))))
    if arguments.fix:
        if len(arguments.fix) > 2:
            parser.error('--fix takes KEY and an optional ITEM')
        key, item = set_fix(arguments.fix[0], int(arguments.fix[1]) if len(arguments.fix) > 1 else None)
        print(json.dumps({'key': key, 'fixes': item}))
    if arguments.unfix:
        print(json.dumps(dict(zip(('key', 'fixes'), set_fix(arguments.unfix, 0)))))
    if arguments.list:
        for skin in skins():
            print(json.dumps({'key': skin['key'], 'name': skin['record']['entry']['name'], **skin['ids']}))
