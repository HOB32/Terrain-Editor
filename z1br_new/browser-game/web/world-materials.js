import * as THREE from 'three';
import {createWorldWeatherUniforms} from './world-weather-preview.js';
// Native material descriptors and blend equations ported from DevHub terrain-three.js.
export function createWorldMaterials(texture,weather=createWorldWeatherUniforms(),retainTexture=()=>{},releaseTexture=()=>{}){
 const white=new THREE.DataTexture(new Uint8Array([255,255,255,255]),1,1);white.needsUpdate=true;
 const G={...weather,uTexOn:{value:1}};
const MODES={base:0,multiply:1,overlay:2,lerp:3,add:4};
const VS=`precision highp float;
uniform mat4 modelMatrix,viewMatrix,projectionMatrix;
in vec3 position;in vec3 normal;in vec2 uv;in vec2 uv1;in vec2 uv2;in vec4 color;in mat4 instanceMatrix;in vec3 instanceColor;
out vec3 vN;out vec3 vP;out vec2 vUV0;out vec2 vUV1;out vec2 vUV2;out vec4 vCol;out vec3 vTint;
void main(){mat4 m=modelMatrix*instanceMatrix;vec4 w=m*vec4(position,1.);vP=w.xyz;vN=mat3(m)*normal;vUV0=uv;vUV1=uv1;vUV2=uv2;vCol=color;vTint=instanceColor;gl_Position=projectionMatrix*viewMatrix*w;}`;
const FS=`precision highp float;
in vec3 vN;in vec3 vP;in vec2 vUV0;in vec2 vUV1;in vec2 vUV2;in vec4 vCol;in vec3 vTint;
uniform float uEditorLight;uniform vec3 cameraPosition,uFogCol,uLightTint;uniform float uFog,uSnow,uTexOn;
uniform int uLayers,uPaint,uVcol,uBlend;uniform sampler2D uTex0,uTex1,uTex2,uTex3,uMask0,uMask1,uMask2,uMask3;
uniform vec4 uSO[4];uniform ivec4 uUv,uMode,uSource,uMaskOn,uMaskCh,uMaskUv;uniform vec4 uStrength;uniform vec3 uLT[4];
uniform vec4 uStrengthMin;uniform vec2 uMaskOffset[4],uRemap[4];uniform vec3 uRampShadow[4],uRampLow[4],uRampHigh[4],uRampHighlight[4];
uniform sampler2D uNormal;uniform int uNormalOn,uNormalUv;uniform vec3 uNormalPose;uniform float uOpacity;
uniform vec3 uTint,uBaseCol;uniform float uAlphaTest;
uniform sampler2D uEmi;uniform int uEmiOn,uEmiCh,uEmiUv;uniform vec2 uEmiRange;   // the game's emissive (lamps, signs, string lights)
vec3 localLight(vec3 p,vec3 n){return vec3(0.);}
out vec4 o;
vec4 layerTex(int i,vec2 t){vec4 r=texture(uTex3,t);if(i==0)r=texture(uTex0,t);else if(i==1)r=texture(uTex1,t);else if(i==2)r=texture(uTex2,t);return r;}
vec4 maskTex(int i,vec2 t){vec4 r=texture(uMask3,t);if(i==0)r=texture(uMask0,t);else if(i==1)r=texture(uMask1,t);else if(i==2)r=texture(uMask2,t);return r;}
float chan(vec4 v,int c){return c==0?v.r:c==1?v.g:c==2?v.b:v.a;}
vec2 coords(int channel){return channel==2?vUV2:channel==1?vUV1:vUV0;}
vec3 rampColour(vec3 t,int i){vec3 d=abs(t-.5)*2.;vec3 r=mix(mix(uRampLow[i],uRampShadow[i],d),mix(uRampHigh[i],uRampHighlight[i],d),step(.500001,t));return mix(t,r,d);}
vec3 mappedNormal(vec3 n){
 if(uNormalOn==0)return n;
 vec2 uv=coords(uNormalUv)*uNormalPose.z+uNormalPose.xy;
 vec4 sampled=texture(uNormal,uv);vec2 xy=vec2(sampled.a*2.-1.,-(sampled.g*2.-1.));
 vec3 mapN=vec3(xy,sqrt(max(1.-dot(xy,xy),0.)));
 vec3 dx=dFdx(vP),dy=dFdy(vP);vec2 tx=dFdx(uv),ty=dFdy(uv);
 vec3 py=cross(dy,n),px=cross(n,dx),T=py*tx.x+px*ty.x,B=py*tx.y+px*ty.y;
 float size=max(dot(T,T),dot(B,B));if(size<1e-14)return n;
 return normalize(mat3(T*inversesqrt(size),B*inversesqrt(size),n)*mapN);
}
// recolour (season_build.recolour_pixels): negative = repaint the coloured areas keeping the shading, positive = multiply
vec3 recolour(vec3 c,vec3 t){if(t.r>=0.)return c*t;t=-t;float lum=dot(c,vec3(.3,.59,.11)),sat=max(c.r,max(c.g,c.b))-min(c.r,min(c.g,c.b));
 return mix(c,min(t*lum*2.2,vec3(1.)),max(smoothstep(.06,.3,sat),smoothstep(.28,.62,lum)));}
vec3 snowy(vec3 c,vec3 n){if(uSnow<=0.)return c;float up=smoothstep(.45,.8,n.y),lum=dot(c,vec3(.3,.59,.11));return mix(c,vec3(.9,.93,.98)*(.8+.4*lum),uSnow*max(up,.12));}
void main(){
 vec3 n=normalize(vN);if(!gl_FrontFacing)n=-n;n=mappedNormal(n);
 vec3 col=uBaseCol;float alpha=1.;
 if(uTexOn>.5){
  for(int i=0;i<4;i++){if(i>=uLayers)break;
   vec2 t=coords(uUv[i])*uSO[i].xy+uSO[i].zw;vec4 s=uSource[i]==1?vCol:layerTex(i,t);vec3 c=s.rgb*uLT[i];
   c=rampColour(c,i);c=mix(mix(vec3(uRemap[i].x),vec3(.5),clamp(2.*c,0.,1.)),vec3(uRemap[i].y),clamp(2.*c-1.,0.,1.));if(i==uPaint)c=recolour(c,vTint);
   float k=uStrength[i];if(uMaskOn[i]==1)k=mix(uStrengthMin[i],k,chan(maskTex(i,coords(uMaskUv[i])+uMaskOffset[i]),uMaskCh[i]));
   int m=uMode[i];
   if(m==0){col=c;alpha=s.a;}
   else if(m==1)col*=mix(vec3(1.),c,k);
   else if(m==2){vec3 ov=mix(2.*col*c,1.-2.*(1.-col)*(1.-c),step(.5,c));col=mix(col,ov,k);}
   else if(m==3)col=mix(col,c,k);
   else col+=c*k;}}
 if(uVcol==1)col*=vCol.rgb;
 if(uPaint<0)col=recolour(col,vTint);
 if(alpha<uAlphaTest)discard;if(uBlend>0)alpha=mix(alpha,1.,uOpacity);
 col*=uTint;col=snowy(col,n);
 vec3 albedo=col;
 vec3 L=normalize(vec3(.45,.8,.35));float d=max(dot(n,L),0.);
 col=(col*(.36+.78*d)+col*vec3(.05,.06,.08)*max(n.y,0.))*uLightTint;col=mix(col,albedo*(.68+.42*d),uEditorLight);col+=albedo*localLight(vP,n);
 // glow as the game computes it from the spec map's channel (docs/terrain-materials.md, Emissive): after
 // the lighting, so a lit bulb stays bright at night
 if(uEmiOn==1&&uTexOn>.5){float b=chan(texture(uEmi,coords(uEmiUv)),uEmiCh);
  float e=clamp((mix(uEmiRange.x,uEmiRange.y,b)*clamp(32.*b,0.,1.)-4.)/8.,0.,1.);col+=albedo*2.*e;}
 float f=1.-exp(-length(vP-cameraPosition)*uFog);col=mix(col,uFogCol,clamp(f,0.,.9));
 o=vec4(pow(max(col,vec3(0.)),vec3(1./1.1)),uBlend>0?alpha:1.);}`;
const materials=new Map();
const byMaterial=new Map();
function descriptor(part,colour){   // the mesh part's layered material, or its one colour map
 const m=part.material;
 if(m&&Array.isArray(m.layers)&&m.layers.length)return m;
 return {layers:part.texture?[{texture:part.texture,uv:0,scale:[1,1],offset:[0,0],mode:'base',strength:1}]:[],tint:[1,1,1],vertexColor:'none',alphaTest:null,blend:'opaque',twoSided:true};}
function material(part,colour,size=256){const d=descriptor(part,colour),key=JSON.stringify(d)+'|'+size+'|'+colour;const entry=materials.get(key);if(entry){entry.refs++;return entry.mat;}
 const L=d.layers.slice(0,4),tex=i=>L[i]?.texture?texture(L[i].texture,size):white,mask=i=>L[i]?.mask?.texture?texture(L[i].mask.texture,size):white;
 const u={...G,uLayers:{value:L.length},uTex0:{value:tex(0)},uTex1:{value:tex(1)},uTex2:{value:tex(2)},uTex3:{value:tex(3)},
  uMask0:{value:mask(0)},uMask1:{value:mask(1)},uMask2:{value:mask(2)},uMask3:{value:mask(3)},
  uSO:{value:[0,1,2,3].map(i=>new THREE.Vector4(...(L[i]?.scale||[1,1]),...(L[i]?.offset||[0,0])))},
  uUv:{value:[0,1,2,3].map(i=>L[i]?.uv===2?2:L[i]?.uv===1?1:0)},uMode:{value:[0,1,2,3].map(i=>MODES[L[i]?.mode]??(i?1:0))},
  uSource:{value:[0,1,2,3].map(i=>L[i]?.source==='vertexColor'?1:0)},
  uStrength:{value:new THREE.Vector4(...[0,1,2,3].map(i=>L[i]?.strength??1))},
  uStrengthMin:{value:new THREE.Vector4(...[0,1,2,3].map(i=>L[i]?.strengthMin??0))},
  uMaskOffset:{value:[0,1,2,3].map(i=>new THREE.Vector2(...(L[i]?.mask?.offset||[0,0])))},
  uRemap:{value:[0,1,2,3].map(i=>new THREE.Vector2(...(L[i]?.remap||[0,1])))},
  uRampShadow:{value:[0,1,2,3].map(i=>new THREE.Vector3(...(L[i]?.ramp?.shadow||[0,0,0])))},
  uRampLow:{value:[0,1,2,3].map(i=>new THREE.Vector3(...(L[i]?.ramp?.midLow||[.5,.5,.5])))},
  uRampHigh:{value:[0,1,2,3].map(i=>new THREE.Vector3(...(L[i]?.ramp?.midHigh||[.5,.5,.5])))},
  uRampHighlight:{value:[0,1,2,3].map(i=>new THREE.Vector3(...(L[i]?.ramp?.highlight||[1,1,1])))},
  uNormal:{value:d.normal?.texture?texture(d.normal.texture,size):white},uNormalOn:{value:d.normal?.texture?1:0},uNormalUv:{value:d.normal?.uv??0},
  uNormalPose:{value:new THREE.Vector3(...(d.normal?.offset||[0,0]),d.normal?.scale??1)},uOpacity:{value:d.opacity??0},
  uMaskOn:{value:[0,1,2,3].map(i=>L[i]?.mask?.texture?1:0)},uMaskCh:{value:[0,1,2,3].map(i=>'rgba'.indexOf(L[i]?.mask?.channel||'r'))},uMaskUv:{value:[0,1,2,3].map(i=>L[i]?.mask?.uv===2?2:L[i]?.mask?.uv===1?1:0)},
  uLT:{value:[0,1,2,3].map(i=>new THREE.Vector3(...(L[i]?.tint||[1,1,1])))},
  uTint:{value:new THREE.Vector3(...(d.tint||[1,1,1]))},uBaseCol:{value:new THREE.Vector3(...(colour||[.6,.6,.58]))},
  uVcol:{value:d.vertexColor==='multiply'?1:0},uAlphaTest:{value:d.alphaTest??-1},uBlend:{value:d.blend==='alpha'||d.blend==='additive'?1:0},
  uPaint:{value:Number.isInteger(d.paint?.layer)?d.paint.layer:-1},
  uEmi:{value:d.emissive?.texture?texture(d.emissive.texture,size):white},uEmiOn:{value:d.emissive?.texture?1:0},
  uEmiCh:{value:Math.max(0,'rgba'.indexOf(d.emissive?.channel||'b'))},uEmiUv:{value:d.emissive?.uv===2?2:d.emissive?.uv===1?1:0},
  uEmiRange:{value:new THREE.Vector2(d.emissive?.min??4,d.emissive?.max??16)}};
 const mat=new THREE.RawShaderMaterial({glslVersion:THREE.GLSL3,vertexShader:VS,fragmentShader:FS,uniforms:u,side:THREE.DoubleSide,
  transparent:d.blend==='alpha'||d.blend==='additive',depthWrite:!(d.blend==='alpha'||d.blend==='additive'),
  blending:d.blend==='additive'?THREE.AdditiveBlending:THREE.NormalBlending});
 const images=new Set(Object.values(u).map(uniform=>uniform.value).filter(value=>value?.isTexture&&value!==white));
 for(const image of images)retainTexture(image);
 const stored={key,mat,images,refs:1};
 materials.set(key,stored);byMaterial.set(mat,stored);return mat;}

function destroy(entry){
 entry.mat.dispose();
 for(const image of entry.images)releaseTexture(image);
 materials.delete(entry.key);byMaterial.delete(entry.mat);
}
return {material,release(mat){const entry=byMaterial.get(mat);if(entry&&!--entry.refs)destroy(entry);},
 dispose(){for(const entry of materials.values())destroy(entry);white.dispose();}};
}
