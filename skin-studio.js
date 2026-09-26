/* Layer editor: PNG-backed documents, shared blend equations with skin_layers.py. */
'use strict';
window.SkinStudio=(()=>{
 const b64=(value,Type)=>{const raw=atob(value),bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));return new Type(bytes.buffer);};
 const q=id=>document.getElementById(id), panel=document.createElement('div');panel.id='ss-panel';panel.setAttribute('aria-label','Material layers and model import');
 panel.innerHTML=`<div class="ss-label">SKIN STUDIO / LOCAL WORKSPACE</div><h2>Materials & layers</h2>
 <label class="ss-field">Material<select id="ss-material" aria-label="Active material"></select></label>
 <div class="ss-row"><label><input id="ss-isolate" type="checkbox"> Isolate material</label><button id="ss-init" class="primary">Start layers</button></div>
 <div id="ss-status" role="status" aria-live="polite">Choose a skin, then start layers on its original texture.</div>
 <div class="ss-row ss-add-row"><button id="ss-new" class="primary" title="Add a transparent paint layer (Ctrl+Shift+N)">+ New layer</button><button id="ss-fill" title="Add a solid colour fill layer">+ Colour</button><button id="ss-image" title="Import artwork as a separate image layer">+ Image</button><button id="ss-decal-filebtn">Place PNG on model</button><input id="ss-decal-file" type="file" accept="image/png,image/webp,image/jpeg" hidden><input id="ss-file" type="file" accept=".dds,image/*" hidden></div>
 <div class="ss-stack-heading"><b>Layers</b><span id="ss-count"></span></div><div id="ss-corrections" hidden></div><div id="ss-layers" role="group" aria-label="Layer stack, top layer first"></div><p id="ss-layer-help" class="ss-help">Choose a layer to edit. Drag rows to reorder; Up and Down buttons also move the selected layer.</p><div id="ss-history"><button id="ss-undo" title="Ctrl+Z">Undo</button><button id="ss-redo" title="Ctrl+Shift+Z">Redo</button></div>
 <div id="ss-layerprops" hidden>
 <label class="ss-field">Layer name<input id="ss-layername" type="text" maxlength="80"></label>
 <div class="ss-row"><label for="ss-blend">Blend</label><select id="ss-blend"><option value="normal">Normal</option><option value="multiply">Multiply</option><option value="overlay">Overlay</option><option value="screen">Screen</option><option value="darken">Darken</option><option value="lighten">Lighten</option><option value="softlight">Soft light</option><option value="difference">Difference</option></select><input id="ss-color" type="color" aria-label="Layer colour"></div>
 <label class="ss-field">Opacity <output id="ss-opacity-label">100%</output><input id="ss-opacity" type="range" min="0" max="100" value="100"></label>
 <div class="ss-row"><button id="ss-up" aria-label="Move layer up">↑ Up</button><button id="ss-down" aria-label="Move layer down">↓ Down</button><button id="ss-duplicate">Duplicate</button><button id="ss-delete">Delete</button></div>
 <h3>Layer mask</h3><p class="ss-help">Select a weapon part in 3D or draw a selection on the UV map. Masks keep paint inside that area.</p>
 <div class="ss-row"><button id="ss-mask">Use selection</button><button id="ss-maskclear">Clear mask</button><button id="ss-invert">Invert mask</button></div>
 <details id="ss-decal-props" open hidden><summary>Decal on model</summary><p class="ss-help">Drag on the model with Move decal selected. Size and angle use the captured placement view. Shared UVs reuse the artwork.</p><button id="ss-decal-move">Move on model</button><label class="ss-field">Size (% of view width)<input id="ss-decal-size" type="number" min="1" max="150" step="1"></label><label class="ss-field">Horizontal position %<input id="ss-decal-x" type="number" min="0" max="100" step="1"></label><label class="ss-field">Vertical position %<input id="ss-decal-y" type="number" min="0" max="100" step="1"></label><label class="ss-field">Angle °<input id="ss-decal-angle" type="number" min="-360" max="360" step="1"></label><label class="ss-field">Colour tint<input id="ss-decal-tint" type="color" value="#ffffff"></label><label class="ss-field"><input id="ss-decal-protect" type="checkbox" checked> Protect raised details</label><button id="ss-decal-apply">Apply decal changes</button><p class="ss-help">Artwork sits above your colour corrections while retaining the model’s lighting and normal detail.</p></details><details id="ss-transform"><summary>Image placement</summary><label class="ss-field">Scale %<input id="ss-scale" type="number" min="1" max="800" value="100"></label><label class="ss-field">Rotate °<input id="ss-rotation" type="number" min="-360" max="360" value="0"></label><label class="ss-field">Horizontal offset %<input id="ss-x" type="number" min="-200" max="200" value="0"></label><label class="ss-field">Vertical offset %<input id="ss-y" type="number" min="-200" max="200" value="0"></label><button id="ss-place">Apply placement</button></details>
 </div>
 <details open><summary>Texture & UV export</summary><p class="ss-help">Full-resolution colour map and matching UV guide for the active material. Layer documents stay editable when you save.</p><div class="ss-row"><button id="ss-png">Colour PNG</button><button id="ss-uvexport">UV guide</button><button id="ss-json">Layers file</button></div><button id="ss-loadjson">Import layers file</button><input id="ss-jsonfile" type="file" accept=".json" hidden></details>
 <details><summary>Import your own 3D model</summary><p class="ss-help">Reshape this weapon or helmet in your own modelling tool. Export the donor OBJ, edit it in Blender and import it back: the original rig, bones and materials are kept, and your vertices take their bone weights from the donor vertex nearest each one. Import a triangulated, UV-unwrapped, single-material OBJ in metres, Y up, aligned with the donor. New shapes that reach further from the donor than the transfer distance below are refused, so raise it for a longer magazine or a taller sight.</p><div class="ss-row"><button id="ss-donor">Export donor OBJ</button><button id="ss-import">Import my OBJ</button><input id="ss-obj" type="file" accept=".obj" hidden></div><label class="ss-field">Maximum rig transfer distance (metres)<input id="ss-distance" type="number" min="0.001" max="0.5" step="0.01" value="0.15"></label><pre id="ss-modelreport">No custom geometry in this view.</pre><button id="ss-modelremove" hidden>Restore donor geometry</button><p class="ss-help">Supports a donor of one mesh and one draw, which covers most weapons and helmets but not those with a separate scope lens. Each view (first person, third person, on the ground) needs its own import. Weapons need a grip/reload check; helmets need a head/neck fit check in game.</p></details>
 <div class="ss-foot">Save keeps your layers and imported geometry. Build pack compiles textures and private native assets. This preview does not validate in-game animations.</div>`;
 q('sm').append(panel);
 const quick=document.createElement('div');quick.id='ss-quickprops';quick.hidden=true;
 q('ss-layers').previousElementSibling.before(quick);
 quick.append(q('ss-blend').parentElement,q('ss-opacity').closest('.ss-field'));
 const bar=document.createElement('div');bar.id='ss-workbar';bar.innerHTML=`<button id="ss-3d">3D</button><button id="ss-split" class="on">3D + UV</button><button id="ss-uvonly">UV</button><span style="flex:1"></span><button data-camera="front">Front</button><button data-camera="back">Back</button><button data-camera="left">Left</button><button data-camera="right">Right</button><button data-camera="top">Top</button><button data-camera="bottom">Bottom</button><button id="ss-fit">Fit</button><button id="ss-pieces">Find all parts</button><label title="Continuous object-space preview. Game exports retain original UV animation."><input id="ss-flow" type="checkbox"> Same flow (preview)</label><label>Tool <select id="ss-tool"><option value="paint">Paint layer</option><option value="rubber">Erase layer</option><option value="part" selected>Select part</option><option value="patch">Correct part colour</option><option value="decal">Move decal on model</option><option value="pen">Pen selection</option><option value="brush">Mask brush</option><option value="erase">Mask eraser</option></select></label><label>Paint <input id="ss-ink" type="color" value="#ef9f50" aria-label="Brush colour"></label><label>Size <input id="ss-brushsize" type="range" min="1" max="200" value="30" aria-label="Brush size in texture pixels"></label><button id="ss-closepath">Close path</button><button id="ss-clearsel">Clear selection</button><label><input id="ss-wire" type="checkbox" checked> UV edges</label>`;
 q('smprev').insertBefore(bar,q('viewwrap'));q('smprev').classList.add('ss-split');
 const wrap=document.createElement('div');wrap.id='ss-uvwrap';wrap.innerHTML='<canvas id="ss-uv" tabindex="0" aria-label="UV texture editor. Pen: click points, drag curve handles, Enter closes, Escape cancels. Plus and minus zoom; arrows move the last point. Space drag pans."></canvas><div id="ss-uvhint">Start layers to edit · wheel to zoom · Space-drag to pan</div><div id="ss-loading" hidden>Preparing full-resolution material…</div>';q('viewwrap').after(wrap);
 q('ss-flow').onchange=e=>{q('fin_flow').checked=e.target.checked;q('fin_flow').onchange(e);};
 const cv=q('ss-uv'),cx=cv.getContext('2d');let model=null, material='',active=null,token=0,renderToken=0,canvas=null,baseImage=null,selection=null,points=[],history=[],future=[],key='',zoom=1,pan=[0,0],frame=null,drag=null,space=false,partMap=null;
 let lastDraft=null,busy=false,loadEpoch=0,draggedLayer=null;
 const cache=new Map(),rgbaCache=new Map();
 const PAINTS=['paint','rubber'],MASKS=['brush','erase','pen'];
 const make=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
 const doc=()=>cur?.native_import?null:cur?.layer_documents?.[material];const layer=()=>doc()?.layers?.find(l=>l.id===active);
 function requireDoc(){const d=doc();if(busy||!model||!d)throw Error("Prepare layers for this material first. Click Start layers, or wait for the model to finish loading.");return d;}
 function requireLayer(){requireDoc();const l=layer();if(!l)throw Error("Choose a layer first, or click + New layer.");return l;}
 function beginLoad(){busy=true;++loadEpoch;++token;++renderToken;drag=null;renderLayers();}
 function loadFailed(){busy=false;model=null;renderLayers();}
 function draftSaved(previous){if(lastDraft===previous)lastDraft=cur;renderLayers();render().catch(fail);}
 // Mirrored to the top bar: the layer panel is one tab of several, so its
 // status line alone left tool errors invisible.
 function status(text,error=false){q('ss-status').textContent=text;q('ss-status').classList.toggle('error',error);window.msg?.(text,error?'err':'');}
 function fail(e){status(e.message||String(e),true);}
 function remember(){history.push(JSON.stringify(cur.layer_documents||{}));if(history.length>16)history.shift();future=[];}
 function changed(){q('ss-status').classList.remove('error');q('ss-status').textContent='Unsaved changes · Save keeps this layer stack.';renderLayers();render().catch(fail);for(const f of hooks)try{f();}catch(e){console.warn(e);}}
 const hooks=[];   // LayerFX: re-derive the animation mask whenever the stack changes
 function pushLayer(l){const d=requireDoc();if(d.layers.length>=32)throw Error('A material supports up to 32 layers.');remember();const i=d.layers.findIndex(r=>r.id===active);const boundary=d.layers.findIndex(r=>r.after_paint);d.layers.splice(l.after_paint?d.layers.length:Math.min(i<0?d.layers.length:i+1,boundary<0?d.layers.length:boundary),0,l);active=l.id;changed();}
 async function readyDocument(){if(busy)throw Error('Wait for the material to finish loading.');if(!doc())await init();return requireDoc();}
 async function newPaintLayer(){const d=await readyDocument();pushLayer({id:crypto.randomUUID(),name:'Layer '+(d.layers.length+1),kind:'paint',color:'#ffffff',opacity:1,blend:'normal',visible:true,image:make(d.width,d.height).toDataURL()});q('ss-tool').value='paint';status('Transparent layer added. Paint on the UV map, or select a part to limit your strokes.');}
 function reorder(id,target){const d=requireDoc(),i=d.layers.findIndex(l=>l.id===id),j=d.layers.findIndex(l=>l.id===target);if(i<0||j<0||i===j)return;if(!!d.layers[i].after_paint!==!!d.layers[j].after_paint)throw Error('Decals stay above part corrections; reorder them within that group.');remember();const [l]=d.layers.splice(i,1);d.layers.splice(j,0,l);active=id;changed();}
 async function img(url){if(!cache.has(url))cache.set(url,loadImg(url));if(cache.size>64)cache.delete(cache.keys().next().value);return cache.get(url);}
 async function pixels(url){if(!rgbaCache.has(url)){const im=await img(url),c=make(im.width,im.height);c.getContext('2d').drawImage(im,0,0);rgbaCache.set(url,c.getContext('2d').getImageData(0,0,c.width,c.height));}if(rgbaCache.size>40)rgbaCache.delete(rgbaCache.keys().next().value);return rgbaCache.get(url);}
 function blend(base,top,opacity,mode){const ab=base[3]/255,at=top[3]/255*opacity,ao=at+ab*(1-at);if(!ao)return [0,0,0,0];const out=[];for(let k=0;k<3;k++){const b=base[k]/255,t=top[k]/255;let value=t;if(mode==='multiply')value=b*t;if(mode==='overlay')value=b<=.5?2*b*t:1-2*(1-b)*(1-t);if(mode==='screen')value=1-(1-b)*(1-t);if(mode==='darken')value=Math.min(b,t);if(mode==='lighten')value=Math.max(b,t);if(mode==='softlight')value=(1-2*t)*b*b+2*t*b;if(mode==='difference')value=Math.abs(b-t);out.push(Math.round(255*((1-at)*ab*b+(1-ab)*at*t+ab*at*value)/ao));}out.push(Math.round(ao*255));return out;}
 function workerComposite(){self.onmessage=e=>{try{const {base,layers}=e.data,out=base;for(const l of layers){if(l.visible===false)continue;for(let i=0;i<out.length;i+=4){const top=l.image?l.image.subarray(i,i+4):l.solid,opacity=l.opacity*(l.mask?l.mask[i+3]/255:1),ab=out[i+3]/255,at=top[3]/255*opacity,ao=at+ab*(1-at);if(!at)continue;if(!ao){out.fill(0,i,i+4);continue;}for(let k=0;k<3;k++){const b=out[i+k]/255,t=top[k]/255;let v=t;if(l.blend==='multiply')v=b*t;else if(l.blend==='overlay')v=b<=.5?2*b*t:1-2*(1-b)*(1-t);else if(l.blend==='screen')v=1-(1-b)*(1-t);else if(l.blend==='darken')v=Math.min(b,t);else if(l.blend==='lighten')v=Math.max(b,t);else if(l.blend==='softlight')v=(1-2*t)*b*b+2*t*b;else if(l.blend==='difference')v=Math.abs(b-t);out[i+k]=Math.round(255*((1-at)*ab*b+(1-ab)*at*t+ab*at*v)/ao);}out[i+3]=Math.round(255*ao);}}self.postMessage(out,[out.buffer]);}catch(ex){self.postMessage({error:ex.message});}};}
 const workerURL=URL.createObjectURL(new Blob(['('+workerComposite.toString()+')()'],{type:'text/javascript'}));
 async function flatten(d){
  const original=await pixels(d.base),post=d.layers.filter(l=>l.after_paint),ordinary=d.layers.filter(l=>!l.after_paint);
  async function composite(base,rows){const layers=[];for(const l of rows){if(l.visible===false||l.kind==='animation')continue;/* the animation plays over the colour map; it is not a pixel layer */layers.push({visible:true,blend:l.blend,opacity:l.opacity??1,image:l.image?new Uint8ClampedArray((await pixels(l.image)).data):null,mask:l.mask?new Uint8ClampedArray((await pixels(l.mask)).data):null,solid:[1,3,5].map(i=>parseInt((l.color||'#ffffff').slice(i,i+2),16)).concat(255)});}return new Promise((resolve,reject)=>{const worker=new Worker(workerURL);worker.onmessage=e=>{worker.terminate();e.data.error?reject(Error(e.data.error)):resolve(e.data);};worker.onerror=e=>{worker.terminate();reject(Error(e.message));};worker.postMessage({base:new Uint8ClampedArray(base),layers});});}
  let out=await composite(original.data,ordinary);
  if(post.length){
   if(cur.region_colors?.some(r=>r?.on)){
    if(!partMap)throw Error('Part corrections cannot be preserved until the part map finishes loading.');
    const w=original.width,h=original.height;
    for(let y=0;y<h;y++)for(let x=0;x<w;x++){const at=(Math.floor((y+.5)*partMap.height/h)*partMap.width+Math.floor((x+.5)*partMap.width/w))*4,p=partMap.data,id=model.indexMap?p[at]+256*p[at+1]:[0,1,2].find(k=>p[at+k]>127)+1,r=cur.region_colors[id-1];if(!r?.on)continue;const i=(y*w+x)*4,lum=[.3,.59,.11].reduce((n,v,k)=>n+Math.pow(Math.max(out[i+k]/255,1e-4),2.2)*v,0),shade=Math.min(1.25,.42+lum*1.15);for(let k=0;k<3;k++)out[i+k]=Math.round(Math.pow(Math.min(1,Math.pow(parseInt(r.color.slice(1+k*2,3+k*2),16)/255,2.2)*shade),1/2.2)*255);}
   }
   out=await composite(out,post);
  }
  const c=make(original.width,original.height);c.getContext('2d').putImageData(new ImageData(out,original.width,original.height),0,0);return c;
 }

 async function render(){const n=++renderToken,d=doc();if(!d){canvas=null;V.restoreLayerColors?.((model?.meshTextures||[]).flatMap((r,i)=>r.color?.toLowerCase()===material?[i]:[]));draw();return;}const c=await flatten(d);if(n!==renderToken||d!==doc()||busy)return;canvas=c;const ids=(model.meshTextures||[]).flatMap((m,i)=>m.color?.toLowerCase()===material?[i]:[]);V.setLayerColor(ids,c,d.layers.some(l=>l.after_paint));draw();}
 const KIND_NAME={gradient:'Gradient',pattern:'Pattern',animation:'Animation',texture:'Texture',decal:'Decal',colormap:'Colour map',paint:'Paint'},BLEND_NAME={normal:'Normal',multiply:'Multiply',overlay:'Overlay',screen:'Screen',darken:'Darken',lighten:'Lighten',softlight:'Soft light',difference:'Difference'};
 const KIND_ICON={gradient:'◐',pattern:'▦',animation:'✦',texture:'▤',decal:'◈',colormap:'◧'},KIND_TITLE={colormap:'Colour map (_C) over the base',gradient:'Gradient fill',pattern:'Pattern fill',animation:'Animated finish (plays where the layers above are transparent)',texture:'Tiled texture',decal:'Decal on model'};
 function renderLayers(){
  q('ss-flow').checked=!!cur?.flow_together;
  const d=doc(),l=layer(),usable=!!d&&!busy;
  q('sm').classList.toggle('ss-has-layers',!!d);
  q('ss-uvhint').textContent=d?'Paint on the UV map · select a part or pen area to restrict strokes · Space-drag pans':'Click + Add layer to prepare the original texture and begin';
  q('ss-count').textContent=d?d.layers.length+' / 32':'';
  const corrections=(cur?.region_colors||[]).filter(r=>r?.on).length;
  q('ss-corrections').hidden=!d||!corrections;
  q('ss-corrections').innerHTML=corrections?'<b>'+corrections+' part corrections preserved</b><small>Preserved under decals and above ordinary texture layers. Your original paint is still editable.</small><button id="ss-edit-corrections">Edit part colours</button>':'';
  if(q('ss-edit-corrections'))q('ss-edit-corrections').onclick=()=>{q('ss-legacy-paint').open=true;q('ss-tool').value='patch';q('ss-legacy-paint').scrollIntoView({block:'nearest'});};
  q('ss-layers').setAttribute('aria-busy',String(busy));
  q('ss-layers').innerHTML=d?d.layers.slice().reverse().map(r=>`<div class="ss-layer ${r.id===active?'active':''}" draggable="${!busy}" data-row="${esc(r.id)}"><button data-visible="${esc(r.id)}" aria-label="${r.visible!==false?'Hide':'Show'} ${esc(r.name)}" aria-pressed="${r.visible!==false}">${r.visible!==false?'◉':'○'}</button><button data-layer="${esc(r.id)}" aria-pressed="${r.id===active}" class="ss-layer-select"><canvas width="36" height="36" data-thumb="${esc(r.id)}" aria-hidden="true"></canvas><span>${esc(r.name)}<small>${esc(KIND_NAME[r.kind]||(r.image?'Pixels':'Colour'))} · ${esc(BLEND_NAME[r.blend||'normal']||r.blend)} · ${Math.round((r.opacity??1)*100)}%${r.mask?' · masked':''}</small></span></button><span class="ss-kind" title="${KIND_TITLE[r.kind]||(r.image?'Pixel layer':'Colour fill')}">${KIND_ICON[r.kind]||(r.image?'▧':'■')}</span></div>`).join('')+'<div class="ss-layer ss-background"><span aria-hidden="true">▣</span><span>Original texture<small>Locked base · '+d.width+' × '+d.height+'</small></span></div>':'<div class="ss-empty">Add a transparent layer to paint, a colour fill, or an image. Your original texture stays untouched underneath.</div>';
  q('ss-layers').querySelectorAll('[data-layer]').forEach(b=>{b.onclick=()=>{if(busy)return;active=b.dataset.layer;renderLayers();};b.ondblclick=()=>{active=b.dataset.layer;renderLayers();q('ss-layername').focus();q('ss-layername').select();};});
  q('ss-layers').querySelectorAll('[data-visible]').forEach(b=>b.onclick=()=>{if(busy||d!==doc())return;remember();const r=d.layers.find(r=>r.id===b.dataset.visible);r.visible=r.visible===false;changed();});
  q('ss-layers').querySelectorAll('[data-row]').forEach(row=>{row.ondragstart=e=>{if(busy){e.preventDefault();return;}draggedLayer=row.dataset.row;e.dataTransfer.setData('text/plain',draggedLayer);e.dataTransfer.effectAllowed='move';};row.ondragover=e=>{if(draggedLayer&&!busy){e.preventDefault();row.classList.add('ss-drop');}};row.ondragleave=()=>row.classList.remove('ss-drop');row.ondrop=e=>{e.preventDefault();row.classList.remove('ss-drop');if(d===doc()&&draggedLayer){try{reorder(draggedLayer,row.dataset.row);}catch(ex){fail(ex);}}draggedLayer=null;};row.ondragend=()=>{draggedLayer=null;q('ss-layers').querySelectorAll('.ss-drop').forEach(r=>r.classList.remove('ss-drop'));};});
  q('ss-layers').querySelectorAll('[data-thumb]').forEach(c=>{const r=d.layers.find(l=>l.id===c.dataset.thumb),ctx=c.getContext('2d');if(r.kind==='animation'){const g=ctx.createLinearGradient(0,0,36,36);g.addColorStop(0,'#3a1d6e');g.addColorStop(.5,'#e0569a');g.addColorStop(1,'#f0b429');ctx.fillStyle=g;ctx.fillRect(0,0,36,36);ctx.fillStyle='#fff';ctx.font='20px system-ui';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText('✦',18,19);}else if(r.image)img(r.image).then(im=>{if(c.isConnected)ctx.drawImage(im,0,0,36,36);}).catch(()=>{});else{ctx.fillStyle=r.color||'#ffffff';ctx.fillRect(0,0,36,36);}});
  q('ss-layerprops').hidden=!l;q('ss-quickprops').hidden=!l;
  for(const id of ['ss-new','ss-fill','ss-image','ss-decal-filebtn'])q(id).disabled=busy||!model||(d?.layers.length>=32);
  for(const id of ['ss-png','ss-json'])q(id).disabled=!usable;
  q('ss-init').textContent=busy?'Preparing…':d?'Layers ready':'Start layers';q('ss-init').disabled=busy||!!d||!model;
  q('ss-material').disabled=busy;q('ss-undo').disabled=busy||!history.length;q('ss-redo').disabled=busy||!future.length;
  panel.querySelectorAll('#ss-layerprops input,#ss-layerprops select,#ss-layerprops button,#ss-quickprops input,#ss-quickprops select').forEach(e=>e.disabled=!usable||!l);
  if(l){const i=d.layers.indexOf(l);q('ss-up').disabled=!usable||i===d.layers.length-1;q('ss-down').disabled=!usable||i===0;q('ss-duplicate').disabled=!usable||d.layers.length>=32;q('ss-maskclear').disabled=!usable||!l.mask;q('ss-layername').value=l.name;q('ss-blend').value=l.blend||'normal';q('ss-color').value=l.color||'#ffffff';q('ss-color').disabled=!!l.image||!usable;q('ss-opacity').value=Math.round((l.opacity??1)*100);q('ss-opacity-label').value=q('ss-opacity').value+'%';q('ss-transform').hidden=!l.source||!!l.decal;q('ss-decal-props').hidden=!l.decal;if(l.decal){q('ss-decal-size').value=Math.round(l.decal.size*100);q('ss-decal-x').value=+(l.decal.x*100).toFixed(2);q('ss-decal-y').value=+(l.decal.y*100).toFixed(2);q('ss-decal-angle').value=l.decal.angle;q('ss-decal-tint').value=l.decal.tint;q('ss-decal-protect').checked=l.decal.protect;}for(const k of ['scale','rotation','x','y'])q('ss-'+k).value=l.transform?.[k]??(k==='scale'?100:0);}
 }
 async function init(){
  if(busy)throw Error('Wait for the material to finish loading');
  if(!model)throw Error('Wait for the model to load');
  if(doc())return;
  const draft=cur,name=material,n=++token,epoch=loadEpoch,previousFx=V.S.fx;
  q('ss-loading').hidden=false;busy=true;renderLayers();
  try{
   if(!cur.layer_documents?.[name]){
    const mi=model.meshTextures.findIndex(m=>m.color?.toLowerCase()===name);
    if(mi<0)throw Error('No colour material selected');
    const upload=(cur.custom_textures||[]).find(t=>t.name===cur.base_color);
    const url=upload?customPreview(upload):'/api/imports/texture-png?source='+encodeURIComponent(cur.actor_source||'client')+'&actor='+encodeURIComponent(cur.source_catalogue_id||model.actor)+'&mesh='+mi;
    const im=await img(url);
    if(n!==token||draft!==cur||epoch!==loadEpoch)throw Error('Skin changed while preparing layers');
    if(im.width>4096||im.height>4096)throw Error('This texture exceeds the 4096-pixel editing limit; extract it for external editing.');
    const c=make(im.width,im.height);c.getContext('2d').drawImage(im,0,0);
    remember();cur.layer_documents??={};
    cur.layer_documents[name]={version:1,width:c.width,height:c.height,base:c.toDataURL('image/png'),source:cur.actor_source||'client',actor:model.actor,material:name,layers:[]};
   }
   // Layers edit the colour map. Existing part paint and animation flags remain
   // separate, editable settings applied by the preview and native exporter.
   // Baking then clearing these flags changed both paint and animation coverage.
   cur.native_import=false;q('f_mode').value='custom';renderWorkflow();
   V.S.fx=previousFx;q('v_fx').classList.toggle('on',previousFx);
   active=cur.layer_documents[name].layers.at(-1)?.id||null;selection=null;
   busy=false;renderLayers();await render();
   status('Layers ready. Your uploaded texture, part corrections and animation settings are preserved.');
  }finally{q('ss-loading').hidden=true;if(draft===cur&&epoch===loadEpoch){busy=false;renderLayers();}}
 }
 async function modelLoaded(m){const epoch=loadEpoch,draft=cur;model=m;const nextKey=(cur.actor_source||'client')+':'+m.actor;if(nextKey!==key||lastDraft!==cur){++token;history=[];future=[];selection=null;points=[];active=null;pan=[0,0];zoom=1;lastDraft=cur;}key=nextKey;const names=[...new Set((m.meshTextures||[]).map(x=>x.color).filter(Boolean))];material=names.find(n=>n.toLowerCase()===material)?.toLowerCase()||names[0]?.toLowerCase()||'';q('ss-material').innerHTML=names.map((n,i)=>`<option value="${esc(n.toLowerCase())}">${i+1} · ${esc(n)}</option>`).join('');q('ss-material').value=material;
 const edit=cur.model_edits?.[m.mesh];q('ss-modelremove').hidden=!edit;q('ss-modelreport').textContent=edit?'Custom mesh saved for '+m.mesh+'; weights require in-game validation.':'Donor: '+m.mesh+'\nOther views require separate geometry imports.';
 partMap=null;const mask=m.customIndex||m.indexMap||m.textures.paintmask;if(mask){try{let loaded;if(mask.startsWith('data:'))loaded=await pixels(mask);else{const response=await fetch('/api/skin/raw?name='+encodeURIComponent(mask)+'&max=2048&source='+encodeURIComponent(assetSource||'client'));if(!response.ok)throw Error('Cannot load '+mask);const decoded=decodeDDS(await response.arrayBuffer());loaded={width:decoded.w,height:decoded.h,data:decoded.data};}if(epoch!==loadEpoch||draft!==cur)return;partMap=loaded;}catch(e){status('Part mask unavailable: '+e.message,true);}}
 if(epoch!==loadEpoch||draft!==cur)return;
 for(const name of Object.keys(cur.native_import?{}:cur.layer_documents||{})){if(!names.some(n=>n.toLowerCase()===name))continue;const c=await flatten(cur.layer_documents[name]);if(epoch!==loadEpoch||draft!==cur)return;V.setLayerColor(m.meshTextures.flatMap((r,i)=>r.color?.toLowerCase()===name?[i]:[]),c,cur.layer_documents[name].layers.some(l=>l.after_paint));}
 window.HelmetControls?.refresh();busy=false;if(!layer())active=doc()?.layers.at(-1)?.id||null;renderLayers();await render();if(epoch!==loadEpoch||draft!==cur)return;isolate();const warning=m.appearanceNotes?.find(n=>n.includes('covers no texels')||n.includes('not reproduced'));if(warning&&!doc())status(warning,true);else if(partMap||!mask)status(doc()?'Choose a layer to edit, or add a new layer.':'Click + Add layer to start painting over the original texture.');}
 function isolate(){V.S.visibleMeshes=q('ss-isolate').checked?model?.meshTextures.flatMap((r,i)=>r.color?.toLowerCase()===material?[i]:[]):null;}
 function layout(){const w=cv.clientWidth,h=cv.clientHeight;const d=doc(),tw=d?.width||1024,th=d?.height||1024;const scale=Math.min((w-35)/tw,(h-40)/th)*zoom;return {w,h,tw,th,scale,x:(w-tw*scale)/2+pan[0],y:(h-th*scale)/2+pan[1]};}
 function coord(e){const box=cv.getBoundingClientRect(),f=layout();return {x:(e.clientX-box.left-f.x)/f.scale,y:(e.clientY-box.top-f.y)/f.scale};}
 function path(ctx,ps,close=false){if(!ps.length)return;ctx.beginPath();ctx.moveTo(ps[0].x,ps[0].y);for(let i=1;i<ps.length+(close?1:0);i++){const a=ps[(i-1)%ps.length],b=ps[i%ps.length];ctx.bezierCurveTo(a.x+(a.hx||0),a.y+(a.hy||0),b.x-(b.hx||0),b.y-(b.hy||0),b.x,b.y);}if(close)ctx.closePath();}
 function draw(){const f=layout(),dpr=devicePixelRatio||1;cv.width=Math.max(1,Math.round(f.w*dpr));cv.height=Math.max(1,Math.round(f.h*dpr));cx.setTransform(dpr,0,0,dpr,0,0);cx.clearRect(0,0,f.w,f.h);cx.translate(f.x,f.y);cx.scale(f.scale,f.scale);cx.fillStyle='#101a22';cx.fillRect(0,0,f.tw,f.th);if(canvas)cx.drawImage(canvas,0,0);if(selection){cx.globalAlpha=.27;cx.drawImage(selection,0,0);cx.globalAlpha=1;}if(q('ss-wire').checked&&model){cx.strokeStyle='#76dbff66';cx.lineWidth=.6/f.scale;cx.beginPath();for(let mi=0;mi<model.meshes.length;mi++){if(model.meshTextures[mi]?.color?.toLowerCase()!==material)continue;const m=model.meshes[mi],uv=b64(m.uvs,Float32Array),ix=b64(m.indices,Uint32Array);for(let i=0;i<ix.length;i+=3){for(let j=0;j<3;j++){const n=ix[i+j]*2,x=uv[n]*f.tw,y=uv[n+1]*f.th;if(j)cx.lineTo(x,y);else cx.moveTo(x,y);}cx.closePath();}}cx.stroke();}if(points.length){path(cx,points);cx.strokeStyle='#ffcc82';cx.lineWidth=2/f.scale;cx.stroke();for(const p of points){cx.fillStyle='#fff';cx.fillRect(p.x-3/f.scale,p.y-3/f.scale,6/f.scale,6/f.scale);if(p.hx||p.hy){cx.beginPath();cx.moveTo(p.x-p.hx,p.y-p.hy);cx.lineTo(p.x+p.hx,p.y+p.hy);cx.stroke();}}}cx.strokeStyle='#6d818c';cx.lineWidth=1/f.scale;cx.strokeRect(0,0,f.tw,f.th);}
 function ensureSelection(){if(!doc())throw Error('Start layers before drawing a mask');if(!selection)selection=make(doc().width,doc().height);return selection.getContext('2d');}
 function closePath(){if(points.length<3){status('Add at least three pen points.');return;}const ctx=ensureSelection();ctx.fillStyle='#78d9ff';path(ctx,points,true);ctx.fill();points=[];draw();status('Selection closed. Use selection to mask the active layer.');}
 function part(ch,add=false){if(!doc()||!partMap)return false;const ctx=ensureSelection(),w=doc().width,h=doc().height,d=ctx.getImageData(0,0,w,h);if(!add)d.data.fill(0);for(let y=0;y<h;y++)for(let x=0;x<w;x++){const at=(Math.min(partMap.height-1,Math.floor((y+.5)*partMap.height/h))*partMap.width+Math.min(partMap.width-1,Math.floor((x+.5)*partMap.width/w)))*4;const p=partMap.data;const id=model.indexMap?p[at]+256*p[at+1]:[0,1,2].find(k=>p[at+k]>127)+1;if(id===ch+1)d.data.set([120,217,255,255],(y*w+x)*4);}ctx.putImageData(d,0,0);draw();status('Part '+(ch+1)+' selected. Use selection to restrict the active layer.');return true;}
 cv.addEventListener('pointerdown',e=>{cv.focus();if(busy)return;const tool=q('ss-tool').value;
  // Prepare first (layers, a paint layer) rather than ignoring the click.
  if(!doc()||(PAINTS.includes(tool)&&!layer()?.image)){prepareTool(tool).catch(fail);return;}
  const p=coord(e);cv.setPointerCapture(e.pointerId);if(space||e.button===1){drag={pan:true,x:e.clientX,y:e.clientY,old:[...pan]};return;}if(tool==='paint'||tool==='rubber'){startStroke(p,tool==='rubber').catch(fail);}else if(tool==='pen'){points.push({...p,hx:0,hy:0});drag={pen:true,p:points.at(-1)};draw();}else if(tool==='brush'||tool==='erase'){drag={brush:true,last:p};brush(p,p,tool==='erase');}else if(tool==='part'&&partMap){const at=(Math.floor(p.y/doc().height*partMap.height)*partMap.width+Math.floor(p.x/doc().width*partMap.width))*4;if(at<0||at>=partMap.data.length)return;const b=partMap.data;const id=model.indexMap?b[at]+256*b[at+1]:[0,1,2].find(k=>b[at+k]>127)+1;if(id>0)part(id-1,e.shiftKey);}});
 async function startStroke(p,erase){
  const l=requireLayer(),d=requireDoc();if(!l.image)throw Error('Colour fills have no paint pixels. Add a transparent layer with + New layer.');if(l.visible===false)throw Error('Show this layer before painting.');
  const state={pending:true};drag=state;const im=await img(l.image);if(drag!==state||d!==doc()||l!==layer()||busy)return;
  const c=make(d.width,d.height);c.getContext('2d').drawImage(im,0,0);remember();
  drag={paint:true,last:p,layer:l,document:d,canvas:c,stroke:make(d.width,d.height),erase};paintStroke(p,p);
 }
 function paintStroke(a,b){const r=drag;if(!r?.paint)return;const sc=r.stroke.getContext('2d');sc.clearRect(0,0,r.stroke.width,r.stroke.height);sc.globalCompositeOperation='source-over';sc.strokeStyle=q('ss-ink').value;sc.lineWidth=+q('ss-brushsize').value;sc.lineCap='round';sc.beginPath();sc.moveTo(a.x,a.y);sc.lineTo(b.x+.001,b.y+.001);sc.stroke();if(selection){sc.globalCompositeOperation='destination-in';sc.drawImage(selection,0,0);sc.globalCompositeOperation='source-over';}const ctx=r.canvas.getContext('2d');ctx.globalCompositeOperation=r.erase?'destination-out':'source-over';ctx.drawImage(r.stroke,0,0);ctx.globalCompositeOperation='source-over';draw();const f=layout();cx.save();cx.setTransform(devicePixelRatio||1,0,0,devicePixelRatio||1,0,0);cx.translate(f.x,f.y);cx.scale(f.scale,f.scale);cx.globalAlpha=r.layer.opacity??1;cx.drawImage(r.canvas,0,0);cx.restore();}
 function finishStroke(){const r=drag;drag=null;if(!r?.paint||r.document!==doc())return;r.layer.image=r.canvas.toDataURL();delete r.layer.source;delete r.layer.transform;delete r.layer.decal;changed();}
 function brush(a,b,erase){const ctx=ensureSelection();ctx.globalCompositeOperation=erase?'destination-out':'source-over';ctx.strokeStyle='#78d9ff';ctx.lineWidth=+q('ss-brushsize').value;ctx.lineCap='round';ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x+.001,b.y+.001);ctx.stroke();ctx.globalCompositeOperation='source-over';draw();}
 cv.addEventListener('pointermove',e=>{if(!drag)return;if(drag.pan){pan=[drag.old[0]+e.clientX-drag.x,drag.old[1]+e.clientY-drag.y];draw();return;}const p=coord(e);if(drag.paint){paintStroke(drag.last,p);drag.last=p;}if(drag.pen){drag.p.hx=p.x-drag.p.x;drag.p.hy=p.y-drag.p.y;draw();}if(drag.brush){brush(drag.last,p,q('ss-tool').value==='erase');drag.last=p;}});
 cv.addEventListener('pointerup',finishStroke);cv.addEventListener('pointercancel',finishStroke);
 cv.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.min(12,Math.max(.25,zoom*Math.exp(-e.deltaY*.001)));draw();},{passive:false});
 cv.addEventListener('keydown',e=>{if(e.code==='Space'){space=true;e.preventDefault();}if(e.key==='Enter'){e.preventDefault();try{closePath();}catch(ex){fail(ex);}}if(e.key==='Escape'){points=[];draw();}if(e.key==='Backspace'){e.preventDefault();points.pop();draw();}if(['+','=','-'].includes(e.key)){zoom=Math.max(.25,Math.min(12,zoom*(e.key==='-'?.8:1.25)));draw();}if(e.key.startsWith('Arrow')){e.preventDefault();const p=points.at(-1),step=e.shiftKey?10:1;if(p){if(e.key==='ArrowLeft')p.x-=step;if(e.key==='ArrowRight')p.x+=step;if(e.key==='ArrowUp')p.y-=step;if(e.key==='ArrowDown')p.y+=step;}else{if(e.key==='ArrowLeft')pan[0]-=10;if(e.key==='ArrowRight')pan[0]+=10;if(e.key==='ArrowUp')pan[1]-=10;if(e.key==='ArrowDown')pan[1]+=10;}draw();}});cv.addEventListener('keyup',e=>{if(e.code==='Space')space=false;});cv.addEventListener('blur',()=>{space=false;finishStroke();});
 function on(id,fn){q(id).onclick=async()=>{try{await fn();}catch(e){fail(e);}};}
 on('ss-pieces',async()=>{q('f_parts').value='max';q('f_parts').dispatchEvent(new Event('change'));status('Finding individually selectable model pieces…');});
 on('ss-init',init);on('ss-new',newPaintLayer);on('ss-fill',async()=>{const d=await readyDocument();pushLayer({id:crypto.randomUUID(),name:'Colour '+(d.layers.length+1),color:'#ef9f50',opacity:1,blend:'normal',visible:true});});on('ss-image',()=>q('ss-file').click());
 q('ss-file').onchange=async e=>{const file=e.target.files[0];if(!file)return;try{const target=await readyDocument();const t=await fileToRGBA(file,4096,false),im=await img(customPreview(t));if(target!==doc())throw Error('Material changed. Import the image again.');const c=make(target.width,target.height);c.getContext('2d').drawImage(im,0,0,c.width,c.height);pushLayer({id:crypto.randomUUID(),name:file.name,color:'#ffffff',opacity:1,blend:'normal',visible:true,image:c.toDataURL(),source:c.toDataURL(),transform:{scale:100,x:0,y:0,rotation:0}});status('Image fitted to this material’s UV canvas. Use Image placement to position a decal.');}catch(ex){fail(ex);}finally{e.target.value='';}};
 for(const [id,field] of [['ss-layername','name'],['ss-blend','blend'],['ss-color','color'],['ss-opacity','opacity']])q(id).onchange=()=>{if(!layer())return;remember();layer()[field]=field==='opacity'?+q(id).value/100:q(id).value;changed();};q('ss-opacity').oninput=()=>q('ss-opacity-label').value=q('ss-opacity').value+'%';
 on('ss-up',()=>move(1));on('ss-down',()=>move(-1));function move(delta){const d=requireDoc(),i=d.layers.findIndex(l=>l.id===active),j=i+delta;if(i<0||j<0||j>=d.layers.length)return;if(!!d.layers[i].after_paint!==!!d.layers[j].after_paint)throw Error('Decals stay above part corrections; reorder them within that group.');remember();[d.layers[i],d.layers[j]]=[d.layers[j],d.layers[i]];changed();}
 on('ss-delete',()=>{if(!layer())return;remember();doc().layers=doc().layers.filter(l=>l.id!==active);active=doc().layers.at(-1)?.id;changed();});on('ss-duplicate',()=>{const l=structuredClone(requireLayer());l.id=crypto.randomUUID();l.name+=' copy';pushLayer(l);});
 on('ss-undo',()=>undo(false));on('ss-redo',()=>undo(true));function undo(redo){if(busy)return;const from=redo?future:history,to=redo?history:future;if(!from.length)return;to.push(JSON.stringify(cur.layer_documents||{}));cur.layer_documents=JSON.parse(from.pop());active=doc()?.layers.at(-1)?.id;changed();}
 on('ss-closepath',closePath);on('ss-clearsel',()=>{selection=null;points=[];draw();});on('ss-mask',()=>{if(!layer()||!selection)throw Error('Select a layer and draw/select an area first');remember();layer().mask=selection.toDataURL();changed();});on('ss-maskclear',()=>{const l=requireLayer();remember();delete l.mask;changed();});on('ss-invert',async()=>{if(!layer())return;const l=requireLayer(),target=requireDoc(),data=l.mask?await pixels(l.mask):new ImageData(target.width,target.height);if(target!==doc()||l!==layer()||busy)return;remember();const c=make(data.width,data.height),d=new ImageData(new Uint8ClampedArray(data.data),data.width,data.height);for(let i=0;i<d.data.length;i+=4){d.data[i]=d.data[i+1]=d.data[i+2]=255;d.data[i+3]=255-d.data[i+3];}c.getContext('2d').putImageData(d,0,0);l.mask=c.toDataURL();changed();});
 on('ss-place',async()=>{const l=layer();if(!l?.source)return;const tr=Object.fromEntries(['scale','rotation','x','y'].map(k=>[k,+q('ss-'+k).value]));if(!Object.values(tr).every(Number.isFinite)||tr.scale<1||tr.scale>800||Math.abs(tr.x)>200||Math.abs(tr.y)>200)throw Error('Use scale 1–800% and offsets within ±200%.');const target=requireDoc(),im=await img(l.source);if(target!==doc()||l!==layer()||busy)return;remember();l.transform=tr;const c=make(doc().width,doc().height),ctx=c.getContext('2d');ctx.translate(c.width*(.5+tr.x/100),c.height*(.5+tr.y/100));ctx.rotate(tr.rotation*Math.PI/180);ctx.scale(tr.scale/100,tr.scale/100);ctx.drawImage(im,-c.width/2,-c.height/2,c.width,c.height);l.image=c.toDataURL();changed();});
 function saveBlob(data,name,type){const u=URL.createObjectURL(new Blob([data],{type}));download(u,name);setTimeout(()=>URL.revokeObjectURL(u),10000);}
 on('ss-png',async()=>{const c=await flatten(requireDoc());download(c.toDataURL(),'skin-colour.png');});on('ss-json',()=>saveBlob(JSON.stringify(requireDoc()),'skin-layers.json','application/json'));
 on('ss-uvexport',()=>{if(!model)throw Error('Choose a model');const w=doc()?.width||1024,h=doc()?.height||1024;let paths=[];model.meshes.forEach((m,mi)=>{if(model.meshTextures[mi]?.color?.toLowerCase()!==material)return;const uv=b64(m.uvs,Float32Array),ids=b64(m.indices,Uint32Array);for(let i=0;i<ids.length;i+=3)paths.push('M'+Array.from(ids.slice(i,i+3)).map(n=>(uv[n*2]*w).toFixed(2)+','+(uv[n*2+1]*h).toFixed(2)).join(' L')+' Z');});saveBlob(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><path d="${paths.join(' ')}" fill="none" stroke="#ff00ff" stroke-width="0.6"/></svg>`,'skin-uv.svg','image/svg+xml');});
 on('ss-loadjson',()=>q('ss-jsonfile').click());q('ss-jsonfile').onchange=async e=>{const draft=cur,name=material,epoch=loadEpoch;try{const file=e.target.files[0];if(!file)return;if(file.size>96*1024*1024)throw Error('Layer file exceeds 96 MiB');const d=JSON.parse(await file.text());if(!d.base?.startsWith('data:image/png;base64,')||d.version!==1||!Array.isArray(d.layers)||d.layers.length>32||d.material!==material)throw Error('Choose a layer document for this exact material');const base=await pixels(d.base);if(base.width!==d.width||base.height!==d.height||d.width>4096||d.height>4096)throw Error('Invalid material dimensions');for(const l of d.layers){if(typeof l.id!=='string'||l.id.length>100||typeof l.name!=='string'||l.name.length>100||!/^#[0-9a-fA-F]{6}$/.test(l.color))throw Error('Invalid layer identity or colour');if(!['normal','multiply','overlay','screen','darken','lighten','softlight','difference'].includes(l.blend)||!Number.isFinite(l.opacity)||l.opacity<0||l.opacity>1)throw Error('Invalid layer settings');for(const k of ['image','mask','source'])if(l[k]){if(!l[k].startsWith('data:image/png;base64,'))throw Error('Only embedded PNGs are allowed');const p=await pixels(l[k]);if(k!=='source'&&(p.width!==d.width||p.height!==d.height))throw Error('Layer dimensions differ');}l.visible=l.visible!==false;}if(draft!==cur||name!==material||epoch!==loadEpoch||busy)throw Error('Material changed. Import the layer file again.');if(new Set(d.layers.map(l=>l.id)).size!==d.layers.length)throw Error('Layer IDs must be unique');remember();cur.layer_documents??={};cur.layer_documents[material]=d;cur.native_import=false;q('f_mode').value='custom';renderWorkflow();active=d.layers.at(-1)?.id;changed();}catch(ex){fail(ex);}finally{e.target.value='';}};
 q('ss-material').onchange=()=>{history=[];future=[];material=q('ss-material').value;selection=null;points=[];active=doc()?.layers.at(-1)?.id;zoom=1;pan=[0,0];renderLayers();render().catch(fail);isolate();};q('ss-isolate').onchange=isolate;q('ss-wire').onchange=draw;
 for(const [id,cls] of [['ss-3d',''],['ss-split','ss-split'],['ss-uvonly','ss-uv']])on(id,()=>{q('smprev').classList.remove('ss-split','ss-uv');if(cls)q('smprev').classList.add(cls);for(const n of ['ss-3d','ss-split','ss-uvonly'])q(n).classList.toggle('on',n===id);draw();});
 bar.querySelectorAll('[data-camera]').forEach(b=>b.onclick=()=>{const poses={front:[0,0],back:[Math.PI,0],left:[-Math.PI/2,0],right:[Math.PI/2,0],top:[0,Math.PI/2-.001],bottom:[0,-Math.PI/2+.001]};[V.S.yaw,V.S.pitch]=poses[b.dataset.camera];V.S.spin=false;q('v_spin').classList.remove('on');});on('ss-fit',()=>{V.resetView();zoom=1;pan=[0,0];draw();});
 on('ss-donor',()=>download('/api/skin/donor-obj?source='+encodeURIComponent(cur.actor_source||'client')+'&actor='+encodeURIComponent(cur.source_catalogue_id||model.actor),'weapon-donor.obj'));
 on('ss-import',()=>q('ss-obj').click());q('ss-obj').onchange=async e=>{const file=e.target.files[0],draft=cur;if(!file)return;try{if(file.size>8*1024*1024)throw Error('OBJ exceeds 8 MiB');status('Validating mesh and transferring donor rig…');const r=await post('/api/skin/weapon-import',{source:cur.actor_source||'client',actor:model.actor,obj:await file.text(),maxDistance:+q('ss-distance').value,regions:cur.part_count||3});if(draft!==cur)throw Error('Skin changed; import the mesh again');cur.model_edits??={};cur.model_edits[r.document.mesh]=r.document;cur.region_colors=qcDefault();cur.anim_parts=Array(partCount()).fill(false);await loadModel();q('ss-modelreport').textContent=JSON.stringify(r.report,null,2);q('ss-modelremove').hidden=false;draw();status('Custom geometry is in the draft. Save preserves it; Build pack writes this view’s native model. Check transferred weights in game.');}catch(ex){fail(ex);}finally{e.target.value='';}};
 on('ss-modelremove',async()=>{delete cur.model_edits[model.mesh];await loadModel();status('Original donor geometry restored in this draft.');});
 // Drag/drop and direct placement of image layers onto the model surface.
 const modelCanvas=q('glcv');let decalJob=0,decalDrag=null,pendingDecalFile=null;
 const ghost=document.createElement('div');ghost.id='ss-decal-ghost';ghost.hidden=true;ghost.textContent='Move decal here';q('viewwrap').append(ghost);
 function dropPoint(x,y){const r=modelCanvas.getBoundingClientRect();return {x:(x-r.left)/r.width,y:(y-r.top)/r.height};}
 async function projectImage(l,placement,target,geometry=model){
  const source=await pixels(l.source),result=await DecalProjection({model:geometry,camera:placement.camera,placement,source:{width:source.width,height:source.height,data:source.data},width:target.width,height:target.height});
  if(!result.coverage)throw Error('The decal does not cover this surface. Move it onto the model, enlarge it, or turn off Protect raised details.');
  const c=make(target.width,target.height);c.getContext('2d').putImageData(new ImageData(result.pixels,target.width,target.height),0,0);return c.toDataURL();
 }
 async function dropDecal(file,clientX,clientY){
  if(busy||!model)throw Error('Wait for the model to finish loading.');
  if(!file||!(/image\//.test(file.type)||/\.(png|webp|jpe?g)$/i.test(file.name)))throw Error('Drop a PNG, WebP or JPEG image onto the model. PNG preserves transparency.');
  const draft=cur,geometry=model,epoch=loadEpoch,n=++decalJob,camera=V.projectionCamera(),point=dropPoint(clientX,clientY);
  V.S.spin=false;q('v_spin').classList.remove('on');status('Finding the surface beneath your image…');
  const anchor=await DecalProjection({model:geometry,camera,...point});
  if(!anchor?.uv)throw Error('Drop the image directly onto a model surface with UVs.');
  if(draft!==cur||epoch!==loadEpoch||n!==decalJob)return;
  const name=model.meshTextures[anchor.mesh]?.color?.toLowerCase();if(!name)throw Error('This surface has no editable colour material.');
  q('ss-material').value=name;q('ss-material').onchange();const target=await readyDocument();
  const upload=await fileToRGBA(file,4096,false),source=customPreview(upload),placement={camera,mesh:anchor.mesh,anchor,x:point.x,y:point.y,size:.22,angle:0,tint:'#ffffff',protect:true,depth:.035};
  const l={id:crypto.randomUUID(),name:file.name,kind:'decal',after_paint:true,visible:true,blend:'normal',opacity:1,color:'#ffffff',source,decal:placement};
  status('Projecting artwork into the model’s UV map…');l.image=await projectImage(l,placement,target,geometry);
  if(draft!==cur||epoch!==loadEpoch||target!==doc()||n!==decalJob)return;
  pushLayer(l);q('ss-tool').value='decal';q('ss-decal-props').open=true;q('ss-decal-props').scrollIntoView({block:'nearest'});
  status('Decal added. Drag on the model to move it. Use Size, Angle, Tint and Blend to adjust it.');
 }
 async function adjustDecal(placement){
  const l=requireLayer(),target=requireDoc(),n=++decalJob;if(!l.decal)return;
  status('Updating projected decal…');const image=await projectImage(l,placement,target);
  if(n!==decalJob||target!==doc()||l!==layer()||busy)return;
  remember();l.decal=placement;l.image=image;changed();
 }
 on('ss-decal-move',()=>{q('ss-tool').value='decal';status('Drag on the 3D model to place the selected decal on a surface.');});
 on('ss-decal-apply',async()=>{
  const l=requireLayer();if(!l.decal)return;
  const size=+q('ss-decal-size').value/100,angle=+q('ss-decal-angle').value,x=+q('ss-decal-x').value/100,y=+q('ss-decal-y').value/100;
  if(!Number.isFinite(size)||size<.01||size>1.5||!Number.isFinite(angle)||Math.abs(angle)>360)throw Error('Use size 1–150% and angle −360° to 360°.');
  if(!Number.isFinite(x)||!Number.isFinite(y)||x<0||x>1||y<0||y>1)throw Error('Position must be between 0 and 100%.');let anchor=l.decal.anchor;if(Math.abs(x-l.decal.x)>.0001||Math.abs(y-l.decal.y)>.0001){anchor=await DecalProjection({model,camera:l.decal.camera,x,y});if(!anchor?.uv||model.meshTextures[anchor.mesh]?.color?.toLowerCase()!==material)throw Error('Choose a position on the same material.');}await adjustDecal({...l.decal,anchor,mesh:anchor.mesh,x,y,size,angle,tint:q('ss-decal-tint').value,protect:q('ss-decal-protect').checked});
 });
 for(const id of ['ss-decal-size','ss-decal-x','ss-decal-y','ss-decal-angle','ss-decal-tint','ss-decal-protect'])q(id).onchange=()=>q('ss-decal-apply').click();
 on('ss-decal-filebtn',()=>q('ss-decal-file').click());q('ss-decal-file').onchange=e=>{pendingDecalFile=e.target.files[0]||null;e.target.value='';if(pendingDecalFile){q('ss-tool').value='decal';V.S.spin=false;q('v_spin').classList.remove('on');status('Click directly on the model to place your PNG.');}};
 modelCanvas.addEventListener('dragover',e=>{if(e.dataTransfer.types.includes('Files')){e.preventDefault();e.dataTransfer.dropEffect='copy';q('viewwrap').classList.add('ss-drop-image');}});
 modelCanvas.addEventListener('dragleave',()=>q('viewwrap').classList.remove('ss-drop-image'));
 modelCanvas.addEventListener('drop',e=>{e.preventDefault();q('viewwrap').classList.remove('ss-drop-image');dropDecal(e.dataTransfer.files[0],e.clientX,e.clientY).catch(fail);});
 modelCanvas.addEventListener('mousedown',e=>{if(e.button!==0||q('ss-tool').value!=='decal')return;e.preventDefault();e.stopImmediatePropagation();if(pendingDecalFile)return;if(!layer()?.decal){status('Select a decal layer first, or drop a PNG onto the model.');return;}decalDrag={layer:layer(),target:doc()};V.S.spin=false;q('v_spin').classList.remove('on');ghost.hidden=false;ghost.style.left=e.offsetX+'px';ghost.style.top=e.offsetY+'px';},true);
 modelCanvas.addEventListener('mousemove',e=>{if(!decalDrag)return;ghost.style.left=e.offsetX+'px';ghost.style.top=e.offsetY+'px';});
 modelCanvas.addEventListener('mouseup',e=>{if(q('ss-tool').value!=='decal')return;e.stopImmediatePropagation();if(pendingDecalFile){const file=pendingDecalFile;pendingDecalFile=null;dropDecal(file,e.clientX,e.clientY).catch(fail);return;}const moving=decalDrag;decalDrag=null;ghost.hidden=true;if(!moving||moving.layer!==layer()||moving.target!==doc())return;
  (async()=>{const camera=V.projectionCamera(),point=dropPoint(e.clientX,e.clientY),anchor=await DecalProjection({model,camera,...point});if(moving.layer!==layer()||moving.target!==doc()||busy)return;if(!anchor?.uv)throw Error('Move the decal onto the model.');if(model.meshTextures[anchor.mesh]?.color?.toLowerCase()!==material)throw Error('This surface uses a different material. Drop a separate decal onto it.');await adjustDecal({...moving.layer.decal,camera,anchor,mesh:anchor.mesh,...point});})().catch(fail);
 },true);
 modelCanvas.addEventListener('dblclick',e=>{if(q('ss-tool').value==='decal')e.stopImmediatePropagation();},true);
 window.addEventListener('mouseup',()=>{decalDrag=null;ghost.hidden=true;});

 // Tools prepare what they need when chosen (layers on the original texture,
 // a paint layer, a decal image) instead of ignoring input until Start layers
 // and + New layer had been pressed in the right order.
 async function prepareTool(tool){
  if(!['paint','rubber','brush','erase','pen','decal'].includes(tool))return true;
  if(busy||!model){status('Wait for the model to finish loading.',true);return false;}
  if(!doc()){status('Preparing layers on the original texture…');await init();}
  if(PAINTS.includes(tool)&&!layer()?.image){
   const top=[...requireDoc().layers].reverse().find(l=>l.image&&!l.decal&&!l.animated&&l.visible!==false);
   if(top){active=top.id;renderLayers();}else await newPaintLayer();
   q('ss-tool').value=tool;status(tool==='rubber'?'Erasing on '+layer().name+'. Drag on the model or the UV map.':'Painting on '+layer().name+'. Drag on the model or the UV map.');
  }
  if(tool==='decal'&&!layer()?.decal){
   const placed=[...requireDoc().layers].reverse().find(l=>l.decal);
   if(placed){active=placed.id;renderLayers();}else{status('Choose a PNG, then click the model where it should go.');q('ss-decal-file').click();return false;}
  }
  if(MASKS.includes(tool))status(tool==='pen'?'Pen: click points on the UV map; Enter closes the shape.':'Mask brush: drag on the model or UV map to select an area, then Use selection.');
  return true;
 }
 // Painting on the 3D model itself: the viewer reports the texture coordinate
 // under the cursor and strokes land on the active layer at that spot.
 let paint3d=null,liveAt=0;
 function livePreview(){const now=performance.now();if(now-liveAt<120||!drag?.paint||!canvas)return;liveAt=now;const c=make(canvas.width,canvas.height),x=c.getContext('2d');x.drawImage(canvas,0,0);x.globalAlpha=drag.layer.opacity??1;x.drawImage(drag.canvas,0,0);V.setLayerColor((model.meshTextures||[]).flatMap((m,i)=>m.color?.toLowerCase()===material?[i]:[]),c,doc().layers.some(l=>l.after_paint));}
 function uvAt(clientX,clientY){const hit=V.pickUV?.(clientX,clientY),d=doc();if(!hit||!d)return null;const name=model.meshTextures[hit.mesh]?.color?.toLowerCase();return {name,p:{x:hit.u*d.width,y:hit.v*d.height}};}
 modelCanvas.addEventListener('mousedown',e=>{
  const tool=q('ss-tool').value;
  if(e.button!==0||e.shiftKey||![...PAINTS,...MASKS].includes(tool))return;
  e.preventDefault();e.stopImmediatePropagation();
  if(tool==='pen'){status('The pen draws on the UV map, so the split view is open.');if(!q('smprev').classList.contains('ss-split'))q('ss-split').click();return;}
  const at={x:e.clientX,y:e.clientY};paint3d={tool,last:null,pending:true};
  (async()=>{
   if(!await prepareTool(tool)){paint3d=null;return;}
   let hit=uvAt(at.x,at.y);if(!hit){paint3d=null;return;}
   if(hit.name&&hit.name!==material){q('ss-material').value=hit.name;q('ss-material').onchange();await prepareTool(tool);hit=uvAt(at.x,at.y);if(!hit){paint3d=null;return;}}
   if(!paint3d)return;   // released while preparing
   V.S.spin=false;q('v_spin').classList.remove('on');paint3d.last=hit.p;paint3d.pending=false;
   if(PAINTS.includes(tool))await startStroke(hit.p,tool==='rubber');else{drag={brush:true,last:hit.p};brush(hit.p,hit.p,tool==='erase');}
  })().catch(ex=>{paint3d=null;fail(ex);});
 },true);
 window.addEventListener('mousemove',e=>{
  if(!paint3d||paint3d.pending||!drag)return;
  const hit=uvAt(e.clientX,e.clientY);if(!hit||hit.name!==material)return;
  // a jump across a UV seam must not draw a line through the whole texture
  const far=Math.hypot(hit.p.x-paint3d.last.x,hit.p.y-paint3d.last.y)>Math.max(24,+q('ss-brushsize').value*3),from=far?hit.p:paint3d.last;
  if(drag.paint){paintStroke(from,hit.p);drag.last=hit.p;livePreview();}else if(drag.brush){brush(from,hit.p,paint3d.tool==='erase');}
  paint3d.last=hit.p;
 });
 const end3d=e=>{if(!paint3d)return;e?.stopImmediatePropagation?.();paint3d=null;if(drag?.paint)finishStroke();else if(drag?.brush){drag=null;status('Area selected. Use selection masks the active layer to it.');}};
 modelCanvas.addEventListener('mouseup',end3d,true);window.addEventListener('mouseup',()=>end3d());

 const oldTexture=q('pick_texture').onclick;q('pick_texture').onclick=()=>doc()?q('ss-file').click():oldTexture();
 const originalPart=window.onPartClick;window.onPartClick=ch=>{if(doc()&&q('ss-tool').value!=='patch'){part(ch);return;}originalPart?.(ch);renderLayers();};
 const projectButton=document.createElement('button');projectButton.textContent='My saved skins';projectButton.setAttribute('aria-controls','smlist');projectButton.onclick=()=>{q('saved-search').focus();q('saved-search').select();};q('librarybtn').after(projectButton);
 q('msg').setAttribute('role','status');q('msg').setAttribute('aria-live','polite');q('glcv').tabIndex=0;q('glcv').setAttribute('aria-label','3D model. Arrow keys rotate, plus and minus zoom, Home resets.');q('glcv').addEventListener('keydown',e=>{const s=V.S;if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','+','=','-','Home'].includes(e.key))return;e.preventDefault();s.spin=false;if(e.key==='ArrowLeft')s.yaw-=.15;if(e.key==='ArrowRight')s.yaw+=.15;if(e.key==='ArrowUp')s.pitch=Math.min(1.56,s.pitch+.15);if(e.key==='ArrowDown')s.pitch=Math.max(-1.56,s.pitch-.15);if(e.key==='+'||e.key==='=')s.dist=Math.max(.15,s.dist*.9);if(e.key==='-')s.dist=Math.min(20,s.dist*1.1);if(e.key==='Home')V.resetView();});
 const skip=document.createElement('a');skip.href='#ss-uv';skip.className='skip-link';skip.textContent='Skip to texture editor';document.body.prepend(skip);
 document.querySelectorAll('#nav .item').forEach(e=>{e.tabIndex=0;e.setAttribute('role','button');e.onkeydown=k=>{if(k.key==='Enter'||k.key===' '){k.preventDefault();e.click();}};});
 document.querySelectorAll('#smedit .row').forEach((r,i)=>{const l=r.querySelector('label'),input=r.querySelector('input,select');if(l&&input){input.id||='accessible-field-'+i;l.htmlFor=input.id;}});
 document.addEventListener('keydown',e=>{if(q('tool-skin').style.display==='none'||/INPUT|TEXTAREA|SELECT/.test(e.target.tagName))return;if((e.ctrlKey||e.metaKey)&&e.shiftKey&&e.key.toLowerCase()==='n'){e.preventDefault();newPaintLayer().catch(fail);return;}if(q('ss-layers').contains(e.target)&&e.key==='F2'&&layer()){e.preventDefault();q('ss-layername').focus();q('ss-layername').select();}if(q('ss-layers').contains(e.target)&&e.key==='Delete'&&layer()){e.preventDefault();q('ss-delete').click();}if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();undo(e.shiftKey);}if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();q('savebtn').click();}});
 new ResizeObserver(draw).observe(wrap);if(matchMedia('(prefers-reduced-motion: reduce)').matches){V.S.spin=false;q('v_spin').classList.remove('on');}renderLayers();
 // ---- texture layers (Paint tab): up to four tiled textures per material, each
 // with its own filter (blend mode), opacity, colour adjustments and parts. They
 // are ordinary pixel layers above the part colours, regenerated whenever their
 // settings change, so the build bakes them exactly as the preview shows them.
 const TEX_LIMIT=4;
 const texLayers=()=>(doc()?.layers||[]).filter(l=>l.texfill);
 function partMask(parts,w,h){
  if(!parts||!parts.length||!partMap)return null;const want=new Set(parts.map(Number)),c=make(w,h),ctx=c.getContext('2d'),out=ctx.createImageData(w,h),p=partMap.data;
  for(let y=0;y<h;y++){const row=Math.min(partMap.height-1,Math.floor((y+.5)*partMap.height/h))*partMap.width;for(let x=0;x<w;x++){const at=(row+Math.min(partMap.width-1,Math.floor((x+.5)*partMap.width/w)))*4;
   const id=model.indexMap?p[at]+256*p[at+1]:[0,1,2].find(k=>p[at+k]>127)+1;if(want.has(id-1))out.data[(y*w+x)*4+3]=255;}}
  ctx.putImageData(out,0,0);return c;}
 function texSourceURL(t){if(t.upload)return t.upload;if(!t.name)return null;const custom=(cur.custom_textures||[]).find(c=>c.name===t.name);return custom?customPreview(custom):texUrl(t.name,1024);}
 async function renderTexLayer(l){
  const d=requireDoc(),t=l.texfill,url=texSourceURL(t);
  if(!url){const c=make(d.width,d.height);l.image=c.toDataURL();return;}   // no texture chosen yet: an empty layer
  const im=await img(url);
  // colour adjustments are applied to the tile, then it repeats across the UV map
  const tile=make(im.width,im.height),tc=tile.getContext('2d');tc.filter=`hue-rotate(${+t.hue||0}deg) saturate(${t.saturation??100}%) brightness(${t.brightness??100}%) contrast(${t.contrast??100}%)`;tc.drawImage(im,0,0);
  const c=make(d.width,d.height),ctx=c.getContext('2d'),pat=ctx.createPattern(tile,'repeat'),s=d.width/Math.max(.25,+t.repeat||4)/tile.width;
  pat.setTransform(new DOMMatrix().rotate(+t.rotation||0).scale(s));ctx.fillStyle=pat;ctx.fillRect(0,0,d.width,d.height);
  const mask=partMask(t.parts,d.width,d.height);if(mask){ctx.globalCompositeOperation='destination-in';ctx.drawImage(mask,0,0);}
  l.image=c.toDataURL();}
 const texApi={
  limit:TEX_LIMIT,material:()=>material,ready:()=>!!model&&!busy,
  list:()=>texLayers(),
  async add(opts={}){const d=await readyDocument();if(texLayers().length>=TEX_LIMIT)throw Error(`Up to ${TEX_LIMIT} texture layers per material.`);
   const l={id:crypto.randomUUID(),name:'Texture '+(texLayers().length+1),kind:'texture',after_paint:true,visible:true,blend:opts.blend||'normal',opacity:opts.opacity??1,color:'#ffffff',
    texfill:{name:opts.name||(opts.upload?null:(typeof B!=='undefined'&&B.textures?.[0])||null),upload:opts.upload||null,label:opts.label||opts.name||'Texture',repeat:opts.repeat||4,rotation:0,hue:0,saturation:100,brightness:100,contrast:100,parts:opts.parts||[]}};
   status('Tiling the texture across the model…');await renderTexLayer(l);if(d!==doc())throw Error('Skin changed; add the texture again.');pushLayer(l);status(l.texfill.name||l.texfill.upload?`${l.name} added: ${l.blend} at ${Math.round(l.opacity*100)}%.`:`${l.name} added. Choose its texture in the Texture list.`);return l.id;},
  async update(id,patch){const d=requireDoc(),l=d.layers.find(x=>x.id===id);if(!l?.texfill)return;remember();
   // `texture` is the tiled texture's name; `title` renames the layer itself
   const {blend,opacity,visible,title,texture,...fill}=patch;if(blend)l.blend=blend;if(opacity!=null)l.opacity=+opacity;if(visible!=null)l.visible=!!visible;if(title)l.name=title;if(texture!==undefined)fill.name=texture;
   if(Object.keys(fill).length){Object.assign(l.texfill,fill);await renderTexLayer(l);if(d!==doc())return;}changed();},
  remove(id){const d=requireDoc();remember();d.layers=d.layers.filter(l=>l.id!==id);if(active===id)active=d.layers.at(-1)?.id||null;changed();},
  move(id,delta){const d=requireDoc(),i=d.layers.findIndex(l=>l.id===id),j=i+delta;if(i<0||j<0||j>=d.layers.length||!d.layers[j].after_paint)return;remember();[d.layers[i],d.layers[j]]=[d.layers[j],d.layers[i]];changed();},
 };
 // For LayerFX (gradient, pattern and animation layers): the document and the editing primitives.
 const layerApi={doc,layer,material:()=>material,busy:()=>busy,model:()=>model,partMap:()=>partMap,
  select(id){active=id;renderLayers();},pushLayer,changed,remember,readyDocument,partMask,img,pixels,make,
  selection:()=>selection,onChange:f=>hooks.push(f),status,fail};
 return {layers:layerApi,texLayers:texApi,prepareTool,refreshCorrections(){renderLayers();if(doc()?.layers.some(l=>l.after_paint))render().catch(fail);},dropDecal,modelLoaded,beginLoad,loadFailed,draftSaved,flatten,blend,draw,init,getModel:()=>model,selectPart:part};
})();

// WRAITH HELMET CONTROLS
window.HelmetControls=(()=>{
 const q=id=>document.getElementById(id),box=document.createElement('details');box.id='ss-helmet';box.hidden=true;box.open=true;
 box.innerHTML=`<summary>Helmet · rear finish & eye effects</summary><p class="ss-help">The rear has its own DDS source. Mouth stays opaque black. Native eye particles render in game; this viewer shows the sculpt and colour map.</p>
 <label class="ss-field">Rear colour<input id="ss-rear-color" type="color"></label>
 <label class="ss-field">Rear brightness<input id="ss-rear-brightness" type="number" min="0" max="2" step="0.05"></label>
 <label class="ss-field">Rear specular strength<input id="ss-rear-specular" type="number" min="0" max="1" step="0.01"></label>
 <label class="ss-field">Rear gloss<input id="ss-rear-gloss" type="number" min="0" max="1" step="0.01"></label>
 <label class="ss-field">Eye particles<select id="ss-eye-effect"><option value="off">Off</option><option value="smoke">Smoke</option><option value="orange_fire">Orange fire</option><option value="green_fire">Green fire</option><option value="orange_fire_smoke">Orange fire + smoke</option><option value="green_fire_smoke">Green fire + smoke</option></select></label>
 <label class="ss-field">Eye forward offset (metres)<input id="ss-eye-forward" type="number" min="0" max="0.12" step="0.001"></label>
 <label class="ss-field">Eye outward offset (metres)<input id="ss-eye-spread" type="number" min="0" max="0.06" step="0.001"></label>
 <button id="ss-helmet-apply" class="primary">Apply helmet values</button><div class="ss-row"><button id="ss-rear-download">Download rear DDS</button><button id="ss-rear-import">Import rear DDS / PNG</button></div><input id="ss-rear-file" type="file" accept=".dds,image/png" hidden>
 <p class="ss-help">Apply, then Save and Build pack. Gloss and particle placement need an in-game check. Rear source: 512 × 1024.</p><div id="ss-helmet-status" role="status" aria-live="polite"></div>`;
 q('ss-panel').querySelector('h2').after(box);
 const fields={rearColor:'ss-rear-color',rearBrightness:'ss-rear-brightness',rearSpecular:'ss-rear-specular',rearGloss:'ss-rear-gloss',eyeEffect:'ss-eye-effect',eyeForward:'ss-eye-forward',eyeSpread:'ss-eye-spread'};
 const raw=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
 function encoded(bytes){let s='';for(let i=0;i<bytes.length;i+=16384)s+=String.fromCharCode(...bytes.subarray(i,i+16384));return btoa(s);}
 function refresh(){const h=cur?.helmet_finish;box.hidden=h?.profile!=='wraith-v2';if(!box.hidden)for(const [key,id]of Object.entries(fields))q(id).value=h[key];}
 async function apply(){
  if(!q('vload').hidden)throw Error('Wait for the model to load.');
  const draft=cur,values={...draft.helmet_finish};for(const [key,id]of Object.entries(fields)){const input=q(id);if(!input.checkValidity())throw Error('Check '+input.closest('label').textContent);values[key]=input.type==='number'?Number(input.value):input.value;}
  const rear=draft.custom_textures.find(t=>t.name==='Wraith_Rider_Rear_C.dds'),base=draft.custom_textures.find(t=>t.name===draft.base_color);
  if(!rear||!base||base.w!==2048||base.h!==2048||rear.w!==512||rear.h!==1024)throw Error('The rear source or 2048 × 2048 colour atlas is missing.');
  const pixels=raw(base.rgba),source=raw(rear.rgba),rgb=[1,3,5].map(i=>parseInt(values.rearColor.slice(i,i+2),16)/255);
  for(let y=0;y<1024;y++)for(let x=0;x<512;x++){const i=(y*2048+x)*4,j=(y*512+x)*4;for(let c=0;c<3;c++)pixels[i+c]=Math.min(255,Math.round(source[j+c]*rgb[c]*values.rearBrightness));pixels[i+3]=255;}
  for(let i=1536*2048*4;i<pixels.length;i+=4){pixels[i]=pixels[i+1]=pixels[i+2]=0;pixels[i+3]=255;}
  base.rgba=encoded(pixels);delete base.preview;draft.helmet_finish=values;
  await loadModel();if(cur===draft)q('ss-helmet-status').textContent='Values applied. Save keeps them; Build pack compiles the DDS maps and native eye effects.';
 }
 const fail=e=>q('ss-helmet-status').textContent=e.message;
 q('ss-helmet-apply').onclick=()=>apply().catch(fail);
 q('ss-rear-download').onclick=()=>{const t=cur.custom_textures.find(t=>t.name==='Wraith_Rider_Rear_C.dds');if(!t)return;const header=new Uint8Array(128),v=new DataView(header.buffer);header.set([68,68,83,32]);for(const [at,value]of [[4,124],[8,0x100f],[12,t.h],[16,t.w],[20,t.w*4],[28,1],[76,32],[80,0x41],[88,32],[92,16711680],[96,65280],[100,255],[104,4278190080],[108,0x1000]])v.setUint32(at,value,true);const pixels=raw(t.rgba);for(let i=0;i<pixels.length;i+=4){const r=pixels[i];pixels[i]=pixels[i+2];pixels[i+2]=r;}const url=URL.createObjectURL(new Blob([header,pixels]));download(url,'Wraith_Rider_Rear_C.dds');setTimeout(()=>URL.revokeObjectURL(url),10000);};
 q('ss-rear-import').onclick=()=>q('ss-rear-file').click();
 q('ss-rear-file').onchange=async e=>{const draft=cur;try{const file=e.target.files[0];if(!file)return;if(file.size>32*1024*1024)throw Error('Choose a texture below 32 MiB.');let image;if(/\.dds$/i.test(file.name)){const d=decodeDDS(await file.arrayBuffer());image=document.createElement('canvas');image.width=d.w;image.height=d.h;image.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(d.data),d.w,d.h),0,0);}else image=await createImageBitmap(file);const c=document.createElement('canvas');c.width=512;c.height=1024;c.getContext('2d').drawImage(image,0,0,512,1024);image.close?.();if(cur!==draft)throw Error('The selected skin changed. Import again.');const row=draft.custom_textures.find(t=>t.name==='Wraith_Rider_Rear_C.dds');row.rgba=encoded(c.getContext('2d').getImageData(0,0,512,1024).data);delete row.preview;await apply();}catch(ex){fail(ex);}finally{e.target.value='';}};
 return {refresh,apply};
})();
