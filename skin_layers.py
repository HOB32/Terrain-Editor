"""Editable, per-colour-material layer documents and deterministic game baking."""
import base64
import hashlib
import math
import re
import struct
import zlib

MODES = ('normal','multiply','overlay','screen','darken','lighten','softlight','difference')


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
        for i in range(stride):
            a=line[i-channels] if i>=channels else 0;b=previous[i];c=previous[i-channels] if i>=channels else 0
            if kind==1:value=a
            elif kind==2:value=b
            elif kind==3:value=(a+b)//2
            elif kind==4:
                p=a+b-c;pa,pb,pc=abs(p-a),abs(p-b),abs(p-c)
                value=a if pa<=pb and pa<=pc else b if pb<=pc else c
            else:value=0
            line[i]=(line[i]+value)&255
        if channels==4:result[y*w*4:(y+1)*w*4]=line
        else:
            for x in range(w):result[(y*w+x)*4:(y*w+x)*4+4]=line[x*3:x*3+3]+b'\xff'
        previous=line
    return w,h,result


def blend_pixel(base, top, opacity, mode):
    ab,at=base[3]/255,top[3]/255*opacity
    ao=at+ab*(1-at)
    if not ao:return (0,0,0,0)
    out=[]
    for b,t in zip(base[:3],top[:3]):
        b/=255;t/=255
        value={'normal':lambda:t,'multiply':lambda:b*t,'screen':lambda:1-(1-b)*(1-t),
               'overlay':lambda:2*b*t if b<=.5 else 1-2*(1-b)*(1-t),
               'darken':lambda:min(b,t),'lighten':lambda:max(b,t),
               'softlight':lambda:(1-2*t)*b*b+2*t*b,'difference':lambda:abs(b-t)}[mode]()
        out.append(math.floor(255*((1-at)*ab*b+(1-ab)*at*t+ab*at*value)/ao+.5))
    return (*out,math.floor(ao*255+.5))


def flatten(document, base_pixels=None):
    if document.get('version')!=1:raise ValueError('Unsupported layer document version')
    w,h,out=decode_image(document['base']) if base_pixels is None else base_pixels
    out=bytearray(out)
    layers=document.get('layers',[])
    if len(layers)>32:raise ValueError('Use at most 32 layers per material')
    for layer in layers:
        if layer.get('visible',True) is False:continue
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
        for at in range(0,len(out),4):
            strength=opacity*(mask[at+3]/255 if mask else 1)
            if strength:out[at:at+4]=bytes(blend_pixel(out[at:at+4],image[at:at+4] if image is not None else solid,strength,mode))
    return w,h,out


def _twin(texture):
    """The first/third-person counterpart of a colour map: M16A4_C.dds <-> M16A4_C_3P.dds.
    A gun's two models share one UV layout (the M16A4's overlap 95%), the _3P map is the same
    painting at a quarter of the size - so a layer painted on either one fits the other."""
    stem=texture.lower()[:-4]
    return (stem[:-3] if stem.endswith('_3p') else stem+'_3p')+'.dds'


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
    foreign=[d for d in documents if d.lower() not in known and _twin(d) not in known]
    if foreign:raise ValueError('Layer materials do not belong to this model ('+', '.join(sorted(foreign))+
                                '); return to the original model or start new layers')
    assets,colours,pixels={},{},{}
    for original,document in documents.items():
        w,h,rgba=flatten({**document,'layers':[l for l in document.get('layers',[]) if not l.get('after_paint')]})
        if w%4 or h%4:raise ValueError('Game colour maps must have dimensions divisible by four')
        name='Layers_'+hashlib.sha256((str(skin['id'])+original).encode()).hexdigest()[:16]+'.dds'
        assets[name]=encode_dxt5(w,h,rgba,mips=True)
        # bound to both maps, so the private copy's first- and third-person models wear it
        for texture in (original,_twin(original)):
            colours.setdefault(texture,name);pixels.setdefault(texture,(w,h,rgba))
    return assets,colours,pixels
