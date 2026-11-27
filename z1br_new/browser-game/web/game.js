import * as THREE from 'three';
import {initializeWorldStream} from '/world-stream.js';
import {createWorldWeatherUniforms} from '/world-weather-preview.js';
import {createPlayer,stepPlayer} from './player.mjs';
const $=id=>document.getElementById(id),canvas=$('view'),panel=$('panel');
const renderer=new THREE.WebGLRenderer({canvas,antialias:true,powerPreference:'high-performance'});
renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));renderer.setSize(innerWidth,innerHeight);
renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.1;
const scene=new THREE.Scene();scene.background=new THREE.Color('#91acbd');scene.fog=new THREE.Fog('#91acbd',420,950);
const camera=new THREE.PerspectiveCamera(75,innerWidth/innerHeight,.08,1600);camera.rotation.order='YXZ';
scene.add(new THREE.HemisphereLight(0xd7eaff,0x67604c,2));const sun=new THREE.DirectionalLight(0xffe5c0,2.2);sun.position.set(100,200,60);scene.add(sun);
const native=new THREE.Group(),ground=new THREE.Group();scene.add(native);native.add(ground);
const controls={target:new THREE.Vector3()},weather=createWorldWeatherUniforms();weather.uFogCol.value.copy(scene.background);weather.uFog.value=.0005;
let state=null,player=null,yaw=0,pitch=0,spawns=[],ammo=30,score=0,reloading=false,shootAt=0,noticeTimer,collisionMeshes=[],lastCollider=new THREE.Vector3(Infinity,Infinity,Infinity),lastCount=-1;
let jumpUntil=0;
const previousFeet=new THREE.Vector3(),renderFeet=new THREE.Vector3();let eyeHeight=1.65,lastCollisionAt=0,lastGroundCount=-1;
const keys=new Set(),ray=new THREE.Raycaster(),down=new THREE.Vector3(0,-1,0),targets=new THREE.Group();scene.add(targets);
const collisionMaterial=new THREE.MeshBasicMaterial({side:THREE.DoubleSide});
async function api(action,body={},options={}){const response=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Browser-Token':document.querySelector('meta[name=browser-token]').content},body:JSON.stringify({action,body}),signal:options.signal});const result=await response.json();if(!response.ok)throw Error(result.error);return result;}
const world=initializeWorldStream({api,scene:native,ground,getState:()=>state,getControls:()=>controls,getWorking:()=>false,selected:()=>null,weather});
$('mapWorldTrees').checked=false;$('mapWorldStep').value='4';
const districtOption=document.createElement('option');districtOption.value='0';districtOption.textContent='Current district · 256 m';$('mapWorldRadius').prepend(districtOption);$('mapWorldRadius').value='0';
function notify(message){$('notice').textContent=message;clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>$('notice').textContent='',3500);}
function pause(){keys.clear();window.dispatchEvent(new Event('browser-pause'));if(document.pointerLockElement===canvas)document.exitPointerLock();}
$('menu').onclick=pause;
$('fov').oninput=()=>{camera.fov=Number($('fov').value);camera.updateProjectionMatrix();};
$('resolution').onchange=()=>renderer.setPixelRatio(Math.min(devicePixelRatio,Number($('resolution').value)));

