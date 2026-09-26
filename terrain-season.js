/* Terrain [beta] · Seasons: Christmas and Halloween versions of the KotK client's own Z2
   (overlay packs, season_build.py + the launcher's season.js) and of the Z1BR (new) combat
   training zone (PracticeZone on the Steam client, z1br_new/server/season1315.py).
   Each target keeps any number of named versions; one is installed at a time. */
'use strict';
(()=>{
const T=window.TerrainCore;if(!T)return;
const {gl,$,api,status}=T;
const RGB={red:[1,.18,.15],green:[.2,1,.3],gold:[1,.75,.25],blue:[.3,.55,1],warm:[1,.88,.66],white:[.9,.95,1],pink:[1,.4,.8],purple:[.7,.4,1],
 orange:[1,.45,.08],toxic:[.5,1,.1],blood:[.9,.08,.05]};
const SCHEME_COLOURS={multi:['red','green','gold','blue'],candy:['red','white'],classic:['red','green','gold'],warm:['warm'],white:['white'],red:['red'],green:['green'],gold:['gold'],blue:['blue'],frost:['white','blue'],
 halloween:['orange','purple','toxic'],pumpkin:['orange'],spooky:['purple','toxic'],blood:['blood','orange']};
const HINTS={string:'Click where the string starts, then where it ends. Esc cancels.',tree:'Click the ground where the cone of lights stands.',lamp:'Click where the glow goes; it sits 2.5 m above the ground (on a prop: turn on "Add a glow").',
 candle:'Click where the candles burn.',bats:'Click where the bats circle.',campfire:'Click a camp site to light a fire there.',fireworks:'Click the middle of the town the fireworks go up over.',
 erase:'Click next to a decoration or prop to remove it.',prop:'Click the ground to place it. R turns it 15°; Esc stops.'};
const KINDS=['string','tree','lamp','candle','bats','campfire','fireworks','erase'];
let active=false,info=null,project=null,target='kotk',token='',tool=null,propActor=null,first=null,cursor=null,dirty=false,busy=false;
let propSets=[],propBuild=0;

// ------------------------------------------------------------ drawing
const prog=T.program(`#version 300 es
in vec3 aPos;uniform mat4 uVP;void main(){gl_Position=uVP*vec4(aPos,1.);gl_PointSize=6.;}`,`#version 300 es
precision highp float;uniform vec4 uCol;out vec4 o;void main(){o=uCol;}`);
const L=T.loc(prog,['aPos','uVP','uCol']);
const vao=gl.createVertexArray(),buf=gl.createBuffer();
gl.bindVertexArray(vao);gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.enableVertexAttribArray(L.aPos);gl.vertexAttribPointer(L.aPos,3,gl.FLOAT,false,0,0);gl.bindVertexArray(null);
function lines(pts,mode,col){if(pts.length<3)return;gl.bindVertexArray(vao);gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(pts),gl.DYNAMIC_DRAW);gl.uniform4fv(L.uCol,col);gl.drawArrays(mode,0,pts.length/3);}
const coloursOf=d=>(SCHEME_COLOURS[d.colour]||SCHEME_COLOURS.multi).map(n=>RGB[n]||RGB.gold);
const colourOf=d=>coloursOf(d)[0];
function effectColour(actor){const list=(info?.props||{})[project?.theme]||[];return list.find(p=>p.actor===actor)?.effect||null;}
function ring(x,y,z,r,n=20){const pts=[];for(let k=0;k<=n;k++){const t=k/n*Math.PI*2;pts.push(x+Math.cos(t)*r,y,z+Math.sin(t)*r);}return pts;}
function stringPts(d){const a=d.a,b=d.b,len=Math.hypot(b[0]-a[0],b[1]-a[1],b[2]-a[2]),sag=(d.sag??.35)*len*.08,pts=[];
 for(let k=0;k<=16;k++){const t=k/16;pts.push(a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t-sag*4*t*(1-t),a[2]+(b[2]-a[2])*t);}return pts;}
function draw(m){
 if(!active||!project)return;const eye=T.cam.target,far=2500,t=performance.now()/1000;
 gl.useProgram(prog);gl.uniformMatrix4fv(L.uVP,false,m);
 for(const d of project.decor){const p=d.a||d.at;if(!p||Math.abs(p[0]-eye[0])>far||Math.abs(p[2]-eye[2])>far)continue;
  if(d.kind==='prop'){const fx=effectColour(d.actor);if(fx){const [x,y,z]=d.at,sp=[];   // smoke/fire: the game's particle effect, marked
    for(let k=0;k<14;k++){const h=((t*.6+k/14)%1),r=.6+h*2.2,a=k*2.4+t*.5;sp.push(x+Math.cos(a)*r,y+.5+h*9,z+Math.sin(a)*r);}
    lines(sp,gl.POINTS,[...fx,1]);lines(ring(x,y+.15,z,1.2,12),gl.LINE_STRIP,[...fx,.8]);}continue;}
  const c=colourOf(d);
  if(d.kind==='string'){const pts=stringPts(d),cs=coloursOf(d);for(let k=0;k<16;k++)lines(pts.slice(k*3,k*3+6),gl.LINES,[...cs[k%cs.length],1]);}
  else if(d.kind==='tree'){const h=d.height||7,r=d.radius||2.4,[x,y,z]=d.at;lines(ring(x,y,z,r,24),gl.LINE_STRIP,[...c,1]);
   const sp=[];for(let k=0;k<6;k++){const a=k/6*Math.PI*2;sp.push(x+Math.cos(a)*r,y,z+Math.sin(a)*r,x,y+h,z);}lines(sp,gl.LINES,[...c,.8]);lines([x,y+h+.3,z],gl.POINTS,[1,.8,.3,1]);}
  else if(d.kind==='campfire'){const [x,y,z]=d.at;lines(ring(x,y+.2,z,7.5),gl.LINE_STRIP,[1,.55,.15,.9]);lines([x,y+.2,z,x,y+1.6,z],gl.LINES,[1,.45,.1,1]);lines([x,y+1.6,z],gl.POINTS,[1,.7,.2,1]);}
  else if(d.kind==='candle'){const [x,y,z]=d.at;lines([x,y,z,x,y+.5,z],gl.LINES,[.95,.9,.8,1]);lines([x,y+.6,z],gl.POINTS,[1,.8,.3,1]);}
  else if(d.kind==='bats'){const [x,y,z]=d.at,sp=[];for(let k=0;k<9;k++){const a=t*(.8+k*.07)+k*.7,r=6+k%3*3,h=y+12+Math.sin(t*1.7+k)*2;sp.push(x+Math.cos(a)*r,h,z+Math.sin(a)*r);}
   lines(sp,gl.POINTS,[.75,.45,1,1]);lines(ring(x,y+.2,z,3,12),gl.LINE_STRIP,[.6,.3,.9,.8]);}
  else if(d.kind==='fireworks'){const [x,y,z]=d.at,sp=[];
   for(let k=0;k<5;k++){const a=k*2.4+Math.floor(t/1.3+k)*1.7,r=(d.radius||450)*.35*((k*37%10)/10+.2),bx=x+Math.cos(a)*r,bz=z+Math.sin(a)*r,by=y+110+k*12,ph=(t/1.3+k*.37)%1;
    for(let j=0;j<10;j++){const b=j/10*Math.PI*2,s=18*ph;sp.push(bx,by,bz,bx+Math.cos(b)*s,by+Math.sin(b)*s*.7,bz+Math.sin(b)*s*.5);}}
   lines(sp,gl.LINES,project.theme==='halloween'?[.6,1,.3,1]:[1,.85,.35,1]);}
  else{const [x,y,z]=d.at;lines([x,y-2.5,z,x,y,z],gl.LINES,[.8,.8,.8,1]);lines([x,y,z],gl.POINTS,[...c,1]);}}
 if(tool==='string'&&first&&cursor)lines([first[0],first[1],first[2],cursor[0],cursor[1]+stringLift(),cursor[2]],gl.LINES,[1,1,1,1]);
 if((tool||propActor)&&cursor){lines([cursor[0],cursor[1],cursor[2],cursor[0],cursor[1]+3,cursor[2]],gl.LINES,[1,.72,.25,1]);
  if(propActor){const yw=+$('propYaw').value*Math.PI/180,r=2*$('propScale').value/100;lines([cursor[0],cursor[1]+.2,cursor[2],cursor[0]+Math.sin(yw)*r,cursor[1]+.2,cursor[2]+Math.cos(yw)*r],gl.LINES,[1,1,1,1]);lines(ring(cursor[0],cursor[1]+.15,cursor[2],r*.6,16),gl.LINE_STRIP,[1,.72,.25,.9]);}}
 gl.useProgram(null);}
function mapDraw(mc,mapXY){
 if(!active||!project)return;mc.save();
 for(const d of project.decor){const c=colourOf(d).map(v=>Math.round(v*255)).join(',');mc.fillStyle=mc.strokeStyle=`rgb(${c})`;
  if(d.kind==='string'){const [x,y]=mapXY(d.a[0],d.a[2]),[x2,y2]=mapXY(d.b[0],d.b[2]);mc.lineWidth=1.5;mc.beginPath();mc.moveTo(x,y);mc.lineTo(x2,y2);mc.stroke();}
  else if(d.kind==='fireworks'){const [x,y]=mapXY(d.at[0],d.at[2]),[x2]=mapXY(d.at[0]+(d.radius||450),d.at[2]);mc.strokeStyle='rgba(255,210,90,.55)';mc.setLineDash([3,3]);mc.lineWidth=1;mc.beginPath();mc.arc(x,y,Math.max(3,x2-x),0,7);mc.stroke();mc.setLineDash([]);}
  else if(d.kind==='campfire'||d.kind==='candle'){const [x,y]=mapXY(d.at[0],d.at[2]);mc.fillStyle='#ff8a2a';mc.fillRect(x-1,y-1,2,2);}
  else if(d.kind==='bats'){const [x,y]=mapXY(d.at[0],d.at[2]);mc.fillStyle='#b07cff';mc.fillRect(x-2,y-2,4,4);}
  else if(d.kind==='prop'){const [x,y]=mapXY(d.at[0],d.at[2]),fx=effectColour(d.actor);mc.fillStyle=fx?`rgb(${fx.map(v=>Math.round(v*255)).join(',')})`:'#e9ecf0';mc.fillRect(x-1.5,y-1.5,3,3);}
  else{const [x,y]=mapXY(d.at[0],d.at[2]);mc.beginPath();mc.arc(x,y,d.kind==='tree'?(d.height>10?4:2.5):1.8,0,7);mc.fill();}}
 mc.restore();}

// Props: the real models, instanced, rebuilt whenever the props change
function queueProps(){const n=++propBuild;setTimeout(()=>{if(n===propBuild)rebuildProps(n);},60);}
async function rebuildProps(n){
 const groups=new Map();for(const d of project?.decor||[])if(d.kind==='prop'){if(!groups.has(d.actor))groups.set(d.actor,[]);const s=d.scale||1;groups.get(d.actor).push([d.at[0],d.at[1],d.at[2],d.yaw||0,d.pitch||0,d.roll||0,s,s,s]);}
 const sets=[];
 for(const [actor,rows] of groups){try{const g=await T.geometry(actor);if(n!==propBuild){break;}const s=T.makeSet(g,rows);if(s)sets.push(s);}catch(err){}}
 if(n!==propBuild){sets.forEach(T.freeSet);return;}
 propSets.forEach(T.freeSet);propSets=sets;}

// ------------------------------------------------------------ the 3D preview: what the build does to the ground, grass and trees
function lookFor(){
 if(!active||!project||!info||!$('snPreview').checked)return null;
 const style=project.snow.ground_style||'autumn',halloweenPlan=project.theme==='halloween'&&info.ground_styles?.[style];
 const plan=(project.snow.ground&&(halloweenPlan||info.ground?.[project.theme]))||{},gAmt=project.theme==='halloween'?project.snow.ground_amount:null,look=new Float32Array(128),detail=new Float32Array(32).fill(.35);
 let n=0,col=[0,0,0],amt=0;
 for(const [idx,[mode,amount,c,d]] of Object.entries(plan)){const i=+idx;if(i<0||i>=32)continue;const a=gAmt??amount;look.set([c[0],c[1],c[2],a],i*4);detail[i]=d;n++;amt+=a;col=col.map((v,k)=>v+c[k]);}
 const layers=Math.max(1,Object.keys(T.palette()||{}).length),avg=n?[col[0]/n,col[1]/n,col[2]/n,Math.min(.9,amt/n*n/layers*1.4)]:[0,0,0,0];
 const t=project.lighting.time,night=t<6||t>20?1:t<7.5?(7.5-t)/1.5:t>18.5?(t-18.5)/1.5:0,fog=project.snow.fog;
 const halloween=project.theme==='halloween',mood=project.lighting.mood;
 const dayLight={spooky:[1.05,.82,.7],frosty:[.95,.99,1.07],blood:[1.08,.72,.66],harvest:[1.08,.92,.76]}[mood]||[1,1,1];
 const nightLight={blood:[.66,.34,.34],harvest:[.68,.56,.4],spooky:[.46,.56,.5]}[mood]||(halloween?[.5,.44,.62]:[.55,.62,.82]);
 const light=dayLight.map((v,k)=>v+(nightLight[k]-v)*night*.85);
 const fogCol=(mood==='blood'?[.26,.08,.08]:halloween?[.2,.12,.26]:[.58,.64,.72]).map((v,k)=>[.11,.14,.17][k]+(v-[.11,.14,.17][k])*Math.min(1,.35+fog));
 // trees: the combat build frosts the SpeedTree textures (or turns their leaves for Halloween); Z2's are left alone
 const trees=target==='combat'&&project.snow.ground?(halloween?[3.6,1.35,.7]:[4.6,2.6,5.4]):null;
 return {look,detail,avg,props:$('snCover').checked?1:0,fog:fogCol,light,trees};}
function previewSeason(){T.setSeason(lookFor());}

// ------------------------------------------------------------ picking the ground
function pick(e){const {o,d}=T.ray(e);let prev=null;
 for(let t=1;t<6000;t+=t<200?1:t<1000?4:12){const x=o[0]+d[0]*t,y=o[1]+d[1]*t,z=o[2]+d[2]*t,h=T.heightAt(x,z);
  if(h!=null&&y<=h){if(!prev)return [x,h,z];let a=prev,b=t;for(let i=0;i<12;i++){const m=(a+b)/2,mx=o[0]+d[0]*m,mz=o[2]+d[2]*m,mh=T.heightAt(mx,mz);if(mh!=null&&o[1]+d[1]*m<=mh)b=m;else a=m;}
   const px=o[0]+d[0]*b,pz=o[2]+d[2]*b;return [px,T.heightAt(px,pz)??y,pz];}
  prev=t;}return null;}
const stringLift=()=>5;   // strings hang 5 m up: eaves and lamp posts
function r2(v){return Math.round(v*100)/100;}

// ------------------------------------------------------------ project <-> controls
const SL=[['snGather',v=>`${v} min`],['snFog',v=>`${v}%`],['snCloud',v=>`${v}%`],['snWind',v=>(v/10).toFixed(1)],['snFlake',v=>`${v}%`],
 ['snTime',v=>`${String(Math.floor(v)).padStart(2,'0')}:${String(Math.round(v%1*60)).padStart(2,'0')}`],['snRange',v=>`${v} m`],['snBulb',v=>`${v}%`],['snBright',v=>`${v}%`],
 ['snGroundAmt',v=>`${v}%`],['propYaw',v=>`${v}°`],['propScale',v=>`${(v/100).toFixed(1)}×`]];
for(const [id,fmt] of SL){const out=$(id+'Out'),upd=()=>{out.textContent=fmt(+$(id).value);};$(id).addEventListener('input',()=>{upd();if(!id.startsWith('prop'))markDirty();});upd();}
function markDirty(){dirty=true;if(project){fromControls();previewSeason();info_();}}
for(const id of ['snCover','snFall','snBats','snStart','snEnd','snMood','snLightsOn','snReal','snNight','snGround','snGroundStyle','snFlora','snFireworks','acBuildings','acCampfires','acFireworks'])$(id).addEventListener('change',markDirty);
$('snName').addEventListener('input',()=>{dirty=true;info_();});
$('snPreview').addEventListener('change',previewSeason);
function themeLabels(){const h=project.theme==='halloween';
 $('weatherTitle').textContent=h?'Autumn, fog and bats':'Snow';
 $('snGroundLabel').textContent=h?'Dead grass and leaf litter on the grass, dirt and forest ground':'Snow texture on all grass, dirt and forest ground (roads and rock frosted)';
 $('snFloraLabel').textContent=h?(target==='combat'?'Turn the grass, bushes and tree leaves autumn orange':'Turn the grass tufts, ferns and bushes autumn orange'):(target==='combat'?'Frost the grass, bushes and trees white':'Frost the grass tufts, ferns and bushes white');
 for(const id of ['snFallRow','snGatherRow','snFlakeRow','snCoverRow'])$(id).hidden=h;$('snBatsRow').hidden=!h;$('snGroundStyleRow').hidden=!h;$('snGroundAmtRow').hidden=!h;
 $('weatherNote').innerHTML=h?'The temperature stays above freezing, so the game draws no snow. Bat swarms are the game\'s own seasonal bats, bursting out around the player now and then; place a circling swarm with the Bats tool.'
  :'The ground and grass snow is in the textures, so it is always there. The server lowers the temperature from "From" to "To" over "Gathers" (snow is full at 30 °F). Falling snow and fireworks are spawned around each player by the game itself.';
 document.querySelectorAll('#snTheme button').forEach(b=>b.classList.toggle('on',b.dataset.theme===project.theme));
 renderProps();}
function toControls(p){const s=p.snow,l=p.lights,m=p.lighting,a=p.auto||{};
 $('snName').value=p.name;$('snCover').checked=!!(s.shader&&s.cover);$('snFall').value=s.snowfall;$('snBats').value=s.bats||'off';$('snGather').value=s.gather_minutes;$('snStart').value=s.start_temp;$('snEnd').value=s.end_temp;
 $('snGround').checked=s.ground!==false;$('snGroundStyle').value=s.ground_style||'autumn';$('snGroundAmt').value=Math.round((s.ground_amount??.6)*100);$('snFlora').checked=s.flora!==false;$('snFireworks').value=s.fireworks||'normal';
 $('snFog').value=Math.round(s.fog*100);$('snCloud').value=Math.round(s.overcast*100);$('snWind').value=Math.round(s.wind*10);$('snFlake').value=Math.round(s.flake_size*100);
 $('snMood').value=m.mood;$('snTime').value=m.time;$('snLightsOn').checked=!!m.lights_always_on;
 $('snRange').value=l.range;$('snBulb').value=Math.round(l.bulb_size*100);$('snBright').value=Math.round(l.brightness*100);$('snReal').checked=!!l.real_lights;$('snNight').checked=!!l.night_only;
 $('acBuildings').checked=a.buildings!==false;$('acCampfires').checked=a.campfires!==false;$('acFireworks').checked=a.fireworks!==false;
 $('snScheme').value=(info?.theme_schemes||{})[p.theme]||'multi';
 for(const [id] of SL)$(id).dispatchEvent(new Event('input'));dirty=false;themeLabels();}
function fromControls(){const p=project;
 p.name=$('snName').value.trim()||p.name;
 Object.assign(p.snow,{cover:$('snCover').checked,shader:$('snCover').checked,snowfall:$('snFall').value,bats:$('snBats').value,gather_minutes:+$('snGather').value,start_temp:+$('snStart').value,end_temp:+$('snEnd').value,
  fog:$('snFog').value/100,overcast:$('snCloud').value/100,wind:$('snWind').value/10,flake_size:$('snFlake').value/100,
  ground:$('snGround').checked,ground_style:$('snGroundStyle').value,ground_amount:$('snGroundAmt').value/100,flora:$('snFlora').checked,fireworks:$('snFireworks').value});
 Object.assign(p.lighting,{mood:$('snMood').value,time:+$('snTime').value,lights_always_on:$('snLightsOn').checked});
 Object.assign(p.lights,{range:+$('snRange').value,bulb_size:$('snBulb').value/100,brightness:$('snBright').value/100,real_lights:$('snReal').checked,night_only:$('snNight').checked});
 p.auto={buildings:$('acBuildings').checked,campfires:$('acCampfires').checked,fireworks:$('acFireworks').checked};
 p.target=target;return p;}
function info_(extra){if(!project)return;const n={};let lights=0;
 for(const d of project.decor){n[d.kind]=(n[d.kind]||0)+1;if(['string','tree','lamp'].includes(d.kind)&&d.light!==false)lights++;}
 const near=project.decor.filter(d=>{const p=d.a||d.at,t=T.cam.target;return Math.hypot(p[0]-t[0],p[2]-t[2])<(+$('snRange').value||180);}).length;
 const parts=[['string','strings'],['tree','light trees'],['lamp','glows'],['candle','candles'],['bats','bat swarms'],['campfire','fires'],['fireworks','fireworks spots'],['prop','props']].filter(([k])=>n[k]).map(([k,l])=>`${n[k]} ${l}`);
 $('seasonInfo').innerHTML=`<b>${project.name}</b> · ${info?.themes?.[project.theme]||project.theme} · ${project.decor.length?parts.join(', '):'nothing placed yet'}${target==='combat'?' (plus the automatic ones at build time)':''} · ${near} near the view${dirty?' · <b>unsaved</b>':''}${extra?`<br>${extra}`:''}`;}
function stateLine(){const s=info?.status||{};
 if(target==='kotk')$('seasonState').innerHTML=s.installed?`<b>Installed in KotK:</b> ${s.version||'Christmas'} (${s.theme||'christmas'}) as ${(s.packs||[]).join(', ')}. Restart the servers and the game to see changes.`:
  (s.error?`<span style="color:#ffb4a8">${s.error}</span>`:'Nothing installed in KotK. Versions go in as overlay packs straight after the skins; nothing the game ships is changed.');
 else $('seasonState').innerHTML=zs?.installed?`<b>Installed in combat training:</b> ${zs.version||'Christmas'} (${zs.theme||'christmas'}).`:'Nothing installed in combat training yet.';}
function versions(){const rows=info?.versions||[];
 $('snVersion').innerHTML=rows.map(v=>`<option value="${v.slug}">${v.theme==='halloween'?'🎃':'❄'} ${v.name} · ${v.decor} decor${v.props?`, ${v.props} props`:''}</option>`).join('')||'<option value="">(none saved)</option>';
 const slug=slugOf(project?.name);if(rows.some(v=>v.slug===slug))$('snVersion').value=slug;}
const slugOf=n=>String(n||'').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,48);

