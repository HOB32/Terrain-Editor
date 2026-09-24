"""Discover installed actors and verified references from local appearance data."""
from collections import defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import zlib

from .packs import basename, name_hash
from .localization import Labels

SERVER_DATA_FILES = ('sampleData/dynamicappearance.json', 'dataSources/ServerItemDefinitions.json', 'dataSources/Models.json')


def find_server_data():
    """The emulator's data/2016 folder (appearance mappings) on this PC, or None.

    It was a fixed path on the machine the hub was written on, so every other
    PC silently lost all cosmetic variants. H1Z1_SERVER_DATA wins; otherwise
    the emulator checkout is looked for beside this project and in the usual
    project folders, under either of its names.
    """
    import os
    here = Path(__file__).resolve().parent.parent
    explicit = os.environ.get('H1Z1_SERVER_DATA')
    candidates = [Path(explicit)] if explicit else []
    parents = [here.parent, Path.home()/'Projects', Path.home()/'Desktop'/'Projects',
               Path.home()/'OneDrive'/'Desktop'/'Projects', Path.home()/'OneDrive'/'Projects', Path.home()]
    parents += [Path(f'{d}:/') for d in 'CDEFG'] + [Path(f'{d}:/Projects') for d in 'CDEFG']
    for parent in parents:
        for repo in ('local-test-h1z1', 'h1z1-server', 'server'):
            candidates += [parent/repo/'data'/'2016', parent/repo/'node_modules'/'h1z1-server'/'data'/'2016']
    for folder in candidates:
        try:
            if all((folder/f).is_file() for f in SERVER_DATA_FILES):
                return folder
        except OSError:
            continue
    return None


DEFAULT_SERVER_DATA = find_server_data() or Path.home()/'Projects'/'local-test-h1z1'/'data'/'2016'
SPECIAL = {'daybreak eyepatch', 'black eyepatch', 'blue flower shemagh',
           'holiday elf ears helmet', 'racing shorts', 'tan shorts', 'daybreak logo tee'}
FILE_PATTERN = re.compile(rb'[A-Za-z0-9_./\\<>-]{2,160}\.(?:adr|dme|dma|dds|txt|xml|apx|cdt|mrn)\b', re.I)

# Curated discoveries from this installation; these labels do not imply rarity,
# release history, or developer entitlement. Keep exact source filenames.
GEM_ACTORS = {
    'SurvivorFemale_Back_Backpack_Dinosaur.adr': ('Dinosaur backpack - Female', 'A separate backpack mesh omitted from Models.txt. Search Dinosaur for both body fits.'),
    'SurvivorMale_Back_Backpack_Dinosaur.adr': ('Dinosaur backpack - Male', 'The male body fit of the recovered dinosaur backpack.'),
    'SurvivorFemale_Armor_Craftable.adr': ('Craftable armour - Female', 'Wood and metal armour geometry. A survival-themed candidate, with historical origin unconfirmed.'),
    'SurvivorMale_Armor_Craftablel.adr': ('Craftable armour - Male', 'Matching male armour; the trailing l in Craftablel is the original packed filename.'),
    'SurvivorFemale_Head_Helmet_HardlineV2.adr': ('Hardline V2 helmet - Female', 'Part of a larger recovered set. Search HardlineV2 in All models for jackets, gloves, boots, pants and backpacks.'),
    'SurvivorFemale_Chest_Shirt_Reaver.adr': ('Reaver shirt - Female', 'A recovered clothing piece. Search Reaver in All models for related clothing and unrelated props sharing the name.'),
    'AimDummy_Max_Standing_Hologram.adr': ('MAX hologram target', 'An unusual standing target mesh. Some material references are absent; the viewer does not reproduce its hologram shader.'),
    'AimDummy_HeavyAssault_RifleKneelShoot_Hologram.adr': ('Kneeling hologram target', 'A detailed static target pose. One normal-map reference is absent, and the hologram shader is not reproduced.'),
    'BeachBall.adr': ('Beach ball', 'A small recovered prop. Geometry and base colour preview, but its external DMA reference is absent.'),
    'Common_TestRoom_ColorChart_Cube.adr': ('Colour-chart test cube', 'A development reference mesh useful for studying texture mapping; filename-based classification.'),
    'Common_Props_TestPhysics_Cube.adr': ('Physics test cube', 'A simple development mesh useful as a scale reference. The preview does not simulate physics.'),
    'Common_DPO_StaticVehicle_Reaver.adr': ('Reaver static vehicle prop', 'A large four-mesh vehicle prop. Its collision reference is absent; the model alone does not make it driveable.'),
}
GEM_ACTORS = {name.lower(): details for name, details in GEM_ACTORS.items()}

