import * as THREE from 'three';

// DevHub's metre-grid ecosystem blending, using the installed zone's texture
// names/repeat rates. The array stays allocated while individual tiles stream.
export function createWorldGround(palette,texture,weather){
 const width=256,layers=Math.max(1,Math.min(256,1+Math.max(...palette.map(p=>p.id)))),$data=new Uint8Array(width*width*4*layers),repeat=new Float32Array(256);repeat.fill(16);
 for(const p of palette){if(p.id>=layers)continue;repeat[p.id]=p.repeat;const c=p.colour.map(v=>Math.round(v*255)),start=p.id*width*width*4;$data.set([...c,255],start);for(let length=4;length<width*width*4;length*=2)$data.copyWithin(start+length,start,start+length);}
 const atlas=new THREE.DataArrayTexture($data,width,width,layers);atlas.wrapS=atlas.wrapT=THREE.RepeatWrapping;atlas.generateMipmaps=true;atlas.minFilter=THREE.LinearMipmapLinearFilter;atlas.magFilter=THREE.LinearFilter;atlas.anisotropy=4;atlas.needsUpdate=true;
 const canvas=document.createElement('canvas');canvas.width=canvas.height=width;
 const ctx=canvas.getContext('2d',{willReadFrequently:true});
 let alive=true,uploaded=false;
 atlas.onUpdate=()=>{uploaded=true;};
 for(const p of palette){
  if(!p.texture||p.id>=layers)continue;
  texture(p.texture).then(image=>{
   if(!alive)return;
   ctx.clearRect(0,0,width,width);ctx.drawImage(image.image,0,0,width,width);
   $data.set(ctx.getImageData(0,0,width,width).data,p.id*width*width*4);
   if(uploaded)atlas.addLayerUpdate(p.id);
   atlas.needsUpdate=true;
  }).catch(()=>{});
 }
 const vertexShader=`precision highp float;uniform mat4 modelViewMatrix,projectionMatrix;in vec3 position;in vec3 normal;out vec3 vP,vN;void main(){vP=position;vN=normal;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`;
 const fragmentShader=`precision highp float;precision highp sampler2DArray;
 in vec3 vP,vN;uniform sampler2D uGrid;uniform sampler2DArray uAtlas;uniform vec2 uOrigin;uniform int uSide,uLayers;uniform float uRepeat[256];
 uniform vec3 cameraPosition,uFogCol,uLightTint;uniform float uFog,uSnow,uEditorLight;out vec4 o;
 void corner(ivec2 p,float w,inout vec3 sum,inout float total){int id=int(texelFetch(uGrid,clamp(p,ivec2(0),ivec2(uSide-1)),0).r*255.+.5);if(id>=uLayers||w<=0.)return;sum+=texture(uAtlas,vec3(vP.xz*uRepeat[id]/64.,float(id))).rgb*w;total+=w;}
 void main(){vec2 at=vP.xz-uOrigin,f=fract(at);ivec2 b=ivec2(floor(at));vec3 sum=vec3(0.);float total=0.;corner(b,(1.-f.x)*(1.-f.y),sum,total);corner(b+ivec2(1,0),f.x*(1.-f.y),sum,total);corner(b+ivec2(0,1),(1.-f.x)*f.y,sum,total);corner(b+ivec2(1,1),f.x*f.y,sum,total);
 vec3 n=normalize(vN),col=total>.001?sum/total:vec3(.38,.43,.33);
 col=mix(col,vec3(.9,.93,.98)*(.8+.4*dot(col,vec3(.3,.59,.11))),uSnow*smoothstep(.45,.8,n.y));
 float d=max(dot(n,normalize(vec3(.45,.8,.35))),0.);col*=((.68+.42*d)*uLightTint);
 float fog=1.-exp(-length(vP-cameraPosition)*uFog);o=vec4(mix(col,uFogCol,(1.-uEditorLight)*clamp(fog,0.,.9)),1.);}`;
 return {make(data,decode){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(decode(data.positions,Float32Array),3));g.setIndex(new THREE.BufferAttribute(decode(data.indices,Uint32Array),1));g.computeVertexNormals();const grid=new THREE.DataTexture(decode(data.grid.data,Uint8Array),data.grid.side,data.grid.side,THREE.RedFormat);grid.needsUpdate=true;grid.magFilter=grid.minFilter=THREE.NearestFilter;const m=new THREE.RawShaderMaterial({glslVersion:THREE.GLSL3,vertexShader,fragmentShader,side:THREE.DoubleSide,uniforms:{...weather,uGrid:{value:grid},uAtlas:{value:atlas},uOrigin:{value:new THREE.Vector2(data.grid.x,data.grid.z)},uSide:{value:data.grid.side},uLayers:{value:layers},uRepeat:{value:repeat}}});const mesh=new THREE.Mesh(g,m);mesh.userData.dispose=()=>{g.dispose();m.dispose();grid.dispose();};return mesh;},dispose(){alive=false;atlas.dispose();}};
}
