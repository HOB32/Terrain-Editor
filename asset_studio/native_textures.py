"""Resolve declared skin textures and compose editable colour maps on native UVs."""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import xml.etree.ElementTree as ET

from .dme import material_hash
from .packs import basename
from .textures import decode_dds, png


class TextureSources:
    """Never replace a source asset. Supplement missing, exact-name DDS only."""
    def __init__(self, primary, fallback=None):
        self.primary, self.fallback = primary, fallback

    def source(self, name):
        if self.primary.find(name):
            return self.primary
        if str(name).lower().endswith('.dds') and self.fallback and self.fallback.find(name):
            return self.fallback
        return None

    def find(self, name):
        source = self.source(name)
        return source.find(name) if source else None

    def read(self, name):
        source = self.source(name)
        if not source:
            raise ValueError('Texture absent from connected game files: '+basename(name))
        raw = source.read(name)
        if source is not self.primary and not raw.startswith(b'DDS '):
            raise ValueError('Shared texture is not a DDS: '+basename(name))
        return raw


def texture_sources(studio):
    return TextureSources(studio.packs, getattr(studio, 'texture_fallback', None))


TINT_PARAMETERS = frozenset(material_hash(name) for name in ('BaseTintMidtoneA', 'BaseTintMidtoneB', 'DecalTint', 'TilingTint'))
GLASS_MATERIALS = frozenset(material_hash(name) for name in ('VehicleGlass', 'ObjectGlass'))
VEHICLE_MATERIAL = material_hash('Vehicle')


def _controls_are_neutral(reader, normal):
    """Whether a normal map's control channels switch every tint layer off.

    Red picks the base-tint ramp (high A, low B, middle neither) and blue masks
    the tiling layer. A car interior is authored red 0.51, blue 0 on every
    texel: no ramp, no tiling. None when there is no map to judge by.
    """
    if not normal or not reader.find(normal):
        return None
    try:
        width, height, data = decode_dds(reader.read(normal), maximum=64)
    except ValueError:
        return None
    texels = width*height
    middle = sum(1 for at in range(0, texels*4, 4) if 102 <= data[at] <= 153)
    unmasked = sum(1 for at in range(0, texels*4, 4) if data[at+2] < 26)
    return middle >= .99*texels and unmasked >= .99*texels


@lru_cache(maxsize=8)
def skinned_meshes(studio, identifier, lod=0):
    """For each mesh, None if a shader group is applied to it, else why it is not.

    A weapon is one mesh and one material, so "apply the skin to every mesh" was
    never tested. A car is a body, glass and an interior, in no fixed order, and
    the game applies a vehicle's shader group to the whole actor: what keeps the
    seats and windscreen their own colour is the materials, not the mesh list.
    Three things tell the parts apart, all read from the model itself:
    a material that declares no tint parameters cannot take a skin at all (the
    Offroader and Sedan interiors); the glass materials are glass; and an
    interior built on the body's own Vehicle material (pickup truck, police car)
    has a normal map whose control channels switch the ramps and tiling off
    everywhere, which leaves only a body decal to land on it by accident.
    If nothing separates the meshes, every mesh is skinned, as before.
    """
    from native_import import mesh_textures
    actor, _, model, _ = studio.model(identifier, lod)
    declared = getattr(model, 'material_parameters', None)
    count = len(model.meshes)
    reasons = [None]*count
    if count < 2 or not declared or len(declared) < count:
        return tuple(reasons)
    for i in range(count):
        if not declared[i] & TINT_PARAMETERS:
            reasons[i] = 'its material declares no tint parameters'
        elif model.materials[i] in GLASS_MATERIALS:
            reasons[i] = 'it is glass'
    chosen = dict(actor, aliases=[dict(a, modelType='0') for a in actor['aliases']
                                 if a.get('modelType', '0') == str(lod)])
    bindings = mesh_textures(chosen, model)
    reader = texture_sources(studio)
    neutral = {i: _controls_are_neutral(reader, bindings[i].get('normal') if i < len(bindings) else None)
               for i in range(count) if reasons[i] is None and model.materials[i] == VEHICLE_MATERIAL}
    if any(state is False for state in neutral.values()):
        for i, state in neutral.items():
            if state:
                reasons[i] = 'it is an interior: its normal map switches the tint ramps and the tiling layer off'
    if all(reasons):
        return tuple([None]*count)
    return tuple(reasons)


