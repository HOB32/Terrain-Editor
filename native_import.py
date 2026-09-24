"""Preserve native assets when moving between Forgelight archive generations.

Container conversion is separate from runtime item registration. All imported
render assets get private names; a matching name in another build is never
evidence that its bytes are equivalent. Geometry/rig buffers and DDS mip chains
are copied exactly. Only parsed asset references and texture hashes change.
"""
from collections import deque
import hashlib
import copy
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from asset_studio.catalog import fingerprint
from asset_studio.dme import Model, Reader, material_hash
from asset_studio.packs import basename
import pack2tool as pack2

EXTENSIONS = ('.adr', '.dme', '.dmv', '.dma', '.dds', '.tga', '.mrn', '.cdt', '.apx')
RENDER = ('.adr', '.dme', '.dmv', '.dma', '.dds', '.tga')
ROLES = {-1295769314 & 0xffffffff: 'color', 789998085: 'normal',
         67211600: 'spec', 739857270: 'paintmask', 1716414136: 'detail'}


def material(data, rename=None, color_override=None):
    """Validate a DMAT and rewrite its string table and object texture hashes."""
    r = Reader(data)
    if r.take(4) != b'DMAT' or r.count() != 1:
        raise ValueError('Only DMAT v1 can be imported without changing the material')
    table = r.take(r.count(16*1024*1024))
    names = [n.decode('latin1') for n in table.split(b'\0') if n]
    rename = rename or {}
    mapped = {n: rename.get(basename(n).lower(), n) for n in names}
    hashes = {material_hash(n.upper()): n for n in names}
    output = bytearray(b'DMAT' + struct.pack('<I', 1))
    strings = b''.join(mapped[n].encode('latin1') + b'\0' for n in names)
    overrides = set(color_override.values()) if isinstance(color_override, dict) else {color_override} if color_override else set()
    for texture in sorted(overrides - set(mapped.values())):
        strings += texture.encode('latin1') + b'\0'
    output += struct.pack('<I', len(strings)) + strings
    count = r.count(1024)
    output += struct.pack('<I', count)
    bindings = []
    for _ in range(count):
        start = r.at
        head = r.take(16)
        _, length, _, parameters = struct.unpack('<4I', head)
        if parameters > 4096:
            raise ValueError('Too many material parameters')
        output += head
        texture_roles = {}
        for _ in range(parameters):
            ph = r.take(16)
            semantic, kind, datatype, size = struct.unpack('<4I', ph)
            raw = r.take(size)
            if kind == 4 and size == 4:
                value, = struct.unpack('<I', raw)
                name = hashes.get(value)
                override = (color_override.get(basename(name or '').lower())
                            if isinstance(color_override, dict) else color_override)
                if override and ROLES.get(semantic) == 'color':
                    texture_roles['color'] = override
                    raw = struct.pack('<I', material_hash(override.upper()))
                elif name:
                    if semantic in ROLES:
                        texture_roles[ROLES[semantic]] = basename(name)
                    raw = struct.pack('<I', material_hash(mapped[name].upper()))
                elif value and rename:
                    raise ValueError(f'Unresolved texture hash {value:08x}; cannot safely rename this material')
            output += ph + raw
        if r.at - start != length + 8:
            raise ValueError('Inconsistent DMAT material length')
        bindings.append(texture_roles)
    if r.at != len(data):
        raise ValueError('Unexpected DMAT trailer')
    return bytes(output), names, bindings


def dmat_bytes(data):
    if data.startswith(b'DMOD'):
        if len(data) < 12 or struct.unpack_from('<I', data, 4)[0] != 4:
            raise ValueError('Only DMOD v4 can be imported')
        length, = struct.unpack_from('<I', data, 8)
        if length > len(data)-12:
            raise ValueError('Truncated embedded material')
        return data[12:12+length]
    return data


def references(data):
    if data.startswith((b'DMOD', b'DMAT')):
        return material(dmat_bytes(data))[1]
    if data.lstrip().startswith(b'<'):
        root = ET.fromstring(data)
        return [basename(v) for e in root.iter() for v in e.attrib.values()
                if v.lower().endswith(EXTENSIONS)]
    return []