// props palette
function renderProps(){const list=(info?.props||{})[project?.theme]||[],q=$('propSearch').value.trim().toLowerCase();
 const rows=list.filter(p=>!q||p.label.toLowerCase().includes(q)||p.actor.toLowerCase().includes(q));
 $('propCount').textContent=list.length?`${list.length} in this game`:'';
 $('propGrid').innerHTML=rows.map(p=>`<button data-actor="${p.actor}" title="${p.actor}${p.effect?' (a particle effect: shown as a marker here, the smoke/fire plays in game)':''}" class="${p.actor===propActor?'on':''}">${p.label}</button>`).join('')||`<div class="legend">None of this theme's props are in this game.</div>`;}
$('propSearch').addEventListener('input',renderProps);
$('propGrid').addEventListener('click',e=>{const b=e.target.closest('[data-actor]');if(!b)return;const a=b.dataset.actor;
 if(propActor===a){propActor=null;}else{propActor=a;if(tool)setTool(tool);T.setMode(null);}renderProps();
 $('snToolHint').textContent=propActor?HINTS.prop:'Pick a tool or a prop, then click the ground in the 3D view. Right-drag orbits.';});

async function load(v){const r=await api(`/api/terrain/season?target=${target}${v?'&version='+encodeURIComponent(v):''}`);
 info=r;token=r.token;project=r.project;
 $('snScheme').innerHTML=r.schemes.map(s=>`<option value="${s}">${s[0].toUpperCase()+s.slice(1)}</option>`).join('');
 toControls(project);versions();stateLine();info_();queueProps();previewSeason();T.drawMap();}
