"""Register Scott's recovered wearables and supplied Magnum skin for local preview."""
import copy
import hashlib
import json
from pathlib import Path
import re
import runpy
import xml.etree.ElementTree as ET

# Prototype IDs are taken from this build's SkinItemSlotItem.txt. GQ gloves are
# deliberately pending: the user declined substituting leather driving gloves.
WEARABLES = [
    ('Watermelon Helmet', 2827, 'Head_Helmet_Watermelon'),
    ('3D Glasses', 2254, 'Eyes_Glasses_3D'),
    ('Craftable Armour', 3378, 'Armor_Craftable'),
    ('Dinosaur Backpack', 2121, 'Back_Backpack_Dinosaur'),
    ('Hardline V2 Backpack', 2121, 'Back_Backpack_HardlineV2'),
    ('Reaver Shirt', 3250, 'Chest_Shirt_Reaver'),
    ('Hardline V2 Jacket', 3250, 'Chest_Jacket_HardlineV2'),
    ('Night Vision Goggles', 2254, 'Face_Goggles_NightVision'),
    ('GQ Waistcoat', 3250, 'Chest_Vest_GQ'),
    ('Tactical Goggles', 2254, 'Eyes_Glasses_Goggles'),
    ('Neck Warmer', 2870, 'Face_NeckWarmer'),
    ('GQ Flat Cap', 2158, 'Head_FlatCap_GQ'),
    ('Hardline V2 Gloves', 2668, 'Hands_TactGloves_HardlineV2'),
    ('Hardline V2 Helmet', 2827, 'Head_Helmet_HardlineV2'),
    ('GQ Trousers', 2109, 'Legs_Pants_GQ'),
    ('GQ Leather Shoes', 2209, 'Feet_LeatherShoes_GQ'),
    ('Round-eye Futuristic Helmet', 2827, 'Head_Helmet_FuturisticRoundEyes'),
]


def encode_table(header, rows):
    return ('#*' + '^'.join(header) + '\r\n' + '\r\n'.join(
        '^'.join(str(r.get(k, '')) for k in header) for r in rows) + '\r\n').encode('utf8')


def fit_magnum_effect(effect):
    # The supplied meshSize inflates the effect shell by 0.327 m, hiding the
    # handgun and grip inside a bright ball. Keep the custom overlay only
    # 1.5 mm above the base surface so it does not overlap the opaque geometry.
    # Multiscroll already applies maskSelector to the actor's paint mask.
    # A second RGB paint mask in maskTexture multiplies the selected G/B
    # regions by its red channel, suppressing the animated layer entirely.
    values = {'meshSize': '0.001500', 'brightness1': '25.000000',
              'brightness2': '18.000000', 'maskTexture': 'White_Mask.dds',
              'maskScaleOffset': '0.000000 0.000000 0.000000 0.000000',
              'uvScroll': '-0.340000 -0.020000 -0.500000 -0.020000',
              'flowAmount': '0.400000'}
    for name, value in values.items():
        parameter = next((p for p in effect if p.get('name') == name), None)
        if parameter is None:
            raise ValueError('Missing custom effect parameter: ' + name)
        parameter.set('value', value)
    return values


def magnum_colours(source, regions):
    # Use the shipped Magnum's pattern-tint material schema, not three stacked
    # emissive effects. These three base colours correspond to paint-mask RGB.
    parameters = {r['SHADER_PARAMETER_DATA']['SEMANTIC']: copy.deepcopy(r['SHADER_PARAMETER_DATA'])
                  for r in source['SHADER_PARAMETER_DEFINITIONS'] if r['ID'] == 3246}
    if not all('PatternTintBaseColor'+str(i) in parameters for i in range(3)):
        raise ValueError('Missing native Magnum pattern-tint template')
    colors = {r['region']: r['color'] for r in regions}
    for i, region in enumerate('ABC'):
        value = colors.get(region, '')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError('Missing or invalid Magnum region colour: ' + region)
        parameter = parameters['PatternTintBaseColor'+str(i)]
        for n in range(1, 4):
            parameter[f'FLOAT{n}_DEFAULT'] = int(value[n*2-1:n*2+1], 16) / 255
        parameter['FLOAT4_DEFAULT'] = 1
    for name in ('ShowDecalTint','PunchThroughDecal','ShowTilingTint','UseSecondPattern','ShowWearGrunge','UsePaintLayerWear'):
        parameters[name]['BOOLEAN_DEFAULT'] = False
    parameters['ShowPatternTint']['BOOLEAN_DEFAULT'] = True
    for name in ('DecalTint','TilingTint','Pattern0TintMap','Pattern1TintMap'):
        parameters[name]['TEXTURE_DEFAULT'] = 'black.dds'
    return parameters


