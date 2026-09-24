import {Viewer} from '/studio/viewer.js';
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let source='studio3', kind='skins', sources=[], models=[], skins=[], shown=60;
let selected=null, report=null, generation=0, catalogGeneration=0, busy=false, token='', viewer;
const label=m=>m.kind==='skin'?m.label.replace(/ · (Male|Female|Unisex)$/,''):m.label;
const iconUrl=m=>'/api/skin/texture?'+new URLSearchParams({name:m.icon,max:128,source});
async function api(path,body){
  const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json','X-Studio-Token':token},body:JSON.stringify(body)}:{});
  const data=await r.json();if(!r.ok)throw Error(data.error||r.statusText);return data;
}
function error(e){$('toast').textContent=e.message||String(e);$('toast').hidden=false;}
// A vehicle skin is a shader group the server hands to a vehicle. It has no model, item class or
// equip slot of its own, so there is nothing for Skin Maker to build: look, and take the textures.
const viewOnly=()=>!!selected?.vehicle;
function actions(){for(const id of ['edit','restore','package','texture-png','textures'])$(id).disabled=busy||!report?.ready||!token||(viewOnly()&&['edit','restore','package'].includes(id));
  $('vehicle-note').hidden=!viewOnly();for(const el of document.querySelectorAll('.action-hint,.runtime,#export-options'))el.hidden=viewOnly();}