async function post(path,body){const r=await fetch(path,{method:'POST',headers:{'content-type':'application/json','X-Studio-Token':token},body:JSON.stringify(body)});
 const d=await r.json().catch(()=>({error:`Unreadable response (${r.status})`}));if(!r.ok)throw Error(d.error||r.statusText);return d;}

// ------------------------------------------------------------ tools
function setTool(t){tool=tool===t?null:t;first=null;if(tool){propActor=null;renderProps();T.setMode(null);}
 document.querySelectorAll('[data-stool]').forEach(b=>b.classList.toggle('on',b.dataset.stool===tool));
 $('snToolHint').textContent=tool?HINTS[tool]:'Pick a tool or a prop, then click the ground in the 3D view. Right-drag orbits.';}
document.querySelectorAll('[data-stool]').forEach(b=>b.onclick=()=>setTool(b.dataset.stool));
function base(){return {colour:$('snScheme').value,twinkle:$('snTwinkle').checked};}
function place(h){
 const at=[r2(h[0]),r2(h[1]),r2(h[2])];
 if(propActor){const scale=+$('propScale').value/100,yaw=+(+$('propYaw').value*Math.PI/180).toFixed(4);
  // seated on the ground like the map's own props (terrain.js conform: footprint samples, tilt, bed-in)
  const fit=T.conform?T.conform(propActor,h[0],h[2],yaw,scale,'auto'):null;
  project.decor.push(fit?{kind:'prop',actor:propActor,at:fit.pos.map(r2),yaw,pitch:+fit.rot[1].toFixed(4),roll:+fit.rot[2].toFixed(4),scale}:{kind:'prop',actor:propActor,at,yaw,scale});
  if($('propGlow').checked)project.decor.push({kind:'lamp',at:[at[0],r2(at[1]+1.2*scale),at[2]],...base(),colour:project.theme==='halloween'?'pumpkin':'warm'});
  status(`Placed ${propActor.replace('.adr','')}. Click again for another; Esc stops.`);queueProps();}
 else if(tool==='string'){const p=[at[0],r2(h[1]+stringLift()),at[2]];if(!first){first=p;status('Now click where the string ends.');return;}
  if(Math.hypot(p[0]-first[0],p[2]-first[2])<1){status('Too short; click further away.',true);return;}
  project.decor.push({kind:'string',a:first,b:p,sag:.35,...base()});first=p;status('String added. Keep clicking to chain another from here, or Esc to stop.');}
 else if(tool==='tree'){const hh=+$('snTreeH').value;project.decor.push({kind:'tree',at,height:hh,radius:r2(hh*.33),...base()});status('Light tree added.');}
 else if(tool==='lamp'){const sc=$('snScheme').value;project.decor.push({kind:'lamp',at:[at[0],r2(h[1]+2.5),at[2]],...base(),colour:sc==='multi'?'warm':sc==='halloween'?'pumpkin':sc});status('Glow added.');}
 else if(tool==='candle'){project.decor.push({kind:'candle',at});status('Candles added.');}
 else if(tool==='bats'){project.decor.push({kind:'bats',at});status('Bat swarm added.');}
 else if(tool==='campfire'){project.decor.push({kind:'campfire',at});status('Fire added.');}
 else if(tool==='fireworks'){project.decor.push({kind:'fireworks',at,radius:450});status('Fireworks added over this spot.');}
 else if(tool==='erase'){let best=-1,bd=8;project.decor.forEach((d,i)=>{const pts=d.kind==='string'?[d.a,d.b,[(d.a[0]+d.b[0])/2,0,(d.a[2]+d.b[2])/2]]:[d.at];
   for(const p of pts){const dd=Math.hypot(p[0]-h[0],p[2]-h[2]);if(dd<bd){bd=dd;best=i;}}});
  if(best<0){status('Nothing within 8 m of the click.',true);return;}const gone=project.decor.splice(best,1)[0];if(gone.kind==='prop')queueProps();status('Removed.');}
 dirty=true;info_();T.drawMap();}

