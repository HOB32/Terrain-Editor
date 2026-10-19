import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';

export function validatePreviewMesh(mesh) {
  if(!mesh || !Array.isArray(mesh.positions) || mesh.positions.length<9 || mesh.positions.length%3 || mesh.positions.length>3000000 || !mesh.positions.every(Number.isFinite))throw new Error('The model contains invalid vertex positions.');
  const vertices=mesh.positions.length/3;
  if(!Array.isArray(mesh.indices) || !mesh.indices.length || mesh.indices.length%3 || !mesh.indices.every(value=>Number.isInteger(value) && value>=0 && value<vertices))throw new Error('The model contains invalid triangle indices.');
  if(mesh.uvs && (!Array.isArray(mesh.uvs) || mesh.uvs.length!==vertices*2 || !mesh.uvs.every(Number.isFinite)))throw new Error('The model UV coordinates do not match its vertices.');
  if(mesh.normals && (!Array.isArray(mesh.normals) || mesh.normals.length!==mesh.positions.length || !mesh.normals.every(Number.isFinite)))throw new Error('The model normals do not match its vertices.');
  return vertices;
}

export function previewTextureUrl(value,origin) {
  if(typeof value!=='string' || !value)return null;
  try {const url=new URL(value,origin);return url.origin===origin && url.pathname==='/api/preview/texture' ? url.href : null;}catch{return null;}
}

export function previewVisibility({mode,hasSelection,modelReady,hasIcon,iconFailed}) {
  const modelVisible=Boolean(mode==='model' && hasSelection && modelReady);
  const iconVisible=Boolean(mode==='icon' && hasIcon && !iconFailed);
  return {modelVisible,iconVisible,placeholderVisible:!modelVisible && !iconVisible,
    generateVisible:Boolean(hasSelection && !modelVisible && !iconVisible)};
}

export function previewFrame(bounds,{actor='',aspect=1,fov=34}={}) {
  if(!bounds || !Array.isArray(bounds.min) || !Array.isArray(bounds.max) || bounds.min.length!==3 || bounds.max.length!==3 || ![...bounds.min,...bounds.max].every(Number.isFinite))throw new Error('The saved model has invalid bounds.');
  const size=bounds.max.map((value,i)=>value-bounds.min[i]), extent=Math.max(...size);
  if(size.some(value=>value<0) || extent<=0 || !Number.isFinite(aspect) || aspect<=0 || !Number.isFinite(fov) || fov<=0 || fov>=150)throw new Error('The saved model has no usable bounds.');
  const scale=2.6/extent, weapon=/(?:^|_)weapons_/i.test(actor);
  // Native weapon barrels normally follow Z. Show the side of the actual
  // actor, rather than looking down that axis; wearable models stay upright.
  const yaw=weapon && size[2]>=Math.max(size[0],size[1]) ? Math.PI/2 : 0;
  const roll=weapon && size[1]>Math.max(size[0],size[2]) ? -Math.PI/2 : 0;
  const oriented=(yaw ? [size[2],size[1],size[0]] : roll ? [size[1],size[0],size[2]] : size).map(value=>value*scale);
  const tangent=Math.tan(fov*Math.PI/360), occupancy=.8;
  const distance=Math.max(oriented[0]/(2*tangent*aspect*occupancy),oriented[1]/(2*tangent*occupancy))+oriented[2]/2;
  return {scale,yaw,roll,size:oriented,distance,occupancy};
}

function release(group) {
  if(!group)return;
  group.traverse(object=>{if(object.isMesh){object.geometry.dispose();if(object.material.map)object.material.map.dispose();object.material.dispose();}});
}

