"""Restore verified missing preview model links in the isolated development client.

Only writes below the marked client directory. Original packs are read-only;
unchanged packs are file symlinks, and data_x64_0.pack2 is an independent copy.
The manifest records every changed field and every unresolved model.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from functools import lru_cache
import runpy

POLY = 0x95AC9329AC4BC9B5
TABLE = []
for i in range(256):
    for _ in range(8):
        i = (i >> 1) ^ (POLY if i & 1 else 0)
    TABLE.append(i)


def name_hash(name):
    value = (1 << 64) - 1
    for ch in name.upper().encode('ascii'):
        value = TABLE[(value ^ ch) & 255] ^ (value >> 8)
    return value ^ ((1 << 64) - 1)


def index(pack):
    size = pack.stat().st_size
    with pack.open('rb') as f:
        header = f.read(512)
        if header[:4] != b'PAK\x01':
            raise ValueError('Invalid pack header')
        count = struct.unpack_from('<I', header, 4)[0]
        offset = struct.unpack_from('<Q', header, 16)[0]
        if count > 500000 or offset + count * 32 > size:
            raise ValueError('Invalid pack index')
        f.seek(offset)
        rows = list(struct.iter_unpack('<QQQII', f.read(count * 32)))
        if any(p + n > size for _, p, n, _, _ in rows):
            raise ValueError('Invalid asset bounds')
        return header, rows


def stored(pack, row):
    _, offset, length, _, crc = row
    if length > 32 * 1024 * 1024:
        raise ValueError('Asset exceeds metadata limit')
    with pack.open('rb') as f:
        f.seek(offset)
        raw = f.read(length)
    if zlib.crc32(raw) & 0xffffffff != crc:
        raise ValueError('Asset checksum mismatch')
    return raw


def decode(raw):
    if raw[:4] == b'\xa1\xb2\xc3\xd4':
        size = struct.unpack_from('>I', raw, 4)[0]
        if size > 32 * 1024 * 1024:
            raise ValueError('Expanded asset exceeds limit')
        decoder = zlib.decompressobj()
        value = decoder.decompress(raw[8:], size + 1)
        if not decoder.eof or len(value) != size:
            raise ValueError('Invalid compressed asset')
        return value
    return raw


def table(raw):
    lines = raw.decode('utf8').splitlines()
    header = lines[0][2:].split('^')
    return header, lines, [dict(zip(header, line.split('^'))) for line in lines[1:] if line and not line.startswith('#')]


# The local BR table is newer than the 2016/17 item sheet. It kept the same
# weapon-definition ids, but several records were retargeted at later actors
# (AR15 -> the new AR15 actor, Riot Shotgun -> the newer Riot actor, etc.).
# Use the old item sheet as the authority for the weapon's core behaviour and
# resolve its actor against the installed pack. Some old sheets used the
# singular ``Weapon_`` prefix while the shipped actor is the plural
# ``Weapons_`` spelling; that is a filename alias, not a different model.
LEGACY_WEAPON_FIELDS = (
    'CODE_FACTORY_NAME', 'ITEM_CLASS', 'MODEL_NAME', 'GENDER_USAGE',
    'PARAM1', 'PARAM2', 'PARAM3', 'POWER_RATING', 'BULK',
    'ACTIVE_EQUIP_SLOT_ID', 'PASSIVE_EQUIP_SLOT_ID', 'USE_ITEM_RETICLE_ID',
    'INTERACTION_ANIMATION_ID', 'ITEM_TYPE', 'SKILL_SET_ID', 'DATASHEET_ID',
    'FLAG_CAN_EQUIP', 'FLAG_QUICK_USE', 'CONSUMES_BULK_IN_LOADOUT',
    'PASSIVE_EQUIP_SLOT_GROUP_ID', 'WEAPON_TRAIL_EFFECT_ID',
    'COMPOSITE_EFFECT_ID', 'UI_MODEL_CAMERA_ID', 'OVERRIDE_CAMERA_ID',
)

# These fields belong to the cosmetic recipe/material layer. Copying them
# from a stock 2016 row would erase a local skin's icon, rarity or shader
# group, so the legacy pass deliberately leaves them alone.
LEGACY_COSMETIC_FIELDS = {
    'TEXTURE_ALIAS', 'SHADER_PARAMETER_GROUP_ID', 'OVERLAY_TEXTURE',
    'DECAL_SLOT', 'OVERLAY_ADJUSTMENT', 'OVERRIDE_APPEARANCE',
}


def _weapon_reference(item, reference_items):
    """Find the 2016 record for a current or custom weapon row."""
    if item.get('CODE_FACTORY_NAME') != 'Weapon':
        return None
    exact = reference_items.get(str(item.get('ID')))
    if exact and exact.get('CODE_FACTORY_NAME') == 'Weapon':
        return exact
    item_class, param = item.get('ITEM_CLASS'), item.get('PARAM1')
    if not item_class or param in ('', None):
        return None
    matches = [row for row in reference_items.values()
               if row.get('CODE_FACTORY_NAME') == 'Weapon'
               and str(row.get('ITEM_CLASS')) == str(item_class)
               and str(row.get('PARAM1')) == str(param)]
    return min(matches, key=lambda row: int(row.get('ID', 2**31))) if matches else None


# 2016 sheet actor (lowercase) -> local actor, filled by build() from legacy-actors1315.py. Needed
# where the prefix alias lands on a DIFFERENT model: Weapons_AK47_3P is the 2018 AK in this build.
ACTOR_OVERRIDES = {}


def _legacy_actor(model, asset_exists, model_ok):
    """Return an installed old actor, allowing the historical prefix alias."""
    if not model:
        return None, None
    override = ACTOR_OVERRIDES.get(model.lower())
    if override and asset_exists(override) and model_ok(override):
        return override, 'renamed-old-actor'
    candidates = [model]
    if model.startswith('Weapon_'):
        candidates.append('Weapons_' + model[len('Weapon_'):])
    elif model.startswith('Weapons_'):
        candidates.append('Weapon_' + model[len('Weapons_'):])
    for candidate in candidates:
        if asset_exists(candidate) and model_ok(candidate):
            return candidate, 'exact' if candidate == model else 'prefix-alias'
    return None, None


# Tint textures every weapon material binds; a paint mask other than these is a map of ONE model's
# surface layout (e.g. Weapons_AR15_PM.dds), and a decal is projected onto one model's shape.
GENERIC_TEXTURES = {'', 'white.dds', 'black.dds', 'grey.dds', 'detail_cube.dds', 'white_mask.dds'}


# Guns BR1315 added later versions of (other weapon definitions: event AR-15s, Showdown shotguns...)
# have no 2016 row of their own. They are the same gun, so they take that gun's classic actor.
CLASSIC_FAMILY = {
    'weapons_ar15_3p.adr': 'Weapons_M16A4_3P.adr',
    'weapons_riotshotgun_3p.adr': 'Weapons_PumpShotgun01_3P.adr',
    'weapons_ak47_3p.adr': 'Weapons_AK47Legacy_3P.adr',
    'weapons_magnum_3p.adr': 'Weapons_Pistol_44Magnum01_3P.adr',
    'weapons_m9_3p.adr': 'Weapons_M9Auto_3P.adr',
    'weapons_m40sniper_3p.adr': 'Weapon_M24_3P.adr',
}


def layout_bound_groups(template):
    """Skin colour groups laid out on the model they were authored for: {group id: paint mask}.

    Their pattern regions come from that model's paint mask (e.g. Weapons_AR15_PM.dds, a map of the
    2020 AR-15's surface) and their decal is projected onto its shape. On a classic actor the mask's
    regions land in the wrong places - Rainbow Unicorn AR-15 got black blobs from its third region.
    Such a group gets a one-region mask on the classic actor. Tri-planar pattern skins need nothing."""
    groups = {}
    for row in template['SHADER_PARAMETER_DEFINITIONS']:
        groups.setdefault(row['ID'], {})[row['SHADER_PARAMETER_DATA']['SEMANTIC']] = row['SHADER_PARAMETER_DATA']
    out = {}
    for group_id, params in groups.items():
        on = lambda name: bool(params.get(name, {}).get('BOOLEAN_DEFAULT'))
        mask = str(params.get('PatternTintMask', {}).get('TEXTURE_DEFAULT') or '')
        if (on('ShowPatternTint') and mask.lower() not in GENERIC_TEXTURES) or on('ShowDecalTint'):
            out[group_id] = mask if on('ShowPatternTint') and mask.lower() not in GENERIC_TEXTURES else ''
    return out


def solid_dds(template_1x1, rgb):
    """A 1x1 A8R8G8B8 DDS of one colour, built on the game's own grey.dds header."""
    if len(template_1x1) != 132:
        raise ValueError('Unexpected grey.dds layout')
    r, g, b = rgb
    return template_1x1[:128] + bytes((b, g, r, 255))