// ------------------------------------------------------------ hooks (chained with the Create tab's)
const H=T.hooks,prev={...H};
const placing=()=>!!(tool||propActor);
H.active=()=>active?placing():(prev.active?prev.active():false);
H.frozen=()=>active?false:(prev.frozen?prev.frozen():false);
// the armed prop's own model at the cursor (effect-only props have none: their ring marks them)
H.ghost=()=>{if(!active)return prev.ghost?prev.ghost():undefined;if(!propActor||effectColour(propActor))return null;
 return {actor:propActor,yaw:+$('propYaw').value*Math.PI/180,scale:+$('propScale').value/100,snap:false,fit:'auto'};};
H.down=e=>{if(!active)return prev.down?prev.down(e):false;if(!placing()||e.button!==0||e.shiftKey)return false;
 const h=pick(e);if(!h){status('Point at loaded ground (fly there first so it loads).',true);return true;}place(h);return true;};
H.move=(e,dragging)=>{if(!active)return prev.move?prev.move(e,dragging):false;cursor=placing()?pick(e):null;return false;};
H.up=e=>active?false:(prev.up?prev.up(e):false);
H.key=e=>{if(!active)return prev.key?prev.key(e):false;const k=e.key.toLowerCase();
 if(k==='s'&&e.ctrlKey){e.preventDefault();$('snSave').click();return true;}
 if(/^[1-8]$/.test(k)&&!e.ctrlKey){setTool(KINDS[+k-1]);return true;}
 if(k==='r'&&propActor&&!e.ctrlKey){$('propYaw').value=(+$('propYaw').value+15)%360;$('propYaw').dispatchEvent(new Event('input'));return true;}
 if(k==='escape'&&(tool||propActor)){if(first){first=null;status('String stopped.');}else if(propActor){propActor=null;renderProps();}else setTool(tool);return true;}return false;};
