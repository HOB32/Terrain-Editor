"""Experimental single-draw weapon geometry replacement on an existing rig.

Nearest donor vertices supply native weights/indices and secondary UVs. Bone
tables, attachment data and materials are retained byte-for-byte. This does not
author animations; transferred weights require inspection in the game.
"""
import base64
import hashlib
import math
import re
import struct
from functools import lru_cache
from asset_studio.dme import Model, Reader, FORMATS, parse_obj, cross, unit, vec_sub


def nearest_tree(points):
    def build(ids, depth=0):
        if not ids:return None
        axis=depth%3;ids.sort(key=lambda i:points[i][axis]);m=len(ids)//2
        return ids[m],axis,build(ids[:m],depth+1),build(ids[m+1:],depth+1)
    root=build(list(range(len(points))))
    def nearest(p):
        best=[float('inf'),0]
        def search(node):
            if node is None:return
            i,axis,left,right=node;dist=sum((a-b)**2 for a,b in zip(p,points[i]))
            if dist<best[0]:best[:]=dist,i
            d=p[axis]-points[i][axis];near,far=(left,right) if d<0 else (right,left)
            search(near)
            if d*d<=best[0]:search(far)
        search(root)
        return best[1],math.sqrt(best[0])
    return nearest


@lru_cache(maxsize=3)
def rebuild(raw, layouts, obj, max_distance=.15):
    template=Model(raw,layouts)
    if len(template.meshes)!=1 or len(template.draws)!=1:
        raise ValueError('Rig transfer currently requires a donor with one mesh and one draw. Other models remain available for texture editing.')
    old=template.meshes[0];draw=template.draws[0]
    if draw[5]!=0 or draw[7]!=0 or draw[6]!=len(old.positions) or draw[8]!=len(old.indices):
        raise ValueError('Unsupported donor draw ranges')
    if not any(line.strip().startswith('vt ') for line in obj.splitlines()):raise ValueError('Unwrap the new mesh and export OBJ texture coordinates')
    mesh=parse_obj(obj)
    if any(abs(v)>16 for p in mesh.positions for v in p):raise ValueError('Weapon coordinates exceed 16 metres; apply transforms and export in metres, Y up')
    if not math.isfinite(max_distance) or not 0<max_distance<=.5:raise ValueError('Rig transfer tolerance must be between 0 and 0.5 metres')
    r=Reader(raw);r.take(8);r.take(r.count());r.take(24)
    if r.count()!=1:raise ValueError('Expected one mesh')
    header=r.unpack('8I');streams=[];strides=[]
    for _ in range(header[4]):
        stride=r.count(1024);strides.append(stride);streams.append(r.take(stride*header[7]))
    r.take((header[5]&255)*header[6]);tail=raw[r.at:]
    _,fields=layouts.resolve(template.materials[0],strides)
    supported={'position','blendweight','blendindices','tangent','binormal','normal','texcoord','color'}
    if any(f[3] not in supported for f in fields):raise ValueError('Unsupported donor vertex attributes')
    nearest=nearest_tree(old.positions);matches=[nearest(p) for p in mesh.positions]
    maximum=max(d for _,d in matches);average=sum(d for _,d in matches)/len(matches)
    if maximum>max_distance:
        # Two very different mistakes used to give the same advice. A mesh that
        # is wholly misplaced sits far from the donor everywhere; a deliberately
        # bigger part - a longer magazine, a taller sight - sits right on the
        # donor except where it reaches past it, and telling its author to
        # "align the mesh" sends them looking for a fault that is not there.
        if average>max_distance/3:
            raise ValueError(f'New mesh is {average:.3f} m from the donor on average and {maximum:.3f} m at its furthest '
                             f'(limit {max_distance:.3f} m). The whole mesh looks misplaced: export in metres, Y up, and line '
                             'it up with the donor grip and moving parts.')
        needed=maximum*1.05
        raise ValueError(f'New mesh follows the donor closely ({average:.3f} m on average) but reaches {maximum:.3f} m away '
                         f'from it, past the {max_distance:.3f} m transfer distance. Parts that far out have no donor vertex '
                         + (f'to take bone weights from: raise Maximum rig transfer distance to {needed:.2f} m to accept them, '
                            'or keep the new shape nearer the original.' if needed<=.5 else
                            'to take bone weights from, and the limit stops at 0.5 m. Keep the new shape within half a metre '
                            'of the original.'))
    tangents=[[0.,0.,0.] for _ in mesh.positions];binormals=[[0.,0.,0.] for _ in mesh.positions]
    for start in range(0,len(mesh.indices),3):
        a,b,c=mesh.indices[start:start+3];e1,e2=vec_sub(mesh.positions[b],mesh.positions[a]),vec_sub(mesh.positions[c],mesh.positions[a])
        u1,u2=vec_sub(mesh.uvs[b],mesh.uvs[a]),vec_sub(mesh.uvs[c],mesh.uvs[a]);det=u1[0]*u2[1]-u1[1]*u2[0]
        if abs(det)<1e-12:continue
        for i in (a,b,c):
            for axis in range(3):
                tangents[i][axis]+=(e1[axis]*u2[1]-e2[axis]*u1[1])/det
                binormals[i][axis]+=(e2[axis]*u1[0]-e1[axis]*u2[0])/det
    output=[bytearray().join(stream[j*stride:(j+1)*stride] for j,_ in matches) for stride,stream in zip(strides,streams)]
    def encoded_basis(values, kind, last=255):
        if kind!='ubyte4n':raise ValueError('Unsupported tangent/normal layout')
        return bytes([max(0,min(255,round((v+1)*127.5))) for v in values]+[last])
    for i,n in enumerate(mesh.normals):
        dot=sum(a*b for a,b in zip(n,tangents[i]));t=tuple(tangents[i][k]-n[k]*dot for k in range(3))
        if sum(v*v for v in t)<1e-12:t=cross((0,1,0) if abs(n[1])<.9 else (1,0,0),n)
        t=unit(t);bn=unit(cross(n,t));sign=-1 if sum(a*b for a,b in zip(bn,binormals[i]))<0 else 1;bn=tuple(sign*v for v in bn)
        for stream,offset,kind,usage,index in fields:
            data=None
            if usage=='position':
                if kind!='float3':raise ValueError('Unsupported position layout')
                data=struct.pack('<3f',*mesh.positions[i])
            elif usage=='texcoord' and index==0:data=struct.pack('<'+FORMATS[kind],*mesh.uvs[i])
            elif usage in ('tangent','binormal','normal'):
                data=encoded_basis({'tangent':t,'binormal':bn,'normal':n}[usage],kind,0 if usage=='tangent' and sign>0 else 255)
            if data is not None:output[stream][i*strides[stream]+offset:i*strides[stream]+offset+len(data)]=data
    bounds=[fn(p[a] for p in mesh.positions) for fn in (min,max) for a in range(3)]
    header=list(header);header[5]=2;header[6]=len(mesh.indices);header[7]=len(mesh.positions)
    result=b'DMOD'+struct.pack('<II',4,len(template.dmat))+template.dmat+struct.pack('<6fI',*bounds,1)+struct.pack('<8I',*header)
    for stride,stream in zip(strides,output):result+=struct.pack('<I',stride)+stream
    indices=[v for at in range(0,len(mesh.indices),3) for v in reversed(mesh.indices[at:at+3])]
    result+=struct.pack('<'+'H'*len(indices),*indices)
    updated=list(draw);updated[6]=len(mesh.positions);updated[8]=len(indices)
    result+=struct.pack('<I9I',1,*updated)+tail[40:]
    checked=Model(result,layouts)
    if checked.bone_map!=template.bone_map or checked.bone_count!=template.bone_count:raise ValueError('Rig preservation failed')
    report={'vertices':len(mesh.positions),'triangles':len(indices)//3,'bones':checked.bone_count,
            'maxTransferDistance':maximum,'meanTransferDistance':average,
            'rigBytesPreserved':result[-len(tail[40:]):]==tail[40:] if tail[40:] else True,
            'inGameValidated':False,'note':'Weights transferred from nearest donor vertices. Check attachment, moving parts and body fit in game. Each view or gender needs its own import.'}
    return result,checked,report


