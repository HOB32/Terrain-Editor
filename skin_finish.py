"""Compile editor part choices into textures the stock material effect can read.

Part numbers belong to the editor, not the game's three-channel selector. One
union mask represents every animated part; ordinary paint is diffuse colour,
never a stack of emissive material effects.
"""
import base64
import hashlib
import math
import re


# How the game reads a finish mask (Character.fxo, techniques Multiscroll and MultiscrollOpaque,
# decoded 2026-09-25): the pixel shader samples maskTexture at the model-space POSITION projected
# on three planes (blended by the normal), times maskScaleOffset.xy plus .zw - never at the UVs.
# The UVs only read the _N map, whose R/B channels hold the three regions maskSelector picks. So
# a mask drawn in UV space cannot work in game: with the zero scale it needs, every pixel reads
# the one texel at (.zw) = (0,0), which is black on every UV layout - the whole finish vanished
# (Unicorn AR-15). Only a shipped finish's own mask (already in the game's projection) or a
# plain white one can go to the game.
NEUTRAL_MASKS = ('white.dds', 'white_mask.dds', 'white_square.dds')
ZERO4 = '0.000000 0.000000 0.000000 0.000000'
ALL_REGIONS = '1.000000 1.000000 1.000000 0.000000'


def game_mask(maker, skin):
    """(mask params the game can use, note or None) for a skin's finish."""
    template = next((e for e in maker.effects() if e['name'] == skin.get('template_effect')), {})
    effective = {p['name']: p['value'] for p in template.get('params', [])}
    effective.update(skin.get('params', {}))
    custom = {t['name'].lower() for t in skin.get('custom_textures', [])}
    selector = effective.get('maskSelector') or ALL_REGIONS
    try:
        if not any(abs(float(v)) > 1e-6 for v in selector.split()[:3]):
            selector = ALL_REGIONS          # no region at all would hide the finish
    except ValueError:
        selector = ALL_REGIONS
    mask = '' if skin.get('ignore_template_mask') else effective.get('maskTexture', '')
    if mask and mask.lower() not in NEUTRAL_MASKS and mask.lower() not in custom:
        return {'maskTexture': mask, 'maskScaleOffset': effective.get('maskScaleOffset', ZERO4),
                'maskSelector': selector}, None
    note = None
    if mask.lower() in custom:
        note = (f'The animation mask {mask} is drawn on the texture (UV) layout, and the game projects '
                "finish masks from the model's shape instead, so it cannot shape the animation in game: "
                'the finish plays over the whole model.')
    return {'maskTexture': 'White_Mask.dds', 'maskScaleOffset': ZERO4, 'maskSelector': selector}, note


STOCK_ONLY = ('squashX', 'squashY', 'squashZ', 'alphaX', 'alphaY', 'alphaZ',
              'flowPulse', 'flowPeriod')


def part_ids(rgba, indexed):
    if indexed:
        return [rgba[i] + 256*rgba[i+1] for i in range(0, len(rgba), 4)]
    return [next((c+1 for c in range(3) if rgba[i+c] > 127), 0)
            for i in range(0, len(rgba), 4)]


def animation_pixels(ids, enabled):
    out = bytearray(len(ids)*4)
    for i, part in enumerate(ids):
        value = 255 if 0 < part <= len(enabled) and enabled[part-1] else 0
        out[i*4:i*4+4] = bytes((value, value, value, 255))
    return out


def paint_pixels(width, height, base, mask_width, mask_height, ids, colours):
    """The same linear-space paint/detail calculation used by the editor."""
    out = bytearray(base)
    palette = []
    for row in colours:
        if not row or not row.get('on'):
            palette.append(None); continue
        value = row.get('color', '')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError('Invalid part paint colour: '+str(value))
        palette.append([(int(value[k:k+2],16)/255)**2.2 for k in (1,3,5)])
    linear = [(max(i/255, 1e-4))**2.2 for i in range(256)]
    for y in range(height):
        my = min(mask_height-1, int((y+.5)*mask_height/height))
        for x in range(width):
            mx = min(mask_width-1, int((x+.5)*mask_width/width))
            part = ids[my*mask_width+mx]
            colour = palette[part-1] if 0 < part <= len(palette) else None
            if colour is None: continue
            i = (y*width+x)*4
            luminance = sum(linear[base[i+c]]*weight for c,weight in enumerate((.3,.59,.11)))
            detail = min(1.25, max(0, .42+luminance*1.15))
            out[i:i+3] = bytes(round(min(1,c*detail)**(1/2.2)*255) for c in colour)
    return out


