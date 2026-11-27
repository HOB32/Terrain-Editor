"""Decode supported CDTA4/CVXM13 convex shapes; reject other native formats.

Offsets match server/rotk_prop_collision.py's validated native serializer.
No claim is made about supporting triangle-mesh or dynamic PhysX shapes.
"""
import math, struct, xml.etree.ElementTree as ET

def decode_convex(data):
    if len(data)<16 or data[:12]!=b'CDTA'+struct.pack('<2I',4,4119585228):
        raise ValueError('Unsupported collision container')
    count=struct.unpack_from('<I',data,12)[0]
    if not 1<=count<=128:raise ValueError('Unsupported shape count')
    at=16;positions=[];indices=[]
    for _ in range(count):
        if at+20>len(data) or struct.unpack_from('<I',data,at)[0]!=8:raise ValueError('Non-convex collision shape')
        size=struct.unpack_from('<I',data,at+16)[0];raw=data[at+20:at+20+size];at+=20+size
        if len(raw)!=size or size<156 or raw[:8]!=b'NXS\x01CVXM' or struct.unpack_from('<I',raw,8)[0]!=13:raise ValueError('Unsupported cooked convex')
        nv,ne,nf,ni=struct.unpack_from('<4I',raw,40);po=58+nv*12;io=po+nf*20
        if not 4<=nv<=255 or not 4<=nf<=255 or len(raw)!=io+ni+ne*2+nv*3+100:raise ValueError('Invalid convex lengths')
        verts=list(struct.unpack_from('<'+'f'*(nv*3),raw,56))
        if not all(math.isfinite(x) and abs(x)<100000 for x in verts):raise ValueError('Invalid collision coordinates')
        start=len(positions)//3;positions.extend(verts)
        for face in range(nf):
            nx,ny,nz,d,offset,length,minimum=struct.unpack_from('<4fHBB',raw,po+face*20)
            if length<3 or offset+length>ni or minimum>=nv:raise ValueError('Invalid polygon')
            polygon=list(raw[io+offset:io+offset+length])
            if any(v>=nv for v in polygon):raise ValueError('Invalid vertex index')
            for j in range(1,length-1):
                a,b,c=polygon[0],polygon[j],polygon[j+1]
                u=[verts[b*3+k]-verts[a*3+k] for k in range(3)];v=[verts[c*3+k]-verts[a*3+k] for k in range(3)]
                cross=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
                if sum(x*y for x,y in zip(cross,(nx,ny,nz)))<0:b,c=c,b
                indices.extend((start+a,start+b,start+c))
    if at!=len(data):raise ValueError('Unsupported collision trailer')
    return {'kind':'native-convex','positions':positions,'indices':indices,'shapes':count}

class CollisionLibrary:
    def __init__(self,assets):self.assets=assets;self.cache={}
    def model(self,actor):
        if actor in self.cache:return self.cache[actor]
        try:
            raw=self.assets.read(actor)
            if len(raw)>1024*1024 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('Unsupported actor XML')
            tree=ET.fromstring(raw);node=tree.find('CollisionData')
            if node is None or not node.get('fileName'):raise ValueError('No native collision reference')
            name=node.get('fileName');result={**decode_convex(self.assets.read(name)),'file':name}
        except (ValueError,KeyError,OSError,struct.error,ET.ParseError) as error:
            result={'kind':'render-fallback','reason':str(error)}
        if len(self.cache)>=512:self.cache.pop(next(iter(self.cache)))
        self.cache[actor]=result;return result
