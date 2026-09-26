/* Texture layers in the Paint tab: up to four tiled textures stacked over the
   part colours, each with its own filter (blend mode), opacity, scale, rotation,
   colour adjustments and the parts it covers. The pixels are made and baked by
   SkinStudio.texLayers; this is only the panel. */
'use strict';
window.TextureLayers=(()=>{
 const q=id=>document.getElementById(id),api=()=>window.SkinStudio?.texLayers;
 const FILTERS=[['normal','Normal'],['multiply','Multiply'],['overlay','Overlay'],['softlight','Soft light'],['screen','Screen'],['darken','Darken'],['lighten','Lighten'],['difference','Difference']];
 const box=document.createElement('section');box.id='tex-layers';box.setAttribute('aria-label','Texture layers');
 (q('ss-legacy-paint')||q('look-editor')).after(box);
 const say=(t,e)=>window.msg?.(t,e?'err':'ok');
 function options(selected){const seen=new Map();
  const custom=(cur?.custom_textures||[]).map(c=>c.name),patterns=B.textures||[];
  const opt=n=>`<option value="${esc(n)}" ${n===selected?'selected':''}>${esc(n.replace(/\.dds$/i,''))}</option>`;
  // a texture found through the search is not in either list: keep it selectable
  const extra=selected&&!custom.includes(selected)&&!patterns.includes(selected)?`<optgroup label="Chosen">${opt(selected)}</optgroup>`:'';
  return extra+(custom.length?`<optgroup label="Your uploads">${custom.map(opt).join('')}</optgroup>`:'')+`<optgroup label="Game patterns">${patterns.filter(n=>!custom.includes(n)).map(opt).join('')}</optgroup>`;}
 function partChips(l){const n=typeof partCount==='function'?partCount():3,set=new Set(l.texfill.parts||[]);
  return `<button class="chip ${set.size?'':'on'}" data-part="all">Whole model</button>`+Array.from({length:Math.min(n,64)},(_,i)=>`<button class="chip ${set.has(i)?'on':''}" data-part="${i}">${esc(typeof REGION_NAMES!=='undefined'?REGION_NAMES[i]:(i<26?String.fromCharCode(65+i):'P'+(i+1)))}</button>`).join('');}
 const slider=(k,label,min,max,step,v,unit='')=>`<label class="tl-row">${label}<span class="tl-pair"><input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${v}"><output data-o="${k}">${v}${unit}</output></span></label>`;
 function card(l,index,count){const t=l.texfill,src=t.upload?'uploaded image':(t.name||'').replace(/\.dds$/i,'');
  return `<div class="tl-card ${l.visible===false?'off':''}" data-id="${esc(l.id)}">
   <div class="tl-head"><img class="tl-thumb" src="${esc(t.upload||(t.name?(cur.custom_textures||[]).some(c=>c.name===t.name)?customPreview(cur.custom_textures.find(c=>c.name===t.name)):texUrl(t.name,64):''))}" alt="">
    <div class="tl-title"><b>${esc(l.name)}</b><small>${esc(src)} · ${esc(FILTERS.find(f=>f[0]===l.blend)?.[1]||l.blend)} · ${Math.round((l.opacity??1)*100)}%</small></div>
    <button class="icon sm" data-act="up" title="Move up" ${index===0?'disabled':''}>↑</button><button class="icon sm" data-act="down" title="Move down" ${index===count-1?'disabled':''}>↓</button>
    <button class="icon sm" data-act="vis" title="${l.visible===false?'Show':'Hide'}">${l.visible===false?'○':'◉'}</button><button class="icon sm danger" data-act="del" title="Remove">✕</button></div>
   <label class="tl-row">Texture<span class="tl-tex"><select data-k="name">${t.upload?'<option selected>uploaded image</option>':t.name?'':'<option value="" selected>Choose a texture…</option>'}${options(t.upload?null:t.name)}</select><button class="sm" data-act="upload">Upload…</button></span></label>
   <label class="tl-row">Filter<select data-k="blend">${FILTERS.map(([v,n])=>`<option value="${v}" ${v===l.blend?'selected':''}>${n}</option>`).join('')}</select></label>
   ${slider('opacity','Opacity',0,100,1,Math.round((l.opacity??1)*100),'%')}
   ${slider('repeat','Scale',0.5,32,0.5,t.repeat??4,'×')}
   ${slider('rotation','Rotation',0,360,5,t.rotation||0,'°')}
   <details class="tl-adjust"><summary>Colour adjust</summary>
    ${slider('hue','Hue',-180,180,5,t.hue||0,'°')}${slider('saturation','Saturation',0,200,5,t.saturation??100,'%')}
    ${slider('brightness','Brightness',0,200,5,t.brightness??100,'%')}${slider('contrast','Contrast',0,200,5,t.contrast??100,'%')}
    <button class="sm" data-act="reset">Reset colour</button></details>
   <div class="tl-parts">${partChips(l)}</div></div>`;}
 // The list re-renders; the add row and the search box stay put, so typing in
 // the search is never interrupted.
 box.innerHTML=`<div class="tl-headrow"><b>Texture layers</b><span id="tl-count"></span></div><div id="tl-list"></div>
  <div class="tl-add"><select id="tl-pick" aria-label="Texture to add"></select><button class="primary sm" data-act="add">+ Add texture</button><button class="sm" data-act="add-upload">+ Upload</button></div>
  <input id="tl-search" type="search" placeholder="Search all game textures: camo, carbon, rust, wood…" aria-label="Search game textures">
  <div id="tl-results" class="tl-results"></div>`;
 function render(){
  const s=api();if(!s||!cur){q('tl-list').innerHTML='';return;}
  const list=s.list().slice().reverse(),full=list.length>=s.limit;   // top of the stack first
  q('tl-count').textContent=`${list.length} / ${s.limit}`;
  q('tl-list').innerHTML=list.map((l,i)=>card(l,i,list.length)).join('')||'<div class="tl-empty">Stack up to four textures over the part colours - a camo, a carbon weave, a scratch pass - each with its own filter and opacity, on the whole model or on chosen parts.</div>';
  const keep=q('tl-pick').value;q('tl-pick').innerHTML=options(keep||null);if(keep)q('tl-pick').value=keep;
  box.querySelectorAll('[data-act="add"],[data-act="add-upload"],.tl-result').forEach(b=>b.disabled=full);}
 // every texture in the installed game, not only the effect patterns
 let searchToken=0;
 q('tl-search').addEventListener('input',()=>{const text=q('tl-search').value.trim(),n=++searchToken;clearTimeout(q('tl-search')._t);
  q('tl-search')._t=setTimeout(async()=>{if(text.length<2){q('tl-results').innerHTML='';return;}
   try{const r=await api_('/api/studio/textures?limit=60&q='+encodeURIComponent(text));if(n!==searchToken)return;
    const rows=r.textures.filter(t=>!/^icon_|_n\.dds$|_s\.dds$|_pm\.dds$|_ds\.dds$/i.test(t.name)).slice(0,40);
    q('tl-results').innerHTML=rows.length?rows.map(t=>`<button class="tl-result" data-tex="${esc(t.name)}" title="Add ${esc(t.name)} as a texture layer"><img loading="lazy" src="${esc(texUrl(t.name,64))}" alt=""><span>${esc(t.name.replace(/\.dds$/i,''))}</span></button>`).join(''):'<div class="tl-empty">No textures match.</div>';
    render();}catch(e){q('tl-results').innerHTML=`<div class="tl-empty">${esc(e.message)}</div>`;}},250);});
 const api_=path=>window.api(path);
 async function pickFile(){return new Promise(res=>{const i=document.createElement('input');i.type='file';i.accept='image/*,.dds';i.onchange=async()=>{const f=i.files[0];if(!f)return res(null);
  try{const t=await fileToRGBA(f,1024,true);const c=document.createElement('canvas');c.width=t.w;c.height=t.h;const bin=atob(t.rgba),d=new Uint8ClampedArray(bin.length);for(let k=0;k<bin.length;k++)d[k]=bin.charCodeAt(k);c.getContext('2d').putImageData(new ImageData(d,t.w,t.h),0,0);res({upload:c.toDataURL('image/png'),label:f.name});}catch(e){say('Could not read '+f.name+': '+e.message,true);res(null);}};i.click();});}
 const run=async fn=>{try{await fn();}catch(e){say(e.message,true);}render();};
 box.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const s=api(),cardEl=b.closest('[data-id]'),id=cardEl?.dataset.id;
  if(b.dataset.tex)return run(async()=>{await s.add({name:b.dataset.tex});});
  if(b.dataset.part!==undefined&&id){const l=s.list().find(x=>x.id===id);let parts=new Set(l.texfill.parts||[]);if(b.dataset.part==='all')parts=new Set();else{const n=+b.dataset.part;parts.has(n)?parts.delete(n):parts.add(n);}
   return run(()=>s.update(id,{parts:[...parts].sort((a,b)=>a-b)}));}
  const act=b.dataset.act;
  if(act==='add')return run(async()=>{if(!q('tl-pick').value)throw Error('Choose a texture to add first.');await s.add({name:q('tl-pick').value});});
  if(act==='add-upload')return run(async()=>{const f=await pickFile();if(f)await s.add({upload:f.upload,label:f.label,blend:'normal',opacity:1});});
  if(!id)return;
  if(act==='del')return run(()=>s.remove(id));
  if(act==='up'||act==='down')return run(()=>s.move(id,act==='up'?1:-1));   // the list is shown top-first
  if(act==='vis'){const l=s.list().find(x=>x.id===id);return run(()=>s.update(id,{visible:l.visible===false}));}
  if(act==='reset')return run(()=>s.update(id,{hue:0,saturation:100,brightness:100,contrast:100}));
  if(act==='upload')return run(async()=>{const f=await pickFile();if(f)await s.update(id,{upload:f.upload,label:f.label,texture:null});});});
 // sliders show their value live and regenerate the layer when released
 box.addEventListener('input',e=>{const k=e.target.dataset.k,o=k&&e.target.closest('.tl-row')?.querySelector(`[data-o="${k}"]`);if(o)o.textContent=e.target.value+({opacity:'%',repeat:'×',rotation:'°',hue:'°'}[k]||'%');});
 box.addEventListener('change',e=>{const el=e.target,k=el.dataset.k,id=el.closest('[data-id]')?.dataset.id;if(!k||!id)return;const s=api();
  const v=k==='opacity'?+el.value/100:['repeat','rotation','hue','saturation','brightness','contrast'].includes(k)?+el.value:el.value;
  if(k==='name'&&!v)return;
  run(()=>s.update(id,k==='name'?{texture:v,upload:null,label:v}:{[k]:v}));});
 // keep in step with the skin, its material and edits made in the Layers tab
 let last='';setInterval(()=>{if(typeof cur==='undefined'||!cur||box.contains(document.activeElement))return;const s=api();if(!s)return;
  const key=JSON.stringify([cur.id,s.material(),s.ready(),s.list().map(l=>[l.id,l.blend,l.opacity,l.visible,l.texfill]),(cur.custom_textures||[]).length,(B.textures||[]).length,typeof partCount==='function'?partCount():0]);
  if(key!==last){last=key;render();}},500);
 return {render};
})();