function body(){return{source,actor:selected.id,baseItem:$('base').value,name:$('name').value.trim()};}
function renderSources(){
  $('sources').innerHTML=sources.map(s=>`<button class="source ${s.id===source?'on':''}" data-source="${s.id}" aria-pressed="${s.id===source}"><b>${esc(s.label)}</b><i>${s.id==='client'?'Current game':s.id==='studio3'?'Old skins':'Earlier build'}</i><small>${s.available?'Browse local skins and models':'Set source folder to connect'}</small></button>`).join('');
  $('sources').querySelectorAll('button').forEach(b=>b.onclick=()=>{if(!busy)openSource(b.dataset.source);});
}
function groupedSkins(rows){
  const groups=new Map();
  for(const m of rows.filter(m=>m.kind==='skin')){
    const key=m.itemId||m.id;
    if(!groups.has(key))groups.set(key,{...m,label:label(m),variants:[]});
    groups.get(key).variants.push(m);
  }
  return [...groups.values()].sort((a,b)=>a.label.localeCompare(b.label));
}
function browseRows(){return kind==='skins'?skins:models.filter(m=>m.kind!=='skin');}
function filtered(){
  const q=$('search').value.toLowerCase().trim(),cat=$('category').value;
  return browseRows().filter(m=>(!cat||m.category===cat)&&`${m.label} ${m.name} ${(m.tags||[]).join(' ')}`.toLowerCase().includes(q));
}
function setKind(value){
  kind=value;shown=60;
  document.querySelectorAll('[data-kind]').forEach(b=>{b.classList.toggle('on',b.dataset.kind===kind);b.setAttribute('aria-pressed',b.dataset.kind===kind);});
  $('skin-count').textContent=skins.length.toLocaleString();
  $('model-count').textContent=models.filter(m=>m.kind!=='skin').length.toLocaleString();
  $('search').placeholder=kind==='skins'?'Search Mercenary, Showdown, Offroader…':'Search M16, helmet, backpack…';
  $('category').innerHTML='<option value="">All categories</option>'+[...new Set(browseRows().map(m=>m.category).filter(Boolean))].sort().map(c=>`<option>${esc(c)}</option>`).join('');
  render();
}
function render(){
  const rows=filtered();
  $('count').textContent=`${rows.length.toLocaleString()} ${kind==='skins'?'named skins':'models'} · ${sources.find(s=>s.id===source)?.label||source}`;
  $('list').innerHTML=rows.slice(0,shown).map(m=>`<button class="model ${selected&&(selected.id===m.id||m.variants?.some(v=>v.id===selected.id))?'on':''}" data-id="${esc(m.id)}"><span class="thumb">${m.icon?`<img loading="lazy" src="${esc(iconUrl(m))}" alt="">`:'3D'}</span><span class="label"><strong>${esc(label(m))}</strong><small>${m.kind==='skin'?esc(m.category)+(m.vehicle?' · '+esc(m.vehicle):'')+(new Set(m.variants?.map(v=>v.name)).size>1?' · body fits available':''):esc(m.name)}</small></span></button>`).join('')||`<div class="empty">No matching ${kind==='skins'?'named skins':'models'}. Try another search or game source.${kind==='skins'?' The Models tab also contains assets without named skin data.':''}</div>`;
  $('more').hidden=rows.length<=shown;
  $('list').querySelectorAll('button').forEach(b=>b.onclick=()=>select(models.find(m=>m.id===b.dataset.id)));
  $('list').querySelectorAll('img').forEach(im=>im.onerror=()=>{im.parentElement.textContent='Skin';});
}
async function openSource(id){
  const request=++catalogGeneration;++generation;
  source=id;models=[];skins=[];selected=null;report=null;shown=60;viewer?.clear();actions();renderSources();
  $('checks').innerHTML='';$('stats').innerHTML='';$('download').hidden=true;$('result').textContent='';$('selected-icon').hidden=true;$('fit-field').hidden=true;
  $('status').textContent='Reading this game’s skin library…';$('status').className='status';$('stage-message').textContent='Reading skins and models from this game build…';$('list').innerHTML='';$('count').textContent='Indexing archives…';
  $('folder').value=sources.find(s=>s.id===source)?.root||'';$('configure').disabled=source==='client';$('folder-note').textContent=source==='client'?'Current client comes from the hub launcher.':'Accepts a folder containing .pack, .pack2 or both.';
  try{
    const data=await api('/api/imports/catalog?source='+source);if(request!==catalogGeneration)return;
    models=data.models;skins=groupedSkins(models);
    const query=new URLSearchParams(location.search);
    const requested=(!query.has('source')||query.get('source')===source)&&models.find(m=>m.name===query.get('actor')||m.id===query.get('actor'));
    setKind(requested?(requested.kind==='skin'?'skins':'models'):kind);
    const first=requested||filtered().find(m=>m.label==='Mercenary AR-15')||filtered()[0];
    if(first)await select(first,false,true);else{$('stage-message').textContent='No matches. Try the Models tab or another search.';$('status').textContent='Select a skin or model to continue.';}
  }catch(e){if(request!==catalogGeneration)return;$('status').textContent=e.message;$('status').className='status bad';$('stage-message').textContent='Open Source folders above to choose the Assets folder.';$('count').textContent='Source unavailable';}
}
function showReport(r){
  report=r;actions();$('status').className='status '+(r.ready?'good':'bad');
  $('status').textContent=r.ready?(r.sharedTextures?.length?'✓ Ready · '+r.sharedTextures.length+' shared texture(s) supplied by Current Z1BR':(viewOnly()?'✓ Original files found · ready to view and extract':'✓ Original files found · ready to edit')):`Cannot import yet: ${r.missing.length?'missing '+r.missing.map(x=>x.name).slice(0,2).join(', '):(r.errors[0]||'see compatibility report')}`;
  const n=(label,value)=>`<div class="check"><span>${label}</span><b>${value}</b></div>`;
  $('checks').innerHTML=n('Source files',r.files.length)+(r.appearances?.length?n('Appearance groups',r.appearances.length):'')+n('Views / body fits',Object.keys(r.actors).length)+n('Data',`${(r.bytes/1048576).toFixed(1)} MB`);
  $('file-report').innerHTML=[...r.errors,...r.missing.map(x=>'Missing: '+x.name),...r.warnings].map(x=>`<p>${esc(x)}</p>`).join('')+(r.sharedTextures||[]).map(x=>`<p>Shared texture: <b>${esc(x.name)}</b><br>${esc(x.sourcePack)}</p>`).join('')+r.externalDependencies.map(x=>`<p>External runtime reference: ${esc(x.name)}</p>`).join('')+r.files.map(f=>`<div class="file"><b>${esc(f.name)}</b>${f.clientMatch==='different'?'Different from current client · private copy':f.preservedBytes?'Original bytes preserved':'References updated; geometry preserved'}<br>→ ${esc(f.output)}</div>`).join('');
}
async function select(m,keepName=false,fromSource=false){
  if((busy&&!fromSource)||!m)return;
  const request=++generation;selected=m;report=null;actions();render();
  $('download').hidden=true;$('result').textContent='';$('toast').hidden=true;
  $('title').textContent=label(m);$('filename').textContent=m.name;
  $('selected-name').textContent=label(m);$('selected-source').textContent=sources.find(s=>s.id===source)?.label||source;
  $('selected-icon').hidden=!m.icon;if(m.icon)$('selected-icon').src=iconUrl(m);
  const variants=skins.find(s=>s.variants.some(v=>v.id===m.id))?.variants||[];
  $('fit-field').hidden=new Set(variants.map(v=>v.name)).size<2;
  $('fit').innerHTML=variants.map(v=>`<option value="${esc(v.id)}">${esc(v.gender||v.label)} · ${esc(v.name)}</option>`).join('');$('fit').value=m.id;
  if(!keepName)$('name').value=label(m)+' Custom';
  $('preview-notes').hidden=true;$('status').className='status';$('status').textContent='Checking this skin’s models and textures…';$('checks').innerHTML='';$('file-report').innerHTML='';$('stage-message').textContent='Loading original skin…';viewer?.clear();
  const args={source,actor:m.id};
  const results=await Promise.allSettled([
    api('/api/imports/preview?'+new URLSearchParams(args)).then(async d=>{if(request!==generation)return;await viewer.load(d.meshes);if(request!==generation)return;viewer.distance=2.7;viewer.draw();$('stage-message').textContent='';$('texture-mesh-field').hidden=d.meshes.length<2;$('texture-mesh').innerHTML=d.meshes.map((mesh,i)=>`<option value="${i}">Material ${i+1}${mesh.skin?(mesh.skin.applied?' · wears the skin':' · unchanged'):''}</option>`).join('');const worn=d.meshes.findIndex(mesh=>mesh.skin?.applied);if(worn>0)$('texture-mesh').value=String(worn);const notes=(d.warnings||[]);$('preview-notes').hidden=!notes.length;$('preview-note-count').textContent=notes.length;$('preview-note-list').innerHTML=notes.map(x=>`<p>${esc(x)}</p>`).join('');$('stats').innerHTML=['vertices','triangles','meshes','bones'].map(k=>`<div><b>${d.summary[k].toLocaleString()}</b><span>${k}</span></div>`).join('');}),
    api('/api/imports/inspect',args).then(r=>{if(request===generation)showReport(r);})
  ]);
  if(request!==generation)return;
  results.forEach((r,i)=>{if(r.status==='rejected'){if(i===0)$('stage-message').textContent='Preview unavailable: '+r.reason.message;else{$('status').className='status bad';$('status').textContent=r.reason.message;}}});
}
$('selected-icon').onerror=()=>{$('selected-icon').hidden=true;};
$('fit').onchange=()=>select(models.find(m=>m.id===$('fit').value),true);
document.querySelectorAll('[data-kind]').forEach(b=>b.onclick=()=>{if(!busy)setKind(b.dataset.kind);});
$('search').oninput=()=>{shown=60;render();};$('category').onchange=()=>{shown=60;render();};$('more').onclick=()=>{shown+=60;render();};
document.querySelectorAll('[data-q]').forEach(b=>b.onclick=async()=>{if(busy)return;$('search').value=b.dataset.q;$('category').value='';shown=60;
  const wanted=b.dataset.source;
  if(wanted&&wanted!==source&&sources.find(s=>s.id===wanted)?.available){kind='skins';await openSource(wanted);return;}
  if(b.dataset.source&&kind!=='skins'){setKind('skins');return;}
  render();});$('reset').onclick=()=>viewer?.reset();
