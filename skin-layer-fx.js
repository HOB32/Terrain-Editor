/* Layer FX: the Photoshop-style part of Skin Maker.

   Gradient and pattern layers are generated into ordinary pixel layers (so the build bakes them
   like any other layer), mapped along the gun itself by default - a UV map is scattered islands,
   so a gradient laid across it looks random on the model - or across the UV map on request.

   The animated finish is a layer in the same stack. The game plays one Multiscroll effect over
   the colour map, sampled through one mask texture; that mask is made here from the stack: the
   finish's own area (whole gun, chosen parts, or a painted mask) times the transparency of every
   visible layer above it. So a texture with see-through parts over the finish shows the finish
   through exactly those parts, and anything under the finish is covered by it where it plays.

   Also lays the inspector out like Photoshop's Essentials workspace: panel group on top, the
   Layers panel docked underneath and always visible. */
'use strict';
window.LayerFX=(()=>{
 const L=window.SkinStudio?.layers;if(!L)return {};
 const q=id=>document.getElementById(id);
 const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
 const rgb=h=>[1,3,5].map(i=>parseInt(String(h||'#ffffff').slice(i,i+2),16)||0);
 const fract=v=>v-Math.floor(v);
 const smooth=(e0,e1,x)=>{const t=clamp((x-e0)/((e1-e0)||1e-6));return t*t*(3-2*t);};
 const store={get(k,d){try{const v=localStorage.getItem('h1z1-fx-'+k);return v==null?d:JSON.parse(v);}catch(e){return d;}},set(k,v){try{localStorage.setItem('h1z1-fx-'+k,JSON.stringify(v));}catch(e){}}};

 // ------------------------------------------------------------ gradient presets
 const PRESETS={
  'Fire':[[0,'#2b0000',1],[.45,'#e0401a',1],[.8,'#f0b429',1],[1,'#fff3b0',1]],
  'Chrome':[[0,'#3a3f47',1],[.35,'#f4f6f8',1],[.5,'#6d7580',1],[.75,'#e8ecf0',1],[1,'#2a2e33',1]],
  'Gold':[[0,'#5a3a0a',1],[.4,'#d4a017',1],[.6,'#fff0a0',1],[1,'#7a5210',1]],
  'Rainbow':[[0,'#ff2d2d',1],[.2,'#ff9a1f',1],[.4,'#ffe81f',1],[.6,'#2fd05a',1],[.8,'#2f7bff',1],[1,'#a02fff',1]],
  'Sunset':[[0,'#2b1055',1],[.5,'#d53a9d',1],[1,'#fca06a',1]],
  'Ice':[[0,'#0b2a4a',1],[.5,'#5fc8ff',1],[1,'#f2fbff',1]],
  'Toxic':[[0,'#0d1f00',1],[.5,'#4cd41a',1],[1,'#e4ff5a',1]],
  'Blood':[[0,'#120000',1],[.6,'#8a0b0b',1],[1,'#e02020',1]],
  'Fade to clear':[[0,'#ffffff',1],[1,'#ffffff',0]],
 };
 const customGradients=()=>store.get('gradients',{});
 const stopsOf=g=>(g.stops||[]).map(s=>({at:clamp(+s.at||0),c:rgb(s.color),a:clamp(s.alpha??1)})).sort((x,y)=>x.at-y.at);
 function gradColour(stops,t){
  if(!stops.length)return [255,255,255,255];
  if(t<=stops[0].at)return [...stops[0].c,stops[0].a*255];
  for(let i=1;i<stops.length;i++){const a=stops[i-1],b=stops[i];if(t<=b.at){const f=(t-a.at)/((b.at-a.at)||1e-6);return [0,1,2].map(k=>a.c[k]+(b.c[k]-a.c[k])*f).concat((a.a+(b.a-a.a)*f)*255);}}
  const z=stops.at(-1);return [...z.c,z.a*255];
 }

 // ------------------------------------------------------------ where each texel is on the gun
 // Rasterise the material's triangles into UV space, storing each texel's model position in the
 // gun's side plane: `a` along the gun, `b` up it, both in gun-lengths (isotropic, for patterns)
 // and the box-normalised versions (0..1 each way, for gradients and fades).
 const b64=(s,T)=>{const r=atob(s),u=Uint8Array.from(r,c=>c.charCodeAt(0));return new T(u.buffer);};
 const posCache=new Map();
 function positionMap(w,h){
  const model=L.model(),material=L.material();if(!model)throw Error('Wait for the model to load.');
  const key=model.actor+'|'+material+'|'+w+'x'+h;if(posCache.has(key))return posCache.get(key);
  const meshes=model.meshes.filter((m,i)=>model.meshTextures[i]?.color?.toLowerCase()===material);
  let mn=[1e9,1e9,1e9],mx=[-1e9,-1e9,-1e9];const decoded=meshes.map(m=>({p:b64(m.positions,Float32Array),uv:m.uvs?b64(m.uvs,Float32Array):null,ix:b64(m.indices,Uint32Array)}));
  for(const {p}of decoded)for(let i=0;i<p.length;i+=3)for(let k=0;k<3;k++){mn[k]=Math.min(mn[k],p[i+k]);mx[k]=Math.max(mx[k],p[i+k]);}
  const along=(mx[0]-mn[0])>=(mx[2]-mn[2])?0:2,len=Math.max(1e-6,mx[along]-mn[along]),tall=Math.max(1e-6,mx[1]-mn[1]);
  const A=new Float32Array(w*h),Bv=new Float32Array(w*h),cov=new Uint8Array(w*h);
  for(const {p,uv,ix}of decoded){if(!uv)continue;
   for(let t=0;t<ix.length;t+=3){const v=[ix[t],ix[t+1],ix[t+2]];
    const P=v.map(j=>[uv[j*2]*w,uv[j*2+1]*h]),Q=v.map(j=>[(p[j*3+along]-mn[along])/len,(p[j*3+1]-mn[1])/len]);
    const area=(P[1][0]-P[0][0])*(P[2][1]-P[0][1])-(P[2][0]-P[0][0])*(P[1][1]-P[0][1]);if(Math.abs(area)<1e-9)continue;
    const x0=Math.max(0,Math.floor(Math.min(P[0][0],P[1][0],P[2][0]))),x1=Math.min(w-1,Math.ceil(Math.max(P[0][0],P[1][0],P[2][0])));
    const y0=Math.max(0,Math.floor(Math.min(P[0][1],P[1][1],P[2][1]))),y1=Math.min(h-1,Math.ceil(Math.max(P[0][1],P[1][1],P[2][1])));
    if(x1-x0>w*.9&&y1-y0>h*.9)continue;   // broken geometry spanning the whole map
    for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){const px=x+.5,py=y+.5;
     const w0=((P[1][0]-px)*(P[2][1]-py)-(P[2][0]-px)*(P[1][1]-py))/area,w1=((P[2][0]-px)*(P[0][1]-py)-(P[0][0]-px)*(P[2][1]-py))/area,w2=1-w0-w1;
     if(w0<-.02||w1<-.02||w2<-.02)continue;const i=y*w+x;A[i]=Q[0][0]*w0+Q[1][0]*w1+Q[2][0]*w2;Bv[i]=Q[0][1]*w0+Q[1][1]*w1+Q[2][1]*w2;cov[i]=1;}}}
  // grow into the gutters so filtering and mipmaps never reach an unset texel
  for(let pass=0;pass<6;pass++){const add=[];for(let y=0;y<h;y++)for(let x=0;x<w;x++){const i=y*w+x;if(cov[i])continue;for(const [dx,dy]of [[1,0],[-1,0],[0,1],[0,-1]]){const X=x+dx,Y=y+dy;if(X<0||Y<0||X>=w||Y>=h)continue;const j=Y*w+X;if(cov[j]===1){add.push(i,j);break;}}}
   if(!add.length)break;for(let k=0;k<add.length;k+=2){A[add[k]]=A[add[k+1]];Bv[add[k]]=Bv[add[k+1]];cov[add[k]]=2;}for(let k=0;k<add.length;k+=2)cov[add[k]]=1;}
  const map={A,B:Bv,cov,ratio:tall/len};posCache.set(key,map);if(posCache.size>6)posCache.delete(posCache.keys().next().value);return map;
 }
 // Per texel: iso (a,b) in gun lengths and box (u,v) in 0..1, from the gun or from the UV map.
 function coords(mapping,w,h){
  if(mapping==='uv')return i=>{const x=(i%w+.5)/w,y=(Math.floor(i/w)+.5)/h;return [x,y,x,y];};
  const m=positionMap(w,h);return i=>[m.A[i],m.B[i],m.A[i],m.B[i]/m.ratio];
 }
 function workSize(){const d=L.doc();const s=Math.min(1,2048/Math.max(d.width,d.height));return [Math.round(d.width*s),Math.round(d.height*s)];}
 function finish(l,out,w,h){
  const d=L.doc(),c=L.make(w,h);c.getContext('2d').putImageData(new ImageData(out,w,h),0,0);
  let final=c;if(w!==d.width||h!==d.height){final=L.make(d.width,d.height);const x=final.getContext('2d');x.imageSmoothingQuality='high';x.drawImage(c,0,0,d.width,d.height);}
  const parts=(l.gradient||l.pattern)?.parts||[];
  if(parts.length){const m=L.partMask(parts,d.width,d.height);if(m){const x=final.getContext('2d');x.globalCompositeOperation='destination-in';x.drawImage(m,0,0);x.globalCompositeOperation='source-over';}}
  l.image=final.toDataURL();
 }
 function fadeFactor(f,u,v){
  if(!f||f.type==='none'||!f.type)return 1;
  let t;if(f.type==='radial'){t=Math.hypot(u-(f.cx??.5),v-(f.cy??.5))/0.7071;}
  else{const r=(+f.angle||0)*Math.PI/180;t=((u-.5)*Math.cos(r)+(v-.5)*Math.sin(r))+.5;}
  const s=clamp(+f.start??0),e=clamp(+f.end??1);let k=1-smooth(Math.min(s,e),Math.max(s,e)+1e-4,t);if(s>e)k=1-k;return f.invert?1-k:k;
 }

 // ------------------------------------------------------------ gradient layer
 function renderGradient(l){
  const g=l.gradient,[w,h]=workSize(),C=coords(g.mapping,w,h),stops=stopsOf(g),out=new Uint8ClampedArray(w*h*4);
  const r=(+g.angle||0)*Math.PI/180,dx=Math.cos(r),dy=Math.sin(r),cx=g.cx??.5,cy=g.cy??.5,scale=Math.max(.01,+g.scale||1),cycles=Math.max(1,+g.cycles||1);
  for(let i=0;i<w*h;i++){const [,,u,v]=C(i),x=u-cx,y=v-cy;let t;
   if(g.type==='radial')t=Math.hypot(x,y)/(.7071*scale);
   else if(g.type==='angle')t=fract((Math.atan2(y,x)-r)/(2*Math.PI));
   else if(g.type==='diamond'){const a=x*dx+y*dy,b=-x*dy+y*dx;t=(Math.abs(a)+Math.abs(b))/(.7071*scale);}
   else t=(x*dx+y*dy)/scale+.5;
   t*=cycles;if(g.repeat==='repeat')t=fract(t);else if(g.repeat==='reflect'){t=fract(t/2)*2;if(t>1)t=2-t;}else t=clamp(t);
   if(g.reverse)t=1-t;
   const c=gradColour(stops,t),k=fadeFactor(g.fade,u,v);out.set([c[0],c[1],c[2],c[3]*k],i*4);}
  finish(l,out,w,h);
 }

 // ------------------------------------------------------------ pattern layer
 const hash=(x,y)=>{const s=Math.sin(x*127.1+y*311.7)*43758.5453;return s-Math.floor(s);};
 function vnoise(x,y){const X=Math.floor(x),Y=Math.floor(y),fx=x-X,fy=y-Y,ux=fx*fx*(3-2*fx),uy=fy*fy*(3-2*fy);const a=hash(X,Y),b=hash(X+1,Y),c=hash(X,Y+1),d=hash(X+1,Y+1);return a+(b-a)*ux+(c-a)*uy+(a-b-c+d)*ux*uy;}
 const fbm=(x,y,seed)=>{let s=0,amp=.5,f=1;for(let o=0;o<4;o++){s+=amp*vnoise(x*f+seed*17.3,y*f-seed*9.1);f*=2;amp*=.5;}return s/0.9375;};
 const PATTERNS={
  stripes:(x,y,p)=>{const t=fract(x),s=Math.max(.001,p.soft);return (1-smooth(p.duty-s,p.duty+s,t))*smooth(0,s,t)+(t<s?0:0);},
  checker:(x,y)=>((Math.floor(x)+Math.floor(y))&1),
  dots:(x,y,p)=>{const dx=fract(x)-.5,dy=fract(y)-.5;return 1-smooth(p.duty*.5-p.soft,p.duty*.5+p.soft,Math.hypot(dx,dy));},
  hex:(x,y,p)=>{const H=1.7320508,m=(v,n)=>v-n*Math.floor(v/n),ax=m(x,1)-.5,ay=m(y,H)-H/2,bx=m(x-.5,1)-.5,by=m(y-H/2,H)-H/2;const [gx,gy]=ax*ax+ay*ay<bx*bx+by*by?[ax,ay]:[bx,by],px=Math.abs(gx),py=Math.abs(gy),d=Math.max(px*.5+py*.8660254,px);return smooth(p.duty*.5-p.soft,p.duty*.5+p.soft,d);},   /* honeycomb: colour 2 is the cell border */
  zigzag:(x,y,p)=>{const t=fract(y+Math.abs(fract(x)-.5)*1.5);return t<p.duty?1:0;},
  waves:(x,y,p)=>{const t=fract(y+Math.sin(x*Math.PI*2)*.25);return 1-smooth(p.duty-p.soft,p.duty+p.soft,t);},
  camo:(x,y,p)=>{const n=fbm(x*.6,y*.6,p.seed);return n>1-p.duty?1:(p.three&&n<p.duty*.6?2:0);},
  noise:(x,y,p)=>fbm(x,y,p.seed),
 };
 async function renderPattern(l){
  const p=l.pattern,[w,h]=workSize(),C=coords(p.mapping,w,h),out=new Uint8ClampedArray(w*h*4);
  const A=rgb(p.colorA),Bc=rgb(p.colorB),Cc=rgb(p.colorC||'#000000'),aa=clamp(p.alphaA??1)*255,ab=clamp(p.alphaB??1)*255,ac=clamp(p.alphaC??1)*255;
  const r=(+p.rotation||0)*Math.PI/180,cs=Math.cos(r),sn=Math.sin(r),scale=Math.max(.2,+p.scale||8);
  const opt={duty:clamp(p.duty??.5,.01,.99),soft:clamp(p.soft??.03,0,.25),seed:+p.seed||1,three:!!p.threeColour};
  let tile=null;if(p.type==='custom'){if(!p.upload)throw Error('Choose an image for the custom pattern.');const im=await L.pixels(p.upload);tile=im;}
  const fn=PATTERNS[p.type]||PATTERNS.stripes;
  for(let i=0;i<w*h;i++){const [a,b,u,v]=C(i),x=(a*cs-b*sn)*scale,y=(a*sn+b*cs)*scale,k=fadeFactor(p.fade,u,v);
   if(tile){const tx=Math.floor(fract(x)*tile.width),ty=Math.floor(fract(y)*tile.height),j=(ty*tile.width+tx)*4;out.set([tile.data[j],tile.data[j+1],tile.data[j+2],tile.data[j+3]*k],i*4);continue;}
   const m=fn(x,y,opt);
   if(m===2){out.set([Cc[0],Cc[1],Cc[2],ac*k],i*4);continue;}
   out.set([A[0]+(Bc[0]-A[0])*m,A[1]+(Bc[1]-A[1])*m,A[2]+(Bc[2]-A[2])*m,(aa+(ab-aa)*m)*k],i*4);}
  finish(l,out,w,h);
 }
 async function renderLayer(l){if(l.kind==='gradient')renderGradient(l);else if(l.kind==='pattern')await renderPattern(l);}

 // ------------------------------------------------------------ adding layers
 const uid=()=>crypto.randomUUID();
 async function addGradient(preset='Fire'){const d=await L.readyDocument();const stops=(PRESETS[preset]||customGradients()[preset]||PRESETS.Fire).map(([at,color,alpha])=>({at,color,alpha}));
  const l={id:uid(),name:'Gradient '+preset,kind:'gradient',after_paint:true,visible:true,blend:'normal',opacity:1,color:'#ffffff',
   gradient:{type:'linear',mapping:'model',angle:0,scale:1,cx:.5,cy:.5,cycles:1,repeat:'none',reverse:false,stops,fade:{type:'none',angle:0,start:0,end:1,invert:false},parts:[]}};
  L.status('Drawing the gradient along the gun…');renderGradient(l);if(d!==L.doc())return;L.pushLayer(l);showProps();}
 async function addPattern(type='stripes'){const d=await L.readyDocument();
  const l={id:uid(),name:'Pattern '+type,kind:'pattern',after_paint:true,visible:true,blend:'normal',opacity:1,color:'#ffffff',
   pattern:{type,mapping:'model',colorA:'#111111',colorB:'#f0b429',colorC:'#5a6332',alphaA:1,alphaB:1,alphaC:1,scale:10,rotation:45,duty:.5,soft:.03,seed:1,threeColour:false,fade:{type:'none',angle:0,start:0,end:1,invert:false},parts:[],upload:null}};
  L.status('Laying the pattern on the gun…');await renderPattern(l);if(d!==L.doc())return;L.pushLayer(l);showProps();}
 async function addAnimation(){const d=await L.readyDocument(),have=d.layers.find(l=>l.kind==='animation');
  if(have){L.select(have.id);showProps();L.status('This material already has its animated finish layer - move it up or down the stack to decide what covers it.');return;}
  // switch the finish on (slot 1) if nothing plays yet, the same way its card does
  const slot=document.querySelector('#anim-layers [data-slot="1"] [data-k="on"]');if(slot&&!slot.checked&&!document.querySelector('#anim-layers [data-k="on"]:checked')){slot.checked=true;slot.dispatchEvent(new Event('change',{bubbles:true}));}
  L.pushLayer({id:uid(),name:'Animated finish',kind:'animation',after_paint:true,visible:true,blend:'normal',opacity:1,color:'#ffffff',anim:{area:'whole',parts:[]}});
  showProps();L.status('Animated finish added to the stack. It plays wherever the layers above it are transparent.');}

 // ------------------------------------------------------------ another colour map (_C) over the base
 // A whole colour map laid exactly over this material's own _C: another skin's map for the same
 // model (same UV layout), a first/third-person variant, or the user's own file. It sits directly
 // on the base - under paint layers and part colours - and blends, fades and masks like any layer.
 const dlg=document.createElement('dialog');dlg.id='fx-cmaps';dlg.className='fixdlg';
 dlg.innerHTML=`<div class="fixdlg-head"><h2>Add a colour map (_C) on top</h2><input id="fx-cq" type="search" placeholder="Search game colour maps: m16a4, ak47, shotgun…" aria-label="Search colour maps"><button type="button" id="fx-cclose" class="sm">Close</button></div>
  <div id="fx-cgrid" class="fixdlg-grid" role="listbox" aria-label="Colour maps"></div>
  <div class="fixdlg-foot" style="display:flex;gap:8px;align-items:center"><button type="button" id="fx-cown" class="primary sm">Use my own _C (PNG / DDS)…</button><span>Maps made for another model use a different UV layout and will look scrambled; pick one for this gun.</span></div>`;
 document.body.append(dlg);
 const isColourMap=n=>/_c(_3p)?\.dds$|_c_[a-z0-9_]*\.dds$|_colou?r[a-z0-9_]*\.dds$/i.test(n);
 let cmapToken=0;
 async function searchColourMaps(text){const n=++cmapToken,grid=q('fx-cgrid');grid.innerHTML='<p class="fixdlg-more">Searching…</p>';
  try{const r=await (await fetch('/api/studio/textures?limit=120&q='+encodeURIComponent(text))).json();if(n!==cmapToken)return;
   const list=(r.textures||[]).map(t=>t.name).filter(isColourMap);
   grid.innerHTML=list.length?list.map(name=>`<button type="button" class="fixdlg-item" data-cmap="${esc(name)}" title="${esc(name)}"><img alt="" data-src="${esc(name)}"><span>${esc(name.replace(/\.dds$/i,''))}</span></button>`).join(''):'<p class="fixdlg-more">No colour maps match. Try the gun\'s name (m16a4, ak47, pumpshotgun…).</p>';
   grid.querySelectorAll('img[data-src]').forEach(im=>{im.onerror=()=>im.removeAttribute('src');im.src=texUrl(im.dataset.src,128);});}
  catch(e){grid.innerHTML='<p class="fixdlg-more">'+esc(e.message)+'</p>';}}
 async function openColourMaps(){await L.readyDocument();
  const stem=L.material().replace(/\.dds$/i,'').replace(/_c(_3p)?$/i,'').replace(/^.*_Hub_[a-z]+_[0-9a-f]+_/i,'');
  q('fx-cq').value=stem;dlg.showModal();q('fx-cq').focus();await searchColourMaps(stem);}
 async function addColourMap(url,label){const d=await L.readyDocument(),im=await L.img(url);if(d!==L.doc())return;
  const c=L.make(d.width,d.height),x=c.getContext('2d');x.imageSmoothingQuality='high';x.drawImage(im,0,0,d.width,d.height);
  const l={id:uid(),name:label,kind:'colormap',visible:true,blend:'normal',opacity:1,color:'#ffffff',image:c.toDataURL(),colormap:{source:label,size:[im.width,im.height]}};
  // directly on the base _C: the bottom of the ordinary (under-paint) group
  L.remember();d.layers.unshift(l);L.select(l.id);L.changed();showProps();
  L.status(`${label} added directly over ${L.material()}. Lower its opacity, change its blend or mask it to mix the two.`);}
 q('fx-cclose').onclick=()=>dlg.close();
 q('fx-cq').oninput=()=>{clearTimeout(q('fx-cq')._t);q('fx-cq')._t=setTimeout(()=>{const t=q('fx-cq').value.trim();if(t.length>=2)searchColourMaps(t);},250);};
 q('fx-cgrid').onclick=e=>{const b=e.target.closest('[data-cmap]');if(!b)return;dlg.close();const name=b.dataset.cmap;
  addColourMap(texUrl(name,Math.max(L.doc()?.width||1024,L.doc()?.height||1024)),name).catch(L.fail);};
 q('fx-cown').onclick=()=>{const input=document.createElement('input');input.type='file';input.accept='.dds,.png,.jpg,.jpeg,.webp';
  input.onchange=async()=>{const f=input.files[0];if(!f)return;dlg.close();try{const t=await fileToRGBA(f,4096,false);await addColourMap(customPreview(t),f.name);}catch(e){L.fail(e);}};input.click();};

 // ------------------------------------------------------------ the animation mask from the stack
 const MASK=512;let maskTimer=0,maskJob=0;
 function scheduleMask(){clearTimeout(maskTimer);maskTimer=setTimeout(()=>compileMask().catch(e=>L.fail(e)),350);}
 async function alphaOf(url,w,h){const im=await L.img(url),c=L.make(w,h),x=c.getContext('2d');x.drawImage(im,0,0,w,h);return x.getImageData(0,0,w,h).data;}
 async function compileMask(){
  const d=L.doc(),job=++maskJob;if(!d||typeof cur==='undefined'||!cur)return;
  const idx=d.layers.findIndex(l=>l.kind==='animation'),own=d.layers[idx];
  const stale=(cur.custom_textures||[]).filter(t=>/^AnimMask_/.test(t.name));
  if(!own){   // no animation layer: hand the mask back to the finish's own settings
   if(/^AnimMask_/.test(String(cur.params?.maskTexture||''))){cur.params.maskTexture='White_Mask.dds';cur.custom_textures=cur.custom_textures.filter(t=>!/^AnimMask_/.test(t.name));await window.syncEffect?.();}
   return;}
  const w=MASK,h=MASK,val=new Float32Array(w*h).fill(own.visible===false?0:clamp(own.opacity??1));
  const a=own.anim||{};
  if(a.area==='parts'&&a.parts?.length){const m=L.partMask(a.parts,w,h);if(m){const md=m.getContext('2d').getImageData(0,0,w,h).data;for(let i=0;i<w*h;i++)val[i]*=md[i*4+3]/255;}}
  if(own.mask){const md=await alphaOf(own.mask,w,h);for(let i=0;i<w*h;i++)val[i]*=md[i*4+3]/255;}
  for(const l of d.layers.slice(idx+1)){
   if(l.visible===false||l.kind==='animation')continue;const op=clamp(l.opacity??1);if(!op)continue;
   const px=l.image?await alphaOf(l.image,w,h):null,mk=l.mask?await alphaOf(l.mask,w,h):null;
   for(let i=0;i<w*h;i++){const cover=(px?px[i*4+3]/255:1)*op*(mk?mk[i*4+3]/255:1);val[i]*=1-cover;}}
  if(job!==maskJob||d!==L.doc())return;
  const rgba=new Uint8ClampedArray(w*h*4);for(let i=0;i<w*h;i++){const v=Math.round(val[i]*255);rgba[i*4]=rgba[i*4+1]=rgba[i*4+2]=v;rgba[i*4+3]=255;}
  const c=L.make(w,h);c.getContext('2d').putImageData(new ImageData(rgba,w,h),0,0);
  let bin='';for(let i=0;i<rgba.length;i+=0x8000)bin+=String.fromCharCode.apply(null,rgba.subarray(i,i+0x8000));
  let sum=0;for(let i=0;i<rgba.length;i+=997)sum=(sum*31+rgba[i])>>>0;   // a new name per mask: the viewer caches textures by name
  const name=`AnimMask_${String(cur.id||'draft').replace(/\W/g,'')}_${sum.toString(36)}.dds`;
  if(stale.some(t=>t.name===name)&&cur.params?.maskTexture===name)return;
  cur.custom_textures=(cur.custom_textures||[]).filter(t=>!/^AnimMask_/.test(t.name));
  cur.custom_textures.push({name,w,h,rgba:btoa(bin),preview:c.toDataURL()});
  // One mask decides where the finish plays: parts are folded in above, so every part stays "on"
  // and the finish's own template mask is replaced by this one.
  Object.assign(cur.params||(cur.params={}),{maskTexture:name,maskSelector:'1.000000 1.000000 1.000000 0.000000',maskScaleOffset:'0.000000 0.000000 0.000000 0.000000'});
  cur.ignore_template_mask=false;const n=typeof partCount==='function'?partCount():3;cur.anim_parts=Array(n).fill(true);
  await window.syncEffect?.();window.renderCustomTex?.();
 }
 L.onChange(scheduleMask);

 // ------------------------------------------------------------ Properties for the new kinds
 const props=document.createElement('section');props.id='fx-props';props.hidden=true;
 q('ss-layerprops').prepend(props);
 let renderTimer=0;
 function edit(mut,rerender=true){const l=L.layer();if(!l)return;L.remember();mut(l);
  clearTimeout(renderTimer);renderTimer=setTimeout(async()=>{try{if(rerender)await renderLayer(l);L.changed();}catch(e){L.fail(e);}},rerender?160:0);}
 const opt=(v,list)=>list.map(([k,t])=>`<option value="${k}" ${String(v)===String(k)?'selected':''}>${t}</option>`).join('');
 function partChips(sel){const n=typeof partCount==='function'?Math.min(partCount(),64):3,set=new Set(sel||[]);return Array.from({length:n},(_,i)=>`<button type="button" class="chip ${set.has(i)?'on':''}" data-part="${i}">${String.fromCharCode(65+(i%26))}${i>=26?Math.floor(i/26):''}</button>`).join('');}
 function fadeRows(f){f=f||{};return `<div class="fx-sub"><b>Fade</b>
  <label class="fx-row">Type<select data-f="fade.type">${opt(f.type||'none',[['none','No fade'],['linear','Linear'],['radial','Radial']])}</select></label>
  <label class="fx-row">Angle °<input type="number" data-f="fade.angle" value="${f.angle||0}" min="-360" max="360"></label>
  <label class="fx-row">Start %<input type="range" data-f="fade.start" min="0" max="100" value="${Math.round((f.start??0)*100)}" data-pct></label>
  <label class="fx-row">End %<input type="range" data-f="fade.end" min="0" max="100" value="${Math.round((f.end??1)*100)}" data-pct></label>
  <label class="fx-check"><input type="checkbox" data-f="fade.invert" ${f.invert?'checked':''}> Invert fade</label></div>`;}
 function gradientBar(g){const stops=stopsOf(g);return `linear-gradient(90deg,${stops.map(s=>`rgba(${s.c.join(',')},${s.a}) ${Math.round(s.at*100)}%`).join(',')})`;}
 function renderProps(){
  const l=L.layer();props.hidden=!l||!['gradient','pattern','animation'].includes(l?.kind);if(props.hidden){props.innerHTML='';return;}
  if(l.kind==='gradient'){const g=l.gradient;
   props.innerHTML=`<h3>Gradient</h3>
   <div class="fx-gbar" style="background:${gradientBar(g)},repeating-conic-gradient(#555 0 25%,#333 0 50%) 0 0/12px 12px"></div>
   <div class="fx-stops">${g.stops.map((s,i)=>`<div class="fx-stop" data-i="${i}"><input type="color" value="${s.color}" data-s="color" title="Stop colour"><input type="range" min="0" max="100" value="${Math.round(s.at*100)}" data-s="at" title="Position"><input type="range" min="0" max="100" value="${Math.round((s.alpha??1)*100)}" data-s="alpha" title="Opacity at this stop (0 = see-through)"><button type="button" data-s="del" title="Remove stop" ${g.stops.length<=2?'disabled':''}>✕</button></div>`).join('')}</div>
   <div class="fx-row2"><button type="button" data-act="addstop">+ Stop</button><select data-act="preset"><option value="">Presets…</option>${Object.keys(PRESETS).map(k=>`<option>${k}</option>`).join('')}${Object.keys(customGradients()).length?`<optgroup label="My gradients">${Object.keys(customGradients()).map(k=>`<option>${k}</option>`).join('')}</optgroup>`:''}</select><button type="button" data-act="savegrad" title="Keep this gradient in your presets">Save gradient</button></div>
   <label class="fx-row">Style<select data-f="type">${opt(g.type,[['linear','Linear'],['radial','Radial'],['angle','Angle'],['diamond','Diamond']])}</select></label>
   <label class="fx-row">Map on<select data-f="mapping">${opt(g.mapping,[['model','Along the gun'],['uv','UV map']])}</select></label>
   <label class="fx-row">Angle °<input type="number" data-f="angle" value="${g.angle}" min="-360" max="360"></label>
   <label class="fx-row">Scale<input type="range" data-f="scale" min="10" max="300" value="${Math.round(g.scale*100)}" data-pct></label>
   <label class="fx-row">Repeat<select data-f="repeat">${opt(g.repeat,[['none','Once'],['repeat','Repeat'],['reflect','Reflect']])}</select></label>
   <label class="fx-row">Cycles<input type="number" data-f="cycles" value="${g.cycles}" min="1" max="40"></label>
   <label class="fx-row">Centre X %<input type="range" data-f="cx" min="0" max="100" value="${Math.round(g.cx*100)}" data-pct></label>
   <label class="fx-row">Centre Y %<input type="range" data-f="cy" min="0" max="100" value="${Math.round(g.cy*100)}" data-pct></label>
   <label class="fx-check"><input type="checkbox" data-f="reverse" ${g.reverse?'checked':''}> Reverse</label>
   ${fadeRows(g.fade)}<div class="fx-sub"><b>Only on parts</b><div class="chips" data-parts>${partChips(g.parts)}</div></div>`;}
  else if(l.kind==='pattern'){const p=l.pattern;
   props.innerHTML=`<h3>Pattern</h3>
   <label class="fx-row">Pattern<select data-f="type">${opt(p.type,[['stripes','Stripes'],['checker','Checker'],['dots','Dots'],['hex','Hex'],['zigzag','Zigzag'],['waves','Waves'],['camo','Camo'],['noise','Noise'],['custom','My image (tiled)']])}</select></label>
   ${p.type==='custom'?`<div class="fx-row2"><button type="button" data-act="upload">Choose image…</button><small>${p.upload?'image set':'no image yet'}</small></div>`:`
   <div class="fx-colours"><label>Colour 1<input type="color" data-f="colorA" value="${p.colorA}"><input type="range" data-f="alphaA" min="0" max="100" value="${Math.round(p.alphaA*100)}" data-pct title="Opacity (0 = see-through)"></label>
   <label>Colour 2<input type="color" data-f="colorB" value="${p.colorB}"><input type="range" data-f="alphaB" min="0" max="100" value="${Math.round(p.alphaB*100)}" data-pct title="Opacity (0 = see-through)"></label>
   ${p.type==='camo'?`<label>Colour 3<input type="color" data-f="colorC" value="${p.colorC}"><input type="range" data-f="alphaC" min="0" max="100" value="${Math.round(p.alphaC*100)}" data-pct></label>`:''}</div>
   <label class="fx-row">Amount<input type="range" data-f="duty" min="1" max="99" value="${Math.round(p.duty*100)}" data-pct title="Stripe width, dot size, camo coverage"></label>
   <label class="fx-row">Softness<input type="range" data-f="soft" min="0" max="25" value="${Math.round(p.soft*100)}" data-pct></label>
   ${p.type==='camo'||p.type==='noise'?`<label class="fx-row">Seed<input type="number" data-f="seed" value="${p.seed}" min="1" max="999"></label>`:''}
   ${p.type==='camo'?`<label class="fx-check"><input type="checkbox" data-f="threeColour" ${p.threeColour?'checked':''}> Three colours</label>`:''}`}
   <label class="fx-row">Map on<select data-f="mapping">${opt(p.mapping,[['model','Along the gun'],['uv','UV map']])}</select></label>
   <label class="fx-row">Size<input type="range" data-f="scale" min="1" max="80" value="${p.scale}"></label>
   <label class="fx-row">Rotation °<input type="number" data-f="rotation" value="${p.rotation}" min="-360" max="360"></label>
   ${fadeRows(p.fade)}<div class="fx-sub"><b>Only on parts</b><div class="chips" data-parts>${partChips(p.parts)}</div></div>`;}
  else{const a=l.anim||(l.anim={area:'whole',parts:[]});
   props.innerHTML=`<h3>Animated finish</h3><p class="ss-help">Plays over everything below it. Layers above cover it: where they are see-through (opacity 0, transparent pixels, transparent pattern colours or gradient stops) the animation shows. Opacity sets how strongly it plays.</p>
   <label class="fx-row">Plays on<select data-a="area">${opt(a.area,[['whole','The whole gun'],['parts','Chosen parts'],['mask','Painted mask only']])}</select></label>
   ${a.area==='parts'?`<div class="chips" data-parts>${partChips(a.parts)}</div>`:''}
   ${a.area==='mask'?`<p class="ss-help">Paint the area with the Mask brush (or pen), then press <b>Mask</b> in the Layers panel. ${l.mask?'A painted mask is set.':'No mask painted yet.'}</p>`:''}
   <div class="fx-row2"><button type="button" data-act="animcards">Edit animated textures…</button></div>
   <p class="ss-help">The game plays one animated finish per gun (up to two animated textures). Its area comes from this layer's place in the stack.</p>`;}
 }
 function setPath(obj,path,v){const k=path.split('.');let o=obj;for(const p of k.slice(0,-1))o=o[p]||(o[p]={});o[k.at(-1)]=v;}
 props.addEventListener('input',e=>{const el=e.target,f=el.dataset.f,s=el.dataset.s,l=L.layer();if(!l)return;
  if(f){const box=l.gradient||l.pattern;let v=el.type==='checkbox'?el.checked:el.type==='range'||el.type==='number'?+el.value:el.value;if(el.dataset.pct!=null)v=v/100;
   edit(()=>setPath(box,f,v),true);if(el.tagName==='SELECT'||el.type==='checkbox')setTimeout(renderProps,200);}
  else if(s&&l.gradient){const i=+el.closest('[data-i]').dataset.i,st=l.gradient.stops[i];edit(()=>{if(s==='color')st.color=el.value;else if(s==='at')st.at=+el.value/100;else if(s==='alpha')st.alpha=+el.value/100;});props.querySelector('.fx-gbar').style.background=gradientBar(l.gradient)+',repeating-conic-gradient(#555 0 25%,#333 0 50%) 0 0/12px 12px';}
  else if(el.dataset.a==='area'&&l.anim){edit(()=>{l.anim.area=el.value;},false);setTimeout(renderProps,50);}
 });
 props.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;const l=L.layer();if(!l)return;
  try{
   if(b.dataset.part!=null){const box=l.kind==='animation'?l.anim:(l.gradient||l.pattern),i=+b.dataset.part,set=new Set(box.parts||[]);set.has(i)?set.delete(i):set.add(i);edit(()=>{box.parts=[...set].sort((x,y)=>x-y);},l.kind!=='animation');b.classList.toggle('on');}
   else if(b.dataset.s==='del'){const i=+b.closest('[data-i]').dataset.i;edit(()=>l.gradient.stops.splice(i,1));setTimeout(renderProps,50);}
   else if(b.dataset.act==='addstop'){edit(()=>{const s=l.gradient.stops;s.push({at:.5,color:'#ffffff',alpha:1});s.sort((x,y)=>x.at-y.at);});setTimeout(renderProps,50);}
   else if(b.dataset.act==='savegrad'){const name=prompt('Name this gradient:','My gradient');if(!name)return;const all=customGradients();all[name]=l.gradient.stops.map(s=>[s.at,s.color,s.alpha??1]);store.set('gradients',all);renderProps();L.status(`Gradient "${name}" saved to your presets.`);}
   else if(b.dataset.act==='upload'){const input=document.createElement('input');input.type='file';input.accept='image/*,.dds';input.onchange=async()=>{const f=input.files[0];if(!f)return;const t=await fileToRGBA(f,1024,false);edit(()=>{l.pattern.upload=customPreview(t);});setTimeout(renderProps,300);};input.click();}
   else if(b.dataset.act==='animcards'){if(q('fx-animfold'))q('fx-animfold').open=true;q('anim-layers')?.scrollIntoView({block:'start'});}
  }catch(err){L.fail(err);}
 });
 props.addEventListener('change',e=>{const el=e.target;if(el.dataset.act==='preset'&&el.value){const l=L.layer(),src=PRESETS[el.value]||customGradients()[el.value];if(l?.gradient&&src){edit(()=>{l.gradient.stops=src.map(([at,color,alpha])=>({at,color,alpha}));l.name='Gradient '+el.value;});setTimeout(renderProps,200);}}});
 // re-render the panel when the selected layer changes
 let lastSel=null;setInterval(()=>{const l=L.layer(),key=l?l.id+':'+l.kind:null;if(key!==lastSel&&!props.contains(document.activeElement)){lastSel=key;renderProps();}},250);

 // ------------------------------------------------------------ Essentials layout: docked Layers panel
 const insp=q('inspector');
 function showProps(){q('tab-layers')?.click();}
 if(insp&&q('ss-layers')){
  const layersTab=q('tab-layers');if(layersTab)layersTab.textContent='Properties';
  const dock=document.createElement('section');dock.id='ps-dock';dock.setAttribute('aria-label','Layers');
  dock.innerHTML=`<div id="ps-grip" role="separator" aria-orientation="horizontal" aria-label="Resize the Layers panel" tabindex="0"></div>
   <div class="ps-head"><b>Layers</b><span id="ps-count"></span><span style="flex:1"></span><div class="ps-add"><button type="button" id="ps-addbtn" class="primary sm" aria-haspopup="menu">+ Add layer ▾</button>
    <div id="ps-addmenu" class="ps-menu" role="menu" hidden>
     <button role="menuitem" data-add="paint">Paint layer</button><button role="menuitem" data-add="colour">Solid colour</button>
     <button role="menuitem" data-add="gradient">Gradient</button><button role="menuitem" data-add="pattern">Pattern</button>
     <button role="menuitem" data-add="colormap">Colour map (_C)…</button>
     <button role="menuitem" data-add="image">Image…</button><button role="menuitem" data-add="texture">Tiled game texture</button>
     <button role="menuitem" data-add="decal">Decal on model…</button><hr><button role="menuitem" data-add="animation">✦ Animated finish</button></div></div></div>
   <div id="ps-opts"></div><div id="ps-list"></div>
   <div class="ps-foot"><button type="button" id="ps-mask" title="Mask the selected layer to the current selection (part, pen or mask brush)">Mask</button><button type="button" id="ps-unmask" title="Remove the selected layer's mask">Unmask</button><span style="flex:1"></span><button type="button" id="ps-dup" title="Duplicate layer">⧉</button><button type="button" id="ps-del" title="Delete layer">🗑</button></div>`;
  insp.append(dock);
  q('ps-opts').append(q('ss-quickprops'));q('ps-list').append(q('ss-layers'));
  q('ps-count').append(q('ss-count'));q('ss-panel').querySelector('.ss-add-row')?.setAttribute('hidden','');
  q('ss-panel').querySelector('.ss-stack-heading')?.setAttribute('hidden','');q('ss-layer-help')?.setAttribute('hidden','');
  q('ps-dock')&&(dock.style.setProperty('--ps-dock',store.get('dock',46)+'%'));
  const menu=q('ps-addmenu');
  q('ps-addbtn').onclick=e=>{e.stopPropagation();menu.hidden=!menu.hidden;};document.addEventListener('click',()=>menu.hidden=true);
  menu.onclick=async e=>{const b=e.target.closest('[data-add]');if(!b)return;menu.hidden=true;const k=b.dataset.add;
   try{if(k==='paint')q('ss-new').click();else if(k==='colour')q('ss-fill').click();else if(k==='image')q('ss-image').click();else if(k==='decal')q('ss-decal-filebtn').click();
    else if(k==='texture'){await window.SkinStudio.texLayers.add({});showProps();}
    else if(k==='colormap')await openColourMaps();
    else if(k==='gradient')await addGradient();else if(k==='pattern')await addPattern();else if(k==='animation')await addAnimation();}catch(err){L.fail(err);}};
  q('ps-mask').onclick=()=>q('ss-mask').click();q('ps-unmask').onclick=()=>q('ss-maskclear').click();
  q('ps-dup').onclick=()=>q('ss-duplicate').click();q('ps-del').onclick=()=>q('ss-delete').click();
  q('ps-list').addEventListener('click',e=>{if(e.target.closest('[data-layer]'))setTimeout(showProps,0);});
  const grip=q('ps-grip');grip.onpointerdown=e=>{e.preventDefault();grip.setPointerCapture(e.pointerId);const top=insp.getBoundingClientRect();
   grip.onpointermove=m=>{const pct=clamp((top.bottom-m.clientY)/top.height*100,18,82);dock.style.setProperty('--ps-dock',pct+'%');};
   grip.onpointerup=()=>{grip.onpointermove=null;store.set('dock',parseFloat(dock.style.getPropertyValue('--ps-dock'))||46);};};
  grip.ondblclick=()=>{dock.style.setProperty('--ps-dock','46%');store.set('dock',46);};
  insp.classList.add('ps-essentials');
 }
 // ------------------------------------------------------------ Properties: the selected layer first
 (function tidyProperties(){
  const panel=q('ss-panel');if(!panel)return;
  for(const el of [panel.querySelector('.ss-label'),panel.querySelector('h2'),panel.querySelector('.ss-add-row'),panel.querySelector('.ss-stack-heading')])if(el)el.style.display='none';
  const status=q('ss-status'),layerProps=q('ss-layerprops');
  const empty=document.createElement('div');empty.id='fx-noselect';empty.className='fx-empty';
  empty.innerHTML='<b>No layer selected</b><span>Pick a layer in the Layers panel, or press <b>+ Add layer</b>. Right-click a layer for more.</span>';
  status.after(empty);empty.after(layerProps);layerProps.after(q('ss-history'));
  const anim=document.createElement('details');anim.className='fx-fold';anim.id='fx-animfold';anim.innerHTML='<summary>Animated textures (the finish)</summary>';
  if(q('anim-layers'))anim.append(q('anim-layers'));q('ss-history').after(anim);
  const mat=document.createElement('details');mat.className='fx-fold';mat.innerHTML='<summary>Material</summary>';
  mat.append(q('ss-material').closest('.ss-field'),q('ss-isolate').closest('.ss-row'));anim.after(mat);
  setInterval(()=>{const l=L.layer();empty.hidden=!!l;if(l?.kind==='animation'&&!anim.dataset.opened){anim.open=true;anim.dataset.opened='1';}if(l?.kind!=='animation')delete anim.dataset.opened;},300);
 })();

 // ------------------------------------------------------------ menus that stay on screen
 function placeMenu(menu,button){menu.classList.remove('up');const r=button.getBoundingClientRect(),room=innerHeight-r.bottom-10,above=r.top-10;
  if(menu.scrollHeight>room&&above>room){menu.classList.add('up');menu.style.maxHeight=above+'px';}else menu.style.maxHeight=room+'px';}
 if(q('ps-addbtn'))q('ps-addbtn').addEventListener('click',()=>{if(!q('ps-addmenu').hidden)placeMenu(q('ps-addmenu'),q('ps-addbtn'));});

 // ------------------------------------------------------------ layer actions: right-click menu, merge down
 async function mergeDown(){
  const d=L.doc(),l=L.layer();if(!d||!l)throw Error('Choose a layer first.');
  const i=d.layers.indexOf(l),below=d.layers[i-1];
  if(!below)throw Error('There is no layer below this one to merge into.');
  if(l.kind==='animation'||below.kind==='animation')throw Error('The animated finish has no pixels, so it cannot be merged.');
  if(!!l.after_paint!==!!below.after_paint)throw Error('These two layers sit on either side of the part colours; move them next to each other first.');
  const w=d.width,h=d.height,n=w*h*4;
  async function rgba(layer){if(layer.image){const p=await L.pixels(layer.image);return p.data;}const c=rgb(layer.color),a=new Uint8ClampedArray(n);for(let k=0;k<n;k+=4){a[k]=c[0];a[k+1]=c[1];a[k+2]=c[2];a[k+3]=255;}return a;}
  const base=await rgba(below),top=await rgba(l),bm=below.mask?(await L.pixels(below.mask)).data:null,tm=l.mask?(await L.pixels(l.mask)).data:null;
  const bo=below.visible===false?0:(below.opacity??1),to=l.visible===false?0:(l.opacity??1),blend=window.SkinStudio.blend,out=new Uint8ClampedArray(n);
  L.status('Merging…');
  for(let k=0;k<n;k+=4){const lower=[base[k],base[k+1],base[k+2],base[k+3]*bo*(bm?bm[k+3]/255:1)];
   out.set(blend(lower,[top[k],top[k+1],top[k+2],top[k+3]],to*(tm?tm[k+3]/255:1),l.blend||'normal'),k);}
  const c=L.make(w,h);c.getContext('2d').putImageData(new ImageData(out,w,h),0,0);
  if(d!==L.doc())return;L.remember();
  Object.assign(below,{image:c.toDataURL(),kind:'paint',opacity:1,visible:true,name:below.name+' + '+l.name});
  for(const k of ['gradient','pattern','texfill','colormap','mask','source','transform','decal'])delete below[k];
  d.layers.splice(i,1);L.select(below.id);L.changed();L.status(`Merged into "${below.name}".`);
 }
 const ctx=document.createElement('div');ctx.id='fx-ctx';ctx.className='ps-menu';ctx.setAttribute('role','menu');ctx.hidden=true;document.body.append(ctx);
 const ITEMS=[['rename','Rename…','F2'],['dup','Duplicate','Ctrl J'],['merge','Merge down','Ctrl E'],['-'],['up','Move up','Ctrl ]'],['down','Move down','Ctrl ['],['hide','Hide / show',''],['-'],['mask','Mask from selection',''],['invert','Invert mask',''],['unmask','Clear mask',''],['-'],['del','Delete','Del']];
 async function run(k){try{const click=id=>q(id)?.click(),l=L.layer();
  if(!l&&k!=='-')throw Error('Choose a layer first.');
  if(k==='rename'){const n=prompt('Layer name:',l.name);if(n&&n.trim()){L.remember();l.name=n.trim().slice(0,80);L.changed();}}
  else if(k==='dup')click('ss-duplicate');else if(k==='del')click('ss-delete');else if(k==='up')click('ss-up');else if(k==='down')click('ss-down');
  else if(k==='hide'){L.remember();l.visible=l.visible===false;L.changed();}
  else if(k==='mask')click('ss-mask');else if(k==='unmask')click('ss-maskclear');else if(k==='invert')click('ss-invert');
  else if(k==='merge')await mergeDown();}catch(err){L.fail(err);}}
 q('ps-list')?.addEventListener('contextmenu',e=>{const row=e.target.closest('[data-row]');if(!row)return;e.preventDefault();L.select(row.dataset.row);
  const d=L.doc(),l=L.layer(),i=d?.layers.indexOf(l)??-1;
  ctx.innerHTML=ITEMS.map(([k,t,key])=>k==='-'?'<hr>':`<button role="menuitem" data-c="${k}" ${(k==='merge'&&(i<1||l?.kind==='animation'||d.layers[i-1]?.kind==='animation'))||(k==='unmask'&&!l?.mask)?'disabled':''}><span>${t}</span><kbd>${key}</kbd></button>`).join('');
  ctx.hidden=false;ctx.style.left=Math.min(e.clientX,innerWidth-ctx.offsetWidth-8)+'px';ctx.style.top=Math.max(8,Math.min(e.clientY,innerHeight-ctx.offsetHeight-8))+'px';ctx.querySelector('button:not([disabled])')?.focus();});
 ctx.addEventListener('click',e=>{const b=e.target.closest('[data-c]');if(!b||b.disabled)return;ctx.hidden=true;run(b.dataset.c);});
 ctx.addEventListener('keydown',e=>{if(e.key==='Escape'){ctx.hidden=true;}else if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();const bs=[...ctx.querySelectorAll('button:not([disabled])')],i=bs.indexOf(document.activeElement);bs[(i+(e.key==='ArrowDown'?1:-1)+bs.length)%bs.length]?.focus();}});
 document.addEventListener('click',e=>{if(!ctx.contains(e.target))ctx.hidden=true;});

 // ------------------------------------------------------------ Photoshop shortcuts
 const PAINTING=['paint','rubber','brush','erase'];
 window.addEventListener('keydown',e=>{
  if(q('tool-skin')?.style.display==='none'||/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||e.target.isContentEditable||document.querySelector('dialog[open]'))return;
  const mod=e.ctrlKey||e.metaKey,k=e.key,d=L.doc(),l=L.layer();
  const stop=()=>{e.preventDefault();e.stopPropagation();};
  if(mod&&!e.shiftKey&&k.toLowerCase()==='j'){stop();run('dup');return;}
  if(mod&&!e.shiftKey&&k.toLowerCase()==='e'){stop();run('merge');return;}
  if(mod&&(k===']'||k==='[')){stop();run(k===']'?'up':'down');return;}
  if(e.altKey&&(k===']'||k==='[')&&d&&l){stop();const j=d.layers.indexOf(l)+(k===']'?1:-1);if(d.layers[j])L.select(d.layers[j].id);return;}
  if(mod||e.altKey)return;
  if((k==='['||k===']')&&PAINTING.includes(q('ss-tool')?.value)){stop();const s=q('ss-brushsize');s.value=Math.max(1,Math.min(200,+s.value+(k===']'?5:-5)));s.dispatchEvent(new Event('input'));L.status('Brush size '+s.value);return;}
  if(/^[0-9]$/.test(k)&&l){stop();L.remember();l.opacity=k==='0'?1:+k/10;L.changed();L.status(`${l.name}: opacity ${Math.round(l.opacity*100)}%`);return;}
  const tool={b:'paint',e:'rubber',v:'part'}[k.toLowerCase()];
  if(tool&&q('ss-tool')){stop();q('ss-tool').value=tool;q('ss-tool').dispatchEvent(new Event('change',{bubbles:true}));window.SkinStudio.prepareTool?.(tool);L.status({paint:'Brush (B): paint on the model or the UV map.',rubber:'Eraser (E): erase the active layer.',part:'Select part (V): click a part of the gun.'}[tool]);}
 },true);
 if(q('ps-dock')){const help=document.createElement('button');help.type='button';help.textContent='⌨';help.title='Shortcuts: Ctrl J duplicate · Ctrl E merge down · Ctrl ] / [ move up/down · Alt ] / [ select above/below · 1–0 opacity · B brush · E eraser · V select part · [ ] brush size · Ctrl Z undo · right-click a layer for more';
  help.onclick=()=>L.status(help.title);q('ps-dock').querySelector('.ps-foot').prepend(help);}

 return {addGradient,addPattern,addAnimation,compileMask,renderLayer,positionMap,mergeDown,PRESETS};
})();
