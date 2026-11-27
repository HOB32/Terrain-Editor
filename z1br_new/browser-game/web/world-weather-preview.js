import * as THREE from 'three';

// Share the DevHub terrain/prop weather inputs across all streamed materials.
export function createWorldWeatherUniforms(){
 return {uEditorLight:{value:1},uFogCol:{value:new THREE.Color(0x20272e)},
  uLightTint:{value:new THREE.Vector3(1,1,1)},uFog:{value:.00045},uSnow:{value:0}};
}

export function createWorldWeatherPreview({scene,hemisphere,sun}){
 const uniforms=createWorldWeatherUniforms(),sky=new THREE.Color();
 const clear=new THREE.Color(0x789cb9),cloudy=new THREE.Color(0x89969f),night=new THREE.Color(0x101b32);
 const light={intensity:hemisphere.intensity,sun:sun.intensity,position:sun.position.clone()};
 const maximum=1500,positions=new Float32Array(maximum*3);
 for(let i=0;i<positions.length;i++)positions[i]=Math.random();
 const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.BufferAttribute(positions,3));
 const particleUniforms={uTime:{value:0},uSpan:{value:52},uSize:{value:1},uSnowfall:{value:1},uWind:{value:new THREE.Vector2()},uOpacity:{value:0}};
 const material=new THREE.ShaderMaterial({uniforms:particleUniforms,transparent:true,depthWrite:false,
  vertexShader:`
   uniform float uTime,uSpan,uSize,uSnowfall;
   uniform vec2 uWind;
   varying float vFade;
   void main(){
    vec3 offset=vec3(uWind.x,-mix(25.,2.2,uSnowfall),uWind.y)*uTime;
    vec3 local=mod(position*uSpan+offset-cameraPosition,uSpan)-uSpan*.5;
    vec4 view=viewMatrix*vec4(cameraPosition+local,1.);
    gl_Position=projectionMatrix*view;
    gl_PointSize=clamp(mix(95.,48.,uSnowfall)*uSize/max(1.,-view.z),mix(5.,1.4,uSnowfall),mix(22.,8.,uSnowfall));
    vFade=smoothstep(1.,4.,-view.z)*(1.-smoothstep(.34,.49,length(local)/uSpan));
   }`,
  fragmentShader:`
   uniform float uSnowfall,uOpacity;
   varying float vFade;
   void main(){
    vec2 p=gl_PointCoord-.5;
    float snow=1.-smoothstep(.2,.49,length(p));
    float rain=(1.-smoothstep(.025,.12,abs(p.x+p.y*.17)))*(1.-smoothstep(.27,.5,abs(p.y)));
    gl_FragColor=vec4(mix(vec3(.72,.84,.93),vec3(.95,.97,1.),uSnowfall),mix(rain,snow,uSnowfall)*uOpacity*vFade);
   }`});
 const particles=new THREE.Points(geometry,material);particles.frustumCulled=false;particles.visible=false;scene.add(particles);
 let count=0;
 function set(value){
  const enabled=!!value?.enabled;
  const amount=key=>THREE.MathUtils.clamp(Number(value?.[key])||0,0,1);
  const hour=Number(value?.hour??13),cloud=amount('overcast'),fog=amount('fog');
  const elevation=Math.cos((hour-12)*Math.PI/12);
  const day=THREE.MathUtils.smoothstep(elevation,-.16,.3),brightness=(.19+.81*day)*(1-.23*cloud);
  uniforms.uFogCol.value.set(0x20272e);uniforms.uLightTint.value.set(1,1,1);
  if(enabled){
   sky.copy(clear).lerp(cloudy,Math.max(cloud,fog)).lerp(night,1-day);
   uniforms.uFogCol.value.copy(sky).convertLinearToSRGB();
   uniforms.uLightTint.value.set(brightness*(.69+.31*day),brightness*(.84+.16*day),brightness);
   sun.position.set(150*Math.sin((hour-12)*Math.PI/12),Math.max(18,elevation*300),70);
  }else sun.position.copy(light.position);
  scene.background=enabled?sky:null;
  uniforms.uEditorLight.value=enabled?0:1;
  uniforms.uFog.value=enabled?.00005+.003*fog*fog+.0003*cloud:.00045;
  uniforms.uSnow.value=enabled&&value.surfaceSnow?amount('snowCoverage'):0;
  hemisphere.intensity=light.intensity*(enabled?brightness:1);
  sun.intensity=light.sun*(enabled?day*(1-.75*cloud):1);
  const snow=enabled&&value.snowfall,rain=enabled&&!snow&&Number(value.temperature)>=35&&amount('intensity')>0;
  const radius=THREE.MathUtils.clamp(Number(value?.snowRadius)||26,16,64);
  const density={light:290,medium:610,heavy:1100}[value?.density]||290;
  count=snow?Math.min(maximum,Math.round(density*(radius/26)**2)):rain?Math.round(250+1000*amount('intensity')):0;
  geometry.setDrawRange(0,count);particles.visible=false;
  particleUniforms.uSpan.value=snow?radius*2:50;
  particleUniforms.uSnowfall.value=Number(snow);
  particleUniforms.uSize.value=snow?THREE.MathUtils.clamp(Number(value.flakeSize)||1,.5,2):1;
  particleUniforms.uOpacity.value=snow?.82:.53;
  const heading=THREE.MathUtils.degToRad(Number(value?.direction)||0),wind=THREE.MathUtils.clamp(Number(value?.wind)||0,0,20);
  particleUniforms.uWind.value.set(Math.cos(heading)*wind*.5,Math.sin(heading)*wind*.5);
 }
 return {uniforms,set,advance(dt){if(count)particleUniforms.uTime.value+=dt;},
  beforeView(key,mode){particles.visible=count>0&&key==='perspective'&&mode==='shaded';}};
}