export class ModelPreview {
  constructor(container,onStatus) {
    this.container=container;this.onStatus=onStatus;this.generation=0;this.fingerprint='';this.frameCount=0;
    this.status={ready:false,loading:false,error:'',meshes:0,vertices:0,textures:0,warnings:[]};
  }
  initialize() {
    if(this.renderer)return;
    const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setPixelRatio(Math.min(devicePixelRatio || 1,2));renderer.outputColorSpace=THREE.SRGBColorSpace;
    renderer.domElement.setAttribute('aria-label','Real skin model. Drag to rotate and scroll to zoom.');renderer.domElement.tabIndex=0;
    this.container.append(renderer.domElement);this.renderer=renderer;
    this.scene=new THREE.Scene();this.camera=new THREE.PerspectiveCamera(34,1,.01,100);
    this.ambient=new THREE.HemisphereLight(0xe5edf5,0x3c4350,2.3);this.scene.add(this.ambient);
    this.keyLight=new THREE.DirectionalLight(0xffffff,2.8);this.keyLight.position.set(2,4,5);this.scene.add(this.keyLight);
    this.rimLight=new THREE.DirectionalLight(0xc8dda7,1.3);this.rimLight.position.set(-3,1,-2);this.scene.add(this.rimLight);
    this.controls=new OrbitControls(this.camera,renderer.domElement);this.controls.enableDamping=true;this.controls.enablePan=false;this.controls.minDistance=.8;this.controls.maxDistance=12;this.controls.zoomSpeed=.85;
    this.observer=new ResizeObserver(()=>this.resize());this.observer.observe(this.container);
    renderer.setAnimationLoop(()=>{if(!this.container.hidden && this.container.clientWidth && this.status.ready && !document.hidden){this.controls.update();renderer.render(this.scene,this.camera);this.frameCount++;}});
    this.resize();
  }
  resize() {
    if(!this.renderer)return;
    const width=this.container.clientWidth,height=this.container.clientHeight;if(!width || !height)return;
    this.renderer.setSize(width,height,false);this.camera.aspect=width/height;this.camera.updateProjectionMatrix();
  }
  updateStatus(value) {this.status={...this.status,...value};this.onStatus(this.status);}
  async load(key,fingerprint,api,sourceClient='') {
    if(fingerprint===this.fingerprint)return;
    this.fingerprint=fingerprint;const generation=++this.generation;
    if(this.abort)this.abort.abort();this.abort=new AbortController();
    if(this.group){this.scene.remove(this.group);release(this.group);this.group=null;}
    this.updateStatus({ready:false,loading:true,error:'',meshes:0,vertices:0,textures:0,warnings:[]});
    let group;
    try {
      const response=await api('/api/preview/model?key='+encodeURIComponent(key)+(sourceClient ? '&sourceClient='+encodeURIComponent(sourceClient) : ''),{signal:this.abort.signal});
      if(generation!==this.generation)return;
      if(!response.ok || !Array.isArray(response.model?.meshes) || !response.model.meshes.length)throw new Error(response.error || response.reason || 'A native model preview is unavailable for this saved skin.');
      this.initialize();group=new THREE.Group();let vertices=0,textures=0;const warnings=Array.isArray(response.warnings) ? response.warnings.map(String) : [];
      const loader=new THREE.TextureLoader();
      for(const mesh of response.model.meshes) {
        vertices+=validatePreviewMesh(mesh);
        const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.Float32BufferAttribute(mesh.positions,3));geometry.setIndex(mesh.indices);
        if(mesh.normals)geometry.setAttribute('normal',new THREE.Float32BufferAttribute(mesh.normals,3));else geometry.computeVertexNormals();
        if(mesh.uvs)geometry.setAttribute('uv',new THREE.Float32BufferAttribute(mesh.uvs,2));
        const material=new THREE.MeshStandardMaterial({color:0xffffff,roughness:.78,metalness:.12,side:THREE.DoubleSide});
        const object=new THREE.Mesh(geometry,material);group.add(object);
        const url=previewTextureUrl(mesh.textureUrl,location.origin);
        if(mesh.textureUrl && !url)throw new Error('The model references an unsupported texture address.');
        if(url && mesh.uvs){const texture=await loader.loadAsync(url);texture.flipY=false;texture.colorSpace=THREE.SRGBColorSpace;texture.anisotropy=Math.min(8,this.renderer.capabilities.getMaxAnisotropy());material.map=texture;material.needsUpdate=true;textures++;}
        else {material.color.set(0x87929c);warnings.push('A model material has no saved diffuse texture.');}
        if(generation!==this.generation){release(group);return;}
      }
      const bounds=new THREE.Box3().setFromObject(group), center=bounds.getCenter(new THREE.Vector3());
      const framing=previewFrame({min:bounds.min.toArray(),max:bounds.max.toArray()},{actor:response.model.actor});
      group.scale.setScalar(framing.scale);group.position.copy(center).multiplyScalar(-framing.scale);
      const display=new THREE.Group();display.add(group);display.rotation.set(0,framing.yaw,framing.roll);
      this.scene.add(display);this.group=display;group=null;
      this.frameBounds={min:bounds.min.toArray(),max:bounds.max.toArray(),actor:response.model.actor || ''};
      this.updateStatus({ready:true,loading:false,error:'',meshes:response.model.meshes.length,vertices,textures,warnings:[...new Set(warnings)],name:response.model.name || key});
      // Becoming ready exposes the canvas. Fit once to its actual viewport;
      // polling and ordinary resize must preserve the user's orbit and zoom.
      this.resize();this.fit();this.controls.saveState();
    }catch(error){if(generation===this.generation && error.name!=='AbortError')this.updateStatus({ready:false,loading:false,error:error.message || 'The saved model texture could not load.'});}
    finally{if(group)release(group);}
  }
  clear() {
    ++this.generation;if(this.abort)this.abort.abort();this.fingerprint='';
    if(this.group){this.scene.remove(this.group);release(this.group);this.group=null;}
    this.frameBounds=null;this.framing=null;
    this.updateStatus({ready:false,loading:false,error:'',meshes:0,vertices:0,textures:0,warnings:[]});
  }
  zoom(factor) {
    if(!this.controls || !this.status.ready)return;
    const distance=this.camera.position.clone().sub(this.controls.target);const length=THREE.MathUtils.clamp(distance.length()*factor,this.controls.minDistance,this.controls.maxDistance);
    this.camera.position.copy(this.controls.target).add(distance.setLength(length));this.controls.update();
  }
  fit() {
    if(!this.frameBounds || !this.camera || !this.controls)return;
    this.framing=previewFrame(this.frameBounds,{actor:this.frameBounds.actor,aspect:this.camera.aspect,fov:this.camera.fov});
    this.camera.position.set(.12,.07,1).normalize().multiplyScalar(this.framing.distance);
    this.controls.target.set(0,0,0);this.controls.update();this.camera.updateMatrixWorld();
  }
  reset() {if(this.status.ready){this.resize();this.fit();this.controls?.saveState();}}
  setLighting(timeOfDay,weather) {
    if(!this.renderer)return;
    const warm=timeOfDay==='dawn' || timeOfDay==='sunset', dark=timeOfDay==='night', cloudy=['overcast','rain','storm','fog'].includes(weather);
    this.keyLight.color.set(warm ? 0xffcf9c : 0xffffff);this.keyLight.intensity=dark ? 1.3 : cloudy ? 1.9 : 2.8;
    this.ambient.intensity=dark ? 1.3 : 2.3;this.ambient.color.set(dark ? 0x9fbcdf : 0xe5edf5);
  }
  snapshot() {
    let projectedWidth=0,projectedHeight=0;
    if(this.group && this.camera){
      this.group.updateMatrixWorld(true);this.camera.updateMatrixWorld();
      const bounds=new THREE.Box3().setFromObject(this.group), points=[];
      for(const x of [bounds.min.x,bounds.max.x])for(const y of [bounds.min.y,bounds.max.y])for(const z of [bounds.min.z,bounds.max.z])points.push(new THREE.Vector3(x,y,z).project(this.camera));
      projectedWidth=(Math.max(...points.map(p=>p.x))-Math.min(...points.map(p=>p.x)))/2;
      projectedHeight=(Math.max(...points.map(p=>p.y))-Math.min(...points.map(p=>p.y)))/2;
    }
    return {...this.status,frameCount:this.frameCount,canvasWidth:this.renderer?.domElement.width || 0,canvasHeight:this.renderer?.domElement.height || 0,framing:this.framing ? {...this.framing,projectedWidth,projectedHeight} : null};
  }
  dispose() {this.clear();this.renderer?.setAnimationLoop(null);this.observer?.disconnect();this.controls?.dispose();this.renderer?.dispose();}
}
