/* Local illumination preview. Native FX are approximated; this is not a game renderer. */
/* Local illumination preview. Native FX are approximated; this is not a game renderer. */
window.TerrainLighting=(()=>{
 const MAX=24, positions=new Float32Array(MAX*4),colours=new Float32Array(MAX*4),directions=new Float32Array(MAX*4);
 const GLSL=`uniform int uLocalCount;uniform vec4 uLocalPos[24],uLocalColour[24],uLocalDir[24];
 vec3 localLight(vec3 p,vec3 n){vec3 sum=vec3(0.);for(int i=0;i<24;i++){if(i>=uLocalCount)break;
 vec3 delta=uLocalPos[i].xyz-p;float distance=length(delta),range=uLocalPos[i].w;if(distance>=range)continue;
 vec3 l=delta/max(distance,.001);float fall=pow(max(0.,1.-distance/range),2.);
 float cone=uLocalDir[i].w<0.?1.:smoothstep(uLocalDir[i].w,min(1.,uLocalDir[i].w+.22),dot(-l,uLocalDir[i].xyz));
 sum+=uLocalColour[i].rgb*uLocalColour[i].w*fall*cone*(.12+.88*max(dot(n,l),0.));}return sum;}`;
 // Actor-local bulb centres, matching the installed fixture families, not building centres.
 const fixtures={
 'city_props_streetlight.adr':[[0,8.9231815,-4.3],26,2.8,true],
 'city_props_streetlightparking.adr':[[0,8.2631712,0],26,2.8,true],
 'city_props_gaslamp_fixture.adr':[[0,.62,0],10,1.4,false],
 'city_props_walllight.adr':[[-.7641,3.4859,.0135],13,1.4,true],
 'city_props_walllight_nopost.adr':[[-.7641,3.4859,.0135],13,1.4,true],
 'commercial_props_pendantlighting.adr':[[0,.005,0],12,1.8,true],
 'hospital_props_ceilinglight01_on.adr':[[0,-.04,0],12,1.8,true],
 'residential_props_bedroom_lamplarge.adr':[[.55,1.43,0],10,1.2,true],
 'residential_props_bedroom_lampsmall.adr':[[0,.47,0],7,1,true],
 'dam_props_lightwall.adr':[[0,0,.19],8,1.2,true],
 'dam_props_lightlamp.adr':[[0,-.07,0],10,1.4,true]
 };
 // Additional native naming varies between client depots. Exact families below avoid
 // mistaking signs, collision helpers, or whole buildings for lamps.
 function profile(actor){const key=actor.toLowerCase().split(/[\\/]/).pop();if(fixtures[key])return fixtures[key];
 if(/(?:light|lamp).*pendant|pendant.*(?:light|lamp)/.test(key))return [[0,.005,0],12,1.8,true];
 if(/hospital.*ceiling.*on/.test(key))return [[0,-.04,0],12,1.8,true];
 if(/lamp_large/.test(key))return [[.55,1.43,0],10,1.2,false];
 if(/lamp_small/.test(key))return [[0,.47,0],7,1,false];return null;}
 let enabled=true,selected=[],last=-Infinity,extra=[],active=false;
 try{enabled=localStorage.getItem('terrain-light-preview')!=='off';}catch{}
 function setEnabled(value){enabled=!!value;last=-Infinity;try{localStorage.setItem('terrain-light-preview',enabled?'on':'off');}catch{}}
 function update(eye,scene,seasonOn){active=!!seasonOn;if(!active||!enabled){selected=[];return;}
 const now=performance.now();if(now-last<200)return;last=now;
 const candidates=extra.map(l=>({...l})),THREE=window.THREE,m=new THREE.Matrix4(),p=new THREE.Vector3(),d=new THREE.Vector3();
 for(const mesh of scene.children){const spec=profile(mesh.userData?.g?.actor||'');if(!spec||!mesh.isInstancedMesh)continue;
 for(let i=0;i<mesh.count;i++){mesh.getMatrixAt(i,m);m.premultiply(mesh.matrixWorld);p.set(...spec[0]).applyMatrix4(m);
 if(Math.hypot(p.x-eye[0],p.y-eye[1],p.z-eye[2])>200)continue;
 d.set(0,-1,0).transformDirection(m);candidates.push({at:p.toArray(),range:spec[1],power:spec[2],colour:[1,.62,.28],direction:d.toArray(),cone:spec[3]?.55:-1});}}
 for(const l of candidates)l.distance=Math.hypot(...l.at.map((v,i)=>v-eye[i]));
 selected=candidates.filter(l=>l.distance<200).sort((a,b)=>a.distance-a.range-b.distance+b.range).slice(0,MAX);
 positions.fill(0);colours.fill(0);directions.fill(0);
 selected.forEach((l,i)=>{positions.set([...l.at,l.range],i*4);colours.set([...l.colour,l.power],i*4);directions.set([...(l.direction||[0,-1,0]),l.cone??-1],i*4);});}
 function uniforms(THREE){return {uLocalCount:{value:0},uLocalPos:{value:positions},uLocalColour:{value:colours},uLocalDir:{value:directions}};}
 function upload(gl,locations){gl.uniform1i(locations.uLocalCount,selected.length);gl.uniform4fv(locations.uLocalPos,positions);gl.uniform4fv(locations.uLocalColour,colours);gl.uniform4fv(locations.uLocalDir,directions);}
 function decor(project){extra=[];if(!project)return;for(const item of project.decor||[]){if(item.light===false)continue;
 let at=item.at,range=8,power=.9;
 if(item.kind==='lamp'){range=12;power=1.5;}
 else if(item.kind==='campfire'){at=at?.map((v,i)=>v+(i===1?1:0));range=10;}
 else if(item.kind==='candle'){at=at?.map((v,i)=>v+(i===1?.5:0));range=3;power=.5;}
 else continue;if(at)extra.push({at,range,power,colour:[1,.48,.16]});}last=-Infinity;}
 return {GLSL,uniforms,upload,update,decor,setEnabled,get enabled(){return enabled;},get count(){return selected.length;},get lights(){return selected;}};
})();