def inspect(studio,body):
    actor,selected,model,_=studio.model(body['actor'])
    if not (actor['name'].lower().startswith(('weapon_','weapons_')) or re.match(r'^survivor(?:male|female)_head_helmet_',actor['name'],re.I)):
        raise ValueError('Choose a weapon or survivor helmet donor')
    raw=studio.packs.read(selected['name']);obj=body.get('obj','')
    result,checked,report=rebuild(raw,studio.layouts,obj,float(body.get('maxDistance',.15)))
    def enc(fmt,values):return base64.b64encode(struct.pack('<'+str(len(values))+fmt,*values)).decode()
    mesh=checked.meshes[0]
    mask,mask_report,index=geometry_mask(checked,int(body.get('regions') or 3))
    from asset_studio.textures import png
    url=lambda data:'data:image/png;base64,'+base64.b64encode(png(512,512,data)).decode()
    return {'maskPNG':url(mask),'indexPNG':url(index),'maskReport':mask_report,
            'document':{'version':1,'actor':actor['name'],'mesh':selected['name'],'sourceHash':hashlib.sha256(raw).hexdigest(),
                        'obj':obj,'maxDistance':float(body.get('maxDistance',.15))},
            'report':report,'bbox':checked.bounds,'meshes':[{'vertices':len(mesh.positions),'positions':enc('f',[v for p in mesh.positions for v in p]),
                'uvs':enc('f',[v for p in mesh.uvs for v in p]),'indices':enc('I',mesh.indices),'layout':mesh.layout}]}