H.draw=(m,e,o)=>{if(active)for(const s of propSets)T.drawSet(s,o.texOn,o.size);if(prev.draw)prev.draw(m,e,o);draw(m);};
H.map=(mc,mapXY)=>{if(prev.map)prev.map(mc,mapXY);mapDraw(mc,mapXY);};
H.toolOff=()=>{if(active&&tool)setTool(tool);else if(active&&propActor){propActor=null;renderProps();}else if(prev.toolOff)prev.toolOff();};

// ------------------------------------------------------------ tab and target
async function goTo(t){const spec=info?.targets?.[t]||{kotk:{game:'kotk',zone:'Z2'},combat:{game:'steam',zone:'PracticeZone'}}[t];
 if(T.game()!==spec.game){status(`Switching to ${spec.game==='kotk'?'the KotK depot':'the Steam client'}…`);await T.setGame(spec.game,spec.zone);}
 if(T.zone()!==spec.zone){$('zone').value=spec.zone;await T.openZone(spec.zone);}}
function showTarget(){document.querySelectorAll('#snTarget button').forEach(b=>b.classList.toggle('on',b.dataset.target===target));
 $('autoKotk').hidden=target!=='kotk';$('autoCombat').hidden=target!=='combat';$('kotkBuild').hidden=target!=='kotk';$('combatBuild').hidden=target!=='combat';}
