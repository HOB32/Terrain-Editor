import * as THREE from 'three';
import {createWorldMaterials} from './world-materials.js';
import {createWorldGround} from './world-ground.js';

export function decode(value,Type){const b=atob(value),bytes=new Uint8Array(b.length);for(let i=0;i<b.length;i++)bytes[i]=b.charCodeAt(i);return new Type(bytes.buffer);}
export function initializeWorldStream({api,scene,ground,getState,getControls,getWorking,selected,weather,onReset}){
 const $=id=>document.getElementById(id),props=new THREE.Group();scene.add(props);
 const placeholder=document.createElement('canvas');placeholder.width=placeholder.height=1;const pixel=placeholder.getContext('2d');pixel.fillStyle='#aaa9a5';pixel.fillRect(0,0,1,1);
 const box=document.createElement('details');box.className='map-world-stream';box.open=true;box.innerHTML=`<summary>World view</summary><label>Surrounding world<select id="mapWorldRadius"><option value="1">Nearby · 768 m</option><option value="2">Wide · 1,280 m</option></select></label><label>Ground detail<select id="mapWorldStep"><option value="2">Detailed · 2 m</option><option value="4">Balanced · 4 m</option><option value="8">Low · 8 m</option></select></label><label><input id="mapWorldObjects" type="checkbox" checked> Show native buildings and props</label><label><input id="mapWorldTrees" type="checkbox" checked> Tree position guides (DevHub style)</label><button id="mapWorldRetry" class="full">Reload world</button><p id="mapWorldStatus" class="small" role="status">Open a map to load the world.</p><details><summary>Loading issues</summary><pre id="mapWorldErrors">None.</pre></details><p class="small">Reads your installed game. Ground and object shading follow DevHub; native SpeedTree geometry, engine lighting, particles and physics are not simulated.</p>`;$('mapObjectPanel').prepend(box);
 let active=false,generation=0,info=null,infoKey='',lastTick=0,groundFactory=null,selectedId=null,infoPromise=null;
 let reads=new AbortController(),load={running:0,ground:0,look:0,textures:0};
 const chunks=new Map(),resources=new Map(),textures=new Map(),textureRefs=new WeakMap(),errors=new Map(),pending=new Set();let jobs=[],textureJobs=[];
 let wantedTiles=new Set(),pumpQueued=false,queueChanged=false,statusTimer=null;
 function read(action,body){return api(action,body,{signal:reads.signal});}
 function status(){if(statusTimer===null)statusTimer=setTimeout(drawStatus,120);}
 function drawStatus(){statusTimer=null;evict();let instances=0,types=new Set(),triangles=0;for(const tile of chunks.values())for(const entry of tile.sets){instances+=entry.rows.length;types.add(entry.actor);triangles+=entry.resource.data.triangles*entry.rows.length;}$('mapWorldStatus').textContent=`${[...chunks.values()].filter(tile=>tile.ground).length} ground chunks · ${instances.toLocaleString()} native objects · ${types.size} actor types · ${triangles.toLocaleString()} triangles`+(load.running||load.look||jobs.length||load.textures||textureJobs.length?' · Loading…':'');$('mapWorldErrors').textContent=errors.size?[...errors.entries()].slice(0,30).map(([key,value])=>key+': '+value).join('\n'):'None.';}
 function error(key,value){errors.set(key,value.message||String(value));status();}
 function texture(url,priority=false){
  if(textures.has(url)){
   textures.get(url).used=performance.now();
   if(priority){const index=textureJobs.findIndex(job=>job.url===url);if(index>0)textureJobs.unshift(...textureJobs.splice(index,1));}
   return textures.get(url).promise;
  }
  const t=new THREE.Texture(placeholder);t.needsUpdate=true;t.flipY=false;t.wrapS=t.wrapT=THREE.RepeatWrapping;
  const item={texture:t,refs:0,pending:true,used:performance.now(),bytes:4};
  textures.set(url,item);textureRefs.set(t,item);
  item.promise=new Promise((resolve,reject)=>{
   const job={url,item,resolve,reject,generation};if(priority)textureJobs.unshift(job);else textureJobs.push(job);
   pumpTextures();
  });
  return item.promise;
 }
 function pumpTextures(){
  const counts=load,signal=reads.signal;
  while(counts.textures<4&&textureJobs.length){
   const job=textureJobs.shift();counts.textures++;
   (async()=>{
    const response=await fetch(job.url,{signal});
    if(!response.ok)throw Error('Native texture unavailable.');
    const image=await createImageBitmap(await response.blob(),{premultiplyAlpha:'none',colorSpaceConversion:'none'});
    if(job.generation!==generation){image.close();throw Error('World changed.');}
    const t=job.item.texture;t.dispose();t.image=image;t.needsUpdate=true;
    job.item.bytes=image.width*image.height*4*4/3;
    job.resolve(t);
   })().catch(e=>{
    job.reject(e);
    if(job.generation===generation&&!signal.aborted)error(job.url.split('name=')[1]||'Texture',e);
   }).finally(()=>{
    counts.textures--;job.item.pending=false;
    if(counts===load){pumpTextures();status();}
   });
  }
 }
 // Shader uniforms need Texture objects immediately; the same object receives
 // the decoded image, so no material needs rebuilding after its image loads.
 function textureObject(url){
  texture(url).catch(()=>{});
  return textures.get(url).texture;
 }
 function retainTexture(texture){const item=textureRefs.get(texture);if(item)item.refs++;}
 function releaseTexture(texture){const item=textureRefs.get(texture);if(item)item.refs--;}
 function disposeTexture(item){item.texture.dispose();item.texture.image?.close?.();textureRefs.delete(item.texture);}
 const nativeMaterials=createWorldMaterials(textureObject,weather,retainTexture,releaseTexture);
 function dropTile(tile){tile.alive=false;tile.ground?.userData.dispose();if(tile.ground)ground.remove(tile.ground);for(const entry of tile.sets){props.remove(entry.mesh);entry.mesh.dispose();entry.resource.refs--; }for(const mesh of tile.trees||[]){props.remove(mesh);mesh.dispose();mesh.geometry.dispose();mesh.material.dispose();}tile.sets=[];}
 function releaseResource(r){r.geometry?.dispose();r.collisionGeometry?.dispose();for(const mat of r.materials||[])nativeMaterials.release(mat);}
 function evict(){
  for(const [key,r]of resources)if(r.refs===0&&!r.promise&&resources.size>64){releaseResource(r);resources.delete(key);}
  const idle=[...textures].filter(([,item])=>!item.refs&&!item.pending);
  let bytes=idle.reduce((size,[,item])=>size+item.bytes,0),count=idle.length;
  if(bytes<=32*1024*1024&&count<=128)return;
  for(const [url,item]of idle.sort((a,b)=>a[1].used-b[1].used)){
   if(bytes<=32*1024*1024&&count<=128)break;
   disposeTexture(item);textures.delete(url);bytes-=item.bytes;count--;
  }
 }
 function reset(){
  generation++;reads.abort();reads=new AbortController();load={running:0,ground:0,look:0,textures:0};
  infoPromise=null;info=null;infoKey='';onReset?.();
  for(const tile of chunks.values())dropTile(tile);
  chunks.clear();wantedTiles.clear();pending.clear();jobs=[];
  for(const r of resources.values())releaseResource(r);
  resources.clear();nativeMaterials.dispose();groundFactory?.dispose();groundFactory=null;
  for(const item of textures.values())disposeTexture(item);
  textures.clear();for(const job of textureJobs)job.reject(Error('World changed.'));textureJobs=[];
  errors.clear();selectedId=null;status();
 }
 function schedule(key,run,isCurrent){
  if(pending.has(key))return;
  pending.add(key);jobs.push({key,run,isCurrent,generation,priority:key.startsWith('tile:')?0:/road|sidewalk|curb/i.test(key)?1:/exterior|building|house|storefront|apartment/i.test(key)?2:3});queueChanged=true;
  if(!pumpQueued){pumpQueued=true;queueMicrotask(()=>{pumpQueued=false;pump();});}
 }
 function prune(){jobs=jobs.filter(job=>{if(job.isCurrent())return true;pending.delete(job.key);return false;});}
 function pump(){
  const counts=load;
  if(!active||getWorking()||counts.running>=3)return;
  if(queueChanged){jobs.sort((a,b)=>a.priority-b.priority);queueChanged=false;}
  while(counts.running<3&&jobs.length){
   // Let the first visible props load while outer terrain chunks are decoding.
   const prop=counts.ground>=2?jobs.findIndex(job=>job.priority>0):-1;
   const [job]=jobs.splice(Math.max(0,prop),1);
   if(!job.isCurrent()){pending.delete(job.key);continue;}
   const groundJob=job.priority===0;counts.running++;if(groundJob)counts.ground++;
   Promise.resolve().then(()=>{if(job.generation===generation)return job.run();}).catch(e=>{if(job.generation===generation&&job.isCurrent()&&!/paused|map changed|world changed/i.test(e.message))error(job.key,e);})
    .finally(()=>{counts.running--;if(groundJob)counts.ground--;if(counts===load){pending.delete(job.key);status();pump();}});
  }
 }
 async function resource(actor,far){
  const key=actor+':'+far;
  if(resources.has(key))return resources.get(key).promise||resources.get(key);
  const r={refs:0,geometry:null,data:null,materials:[],promise:null},g=generation,world=getState().worldGeneration;
  resources.set(key,r);
  r.promise=(async()=>{
   const data=await read('terrain-world-model',{world,actor,far});
   if(g!==generation||world!==getState()?.worldGeneration)throw Error('World changed.');
   if(data.physics?.kind==='native-convex'){
    r.collisionGeometry=new THREE.BufferGeometry();
    r.collisionGeometry.setAttribute('position',new THREE.Float32BufferAttribute(data.physics.positions,3));
    r.collisionGeometry.setIndex(data.physics.indices);r.collisionGeometry.computeVertexNormals();r.collisionGeometry.computeBoundingBox();r.collisionGeometry.computeBoundingSphere();
   }
   const geometry=r.geometry=new THREE.BufferGeometry();
   geometry.setAttribute('position',new THREE.BufferAttribute(decode(data.positions,Float32Array),3));
   geometry.setAttribute('normal',new THREE.BufferAttribute(decode(data.normals,Float32Array),3));
   geometry.setAttribute('uv',new THREE.BufferAttribute(decode(data.uvs,Float32Array),2));
   geometry.setAttribute('uv1',new THREE.BufferAttribute(decode(data.uv1,Float32Array),2));
   geometry.setAttribute('uv2',new THREE.BufferAttribute(decode(data.uv2||data.uvs,Float32Array),2));
   geometry.setAttribute('color',new THREE.BufferAttribute(decode(data.colours,Uint8Array),4,true));
   geometry.setIndex(new THREE.BufferAttribute(decode(data.indices,Uint32Array),1));
   data.parts.forEach((part,i)=>{geometry.addGroup(part.first,part.count,i);r.materials.push(nativeMaterials.material(part,[.6,.6,.58]));});
   r.data=data;r.promise=null;return r;
  })();
  try{return await r.promise;}catch(e){if(resources.get(key)===r){releaseResource(r);resources.delete(key);}throw e;}
 }
 const transformDummy=new THREE.Object3D(),white=new THREE.Color(1,1,1);
 function transform(row,hidden=false){const o=transformDummy;o.position.fromArray(row.position);o.rotation.set(row.rotation[1],row.rotation[0],row.rotation[2],'YXZ');o.scale.fromArray(row.scale);if(hidden)o.scale.set(0,0,0);o.updateMatrix();return o.matrix;}
 function syncSet(entry){entry.mesh.count=entry.rows.length;entry.rows.forEach((row,i)=>entry.mesh.setMatrixAt(i,transform(row,!!selectedId&&(row.id===selectedId||row.assemblyRoot===selectedId))));entry.mesh.instanceMatrix.needsUpdate=true;entry.mesh.computeBoundingSphere();}
 function removeSet(tile,entry){props.remove(entry.mesh);entry.mesh.dispose();entry.resource.refs--;tile.sets=tile.sets.filter(e=>e!==entry);}
 function putRows(entry,rows){
  if(rows.length>entry.mesh.instanceMatrix.count){const mesh=new THREE.InstancedMesh(entry.resource.geometry,entry.resource.materials,Math.ceil(Math.max(rows.length,entry.mesh.instanceMatrix.count*1.5)));props.remove(entry.mesh);entry.mesh.dispose();entry.mesh=mesh;mesh.userData.worldEntry=entry;props.add(mesh);}
  for(let i=0;i<rows.length;i++)entry.mesh.setColorAt(i,white);if(entry.mesh.instanceColor)entry.mesh.instanceColor.needsUpdate=true;entry.rows=rows;syncSet(entry);
 }
 async function actorSet(tile,actor,far){if(!far)tile.nearActors.add(actor);far=!tile.nearActors.has(actor);let r=await resource(actor,far);if(!tile.alive||tile.generation!==generation)return;if(far&&tile.nearActors.has(actor)){far=false;r=await resource(actor,false);if(!tile.alive||tile.generation!==generation)return;}const rows=tile.rows.filter(row=>row.actor===actor),old=tile.sets.find(e=>e.actor===actor);if(!rows.length){if(old)removeSet(tile,old);return;}if(old?.resource===r){putRows(old,rows);return;}const mesh=new THREE.InstancedMesh(r.geometry,r.materials,rows.length);const entry={mesh,actor,rows,far,resource:r};mesh.userData.worldEntry=entry;r.refs++;for(let i=0;i<rows.length;i++)mesh.setColorAt(i,new THREE.Color(1,1,1));syncSet(entry);if(old)removeSet(tile,old);tile.sets.push(entry);props.add(mesh);status();}
 function syncSelection(){const next=selected()?.id;if(selectedId===next)return;selectedId=next;for(const tile of chunks.values())for(const entry of tile.sets)syncSet(entry);}
 function makeTile(x,z){return {x,z,alive:true,generation,terrainRevision:-1,nearActors:new Set(),sets:[],trees:[],rows:[],ground:null};}
 function inView(x,z){
  const target=getControls().target,radius=Number($('mapWorldRadius').value)*256;
  return Math.abs(x-Math.floor(target.x/256)*256)<=radius&&Math.abs(z-Math.floor(target.z/256)*256)<=radius;
 }
 async function drawLook(tasks){
  const failed=new Set(),finishing=[];
  const counts=load;
  let next=0;
  counts.look++;
  status();
  try {
   const failure=(tile,actor,e)=>{if(tile.alive){failed.add(actor);error('Look '+actor,e);}};
   async function load(){
    while(next<tasks.length){
     const {tile,actor}=tasks[next++];
     if(!tile.alive)continue;
     try{
      await actorSet(tile,actor,false);
      const mesh=tile.sets.find(entry=>entry.actor===actor);
      if(mesh){
       const urls=new Set();
       for(const part of mesh.resource.data.parts){
        for(const layer of part.material?.layers?.slice(0,4)||[]){
         if(layer.texture)urls.add(layer.texture);
         if(layer.mask?.texture)urls.add(layer.mask.texture);
        }
        if(part.material?.emissive?.texture)urls.add(part.material.emissive.texture);
        if(part.texture&&!part.material?.layers?.length)urls.add(part.texture);
       }
       finishing.push(Promise.all([...urls].map(url=>texture(url,true)))
        .then(()=>{if(tile.alive)errors.delete('Look '+actor);},e=>failure(tile,actor,e)));
      }
     }
     catch(e){failure(tile,actor,e);}
    }
   }
   await Promise.all(Array.from({length:Math.min(3,tasks.length)},load));
   await Promise.all(finishing);
   return [...failed];
  }finally{counts.look--;if(counts===load)status();}
 }
 function applyPatch(patch,{look=false}={}){
  if(!patch||patch.world!==getState()?.worldGeneration)return;
  if(info&&patch.world!==info.world)reset();
  syncSelection();
  const terrainRevision=patch.terrainRevision??getState().terrainRevision??0,b=patch.terrainBounds;
  const upserts=patch.upserts||[],shown=$('mapWorldObjects').checked,lookTasks=[];
  if(look&&shown)for(const row of upserts){
   if(row.category==='helpers')continue;
   const x=Math.floor(row.position[0]/256)*256,z=Math.floor(row.position[2]/256)*256,key=x+','+z;
   if(inView(x,z)&&!chunks.has(key))chunks.set(key,makeTile(x,z));
  }
  for(const tile of chunks.values()){
   if(b&&tile.x<=b[2]&&tile.x+256>=b[0]&&tile.z<=b[3]&&tile.z+256>=b[1])tile.terrainRevision=-1;else if(tile.ground)tile.terrainRevision=terrainRevision;
   const changed=new Set();
   for(const id of [...(patch.removed||[]),...upserts.map(r=>r.id)]){
    const old=tile.rows.find(r=>r.id===id);
    if(old){changed.add(old.actor);tile.rows=tile.rows.filter(r=>r.id!==id);}
   }
   for(const row of upserts){if(row.category==='helpers')continue;const [x,,z]=row.position;if(x>=tile.x&&x<tile.x+256&&z>=tile.z&&z<tile.z+256){tile.rows.push(row);changed.add(row.actor);}}
   if(shown)for(const actor of changed){
    const entry=tile.sets.find(e=>e.actor===actor),rows=tile.rows.filter(r=>r.actor===actor);
    if(entry){if(rows.length)putRows(entry,rows);else removeSet(tile,entry);}
    if(rows.length&&look&&inView(tile.x,tile.z))lookTasks.push({tile,actor});
    else if(rows.length&&!entry)schedule('patch:'+tile.x+','+tile.z+':'+actor,()=>actorSet(tile,actor,false),()=>tile.alive);
   }
  }
  status();
  if(lookTasks.length)return drawLook(lookTasks);
 }
 async function loadTile(x,z){const key=x+','+z,g=generation,revision=getState().revision,world=info.world;const data=await read('terrain-world-chunk',{world,revision,x,z,step:Number($('mapWorldStep').value)});if(g!==generation||!wantedTiles.has(key)||getState()?.worldGeneration!==world||getState().revision!==revision||info?.world!==data.world)return;
  const old=chunks.get(key),tile=old&&!old.ground?old:makeTile(x,z);
  if(old&&old!==tile)dropTile(old);
  tile.terrainRevision=data.terrainRevision??getState().terrainRevision??0;
  tile.rows=data.objects;
  for(const entry of [...tile.sets]){
   const rows=tile.rows.filter(row=>row.actor===entry.actor);
   if(rows.length)putRows(entry,rows);else removeSet(tile,entry);
  }
  tile.ground=groundFactory.make(data,decode);
  chunks.set(key,tile);ground.add(tile.ground);if($('mapWorldTrees').checked)addTrees(tile,data.trees||[]);
  if(!$('mapWorldObjects').checked)return;
  const distances=new Map(),target=getControls().target;
  for(const {actor,position:[px,,pz]}of data.objects){const distance=Math.hypot(px-target.x,pz-target.z);distances.set(actor,Math.min(distance,distances.get(actor)??Infinity));}
  const rendered=new Set(tile.sets.map(entry=>entry.actor));
  for(const [actor,distance]of [...distances].sort((a,b)=>a[1]-b[1]))if(!rendered.has(actor))schedule('actor:'+key+':'+actor,()=>actorSet(tile,actor,!/road|sidewalk|curb/i.test(actor)&&distance>110),()=>tile.alive);
  status();
 }
 function addTrees(tile,rows){for(const kind of ['pine','broadleaf']){const instances=rows.filter(r=>r[4]===kind);if(!instances.length)continue;const geometry=kind==='pine'?new THREE.ConeGeometry(1,1,7):new THREE.IcosahedronGeometry(1,1),material=new THREE.MeshStandardMaterial({color:kind==='pine'?0x365539:0x607441,roughness:1});geometry.translate(0,kind==='pine'?.5:1,0);const mesh=new THREE.InstancedMesh(geometry,material,instances.length),dummy=new THREE.Object3D();instances.forEach((row,i)=>{const height=(kind==='pine'?64:36)*row[3],radius=(kind==='pine'?12:18)*row[3];dummy.position.set(row[0],row[1],row[2]);dummy.scale.set(radius,height/(kind==='pine'?1:2),radius);dummy.updateMatrix();mesh.setMatrixAt(i,dummy.matrix);});mesh.computeBoundingSphere();tile.trees.push(mesh);props.add(mesh);}}
 function connect(){
  const state=getState();
  if(!state||getWorking())return;
  const key=state.worldGeneration||(state.zone+':'+state.sourceSha256);
  if(infoKey===key&&info)return;
  if(infoPromise)return infoPromise;
  const g=generation;
  const request=read('terrain-world-info').then(value=>{
   if(g!==generation||value.world!==getState()?.worldGeneration)return;
   info=value;infoKey=key;groundFactory=createWorldGround(value.palette,texture,weather);
  }).catch(e=>{if(g===generation)error('World',e);}).finally(()=>{if(infoPromise===request)infoPromise=null;});
  infoPromise=request;
  return infoPromise;
 }
 function tick(force=false){const now=performance.now();if(!active||(!force&&now-lastTick<400)||!getState()||getWorking())return;lastTick=now;const key=getState().worldGeneration;if(infoKey&&infoKey!==key)reset();if(!info){connect();return;}const target=getControls().target;const radius=Number($('mapWorldRadius').value),cx=Math.floor(target.x/256)*256,cz=Math.floor(target.z/256)*256,grid=info.grid,minX=grid.startX*64,minZ=grid.startZ*64,maxX=(grid.startX+grid.width)*64,maxZ=(grid.startZ+grid.height)*64;
  const wanted=[];for(let dx=-radius;dx<=radius;dx++)for(let dz=-radius;dz<=radius;dz++){const x=cx+dx*256,z=cz+dz*256;if(x>=minX&&z>=minZ&&x<maxX&&z<maxZ)wanted.push({x,z,d:Math.hypot(x+128-target.x,z+128-target.z)});}wanted.sort((a,b)=>a.d-b.d);
  wantedTiles=new Set(wanted.map(p=>p.x+','+p.z));
  // Keep the neighbouring edge warm when the camera crosses a chunk boundary.
  for(const [id,tile]of chunks)if(Math.max(Math.abs(tile.x+128-target.x),Math.abs(tile.z+128-target.z))>(radius+1)*256){dropTile(tile);chunks.delete(id);}
  prune();
  for(const p of wanted){const id=p.x+','+p.z,tile=chunks.get(id);if(!tile||tile.terrainRevision!==(getState().terrainRevision??0))schedule('tile:'+id,()=>loadTile(p.x,p.z),()=>wantedTiles.has(id));}
  syncSelection();
  // Upgrade coarse native meshes only when their placements become close.
  for(const tile of chunks.values())for(const entry of tile.sets)if(entry.far&&entry.rows.some(r=>Math.hypot(r.position[0]-target.x,r.position[2]-target.z)<90))schedule('near:'+tile.x+','+tile.z+':'+entry.actor,()=>actorSet(tile,entry.actor,false),()=>tile.alive);status();pump();
 }
 for(const id of ['mapWorldRadius','mapWorldStep','mapWorldObjects','mapWorldTrees'])$(id).onchange=()=>{reset();connect();};$('mapWorldRetry').onclick=()=>{reset();connect();};
 const timer=setInterval(()=>tick(),400);window.addEventListener('pagehide',event=>{if(!event.persisted){clearInterval(timer);reset();}});
 function supportHit(ray,{groundOnly=false,ignoreId=selected()?.id}={}){
  const hits=ray.intersectObject(ground,true);
  if(!groundOnly)hits.push(...ray.intersectObject(props,true));
  hits.sort((a,b)=>a.distance-b.distance);
  for(const hit of hits){
   const entry=hit.object.userData.worldEntry,row=entry?.rows[hit.instanceId];
   if(!entry&&hit.object.parent!==ground||row&&ignoreId&&(row.id===ignoreId||row.assemblyRoot===ignoreId))continue;
   const matrix=new THREE.Matrix4();
   if(entry){hit.object.getMatrixAt(hit.instanceId,matrix);matrix.premultiply(hit.object.matrixWorld);}else matrix.copy(hit.object.matrixWorld);
   const normal=hit.face.normal.clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(matrix));
   if(normal.y<0)normal.negate();
   if(!groundOnly&&normal.y<.5&&row)continue;
   return {point:hit.point,normal,support:row?{id:row.id,far:entry.far,face:hit.faceIndex,anchor:[hit.point.x,hit.point.z]}:null};
  }
  return null;
 }
 async function preview(actor,{isolated=false,waitForTextures=false}={}){
  const g=generation;
  if(!info)await connect();
  if(!info||g!==generation)throw Error('World is still loading.');
  const resourceData=await resource(actor,false);
  if(waitForTextures){
   const names=new Set();
   for(const part of resourceData.data.parts){
    if(part.texture)names.add(part.texture);
    for(const layer of part.material?.layers||[]){if(layer.texture)names.add(layer.texture);if(layer.mask?.texture)names.add(layer.mask.texture);}
    if(part.material?.emissive?.texture)names.add(part.material.emissive.texture);
    if(part.material?.normal?.texture)names.add(part.material.normal.texture);
   }
   resourceData.refs++;
   try{await Promise.all([...names].map(name=>texture(name,true)));}
   finally{resourceData.refs--;}
  }
  if(g!==generation)throw Error('World changed.');
  const lighting=isolated?createWorldMaterials(textureObject,undefined,retainTexture,releaseTexture):null;
  const materials=lighting?resourceData.data.parts.map(part=>lighting.material(part,[.6,.6,.58])):resourceData.materials;
  const mesh=new THREE.InstancedMesh(resourceData.geometry,materials,1);
  mesh.setMatrixAt(0,new THREE.Matrix4());
  mesh.setColorAt(0,new THREE.Color(1,1,1));
  mesh.computeBoundingSphere();resourceData.refs++;
  mesh.userData.release=()=>{delete mesh.userData.release;resourceData.refs--;mesh.dispose();lighting?.dispose();};
  return mesh;
 }
 const heightRay=new THREE.Raycaster(undefined,new THREE.Vector3(0,-1,0));
 function heightAt(x,z){
  const mesh=chunks.get(Math.floor(x/256)*256+','+Math.floor(z/256)*256)?.ground;
  if(!mesh)return;
  heightRay.ray.origin.set(x,100000,z);return heightRay.intersectObject(mesh,false)[0]?.point.y;
 }
 return {applyPatch,selectionChanged:syncSelection,supportHit,heightAt,groundAt(x,z){return new THREE.Raycaster(new THREE.Vector3(x,100000,z),new THREE.Vector3(0,-1,0)).intersectObject(ground,true)[0]?.point;},supportAt(x,z,ceiling){return supportHit(new THREE.Raycaster(new THREE.Vector3(x,ceiling,z),new THREE.Vector3(0,-1,0)));},preview,setActive(value){if(active===value)return;active=value;if(active)tick(true);},refresh(){tick(true);},pick(ray){const hits=ray.intersectObject(props,true);const hit=hits.find(h=>h.object.userData.worldEntry&&Number.isInteger(h.instanceId));if(hit)return hit.object.userData.worldEntry.rows[hit.instanceId];},get state(){return {chunks:[...chunks.values()].filter(t=>t.ground).length,instances:[...chunks.values()].reduce((n,t)=>n+t.sets.reduce((m,e)=>m+e.rows.length,0),0),errors:[...errors],pending:pending.size,textureLoading:load.textures+textureJobs.length,generation,terrainMeshes:[...chunks.values()].filter(t=>t.ground).map(t=>t.ground.uuid) };},reset};
}