async function operation(action){if(busy)return;busy=true;actions();$('toast').hidden=true;try{await action();}catch(e){error(e);$('result').textContent='Could not finish. Your source files have not changed.';}finally{busy=false;actions();}}
async function openDraft(edit){
  $('result').textContent='Preparing your skin and opening the editor…';
  const r=await api('/api/imports/draft',body());
  if(!edit&&r.skin.name.endsWith(' Custom'))r.skin.name=r.skin.name.slice(0,-7)+' Original';
  const payload={type:'native-draft',skin:r.skin,edit};
  if(parent!==window)parent.postMessage(payload,location.origin);
  else{sessionStorage.setItem('native-import-draft',JSON.stringify(payload));location.href='/?tool=skin';}
}
$('edit').onclick=()=>operation(()=>openDraft(true));
$('restore').onclick=()=>operation(()=>openDraft(false));
$('texture-png').onclick=()=>operation(async()=>{
  $('result').textContent=viewOnly()?'Assembling the skin at its original texture resolution. A vehicle body is a large map: this can take a few minutes…':'Assembling the skin at its original texture resolution…';
  const r=await fetch('/api/imports/texture-png?'+new URLSearchParams({source,actor:selected.id,mesh:$('texture-mesh').value||'0'}));
  if(!r.ok)throw Error((await r.json()).error||'Texture export failed');
  const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download=label(selected).replace(/[^a-z0-9_-]+/gi,'_')+'-colour.png';a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
  $('result').textContent='PNG downloaded. Keep its size and UV layout, then import your edited file with Apply my texture.';
});
$('textures').onclick=()=>operation(async()=>{
  $('result').textContent='Extracting full-resolution skin textures and editable layers…';
  const r=await api('/api/imports/textures',body());
  const a=document.createElement('a');a.href=r.download;a.download='native-skin-textures.zip';a.click();
  $('result').textContent='Texture package saved to '+r.folder;
});
$('package').onclick=()=>operation(async()=>{$('result').textContent='Writing .pack2 and verifying the archive…';const r=await api('/api/imports/package',body());$('download').href=r.download;$('download').download='native-import.zip';$('download').hidden=false;$('result').textContent='Archive verified. Saved to '+r.folder;});
$('configure').onclick=()=>operation(async()=>{const r=await api('/api/imports/configure',{source,root:$('folder').value});sources=r.sources;await openSource(source);});
try{
  viewer=new Viewer($('preview'));sources=(await api('/api/imports/sources')).sources;
  const q=new URLSearchParams(location.search);if(sources.some(x=>x.id===q.get('source')))source=q.get('source');if(q.get('kind')==='models')kind='models';
  // Open on a source this PC actually has: Just Survive first, then the KotK depot, then the current game.
  if(!sources.find(x=>x.id===source)?.available)source=['studio3','studio2','client'].find(id=>sources.find(x=>x.id===id)?.available)||source;
  const boot=api('/api/imports/options').then(d=>{token=d.studio_token;actions();const rows=d.weapons.filter(w=>!w.is_skin);$('base').innerHTML='<option value="">Choose later — edit only</option>'+rows.map(w=>`<option value="${esc(w.item_id)}">${esc(w.label)}</option>`).join('');});
  await openSource(source);await boot;
}catch(e){error(e);}