async function openSeason(){
 $('tabExploreBtn').onclick();   // leaves the Create tab cleanly (its own setTab)
 active=true;$('tabExplore').hidden=true;$('tabSeason').hidden=false;$('exploreNote').hidden=true;
 for(const [id,on] of [['tabExploreBtn',false],['tabCreateBtn',false],['tabSeasonBtn',true]]){$(id).classList.toggle('on',on);$(id).setAttribute('aria-selected',String(on));}
 $('seasonMapSlot').after($('map'));
 try{if(T.game()==='steam'&&T.zone()==='PracticeZone')target='combat';
  try{const saved=localStorage.getItem('terrain.season.target');if(saved&&!(T.game()==='steam'&&T.zone()==='PracticeZone'))target=saved;}catch(err){}
  showTarget();await goTo(target);
  if(!project||project.target!==target)await load();else{info_();queueProps();previewSeason();T.drawMap();}
  if(target==='combat')zn('status');
  status(`Seasons · ${info.targets[target].label}: fly somewhere, pick a tool or a prop and click the ground. Save keeps this version; ${target==='kotk'?'Build & install puts it in KotK':'Install puts it in combat training'}.`);}
 catch(err){status(err.message,true);}}
function closeSeason(){if(!active)return;active=false;T.setSeason(null);if(tool)setTool(tool);propActor=null;first=null;cursor=null;$('tabSeason').hidden=true;$('tabSeasonBtn').classList.remove('on');$('tabSeasonBtn').setAttribute('aria-selected','false');}
const exploreClick=$('tabExploreBtn').onclick,createClick=$('tabCreateBtn').onclick;
$('tabExploreBtn').onclick=()=>{closeSeason();exploreClick();};
$('tabCreateBtn').onclick=()=>{closeSeason();createClick();};
$('tabSeasonBtn').onclick=openSeason;
$('snTarget').addEventListener('click',async e=>{const b=e.target.closest('[data-target]');if(!b||b.dataset.target===target||busy)return;
 if(dirty&&!confirm('This version has unsaved changes. Switch anyway?'))return;
 target=b.dataset.target;try{localStorage.setItem('terrain.season.target',target);}catch(err){}
 project=null;propSets.forEach(T.freeSet);propSets=[];showTarget();
 try{await goTo(target);await load();if(target==='combat')zn('status');status(`Seasons · ${info.targets[target].label}.`);}catch(err){status(err.message,true);}});