# Whole outfit families, rather than isolated sample pieces.
for stem, label in {
    'Armor_TactVest_HardineV2': 'Hardline V2 tactical vest',
    'Back_Backpack_HardlineV2': 'Hardline V2 backpack',
    'Chest_Jacket_HardlineV2': 'Hardline V2 jacket',
    'Feet_Boots_HardlineV2': 'Hardline V2 boots',
    'Hands_TactGloves_HardlineV2': 'Hardline V2 gloves',
    'Head_Helmet_HardlineV2': 'Hardline V2 helmet',
    'Legs_TactPants_HardlineV2': 'Hardline V2 pants',
    'Chest_Vest_GQ': 'GQ waistcoat', 'Feet_LeatherShoes_GQ': 'GQ leather shoes',
    'Head_FlatCap_GQ': 'GQ flat cap', 'Legs_Pants_GQ': 'GQ trousers',
    'Face_NeckWarmer': 'Neck warmer',
    'Face_Goggles_NightVision': 'Night-vision goggles',
    'Face_Goggles_Tactical': 'Tactical goggles',
}.items():
    for gender in ('Male', 'Female'):
        note = 'Recovered wearable omitted from Models.txt. Geometry comparison found no matching listed character mesh.'
        if 'Goggles' in stem:
            note += ' It has a direct client item reference; it is not evidence of an unreleased item.'
        else:
            note += ' No direct client MODEL_NAME link or loaded appearance mapping was found in the audit; live availability is unknown.'
        GEM_ACTORS[f'Survivor{gender}_{stem}.adr'.lower()] = (f'{label} - {gender}', note)
for gender in ('Male', 'Female'):
    GEM_ACTORS[f'Survivor{gender}_Eyes_Glasses_3D.adr'.lower()] = (
        f'3D glasses - {gender}', 'Installed glasses geometry using the Universal glasses texture. No dedicated appearance mapping was found; this is the base model, without an invented lens tint.')
    GEM_ACTORS[f'Survivor{gender}_Head_Helmet_Watermelon.adr'.lower()] = (
        f'Watermelon helmet base - {gender}', 'The dedicated helmet mesh. Search Tactical Watermelon Helmet for the mapped cosmetic appearance, item 6713 / shader 2718.')
    GEM_ACTORS[f'Suvivor{gender}_Head_Helmet_FuturisticRoundEyes.adr'.lower()] = (
        f'Round-eye futuristic helmet - {gender}', 'An unlisted helmet under the original misspelling Suvivor. No matching registered character mesh was found in the geometry audit.')
GEM_ACTORS['survivorfemale_hair_longwavy.adr'] = ('Long wavy hair - Female', 'An unlisted hairstyle with distinct geometry and available texture references.')
GEM_ACTORS['survivorfemale_hair_shortbunbangs.adr'] = ('Short bun with bangs - Female', 'An unlisted hairstyle with distinct geometry and available texture references.')
GEM_ACTORS['vehicle_common_mountainbike01.adr'] = ('Mountain bike', 'Recovered bicycle geometry. This discovery does not include rideable-vehicle logic.')
GEM_ACTORS['weapons_ak47_reflex.adr'] = ('AK-47 with reflex sight', 'Unlisted weapon geometry with a reflex sight. No direct client item MODEL_NAME link was found.')
GEM_ACTORS['weapons_ar15_reflex.adr'] = ('AR-15 with reflex sight', 'Unlisted weapon geometry with a reflex sight. No direct client item MODEL_NAME link was found.')
GEM_ACTORS['weapons_attachments_suppressor_001.adr'] = ('Suppressor attachment', 'Separate unlisted attachment geometry; weapon attachment behaviour is not included.')
GEM_ACTORS['weapons_m9auto.adr'] = ('M9 Auto', 'An unlisted pistol mesh distinct from the registered weapon meshes parsed in the audit.')


