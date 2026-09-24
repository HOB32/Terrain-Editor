"""Compile the Wraith atlas controls and stock eye-bone particle attachments."""
import base64,copy,hashlib,math,re,xml.etree.ElementTree as ET

DEFAULTS={'version':1,'profile':'wraith-v2','rearColor':'#252a32','rearBrightness':1.0,
          'rearSpecular':0.12,'rearGloss':0.18,'eyeEffect':'orange_fire_smoke','eyeForward':0.055,'eyeSpread':0.020}
PRESETS=('off','smoke','orange_fire','green_fire','orange_fire_smoke','green_fire_smoke')
REAR='Wraith_Rider_Rear_C.dds'

def settings(value):
    result={**DEFAULTS,**value}
    if result['version']!=1 or result['profile']!='wraith-v2':raise ValueError('Unsupported helmet finish profile')
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',result['rearColor']):raise ValueError('Invalid rear colour')
    if result['eyeEffect'] not in PRESETS:raise ValueError('Unknown eye effect preset')
    for k,lo,hi in [('rearBrightness',0,2),('rearSpecular',0,1),('rearGloss',0,1),('eyeForward',0,.12),('eyeSpread',0,.06)]:
        v=result[k]
        if isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) or not lo<=v<=hi:raise ValueError('Invalid helmet value: '+k)
    return result

def texture(skin,name,w,h):
    row=next((r for r in skin.get('custom_textures',[]) if r['name']==name),None)
    if not row or row['w']!=w or row['h']!=h:raise ValueError('Missing or wrong-size helmet texture: '+str(name))
    raw=base64.b64decode(row['rgba'],validate=True)
    if len(raw)!=w*h*4:raise ValueError('Incomplete helmet texture: '+name)
    return raw

def colour_pixels(base,rear,values):
    out=bytearray(base);rgb=[int(values['rearColor'][i:i+2],16)/255 for i in (1,3,5)]
    for y in range(1024):
        for x in range(512):
            src=(y*512+x)*4;dst=(y*2048+x)*4
            out[dst:dst+4]=bytes([min(255,round(rear[src+c]*rgb[c]*values['rearBrightness'])) for c in range(3)]+[255])
    # Dedicated opaque black socket islands; the native particles are separate actors.
    out[1536*2048*4:]=bytes((0,0,0,255))*(2048*512)
    return out

def specular_pixels(values):
    raw=bytearray(bytes((25,25,25,32))*(2048*2048));s=round(values['rearSpecular']*255);g=round(values['rearGloss']*255)
    row=bytes((s,s,s,g))*512
    for y in range(1024):raw[y*2048*4:(y*2048+512)*4]=row
    raw[1536*2048*4:]=bytes((0,0,0,0))*(2048*512)
    return raw

def merge_rows(data,rows):
    root=ET.fromstring(data);index={e.get('id'):e for e in root}
    for xml in rows:
        row=ET.fromstring(xml);old=index.get(row.get('id'))
        if old is not None:
            if old.get('name')!=row.get('name'):raise ValueError('Helmet effect ID collision: '+str(row.get('id')))
            root.remove(old)
        root.append(row);index[row.get('id')]=row
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)

