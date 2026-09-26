"""Editable, per-colour-material layer documents and deterministic game baking."""
import base64
import hashlib
import math
import operator
from itertools import repeat
import re
import struct
import zlib

MODES = ('normal','multiply','overlay','screen','darken','lighten','softlight','difference')


_WRAP=bytes(i&255 for i in range(511))    # (a+b)&255 for any two bytes, as a lookup


def decode_image(url):
    if not isinstance(url,str) or not url.startswith('data:image/png;base64,') or len(url)>96*1024*1024:
        raise ValueError('Layer images must be embedded PNGs below 72 MiB')
    data=base64.b64decode(url.split(',',1)[1],validate=True)
    if data[:8]!=b'\x89PNG\r\n\x1a\n': raise ValueError('Invalid layer PNG')
    at=8; compressed=bytearray(); header=None
    while at<len(data):
        size,kind=struct.unpack_from('>I4s',data,at)
        payload=data[at+8:at+8+size]
        if len(payload)!=size or at+12+size>len(data):raise ValueError('Truncated PNG')
        if zlib.crc32(kind+payload)&0xffffffff!=struct.unpack_from('>I',data,at+8+size)[0]:raise ValueError('PNG checksum failed')
        if kind==b'IHDR':header=struct.unpack('>IIBBBBB',payload)
        elif kind==b'IDAT':compressed.extend(payload)
        at+=size+12
    if not header:raise ValueError('Missing PNG dimensions')
    w,h,depth,color,compression,filtering,interlace=header
    if not 1<=w<=4096 or not 1<=h<=4096 or depth!=8 or color not in (2,6) or compression or filtering or interlace:
        raise ValueError('Use a non-interlaced RGB/RGBA 8-bit PNG, at most 4096 pixels per side')
    channels=4 if color==6 else 3; stride=w*channels; expected=(stride+1)*h
    decoder=zlib.decompressobj();raw=decoder.decompress(compressed,expected+1)
    if len(raw)!=expected or not decoder.eof:raise ValueError('PNG pixel length mismatch')
    result=bytearray(w*h*4);previous=bytearray(stride)
    for y in range(h):
        kind=raw[y*(stride+1)];line=bytearray(raw[y*(stride+1)+1:(y+1)*(stride+1)])
        if kind>4:raise ValueError('Unsupported PNG filter')
        if kind==1:
            for i in range(channels,stride):line[i]=(line[i]+line[i-channels])&255
        elif kind==2:
            line=bytearray(map(_WRAP.__getitem__,map(operator.add,line,previous)))
        elif kind==3:
            for i in range(stride):line[i]=(line[i]+((line[i-channels] if i>=channels else 0)+previous[i])//2)&255
        elif kind==4:
            for i in range(stride):
                a=line[i-channels] if i>=channels else 0;b=previous[i];c=previous[i-channels] if i>=channels else 0
                p=a+b-c;pa,pb,pc=abs(p-a),abs(p-b),abs(p-c)
                line[i]=(line[i]+(a if pa<=pb and pa<=pc else b if pb<=pc else c))&255
        if channels==4:result[y*w*4:(y+1)*w*4]=line
        else:
            for x in range(w):result[(y*w+x)*4:(y*w+x)*4+4]=line[x*3:x*3+3]+b'\xff'
        previous=line
    return w,h,result


BLEND={'normal':lambda b,t:t,'multiply':lambda b,t:b*t,'screen':lambda b,t:1-(1-b)*(1-t),
       'overlay':lambda b,t:2*b*t if b<=.5 else 1-2*(1-b)*(1-t),
       'darken':min,'lighten':max,
       'softlight':lambda b,t:(1-2*t)*b*b+2*t*b,'difference':lambda b,t:abs(b-t)}


def blend_pixel(base, top, opacity, mode):
    ab,at=base[3]/255,top[3]/255*opacity
    ao=at+ab*(1-at)
    if not ao:return (0,0,0,0)
    fn=BLEND[mode];out=[]
    for b,t in zip(base[:3],top[:3]):
        b/=255;t/=255
        out.append(math.floor(255*((1-at)*ab*b+(1-ab)*at*t+ab*at*fn(b,t))/ao+.5))
    return (*out,math.floor(ao*255+.5))


_LUTS={}


def _lut(mode,opacity):
    """blend_pixel for an opaque base and an opaque top at this strength, per channel: every
    channel's result depends only on its two bytes, so it is a 256x256 table - built from
    blend_pixel itself, so the result is the same to the byte. Returns (table, output alpha)."""
    key=(mode,opacity)
    if key not in _LUTS:
        table=bytearray(65536)
        for b in range(256):
            row=b<<8
            for t in range(256):
                table[row|t]=blend_pixel((b,0,0,255),(t,0,0,255),opacity,mode)[0]
        if len(_LUTS)>64:_LUTS.clear()
        _LUTS[key]=(bytes(table),blend_pixel((0,0,0,255),(0,0,0,255),opacity,mode)[3])
    return _LUTS[key]


def _opaque_layer(out,image,solid,opacity,mode,n):
    """Blend a layer with no mask where the base and the layer are opaque everywhere, at C speed.
    False (nothing done) when some pixel is not opaque."""
    if out[3::4].count(255)!=n or (image is not None and image[3::4].count(255)!=n):return False
    table,alpha=_lut(mode,opacity)
    if image is None:
        for c in range(3):
            column=table[solid[c]::256]     # table[b<<8|t] for every b, at this t
            out[c::4]=out[c::4].translate(column)
    else:
        out[:]=bytes(map(table.__getitem__,map(operator.or_,map(operator.lshift,out,repeat(8)),image)))
    out[3::4]=bytes((alpha,))*n
    return True


_SOME=re.compile(rb'[^\x00]+')     # runs of pixels a layer or mask touches (alpha bytes, not zero)
_FULL=re.compile(rb'\xff+')        # runs a layer covers completely


def _blend_span(out,top,mask,opacity,mode,first,last,memo):
    """blend_pixel over pixels first..last-1, exactly, with the per-pixel work only where it is
    needed: a top pixel of alpha 0 leaves the base alone (blend_pixel returns the base pixel, or
    zero when the base alpha is zero too), an opaque normal one at full strength replaces it, and
    everything else is computed once per distinct (base, top, strength)."""
    a0=first*4
    if top is not None:
        alpha=top[a0+3:last*4:4]
        runs=[(first+m.start(),first+m.end(),True) for m in _SOME.finditer(alpha)]
        # the gaps between runs: top alpha 0
        gaps,at=[],first
        for i,j,_ in runs:
            if at<i:gaps.append((at,i))
            at=j
        if at<last:gaps.append((at,last))
        for i,j in gaps:
            base_alpha=out[i*4+3:j*4:4]
            if 0 in base_alpha:
                for k in range(i,j):
                    if out[k*4+3]==0:out[k*4:k*4+4]=bytes(4)
    else:
        runs=[(first,last,True)]
    whole=mode=='normal' and mask is None and opacity==1
    for i,j,_ in runs:
        if whole and top is not None:
            at=i
            for m in _FULL.finditer(top[i*4+3:j*4:4]):
                fi,fj=i+m.start(),i+m.end()
                if at<fi:_pixels(out,top,mask,opacity,mode,at,fi,memo)
                out[fi*4:fj*4]=top[fi*4:fj*4]
                at=fj
            if at<j:_pixels(out,top,mask,opacity,mode,at,j,memo)
        else:
            _pixels(out,top,mask,opacity,mode,i,j,memo)


def _pixels(out,top,mask,opacity,mode,first,last,memo):
    solid=memo['solid']
    for k in range(first*4,last*4,4):
        m=mask[k+3] if mask is not None else 255
        if not m:continue
        t=top[k:k+4] if top is not None else solid
        key=bytes(out[k:k+4])+bytes(t)+bytes((m,))
        value=memo.get(key)
        if value is None:
            strength=opacity*(m/255 if mask is not None else 1)
            value=memo[key]=bytes(blend_pixel(out[k:k+4],t,strength,mode)) if strength else bytes(out[k:k+4])
        out[k:k+4]=value


def flatten(document, base_pixels=None):
    if document.get('version')!=1:raise ValueError('Unsupported layer document version')
    w,h,out=decode_image(document['base']) if base_pixels is None else base_pixels
    out=bytearray(out)
    layers=document.get('layers',[])
    if len(layers)>32:raise ValueError('Use at most 32 layers per material')
    for layer in layers:
        if layer.get('visible',True) is False:continue
        # The animated finish sits in the stack only to decide where it plays (its mask is made from
        # the layers above it); it has no pixels of its own and must not bake as a colour fill.
        if layer.get('kind')=='animation':continue
        mode=layer.get('blend','normal');opacity=float(layer.get('opacity',1))
        if mode not in MODES or not math.isfinite(opacity) or not 0<=opacity<=1:raise ValueError('Invalid layer blend or opacity')
        image=None
        if layer.get('image'):
            iw,ih,image=decode_image(layer['image'])
            if (iw,ih)!=(w,h):raise ValueError('Layer image dimensions must match the material')
        else:
            color=layer.get('color','#ffffff')
            if not re.fullmatch('#[0-9a-fA-F]{6}',color):raise ValueError('Invalid layer colour')
            solid=bytes([int(color[k:k+2],16) for k in (1,3,5)]+[255])
        mask=None
        if layer.get('mask'):
            mw,mh,mask=decode_image(layer['mask'])
            if (mw,mh)!=(w,h):raise ValueError('Mask dimensions must match the material')
        if not opacity:continue
        n=w*h;memo={'solid':solid if image is None else None}
        if image is None and mask is None and mode=='normal' and opacity==1:
            out[:]=solid*n            # an opaque normal fill: every pixel becomes the colour
            continue
        if mask is not None and mask[3::4].count(255)==n:mask=None    # a full mask masks nothing
        if mask is None and _opaque_layer(out,image,solid if image is None else None,opacity,mode,n):
            continue
        if mask is not None:
            # only where the mask is not zero; outside it the strength is zero and nothing changes
            for m in _SOME.finditer(bytes(mask[3::4])):
                _blend_span(out,image,mask,opacity,mode,m.start(),m.end(),memo)
        else:
            _blend_span(out,image,None,opacity,mode,0,n,memo)
    return w,h,out


def _is_third_person(texture):
    stem=texture.lower()[:-4]
    return stem.endswith('_3p') or '_3p_' in stem


def _twins(texture):
    """Every spelling of the first/third-person counterpart of a colour map. The M16A4 puts _3P at
    the end (M16A4_C.dds <-> M16A4_C_3P.dds); the AK puts it before the map type
    (Weapons_AK47_C.dds <-> Weapons_AK47_3P_C.dds). A gun's two models share one UV layout (the
    M16A4's overlap 95%) and the _3P map is the same painting at a quarter of the size, so a layer
    painted on either one fits the other. Names that match no texture are simply never looked up."""
    stem=texture.lower()[:-4]
    if stem.endswith('_3p'):return [stem[:-3]+'.dds']
    if '_3p_' in stem:
        head,_,tail=stem.rpartition('_3p_')
        return [head+'_'+tail+'.dds']
    head,_,tail=stem.rpartition('_')
    return [stem+'_3p.dds']+([head+'_3p_'+tail+'.dds'] if head else [])


def _twin(texture):
    """The first spelling of the twin map (see _twins)."""
    return _twins(texture)[0]


def compile_layers(maker,skin):
    if skin.get('native_import'):return {},{},{}
    documents=skin.get('layer_documents') or {}
    if len(documents)>32:raise ValueError('Too many material documents')
    if not documents:return {},{},{}
    from native_import import mesh_textures
    from skinmaker import encode_dxt5
    studio=maker.studio_for_source(skin.get('actor_source') or 'client')
    actor,_,model,_=studio.model(skin.get('source_catalogue_id') or skin.get('actor') or maker.guess_actor(skin['base_item']))
    known={r['color'].lower() for r in mesh_textures(actor,model) if r.get('color')}
    # Painted on the gun's first-person model and built on its third-person one (or the reverse):
    # the classic model Z1BR shows every gun on is the _3P one, so the twin map is accepted.
    foreign=[d for d in documents if d.lower() not in known and not known.intersection(_twins(d))]
    if foreign:raise ValueError('Layer materials do not belong to this model ('+', '.join(sorted(foreign))+
                                '); return to the original model or start new layers')
    assets,colours,pixels={},{},{}
    built={}
    for original,document in documents.items():
        w,h,rgba=flatten({**document,'layers':[l for l in document.get('layers',[]) if not l.get('after_paint')]})
        if w%4 or h%4:raise ValueError('Game colour maps must have dimensions divisible by four')
        name='Layers_'+hashlib.sha256((str(skin['id'])+original).encode()).hexdigest()[:16]+'.dds'
        assets[name]=encode_dxt5(w,h,rgba,mips=True)
        built[original]=(name,(w,h,rgba))
    documented={o.lower() for o in built}
    # Each document wears its own map and covers its first/third-person twin. When a gun has both,
    # the third-person document dresses both views: that is the look the customise screen and the
    # world show, and first person has to match it (a separate first-person set is usually an
    # older, thinner pass - Patriotic AR-15's had only its wear overlays). Before this, first come
    # first served let the first-person layers take the _3P map, and the AK's twin was never found.
    third={o for o in built if _is_third_person(o)}
    for original,(name,image) in sorted(built.items(),key=lambda kv:kv[0] in third):
        for texture in [original]+_twins(original):
            if texture!=original and texture in documented and original not in third:continue
            colours[texture]=name;pixels[texture]=image
    return assets,colours,pixels
