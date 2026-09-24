"""Supported native colour math recovered from character.dx11efb.
Lighting, reflections and pattern/wear shading are not a lossless colour bake.
"""
from .textures import decode_dds, png
from .tint_projection import vector, enabled, sample_decal, tile_uv
from .transfer import sample_bilinear

LAYER_SEMANTICS = ('DecalTint', 'TilingTint', 'PatternTintMask')

def layer_maps(packs, parameters, maximum=512):
    from .catalog import shipped_texture
    maps = {}
    for semantic in LAYER_SEMANTICS:
        # An early group names the engine's default by its source path, white.tga.
        # That file is in the packs, as a TGA, and reading it as DDS stopped the
        # whole bake: sixteen vehicle skins showed no skin at all.
        name = shipped_texture(packs, parameters.get(semantic, {}).get('TEXTURE_DEFAULT'))
        if name:
            maps[semantic] = decode_dds(packs.read(name), maximum=maximum)
    return maps

def bake(packs, base_name, parameters, detail_name=None, maximum=512):
    width,height,base=decode_dds(packs.read(base_name), maximum=maximum)
    return compose(width,height,base,parameters,layer_maps(packs,parameters,maximum))

def bezier(value, stops):
    return (1-value)**2*stops[0]+2*value*(1-value)*stops[1]+value**2*stops[2]

def linear_ramp(value, stops):
    return stops[0]+(stops[1]-stops[0])*value*2 if value<.5 else stops[1]+(stops[2]-stops[1])*(value*2-1)

def tinted_decal(image, parameters):
    """The decal as it lands on a surface: its tint ramp applied, its alpha as blended.

    The same arithmetic compose() uses for the decal, taken out of the bake so a
    viewer can lay the decal over the model in the decal's own coordinates.
    """
    width, height, data = image
    ramp = [vector(parameters, 'DecalTint'+shade, default) for shade, default in
            [('Shadow',(0.,0.,0.)),('Midtone',(.5,.5,.5)),('Highlight',(1.,1.,1.))]]
    punch = enabled(parameters, 'PunchThroughDecal')
    feather = max(1e-6, vector(parameters, 'PunchThroughFeather', (0.025,))[0])
    out = bytearray(len(data))
    for at in range(0, width*height*4, 4):
        alpha = data[at+3]/255
        if punch:
            t = max(0, min(1, (alpha+feather-.5)/(2*feather)))
            alpha = t**3*(t*(6*t-15)+10)
            colour = [linear_ramp(data[at]/255, [row[k] for row in ramp]) for k in range(3)]
        else:
            colour = [bezier(data[at+k]/255, [row[k] for row in ramp]) for k in range(3)]
        out[at:at+3] = bytes(round(max(0, min(1, c))*255) for c in colour)
        out[at+3] = round(max(0, min(1, alpha))*255)
    return width, height, out


def compose(width, height, base, parameters, maps, detail=None, ramps=('A','B','B'), mask_owns=False, progress=None):
    """Bake a colour map. With `mask_owns`, the PatternTintMask in `maps` decides
    which tint ramp colours each texel (its R, G, B selecting `ramps`), the way the
    skin reads on its own model; the normal map's red channel then only decides
    where the mask is empty."""
    def palette(prefix, suffix=''):
        return [vector(parameters,prefix+shade+suffix,default) for shade,default in
                [('Shadow',(0.,0.,0.)),('Midtone',(.5,.5,.5)),('Highlight',(1.,1.,1.))]]
    def tint(color, ramp, curve=bezier):
        return [curve(color[k],[row[k] for row in ramp]) for k in range(3)]
    def sample(image,u,v):
        w,h,data=image;x=min(w-1,int(u*w));y=min(h-1,int(v*h))
        return data[(y*w+x)*4:(y*w+x)*4+4]
    a,b=palette('BaseTint','A'),palette('BaseTint','B')
    by_name={'A':a,'B':b}
    mask=maps.get('PatternTintMask') if mask_owns else None
    dr,tr=palette('DecalTint'),palette('TilingTint')
    translucency=max(0,min(1,vector(parameters,'TilingTintTranslucency',(0.,))[0]))
    result=bytearray(base)
    warnings=['Colour bake uses recovered base tint, tiling and decal operations. Lighting and reflections are preview approximations.']
    if 'NormalControls' not in maps and any(k.startswith('BaseTint') for k in parameters):
        warnings.append('Normal-map tint controls unavailable; base tint was not guessed.')
    if enabled(parameters,'ShowPatternTint') or enabled(parameters,'ShowTintWear'):
        warnings.append('Pattern/wear shader colour operations are not reproduced; original parameters remain in the source export.')
    for y in range(height):
        if progress and y%32==0: progress(y/height)
        for x in range(width):
            u,v=(x+.5)/width,(y+.5)/height;at=(y*width+x)*4
            color=[c/255 for c in base[at:at+3]]
            normal=sample(maps['NormalControls'],u,v) if 'NormalControls' in maps else (128,128,0,255)
            owners=sample(mask,u,v) if mask else None
            cover=sum(owners[:3])/255 if owners else 0
            if cover>0:
                mixed=[0.,0.,0.]
                for k in range(3):
                    if owners[k]:
                        target=tint(color,by_name.get(ramps[k],a))
                        mixed=[m+t*owners[k]/255 for m,t in zip(mixed,target)]
                mixed=[m/max(1,cover) for m in mixed]; cover=min(1,cover)
                color=[c*(1-cover)+t*cover for c,t in zip(color,mixed)]
            elif 'NormalControls' in maps:
                for weight,ramp in [(max(0,2*normal[0]/255-1),a),(max(0,1-2*normal[0]/255),b)]:
                    target=tint(color,ramp)
                    color=[c*(1-weight)+t*weight for c,t in zip(color,target)]
            if enabled(parameters,'ShowTilingTint') and 'TilingTint' in maps:
                if maps.get('ProjectedLayers'): tile=sample(maps['TilingTint'],u,v)
                else:
                    tu,tv=tile_uv(u,v,parameters)
                    tile=sample_bilinear(maps['TilingTint'],tu%1,tv%1,True)
                target=tint([c/255 for c in tile[:3]],tr,linear_ramp)
                weight=normal[2]/255*(1-translucency)
                blend=[.5+weight*(c-.5) for c in target]
                low=[min(1,max(0,2*c)) for c in blend]; high=[min(1,max(0,2*c-1)) for c in blend]
                color=[color[k]*low[k]+high[k]*(1-color[k]*low[k]) for k in range(3)]
            if enabled(parameters,'ShowDecalTint') and 'DecalTint' in maps:
                decal=sample(maps['DecalTint'],u,v) if maps.get('ProjectedLayers') else sample_decal(maps['DecalTint'],u,v,parameters)
                alpha=decal[3]/255
                if enabled(parameters,'PunchThroughDecal'):
                    feather=max(1e-6,vector(parameters,'PunchThroughFeather',(0.025,))[0])
                    t=max(0,min(1,(alpha+feather-.5)/(2*feather)))
                    alpha=t**3*(t*(6*t-15)+10)
                    target=tint([decal[0]/255]*3,dr,linear_ramp)
                else: target=tint([c/255 for c in decal[:3]],dr)
                color=[c*(1-alpha)+t*alpha for c,t in zip(color,target)]
            result[at:at+3]=bytes(round(max(0,min(1,c))*255) for c in color)
    return png(width,height,result),warnings