def register(asset, exists, table, items, custom_root=None, appearance_source=None):
    replacements, labels, report = {}, {}, []
    header = table(asset('ClientItemDefinitions.txt'))[0]
    by_id = {int(r['ID']): r for r in items}
    model_header, _, models = table(asset('Models.txt'))
    conversion_header, _, conversions = table(asset('AcctItemConversions.txt'))
    mapping_header, _, mappings = table(asset('AcctItemConversionGroupMappings.txt'))
    input_header, _, inputs = table(asset('AcctItemConversionInputItems.txt'))
    input_groups = {}
    for row in inputs:
        input_groups.setdefault(int(row['INPUT_ITEM_ID']), set()).add(int(row['CONVERSION_GROUP_ID']))
    mapping_ids = {int(row['ID']) for row in mappings}
    input_ids = {int(row['ID']) for row in inputs}
    registry_header, _, registry = table(asset('ClientSteamItems.txt'))
    registry_ids = {int(r['ID']) for r in registry}
    source_header, _, sources = table(asset('ItemSourceLookup.txt'))
    source_ids = {int(r['ITEM_ID']) for r in sources}
    labels[940000] = 'Available in the local customization preview.'
    additions = {'records': [], 'groups': {40000: {}}}
    model_ids = {int(r['ID']) for r in models}
    conversion_ids = {int(r['ID']) for r in conversions}
    registered = {r['MODEL_FILE_NAME'].lower(): int(r['ID']) for r in models}

    def available(name):
        return name in replacements or exists(name)

    def content(name):
        return replacements[name] if name in replacements else asset(name)

    def rig(model):
        root = ET.fromstring(content(model))
        missing = []
        for e in root.iter():
            for key, value in e.attrib.items():
                if key not in ('fileName', 'paletteName', 'sharedTextureAliases', 'textureName') or not value:
                    continue
                if not value.lower().endswith(('.dme', '.dma', '.mrn', '.amr', '.dds')):
                    continue
                alternatives = [value]
                if value.lower().endswith('.mrn'):
                    alternatives.append(value[:-4] + 'x64.mrn')
                if not any(available(v) for v in alternatives):
                    missing.append(value)
        usage = root.find('Usage')
        if missing:
            raise ValueError(f'{model}: missing dependencies {missing}')
        if 'Survivor' in model and (usage is None or usage.get('borrowSkeleton') != '1'):
            raise ValueError('Wearable is not attached to the survivor skeleton: ' + model)
        return {'model': model, 'mesh': root.find('Base').get('fileName'),
                'usage': usage.attrib if usage is not None else {}}

    def add(name, prototype, model, reward_id, recipe_id, number, image_set=None, effect=0, shader_group=40000, rarity=0, local_suffix=True):
        if reward_id in by_id or recipe_id in by_id:
            raise ValueError('Custom item ID collision')
        base = by_id[prototype]
        name_id = 900000 + reward_id
        label = name + (' [Local]' if local_suffix else '')
        labels[name_id] = label
        reward = dict(base, ID=str(reward_id), NAME_ID=str(name_id), MODEL_NAME=model,
                      SHADER_PARAMETER_GROUP_ID='0', TEXTURE_ALIAS='', OVERLAY_TEXTURE='',
                      OVERRIDE_APPEARANCE='', CONTENT_ID='0', STEAM_ITEM_ID='0', NO_TRADE='1',
                      RARITY='0', DISPLAY_REQUIREMENT='0', FORCE_DISABLE_PREVIEW='0')
        recipe = dict(by_id[3704], ID=str(recipe_id), NAME_ID=str(name_id),
                      IMAGE_SET_ID=reward['IMAGE_SET_ID'], CONTENT_ID='0', STEAM_ITEM_ID=str(recipe_id),
                      NO_TRADE='1', FLAG_CAN_EQUIP='1', DESCRIPTION_ID='940000', RARITY=str(rarity))
        if image_set is not None:
            reward['IMAGE_SET_ID'] = recipe['IMAGE_SET_ID'] = str(image_set)
        items.extend([reward, recipe]); by_id.update({reward_id: reward, recipe_id: recipe})
        # Register only in this isolated client's local catalogue.
        if recipe_id in registry_ids:
            raise ValueError('Local cosmetic registry ID collision')
        registry_ids.add(recipe_id)
        registry.append({'ID': str(recipe_id), 'TRADABLE': '0'})
        if recipe_id in source_ids:
            raise ValueError('Item source ID collision')
        source_ids.add(recipe_id)
        sources.append({'ITEM_ID': str(recipe_id), 'SOURCE_IMAGE_SET_ID': '1655', 'SOURCE_DESCRIPTION_ID': '940000'})
        cid = 30000 + number
        if cid in conversion_ids:
            raise ValueError('Conversion ID collision')
        conversion_ids.add(cid)
        conversions.append(dict(ID=str(cid), ACCOUNT_ITEM_ID=str(recipe_id), REWARD_SET_ID='0',
            REWARD_ITEM_ID=str(reward_id), REWARD_ITEM_TINT_ID='0', REWARD_ITEM_COUNT='1',
            REWARD_ITEM_MATERIAL_EFFECT_ID=str(effect), CONTENT_ID='0'))
        # The native category builder (14284a6d0 -> 142848d90) indexes
        # conversions by their input-group members, not by item class/slots.
        groups = input_groups.get(prototype, set())
        if len(groups) != 1:
            raise ValueError(f'Expected one conversion input group for prototype {prototype}')
        group = next(iter(groups))
        if cid in mapping_ids or cid in input_ids:
            raise ValueError('Conversion group mapping ID collision')
        mapping_ids.add(cid); input_ids.add(cid)
        mappings.append({'ID': str(cid), 'CONVERSION_ID': str(cid), 'INPUT_GROUP_ID': str(group)})
        inputs.append({'ID': str(cid), 'CONVERSION_GROUP_ID': str(group), 'INPUT_ITEM_ID': str(reward_id)})
        fits = []
        for gender, code in ([('Male', 1), ('Female', 2)] if '<gender>' in model else [('', 0)]):
            concrete = model.replace('<gender>', gender)
            fits.append(rig(concrete))
            mid = registered.get(concrete.lower())
            if mid is None:
                mid = 30000 + number * 2 + (code == 2)
                if mid in model_ids:
                    raise ValueError('Model ID collision')
                model_ids.add(mid); registered[concrete.lower()] = mid
                # Inherit only neutral defaults, then identify the actual model.
                row = {k: '0' for k in model_header}
                row.update(ID=str(mid), MODEL_FILE_NAME=concrete, SCALE='1', GENDER=str(code),
                           DESCRIPTION=name, DESCRIPTOR='', MATERIAL_TYPE='', **{'': ''})
                models.append(row)
            aid = 40000 + number * 2 + (code == 2)
            additions['records'].append({'ID': aid, 'ITEM_APPEARANCE_DATA': {
                'ID': aid, 'ITEM_ID': reward_id, 'MODEL_ID': mid, 'GENDER_ID': code,
                'SHADER_PARAMETER_GROUP_ID': shader_group}})
        report.append({'name': label, 'reward': reward_id, 'recipe': recipe_id,
                       'prototype': prototype, 'model': model, 'fits': fits,
                       'materialEffect': effect, 'imageSet': int(recipe['IMAGE_SET_ID'])})

    for n, (name, prototype, stem) in enumerate(WEARABLES):
        model = 'Survivor<gender>_' + stem + '.adr'
        if stem == 'Chest_Shirt_Reaver':
            for gender in ('Male', 'Female'):
                original = model.replace('<gender>', gender)
                root = ET.fromstring(asset(original))
                root.find('Usage').set('actorUsage', '2')
                root.find('Usage').set('borrowSkeleton', '1')
                replacements['Local_' + original] = ET.tostring(root, encoding='utf8')
            model = 'Local_' + model
        # Watermelon uses its existing verified appearance colours; other
        # recovered actors retain their authored DMA and texture aliases.
        add(name, prototype, model, 20100+n*2, 20101+n*2,
            n, shader_group=2718 if n == 0 else 40000)

    provenance = None
    if custom_root:
        custom_root = Path(custom_root).resolve()
        manifest = json.loads((custom_root/'server_items.json').read_text())
        if len(manifest) != 1 or manifest[0].get('item_id') != 20000 or manifest[0].get('base_item_id') != 1718:
            raise ValueError('Expected the supplied Lightning Magnum manifest')
        entry = manifest[0]
        if appearance_source is None:
            raise ValueError('Custom Magnum requires the native appearance template')
        additions['groups'][40001] = magnum_colours(json.loads(Path(appearance_source).read_text()), entry.get('region_effects', []))
        files = custom_root/'files'
        archive = custom_root/'zz_custom_skins_x64_0.pack2'
        pack = runpy.run_path(str(Path(__file__).with_name('patch-preview-assets.py')))
        packed = {r[0]: r for r in pack['index'](archive)[1]}
        # Supplied loose files and archive must agree; no wholesale table override.
        for f in files.iterdir():
            if not f.is_file(): continue
            key = pack['name_hash'](f.name)
            if key not in packed or pack['decode'](pack['stored'](archive, packed[key])) != f.read_bytes():
                raise ValueError('Custom pack/loose-file mismatch: ' + f.name)
        icon = entry['icon_files'][0]
        if Path(icon).name != icon or not icon.lower().endswith('.dds'):
            raise ValueError('Invalid custom icon path')
        icon_data = (files/icon).read_bytes()
        if not icon_data.startswith(b'DDS '): raise ValueError('Invalid DDS icon')
        replacements[icon] = icon_data
        for name, key, allowed in [('Images.txt', 'ID', {50000,50001,50002,50003}),
                                   ('ImageSets.txt', 'ID', {30000}),
                                   ('ImageSetMappings.txt', 'IMAGE_SET_ID', {30000})]:
            hdr, _, rows = table(asset(name))
            ch, _, custom_rows = table((files/name).read_bytes())
            if hdr != ch: raise ValueError('Custom table schema mismatch: ' + name)
            if any(int(r[key]) in allowed for r in rows): raise ValueError('Custom image ID collision')
            selected = [r for r in custom_rows if int(r[key]) in allowed]
            if not selected: raise ValueError('Missing custom image rows')
            replacements[name] = encode_table(hdr, rows + selected)
        xml_name = 'ActorModelMaterialDefinitions.xml'
        root = ET.fromstring(asset(xml_name))
        custom = ET.fromstring((files/xml_name).read_bytes())
        ids = {int(e.get('id')) for e in root if e.get('id')}
        effects = {entry['material_effect_id']} | {r['material_effect_id'] for r in entry.get('region_effects', [])}
        effect_adjustments = None
        for effect in effects:
            if effect in ids: raise ValueError('Material effect ID collision')
            matches = [e for e in custom if e.get('id') == str(effect)]
            if len(matches) != 1: raise ValueError('Missing custom material effect')
            for parameter in matches[0]:
                if parameter.get('type') == 'texture' and not exists(parameter.get('value', '')):
                    raise ValueError('Missing custom effect texture: ' + parameter.get('value', ''))
            imported = copy.deepcopy(matches[0])
            if effect == entry['material_effect_id']:
                effect_adjustments = fit_magnum_effect(imported)
                if not exists('Weapons_Magnum_PM.dds'):
                    raise ValueError('Missing Magnum material mask')
            root.append(imported)
        replacements[xml_name] = ET.tostring(root, encoding='utf8', xml_declaration=True)
        add(entry['name'], 1718, 'Weapons_Magnum_3P.adr', 20000, 20001, 50,
            image_set=30000, effect=entry['material_effect_id'], rarity=8, local_suffix=False, shader_group=40001)
        provenance = {'root': str(custom_root), 'archiveSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                      'effectAdjustments': effect_adjustments,
                      'regionEffects': entry.get('region_effects', []),
                      'regionStatus': 'Native pattern-tint group 40001 applies the three supplied base colours; effect 9001 animates the surface.'}
    replacements['ClientItemDefinitions.txt'] = encode_table(header, items)
    replacements['Models.txt'] = encode_table(model_header, models)
    replacements['AcctItemConversions.txt'] = encode_table(conversion_header, conversions)
    replacements['AcctItemConversionGroupMappings.txt'] = encode_table(mapping_header, mappings)
    replacements['AcctItemConversionInputItems.txt'] = encode_table(input_header, inputs)
    replacements['ClientSteamItems.txt'] = encode_table(registry_header, registry)
    replacements['ItemSourceLookup.txt'] = encode_table(source_header, sources)
    return replacements, additions, labels, {'items': report, 'pending': ['GQ Gloves'], 'customSource': provenance,
        'repairs': ['Female Reaver actor now borrows its existing 130-bone survivor rig.',
                    'Tactical goggles use Eyes_Glasses_Goggles; the older Face_Goggles_Tactical actor has three unavailable Ivan textures.']}


