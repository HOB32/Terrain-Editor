"""Lossless skin source packages, separate from approximate preview exports."""
from collections import deque
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET

from .catalog import table
from .dme import Model, glb_export, obj_export
from .packs import basename, name_hash
from .studio import safe_asset_name

REFERENCE = re.compile(rb'[A-Za-z0-9_./\\<>-]{2,180}\.(?:adr|dme|dma|dds|tga|mrn|cdt|apx)\b', re.I)
SEMANTICS = {'-1295769314': 'colour', '789998085': 'normal', '67211600': 'specular',
             '739857270': 'paint-mask', '1716414136': 'detail'}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True), encoding='utf-8')


def extract(studio, identifier, lod=0, skin=None, effects=(), fallback=None, editable_maps=True):
    """Preserve original bytes and record every resolved/unresolved reference.

    `fallback` is a second build to try for files the first does not hold. A skin
    built on an older build's model still uses the installed client's material
    effect, and that effect names the client's own textures - `No_Flow.dds`,
    `Material_Gradient_01.dds` - which the depot has no reason to carry. Calling
    those "missing" stopped the build over files that are present at runtime, so
    they are fetched from the client instead and recorded as borrowed, which is a
    different thing from absent and is reported as such.
    """
    actor = studio.actor(identifier)
    row = studio.by_id.get(identifier, {})
    skin = skin or {}
    project, directory = studio.new_project(actor['name'])
    originals = directory/'originals'
    originals.mkdir()
    metadata = directory/'metadata'
    metadata.mkdir()
    files, missing, links, seen, aliases, warnings = [], [], [], set(), [], []
    queue = deque()

    def enqueue(name, source, role='dependency', recursive=True):
        if not name:
            return
        name = safe_asset_name(name)
        links.append({'from': source, 'to': name, 'role': role})
        queue.append((name, recursive))

    def save_original(name, data):
        target = originals/safe_asset_name(name)
        target.write_bytes(data)
        entry = studio.packs.find(name)
        record = {'name': target.name, 'path': 'originals/'+target.name, 'bytes': len(data),
                  'sha256': hashlib.sha256(data).hexdigest(), 'hash': f'{name_hash(name):016x}',
                  'sourcePack': str(entry.pack) if entry else None}
        if data.startswith(b'DDS ') and len(data) >= 128:
            height, width = struct.unpack_from('<II', data, 12)
            record['texture'] = {'width': width, 'height': height, 'mips': struct.unpack_from('<I', data, 28)[0],
                                 'format': data[84:88].decode('ascii', 'replace'), 'resolution': 'original, all mip levels'}
        files.append(record)

    enqueue(actor['name'], 'selected', 'actor')
    enqueue(skin.get('source_icon'), 'skin-editor', 'selected-inventory-icon')
    # Corresponding weapon view is a verified filename, not a substitute actor.
    if re.match(r'weapons?_', actor['name'], re.I):
        other = (re.sub(r'_3p\.adr$', '.adr', actor['name'], flags=re.I) if '_3p.' in actor['name'].lower()
                 else actor['name'][:-4]+'_3P.adr')
        if other.lower() != actor['name'].lower() and studio.packs.find(other):
            enqueue(other, actor['name'], 'alternate-weapon-view')
    related = [r for r in studio.catalog if row.get('itemId') and r.get('itemId') == row['itemId'] and
               not r.get('legacyNotes')]
    appearances = []
    for related_row in [row] + [r for r in related if r['id'] != row.get('id')]:
        if related_row.get('kind') != 'skin':
            continue
        parameters = studio.asset_catalog.groups[related_row['shaderGroup']]
        appearances.append({'entry': related_row, 'parameters': parameters})
        enqueue(related_row['name'], related_row['id'], 'appearance-fit')
        for name in related_row.get('appearanceTextures', []):
            enqueue(name, related_row['id'], 'appearance-texture')
        enqueue(related_row.get('icon'), related_row['id'], 'catalogue-icon')
    write_json(metadata/'appearance.json', {'variants': appearances, 'previewIsApproximate': True})

    items = table(studio.packs, 'ClientItemDefinitions.txt')
    # An ID chosen from Z1BR is not a Just Survive item ID, even when both
    # tables contain that number. Export the target binding separately.
    legacy_skin = skin.get('actor_source') not in (None, '', 'client')
    ids = {str(x) for x in (None if legacy_skin else skin.get('base_item'), row.get('itemId')) if x is not None}
    if legacy_skin and fallback is not None and skin.get('base_item'):
        target = [r for r in table(fallback.packs, 'ClientItemDefinitions.txt')
                  if r['ID'] == str(skin['base_item'])]
        write_json(metadata/'target-client-item.json', {'root': str(fallback.packs.root), 'items': target})
    if not ids:
        ids = {r['ID'] for r in items if r.get('MODEL_NAME', '').lower() == actor['name'].lower()}
    item_rows = [r for r in items if r['ID'] in ids]
    sets = {r.get('IMAGE_SET_ID') for r in item_rows}
    mappings = [r for r in table(studio.packs, 'ImageSetMappings.txt') if r.get('IMAGE_SET_ID') in sets]
    images = [r for r in table(studio.packs, 'Images.txt') if r.get('ID') in {m.get('IMAGE_ID') for m in mappings}]
    for image in images:
        enqueue(image.get('FILE_NAME'), 'Images.txt:'+image['ID'], 'inventory-icon')
    tables = {'ClientItemDefinitions.txt': item_rows,
              'Models.txt': [r for r in table(studio.packs, 'Models.txt') if r.get('MODEL_FILE_NAME', '').lower()
                             in {actor['name'].lower(), *(r['name'].lower() for r in related)}],
              'ImageSets.txt': [r for r in table(studio.packs, 'ImageSets.txt') if r.get('ID') in sets],
              'ImageSetMappings.txt': mappings, 'Images.txt': images}
    # Include relevant account conversion/category rows, with their source schema.
    all_inputs = table(studio.packs, 'AcctItemConversionInputItems.txt')
    all_mappings = table(studio.packs, 'AcctItemConversionGroupMappings.txt')
    all_conversions = table(studio.packs, 'AcctItemConversions.txt')
    group_ids = {r['CONVERSION_GROUP_ID'] for r in all_inputs if r.get('INPUT_ITEM_ID') in ids}
    conversion_ids = {r['ID'] for r in all_conversions if r.get('REWARD_ITEM_ID') in ids or r.get('ACCOUNT_ITEM_ID') in ids}
    conversion_ids.update(r['CONVERSION_ID'] for r in all_mappings if r.get('INPUT_GROUP_ID') in group_ids)
    group_ids.update(r['INPUT_GROUP_ID'] for r in all_mappings if r.get('CONVERSION_ID') in conversion_ids)
    tables['AcctItemConversions.txt'] = [r for r in all_conversions if r['ID'] in conversion_ids]
    tables['AcctItemConversionGroupMappings.txt'] = [r for r in all_mappings if r.get('CONVERSION_ID') in conversion_ids]
    tables['AcctItemConversionInputItems.txt'] = [r for r in all_inputs if r.get('CONVERSION_GROUP_ID') in group_ids]
    from .localization import Labels
    labels = Labels(studio.packs.root)
    write_json(metadata/'labels.json', {'source': str(labels.path), 'items': [
        {'itemId': r['ID'], 'nameId': r.get('NAME_ID'), 'name': labels.get(r.get('NAME_ID')),
         'descriptionId': r.get('DESCRIPTION_ID'), 'description': labels.get(r.get('DESCRIPTION_ID'))} for r in item_rows]})
    write_json(metadata/'table-rows.json', {'tables': tables, 'source': 'Installed client tables; original item classes retained'})
    for name, rows in tables.items():
        if not rows:
            continue
        raw = studio.packs.read(name)
        header = raw.decode('utf-8-sig').splitlines()[0]
        fields = [f.lstrip('#*') for f in header.split('^')]
        (metadata/name).write_text(header+'\n'+'\n'.join('^'.join(str(r.get(f) or '') for f in fields) for r in rows)+'\n', encoding='utf-8')

    template = next((e for e in effects if e['name'] == skin.get('template_effect')), None)
    if skin.get('template_effect') and template is None:
        missing.append({'name': skin['template_effect'], 'reason': 'Material effect template absent', 'requiredForSkin': True})
    if template:
        effective = {p['name']: skin.get('params', {}).get(p['name'], p['value']) for p in template['params']}
        write_json(metadata/'material-effect.json', {'template': template, 'effectiveParameters': effective,
                   'regionColours': skin.get('region_colors', []), 'animatedParts': skin.get('anim_parts'),
                   'note': 'Region colours require native appearance parameters, separately from this animated material effect.'})
        custom_names = {t['name'].lower() for t in skin.get('custom_textures', [])}
        for parameter in template['params']:
            value = str(effective[parameter['name']])
            if value.lower().endswith(('.dds', '.tga')) and basename(value).lower() not in custom_names:
                enqueue(value, template['name'], 'effect:'+parameter['name'])
        definitions = ET.fromstring(studio.packs.read('ActorModelMaterialDefinitions.xml'))
        wrapper = ET.Element('Definitions')
        for element in definitions:
            if element.get('name') == template['name']:
                wrapper.append(element)
        (metadata/'source-effect.xml').write_bytes(ET.tostring(wrapper, encoding='utf-8', xml_declaration=True))
    if skin:
        # Keep uploaded texture pixels and icon data in the editing project, not preview thumbnails.
        write_json(metadata/'skin-project.json', skin)
        from skinmaker import encode_dxt5
        import base64
        custom_dir = directory/'custom'
        custom_dir.mkdir()
        for texture in skin.get('custom_textures', []):
            data = encode_dxt5(texture['w'], texture['h'], bytearray(base64.b64decode(texture['rgba'], validate=True)), mips=True)
            (custom_dir/safe_asset_name(texture['name'])).write_bytes(data)
    borrowed = []
    enqueue('materials_3.xml', 'decoder', 'vertex-layout-and-material-definitions', False)

    while queue:
        name, recursive = queue.popleft()
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        if len(seen) > 1500:
            raise ValueError('Dependency graph exceeds 1,500 files')
        try:
            raw = studio.packs.read(name)
        except (ValueError, OSError) as error:
            raw = None
            if fallback is not None and fallback is not studio:
                try:
                    raw = fallback.packs.read(name)
                except (ValueError, OSError):
                    raw = None
            if raw is None:
                missing.append({'name': name, 'reason': str(error),
                                'requiredForSkin': name.lower().endswith(('.adr', '.dme', '.dds', '.tga'))})
                continue
            borrowed.append({'name': name, 'from': 'installed client',
                             "reason": "absent from the model's own build; the client ships it"})
        save_original(name, raw)
        if not recursive or name.lower().endswith(('.dds', '.tga', '.mrn', '.apx', '.cdt')):
            continue
        if name.lower().endswith('.adr'):
            root = ET.fromstring(raw)
            for alias in root.findall('./TextureAliases/Alias'):
                aliases.append({'actor': name, **alias.attrib, 'role': SEMANTICS.get(alias.get('semanticHash'), 'shader-texture')})
        if raw.startswith(b'DMOD'):
            try:
                model = Model(raw, studio.layouts)
                (metadata/(name+'.dmat')).write_bytes(model.dmat)
                write_json(metadata/(name+'.json'), {'summary': model.summary(), 'textures': model.textures,
                           'materialDefinitions': model.materials, 'originalRigAndWeightsPreservedInDME': True})
                for texture in model.textures:
                    enqueue(texture, name, 'embedded-material-texture')
            except ValueError as error:
                warnings.append(f'{name}: decoder limitation; original bytes retained: {error}')
        for match in REFERENCE.finditer(raw):
            reference = match.group().decode('ascii')
            if '<gender>' in reference.lower():
                for fit in ('Male', 'Female'):
                    enqueue(re.sub('<gender>', fit, reference, flags=re.I), name)
            else:
                enqueue(reference, name)

    write_json(metadata/'texture-bindings.json', {'aliases': aliases, 'references': links})
    if editable_maps:
        # Editing sources now include assembled per-material colour maps and both UV
        # sets, with the original DDS/rig data retained separately above.
        from .native_textures import native_composite
        from .textures import png
        editable = directory/'editable'
        editable.mkdir()
        _, _, source_model, _ = studio.model(identifier, lod)
        material_exports = []
        for mi, mesh in enumerate(source_model.meshes):
            try:
                product = native_composite(studio, identifier, mi, lod, maximum=None)
                path = f'material-{mi+1:02d}-colour.png'
                (editable/path).write_bytes(product['png'])
                w,h = product['width'],product['height']
                material_exports.append({'mesh':mi,'colour':'editable/'+path,'width':w,'height':h,'notes':product['notes']})
                for label,uvs in [('uv0',mesh.uvs),('uv1',mesh.uvs1)]:
                    if not uvs:continue
                    paths = ['M'+' L'.join(f'{uvs[n][0]*w:.3f},{uvs[n][1]*h:.3f}' for n in mesh.indices[i:i+3])+' Z'
                             for i in range(0,len(mesh.indices),3)]
                    (editable/f'material-{mi+1:02d}-{label}.svg').write_text(
                        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}"><path d="{" ".join(paths)}" fill="none" stroke="#ff00ff" stroke-width="0.6"/></svg>',encoding='utf-8')
            except (ValueError, OSError) as error:
                warnings.append(f'Material {mi+1} editable bake unavailable: {error}')
        from skin_layers import flatten
        for mi,(name,document) in enumerate((skin.get('layer_documents') or {}).items()):
            w,h,pixels = flatten(document)
            (editable/f'custom-material-{mi+1:02d}.png').write_bytes(png(w,h,pixels))
            write_json(editable/f'custom-material-{mi+1:02d}-layers.json',document)
        for mi,(name,document) in enumerate((skin.get('model_edits') or {}).items()):
            (editable/f'custom-weapon-{mi+1:02d}.obj').write_text(document['obj'],encoding='utf-8')
        write_json(metadata/'editable-materials.json',material_exports)
    try:
        _, selected, model, _ = studio.model(identifier, lod)
        images, preview_notes = studio.model_images(identifier, lod)
        preview = directory/'preview'
        preview.mkdir()
        (preview/'model.glb').write_bytes(glb_export(model, images))
        (preview/'model.obj').write_text(obj_export(model), encoding='utf-8')
        warnings.extend(preview_notes)
    except (ValueError, OSError) as error:
        warnings.append('Preview unavailable; original source package retained: '+str(error))
    warnings.append('GLB/OBJ are approximate stored-pose previews. Edit originals for full-resolution textures and preserved rig data.')
    manifest = {'schemaVersion': 1, 'kind': 'skin-source', 'actor': actor['name'], 'catalogueEntry': row,
                'files': files, 'references': links, 'missingDependencies': missing,
                'borrowedFromClient': borrowed,
                'requiredDependenciesPresent': not any(m['requiredForSkin'] for m in missing),
                'warnings': list(dict.fromkeys(warnings)), 'inGameValidated': False,
                'runtimeRequirements': ['prototype/reward/recipe links', 'category group and input mappings',
                    'native appearance parameters and gender fits', 'material effect binding',
                    'inventory grant and equip acknowledgement', 'localized names and item source description']}
    return studio.finish_project(project, directory, manifest)