def mark_hidden_gems(rows):
    for row in rows:
        if not row['available']:
            continue
        if row['kind'] != 'skin' and row['name'].lower() in GEM_ACTORS:
            row['displayName'], row['discoveryNote'] = GEM_ACTORS[row['name'].lower()]
        elif row['kind'] == 'skin' and row['itemId'] == '2577' and row['shaderGroup'] == 150:
            row['discoveryNote'] = 'Daybreak decal and red tint on shared eyepatch geometry. This appearance needs its shader parameters as well as the model.'
        elif row['kind'] == 'skin' and row['itemId'] in ('6713', '7148', '7151', '7152', '7155'):
            row['discoveryNote'] = 'Recovered named appearance linked to installed item/model records. The source catalogue icon is authoritative for its intended look; the 3D material is approximate.'
        else:
            continue
        row['tags'].append('Hidden gems')
        if row['kind'] == 'recovered' and re.match(r'^su[r]?vivor', row['name'], re.I):
            row['tags'].append('Unlisted wearables')
        if row['kind'] == 'skin' and row['itemId'] in ('7148', '7151', '7152', '7155'):
            row['tags'].append('Showdown Season 3')


def expand_names(packs, names):
    """Find additional ADRs/geometry from real DDS/DME stems; hash-verify each."""
    result = dict(names)
    for name in names.values():
        if not name.lower().endswith(('.dds', '.dme', '.dma', '.adr')):
            continue
        stem = re.sub(r'\.(dds|dme|dma|adr)$', '', name, flags=re.I)
        stem = re.sub(r'_(?:LOD\d+|C|D|DS|N|S|M|TM|TintMask)$', '', stem, flags=re.I)
        stems = {stem, stem.replace('Female', 'Male'), stem.replace('Male', 'Female')}
        for s in list(stems):
            stems.update((s.replace('Suvivor', 'Survivor'), s.replace('Survivor', 'Suvivor')))
        for s in stems:
            for suffix in ('.adr', '.dme', '_LOD0.dme'):
                candidate = s+suffix
                try:
                    key = f'{name_hash(candidate):016x}'
                except UnicodeError:
                    continue
                if key not in result and packs.find(candidate):
                    result[key] = candidate
    return result


def table(packs, name):
    if not packs.find(name):
        return []
    lines = packs.read(name).decode('utf-8-sig').splitlines()
    lines = [line for line in lines if line.strip()]
    if not lines:
        return []
    fields = [field.lstrip('#*') for field in lines[0].split('^')]
    return list(csv.DictReader(lines[1:], fieldnames=fields, delimiter='^'))


def appearance_icon(packs, model_name, group_id, fallback=None):
    # Image-set IDs can be stale. Prefer a hash-verified filename that includes
    # this exact actor stem and shader group, including the male shared icon.
    stem = re.sub(r'\.adr$', '', model_name, flags=re.I)
    stems = [stem, stem.replace('Female', 'Male')]
    stems += [re.sub(r'_(?:3P|OnGround)$', '', s, flags=re.I) for s in stems]
    for s in dict.fromkeys(stems):
        for prefix in ('Icon_Wear_', 'Icon_'):
            candidate = f'{prefix}{s}_{group_id}.dds'
            if packs.find(candidate):
                return candidate
    return fallback