def rewrite(data, rename, color_override=None):
    if data.startswith(b'DMOD'):
        old = dmat_bytes(data)
        new = material(old, rename, color_override)[0]
        # The complete mesh, draw, bone-map and skeleton region stays byte exact.
        return data[:8] + struct.pack('<I', len(new)) + new + data[12+len(old):]
    if data.startswith(b'DMAT'):
        return material(data, rename, color_override)[0]
    if data.lstrip().startswith(b'<'):
        root = ET.fromstring(data)
        for e in root.iter():
            original_texture = basename(e.get('textureName', '')).lower()
            for k, v in list(e.attrib.items()):
                if v.lower().endswith(EXTENSIONS):
                    target = rename.get(basename(v).lower())
                    if target:
                        e.set(k, target)
            if color_override and e.tag == 'Alias' and ROLES.get(int(e.get('semanticHash', '0')) & 0xffffffff) == 'color':
                override = color_override.get(original_texture) if isinstance(color_override, dict) else color_override
                if override:e.set('textureName', override)
        return ET.tostring(root, encoding='utf-8', xml_declaration=True)
    return data


def bind_color_texture(files, report, texture, identity):
    """Give an edited skin private models with a real diffuse-texture binding.

    Scope by skin ID so two edits of the same old model cannot overwrite each
    other's materials. Only colour semantics change; normals/specular/geometry
    are retained. Old appearance ramps are kept as provenance, not applied over
    the user's replacement colour map.
    """
    prefix = 'Skin_' + hashlib.sha256(str(identity).encode()).hexdigest()[:12] + '_'
    rename = {name.lower(): prefix + name for name in files}
    if any(len(n) > 240 for n in rename.values()):
        raise ValueError('Imported asset name exceeds 240 characters')
    if isinstance(texture, dict):
        # Inputs use source names; the prepared material already has private names.
        texture = {row['output'].lower():texture[row['name'].lower()] for row in report['files']
                   if row['name'].lower() in texture}
        if not texture:raise ValueError('No source colour maps matched the baked textures')
    output = {rename[name.lower()]: rewrite(data, rename, texture) for name, data in files.items()}
    report = copy.deepcopy(report)
    report['actor'] = rename[report['actor'].lower()]
    report['actors'] = {old: rename[new.lower()] for old, new in report['actors'].items()}
    for row in report['files']:
        row['output'] = rename[row['output'].lower()]
        raw = output[row['output']]
        row.update(bytes=len(raw), outputSha256=hashlib.sha256(raw).hexdigest(),
                   preservedBytes=row['sourceSha256'] == hashlib.sha256(raw).hexdigest())
    if texture:
        report['sourceAppearances'] = report['appearances']
        report['appearances'] = []
        report['colorTextureOverride'] = {'texture': texture, 'boundToModels': True,
                                        'scope': prefix, 'replacesSourceAppearance': True}
        report['nativeAppearance'] = 'Edited colour map bound to private material copies; original normals and geometry retained.'
    else:
        for group in report['appearances']:
            group['actor'] = rename[group['actor'].lower()]
            for parameter in group['parameters'].values():
                if parameter.get('TEXTURE_DEFAULT'):
                    parameter['TEXTURE_DEFAULT'] = rename.get(parameter['TEXTURE_DEFAULT'].lower(), parameter['TEXTURE_DEFAULT'])
    report['bytes'] = sum(map(len, output.values()))
    # Check every resulting reference; the upload itself is encoded by SkinMaker.
    replacements = texture.values() if isinstance(texture,dict) else [texture] if texture else []
    known = {name.lower() for name in output} | {t.lower() for t in replacements}
    for name, data in output.items():
        for ref in references(data):
            if ref.lower().endswith(RENDER) and basename(ref).lower() not in known:
                raise ValueError(f'{name}: unresolved edited material reference {ref}')
    return output, report