# Fill texture per dominant paint-mask region (pattern colour 0/1/2 = mask red/green/blue).
CLASSIC_FILLS = {'R': ('Classic_PatternFill_R.dds', (255, 0, 0)),
                 'G': ('Classic_PatternFill_G.dds', (0, 255, 0)),
                 'B': ('Classic_PatternFill_B.dds', (0, 0, 255))}


def dominant_region(mask_dds):
    """Which pattern region (R/G/B) covers most of a paint mask."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # the hub, for asset_studio
    from asset_studio.textures import decode_dds
    width, height, pixels = decode_dds(mask_dds, 256)[:3]
    counts = {'R': 0, 'G': 0, 'B': 0}
    for i in range(0, len(pixels), 4 * 5):
        channel = max(range(3), key=lambda c: pixels[i + c])
        if pixels[i + channel] > 127:
            counts['RGB'[channel]] += 1
    return max(counts, key=counts.get)


def legacy_weapon_rows(items, reference_items, asset_exists, model_ok, preserve_models=()):
    """Apply verified 2016/17 weapon models and core item values in-place.

    Custom reward rows intentionally keep their local display/material fields;
    the old behaviour is copied only into fields that drive equip, firing,
    bulk and animation. The report is included in preview-model-manifest.json
    so a later rebuild can be audited instead of silently drifting.
    """
    report = {'changed': [], 'unresolved': [],
              'reference': 'local-test-h1z1/data/2016/ServerItemDefinitions.json'}
    preserve_models = {str(value) for value in preserve_models}
    for item in items:
        reference = _weapon_reference(item, reference_items)
        family = CLASSIC_FAMILY.get(str(item.get('MODEL_NAME') or '').strip().lower())
        if not reference:
            # A later version of a 2016 gun: its classic actor, its own (newer) behaviour.
            if family and str(item.get('ID')) not in preserve_models and asset_exists(family) and model_ok(family):
                report['changed'].append({'id': int(item['ID']), 'from': {'MODEL_NAME': item['MODEL_NAME']},
                                          'to': {'MODEL_NAME': family}, 'resolution': 'classic-family'})
                item['MODEL_NAME'] = family
            continue
        # A custom skin may carry a verified fork of the old actor (for example,
        # the patriotic AR texture). Keep that geometry while still taking the
        # old weapon behaviour and core values from the 2016 definition.
        if str(item.get('ID')) in preserve_models and item.get('MODEL_NAME') and model_ok(item['MODEL_NAME']):
            old_model, resolution = item['MODEL_NAME'].strip(), 'custom-fork'
        else:
            old_model, resolution = _legacy_actor(str(reference.get('MODEL_NAME', '')).strip(),
                                                  asset_exists, model_ok)
            if not old_model and family and asset_exists(family) and model_ok(family):
                old_model, resolution = family, 'classic-family'
        if not old_model:
            report['unresolved'].append({'id': int(item['ID']),
                                         'reference': reference.get('MODEL_NAME', ''),
                                         'current': item.get('MODEL_NAME', ''),
                                         'reason': 'legacy actor unavailable'})
            continue
        before = {field: item.get(field, '') for field in LEGACY_WEAPON_FIELDS}
        for field in LEGACY_WEAPON_FIELDS:
            if field == 'MODEL_NAME':
                continue
            if field in reference and field in item:
                item[field] = str(reference[field])
        item['MODEL_NAME'] = old_model
        after = {field: item.get(field, '') for field in LEGACY_WEAPON_FIELDS}
        if before != after:
            report['changed'].append({'id': int(item['ID']), 'referenceId': int(reference['ID']),
                                     'from': before, 'to': after, 'resolution': resolution})
    return report


def _encode_table(header, rows):
    newline = '\r\n'
    return ('#*' + '^'.join(header) + newline + newline.join(
        '^'.join(str(r.get(k, '')) for k in header) for r in rows) + newline).encode('utf8')


def baked_variant(item, prior, candidate, dynamic_items, model_errors):
    """Keep a verified authored variant instead of its generic icon-derived actor."""
    model = prior.get('MODEL_NAME', '').strip()
    if not candidate or int(item['ID']) in dynamic_items or not model:
        return None
    if str(prior.get('NAME_ID')) != item['NAME_ID'] or str(prior.get('ITEM_CLASS')) != item['ITEM_CLASS']:
        return None
    # Only the same actor family with an explicit variant suffix is evidence.
    # E.g. Fingerless -> Fingerless_StitchedLeather_USFlag. Do not replace
    # unrelated current models with an older reference's different geometry.
    stem = candidate.removesuffix('.adr').lower()
    variant = model.removesuffix('.adr').lower()
    if len(variant) <= len(stem) or not variant.startswith(stem) or model_errors(model):
        return None
    return model


def build(client, assets, reference, stage=False, wardrobe=False, custom_skins=None):
    client, assets = client.resolve(), assets.resolve()
    if not (client / '.z1br-local-copy').is_file() or client == assets or assets.is_relative_to(client):
        raise ValueError('Expected a marked development client and separate original asset directory')
    overlay = client / 'PreviewAssets'
    if overlay.is_symlink() or (overlay.exists() and overlay.resolve() != overlay):
        raise ValueError('PreviewAssets must be a real local directory')
    packs = sorted(assets.glob('*.pack2'))
    entries = {}
    for pack in packs:
        for row in index(pack)[1]:
            entries[row[0]] = (pack, row)

    # Local actors built before anything else, so every model check below can see them.
    old_actors = runpy.run_path(str(Path(__file__).with_name('legacy-actors1315.py')))
    local_actors = {}

    def asset(name):
        if name in local_actors:
            return local_actors[name]
        return decode(stored(*entries[name_hash(name)]))

    def installed(name):
        return name in local_actors or name_hash(name) in entries

    local_actors.update(old_actors['actors'](asset, lambda name: name_hash(name) in entries))
    ACTOR_OVERRIDES.update(old_actors['overrides']())

    @lru_cache(maxsize=20000)
    def model_errors(model):
        errors = []
        for gender in ('Male', 'Female') if '<gender>' in model else ('',):
            name = model.replace('<gender>', gender)
            if not installed(name):
                errors.append(name)
                continue
            root = ET.fromstring(asset(name))
            for element in root.iter():
                for key, value in element.attrib.items():
                    if key not in ('fileName', 'paletteName', 'sharedTextureAliases') or not value.lower().endswith(('.dme', '.dma', '.mrn', '.amr')):
                        continue
                    # This 64-bit engine resolves animation networks to x64 variants.
                    alternatives = [value, value[:-4] + 'x64.mrn'] if value.lower().endswith('.mrn') else [value]
                    if not any(name_hash(v) in entries for v in alternatives):
                        errors.append(value)
        return errors

    def authored_model_errors(model):
        errors = model_errors(model)
        if errors:
            return errors
        for gender in ('Male', 'Female') if '<gender>' in model else ('',):
            root = ET.fromstring(asset(model.replace('<gender>', gender)))
            errors += [e.get('textureName') for e in root.iter()
                       if e.get('textureName') and name_hash(e.get('textureName')) not in entries]
        return errors

    original = asset('ClientItemDefinitions.txt')
    header, lines, items = table(original)
    reference_items = json.loads(reference.read_text())
    appearance_source = reference.parent.parent / 'sampleData' / 'dynamicappearance.json'
    legacy_report = legacy_weapon_rows(
        items, reference_items,
        installed,
        lambda name: not model_errors(name),
    )
    prepare = runpy.run_path(str(Path(__file__).with_name('prepare-appearance1315.py')))['prepare']
    choices, appearance_data, appearance_report = prepare(appearance_source, asset,
        installed, model_errors, table)
    dynamic_items = {r['ITEM_APPEARANCE_DATA']['ITEM_ID'] for r in
                     json.loads(appearance_source.read_text())['ITEM_APPEARANCE_DEFINITIONS']}
    changes, unresolved = [], []
    for item in items:
        prior = reference_items.get(item['ID'], {})
        if item['MODEL_NAME']:
            continue
        model = choices.get(int(item['ID']))
        variant = baked_variant(item, prior, model, dynamic_items, authored_model_errors)
        if variant:
            model = variant  # Authored palette/aliases provide the baked colours.
        legacy = not model
        if legacy:
            if not prior.get('MODEL_NAME') or str(prior.get('NAME_ID')) != item['NAME_ID'] or str(prior.get('ITEM_CLASS')) != item['ITEM_CLASS']:
                continue  # Reused IDs are not evidence of a matching item.
            model = prior['MODEL_NAME'].strip()
        if name_hash(model) not in entries and model.startswith('Weapon_'):
            plural = 'Weapons_' + model[7:]
            if name_hash(plural) in entries:
                model = plural
        errors = model_errors(model)
        if errors:
            unresolved.append({'id': int(item['ID']), 'model': model, 'missing': errors})
            continue
        changed = {'MODEL_NAME': model}
        for field in ('TEXTURE_ALIAS', 'OVERLAY_TEXTURE', 'DECAL_SLOT', 'OVERRIDE_APPEARANCE'):
            if legacy and not item.get(field) and prior.get(field):
                changed[field] = prior[field]
        item.update(changed)
        changes.append({'id': int(item['ID']), 'name': prior.get('NAME'),
                        'source': 'authored-variant' if variant else ('legacy' if legacy else 'installed-models-and-appearance'), 'fields': changed})
    if not any(row['id'] == 3250 for row in changes):
        raise ValueError('Expected starter shirt definition was not restored')
    rebuilt = (lines[0] + '\r\n' + '\r\n'.join('^'.join(item.get(k, '') for k in header) for item in items) + '\r\n').encode()
    replacements = {'ClientItemDefinitions.txt': rebuilt}
    wardrobe_report, locale_files, additions = None, [], None
    if wardrobe or custom_skins:
        custom = runpy.run_path(str(Path(__file__).with_name('custom-wardrobe1315.py')))
        replacements, additions, labels, wardrobe_report = custom['register'](
            asset, installed, table, items, custom_skins, appearance_source)
        def prepared_asset(name):
            return replacements[name] if name in replacements else asset(name)
        def prepared_model_errors(name):
            # Newly registered actor copies were dependency-validated by register.
            if name in replacements:
                return []
            return model_errors(name)
        _, appearance_data, appearance_report = prepare(appearance_source, prepared_asset,
            lambda name: name in replacements or name_hash(name) in entries, prepared_model_errors, table, additions)
        expected = sum(len(r['fits']) for r in wardrobe_report['items'])
        if appearance_report['appearanceRecords'] < expected:
            raise ValueError('Missing custom appearance records')
        # custom-wardrobe appends reward rows after the first legacy pass. Run
        # the same canonicalisation over that final table so a custom weapon
        # skin follows the old actor and old equip/animation values too.
        custom_header, custom_lines, custom_items = table(replacements['ClientItemDefinitions.txt'])
        preserve_models = {str(row.get('item') or row['ids']['reward']) for row in wardrobe_report.get('customSource', [])
                           if row.get('ownModel')}
        custom_report = legacy_weapon_rows(
            custom_items, reference_items,
            lambda name: installed(name) or name in replacements,
            lambda name: (name in replacements) or not model_errors(name),
            preserve_models=preserve_models,
        )
        legacy_report['changed'].extend(custom_report['changed'])
        legacy_report['unresolved'].extend(custom_report['unresolved'])
        replacements['ClientItemDefinitions.txt'] = (
            custom_lines[0] + '\r\n' +
            '\r\n'.join('^'.join(item.get(k, '') for k in custom_header) for item in custom_items) +
            '\r\n'
        ).encode()
        locale_files = custom['stage_locale'](client, labels)
    # Final pass over the finished item table, shared by the menu and the gameplay zone: the local
    # old actors and their Models rows, first-person rows for weapon actors that had none, and the
    # appearance records moved onto the actor each weapon item actually uses. A record keyed on a
    # model the item does not wear matches nothing in the zone (M16A4 AR skins sent group 0) and
    # makes the menu and the zone disagree about which gun is shown.
    final_items = table(replacements['ClientItemDefinitions.txt'])[2]
    weapon_models = {int(i['ID']): i['MODEL_NAME'] for i in final_items
                     if i.get('CODE_FACTORY_NAME') == 'Weapon' and i.get('MODEL_NAME')}
    replacements.update(local_actors)
    replacements['Models.txt'] = old_actors['add_models'](
        replacements.get('Models.txt') or asset('Models.txt'), table, _encode_table)
    replacements['FirstPersonAttachments.txt'], first_person_added = old_actors['first_person'](
        asset('FirstPersonAttachments.txt'), weapon_models.values(),
        lambda name: installed(name) or name in replacements)

    # Every gun is on its classic actor. A stock skin whose paint mask maps the 2020 model it was
    # authored for gets a variant there with that mask replaced by one solid region - the region
    # that covered most of the original - so the classic gun wears the skin's main colour instead of
    # misplaced patches (Rainbow Unicorn's black third region showed as blobs). Decals stay on.
    grey = asset('grey.dds')
    classic = {}
    fill_for_mask = {}
    for group_id, mask in layout_bound_groups(json.loads(appearance_source.read_text())).items():
        if mask and mask not in fill_for_mask:
            try:
                fill_for_mask[mask] = CLASSIC_FILLS[dominant_region(asset(mask))][0] if installed(mask) else CLASSIC_FILLS['R'][0]
            except (ValueError, KeyError, IndexError):
                fill_for_mask[mask] = CLASSIC_FILLS['R'][0]
        classic[group_id] = fill_for_mask.get(mask, '')
    for name, rgb in CLASSIC_FILLS.values():
        if installed(name):
            raise ValueError('Classic fill texture collides with a game asset: ' + name)
        replacements[name] = solid_dds(grey, rgb)

    def final_asset(name):
        return replacements[name] if name in replacements else asset(name)
    _, appearance_data, appearance_report = prepare(appearance_source, final_asset,
        lambda name: name in replacements or installed(name),
        lambda name: [] if name in replacements else model_errors(name), table, additions,
        weapon_models=weapon_models, classic=classic)
    appearance_report['firstPersonRowsAdded'] = first_person_added
    # Seasonal files (season1315.py, e.g. Christmas in PracticeZone): <client>/season/data_x64_0/*
    # go into this pack as well - replacements of files this pack owns (the effect tables,
    # PracticeZoneAreas.xml) and new names (effects, snowy textures). The check below still
    # refuses anything owned by another pack.
    season_report = []
    season_dir = client / 'season' / 'data_x64_0'
    if season_dir.is_dir():
        for path in sorted(season_dir.iterdir()):
            if not path.is_file():
                continue
            content = path.read_bytes()
            if path.name.startswith('Actor') and path.name.endswith('Definitions.xml'):
                # Effect tables are shared with the skins (custom-wardrobe merges its private
                # rows too): add only the season's own rows - ids the stock table lacks - to
                # whichever version this build already has, refusing any id collision.
                stock_ids = {e.get('id') for e in ET.fromstring(asset(path.name))}
                merged = ET.fromstring(replacements.get(path.name) or asset(path.name))
                have = {e.get('id') for e in merged}
                for row in ET.fromstring(content):
                    if row.get('id') in stock_ids:
                        continue
                    if row.get('id') in have:
                        raise ValueError(f'Season effect id {row.get("id")} collides in {path.name}')
                    merged.append(row)
                    have.add(row.get('id'))
                replacements[path.name] = ET.tostring(merged, encoding='utf-8', xml_declaration=True)
            elif path.name in replacements and replacements[path.name] != content:
                raise ValueError('Season file collides with a skin build replacement: ' + path.name)
            else:
                replacements[path.name] = content
            season_report.append(path.name)
    source = assets / 'data_x64_0.pack2'
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    original_header, rows = index(source)
    replacement_hashes = {name_hash(name): raw for name, raw in replacements.items()}
    original_hashes = {r[0] for r in rows}
    if name_hash('ClientItemDefinitions.txt') not in original_hashes:
        raise ValueError('Expected item table in data pack')
    if any(key in entries and key not in original_hashes for key in replacement_hashes):
        raise ValueError('Replacement belongs to another pack')
    # A wardrobe rebuild visits the base table once before registering recipes
    # and once after appending them. Keep the audit useful by collapsing those
    # repeated rows to the final result for each item id.
    legacy_report['changed'] = list({row['id']: row for row in legacy_report['changed']}.values())
    legacy_report['unresolved'] = list({row['id']: row for row in legacy_report['unresolved']}.values())
    overlay.mkdir(exist_ok=True)
    output = overlay / source.name
    temporary = overlay / (source.name + '.tmp')
    for path in (output, temporary):
        if path.is_symlink():
            raise ValueError('Refusing to overwrite a linked data pack')
    with temporary.open('wb') as f:
        f.write(original_header)
        new_rows = []
        for row in rows + [(key, 0, 0, 0, 0) for key in replacement_hashes if key not in original_hashes]:
            key, _, _, flags, crc = row
            raw = stored(source, row) if key in original_hashes else b''
            if key in replacement_hashes:
                content = replacement_hashes[key]
                raw = b'\xa1\xb2\xc3\xd4' + struct.pack('>I', len(content)) + zlib.compress(content, 9)
                flags |= 1
                crc = zlib.crc32(raw) & 0xffffffff
            f.write(b'\0' * (-f.tell() % 256))
            position = f.tell()
            f.write(raw)
            new_rows.append((key, position, len(raw), flags, crc))
        f.write(b'\0' * (-f.tell() % 256))
        index_position = f.tell()
        for row in sorted(new_rows):
            f.write(struct.pack('<QQQII', *row))
        f.write(b'\0' * (-f.tell() % 256))
        length = f.tell()
        f.seek(8)
        f.write(struct.pack('<QQ', length, index_position))
        f.seek(4)
        f.write(struct.pack('<I', len(new_rows)))
    verified = {row[0]: row for row in index(temporary)[1]}
    for row in rows:
        raw = stored(temporary, verified[row[0]])
        if row[0] in replacement_hashes:
            assert decode(raw) == replacement_hashes[row[0]]
        else:
            assert raw == stored(source, row), 'Unrelated asset changed'
    for key, content in replacement_hashes.items():
        assert decode(stored(temporary, verified[key])) == content
    if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
        raise ValueError('Original pack changed during build')
    manifest = {'source': str(source), 'sourceSha256': source_hash, 'changes': changes, 'unresolved': unresolved,
                'itemCount': len(items), 'unchangedAssetsVerified': len(original_hashes - replacement_hashes.keys()),
                'replacedAssets': list(replacements), 'linkedPacks': len(packs) - 1,
                'appearance': appearance_report, 'wardrobe': wardrobe_report,
                'legacyWeapons': legacy_report, 'seasonFiles': len(season_report)}
    (overlay / 'dynamic-appearance.bin.tmp').write_bytes(appearance_data)
    (overlay / 'preview-model-manifest.json.tmp').write_text(json.dumps(manifest, indent=2))
    if stage:
        if wardrobe_report:
            staged_files = [output, overlay/'dynamic-appearance.bin', overlay/'preview-model-manifest.json'] + locale_files
            pending = {'version': 1, 'files': {str(p.relative_to(client)).replace('\\', '/'):
                hashlib.sha256(p.with_suffix(p.suffix+'.tmp').read_bytes()).hexdigest() for p in staged_files}}
            (overlay/'pending-update.json').write_text(json.dumps(pending, indent=2))
        print(json.dumps({'staged': True, 'models': len(changes), 'appearance': appearance_report}))
        return
    # packs season1315.py rebuilt as independent copies (listed there with their reason)
    try:
        season_packs = json.loads((overlay / 'season-packs.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        season_packs = {}
    for pack in packs:
        if pack == source:
            continue
        link = overlay / pack.name
        if link.exists() or link.is_symlink():
            # A hard link (used where Windows refuses unprivileged symlinks) is the same file.
            linked = link.resolve() == pack if link.is_symlink() else os.path.samefile(link, pack)
            if not linked and pack.name not in season_packs:
                raise ValueError('Unexpected file in preview asset directory: ' + str(link))
        else:
            try:
                link.symlink_to(pack)
            except OSError:
                os.link(pack, link)  # same volume only; no copy of the original pack is made
    os.replace(temporary, output)
    os.replace(overlay / 'dynamic-appearance.bin.tmp', overlay / 'dynamic-appearance.bin')
    os.replace(overlay / 'preview-model-manifest.json.tmp', overlay / 'preview-model-manifest.json')
    for path in locale_files:
        backup = path.with_suffix(path.suffix + '.before-local-wardrobe')
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
        os.replace(path.with_suffix(path.suffix + '.tmp'), path)
    config = client / 'ClientConfig.ini'
    text = config.read_text()
    backup = client / 'ClientConfig.before-preview-models.ini'
    if not backup.exists():
        backup.write_bytes(config.read_bytes())
    text, count = re.subn(r'(?im)^PackFileDir=.*$', lambda _: 'PackFileDir=' + str(overlay), text)
    if count != 1:
        raise ValueError('Expected exactly one PackFileDir directive')
    config.write_text(text)
    print(json.dumps({k: v for k, v in manifest.items() if k not in ('changes', 'unresolved')} |
                     {'restoredModels': len(changes), 'unresolvedModels': len(unresolved)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client', type=Path, required=True)
    parser.add_argument('--assets', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--stage', action='store_true', help='Build and verify temporary files without changing the running client')
    parser.add_argument('--wardrobe', action='store_true', help='Register requested recovered wearables for local preview')
    parser.add_argument('--custom-skins', type=Path, help='Directory containing the supplied Lightning Magnum build')
    args = parser.parse_args()
    build(args.client, args.assets, args.reference, args.stage, args.wardrobe, args.custom_skins)