# Vehicle skins are client items of their own kind: CODE_FACTORY_NAME
# VehicleSkinShaderParameterGroupId, the shader group in PARAM1, and nothing
# else - no MODEL_NAME, no item class, no ITEM_APPEARANCE record, and no table
# anywhere that says which vehicle a skin is for. The game never needs one: the
# server sends the group id with the vehicle it spawns. So the vehicle is read
# from what the player sees, in order of trust: the item's name ("Patriotic
# Offroader"), then its icon file, then the pattern mask its group names. The
# name outranks the icon because two ATV skins ship with icons FILED as
# Icon_OffRoader_* that nevertheless picture an ATV.
#
# Each family lists its actors in order of preference. The first is the one the
# game spawns and the one these skins were authored on: the older
# Common_OffRoader / Common_PickupTruck bodies have no tint parameters and a
# different decal unwrap, so a skin's decal lands on nothing there, and the
# Vehicle_*01 twins are the same meshes but have no Models.txt row. A twin is
# listed only where its normal map is byte-identical to the spawned actor's:
# Vehicle_PickupTruck01 is NOT, its red and blue channels are plain normal data
# rather than tint controls, so a skin would flood its tyres and trim.
VEHICLE_SKIN_FACTORY = 'VehicleSkinShaderParameterGroupId'
VEHICLE_FAMILIES = (
    ('Offroader', r'off[\s-]?roader$', r'^icon_(vehicle_)?offroader', r'^vehicle_offroader',
     ('Common_OffRoader_Tintable.adr', 'Vehicle_OffRoader01.adr')),
    ('Pickup Truck', r'pick[\s-]?up(\s+truck)?$|\btruck$', r'^icon_vehicle_(common_)?(pickuptruck|truck)', r'^vehicle_(common_)?pickuptruck',
     ('Vehicle_Common_PickupTruck_Tintable.adr',)),
    ('ATV', r'\batv$', r'^icon_vehicle_atv', r'^vehicle_(common_)?atv',
     ('Vehicle_Common_ATV01.adr', 'Vehicle_ATV01.adr')),
    ('Police Car', r'police\s+car$', r'^icon_vehicle_police_?car', r'^vehicle_police_?car',
     ('Common_Vehicle_PoliceCar_Tintable_01.adr', 'Common_Vehicle_PoliceCar01.adr', 'Vehicle_PoliceCar01.adr')),
    ('Sedan', r'\bsedan$', r'^icon_vehicle_sedan', r'^vehicle_sedan',
     ('Vehicle_Sedan01.adr', 'Vehicle_Sedan02.adr')),
    ('ARV', r'\barv$', r'^icon_vehicle_arv', r'^vehicle_arv',
     ('Vehicle_ARV01.adr', 'Vehicle_ARV02.adr')),
    ('Racer', r'\bracer$', r'^icon_vehicle_devil', r'^vehicle_devil',
     ('Vehicle_Devil01.adr',)),
    ('Parachute', r'parachute$', r'^icon_vehicle_parachute', r'^vehicle_parachute',
     ('Common_Parachute01.adr', 'Vehicle_Parachute01.adr')),
)


def vehicle_family(label, icon='', pattern_mask=''):
    """(family, actors, which evidence decided it) for a vehicle skin, or None."""
    for evidence, text, column in (('item name', label, 1), ('icon file', icon, 2), ('pattern mask', pattern_mask, 3)):
        text = basename(text or '').strip()
        for family in VEHICLE_FAMILIES:
            if text and re.search(family[column], text, re.I):
                return family[0], family[4], evidence
    return None


def shipped_texture(packs, name):
    """The file a shader group's texture name resolves to in these packs, or None.

    Groups authored early name the engine's built-in defaults by their source
    path, X:/ND/Main/Art/Shaders/DefaultTextures/white.tga. The client ships
    those defaults as DDS - white.dds, black.dds, grey.dds - and only some of
    the TGAs at all (white.tga is there, black.tga is not). Every reader here
    decodes DDS, so a .tga name resolves to its DDS sibling: the same flat
    colour, in the format that can be read.
    """
    name = basename(name or '')
    if not name:
        return None
    if name.lower().endswith('.tga'):
        sibling = name[:-4] + '.dds'
        return sibling if packs.find(sibling) else None
    return name if packs.find(name) else None


def fingerprint(packs):
    rows = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in getattr(packs, 'archives', sorted(packs.root.glob('*.pack2')))]
    return hashlib.sha256(json.dumps([str(packs.root), rows]).encode()).hexdigest()


