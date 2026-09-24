/* App shell: sidebar, tabbed inspector, viewport toolbars, menus, command
   palette and shortcuts. It only rearranges the existing controls - every id
   and handler hub.html and skin-studio.js bind stays attached to the same
   element - so the tools behave exactly as before in a calmer layout. */
'use strict';
(()=>{
 const q=id=>document.getElementById(id),$$=(s,r=document)=>[...r.querySelectorAll(s)];
 const store={get(k,d){try{const v=localStorage.getItem('devhub.'+k);return v===null?d:JSON.parse(v);}catch(e){return d;}},set(k,v){try{localStorage.setItem('devhub.'+k,JSON.stringify(v));}catch(e){}}};
 const typing=e=>/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||e.target.isContentEditable;
 const skinVisible=()=>q('tool-skin').style.display!=='none';
 const svg=d=>`<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
 const el=(tag,props={},...kids)=>{const n=Object.assign(document.createElement(tag),props);n.append(...kids);return n;};

 // ------------------------------------------------------------ sidebar
 const shell=q('shell');
 $$('#nav .item').forEach(i=>{i.title=i.querySelector('.label')?.textContent||'';});
 const setCollapsed=v=>{shell.classList.toggle('nav-collapsed',v);store.set('navCollapsed',v);q('nav-collapse').setAttribute('aria-label',v?'Expand sidebar':'Collapse sidebar');q('nav-collapse').title=(v?'Expand':'Collapse')+' sidebar ( [ )';};
 setCollapsed(store.get('navCollapsed',false));
 q('nav-collapse').onclick=()=>setCollapsed(!shell.classList.contains('nav-collapsed'));
 // the assets folder path is useful but long: show it as a hover detail
 const foot=q('foot');new MutationObserver(()=>{foot.title=foot.textContent;}).observe(foot,{childList:true,characterData:true,subtree:true});

 // ------------------------------------------------------------ menus
 let openMenu=null;
 function closeMenu(){if(!openMenu)return;openMenu.menu.classList.remove('open');openMenu.btn.setAttribute('aria-expanded','false');openMenu=null;}
 function toggleMenu(btn){
  const menu=q(btn.dataset.menu);if(!menu)return;
  if(openMenu?.menu===menu){closeMenu();return;}closeMenu();
  menu.classList.add('open');btn.setAttribute('aria-expanded','true');openMenu={menu,btn};
  const r=btn.getBoundingClientRect(),m=menu.getBoundingClientRect();
  let left=r.right-m.width;if(left<8)left=Math.min(r.left,innerWidth-m.width-8);
  let top=r.bottom+6;if(top+m.height>innerHeight-8)top=Math.max(8,r.top-m.height-6);
  menu.style.left=left+'px';menu.style.top=top+'px';
  menu.querySelector('button:not([hidden]),input,select')?.focus({preventScroll:true});
 }
 document.addEventListener('click',e=>{
  const b=e.target.closest('[data-menu]');if(b){e.preventDefault();toggleMenu(b);return;}
  if(openMenu&&!openMenu.menu.contains(e.target))closeMenu();
  else if(openMenu&&e.target.closest('.menu button[role=menuitem]'))closeMenu();
 });
 addEventListener('resize',closeMenu);
 // menus live on <body> so panels with overflow never clip them
 const adoptMenu=m=>{document.body.append(m);return m;};
 $$('.menu').forEach(adoptMenu);

 // ------------------------------------------------------------ inspector tabs
 const insp=q('inspector'),pane=n=>insp.querySelector(`[data-pane="${n}"]`);
 const setupFs=q('f_name').closest('fieldset'),look=q('look-editor'),finish=q('finish-controls'),icon=document.querySelector('.icon-options');
 q('inspector-lead').append(q('native-note'));
 pane('setup').append(setupFs);
 $$('.model-options').forEach(d=>d.open=true);
 pane('paint').append(look);
 pane('finish').append(finish);finish.open=true;finish.classList.add('flat');
 pane('icon').append(icon);icon.open=true;icon.classList.add('flat');
 if(q('ss-panel'))pane('layers').append(q('ss-panel'));
 q('smedit').hidden=true;
 q('ss-legacy-paint').open=true;
 // skin-studio adds a button that only focused the list; the list is always visible now
 $$('#more-menu button').forEach(b=>{if(!b.id&&/saved skins/i.test(b.textContent))b.remove();});
 $$('#more-menu button,#build-menu button').forEach(b=>b.setAttribute('role','menuitem'));
 const tabs=$$('#inspector [role=tab]');
 function showTab(name,focus){
  for(const t of tabs){const on=t.dataset.tab===name;t.setAttribute('aria-selected',on);t.tabIndex=on?0:-1;if(on&&focus)t.focus();}
  for(const p of $$('#inspector .pane'))p.hidden=p.dataset.pane!==name;
  store.set('tab',name);
 }
 tabs.forEach((t,i)=>{t.onclick=()=>showTab(t.dataset.tab);t.onkeydown=e=>{const d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0;if(!d)return;e.preventDefault();showTab(tabs[(i+d+tabs.length)%tabs.length].dataset.tab,true);};});
 showTab(store.get('tab','paint'));
 // Existing code reveals controls with scrollIntoView/focus; make that also
 // bring their tab forward instead of scrolling inside a hidden pane.
 const reveal=node=>{const p=node?.closest?.('#inspector .pane');if(p&&p.hidden)showTab(p.dataset.pane);};
 const siv=Element.prototype.scrollIntoView;Element.prototype.scrollIntoView=function(...a){reveal(this);return siv.apply(this,a);};
 insp.addEventListener('focusin',e=>reveal(e.target));

 // ------------------------------------------------------------ viewport toolbar
 const prev=q('smprev'),work=q('ss-workbar'),vbar=document.querySelector('#smprev .vbar');
 if(work){
  // 3D / split / UV as one segmented control on the left
  // attached first: q() looks ids up in the document, not in a detached node
  const seg=el('div',{className:'segmented',role:'group',ariaLabel:'Viewport layout'});
  work.prepend(seg);
  for(const id of ['ss-3d','ss-split','ss-uvonly'])seg.append(q(id));
  q('ss-3d').title='3D view';q('ss-split').title='3D and UV side by side';q('ss-uvonly').title='UV texture only';
  q('ss-split').textContent='Split';
  const ctx=el('div',{className:'tool-options'});
  const inkLabel=q('ss-ink').closest('label'),sizeLabel=q('ss-brushsize').closest('label');
  ctx.append(inkLabel,sizeLabel,q('ss-closepath'),q('ss-clearsel'));
  seg.after(ctx);
  const toolLabel=q('ss-tool').closest('label');toolLabel.hidden=true;

  // camera, display and capture live in menus at the right
  const right=el('div',{className:'vp-menus'});
  const menuBtn=(id,label,icon)=>{const b=el('button',{className:'icon',title:label,ariaLabel:label,innerHTML:svg(icon)});b.dataset.menu=id;b.setAttribute('aria-haspopup','menu');return b;};
  right.append(
   menuBtn('camera-menu','Camera',`<path d="M4 8.5h3l1.5-2h7l1.5 2h3v10H4z"/><circle cx="12" cy="13.3" r="3.3"/>`),
   menuBtn('display-menu','Display',`<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>`),
   menuBtn('capture-menu','Capture',`<rect x="3.5" y="5.5" width="17" height="13" rx="2.5"/><circle cx="12" cy="12" r="3.2"/>`));
  work.append(right);
  const cam=adoptMenu(el('div',{className:'menu',id:'camera-menu',role:'menu'}));
  const views=el('div',{className:'menu-grid'});$$('[data-camera]',work).forEach(b=>{b.setAttribute('role','menuitem');views.append(b);});
  cam.append(el('div',{className:'menu-label',textContent:'Views'}),views,el('hr'));
  for(const id of ['ss-fit','v_reset','ss-pieces'])if(q(id)){q(id).setAttribute('role','menuitem');cam.append(q(id));}
  q('ss-fit').textContent='Frame model';q('v_reset').textContent='Reset camera';
  const disp=adoptMenu(el('div',{className:'menu wide',id:'display-menu',role:'menu'}));
  const toggles=el('div',{className:'menu-toggles'});
  for(const id of ['v_spin','v_fx','v_nrm','v_regions','v_mask','v_wire'])if(q(id))toggles.append(q(id));
  disp.append(el('div',{className:'menu-label',textContent:'Show'}),toggles,el('hr'));
  for(const id of ['v_variant','v_exp','v_light','v_bg']){const l=q(id)?.closest('label');if(l){l.classList.add('menu-field');disp.append(l);}}
  const wire=q('ss-wire')?.closest('label'),flow=q('ss-flow')?.closest('label');
  if(wire||flow){disp.append(el('hr'));for(const l of [wire,flow])if(l){l.classList.add('menu-check');disp.append(l);}}
  const capture=adoptMenu(el('div',{className:'menu',id:'capture-menu',role:'menu'}));
  for(const id of ['v_shot','v_rec'])if(q(id)){q(id).setAttribute('role','menuitem');capture.append(q(id));}
  const wsReset=el('button',{id:'workspace-reset',textContent:'Reset panel sizes',role:'menuitem'});cam.append(el('hr'),wsReset);
  if(vbar)vbar.hidden=true;
 }
 q('viewwrap').append(q('meshinfo'));
 q('vinfo').innerHTML='<kbd>Click</kbd> paint a part <kbd>Drag</kbd> orbit <kbd>Shift</kbd> drag pan <kbd>Wheel</kbd> zoom <kbd>F</kbd> frame';

 // ------------------------------------------------------------ tool dock
 const TOOLS=[
  ['part','Select part','V',`<path d="M5 3.5 18.5 10l-6 1.8L10 18z"/><path d="m12.5 11.8 5 5"/>`],
  ['paint','Paint','B',`<path d="M18.6 3.2a2.1 2.1 0 0 1 3 3L12 15.8 9 12.9z"/><path d="M7.2 14.6c-2 0-3.6 1.6-3.6 3.6 0 1.2-.6 2-1.4 2.3 1 .9 2.5 1.4 4 1.4 2.6 0 4.7-2.1 4.7-4.7z"/>`],
  ['rubber','Erase paint','E',`<path d="m7.5 20.5-4-4a2 2 0 0 1 0-2.8L13.7 3.5a2 2 0 0 1 2.8 0l4 4a2 2 0 0 1 0 2.8L10.3 20.5z"/><path d="M20.5 20.5H10M8.5 8.7l6.8 6.8"/>`],
  ['patch','Correct part colour','C',`<path d="M12 3.5s6 6.4 6 10.5a6 6 0 0 1-12 0c0-4.1 6-10.5 6-10.5z"/>`],
  ['decal','Place decal','D',`<rect x="3.5" y="3.5" width="17" height="17" rx="2.5"/><circle cx="9" cy="9" r="1.8"/><path d="m20.5 15-5-5-11 10.5"/>`],
  ['pen','Pen selection','P',`<path d="M12 19.5 19.5 12l2 2-7.5 7.5z"/><path d="m18 13-1.5-7.5L3.5 3.5l2 13L13 18z"/><path d="m3.5 3.5 7.6 7.6"/><circle cx="12.5" cy="12" r="1.6"/>`],
  ['brush','Mask brush','M',`<circle cx="12" cy="12" r="8" stroke-dasharray="3 2.4"/><circle cx="12" cy="12" r="2.2"/>`],
  ['erase','Mask eraser','Shift+M',`<circle cx="12" cy="12" r="8" stroke-dasharray="3 2.4"/><path d="M8.5 12h7"/>`],
 ];
 const toolSel=q('ss-tool');
 if(toolSel){
  const dock=el('div',{id:'tool-dock',role:'toolbar',ariaLabel:'Tools',ariaOrientation:'vertical'});
  for(const [v,label,key,icon] of TOOLS){
   if(![...toolSel.options].some(o=>o.value===v))continue;
   const b=el('button',{className:'icon',innerHTML:svg(icon),title:`${label} (${key})`,ariaLabel:label});b.dataset.tool=v;
   b.onclick=()=>setTool(v);dock.append(b);
   if(v==='rubber'||v==='decal')dock.append(el('hr'));
  }
  prev.append(dock);
  const needs={ink:['paint'],size:['paint','rubber','brush','erase'],close:['pen'],clear:['pen','brush','erase','part']};
  let lastTool=null;
  const sync=()=>{const v=toolSel.value;if(v===lastTool)return;lastTool=v;
   for(const b of $$('button',dock))b.classList.toggle('on',b.dataset.tool===v);
   q('ss-ink').closest('label').hidden=!needs.ink.includes(v);q('ss-brushsize').closest('label').hidden=!needs.size.includes(v);
   q('ss-closepath').hidden=!needs.close.includes(v);q('ss-clearsel').hidden=!needs.clear.includes(v);};
  // skin-studio sets the tool by assigning .value, which fires no event
  setInterval(sync,200);sync();
  const LAYER_TOOLS=['paint','rubber','decal','pen','brush','erase'];
  window.setTool=v=>{toolSel.value=v;toolSel.dispatchEvent(new Event('change',{bubbles:true}));sync();
   // show the panel the tool works with, and let the tool set itself up
   showTab(LAYER_TOOLS.includes(v)?'layers':'paint');
   window.SkinStudio?.prepareTool?.(v).catch(e=>window.msg?.(e.message,'err'));};
 }
 function setTool(v){window.setTool?.(v);}

 // ------------------------------------------------------------ resizable panels
 const sm=q('sm');
 const defaults={left:252,right:340};let size={...defaults,...store.get('panels',{})};
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 function applySizes(){const w=sm.clientWidth||innerWidth;size.left=clamp(size.left,200,Math.min(420,w*.3));size.right=clamp(size.right,300,Math.min(560,w*.4));sm.style.setProperty('--left',size.left+'px');sm.style.setProperty('--right',size.right+'px');placeHandles();}
 const handles=['left','right'].map(side=>{
  const h=el('div',{className:'resizer',tabIndex:0,role:'separator',title:'Drag to resize · double-click to reset'});
  h.dataset.side=side;h.setAttribute('aria-orientation','vertical');h.setAttribute('aria-label',side==='left'?'Resize skins list':'Resize properties panel');
  h.onpointerdown=e=>{e.preventDefault();h.setPointerCapture(e.pointerId);h.classList.add('dragging');const x0=e.clientX,v0=size[side];
   h.onpointermove=m=>{size[side]=v0+(side==='left'?m.clientX-x0:x0-m.clientX);applySizes();};
   h.onpointerup=h.onpointercancel=()=>{h.onpointermove=null;h.classList.remove('dragging');store.set('panels',size);};};
  h.ondblclick=()=>{size[side]=defaults[side];applySizes();store.set('panels',size);};
  h.onkeydown=e=>{const d=e.key==='ArrowLeft'?-16:e.key==='ArrowRight'?16:0;if(!d)return;e.preventDefault();size[side]+=side==='left'?d:-d;applySizes();store.set('panels',size);};
  sm.append(h);return h;});
 function placeHandles(){handles[0].style.left=(size.left-3)+'px';handles[1].style.left=(sm.clientWidth-size.right-3)+'px';}
 q('workspace-reset')?.addEventListener('click',()=>{size={...defaults};applySizes();store.set('panels',size);});
 new ResizeObserver(applySizes).observe(sm);applySizes();

 // ------------------------------------------------------------ unsaved marker
 const saveBtn=q('savebtn');
 setInterval(()=>{let dirty=false;// cur and savedSignature are top-level lets in hub.html: shared by name, not on window
  try{dirty=!!(typeof cur!=='undefined'&&cur&&signature()!==savedSignature);}catch(e){}saveBtn.classList.toggle('dirty',dirty);saveBtn.title=dirty?'Unsaved changes · Save (Ctrl+S)':'Save (Ctrl+S)';},600);

 // ------------------------------------------------------------ command palette
 const nav=[...$$('#nav .item')].map(i=>({group:'Go to',label:i.querySelector('.label').textContent,run:()=>i.click()}));
 const onSkin=fn=>()=>{if(!skinVisible())showTool('skin');fn();};
 const btn=(id,label,group='Skin Maker',keys='')=>({group,label:label||q(id)?.textContent.trim(),keys,when:()=>q(id)&&!q(id).hidden&&!q(id).disabled,run:onSkin(()=>q(id).click())});
 function commands(){
  const list=[...nav,
   btn('newbtn','New skin'),btn('savebtn','Save skin','Skin Maker','Ctrl S'),btn('buildbtn','Build pack'),btn('installbtn','Build + copy overlay to game'),
   btn('uninstallbtn','Remove overlay from game'),btn('dupbtn','Duplicate skin'),btn('librarybtn','Browse old skins'),btn('movebtn','Move skin onto another model'),
   btn('sourcebtn','Extract skin source (ZIP)'),btn('pick_ingame','Start from an in-game skin'),btn('pick_texture','Apply my texture'),btn('native-textures','Extract native textures'),
   btn('ss-init','Start layers'),btn('ss-new','New paint layer','Layers','Ctrl Shift N'),btn('ss-fill','New colour layer','Layers'),btn('ss-image','New image layer','Layers'),
   btn('ss-decal-filebtn','Place PNG on model','Layers'),btn('ss-undo','Undo','Layers','Ctrl Z'),btn('ss-redo','Redo','Layers','Ctrl Shift Z'),
   btn('ss-png','Export colour PNG','Export'),btn('ss-uvexport','Export UV guide (SVG)','Export'),btn('ss-json','Export layers file','Export'),
   btn('v_shot','Screenshot PNG','Viewport'),btn('v_rec','Record 6 s clip','Viewport'),btn('ss-fit','Frame model','Viewport','F'),
   btn('v_spin','Toggle turntable','Viewport','T'),btn('v_fx','Toggle skin effect','Viewport'),btn('v_regions','Toggle regions','Viewport'),
   btn('v_mask','Toggle coverage','Viewport'),btn('v_wire','Toggle base only','Viewport'),btn('v_nrm','Toggle normal map','Viewport'),btn('ss-pieces','Find all parts','Viewport'),
   btn('ss-3d','3D view','Viewport','1'),btn('ss-split','Split 3D + UV view','Viewport','2'),btn('ss-uvonly','UV view','Viewport','3'),
   ...tabs.map(t=>({group:'Panel',label:t.textContent+' tab',run:onSkin(()=>showTab(t.dataset.tab))})),
   ...TOOLS.filter(t=>toolSel&&[...toolSel.options].some(o=>o.value===t[0])).map(([v,label,key])=>({group:'Tool',label,keys:key,run:onSkin(()=>setTool(v))})),
   ...$$('#sklist .sk').map(n=>({group:'Open skin',label:(n.querySelector('div')?.firstChild?.textContent||'').trim(),run:onSkin(()=>n.click())})),
   {group:'App',label:'Toggle sidebar',keys:'[',run:()=>setCollapsed(!shell.classList.contains('nav-collapsed'))},
   {group:'App',label:'Keyboard shortcuts',keys:'?',run:()=>openShortcuts()}];
  return list.filter(c=>c.label&&(!c.when||c.when()));
 }
 const pal=el('div',{id:'cmdk',hidden:true,role:'dialog',ariaModal:'true',ariaLabel:'Command palette'});
 pal.innerHTML=`<div class="cmdk-box"><div class="cmdk-input">${svg('<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4-4"/>')}<input id="cmdk-q" placeholder="Search tools, actions and skins…" autocomplete="off" spellcheck="false" role="combobox" aria-controls="cmdk-list" aria-expanded="true"><kbd>Esc</kbd></div><div id="cmdk-list" role="listbox"></div></div>`;
 document.body.append(pal);
 let items=[],sel=0;
 const score=(text,query)=>{text=text.toLowerCase();if(!query)return 1;if(text.includes(query))return 3-text.indexOf(query)/100;let i=0;for(const ch of query){i=text.indexOf(ch,i);if(i<0)return 0;i++;}return 1;};
 function renderPal(){
  const query=q('cmdk-q').value.trim().toLowerCase();
  items=commands().map(c=>({...c,s:Math.max(score(c.label,query),score(c.group+' '+c.label,query)*.9)})).filter(c=>c.s>0);
  if(query)items.sort((a,b)=>b.s-a.s);
  items=items.slice(0,60);sel=Math.min(sel,Math.max(0,items.length-1));
  const list=q('cmdk-list');list.innerHTML='';let group=null;
  if(!items.length)list.append(el('div',{className:'cmdk-empty',textContent:'No matches'}));
  items.forEach((c,i)=>{if(!query&&c.group!==group){group=c.group;list.append(el('div',{className:'cmdk-group',textContent:group}));}
   const row=el('div',{className:'cmdk-item'+(i===sel?' on':''),role:'option',id:'cmdk-'+i});row.setAttribute('aria-selected',i===sel);
   row.append(el('span',{textContent:c.label}),el('small',{textContent:query?c.group:''}));if(c.keys)row.append(el('kbd',{textContent:c.keys}));
   row.onmousemove=()=>{if(sel!==i){sel=i;mark();}};row.onclick=()=>runPal(i);list.append(row);});
  q('cmdk-q').setAttribute('aria-activedescendant','cmdk-'+sel);
 }
 function mark(){$$('.cmdk-item',pal).forEach((r,i)=>{r.classList.toggle('on',i===sel);r.setAttribute('aria-selected',i===sel);});pal.querySelector('.cmdk-item.on')?.scrollIntoView({block:'nearest'});q('cmdk-q').setAttribute('aria-activedescendant','cmdk-'+sel);}
 function runPal(i){const c=items[i];closePal();if(c)setTimeout(()=>{try{c.run();}catch(e){console.error(e);}},0);}
 let lastFocus=null;
 function openPal(){closeMenu();lastFocus=document.activeElement;pal.hidden=false;q('cmdk-q').value='';sel=0;renderPal();q('cmdk-q').focus();}
 function closePal(){pal.hidden=true;lastFocus?.focus?.({preventScroll:true});}
 q('cmdk-q').oninput=()=>{sel=0;renderPal();};
 q('cmdk-q').onkeydown=e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=(sel+(e.key==='ArrowDown'?1:-1)+items.length)%Math.max(1,items.length);mark();}else if(e.key==='Enter'){e.preventDefault();runPal(sel);}else if(e.key==='Escape'){e.preventDefault();closePal();}};
 pal.onclick=e=>{if(e.target===pal)closePal();};
 q('cmdk-open').onclick=openPal;

 // ------------------------------------------------------------ shortcuts sheet
 const SHORTCUTS=[['General',[['Ctrl K','Search and run commands'],['Ctrl S','Save skin'],['Ctrl Z / Ctrl Shift Z','Undo / redo layer edits'],['[','Collapse sidebar'],['?','This list'],['Esc','Close menus and dialogs']]],
  ['Viewport',[['Drag','Orbit'],['Shift drag / right drag','Pan'],['Wheel','Zoom'],['Click','Paint or select a part'],['Double-click','Toggle a region'],['F','Frame the model'],['T','Toggle turntable'],['1 / 2 / 3','3D, split or UV view'],['Arrows, + / −','Orbit and zoom (3D view focused)']]],
  ['Tools',TOOLS.map(([,label,key])=>[key,label])],
  ['Layers',[['Ctrl Shift N','New paint layer'],['F2','Rename selected layer'],['Delete','Delete selected layer'],['Space drag','Pan the UV view'],['Enter','Close pen path']]]];
 const sheet=el('div',{id:'shortcuts',hidden:true,role:'dialog',ariaModal:'true',ariaLabel:'Keyboard shortcuts'});
 sheet.innerHTML=`<div class="sheet-box"><div class="sheet-head"><h2>Keyboard shortcuts</h2><button class="icon ghost" id="shortcuts-close" aria-label="Close">${svg('<path d="M6 6l12 12M18 6 6 18"/>')}</button></div><div class="sheet-cols">${SHORTCUTS.map(([h,rows])=>`<section><h3>${h}</h3>${rows.map(([k,d])=>`<div class="kv"><span>${d}</span><span>${k.split(' / ').map(x=>`<kbd>${x}</kbd>`).join(' ')}</span></div>`).join('')}</section>`).join('')}</div></div>`;
 document.body.append(sheet);
 function openShortcuts(){closeMenu();sheet.hidden=false;q('shortcuts-close').focus();}
 const closeSheet=()=>{sheet.hidden=true;};
 q('shortcuts-close').onclick=closeSheet;sheet.onclick=e=>{if(e.target===sheet)closeSheet();};
 q('shortcuts-open').onclick=openShortcuts;

 // ------------------------------------------------------------ keyboard
 const toolKeys=Object.fromEntries(TOOLS.map(([v,,k])=>[k.toLowerCase(),v]));
 document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&(e.key.toLowerCase()==='k'||e.key.toLowerCase()==='p')){e.preventDefault();pal.hidden?openPal():closePal();return;}
  if(e.key==='Escape'){if(!sheet.hidden){closeSheet();return;}if(openMenu){const b=openMenu.btn;closeMenu();b.focus();return;}}
  if(typing(e)||e.ctrlKey||e.metaKey||e.altKey||!pal.hidden)return;
  if(e.key==='?'){e.preventDefault();openShortcuts();return;}
  if(e.key==='['){e.preventDefault();setCollapsed(!shell.classList.contains('nav-collapsed'));return;}
  if(!skinVisible()||e.target.closest?.('#ss-layers'))return;
  const k=(e.shiftKey?'shift+':'')+e.key.toLowerCase();
  if(k==='f'){e.preventDefault();q('ss-fit')?.click();return;}
  if(k==='t'){e.preventDefault();q('v_spin').click();return;}
  if(['1','2','3'].includes(k)){e.preventDefault();q(['ss-3d','ss-split','ss-uvonly'][+k-1])?.click();return;}
  if(toolKeys[k]){e.preventDefault();setTool(toolKeys[k]);}
 });
})();
