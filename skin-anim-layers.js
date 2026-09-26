/* Animated texture layers. A gun's finish in this client is one Multiscroll
   effect with two pattern slots, each with its own texture, scroll, tiling,
   tint and brightness (patternTexture/.xy/tint1/brightness1 and
   patternTexture2/.zw/tint2/brightness2). The Finish tab exposes those as raw
   parameters; this presents them as two layers in the Layers panel. Two is the
   game's limit, not the tool's: the item carries a single effect id. Static
   layers underneath have no such limit and bake in the order they are stacked. */
'use strict';
window.AnimLayers=(()=>{
 const q=id=>document.getElementById(id);
 const SLOTS={1:{tex:'patternTexture',tint:'tint1',bright:'brightness1',half:0},2:{tex:'patternTexture2',tint:'tint2',bright:'brightness2',half:2}};
 const BLANK=new Set(['','white.dds','white_square.dds','black.dds','grey.dds']);
 const DEFAULT_FINISH='Skin_Showdown2017_AR15_GoldGlint';
 const vec=name=>{const a=String(pval(name)||'').trim().split(/\s+/).map(Number);while(a.length<4)a.push(0);return a.map(x=>Number.isFinite(x)?x:0);};
 const setVec=(name,a)=>{cur.params[name]=a.map(x=>(+x||0).toFixed(6)).join(' ');};
 const hex=a=>'#'+a.slice(0,3).map(x=>Math.max(0,Math.min(255,Math.round(x*255))).toString(16).padStart(2,'0')).join('');
 const on=n=>{const s=SLOTS[n];return !!cur?.template_effect&&parseFloat(pval(s.bright))>0&&!BLANK.has(String(pval(s.tex)).toLowerCase());};
 const motion=n=>{const s=vec('uvScroll'),x=s[SLOTS[n].half],y=s[SLOTS[n].half+1];return {speed:Math.hypot(x,y),deg:(Math.round(Math.atan2(y,x)*180/Math.PI)+360)%360};};
 const tiling=n=>{const t=vec('uvTiling');return +(t[SLOTS[n].half]||1).toFixed(2);};

 const box=document.createElement('section');box.id='anim-layers';box.setAttribute('aria-label','Animated textures');
 const heading=document.querySelector('#ss-panel .ss-stack-heading');heading.before(box);

 function textures(){const seen=new Map();for(const n of [...(cur?.custom_textures||[]).map(t=>t.name),...(B.textures||[])])if(!seen.has(n.toLowerCase()))seen.set(n.toLowerCase(),n);return [...seen.values()];}
 function card(n){
  const s=SLOTS[n],m=motion(n),enabled=on(n),tex=String(pval(s.tex)||''),tint=vec(s.tint),bright=parseFloat(pval(s.bright))||0;
  const opts=textures();if(tex&&!opts.some(o=>o.toLowerCase()===tex.toLowerCase()))opts.unshift(tex);
  return `<div class="anim-card ${enabled?'':'off'}" data-slot="${n}">
   <div class="anim-head"><img class="anim-thumb" data-thumb="${n}" alt=""><div class="anim-title"><b>Animated texture ${n}</b><small>${enabled?(m.speed>0.0001?'moving':'still')+' · '+esc(tex.replace(/\.dds$/i,'')):'off'}</small></div>
    <label class="switch" title="Play this animated texture"><input type="checkbox" data-k="on" ${enabled?'checked':''}><span></span></label></div>
   <div class="anim-body" ${enabled?'':'hidden'}>
    <label class="anim-row">Texture<span class="anim-tex"><select data-k="tex">${opts.map(o=>`<option ${o.toLowerCase()===tex.toLowerCase()?'selected':''}>${esc(o)}</option>`).join('')}</select><button class="sm" data-k="upload" title="Use your own image as this animated texture">Upload…</button></span></label>
    <label class="anim-row">Direction<span class="anim-pair"><input type="range" min="0" max="359" step="1" value="${m.deg}" data-k="deg"><input type="number" min="0" max="359" value="${m.deg}" data-k="degn"></span></label>
    <label class="anim-row">Speed<span class="anim-pair"><input type="range" min="0" max="2" step="0.01" value="${+m.speed.toFixed(3)}" data-k="speed"><input type="number" min="0" max="10" step="0.01" value="${+m.speed.toFixed(3)}" data-k="speedn"></span></label>
    <label class="anim-row">Tiling<span class="anim-pair"><input type="range" min="0.25" max="8" step="0.05" value="${tiling(n)}" data-k="tile"><input type="number" min="0.05" max="64" step="0.05" value="${tiling(n)}" data-k="tilen"></span></label>
    <label class="anim-row">Colour<span class="anim-pair"><input type="color" value="${hex(tint)}" data-k="tint"><input type="range" min="0" max="60" step="0.5" value="${bright}" data-k="bright" title="Glow strength"></span></label>
   </div></div>`;
 }
 function render(){
  if(!cur||!B.effects?.length){box.innerHTML='';return;}
  const parts=(cur.anim_parts||[]).filter(Boolean).length;
  box.innerHTML=`<div class="ss-stack-heading"><b>Animated textures</b><span>${[1,2].filter(on).length} / 2</span></div>
   ${card(1)}${card(2)}
   <div class="anim-foot"><button class="sm" data-k="swap" title="Swap which texture is slot 1 and slot 2">⇅ Swap order</button><button class="sm" data-k="parts">Plays on ${parts||'no'} part${parts===1?'':'s'}…</button></div>
   <p class="ss-help">The game plays up to two animated textures per gun; they glow over every static layer below and share the parts chosen in Paint. Static layers have no limit and bake in stack order.</p>`;
  box.querySelectorAll('img[data-thumb]').forEach(im=>setTexThumb(im,pval(SLOTS[im.dataset.thumb].tex)));
 }
 function changed(){renderParams();syncEffect();if(typeof readMotion==='function')try{readMotion();}catch(e){}render();}
 function ensureFinish(){
  if(!cur.template_effect||!B.effects.some(e=>e.name===cur.template_effect)){const e=B.effects.find(x=>x.name===DEFAULT_FINISH)||B.effects[0];cur.template_effect=e.name;const t=q('f_tmpl');if(t)t.value=e.name;
   // Only the slot being switched on should play, not the template's own two layers.
   cur.params=Object.assign(cur.params||{},{brightness1:'0.000000',brightness2:'0.000000'});}
  const parts=animParts();if(!parts.some(Boolean)){parts.fill(true);syncQC();}
  V.S.fx=true;q('v_fx')?.classList.add('on');
 }
 function setMotion(n,deg,speed){const s=vec('uvScroll'),r=deg*Math.PI/180;s[SLOTS[n].half]=speed*Math.cos(r);s[SLOTS[n].half+1]=speed*Math.sin(r);setVec('uvScroll',s);}
 const saved={};
 box.addEventListener('input',e=>{
  const el=e.target,k=el.dataset.k,cardEl=el.closest('[data-slot]');if(!k||!cardEl||!cur)return;const n=+cardEl.dataset.slot,s=SLOTS[n],m=motion(n);
  const pair=v=>{const other=el.parentElement.querySelector(`[data-k="${el.type==='range'?k+'n':k.replace(/n$/,'')}"]`);if(other)other.value=v;};
  if(k==='deg'||k==='degn'){pair(el.value);setMotion(n,+el.value||0,m.speed);}
  else if(k==='speed'||k==='speedn'){pair(el.value);setMotion(n,m.deg,Math.max(0,+el.value||0));}
  else if(k==='tile'||k==='tilen'){pair(el.value);const t=vec('uvTiling'),v=Math.max(0.05,+el.value||1);t[s.half]=t[s.half+1]=v;setVec('uvTiling',t);}
  else if(k==='tint'){const t=vec(s.tint),h=el.value;setVec(s.tint,[0,1,2].map(i=>parseInt(h.substr(1+i*2,2),16)/255).concat(t[3]||1));}
  else if(k==='bright'){cur.params[s.bright]=(+el.value).toFixed(6);}
  else return;
  syncEffect();
 });
 box.addEventListener('change',e=>{
  const el=e.target,k=el.dataset.k,cardEl=el.closest('[data-slot]');if(!cardEl||!cur)return;const n=+cardEl.dataset.slot,s=SLOTS[n];
  if(k==='on'){
   if(el.checked){const fresh=!on(1)&&!on(2);ensureFinish();
    // The first animated texture on a finished look is an overlay of the user's own: the template's
    // mask (laid out for whichever gun it came from) must not stamp its pattern over the texture.
    if(fresh){cur.ignore_template_mask=true;if(q('fin_nomask'))q('fin_nomask').checked=true;
     if(cur.native_import)Object.assign(cur.params,{maskTexture:'White_Mask.dds',maskSelector:'1.000000 1.000000 1.000000 0.000000',maskScaleOffset:'0.000000 0.000000 0.000000 0.000000'});}if(BLANK.has(String(pval(s.tex)).toLowerCase()))cur.params[s.tex]=(B.textures||[]).find(t=>/sparkle|noise|tile_/i.test(t))||B.textures?.[0]||'white.dds';if(!(parseFloat(pval(s.bright))>0))cur.params[s.bright]=saved[n]||'8.000000';if(motion(n).speed<0.0001)setMotion(n,0,0.2);msg(`Animated texture ${n} on. Adjust its texture, direction and speed below.`,'ok');}
   else{saved[n]=pval(s.bright);cur.params[s.bright]='0.000000';msg(`Animated texture ${n} off.`,'ok');}
   changed();
  }else if(k==='tex'){cur.params[s.tex]=el.value;changed();}
  else if(['deg','degn','speed','speedn','tile','tilen','tint','bright'].includes(k))changed();
 });
 box.addEventListener('click',e=>{
  const b=e.target.closest('button[data-k]');if(!b||!cur)return;const k=b.dataset.k;e.preventDefault();
  if(k==='upload'){const n=+b.closest('[data-slot]').dataset.slot;const input=document.createElement('input');input.type='file';input.accept='.dds,image/*';
   input.onchange=async()=>{const f=input.files[0];if(!f)return;try{const t=await fileToRGBA(f,1024,true);t.name='Custom_'+f.name.replace(/\.[^.]+$/,'').replace(/[^A-Za-z0-9_]+/g,'_')+'.dds';cur.custom_textures=cur.custom_textures.filter(x=>x.name!==t.name);cur.custom_textures.push(t);ensureFinish();cur.params[SLOTS[n].tex]=t.name;if(!(parseFloat(pval(SLOTS[n].bright))>0))cur.params[SLOTS[n].bright]='8.000000';if(typeof renderCustomTex==='function')renderCustomTex();changed();msg(`${f.name} is now animated texture ${n}. It tiles, so seamless images work best.`,'ok');}catch(err){msg('Could not read '+f.name+': '+err.message,'err');}};input.click();}
  else if(k==='swap'){
   const a=SLOTS[1],b2=SLOTS[2],sc=vec('uvScroll'),tl=vec('uvTiling'),of=vec('uvOffset');
   const tex1=pval(a.tex),tint1=pval(a.tint),br1=pval(a.bright);cur.params[a.tex]=pval(b2.tex);cur.params[a.tint]=pval(b2.tint);cur.params[a.bright]=pval(b2.bright);cur.params[b2.tex]=tex1;cur.params[b2.tint]=tint1;cur.params[b2.bright]=br1;
   const swap=v=>[v[2],v[3],v[0],v[1]];setVec('uvScroll',swap(sc));setVec('uvTiling',swap(tl));setVec('uvOffset',swap(of));
   changed();msg('Animated textures 1 and 2 swapped.','ok');}
  else if(k==='parts'){q('tab-paint')?.click();q('parts')?.scrollIntoView({block:'center'});msg('Tick anim on each part that should play the animated textures.','ok');}
 });
 // Re-render when the skin or its finish changes elsewhere (Finish tab, presets,
 // opening another skin) - but never while someone is dragging a control here.
 let lastKey='';
 setInterval(()=>{if(typeof cur==='undefined'||!cur||box.contains(document.activeElement))return;const key=JSON.stringify([cur.id,cur.template_effect,cur.params,(cur.anim_parts||[]).filter(Boolean).length,(cur.custom_textures||[]).length,(B.textures||[]).length]);if(key!==lastKey){lastKey=key;render();}},400);
 return {render};
})();