$('snVersion').onchange=async()=>{if(dirty&&!confirm('This version has unsaved changes. Open another anyway?')){versions();return;}
 try{await load($('snVersion').value);status(`Opened ${project.name}.`);}catch(err){status(err.message,true);}};
$('snTheme').addEventListener('click',e=>{const b=e.target.closest('[data-theme]');if(!b||!project||b.dataset.theme===project.theme)return;
 project.theme=b.dataset.theme;const def=b.dataset.theme==='halloween'
  ?{snowfall:'off',bats:'normal',start_temp:55,end_temp:48,gather_minutes:0,fog:.7,overcast:.9}:{snowfall:'steady',bats:'off',start_temp:38,end_temp:27,gather_minutes:20,fog:.35,overcast:.75};
 Object.assign(project.snow,def);project.lighting.mood=b.dataset.theme==='halloween'?'spooky':'frosty';
 toControls(project);dirty=true;propActor=null;renderProps();previewSeason();info_();status(`Now ${info.themes[project.theme]}. Weather, mood and colours changed to suit; your decorations stay.`);});

// ------------------------------------------------------------ versions
async function save(){fromControls();const d=await post('/api/terrain/season',{target,project});project=d.project;info.versions=d.versions;dirty=false;versions();info_();return d;}
$('snSave').onclick=async()=>{try{const d=await save();status(`Saved "${project.name}": ${d.decor} decorations and props.`);}catch(err){status('Save failed: '+err.message,true);}};
$('snSaveAs').onclick=async()=>{const name=prompt('Save as a new version called:',`${project.name} copy`);if(!name)return;$('snName').value=name.trim().slice(0,60);
 try{const d=await save();status(`Saved as "${project.name}".`);}catch(err){status('Save failed: '+err.message,true);}};
$('snNew').onclick=async()=>{if(dirty&&!confirm('This version has unsaved changes. Start a new one anyway?'))return;
 const theme=project?.theme||'christmas',name=prompt(`Name the new ${info.themes[theme]} version:`,`${info.themes[theme]} ${new Date().getFullYear()}`);if(!name)return;
 try{const d=await post('/api/terrain/season/new',{target,theme,name});project=d.project;toControls(project);dirty=true;propSets.forEach(T.freeSet);propSets=[];info_();previewSeason();T.drawMap();
  status(`New ${info.themes[theme]} version "${project.name}". Decorate it, then Save.`);}catch(err){status(err.message,true);}};
$('snDelete').onclick=async()=>{const slug=$('snVersion').value;if(!slug||!confirm(`Delete the version "${$('snVersion').selectedOptions[0].textContent.trim()}"? This cannot be undone.`))return;
 try{const d=await post('/api/terrain/season/delete',{target,slug});info.versions=d.versions;project=null;await load();status('Deleted.');}catch(err){status(err.message,true);}};