def discover(packs, cache):
    # A .pack depot names every entry in its own headers, so there is nothing to
    # recover by scanning content: take the real list instead of guessing at it.
    declared = getattr(packs, 'declared_names', None)
    if declared is not None:
        return declared()
    stamp = fingerprint(packs)
    try:
        saved = json.loads(cache.read_text(encoding='utf-8'))
        if saved.get('version') in (1, 2) and saved.get('fingerprint') == stamp:
            if saved['version'] == 1:
                saved.update(version=2, names=expand_names(packs, saved['names']))
                cache.write_text(json.dumps(saved), encoding='utf-8')
            return saved['names']
    except (OSError, ValueError, KeyError):
        pass
    names = {}
    def add(name):
        name = basename(name)
        if '<gender>' in name:
            for gender in ('Male', 'Female'):
                add(name.replace('<gender>', gender))
            return
        try:
            key = name_hash(name)
        except UnicodeError:
            return
        if key in packs.entries:
            names.setdefault(f'{key:016x}', name)
    groups = defaultdict(list)
    for key, row in packs.entries.items():
        if row.pack.name.startswith(('assets_', 'data_')):
            groups[row.pack].append(row)
    for pack, entries in groups.items():
        with pack.open('rb') as source:
            for row in sorted(entries, key=lambda item: item.offset):
                if row.size > 8*1024*1024:
                    continue
                source.seek(row.offset)
                prefix = source.read(min(768, row.size))
                try:
                    head = zlib.decompressobj(-15).decompress(prefix[10:], 256) if row.flags & 1 else prefix[:256]
                except zlib.error:
                    continue
                if head.startswith((b'DDS ', b'OggS', b'FSB', b'RIFF')):
                    continue
                if not (head.lstrip(b'\xef\xbb\xbf \t\r\n').startswith((b'<', b'#', b'{')) or head.startswith((b'DMOD', b'DMAT'))):
                    continue
                source.seek(row.offset)
                raw = source.read(row.size)
                if row.flags & 1:
                    decoder = zlib.decompressobj(-15)
                    raw = decoder.decompress(raw[10:], 16*1024*1024)
                    if not decoder.eof:
                        continue
                for match in FILE_PATTERN.finditer(raw):
                    add(match.group().decode('ascii'))
        print(f'Asset discovery: {pack.name} — {len(names):,} verified filenames', flush=True)
    names = expand_names(packs, names)
    cache.parent.mkdir(parents=True, exist_ok=True)
    temporary = cache.with_suffix('.tmp')
    temporary.write_text(json.dumps({'version': 2, 'fingerprint': stamp, 'names': names}), encoding='utf-8')
    temporary.replace(cache)
    return names


def category(name):
    name = name.lower()
    if any(s in name for s in ('survivor', 'zombie', 'male_', 'female_')):
        return 'Characters'
    if any(s in name for s in ('weapon', 'weapons', 'ar15', 'ak47', 'shotgun')):
        return 'Weapons'
    if any(s in name for s in ('vehicle', 'offroader', 'policecar', 'pickuptruck', 'parachute')):
        return 'Vehicles'
    return 'Props'


def inferred_tags(name):
    tags = []
    if re.search(r'craftable|makeshift|playerbuilt|zombie|watercollector|animal_|deer_|bear_|wolf_', name, re.I):
        tags.append('Survival / legacy')
    if re.search(r'aimdummy|hologram|materialtest|testroom|testphysics|^helpers_|^invisibletriangle|^fxtest', name, re.I):
        tags.append('Development assets')
    return tags