@lru_cache(maxsize=4)
def native_composite(studio, identifier, mesh_index=0, lod=0, maximum=512, overlay=False):
    """Return a colour PNG plus independently editable source layers and metadata.

    With `overlay`, a decal that lives on the surface rather than in the main
    UVs is left out of the colour map and returned beside it, tinted, with the
    decal coordinate of every vertex, for a viewer to draw where the game does.
    """
    from native_import import mesh_textures
    from .appearance import compose, layer_maps
    from skin_transfer import uses_decal_uv_set, decal_through_uv1
    actor, selected, model, colours = studio.model(identifier, lod)
    chosen = dict(actor, aliases=[dict(a, modelType='0') for a in actor['aliases']
                                 if a.get('modelType', '0') == str(lod)])
    bindings = mesh_textures(chosen, model)
    if not 0 <= mesh_index < len(model.meshes):
        raise ValueError('Choose a mesh in the selected model')
    roles = bindings[mesh_index] if mesh_index < len(bindings) else {}
    colour = roles.get('color') or colours[mesh_index]
    if not colour:
        raise ValueError('No colour texture is declared for this mesh')
    reader = texture_sources(studio)
    raw = reader.read(colour)
    if maximum is None:
        height, width = struct.unpack_from('<II', raw, 12)
        maximum = max(width, height)
    width, height, base = decode_dds(raw, maximum=maximum)
    row = studio.by_id.get(identifier, {})
    parameters = deepcopy(studio.asset_catalog.groups.get(row.get('shaderGroup'), {}))
    left_alone = skinned_meshes(studio, identifier, lod)[mesh_index] if parameters else None
    if left_alone:
        return {'png': png(width, height, base), 'width': width, 'height': height, 'layers': {'base': (width, height, base)},
                'originals': dict(roles), 'parameters': studio.asset_catalog.groups.get(row.get('shaderGroup'), {}),
                'actor': actor['name'], 'mesh': selected['name'], 'meshIndex': mesh_index,
                'notes': [f'Material {mesh_index+1} keeps its own colour: the skin does not reach it because {left_alone}.'],
                'approximate': True, 'skinned': False}
    maps = layer_maps(reader, parameters, maximum)
    from .catalog import shipped_texture
    originals = dict(roles)
    # Engine defaults named by source path (…/DefaultTextures/black.tga) ship as DDS.
    originals.update({k: shipped_texture(reader, p['TEXTURE_DEFAULT']) or basename(p['TEXTURE_DEFAULT'])
                      for k,p in parameters.items() if p.get('TEXTURE_DEFAULT')})
    unresolved = sorted({name for name in originals.values() if not reader.find(name)})
    if unresolved:
        raise ValueError('Missing native textures: '+', '.join(unresolved))
    details = decode_dds(reader.read(roles['detail']), maximum=maximum) if roles.get('detail') else None
    if roles.get('paintmask') and basename(roles['paintmask']).lower() not in ('white.dds','black.dds','grey.dds'):
        maps['PaintMask'] = decode_dds(reader.read(roles['paintmask']), maximum=maximum)
    layers = {'base': (width,height,base)}
    notes = []
    for semantic, data in maps.items():
        layers[semantic] = data
    from .tint_projection import project_layers, decal_vertex_coordinates, enabled
    if roles.get('normal'):
        maps['NormalControls'] = decode_dds(reader.read(roles['normal']), maximum=maximum)
    laid_over = None
    if overlay and 'DecalTint' in maps and enabled(parameters, 'ShowDecalTint'):
        coordinates = decal_vertex_coordinates(model.meshes[mesh_index], parameters)
        if coordinates:
            from .appearance import tinted_decal
            laid_over = {'image': tinted_decal(maps.pop('DecalTint'), parameters), 'uvs': coordinates}
    projected = project_layers(model.meshes[mesh_index], maps, parameters, width, height)
    maps.update(projected)
    maps['ProjectedLayers'] = True
    layers.update({'placed-'+k: v for k,v in projected.items()})
    if laid_over:
        notes.append('The decal is drawn over the model in its own coordinates, as the game places it; tiling is baked on this material.')
    else:
        notes.append('Decal border sampling, second UVs and triplanar tiling are baked on this material. Overlapping UVs may limit the bake.')
    if 'DecalTint' in projected and not any(projected['DecalTint'][2][3::4]):
        notes.append('The declared decal placement covers no texels on this mesh. Check the appearance-group mapping against this game build; a repeating decal was not substituted.')
    image, warnings = compose(width,height,base,parameters,maps,details)
    return {'png':image,'width':width,'height':height,'layers':layers,'originals':originals,
            'parameters':studio.asset_catalog.groups.get(row.get('shaderGroup'), {}),
            'actor':actor['name'],'mesh':selected['name'],'meshIndex':mesh_index,
            'notes':notes+warnings,'approximate':True,'decal':laid_over}