// ------------------------------------------------------------ KotK: build and install
$('snBuild').onclick=async()=>{if(busy)return;busy=true;$('snBuild').disabled=true;
 try{fromControls();status(`Building "${project.name}" for KotK…`);const d=await post('/api/terrain/season/build',{project,install:$('snInstall').checked});dirty=false;
  const r=d.report;info.status=d.status;stateLine();
  info_(`Built ${d.packs.length} packs, ${(d.bytes/1048576).toFixed(1)} MB: ${r.decor} lights (${r.bulbs.toLocaleString()} bulbs, ${r.real_lights} real lights), ${r.campfires||0} fires, ${r.candles||0} candles, ${r.bats||0} bat swarms, ${r.props||0} props, ${r.fireworks||0} fireworks spots`+
   d.packs.map(p=>`<br>· <b>${p.pack}</b> ${p.feature}: ${p.files} files, ${(p.bytes/1048576).toFixed(1)} MB${p.searched_first?'':' <b>(warning: not searched before the shipped copies)</b>'}`).join('')+
   `${r.warnings.length?`<br>${r.warnings.join('<br>')}`:''}`);
  const v=await api('/api/terrain/season?target=kotk&version='+encodeURIComponent(slugOf(project.name)));info.versions=v.versions;versions();
  status(d.installed?`"${project.name}" installed in KotK. Restart the launcher's servers and the game.`:`Built; not installed (the packs are in ${d.built}).`);}
 catch(err){status('Build failed: '+err.message,true);}finally{busy=false;$('snBuild').disabled=false;}};
$('snRemove').onclick=async()=>{if(!confirm('Uninstall the season from the KotK client and the launcher\'s server? Your versions stay saved.'))return;
 try{const d=await post('/api/terrain/season/uninstall',{});info.status={installed:false};stateLine();status(d.removed.length?`Removed ${d.removed.length} file${d.removed.length===1?'':'s'}.`:'Nothing was installed.');}catch(err){status(err.message,true);}};

// ------------------------------------------------------------ automatic decorations
async function decorate(around){if(busy)return;busy=true;
 try{status('Finding street lamps, trees and towns…');const t=T.cam.target,bounds=around?[t[0]-1000,t[2]-1000,t[0]+1000,t[2]+1000]:null;
  const d=await post('/api/terrain/season/decorate',{target,bounds,options:{streets:$('adStreets').checked,trees:$('adTrees').checked,towns:$('adTowns').checked,fences:$('adFences').checked,
   campfires:$('adCampfires').checked,fireworks:$('adFireworks').checked,max:+$('adMax').value,scheme:$('snScheme').value,twinkle:$('snTwinkle').checked}});
  const inRegion=p=>!bounds||(p[0]>=bounds[0]&&p[0]<bounds[2]&&p[2]>=bounds[1]&&p[2]<bounds[3]);
  project.decor=project.decor.filter(x=>!x.auto||!inRegion(x.a||x.at)).concat(d.decor);dirty=true;info_();T.drawMap();
  status(`Added ${d.decor.length} decorations${around?' around the view':''}. Save to keep them.`);}
 catch(err){status(err.message,true);}finally{busy=false;}}
$('adView').onclick=()=>decorate(true);$('adAll').onclick=()=>decorate(false);
$('adClearAuto').onclick=()=>{if(!project)return;const n=project.decor.length;project.decor=project.decor.filter(d=>!d.auto);dirty=true;info_();T.drawMap();status(`Cleared ${n-project.decor.length} automatic decorations.`);};
$('adClearAll').onclick=()=>{if(!project||!project.decor.length||!confirm(`Remove all ${project.decor.length} decorations and props from this version?`))return;project.decor=[];queueProps();dirty=true;info_();T.drawMap();status('All cleared.');};
setInterval(()=>{if(active&&project)info_();},1500);

// ------------------------------------------------------------ Z1BR (new): the combat training zone
let zs=null;
function znState(extra){$('znState').innerHTML=(zs&&zs.installed?`<b>Installed:</b> ${zs.version||'Christmas'} (${zs.theme||'christmas'}).`:'No season installed in combat training.')+(extra?`<br>${extra}`:'');stateLine();}
async function zn(action){if(busy)return;busy=true;for(const id of ['znBuild','znInstall','znRemove'])$(id).disabled=true;
 try{if(action==='build'||action==='install'){fromControls();await save();
   status(action==='install'?`Installing "${project.name}" into combat training… (rebuilding the client's game files)`:`Building "${project.name}" for combat training into season/preview…`);}
  else if(action==='uninstall')status('Removing the season from combat training…');
  const d=await post('/api/terrain/season/z1br-new',action==='status'||action==='uninstall'?{action}:{action,project});
  if(action==='build'||action==='install'){const r=d.report;zs=d.status;
   znState(`${action==='build'?'Built (not installed)':'Installed'} "${d.version}": ${r.decor} lights (${r.bulbs.toLocaleString()} bulbs), ${r.campfires||0} fires, ${r.candles||0} candles, ${r.bats||0} bat swarms, ${r.props||0} props, ${r.fireworks||0} fireworks spots, ${(r.ground_textures||[]).length} ground types and ${(r.flora_textures||[]).length} grass textures${r.trees?`, ${r.trees} trees`:''}.`);
   status(action==='install'?`"${d.version}" is in combat training. Start it with Start-Z1BR-New.bat --combat.`:`Built "${d.version}" into the client's season/preview folder; nothing in the client changed.`);}
  else if(action==='uninstall'){zs=d.status;znState();status(`Removed from combat training: ${d.removed.length} item(s).`);}
  else{zs=d;znState();}}
 catch(err){status('Combat training: '+err.message,true);}finally{busy=false;for(const id of ['znBuild','znInstall','znRemove'])$(id).disabled=false;}}
$('znBuild').onclick=()=>zn('build');
$('znInstall').onclick=()=>{if(confirm(`Install "${$('snName').value}" into combat training? Close the game first: the client's game files are rebuilt.`))zn('install');};
$('znRemove').onclick=()=>{if(confirm('Remove the season from combat training? (game closed)'))zn('uninstall');};
})();