def mesh_textures(actor, model):
    """Resolve each material by its actual hashes, then apply ADR overrides."""
    _, _, bindings = material(model.dmat)
    for a in actor['aliases']:
        if a.get('modelType', '0') != '0':
            continue
        role = ROLES.get(int(a.get('semanticHash', 0)) & 0xffffffff)
        index = int(a.get('materialIndex', 0))
        if role and 0 <= index < len(bindings):
            bindings[index][role] = basename(a['textureName'])
    return bindings


def related_actors(studio, actor):
    """Only verified alternate weapon views and body fits, never fuzzy matches."""
    names = [basename(actor)]
    if re.match(r'weapons?_', actor, re.I):
        stem = re.sub(r'_(3p|onground)\.adr$', '', actor, flags=re.I)
        stem = re.sub(r'\.adr$', '', stem, flags=re.I)
        names += [stem + suffix for suffix in ('.adr', '_3P.adr', '_OnGround.adr')]
    if re.match(r'su[r]?vivor(?:male|female)_', actor, re.I):
        names += [re.sub('Female', 'Male', actor, flags=re.I), re.sub('(?<!Fe)Male', 'Female', actor, flags=re.I)]
    return list(dict.fromkeys(n for n in names if studio.packs.find(n)))


def prepare(studio, client, actor, source='studio3'):
    from asset_studio.native_textures import texture_sources
    reader = texture_sources(studio)
    selected_row = studio.by_id.get(actor, {})
    selected_id = actor
    actor = studio.actor(actor)['name']
    actors = related_actors(studio, actor)
    variants = []
    if selected_row.get('kind') == 'skin':
        variants = [r for r in studio.catalog if r.get('kind') == 'skin' and
                    r.get('itemId') == selected_row['itemId'] and not r.get('legacyNotes')]
        if selected_row not in variants:
            variants.insert(0, selected_row)
        actors = list(dict.fromkeys(actors + [r['name'] for r in variants]))
    prefix = 'Hub_' + re.sub('[^a-z0-9]', '', source.lower())[:12] + '_' + fingerprint(studio.packs)[:8] + '_'
    pending = deque(actors)
    for row in variants:
        pending.extend(row.get('appearanceTextures', []))
    originals, missing, external, errors, links, shared = {}, [], [], [], [], []
    while pending:
        name = basename(pending.popleft())
        key = name.lower()
        if key in originals or any(x['name'].lower() == key for x in missing+external):
            continue
        if len(originals) >= 1500:
            raise ValueError('Native import exceeds 1,500 dependencies')
        entry = reader.find(name)
        if not entry:
            record = {'name': name, 'required': name.lower().endswith(RENDER)}
            if record['required']:
                missing.append(record)
            else:
                record['availableInClient'] = client.packs.find(name) is not None
                external.append(record)
            continue
        raw = reader.read(name)
        if reader.source(name) is not studio.packs:
            shared.append({'name': name, 'sourceRoot': str(reader.source(name).root),
                           'sourcePack': str(entry.pack), 'sha256': hashlib.sha256(raw).hexdigest(),
                           'reason': 'Exact referenced DDS absent from selected build; supplied by installed current client.'})
        originals[key] = (name, raw, entry)
        try:
            refs = references(raw)
            links += [{'from': name, 'to': basename(n)} for n in refs]
            pending.extend(refs)
        except (ValueError, ET.ParseError, struct.error) as e:
            errors.append(f'{name}: {e}')
    rename = {key: prefix + name for key, (name, _, _) in originals.items()}
    files, records = {}, []
    for key, (name, raw, entry) in originals.items():
        if len(rename[key]) > 240:
            errors.append(f'{name}: imported asset name is too long')
            continue
        in_client = client.packs.find(name)
        same = bool(in_client and client.packs.read(name) == raw)
        try:
            converted = rewrite(raw, rename)
            if raw.startswith(b'DMOD'):
                Model(raw, studio.layouts)
                Model(converted, client.layouts)  # verify current client's vertex layouts
            files[rename[key]] = converted
            records.append({'name': name, 'output': rename[key], 'bytes': len(converted),
                            'sourcePack': str(entry.pack), 'sourceSha256': hashlib.sha256(raw).hexdigest(),
                            'outputSha256': hashlib.sha256(converted).hexdigest(),
                            'clientMatch': 'identical' if same else 'different' if in_client else 'absent',
                            'preservedBytes': raw == converted})
        except (ValueError, struct.error, ET.ParseError) as e:
            errors.append(f'{name}: {e}')
    # Re-parse outputs and ensure every rewritten rendering reference resolves.
    outputs = {n.lower() for n in files}
    for name, raw in files.items():
        for ref in references(raw):
            if basename(ref).lower() not in outputs and ref.lower().endswith(RENDER):
                errors.append(f'{name}: unresolved rendering reference {ref}')
    appearances = []
    for row in variants:
        parameters = copy.deepcopy(studio.asset_catalog.groups[row['shaderGroup']])
        for parameter in parameters.values():
            name = parameter.get('TEXTURE_DEFAULT')
            if name:
                parameter['TEXTURE_DEFAULT'] = rename.get(basename(name).lower(), name)
        appearances.append({'sourceItemId': row['itemId'], 'sourceGroupId': row['shaderGroup'],
                            'actor': rename[row['name'].lower()], 'gender': row.get('gender'),
                            'parameters': parameters, 'mappingSource': row.get('mappingSource'),
                            'identityCheck': row.get('identityCheck') or ('Source item name ID and exact model filename' if getattr(studio.asset_catalog, 'strict_appearances', False) else 'See source catalogue provenance')})
    manifest = {'schemaVersion': 1, 'kind': 'native-model-import', 'source': source,
                'sourceRoot': str(studio.packs.root), 'sourceActor': actor,
                'sourceCatalogueId': selected_id if selected_row else None, 'appearances': appearances,
                'actor': rename.get(actor.lower()), 'actors': {n: rename[n.lower()] for n in actors},
                'files': records, 'missing': missing, 'externalDependencies': external,
                'sharedTextures': shared,
                'errors': sorted(set(errors)), 'references': links, 'ready': not missing and not errors,
                'inGameValidated': False, 'bytes': sum(map(len, files.values())),
                'collisionCount': sum(r['clientMatch'] == 'different' for r in records),
                'nativeAppearance': 'Original ADR aliases and embedded material parameters; no generated finish or paint mask.',
                'runtimeRequirements': ['Bind the imported actor/views to the chosen current-client item on the local server.',
                                        'Validate animation sets, skeleton attachments and equip behaviour in game.'],
                'warnings': ['An inventory icon alone cannot reconstruct a server-defined cosmetic appearance.']}
    if external:
        manifest['warnings'].append('External animation/physics references are listed separately; asset validation does not verify their runtime behaviour.')
    if shared:
        manifest['warnings'].append('Shared textures from the current client are listed with their archive and checksum; these are not claimed to be original legacy bytes.')
    if appearances:
        manifest['runtimeRequirements'].insert(1, 'Allocate native shader groups for the supplied appearance parameters and map them to the imported actor/item; source numeric IDs are provenance only.')
        manifest['nativeAppearance'] = 'Original source appearance groups, textures, ADR aliases and embedded material parameters; no generated finish.'
    return files, manifest