def export_textures(studio, identifier):
    """Export full-size edit PNGs, source DDS, UV guides and appearance parameters."""
    from .studio import safe_asset_name
    from .localization import plain_label
    actor, selected, model, _ = studio.model(identifier)
    products = [native_composite(studio, identifier, i, maximum=None) for i in range(len(model.meshes))]
    identifier_out, folder = studio.new_project(actor['name'])
    for name in ('editable','layers','originals','metadata'):
        (folder/name).mkdir()
    reader = texture_sources(studio)
    manifest = {'kind':'native-skin-textures','label':plain_label(studio.by_id.get(identifier,{}).get('displayName') or actor['name']),
                'sourceRoot':str(studio.packs.root),'sourceCatalogueId':identifier,'actor':actor['name'],
                'editable':[],'originals':[],'sharedTextures':[],'previewIsApproximate':True}
    done = set()
    for i, product in enumerate(products):
        filename=f'mesh-{i+1:02d}-colour.png'
        (folder/'editable'/filename).write_bytes(product['png'])
        manifest['editable'].append({'path':'editable/'+filename,'mesh':product['mesh'],'meshIndex':i,
                                     'width':product['width'],'height':product['height'],'notes':product['notes']})
        for role,(w,h,data) in product['layers'].items():
            (folder/'layers'/f'mesh-{i+1:02d}-{role}.png').write_bytes(png(w,h,data))
        # SVG remains sharp at native resolution and opens as a layer in image editors.
        mesh=model.meshes[i];w=product['width'];h=product['height'];segments=[]
        for at in range(0,len(mesh.indices)-2,3):
            tri=[mesh.uvs[n] for n in mesh.indices[at:at+3]]
            segments.append('M'+' L'.join(f'{u*w:.3f},{v*h:.3f}' for u,v in tri)+' Z')
        svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><path d="{" ".join(segments)}" fill="none" stroke="#ff00ff" stroke-width="0.6"/></svg>'
        (folder/'editable'/f'mesh-{i+1:02d}-uv.svg').write_text(svg,encoding='utf-8')
        for name in sorted(set(product['originals'].values())):
            if name.lower() in done:continue
            done.add(name.lower());data=reader.read(name);owner=reader.source(name)
            out=safe_asset_name(name);(folder/'originals'/out).write_bytes(data)
            entry={'name':out,'path':'originals/'+out,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
                   'sourcePack':str(owner.find(name).pack),'sourceRoot':str(owner.root),'supplemented':owner is not studio.packs}
            manifest['originals'].append(entry)
            if entry['supplemented']:manifest['sharedTextures'].append(entry)
    (folder/'metadata'/'appearance.json').write_text(json.dumps(products[0]['parameters'],indent=2),encoding='utf-8')
    return studio.finish_project(identifier_out,folder,manifest)