/* Terrain [beta] · the model renderer on three.js (r169, third_party/three).
   The ground keeps its own WebGL shader (the ground-type splat); every model - buildings, props,
   vehicles, trees, markers, bridges, ghosts, selections - is a three.js InstancedMesh in one scene,
   drawn with the game's layered materials (terrain_api.mesh parts[].material: tiling textures on
   either UV set with their scales, overlays, masks, tints, vertex colour, alpha test/blend; see
   docs/terrain-materials.md). Both share the canvas, the WebGL context and the depth buffer.
   The other scripts keep their immediate-mode calls: makeSet() builds a hidden InstancedMesh,
   drawSet() marks it for this frame, render() draws what was marked. */
'use strict';
window.TerrainThree=function(gl,canvas){
const THREE=window.THREE;
const renderer=new THREE.WebGLRenderer({canvas,context:gl,antialias:true});
renderer.autoClear=false;renderer.sortObjects=true;renderer.outputColorSpace=THREE.LinearSRGBColorSpace;
const scene=new THREE.Scene();   // model sets keep identity matrices (matrixAutoUpdate off); gizmos update themselves
const camera=new THREE.PerspectiveCamera();camera.matrixAutoUpdate=false;camera.matrixWorldAutoUpdate=false;
let frame=0;
// shared uniforms: every material reads the same objects, so the season look and the texture
// switch change all of them at once
const G={uEye:{value:new THREE.Vector3()},uFog:{value:0},uFogCol:{value:new THREE.Color(.11,.14,.17)},uLightTint:{value:new THREE.Vector3(1,1,1)},
 uSnow:{value:0},uTexOn:{value:1},...TerrainLighting.uniforms(THREE)};

// ------------------------------------------------------------ textures (the hub decodes each DDS to a PNG)
const PLACE=(()=>{const c=document.createElement('canvas');c.width=c.height=1;const x=c.getContext('2d');x.fillStyle='#96968f';x.fillRect(0,0,1,1);return c;})();
const WHITE=(()=>{const c=document.createElement('canvas');c.width=c.height=1;const x=c.getContext('2d');x.fillStyle='#fff';x.fillRect(0,0,1,1);return c;})();
const textures=new Map();
let texSize=256;
function texture(name,size=texSize){if(!name)return null;const key=name+'|'+size;let t=textures.get(key);if(t)return t;
 t=new THREE.Texture(PLACE);t.wrapS=t.wrapT=THREE.RepeatWrapping;t.flipY=false;t.colorSpace=THREE.NoColorSpace;
 t.minFilter=THREE.LinearMipmapLinearFilter;t.magFilter=THREE.LinearFilter;t.anisotropy=Math.min(8,renderer.capabilities.getMaxAnisotropy());t.needsUpdate=true;
 t.userData={ready:false,name,size,attempts:0};textures.set(key,t);
 const load=()=>{
  t.userData.attempts++;t.userData.failed=false;
  const im=new Image();im.onload=()=>{
   // Three uses immutable GPU storage: a rendered 1x1 placeholder cannot be
   // resized in place. Release that allocation before uploading the real DDS
   // preview, retaining the Texture object referenced by every material.
   t.dispose();t.image=im;t.needsUpdate=true;t.userData.ready=true;t.userData.failed=false;
  };
  im.onerror=()=>{t.userData.failed=true;if(t.userData.attempts<3)setTimeout(load,500*t.userData.attempts);};
  im.src=`/api/terrain/texture?name=${encodeURIComponent(name)}&size=${size}${t.userData.attempts>1?'&retry='+t.userData.attempts:''}`;
 };t.userData.reload=load;load();return t;}
const white=new THREE.Texture(WHITE);white.needsUpdate=true;white.flipY=false;

// ------------------------------------------------------------ the layered material
const MODES={base:0,multiply:1,overlay:2,lerp:3,add:4};
const VS=`precision highp float;
uniform mat4 modelMatrix,viewMatrix,projectionMatrix;
in vec3 position;in vec3 normal;in vec2 uv;in vec2 uv1;in vec4 color;in mat4 instanceMatrix;in vec3 instanceColor;
out vec3 vN;out vec3 vP;out vec2 vUV0;out vec2 vUV1;out vec4 vCol;out vec3 vTint;
void main(){mat4 m=modelMatrix*instanceMatrix;vec4 w=m*vec4(position,1.);vP=w.xyz;vN=mat3(m)*normal;vUV0=uv;vUV1=uv1;vCol=color;vTint=instanceColor;gl_Position=projectionMatrix*viewMatrix*w;}`;
const FS=`precision highp float;
in vec3 vN;in vec3 vP;in vec2 vUV0;in vec2 vUV1;in vec4 vCol;in vec3 vTint;
uniform vec3 uEye,uFogCol,uLightTint;uniform float uFog,uSnow,uTexOn;
uniform int uLayers,uPaint,uVcol,uBlend;uniform sampler2D uTex0,uTex1,uTex2,uTex3,uMask0,uMask1,uMask2,uMask3;
uniform vec4 uSO[4];uniform ivec4 uUv,uMode,uMaskOn,uMaskCh,uMaskUv;uniform vec4 uStrength;uniform vec3 uLT[4];
uniform vec3 uTint,uBaseCol;uniform float uAlphaTest;
uniform sampler2D uEmi;uniform int uEmiOn,uEmiCh,uEmiUv;uniform vec2 uEmiRange;   // the game's emissive (lamps, signs, string lights)
${TerrainLighting.GLSL}
out vec4 o;
vec4 layerTex(int i,vec2 t){vec4 r=texture(uTex3,t);if(i==0)r=texture(uTex0,t);else if(i==1)r=texture(uTex1,t);else if(i==2)r=texture(uTex2,t);return r;}
vec4 maskTex(int i,vec2 t){vec4 r=texture(uMask3,t);if(i==0)r=texture(uMask0,t);else if(i==1)r=texture(uMask1,t);else if(i==2)r=texture(uMask2,t);return r;}
float chan(vec4 v,int c){return c==0?v.r:c==1?v.g:c==2?v.b:v.a;}
// recolour (season_build.recolour_pixels): negative = repaint the coloured areas keeping the shading, positive = multiply
vec3 recolour(vec3 c,vec3 t){if(t.r>=0.)return c*t;t=-t;float lum=dot(c,vec3(.3,.59,.11)),sat=max(c.r,max(c.g,c.b))-min(c.r,min(c.g,c.b));
 return mix(c,min(t*lum*2.2,vec3(1.)),max(smoothstep(.06,.3,sat),smoothstep(.28,.62,lum)));}
vec3 snowy(vec3 c,vec3 n){if(uSnow<=0.)return c;float up=smoothstep(.45,.8,n.y),lum=dot(c,vec3(.3,.59,.11));return mix(c,vec3(.9,.93,.98)*(.8+.4*lum),uSnow*max(up,.12));}
void main(){
 vec3 n=normalize(vN);if(!gl_FrontFacing)n=-n;
 vec3 col=uBaseCol;float alpha=1.;
 if(uTexOn>.5){
  for(int i=0;i<4;i++){if(i>=uLayers)break;
   vec2 t=(uUv[i]==1?vUV1:vUV0)*uSO[i].xy+uSO[i].zw;vec4 s=layerTex(i,t);vec3 c=s.rgb*uLT[i];if(i==uPaint)c=recolour(c,vTint);
   float k=uStrength[i];if(uMaskOn[i]==1)k*=chan(maskTex(i,uMaskUv[i]==1?vUV1:vUV0),uMaskCh[i]);
   int m=uMode[i];
   if(m==0){col=c;alpha=s.a;}
   else if(m==1)col*=mix(vec3(1.),c,k);
   else if(m==2){vec3 ov=mix(2.*col*c,1.-2.*(1.-col)*(1.-c),step(.5,col));col=mix(col,ov,k);}
   else if(m==3)col=mix(col,c,k);
   else col+=c*k;}}
 if(uVcol==1)col*=vCol.rgb;
 if(uPaint<0)col=recolour(col,vTint);
 if(alpha<uAlphaTest)discard;
 col*=uTint;col=snowy(col,n);
 vec3 albedo=col;
 vec3 L=normalize(vec3(.45,.8,.35));float d=max(dot(n,L),0.);
 col=(col*(.36+.78*d)+col*vec3(.05,.06,.08)*max(n.y,0.))*uLightTint;col+=albedo*localLight(vP,n);
 // glow as the game computes it from the spec map's channel (docs/terrain-materials.md, Emissive): after
 // the lighting, so a lit bulb stays bright at night
 if(uEmiOn==1&&uTexOn>.5){float b=chan(texture(uEmi,uEmiUv==1?vUV1:vUV0),uEmiCh);
  float e=clamp((mix(uEmiRange.x,uEmiRange.y,b)*clamp(32.*b,0.,1.)-4.)/8.,0.,1.);col+=albedo*2.*e;}
 float f=1.-exp(-length(vP-uEye)*uFog);col=mix(col,uFogCol,clamp(f,0.,.9));
 o=vec4(pow(max(col,vec3(0.)),vec3(1./1.1)),uBlend>0?alpha:1.);}`;
const materials=new Map();
function descriptor(part,colour){   // the mesh part's layered material, or its one colour map
 const m=part.material;
 if(m&&Array.isArray(m.layers)&&m.layers.length)return m;
 return {layers:part.texture?[{texture:part.texture,uv:0,scale:[1,1],offset:[0,0],mode:'base',strength:1}]:[],tint:[1,1,1],vertexColor:'none',alphaTest:null,blend:'opaque',twoSided:true};}
function material(part,colour,size=texSize){const d=descriptor(part,colour),key=JSON.stringify(d)+'|'+size+'|'+colour;let mat=materials.get(key);if(mat)return mat;
 const L=d.layers.slice(0,4),tex=i=>L[i]?.texture?texture(L[i].texture,size):white,mask=i=>L[i]?.mask?.texture?texture(L[i].mask.texture,size):white;
 const u={...G,uLayers:{value:L.length},uTex0:{value:tex(0)},uTex1:{value:tex(1)},uTex2:{value:tex(2)},uTex3:{value:tex(3)},
  uMask0:{value:mask(0)},uMask1:{value:mask(1)},uMask2:{value:mask(2)},uMask3:{value:mask(3)},
  uSO:{value:[0,1,2,3].map(i=>new THREE.Vector4(...(L[i]?.scale||[1,1]),...(L[i]?.offset||[0,0])))},
  uUv:{value:[0,1,2,3].map(i=>L[i]?.uv===1?1:0)},uMode:{value:[0,1,2,3].map(i=>MODES[L[i]?.mode]??(i?1:0))},
  uStrength:{value:new THREE.Vector4(...[0,1,2,3].map(i=>L[i]?.strength??1))},
  uMaskOn:{value:[0,1,2,3].map(i=>L[i]?.mask?.texture?1:0)},uMaskCh:{value:[0,1,2,3].map(i=>'rgba'.indexOf(L[i]?.mask?.channel||'r'))},uMaskUv:{value:[0,1,2,3].map(i=>L[i]?.mask?.uv===1?1:0)},
  uLT:{value:[0,1,2,3].map(i=>new THREE.Vector3(...(L[i]?.tint||[1,1,1])))},
  uTint:{value:new THREE.Vector3(...(d.tint||[1,1,1]))},uBaseCol:{value:new THREE.Vector3(...(colour||[.6,.6,.58]))},
  uVcol:{value:d.vertexColor==='multiply'?1:0},uAlphaTest:{value:d.alphaTest??-1},uBlend:{value:d.blend==='alpha'||d.blend==='additive'?1:0},
  uPaint:{value:Number.isInteger(d.paint?.layer)?d.paint.layer:-1},
  uEmi:{value:d.emissive?.texture?texture(d.emissive.texture,size):white},uEmiOn:{value:d.emissive?.texture?1:0},
  uEmiCh:{value:Math.max(0,'rgba'.indexOf(d.emissive?.channel||'b'))},uEmiUv:{value:d.emissive?.uv===1?1:0},
  uEmiRange:{value:new THREE.Vector2(d.emissive?.min??4,d.emissive?.max??16)}};
 mat=new THREE.RawShaderMaterial({glslVersion:THREE.GLSL3,vertexShader:VS,fragmentShader:FS,uniforms:u,side:THREE.DoubleSide,
  transparent:d.blend==='alpha'||d.blend==='additive',depthWrite:!(d.blend==='alpha'||d.blend==='additive'),
  blending:d.blend==='additive'?THREE.AdditiveBlending:THREE.NormalBlending});
 materials.set(key,mat);return mat;}

// ------------------------------------------------------------ geometry: one BufferGeometry per model, a group per part
function geometryFrom(g){
 const geo=new THREE.BufferGeometry();
 geo.setAttribute('position',new THREE.BufferAttribute(g.pos,3));
 geo.setAttribute('normal',new THREE.BufferAttribute(g.nrm&&g.nrm.length===g.pos.length?g.nrm:new Float32Array(g.pos.length),3));
 geo.setAttribute('uv',new THREE.BufferAttribute(g.uv&&g.uv.length?g.uv:new Float32Array(g.pos.length/3*2),2));
 if(g.uv1&&g.uv1.length)geo.setAttribute('uv1',new THREE.BufferAttribute(g.uv1,2));
 if(g.col&&g.col.length)geo.setAttribute('color',new THREE.BufferAttribute(g.col,4,true));
 geo.setIndex(new THREE.BufferAttribute(g.idx,1));
 (g.parts||[{first:0,count:g.idx.length}]).forEach((p,i)=>geo.addGroup(p.first,p.count,i));
 return geo;}
function materialsFor(g,size=texSize){return (g.parts||[{first:0,count:g.idx.length,texture:null}]).map(p=>material(p,g.colour,size));}

// ------------------------------------------------------------ instanced sets
// rows: [x,y,z,yaw,pitch,roll,sx,sy,sz(,r,g,b)] - T·Ry·Rx·Rz·S, column-major (three's Euler 'YXZ')
function matrices(rows,out){rows.forEach((r,i)=>{const [x,y,z,yw,pt,rl,sx,sy,sz]=r,cy=Math.cos(yw),sy_=Math.sin(yw),cp=Math.cos(pt),sp=Math.sin(pt),cr=Math.cos(rl),sr=Math.sin(rl);
 const r00=cy*cr+sy_*sp*sr,r01=-cy*sr+sy_*sp*cr,r02=sy_*cp,r10=cp*sr,r11=cp*cr,r12=-sp,r20=-sy_*cr+cy*sp*sr,r21=sy_*sr+cy*sp*cr,r22=cy*cp;
 out.set([r00*sx,r10*sx,r20*sx,0,r01*sy,r11*sy,r21*sy,0,r02*sz,r12*sz,r22*sz,0,x,y,z,1],i*16);});return out;}
function makeSet(g,rows,opts={}){
 if(!g||!g.idx||!g.idx.length||!rows.length)return null;
 if(!g.geo)g.geo=geometryFrom(g);
 const mesh=new THREE.InstancedMesh(g.geo,materialsFor(g),rows.length);
 matrices(rows,mesh.instanceMatrix.array);mesh.instanceMatrix.needsUpdate=true;
 const tint=opts.tint||[1,1,1],cols=new Float32Array(rows.length*3);rows.forEach((r,i)=>cols.set(r.length>=12?[r[9],r[10],r[11]]:tint,i*3));
 mesh.instanceColor=new THREE.InstancedBufferAttribute(cols,3);
 mesh.frustumCulled=false;mesh.visible=false;mesh.matrixAutoUpdate=false;mesh.userData.frame=-1;mesh.userData.g=g;scene.add(mesh);
 let cx=0,cy=0,cz=0;for(const r of rows){cx+=r[0];cy+=r[1];cz+=r[2];}const n=rows.length;cx/=n;cy/=n;cz/=n;
 let spread=0;for(const r of rows)spread=Math.max(spread,Math.hypot(r[0]-cx,r[2]-cz)+(g.radius||1)*Math.max(r[6],r[7],r[8]));
 return {mesh,g,n,centre:[cx,cy,cz],spread,small:(g.radius||1)<2.5,tint};}
function setRows(s,rows){if(!s)return;s.mesh.boundingSphere=null;s.mesh.boundingBox=null;matrices(rows.slice(0,s.n),s.mesh.instanceMatrix.array);s.mesh.instanceMatrix.needsUpdate=true;
 if(rows.some(r=>r.length>=12)){const a=s.mesh.instanceColor.array;rows.slice(0,s.n).forEach((r,i)=>a.set(r.length>=12?[r[9],r[10],r[11]]:s.tint,i*3));s.mesh.instanceColor.needsUpdate=true;}}
function setTint(s,tint){if(!s)return;s.tint=tint;const a=s.mesh.instanceColor.array;for(let i=0;i<s.n;i++)a.set(tint,i*3);s.mesh.instanceColor.needsUpdate=true;}
function freeSet(s){if(!s||!s.mesh)return;scene.remove(s.mesh);s.mesh.dispose();s.mesh=null;}
function freeGeometry(g){if(g?.geo){g.geo.dispose();g.geo=null;}}
function drawSet(s){if(s&&s.mesh)s.mesh.userData.frame=frame;}
// texture quality: materials are rebuilt at the new size on next use
function setTextureSize(size){if(size===texSize)return;texSize=size;for(const o of scene.children)if(o.isInstancedMesh&&o.userData.g)o.material=materialsFor(o.userData.g);}

// ------------------------------------------------------------ a frame
function begin(){frame++;}
function render(P,V,eye,look){
 camera.projectionMatrix.fromArray(P);camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
 camera.matrixWorldInverse.fromArray(V);camera.matrixWorld.copy(camera.matrixWorldInverse).invert();
 G.uLocalCount.value=TerrainLighting.count;G.uEye.value.set(eye[0],eye[1],eye[2]);G.uFog.value=look.fog;G.uFogCol.value.setRGB(...look.fogCol);G.uLightTint.value.set(...look.light);G.uSnow.value=look.snow;G.uTexOn.value=look.texOn?1:0;
 let shown=0;for(const o of scene.children)if(o.isInstancedMesh){o.visible=o.userData.frame===frame;if(o.visible)shown+=o.count;}
 updateGlows();renderer.resetState();renderer.setViewport(0,0,canvas.width,canvas.height);renderer.render(scene,camera);renderer.resetState();return shown;}

// Intersect only model surfaces, never placement ghosts or transform handles.
const surfaceRay=new THREE.Raycaster(),surfaceMatrix=new THREE.Matrix4(),surfaceNormalMatrix=new THREE.Matrix3();
function pickSurface(o,d,{exclude=[],ignoreDecor=[],far=6000,wall=false}={}){
 surfaceRay.set(new THREE.Vector3(...o),new THREE.Vector3(...d));surfaceRay.near=.01;surfaceRay.far=far;
 const ignored=new Set(exclude),ignoredDecor=new Set(ignoreDecor),hits=[];
 for(const mesh of scene.children){
  if(!mesh.isInstancedMesh||!mesh.visible||!mesh.userData.g?.actor||mesh.userData.placementIgnore||ignored.has(mesh))continue;
  mesh.raycast(surfaceRay,hits);
 }
 hits.sort((a,b)=>a.distance-b.distance);
 for(const hit of hits){
  if(!hit.face||ignoredDecor.has(hit.object.userData.decorIndices?.[hit.instanceId]))continue;
  hit.object.getMatrixAt(hit.instanceId,surfaceMatrix);surfaceMatrix.premultiply(hit.object.matrixWorld);
  const n=hit.face.normal.clone().applyNormalMatrix(surfaceNormalMatrix.getNormalMatrix(surfaceMatrix));
  if(n.dot(surfaceRay.ray.direction)>0)n.negate();
  // A wall-mode click must not fall through a horizontal surface to an unseen wall.
  if(wall&&Math.abs(n.y)>.6)return null;
  return {at:hit.point.toArray(),normal:n.toArray(),distance:hit.distance,mesh:hit.object,instanceId:hit.instanceId,ground:false};
 }
 return null;
}

// Public preview status: lets a user retry a failed colour texture without
// discarding their map edits or reloading the whole editor.
function actorTextureStatus(actor,retry=false){
 const list=new Set(),states=[];
 for(const mesh of scene.children){if(mesh.userData.g?.actor!==actor)continue;
  for(const m of (Array.isArray(mesh.material)?mesh.material:[mesh.material])){
   const count=m.uniforms?.uLayers?.value||0;
   for(let i=0;i<count;i++){const t=m.uniforms['uTex'+i]?.value;if(!t||t===white||list.has(t))continue;list.add(t);
    if(retry&&!t.userData.ready){t.userData.attempts=0;t.userData.reload?.();}
    states.push({name:t.userData.name,ready:!!t.userData.ready,failed:!!t.userData.failed});
   }
  }
 }
 return states;
}

// ------------------------------------------------------------ a model's icon
const glowGeometry=new THREE.BufferGeometry(),glowPositions=new Float32Array(24*3);
glowGeometry.setAttribute('position',new THREE.BufferAttribute(glowPositions,3));glowGeometry.setDrawRange(0,0);
const glowMaterial=new THREE.ShaderMaterial({transparent:true,depthWrite:false,depthTest:true,blending:THREE.AdditiveBlending,
 vertexShader:'void main(){vec4 p=modelViewMatrix*vec4(position,1.);gl_Position=projectionMatrix*p;gl_PointSize=clamp(220./max(1.,-p.z),3.,22.);}',
 fragmentShader:'void main(){float r=length(gl_PointCoord-.5)*2.;if(r>1.)discard;gl_FragColor=vec4(1.,.55,.18,pow(1.-r,2.)*.7);}'});
const glows=new THREE.Points(glowGeometry,glowMaterial);glows.frustumCulled=false;scene.add(glows);
function updateGlows(){const lights=TerrainLighting.lights;lights.forEach((l,i)=>glowPositions.set(l.at,i*3));glowGeometry.attributes.position.needsUpdate=true;glowGeometry.setDrawRange(0,0); /* native bulb materials supply the visible glow */}
let thumbRT=null;
async function thumbnail(g,size=128){
 if(!g||!g.idx.length)return null;
 const mats=materialsFor(g,256),texs=mats.flatMap(m=>[0,1,2,3].map(i=>m.uniforms['uTex'+i].value)).filter(t=>t&&t!==white);
 for(const t0=performance.now();texs.some(t=>!t.userData.ready&&!t.userData.failed)&&performance.now()-t0<4000;)await new Promise(r=>setTimeout(r,50));
 let x0=Infinity,y0=Infinity,z0=Infinity,x1=-Infinity,y1=-Infinity,z1=-Infinity;const P=g.pos;
 for(let i=0;i<P.length;i+=3){x0=Math.min(x0,P[i]);x1=Math.max(x1,P[i]);y0=Math.min(y0,P[i+1]);y1=Math.max(y1,P[i+1]);z0=Math.min(z0,P[i+2]);z1=Math.max(z1,P[i+2]);}
 if(!Number.isFinite(x0))return null;
 const c=new THREE.Vector3((x0+x1)/2,(y0+y1)/2,(z0+z1)/2),r=Math.max(.05,Math.hypot(x1-x0,y1-y0,z1-z0)/2),fov=.34,d=r/Math.sin(fov)*1.04,yaw=.72,pitch=.38;
 const cam=new THREE.PerspectiveCamera(fov*2*180/Math.PI,1,Math.max(.01,d-r*1.5),d+r*1.5);
 cam.position.set(c.x+d*Math.cos(pitch)*Math.sin(yaw),c.y+d*Math.sin(pitch),c.z+d*Math.cos(pitch)*Math.cos(yaw));cam.lookAt(c);cam.updateMatrixWorld();
 if(!thumbRT||thumbRT.width!==size){thumbRT?.dispose();thumbRT=new THREE.WebGLRenderTarget(size,size,{depthBuffer:true});}
 if(!g.geo)g.geo=geometryFrom(g);
 const mesh=new THREE.InstancedMesh(g.geo,mats,1);matrices([[0,0,0,0,0,0,1,1,1]],mesh.instanceMatrix.array);mesh.instanceColor=new THREE.InstancedBufferAttribute(new Float32Array([1,1,1]),3);mesh.frustumCulled=false;
 const s2=new THREE.Scene();s2.add(mesh);
 const keep={localCount:G.uLocalCount.value,eye:G.uEye.value.clone(),fog:G.uFog.value,light:G.uLightTint.value.clone(),snow:G.uSnow.value,tex:G.uTexOn.value};
 G.uLocalCount.value=0;G.uEye.value.copy(cam.position);G.uFog.value=0;G.uLightTint.value.set(1.08,1.08,1.08);G.uSnow.value=0;G.uTexOn.value=1;
 renderer.resetState();renderer.setRenderTarget(thumbRT);renderer.setClearColor(0x000000,0);renderer.clear();renderer.render(s2,cam);
 const px=new Uint8Array(size*size*4);renderer.readRenderTargetPixels(thumbRT,0,0,size,size,px);renderer.setRenderTarget(null);renderer.resetState();
 G.uLocalCount.value=keep.localCount;G.uEye.value.copy(keep.eye);G.uFog.value=keep.fog;G.uLightTint.value.copy(keep.light);G.uSnow.value=keep.snow;G.uTexOn.value=keep.tex;mesh.dispose();
 const out=document.createElement('canvas');out.width=out.height=size;const x=out.getContext('2d'),img=x.createImageData(size,size);
 for(let y=0;y<size;y++)img.data.set(px.subarray((size-1-y)*size*4,(size-y)*size*4),y*size*4);
 x.putImageData(img,0,0);return out.toDataURL('image/png');}

return {THREE,renderer,scene,camera,G,texture,geometryFrom,makeSet,setRows,setTint,freeSet,freeGeometry,drawSet,begin,render,thumbnail,setTextureSize,
 pickSurface,actorTextureStatus,textureCount:()=>textures.size,materialCount:()=>materials.size};};