def require_ready(manifest):
    if not manifest['ready']:
        details = manifest['errors'] + ['Missing ' + x['name'] for x in manifest['missing']]
        raise ValueError('Import needs attention: ' + '; '.join(details[:8]))


class NativeImports:
    def __init__(self, bridge):
        self.bridge = bridge

    def studio(self, source):
        if source == 'pack':
            # Saved drafts from the first depot integration used this alias.
            return self.bridge.skins.depot_for(source)
        if source not in ('client', 'studio2', 'studio3'):
            raise ValueError('Choose Current Z1BR, Just Survive, or the KotK depot')
        return self.bridge.studio() if source == 'client' else self.bridge.depot_studio('/'+source)

    def sources(self):
        b = self.bridge
        return {'sources': [{'id': source, 'label': label, 'root': str(root), 'available': Path(root).is_dir()}
                            for source, label, root in [
                                ('studio3', 'Just Survive', b.depot_roots['/studio3']),
                                ('client', 'Current Z1BR', b.skins.assets_dir()),
                                ('studio2', 'King of the Kill depot', b.depot_roots['/studio2'])]]}

    def catalog(self, source):
        from asset_studio.localization import plain_label
        s = self.studio(source)
        rows = [dict(r, label=plain_label(r.get('displayName') or r.get('description') or r['name']))
                for r in s.catalog if r['available'] and not r.get('legacyNotes')]
        formats = sorted(set(getattr(s.packs, 'formats', {}).values())) or ['pack2']
        return {'models': rows, 'source': source, 'root': str(s.packs.root), 'formats': formats,
                'archives': s.packs.archive_count, 'assets': len(s.packs.entries)}

    def inspect(self, body):
        s = self.studio(body.get('source', 'studio3'))
        _, report = prepare(s, self.bridge.studio(), body['actor'], body.get('source', 'studio3'))
        return report

    def refuse_vehicle_skin(self, body):
        # The library disables these actions for a vehicle skin, but the request
        # can come from anywhere, and the draft it used to make was a weapon
        # finish on a car: buildable, equippable as a gun, and never a car skin.
        row = self.studio(body.get('source', 'studio3')).by_id.get(body.get('actor'), {})
        if row.get('vehicle'):
            raise ValueError('A vehicle skin is a shader group the server gives a vehicle: it has no model, item class or equip slot of '
                             'its own, so it cannot become a Skin Maker draft or an equippable item. View it here, or download its '
                             'textures to work from.')

    def draft(self, body):
        self.refuse_vehicle_skin(body)
        report = self.inspect(body)
        require_ready(report)
        row = self.studio(report['source']).by_id.get(body['actor'], {})
        base = body.get('baseItem') or None
        if base and str(base) not in self.bridge.skins.tables()['items']:
            raise ValueError('Choose a base item from the current client')
        return {'skin': {'id': None, 'name': body.get('name') or Path(report['sourceActor']).stem + ' Original',
                         'actor': report['sourceActor'], 'actor_source': report['source'],
                         'actor_source_root': report['sourceRoot'],
                         'source_catalogue_id': report['sourceCatalogueId'],
                         'source_icon': row.get('icon'), 'source_icon_source': report['source'],
                         'icon_tint': {'color': '#ffffff', 'strength': 0, 'brightness': 1, 'lift': 0},
                         'native_import': True, 'base_item': str(base) if base else None,
                         'asset_only': not bool(base), 'template_effect': None, 'params': {},
                         'region_colors': [], 'custom_textures': [], 'as_skin_class': False},
                'report': report}

    def package(self, body):
        self.refuse_vehicle_skin(body)
        source = body.get('source', 'studio3')
        s = self.studio(source)
        files, report = prepare(s, self.bridge.studio(), body['actor'], source)
        require_ready(report)
        identifier, folder = s.new_project(report['sourceActor'])
        assets = [(pack2.name_hash(n), data, True, 1) for n, data in files.items()]
        assets.append((pack2.NAMELIST_HASH, pack2.build_namelist(list(files)), True, 1))
        pack2.write_archive(str(folder/'native-import.pack2'), assets)
        # Verify container conversion against the bytes actually written.
        info = pack2.read_archive(str(folder/'native-import.pack2'))
        expected = {pack2.name_hash(n): raw for n, raw in files.items()}
        with (folder/'native-import.pack2').open('rb') as archive:
            for entry in info['entries']:
                if entry['hash'] in expected and pack2.read_asset(archive, entry) != expected[entry['hash']]:
                    raise ValueError('Archive round-trip verification failed')
        report['archiveRoundTripVerified'] = True
        (folder/'runtime-bindings.json').write_text(json.dumps({
            'source': source, 'actors': report['actors'], 'appearances': report['appearances'], 'inGameValidated': False,
            'requiredSteps': report['runtimeRequirements']}, indent=2), encoding='utf-8')
        result = s.finish_project(identifier, folder, report)
        base = '/studio' if source == 'client' else '/'+source
        result['download'] = result['download'].replace('/api/', '/api'+base+'/')
        return result