@lru_cache(maxsize=3)
def geometry_mask(model,regions):
    from asset_studio.paintmask import render
    if not 1<=regions<=4096:raise ValueError('Part count must be between 1 and 4096')
    mask,report,_,index=render(model,512,regions)
    return mask,report,index


def apply_edits(studio,files,report,documents):
    import xml.etree.ElementTree as ET
    if len(documents)>3:raise ValueError('At most three weapon view imports per skin')
    for key,doc in documents.items():
        if key!=doc['mesh']:raise ValueError('Custom mesh identity mismatch')
        source=studio.packs.read(key)
        if hashlib.sha256(source).hexdigest()!=doc['sourceHash']:raise ValueError('Donor model changed; inspect the OBJ again')
        actor,selected,_,_=studio.model(doc['actor'])
        if selected['name']!=key:raise ValueError('Weapon view does not match donor')
        row=next((r for r in report['files'] if r['name'].lower()==key.lower()),None)
        if row is None:raise ValueError('Custom mesh is not part of this skin')
        rebuilt,_,checks=rebuild(source,studio.layouts,doc['obj'],float(doc['maxDistance']))
        # Keep rewritten private material bytes, replace only mesh/rig body.
        private=files[row['output']];private_size=struct.unpack_from('<I',private,8)[0];size=struct.unpack_from('<I',rebuilt,8)[0]
        files[row['output']]=private[:12+private_size]+rebuilt[12+size:]
        if doc.get('neutralSurfaceMaps'):
            # A re-unwrapped mesh cannot reuse the donor's normal/specular UVs.
            # Replace only this import's private copies, never source assets.
            from native_import import mesh_textures
            from skinmaker import encode_raw
            donor=Model(source,studio.layouts)
            neutral={'normal':bytes((128,128,255,128))*16,'spec':bytes((25,25,25,32))*16}
            for binding in mesh_textures(actor,donor):
                for role,pixels in neutral.items():
                    original=binding.get(role)
                    if not original:continue
                    entry=next((r for r in report['files'] if r['name'].lower()==original.lower()),None)
                    if entry is None or entry['output'].lower()==original.lower():
                        raise ValueError('Surface map does not have a private import copy')
                    data=encode_raw(4,4,pixels);files[entry['output']]=data
                    entry.update(bytes=len(data),outputSha256=hashlib.sha256(data).hexdigest(),preservedBytes=False)
            checks['neutralSurfaceMaps']=True
        out_actor=report['actors'][actor['name']];root=ET.fromstring(files[out_actor])
        palette=next((r['output'] for r in report['files'] if r['name'].lower()==selected.get('palette','').lower()),None)
        for node in root.iter():
            # All LOD mesh references on this view use the new geometry.
            for attr,value in list(node.attrib.items()):
                if value.lower().endswith('.dme'):node.set(attr,row['output'])
                if palette and value.lower().endswith('.dma'):node.set(attr,palette)
        files[out_actor]=ET.tostring(root,encoding='utf-8')
        report.setdefault('customMeshes',[]).append(dict(checks,source=key,output=row['output']))
        for entry in report['files']:
            if entry['output'] in (row['output'],out_actor):
                data=files[entry['output']];entry.update(bytes=len(data),outputSha256=hashlib.sha256(data).hexdigest(),preservedBytes=False)