def compile_finish(maker, skin):
    """Build derived files without mutating the editable project or its uploads."""
    result = {'assets': {}, 'params': {}, 'colours': {}, 'report': None}
    from skin_layers import compile_layers, flatten
    layer_assets, layer_colours, layer_pixels = compile_layers(maker, skin)
    result['assets'].update(layer_assets); result['colours'].update(layer_colours)
    if layer_colours: result['report'] = {'version':2, 'layerMaterials':list(layer_colours), 'inGameValidated':False}
    painted = any(r and r.get('on') for r in skin.get('region_colors', []))
    enabled = skin.get('anim_parts')
    def finish_decals():
        if skin.get('native_import'):return
        from skinmaker import encode_dxt5
        from skin_layers import _is_third_person
        # Third-person documents last, so their decals dress first person too (as the layers do).
        for original,document in sorted((skin.get('layer_documents') or {}).items(),key=lambda kv:_is_third_person(kv[0])):
            overlays=[l for l in document.get('layers',[]) if l.get('after_paint')]
            if not overlays:continue
            w,h,pixels=flatten({**document,'layers':overlays},layer_pixels[original])
            name='Decal_'+hashlib.sha256((str(skin['id'])+original).encode()).hexdigest()[:16]+'.dds'
            result['assets'][name]=encode_dxt5(w,h,pixels,mips=True)
            from skin_layers import _twins,_is_third_person
            documents={d.lower() for d in skin.get('layer_documents') or {}}
            for texture in [original]+_twins(original):      # first- and third-person map alike
                # A first-person document's decal does not take a third-person map that has its own.
                if texture!=original and texture in documents and not _is_third_person(original):continue
                result['colours'][texture]=name
    if skin.get('native_import') or (not painted and enabled is None):
        mask = str((skin.get('params') or {}).get('maskTexture') or '').lower()
        if not skin.get('native_import') and mask in {t['name'].lower() for t in skin.get('custom_textures', [])}:
            params, note = game_mask(maker, skin)
            result['params'].update(params)
            result['report'] = dict(result['report'] or {'version': 1, 'inGameValidated': False}, gameMaskNote=note)
        finish_decals()
        return result
    from asset_studio.paintmask import declared_mask
    from asset_studio.native_textures import native_composite, texture_sources
    from native_import import mesh_textures
    from skin_transfer import _png_rgba
    from skinmaker import decode_dds, encode_dxt5, encode_raw
    source = skin.get('actor_source') or 'client'
    studio = maker.studio_for_source(source)
    identifier = skin.get('source_catalogue_id') or skin.get('actor') or maker.guess_actor(skin['base_item'])
    actor, selected, model, _ = studio.model(identifier)
    declared = declared_mask(studio, actor['name'])
    custom=skin.get('model_edits',{}).get(selected['name'])
    if custom:
        from weapon_mesh import rebuild, geometry_mask
        _,model,_=rebuild(studio.packs.read(selected['name']),studio.layouts,custom['obj'],float(custom['maxDistance']))
        _,_,index=geometry_mask(model,int(skin.get('part_count') or 3))
        mw=mh=512; ids=part_ids(index,True)
    elif declared and int(skin.get('part_count') or 3) <= 3:
        # past three parts the shipped RGB mask cannot hold them: derived below
        mw, mh, rgba = decode_dds(studio.packs.read(declared))
        ids = part_ids(rgba, False)
    else:
        mask = maker.paint_mask_for(actor['name'], source, regions=skin.get('part_count') or 3)
        mw, mh = mask['w'], mask['h']
        index = maker._region_masks.get(mask.get('index'))
        ids = part_ids(index['rgba'] if index else mask['rgba'], bool(index))
    prefix = 'Finish_'+hashlib.sha256(str(skin['id']).encode()).hexdigest()[:12]
    report = {'version':1, 'actor':actor['name'], 'regionCount':max(ids, default=0),
              'paintedParts':[i for i,r in enumerate(skin.get('region_colors', [])) if r and r.get('on')],
              'animatedParts':None if enabled is None else [i for i,on in enumerate(enabled) if on],
              'paintTextures':[], 'projection':'model UVs', 'inGameValidated':False}
    if enabled is not None:
        name = prefix+'_Animation.dds'
        rgba = animation_pixels(ids, enabled)
        # The editor's own coverage mask (UV space) is measured for the report only: the game
        # cannot read a UV mask (see game_mask), so it is not shipped.
        # Preserve a custom effect mask by multiplying it into the selected parts.
        template = next((e for e in maker.effects() if e['name']==skin.get('template_effect')), {})
        effective = {p['name']:p['value'] for p in template.get('params', [])}
        effective.update(skin.get('params', {}))
        # Multiplying the template's own mask in is what keeps a shipped finish
        # looking like itself. It is also what makes a NEW animation almost
        # invisible: the Imperial shotgun's mask covers a twentieth of the gun,
        # so asking for part A drops its coverage from 0.231 to 0.026. Anyone
        # animating a part rather than reproducing the shipped skin wants the
        # part, so it can be turned off - which is the same thing the code
        # already does for a neutral white mask.
        old = '' if skin.get('ignore_template_mask') else effective.get('maskTexture', '')
        bare = sum(rgba[::4])          # what the chosen parts cover before any finish mask
        # white_square.dds is the third spelling of a blank mask - 16x16, 255
        # everywhere - and the Nautilus shotgun's finish uses it. Multiplying
        # it in changes nothing but costs a pass over the whole mask.
        if old and old.lower() not in ('white.dds', 'white_mask.dds', 'white_square.dds'):
            texture = next((t for t in skin.get('custom_textures', []) if t['name'].lower()==old.lower()), None)
            if texture:
                w,h,pixels = texture['w'], texture['h'], base64.b64decode(texture['rgba'])
            else:
                w,h,pixels = decode_dds(maker.read_named(old))
            transform = [float(v) for v in effective.get('maskScaleOffset','0 0 0 0').split()]
            if len(transform)!=4 or not all(math.isfinite(v) for v in transform):
                raise ValueError('Invalid maskScaleOffset')
            sx,sy,ox,oy=transform
            transform_on = abs(sx)+abs(sy)>0.0001
            for y in range(mh):
                for x in range(mw):
                    i=(y*mw+x)*4
                    if not rgba[i]:continue
                    u,v=(x+.5)/mw,(y+.5)/mh
                    if transform_on:u,v=u*sx+ox,v*sy+oy
                    px,py=int((u%1)*w)%w,int((v%1)*h)%h
                    value=pixels[(py*w+px)*4]
                    rgba[i:i+3]=bytes((value,)*3)
        coverage = sum(rgba[::4])/(255*mw*mh)
        params, note = game_mask(maker, skin)
        result['params'].update(params)
        report.update(animationMask=params['maskTexture'], animationCoverage=coverage)
        present = set(ids)
        if any(enabled) and any(0 < part <= len(enabled) and not enabled[part-1] for part in present):
            note = ((note + ' ') if note else '') + (
                'The game cannot limit an animation to the parts picked here (it chooses parts only by '
                "the regions baked into the model's normal map), so it plays on the whole model.")
        if note:
            report['gameMaskNote'] = note
        if not any(enabled):
            result['params'].update(brightness1='0.000000',brightness2='0.000000')
        elif coverage <= 0.0:
            # Selected parts that light nothing. This happened silently: a
            # weapon whose shipped paint mask has three regions ignores a
            # fourth part, and the skin still shipped a lit effect covering
            # no texels at all. Say so rather than build an invisible finish.
            asked = [i for i, on in enumerate(enabled) if on]
            report['animationNote'] = (
                f'The selected animation part(s) {asked} cover none of this model. '
                f'Its mask divides into {max(ids, default=0)} part(s), and a part past that has no '
                'texels of its own. Choose a part within that count, or turn the animated finish off.')
        elif bare and sum(rgba[::4]) < bare*0.5:
            # Judged against the part itself, not an absolute figure: the
            # Imperial's mask leaves 11% of part A, which is the complaint.
            kept = sum(rgba[::4])/bare
            report['animationNote'] = (
                f'The finish you chose brings its own mask ({old}), which is multiplied into the parts you '
                f'picked and leaves {kept:.0%} of them animated - {coverage:.1%} of the model. Tick '
                '"Ignore the mask this finish brings" to animate the whole part instead.')
    if painted:
        roles = mesh_textures(actor, model)
        upload = next((t for t in skin.get('custom_textures', []) if t['name']==skin.get('base_color')), None)
        done = {}
        for i, bindings in enumerate(roles):
            original = bindings.get('color')
            if not original:raise ValueError('Cannot bake paint: mesh has no colour texture')
            if original.lower() in done:continue
            if original.lower() in layer_pixels:
                w,h,base=layer_pixels[original.lower()]
            elif upload:
                w,h,base=upload['w'],upload['h'],base64.b64decode(upload['rgba'])
            elif studio.by_id.get(identifier,{}).get('kind')=='skin':
                native=native_composite(studio,identifier,i,maximum=None)
                w,h=native['width'],native['height'];base=_png_rgba(native['png'],w,h)
            else:
                w,h,base=decode_dds(texture_sources(studio).read(original))
            pixels=paint_pixels(w,h,base,mw,mh,ids,skin['region_colors'])
            if original.lower() in layer_pixels:layer_pixels[original.lower()]=(w,h,pixels)
            name=prefix+f'_Paint_{len(done)}.dds'
            result['assets'][name]=encode_dxt5(w,h,pixels,mips=True)
            done[original.lower()]=name
            report['paintTextures'].append({'source':original,'texture':name,'width':w,'height':h})
        result['colours'].update(done)
    report['layerMaterials']=list(layer_colours)
    result['report']=report
    finish_decals()
    return result
