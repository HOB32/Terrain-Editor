"""Convert the local reference catalogue to the installed BR1315 appearance format."""
from collections import defaultdict
import json
from pathlib import PureWindowsPath
import re
import struct


def prepare(reference, asset, exists, model_errors, table, additions=None, weapon_models=None, classic=None):
    """weapon_models: item id -> the actor that item finally wears. A weapon's appearance records
    are moved onto that actor, so its (item, model) lookup hits in the gameplay zone and the menu
    and the zone colour the same gun.

    classic: {group id: fill texture} for groups laid out on another model. A record moved onto a
    classic actor with such a group gets a variant whose paint mask is that one solid region; its
    decal stays (Rainbow Unicorn's rainbow art looks right on the M16A4 - the black blobs were the
    misplaced third pattern region, not the decal)."""
    source = json.loads(reference.read_text())
    models = {int(r['ID']): r for r in table(asset('Models.txt'))[2]}
    model_ids = {}
    for model_id, row in sorted(models.items()):
        model_ids.setdefault(row['MODEL_FILE_NAME'].lower(), model_id)
    items = {int(r['ID']): r for r in table(asset('ClientItemDefinitions.txt'))[2]}
    groups, missing = defaultdict(dict), []
    for row in source['SHADER_PARAMETER_DEFINITIONS']:
        parameter = dict(row['SHADER_PARAMETER_DATA'])
        texture = parameter['TEXTURE_DEFAULT']
        if texture and not exists(texture):
            # Authoring-machine paths refer to the shipped default DDS assets.
            short = PureWindowsPath(texture).name
            if short.lower().endswith('.tga'):
                short = short[:-4] + '.dds'
            if exists(short):
                parameter['TEXTURE_DEFAULT'] = short
            else:
                missing.append({'group': row['ID'], 'texture': texture})
        groups[row['ID']][parameter['SEMANTIC']] = parameter
    bad_groups = {r['group'] for r in missing}
    if additions:
        for key, value in additions['groups'].items():
            if key in groups:
                raise ValueError('Appearance shader group collision')
            groups[key] = value
        # A fixed skin's stock records are dropped so only our look is left for that item.
        replaced = additions.get('replace_items') or set()
        source['ITEM_APPEARANCE_DEFINITIONS'] = [r for r in source['ITEM_APPEARANCE_DEFINITIONS']
                                                 if r['ITEM_APPEARANCE_DATA']['ITEM_ID'] not in replaced]
        used_ids = {r['ID'] for r in source['ITEM_APPEARANCE_DEFINITIONS']}
        for row in additions['records']:
            if row['ID'] in used_ids:
                raise ValueError('Appearance ID collision')
            used_ids.add(row['ID'])
            source['ITEM_APPEARANCE_DEFINITIONS'].append(row)
    records, rejected = [], []
    for row in source['ITEM_APPEARANCE_DEFINITIONS']:
        record = dict(row['ITEM_APPEARANCE_DATA'])
        record['ID'] = row['ID']
        model = models.get(record['MODEL_ID'], {}).get('MODEL_FILE_NAME', '')
        worn = (weapon_models or {}).get(record['ITEM_ID'])
        if worn and model and worn.lower() != model.lower() and worn.lower() in model_ids and not model_errors(worn):
            record['MODEL_ID'], model = model_ids[worn.lower()], worn
            group = record['SHADER_PARAMETER_GROUP_ID']
            if classic and group in classic and group in groups:
                flat = 80000 + group
                if flat not in groups:
                    params = {k: dict(v) for k, v in groups[group].items()}
                    if classic[group] and 'PatternTintMask' in params:
                        params['PatternTintMask']['TEXTURE_DEFAULT'] = classic[group]
                    groups[flat] = params
                record['SHADER_PARAMETER_GROUP_ID'] = flat
        if record['ITEM_ID'] not in items or not model or model_errors(model):
            rejected.append({'id': record['ID'], 'model': model})
            continue
        if record['SHADER_PARAMETER_GROUP_ID'] not in groups or record['SHADER_PARAMETER_GROUP_ID'] in bad_groups:
            continue
        # Some legacy rows predate gender flags; the installed model is decisive.
        if model.startswith('SurvivorFemale_'):
            record['GENDER_ID'] = 2
        elif model.startswith('SurvivorMale_'):
            record['GENDER_ID'] = 1
        records.append(record)
    by_item = defaultdict(list)
    for record in records:
        by_item[record['ITEM_ID']].append(record)

    images = {r['ID']: r['FILE_NAME'] for r in table(asset('Images.txt'))[2]}
    image_sets = defaultdict(list)
    for r in table(asset('ImageSetMappings.txt'))[2]:
        image_sets[r['IMAGE_SET_ID']].append(images.get(r['IMAGE_ID'], ''))
    choices = {}
    for item_id, item in items.items():
        candidates = []
        for icon in image_sets[item['IMAGE_SET_ID']]:
            stem = re.sub(r'(?i)^Icon_(?:Wear_)?', '', icon)
            stem = re.sub(r'(?i)(?:_\d+)?\.(?:dds|png)$', '', stem)
            if int(item['ACTIVE_EQUIP_SLOT_ID'] or 0):
                candidates.append(stem + '_3P.adr')
            candidates.append(stem + '.adr')
        candidates += [models[r['MODEL_ID']]['MODEL_FILE_NAME'] for r in by_item.get(item_id, [])]
        for model in candidates:
            if '_1p.' in model.lower():
                continue
            model = re.sub(r'^Survivor(?:Male|Female)_', 'Survivor<gender>_', model)
            if not model_errors(model):
                choices[item_id] = model
                break

    selected_groups = sorted({r['SHADER_PARAMETER_GROUP_ID'] for r in records})
    chunks = []
    def u32(value):
        chunks.append(struct.pack('<I', value))
    def string(value):
        raw = value.encode('utf8')
        if len(raw) > 1024:
            raise ValueError('Oversized appearance string')
        u32(len(raw)); chunks.append(raw)
    # Native 0x140e40e00 / 0x140e1cce0: map key plus six dwords.
    u32(len(records))
    for r in records:
        for key in ('ID', 'ID', 'ITEM_ID', 'MODEL_ID', 'GENDER_ID'):
            u32(r[key])
        # 0x141055736 checks +0x10 as a requirement; 0x141082b06 uses
        # +0x14 as the shader group. This field is absent in the older schema.
        u32(0)
        u32(r['SHADER_PARAMETER_GROUP_ID'])
    u32(len(by_item))
    for item_id, values in sorted(by_item.items()):
        u32(item_id); u32(len(values))
        for r in values:
            u32(r['ID'])
    # Native 0x140e3ba40 / 0x140e376e0: group -> unique parameter map.
    u32(len(selected_groups))
    for group in selected_groups:
        u32(group); u32(len(groups[group]))
        for key, p in enumerate(groups[group].values(), 1):
            u32(key); string(p['SEMANTIC'])
            chunks.append(struct.pack('<4f', *(p['FLOAT%d_DEFAULT' % n] for n in range(1, 5))))
            u32(p.get('unknownDword1', 0)); chunks.append(bytes([bool(p['BOOLEAN_DEFAULT'])]))
            string(p['TEXTURE_DEFAULT']); u32(p['SHADER_VALUE_TYPE_ID'])
    raw = b''.join(chunks)
    report = {'appearanceRecords': len(records), 'items': sum(bool(v) for v in by_item.values()),
              'shaderGroups': len(selected_groups), 'parameters': sum(len(groups[g]) for g in selected_groups),
              'bytes': len(raw), 'missingTextures': missing, 'rejectedModels': rejected,
              'modelChoices': len(choices)}
    return choices, raw, report