def stage_locale(client, labels):
    # The native loader requires strictly increasing DATA OFFSETS as well as
    # an ordered hash index (0x141d4c356). Preserve each original record's bytes,
    # including embedded newlines, but rebuild both files in the same order.
    lookup2 = runpy.run_path(str(Path(__file__).parent.parent/'z1br-tools/localization.py'))['lookup2']
    locale = client/'Locale'
    dat, directory = locale/'en_us_data.dat', locale/'en_us_data.dir'
    def original(path):
        backup = path.with_suffix(path.suffix + '.before-local-wardrobe')
        return backup.read_bytes() if backup.exists() else path.read_bytes()
    raw = original(dat); index = original(directory).decode('utf8')
    existing = {int(line.split(b'\t',1)[0]) for line in raw[3:].splitlines() if line.split(b'\t',1)[0].isdigit()}
    rows = [line for line in index.splitlines() if line and not line.startswith('#')]
    if not raw.endswith(b'\r\n'): raise ValueError('Unexpected locale line endings')
    records = {}
    for row in rows:
        key, offset, length, kind = row.split('\t')
        record = raw[int(offset):int(offset)+int(length)]
        if record.split(b'\t',1)[0] != key.encode():
            raise ValueError('Original locale index does not match data')
        records[int(key)] = (record, kind)
    for key, label in labels.items():
        h = lookup2('Global.Text.' + str(key))
        if h in existing or any(c in label for c in '\r\n\t'): raise ValueError('Locale ID collision or invalid label')
        existing.add(h)
        line = f'{h}\tucdt\t{label}'.encode('utf8')
        records[h] = (line, 'd')
    raw, rows = b'\xef\xbb\xbf', []
    for key, (record, kind) in sorted(records.items()):
        rows.append(f'{key}\t{len(raw)}\t{len(record)}\t{kind}')
        raw += record + b'\r\n'
    headers = [line for line in index.splitlines() if line.startswith('#')]
    headers = [re.sub(r'(?<=Count:\t)\d+', str(len(rows)), line) for line in headers]
    headers = [re.sub(r'(?<=MD5Checksum: )[0-9A-F]+', hashlib.md5(raw).hexdigest().upper(), line) for line in headers]
    result = ('\r\n'.join(headers + sorted(rows, key=lambda r:int(r.split('\t')[0])))+'\r\n').encode()
    for line in rows:
        _, offset, length, _ = line.split('\t'); chunk = raw[int(offset):int(offset)+int(length)]
        if chunk.split(b'\t')[0] != line.split('\t')[0].encode(): raise ValueError('Locale index verification failed')
    offsets = [int(row.split('\t')[1]) for row in rows]
    if any(a >= b for a,b in zip(offsets, offsets[1:])):
        raise ValueError('Locale offsets must increase with index order')
    dat.with_suffix('.dat.tmp').write_bytes(raw)
    directory.with_suffix('.dir.tmp').write_bytes(result)
    return [dat, directory]