$('play').onclick=async()=>{if(!player||player.health<=0)respawn();try{await canvas.requestPointerLock();}catch(e){notify('Click the game view to enable mouse look.');}};
document.addEventListener('pointerlockchange',()=>{keys.clear();});
document.addEventListener('pointerlockerror',()=>notify('Mouse capture was refused. Click Play again.'));
document.addEventListener('mousemove',event=>{if(document.pointerLockElement!==canvas)return;yaw-=event.movementX*.002*Number($('sensitivity').value);pitch=THREE.MathUtils.clamp(pitch-event.movementY*.002*Number($('sensitivity').value),-1.45,1.45);});
document.addEventListener('keydown',event=>{if(document.pointerLockElement!==canvas)return;if(event.code==='Escape'){pause();return;}keys.add(event.code);if(event.code==='Space')jumpUntil=performance.now()+180;if(['Space','KeyW','KeyA','KeyS','KeyD','KeyC'].includes(event.code))event.preventDefault();if(event.code==='KeyR')reload();});
document.addEventListener('keyup',event=>keys.delete(event.code));window.addEventListener('blur',pause);
function rebuildCollision(){
 if(!player)return;const position=new THREE.Vector3(player.x,player.y,player.z);
 const now=performance.now(),travel=position.distanceTo(lastCollider),streamState=world.state;
 if(travel<3&&lastGroundCount===streamState.chunks&&(lastCount===streamState.instances||now-lastCollisionAt<250))return;
 lastCollisionAt=now;
 lastCollider.copy(position);lastCount=streamState.instances;lastGroundCount=streamState.chunks;collisionMeshes=[];native.updateMatrixWorld(true);
 native.traverse(object=>{
  if(!object.isMesh)return;
  if(object.isInstancedMesh&&object.userData.worldEntry){
   const geometry=object.userData.worldEntry.resource.collisionGeometry||object.geometry;
   if(!geometry.boundingSphere)geometry.computeBoundingSphere();
   const radius=geometry.boundingSphere.radius+geometry.boundingSphere.center.length()+20;
   const matrix=new THREE.Matrix4();for(let i=0;i<object.count;i++){
    const row=object.userData.worldEntry.rows[i];
    const scale=Array.isArray(row?.scale)?Math.max(...row.scale):Number(row?.scale)||1;
    if(row&&Math.hypot(row.position[0]-player.x,row.position[2]-player.z)>radius*scale)continue;
    object.getMatrixAt(i,matrix);matrix.premultiply(object.matrixWorld);
    const box=geometry.boundingBox||(geometry.computeBoundingBox(),geometry.boundingBox);
    if(box.clone().applyMatrix4(matrix).distanceToPoint(position)>18)continue;
    const proxy=new THREE.Mesh(geometry,collisionMaterial);proxy.matrixAutoUpdate=false;proxy.matrixWorld.copy(matrix);collisionMeshes.push(proxy);
   }
  }else if(!object.isInstancedMesh){
   if(!object.geometry.boundingBox)object.geometry.computeBoundingBox();
   if(object.geometry.boundingBox.clone().applyMatrix4(object.matrixWorld).distanceToPoint(position)<=20)collisionMeshes.push(object);
  }
 });
}
function hit(origin,direction,distance){ray.set(origin,direction);ray.near=0;ray.far=distance;return ray.intersectObjects(collisionMeshes,false)[0];}
const collision={
 ceiling(x,z,from,distance){
  let height=Infinity;
  for(const [dx,dz]of [[0,0],[.25,0],[-.25,0],[0,.25],[0,-.25]]){
   const h=hit(new THREE.Vector3(x+dx,from,z+dz),new THREE.Vector3(0,1,0),distance);
   if(h)height=Math.min(height,h.point.y);
  }
  return height<Infinity?height:undefined;
 },
 floor(x,z,ceiling,distance){
  ray.set(new THREE.Vector3(x,ceiling,z),down);ray.near=0;ray.far=distance;
  for(const h of ray.intersectObjects(collisionMeshes,false)){
   const n=h.face.normal.clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(h.object.matrixWorld));
   if(n.y>.55)return h.point.y;
  }
 },
 blocked(p,x,z,height){
  if(!Number.isFinite(world.heightAt(x,z)))return true;
  const direction=new THREE.Vector3(x-p.x,0,z-p.z),distance=direction.length();if(distance<1e-7)return false;direction.normalize();
  const side=new THREE.Vector3(-direction.z,0,direction.x);
  for(const y of [.36,height*.55,height-.08])for(const offset of [-.28,0,.28]){
   const origin=new THREE.Vector3(p.x,p.y+y,p.z).addScaledVector(side,offset);
   if(hit(origin,direction,distance+.35))return true;
  }
  return false;
 }
};
function respawn(){
 const p=spawns[Number($('location').value)||0]?.position;if(!p)return;
 const height=world.heightAt(p[0],p[2]);if(!Number.isFinite(height)){notify('Ground is still streaming. Please wait.');return;}
 player=createPlayer([p[0],height+.08,p[2]]);previousFeet.set(player.x,player.y,player.z);renderFeet.copy(previousFeet);ammo=30;reloading=false;yaw=Number($('location').value)===0?Math.PI/2:0;pitch=0;lastCollider.set(Infinity,Infinity,Infinity);rebuildCollision();resetTargets();$('mapWorldRadius').value='1';world.refresh();notify('Spawned. Neighbouring districts are loading ahead.');
}
function selectLocation(){const p=spawns[Number($('location').value)||0].position;pause();player=null;$('mapWorldRadius').value='0';camera.position.set(p[0],p[1]+8,p[2]);controls.target.copy(camera.position);world.refresh();$('play').disabled=true;$('play').textContent='Loading spawn…';window.dispatchEvent(new Event('browser-loading'));}
$('location').onchange=selectLocation;$('respawn').onclick=respawn;
function resetTargets(){
 for(const object of [...targets.children]){targets.remove(object);object.geometry.dispose();object.material.dispose();}
 if(!player)return;
 for(let i=0;i<5;i++){
  const distance=12+Math.abs(i-2)*2,side=(i-2)*3;
  const x=player.x-Math.sin(yaw)*distance+Math.cos(yaw)*side,z=player.z-Math.cos(yaw)*distance-Math.sin(yaw)*side,base=world.heightAt(x,z);if(!Number.isFinite(base))continue;
  const target=new THREE.Mesh(new THREE.CylinderGeometry(.42,.42,1.6,8),new THREE.MeshStandardMaterial({color:0xc95538,roughness:.7}));
  target.position.set(x,base+.8,z);target.userData.hp=100;targets.add(target);
 }
 targets.updateMatrixWorld(true);score=0;
}
$('targets').onclick=()=>{resetTargets();notify('Five stationary test targets placed near spawn.');};
let audio;
function shotSound(){if(!$('sound').checked)return;try{audio??=new AudioContext();audio.resume();const o=audio.createOscillator(),g=audio.createGain();o.type='sawtooth';o.frequency.setValueAtTime(160,audio.currentTime);o.frequency.exponentialRampToValueAtTime(45,audio.currentTime+.09);g.gain.setValueAtTime(.055,audio.currentTime);g.gain.exponentialRampToValueAtTime(.001,audio.currentTime+.1);o.connect(g);g.connect(audio.destination);o.start();o.stop(audio.currentTime+.11);}catch{}}
function reload(){if(reloading||ammo===30)return;reloading=true;notify('Reloading…');setTimeout(()=>{ammo=30;reloading=false;},1200);}
function shoot(){
 if(!player||player.health<=0||reloading||performance.now()<shootAt)return;if(!ammo){reload();return;}ammo--;shootAt=performance.now()+140;shotSound();
 const direction=new THREE.Vector3();camera.getWorldDirection(direction);ray.set(camera.position,direction);ray.near=0;ray.far=150;
 const target=ray.intersectObjects(targets.children,false)[0],wall=hit(camera.position,direction,150);
 if(target&&(!wall||target.distance<wall.distance)){
  target.object.userData.hp-=34;$('hitmarker').textContent='×';setTimeout(()=>$('hitmarker').textContent='',120);
  if(target.object.userData.hp<=0){targets.remove(target.object);target.object.geometry.dispose();target.object.material.dispose();score++;}
 }
}
canvas.addEventListener('mousedown',e=>{if(document.pointerLockElement===canvas&&e.button===0)shoot();});
// A deliberately simple training weapon, not represented as a native H1Z1 gun.
const gun=new THREE.Group();const body=new THREE.Mesh(new THREE.BoxGeometry(.12,.13,.42),new THREE.MeshStandardMaterial({color:0x333b43,metalness:.5,roughness:.5}));gun.add(body);gun.position.set(.25,-.23,-.46);camera.add(gun);scene.add(camera);
addEventListener('resize',()=>{renderer.setSize(innerWidth,innerHeight);camera.aspect=innerWidth/innerHeight;camera.updateProjectionMatrix();});
let previous=performance.now(),accumulator=0,frames=0,lastMetrics=previous;
function frame(now){requestAnimationFrame(frame);const dt=Math.min(.1,(now-previous)/1000);previous=now;
 if(state&&!player){const p=spawns[Number($('location').value)||0].position;if(Number.isFinite(world.heightAt(p[0],p[2]))&&world.state.instances>0&&world.state.pending===0){respawn();$('play').disabled=false;$('play').textContent='Enter game';window.dispatchEvent(new Event('browser-ready'));}}
 if(player){
  rebuildCollision();const active=document.pointerLockElement===canvas&&player.health>0;
  if(active){accumulator=Math.min(accumulator+dt,.1);while(accumulator>=1/60){
   previousFeet.set(player.x,player.y,player.z);
   const f=Number(keys.has('KeyW'))-Number(keys.has('KeyS')),r=Number(keys.has('KeyD'))-Number(keys.has('KeyA'));
   stepPlayer(player,{x:r*Math.cos(yaw)-f*Math.sin(yaw),z:-r*Math.sin(yaw)-f*Math.cos(yaw),sprint:keys.has('ShiftLeft'),crouch:keys.has('KeyC'),jump:now<jumpUntil},1/60,collision);if(player.vy>0)jumpUntil=0;accumulator-=1/60;
  }}else{accumulator=0;previousFeet.set(player.x,player.y,player.z);}
  renderFeet.set(player.x,player.y,player.z).lerp(previousFeet,active?1-accumulator*60:0);
  eyeHeight=THREE.MathUtils.damp(eyeHeight,player.height-.15,18,dt);
  camera.position.copy(renderFeet);camera.position.y+=eyeHeight;camera.rotation.set(pitch,yaw,0);controls.target.set(player.x,player.y,player.z);
  if(player.health<=0&&document.pointerLockElement===canvas){pause();notify('You died. Choose Respawn to play again.');}
  $('health').textContent=player.health;
  $('stamina').textContent=Math.round(player.stamina/6)+'%';
 }
 gun.visible=!!player&&document.pointerLockElement===canvas;$('ammo').textContent=reloading?'Reloading':`${ammo} / ∞`;$('score').textContent=score;
 renderer.render(scene,camera);frames++;
 if(now-lastMetrics>1000){$('metrics').textContent=`${Math.round(frames*1000/(now-lastMetrics))} FPS · ${world.state.instances.toLocaleString()} objects`;$('status').textContent=state?`${state.projectName||state.zone} · ${world.state.pending} loading`: 'Reading native map…';frames=0;lastMetrics=now;}
}
requestAnimationFrame(frame);
async function boot(){try{const response=await fetch('/status'),value=await response.json();if(value.phase==='error')throw Error(value.message);if(value.phase!=='ready'){setTimeout(boot,750);return;}state=value.state;spawns=value.spawns;for(const [i,s] of spawns.entries()){const option=document.createElement('option');option.value=i;option.textContent=s.name;$('location').append(option);}selectLocation();world.setActive(true);window.browserLab={world,scene,camera,get player(){return player},respawn,collision,shoot,resetTargets,get score(){return score}};}catch(error){$('status').textContent=error.message;notify(error.message);console.error(error);}}
boot();