class Catalog:
    def __init__(self, packs, projects, server_data=DEFAULT_SERVER_DATA, strict_appearances=False):
        self.strict_appearances = strict_appearances
        self.groups = {}
        self.audit = {'warnings': [], 'skippedMappings': [], 'specialCosmetics': []}
        self.rows = packs.models()
        by_model = {row['id']: row for row in self.rows}
        seen = {row['name'].lower() for row in self.rows}
        for row in self.rows:
            row.update(kind='base', tags=inferred_tags(row['name']))
        known = discover(packs, projects / 'discovery.json')
        self.known_names = known
        actors = {name.lower(): name for name in known.values() if name.lower().endswith('.adr')}
        for name in known.values():
            if name.lower().endswith('.dme'):
                candidate = re.sub(r'_LOD\d+$', '', name[:-4], flags=re.I) + '.adr'
                if packs.find(candidate):
                    actors.setdefault(candidate.lower(), candidate)
        for name in sorted(actors.values(), key=str.lower):
            if name.lower() in seen:
                continue
            row = {'id': f'asset:{name_hash(name):016x}', 'name': name, 'description': 'Recovered actor absent from Models.txt',
                   'category': category(name), 'available': True, 'kind': 'recovered',
                   'tags': ['Recovered actors', *inferred_tags(name)]}
            self.rows.append(row)
            seen.add(name.lower())
        self.audit.update(baseRecords=len(by_model), recoveredActors=len(self.rows)-len(by_model),
                          namedAssets=len(known), discoveryScope='Model/text metadata in assets_x64 and data_x64; verified ADR names derived from DME filenames')
        self._appearances(packs, Path(server_data), by_model)
        mark_hidden_gems(self.rows)
        self.audit['hiddenGems'] = sum('Hidden gems' in row['tags'] for row in self.rows)
        self.audit.update(cosmeticVariants=sum(row['kind'] == 'skin' for row in self.rows),
                          distinctCosmeticItems=len({row['itemId'] for row in self.rows if row['kind'] == 'skin'}),
                          legacyAppearanceEntries=sum(bool(row.get('legacyNotes')) for row in self.rows),
                          cosmeticsWithMissingTextures=sum(bool(row.get('missingTextures')) for row in self.rows),
                          totalRecords=len(self.rows), availableRecords=sum(row['available'] for row in self.rows))
        self.audit['limitations'] = [
            'Special cosmetics is a name-based collection, not proof of developer-only entitlement.',
            'Survival / legacy and Development assets include filename-based classifications; provenance is shown per entry.',
            'Appearance mappings come from the local emulator dataset and are checked against installed model names and textures.',
            'Recovered actor presence is verified; not every actor layout is supported by the preview reader.',
            'The scan is not proof that every historical Just Survive asset exists in this Z1BR installation.']
        (projects / 'catalog-audit.json').write_text(json.dumps(self.audit, indent=2), encoding='utf-8')

    def _appearances(self, packs, source, by_model):
        files = [source/f for f in SERVER_DATA_FILES]
        if not all(path.is_file() for path in files):
            self.audit['warnings'].append('Local appearance dataset not found; base and recovered actors are available. Configure --server-data to add cosmetic variants.')
            return
        if any(path.stat().st_size > 250*1024*1024 for path in files):
            raise ValueError('Appearance dataset exceeds supported size')
        dynamic, items, old_models = [json.loads(path.read_text(encoding='utf-8')) for path in files]
        old_models = {str(row['ID']): row['MODEL_FILE_NAME'] for row in old_models}
        current_items = {row['ID']: row for row in table(packs, 'ClientItemDefinitions.txt')}
        labels = Labels(packs.root) if hasattr(packs, 'root') else None
        self.audit.update(installedLabelFile=str(labels.path) if labels else None, recoveredModelMappings=0, resolvedItemLabels=0)
        images = {row['ID']: row['FILE_NAME'] for row in table(packs, 'Images.txt') if 'FILE_NAME' in row}
        image_sets = defaultdict(list)
        for row in table(packs, 'ImageSetMappings.txt'):
            filename = images.get(row.get('IMAGE_ID'))
            if filename and packs.find(filename):
                image_sets[row.get('IMAGE_SET_ID')].append(filename)
        raw_groups = defaultdict(dict)
        for row in dynamic['SHADER_PARAMETER_DEFINITIONS']:
            parameter = row['SHADER_PARAMETER_DATA']
            raw_groups[int(row['ID'])][parameter['SEMANTIC']] = parameter
        seen = set()
        for row in dynamic['ITEM_APPEARANCE_DEFINITIONS']:
            data = row['ITEM_APPEARANCE_DATA']
            model_id, item_id, group_id = str(data['MODEL_ID']), str(data['ITEM_ID']), int(data['SHADER_PARAMETER_GROUP_ID'])
            item = items.get(item_id, {})
            installed_item = current_items.get(item_id)
            current_model = by_model.get(model_id)
            old_name = old_models.get(model_id)
            if self.strict_appearances and not (
                    installed_item and item.get('NAME_ID') and
                    str(item['NAME_ID']) == installed_item.get('NAME_ID') and
                    all(str(item.get(k, '')) == installed_item.get(k, '')
                        for k in ('CODE_FACTORY_NAME', 'ITEM_CLASS', 'PARAM1')) and
                    current_model and old_name and current_model['name'].lower() == old_name.lower()):
                self.audit['skippedMappings'].append({'itemId': item_id, 'modelId': model_id,
                    'reason': 'Legacy source identity not verified by both item name ID and exact model filename'})
                continue
            conflicting_item = bool(item.get('NAME_ID') and installed_item and str(item['NAME_ID']) != installed_item.get('NAME_ID'))
            use_installed = bool(installed_item and not conflicting_item and current_model)
            name = current_model['name'] if use_installed else old_name
            reason = ('Source model-ID mapping absent' if not name else 'Actor file absent from installed packs'
                      if not packs.find(name) else 'Shader parameter group absent' if group_id not in raw_groups else None)
            if reason:
                self.audit['skippedMappings'].append({'itemId': item_id, 'modelId': model_id, 'model': name, 'reason': reason})
                continue
            legacy_reasons = []
            if conflicting_item:
                legacy_reasons.append('Item name ID differs from the current client; label comes from the legacy dataset.')
            if not use_installed and current_model and current_model['name'].lower() != name.lower():
                legacy_reasons.append('Model ID was reassigned; this entry resolves the verified original filename instead.')
            identity = name.lower(), group_id, int(data['GENDER_ID'])
            if identity in seen:
                continue
            seen.add(identity)
            if use_installed and not old_name:
                self.audit['recoveredModelMappings'] += 1
            label_item = installed_item if use_installed else item
            localized = labels.get(label_item.get('NAME_ID')) if labels and label_item else None
            label = str(localized or item.get('NAME') or f'Item {item_id}')
            if localized:
                self.audit['resolvedItemLabels'] += 1
            gender = {1: 'Male', 2: 'Female'}.get(int(data['GENDER_ID']), 'Unisex')
            parameters = raw_groups[group_id]
            textures = sorted({basename(p['TEXTURE_DEFAULT']) for p in parameters.values() if p.get('TEXTURE_DEFAULT')})
            missing = [texture for texture in textures if not packs.find(texture)]
            self.groups[group_id] = parameters
            tags = ['Cosmetic variants', *inferred_tags(name)]
            if legacy_reasons:
                tags += ['Legacy appearances', 'Survival / legacy']
            if label.lower() in SPECIAL:
                tags.append('Special cosmetics')
                self.audit['specialCosmetics'].append({'name': label, 'gender': gender, 'itemId': item_id, 'model': name,
                                                       'shaderGroup': group_id, 'missingTextures': missing})
            if installed_item and installed_item.get('CONTENT_ID') in ('119', '122'):
                tags.append('Just Survive metadata')
            row = {'id': f'skin:{item_id}:{model_id}:{data["GENDER_ID"]}:{group_id}', 'name': name,
                   'displayName': f'{label} · {gender}', 'description': f'{label}; item {item_id}; shader {group_id}',
                   'category': category(name), 'available': True, 'kind': 'skin', 'tags': tags,
                   'itemId': item_id, 'modelId': model_id, 'shaderGroup': group_id, 'gender': gender,
                   'appearanceTextures': textures, 'missingTextures': missing,
                   'icon': appearance_icon(packs, name, group_id, next(iter(image_sets.get(str(label_item.get('IMAGE_SET_ID')), [])), None)),
                   'labelSource': str(labels.path) if localized else str(files[1]),
                   'modelMappingSource': 'Installed Models.txt' if use_installed else str(files[2]),
                   'mappingSource': str(files[0]), 'itemPresentInClientTable': bool(installed_item)}
            row['legacyNotes'] = legacy_reasons
            self.rows.append(row)
        self._vehicle_skins(packs, files, raw_groups, items, current_items, labels, image_sets, by_model)

    def _vehicle_skins(self, packs, files, raw_groups, items, current_items, labels, image_sets, by_model):
        """Vehicle skins: read from the installed item table, not the appearance records.

        ITEM_APPEARANCE_DEFINITIONS has none of them, which is why the library
        showed weapons and clothing only. The link here is the client's own: the
        item row names its shader group in PARAM1. Only the group's parameters
        come from the emulator dataset, keyed by that id.
        """
        model_ids = {row['name'].lower(): row['id'] for row in by_model.values()}
        counts = defaultdict(int)
        for item_id, item in current_items.items():
            if item.get('CODE_FACTORY_NAME') != VEHICLE_SKIN_FACTORY:
                continue
            skipped = lambda reason, **more: self.audit['skippedMappings'].append(
                {'itemId': item_id, 'kind': 'vehicle skin', 'reason': reason, **more})
            try:
                group_id = int(item.get('PARAM1') or 0)
            except ValueError:
                group_id = 0
            if group_id not in raw_groups:
                skipped('Shader parameter group absent', shaderGroup=group_id)
                continue
            recorded = items.get(item_id)
            if recorded and recorded.get('CODE_FACTORY_NAME') != VEHICLE_SKIN_FACTORY:
                # Item ids were reused between builds (5370 is a sedan skin here and
                # something else in the dataset). That is no comment on this item.
                recorded = None
            if recorded and str(recorded.get('PARAM1')) != item.get('PARAM1'):
                # The dataset knows this same skin under another group, so its
                # group ids cannot be trusted to mean what this build means.
                skipped('Shader group differs between this build and the appearance dataset', shaderGroup=group_id)
                continue
            if recorded and str(recorded.get('NAME_ID')) == item.get('NAME_ID'):
                identity = 'Same vehicle skin item, name ID and shader group in this build and the appearance dataset'
            else:
                identity = ('The item table of this build names the shader group; the dataset has no record of the item, '
                            'so the group is matched by id and by every texture it names being in these packs')
            parameters = raw_groups[group_id]
            localized = labels.get(item.get('NAME_ID')) if labels else None
            label = str(localized or (recorded or {}).get('NAME') or f'Item {item_id}').strip()
            icons = image_sets.get(str(item.get('IMAGE_SET_ID')), [])
            mask = parameters.get('PatternTintMask', {}).get('TEXTURE_DEFAULT', '')
            found = vehicle_family(label, icons[0] if icons else '', mask)
            if not found:
                # 3524 and 3525 are the known cases: vehicle paint filed under the
                # names and icons of a T-shirt and a backpack. Their groups ship
                # again, correctly named, as ATV skins, so nothing is lost.
                skipped('Vehicle skin item whose name, icon and pattern mask name no vehicle', shaderGroup=group_id, label=label)
                continue
            family, actors, evidence = found
            name = next((actor for actor in actors if packs.find(actor)), None)
            if not name:
                skipped(f'No {family} actor in these packs', shaderGroup=group_id, label=label)
                continue
            named = sorted({p['TEXTURE_DEFAULT'] for p in parameters.values() if p.get('TEXTURE_DEFAULT')}, key=str.lower)
            textures = sorted({shipped_texture(packs, texture) for texture in named} - {None}, key=str.lower)
            missing = sorted({basename(texture) for texture in named if not shipped_texture(packs, texture)}, key=str.lower)
            if self.strict_appearances and missing and not (recorded and str(recorded.get('NAME_ID')) == item.get('NAME_ID')):
                # An older build is held to proof. With no dataset record of the
                # item, the only evidence that group N means here what it means
                # in the dataset is that this build ships everything it names.
                skipped('Unrecorded vehicle skin whose shader group names textures this build does not ship',
                        shaderGroup=group_id, label=label, missing=missing)
                continue
            self.groups[group_id] = parameters
            counts[family] += 1
            if localized:
                self.audit['resolvedItemLabels'] += 1
            self.rows.append({
                'id': f'skin:{item_id}:{model_ids.get(name.lower(), 0)}:0:{group_id}', 'name': name,
                'displayName': label, 'description': f'{label}; vehicle skin item {item_id}; shader {group_id}',
                'category': 'Vehicles', 'available': True, 'kind': 'skin',
                'tags': ['Cosmetic variants', 'Vehicle skins', family],
                'itemId': item_id, 'modelId': str(model_ids.get(name.lower(), '')), 'shaderGroup': group_id,
                'gender': 'Unisex', 'vehicle': family, 'appearanceTextures': textures, 'missingTextures': missing,
                'icon': next(iter(icons), None),
                'labelSource': str(labels.path) if localized else str(files[1]),
                'modelMappingSource': f'Vehicle read from the {evidence}; the game keeps no item-to-vehicle table',
                'mappingSource': 'Installed ClientItemDefinitions.txt (PARAM1 names the shader group); parameters from ' + str(files[0]),
                'mappingNote': f'Vehicle skin item {item_id} names shader group {group_id} in the installed item table. '
                               f'The game records no vehicle for a skin, so {family} is read from the {evidence}.',
                'identityCheck': identity, 'itemPresentInClientTable': True, 'legacyNotes': []})
        self.audit.update(vehicleSkins=sum(counts.values()), vehicleSkinFamilies=dict(sorted(counts.items())))