def eye_definitions(skin,packs,values):
    preset=values['eyeEffect']
    if preset=='off':return {},None
    # Stable private IDs; collision checked on merge. Do not modify compiled stock FXD data.
    base=60000+(int(hashlib.sha256(skin['id'].encode()).hexdigest()[:6],16)%50000)*8
    prefix='Wraith_'+skin['id'];source={e.get('id'):e for e in ET.fromstring(packs.read('ActorFXDefinitions.xml'))}
    composite=ET.Element('EffectDefinition',name=prefix+'_Eyes',id=str(base),loadType='0',effectCount='0');rows=[];refs=[]
    for side,bone,sign in [('Left','L_eye',1),('Right','R_eye',-1)]:
        donors=[]
        if 'fire' in preset:donors.append(('Fire','1723' if 'green' in preset else '1722'))
        if 'smoke' in preset:donors.append(('Smoke','1748'))
        for kind,donor in donors:
            row=copy.deepcopy(source[donor]);eid=base+1+len(rows)
            row.attrib.update(name=prefix+'_'+side+kind,id=str(eid),boneName=bone,
                offsetX=f"{sign*values['eyeSpread']:.6f}",offsetY='0.000000',offsetZ=f"{values['eyeForward']:.6f}")
            definition=row.get('definitionName');blob=packs.read(definition);refs.append(definition)
            for ref in set(re.findall(rb'[A-Za-z0-9_\-]+\.dds',blob,re.I)):
                if not packs.find(ref.decode()):raise ValueError('Missing particle texture: '+ref.decode())
            rows.append(ET.tostring(row,encoding='unicode'))
            effect=ET.SubElement(composite,'Effect',triggerName='',effectType='FX',effectId=str(eid),contextScope='ALL')
            ET.SubElement(effect,'Trigger',time='0.000000',eventSlot='0')
    composite.set('effectCount',str(len(rows)))
    return {'ActorFXDefinitions.xml':rows,'ActorCompositeEffectDefinitions.xml':[ET.tostring(composite,encoding='unicode')]},{'name':composite.get('name'),'id':str(base),'resources':sorted(set(refs))}

def compile_helmet(skin,assets,actor_names,packs):
    if not skin.get('helmet_finish'):return
    values=settings(skin['helmet_finish'])
    if not skin.get('model_edits'):raise ValueError('Helmet controls require the custom sculpt')
    from skinmaker import encode_dxt5,encode_raw,decode_dds
    rear=texture(skin,REAR,512,1024)
    colour_names={a.get('textureName') for name in actor_names for a in ET.fromstring(assets[name]).findall('./TextureAliases/Alias') if a.get('semanticHash')=='-1295769314'}
    if not colour_names:raise ValueError('Helmet colour binding is absent')
    for name in colour_names:
        if name not in assets:raise ValueError('Helmet colour texture must be private')
        w,h,base=decode_dds(assets[name])
        if (w,h)!=(2048,2048):raise ValueError('Wraith atlas must remain 2048 x 2048')
        assets[name]=encode_dxt5(2048,2048,colour_pixels(base,rear,values),mips=True)
    assets[REAR]=encode_dxt5(512,1024,bytearray(rear),mips=True)
    fullspec=encode_dxt5(2048,2048,specular_pixels(values),mips=True)
    touched=[]
    bound={a.get('textureName') for name in actor_names for a in ET.fromstring(assets[name]).findall('./TextureAliases/Alias') if a.get('semanticHash')=='67211600'}
    for name in bound:
        if name not in assets:raise ValueError('Custom specular texture is not private: '+str(name))
        assets[name]=fullspec;touched.append(name)
    if not touched:raise ValueError('Custom helmet specular binding was not found')
    s=round(values['rearSpecular']*255);g=round(values['rearGloss']*255)
    assets['Wraith_Rider_Rear_S.dds']=encode_raw(512,1024,bytes((s,s,s,g))*(512*1024))
    # A lossless explicit region mask is useful for external painting/export.
    mask=bytearray(bytes((0,0,0,255))*(2048*2048))
    for y in range(1024):mask[y*2048*4:(y*2048+512)*4]=bytes((255,255,255,255))*512
    assets['Wraith_Rider_Rear_Mask.dds']=encode_raw(2048,2048,mask)
    definitions,attachment=eye_definitions(skin,packs,values)
    for name in actor_names:
        actor=ET.fromstring(assets[name]);old=actor.find('EffectList')
        if old is not None:actor.remove(old)
        if attachment:
            effects=ET.SubElement(actor,'EffectList');ET.SubElement(effects,'Effect',toolName='Wraith eye smoke/fire',type='compositeEffect',name=attachment['name'],id=attachment['id'])
        assets[name]=ET.tostring(actor,encoding='utf-8',xml_declaration=True)
    for name,rows in definitions.items():assets[name]=merge_rows(assets.get(name) or packs.read(name),rows)
    skin['helmet_finish_report']={'version':1,'values':values,'definitions':definitions,'attachment':attachment,'rearSource':REAR,
        'rearMask':'Wraith_Rider_Rear_Mask.dds','specularBindings':touched,'mouthOpaqueBlack':True,'inGameValidated':False}
