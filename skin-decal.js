/* Project PNG pixels onto visible model triangles, then bake into native UVs. */
'use strict';
function decalCore(){
 const decode=(s,T)=>{const b=Uint8Array.from(atob(s),c=>c.charCodeAt(0));return new T(b.buffer);};
 const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
 const sub=(a,b)=>a.map((v,i)=>v-b[i]);
 const dot=(a,b)=>a.reduce((v,x,i)=>v+x*b[i],0);
 function bary(x,y,a,b,c){const den=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);if(Math.abs(den)<1e-12)return null;const u=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/den,v=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/den;return u>=-1e-6&&v>=-1e-6&&u+v<=1.000001?[u,v,1-u-v]:null;}
 function scan(points,w,h,fn){const x0=Math.max(0,Math.floor(Math.min(...points.map(p=>p[0])))),x1=Math.min(w-1,Math.ceil(Math.max(...points.map(p=>p[0])))),y0=Math.max(0,Math.floor(Math.min(...points.map(p=>p[1])))),y1=Math.min(h-1,Math.ceil(Math.max(...points.map(p=>p[1]))));for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){const b=bary(x+.5,y+.5,...points);if(b)fn(x,y,b);}}
 function scene(model,camera){
  const w=Math.min(1024,Math.max(128,Math.round(camera.width))),h=Math.max(64,Math.round(w*camera.height/camera.width)),depth=new Float32Array(w*h).fill(Infinity),owner=new Int32Array(w*h).fill(-1),triangles=[],m=camera.matrix;
  for(const [mi,mesh]of model.meshes.entries()){
   if(camera.visibleMeshes&&!camera.visibleMeshes.includes(mi))continue;
   const pos=decode(mesh.positions,Float32Array),uv=mesh.uvs?decode(mesh.uvs,Float32Array):null,ix=decode(mesh.indices,Uint32Array);
   for(let i=0;i<ix.length;i+=3){const vertices=[];for(let k=0;k<3;k++){const j=ix[i+k],p=Array.from(pos.subarray(j*3,j*3+3)),clip=[0,1,2,3].map(r=>m[r]*p[0]+m[4+r]*p[1]+m[8+r]*p[2]+m[12+r]);vertices.push({p,clip,uv:uv?[uv[j*2],uv[j*2+1]]:null});}
    if(vertices.some(v=>v.clip[3]<=0))continue;
    const points=vertices.map(v=>[(v.clip[0]/v.clip[3]+1)*.5*w,(1-v.clip[1]/v.clip[3])*.5*h,v.clip[2]/v.clip[3]]),normal=cross(sub(vertices[1].p,vertices[0].p),sub(vertices[2].p,vertices[0].p)),len=Math.hypot(...normal);if(len<1e-10)continue;
    const t={mi,vertices,points,normal:normal.map(v=>v/len)},id=triangles.length;triangles.push(t);
    scan(points,w,h,(x,y,b)=>{const z=dot(b,points.map(p=>p[2])),at=y*w+x;if(z>=-1&&z<=1&&z<depth[at]){depth[at]=z;owner[at]=id;}});
   }
  }
  return {w,h,depth,owner,triangles,camera};
 }
 function hit(s,x,y){const px=x*s.w,py=y*s.h;let best=null,z=Infinity;for(const t of s.triangles){const b=bary(px,py,...t.points);if(!b)continue;const d=dot(b,t.points.map(p=>p[2]));if(d<z&&d>=-1&&d<=1){let p=b.map((v,i)=>v/t.vertices[i].clip[3]),sum=p.reduce((a,b)=>a+b,0);p=p.map(v=>v/sum);z=d;best={mesh:t.mi,normal:t.normal,point:[0,1,2].map(k=>dot(p,t.vertices.map(v=>v.p[k]))),uv:t.vertices[0].uv?[0,1].map(k=>dot(p,t.vertices.map(v=>v.uv[k]))):null};}}return best;}
 function bake(s,d,source,w,h){
  const out=new Uint8ClampedArray(w*h*4),angle=d.angle*Math.PI/180,cos=Math.cos(angle),sin=Math.sin(angle),sw=d.size,sh=sw*source.height/source.width*s.camera.width/s.camera.height,tint=[1,3,5].map(i=>parseInt(d.tint.slice(i,i+2),16)/255);
  let coverage=0;
  for(const t of s.triangles){if(t.mi!==d.mesh||!t.vertices[0].uv)continue;if(d.protect&&Math.abs(dot(t.normal,d.anchor.normal))<.75)continue;
   const uv=t.vertices.map(v=>[v.uv[0]*w,v.uv[1]*h]);
   scan(uv,w,h,(x,y,b)=>{
    if(d.protect){const pos=[0,1,2].map(k=>dot(b,t.vertices.map(v=>v.p[k])));if(Math.abs(dot(sub(pos,d.anchor.point),d.anchor.normal))>s.camera.radius*(d.depth||.035))return;}
    const clip=[0,1,2,3].map(k=>dot(b,t.vertices.map(v=>v.clip[k]))),sx=(clip[0]/clip[3]+1)*.5,sy=(1-clip[1]/clip[3])*.5,z=clip[2]/clip[3];if(sx<0||sx>=1||sy<0||sy>=1)return;
    const at=Math.floor(sy*s.h)*s.w+Math.floor(sx*s.w);if(z>s.depth[at]+.0002)return;
    // Rotate in screen pixels, not stretched viewport coordinates.
    const dx=(sx-d.x)*s.camera.width,dy=(sy-d.y)*s.camera.height,u=(dx*cos+dy*sin)/(sw*s.camera.width)+.5,v=(-dx*sin+dy*cos)/(sh*s.camera.height)+.5;
    if(u<0||u>1||v<0||v>1)return;
    const fx=u*(source.width-1),fy=v*(source.height-1),x0=Math.floor(fx),y0=Math.floor(fy),x1=Math.min(source.width-1,x0+1),y1=Math.min(source.height-1,y0+1),tx=fx-x0,ty=fy-y0,weights=[(1-tx)*(1-ty),tx*(1-ty),(1-tx)*ty,tx*ty],offsets=[y0*source.width+x0,y0*source.width+x1,y1*source.width+x0,y1*source.width+x1].map(i=>i*4);
    const alpha=weights.reduce((a,b,i)=>a+b*source.data[offsets[i]+3],0);if(alpha<.5)return;const o=(y*w+x)*4;
    for(let k=0;k<3;k++)out[o+k]=Math.round(tint[k]*weights.reduce((a,b,i)=>a+b*source.data[offsets[i]+k]*source.data[offsets[i]+3],0)/alpha);out[o+3]=Math.round(alpha);coverage++;
   });
  }
  return {pixels:out,coverage};
 }
 return {scene,hit,bake};
}
if(typeof module!=='undefined')module.exports=decalCore;
if(typeof window!=='undefined'){
 window.DecalProjection=(()=>{
  const body='const core=('+decalCore.toString()+')();self.onmessage=e=>{try{const a=e.data,s=core.scene(a.model,a.camera);const result=a.source?core.bake(s,a.placement,a.source,a.width,a.height):core.hit(s,a.x,a.y);self.postMessage({result});}catch(e){self.postMessage({error:e.message});}}';
  const url=URL.createObjectURL(new Blob([body],{type:'text/javascript'}));
  return args=>new Promise((resolve,reject)=>{const worker=new Worker(url);worker.onmessage=e=>{worker.terminate();e.data.error?reject(Error(e.data.error)):resolve(e.data.result);};worker.onerror=e=>{worker.terminate();reject(Error(e.message));};worker.postMessage(args);});
 })();
}
