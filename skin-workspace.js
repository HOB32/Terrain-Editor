/* Accessible workspace splitters. Layout preferences never enter skin files. */
'use strict';
(()=>{
 const q=id=>document.getElementById(id),root=q('sm'),preview=q('smprev');
 const defaults={left:270,right:285,shelf:.34,split:.5};let values={...defaults};
 try{const v=JSON.parse(localStorage.getItem('h1z1-workspace')||'{}');for(const k in values)if(Number.isFinite(v[k]))values[k]=v[k];}catch(e){}
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v)),handles=[];
 function apply(){const width=root.clientWidth;if(!width)return;values.left=clamp(values.left,210,Math.max(210,width-600));values.right=clamp(values.right,245,Math.max(245,width-values.left-350));values.shelf=clamp(values.shelf,.2,.65);values.split=clamp(values.split,.2,.8);root.style.setProperty('--workspace-left',values.left+'px');root.style.setProperty('--workspace-right',values.right+'px');root.style.setProperty('--workspace-shelf',values.shelf*100+'%');preview.style.setProperty('--workspace-split',values.split/(1-values.split));position();}
 function store(){try{localStorage.setItem('h1z1-workspace',JSON.stringify(values));}catch(e){}}
 function position(){for(const h of handles){const {kind}=h.dataset;h.hidden=innerWidth<=950||(kind==='split'&&!preview.classList.contains('ss-split'));const r=root.getBoundingClientRect(),v=q('viewwrap').getBoundingClientRect(),p=preview.getBoundingClientRect();if(kind==='left'||kind==='right'){h.style.left=(kind==='left'?values.left:root.clientWidth-values.right)-4+'px';h.style.top='0';h.style.height='100%';h.setAttribute('aria-valuenow',Math.round(values[kind]));}else if(kind==='shelf'){h.style.left='0';h.style.top=q('smlist').getBoundingClientRect().bottom-r.top-4+'px';h.style.width=values.left+'px';h.setAttribute('aria-valuenow',Math.round(values.shelf*100));}else{h.style.left=p.left-r.left+'px';h.style.top=v.bottom-r.top-4+'px';h.style.width=p.width+'px';h.setAttribute('aria-valuenow',Math.round(values.split*100));}}}
 for(const [kind,label,vertical]of [['left','Resize saved skins and editing panel',true],['right','Resize layers panel',true],['shelf','Resize saved skins list',false],['split','Resize 3D and UV views',false]]){
  const h=document.createElement('div');h.className='workspace-resizer '+(vertical?'vertical':'horizontal');h.dataset.kind=kind;h.tabIndex=0;h.setAttribute('role','separator');h.setAttribute('aria-label',label);h.setAttribute('aria-orientation',vertical?'vertical':'horizontal');h.setAttribute('aria-valuemin',vertical?(kind==='left'?210:245):20);h.setAttribute('aria-valuemax',vertical?1200:(kind==='shelf'?65:80));h.title=label+' · drag or use arrow keys · double-click to reset';root.append(h);handles.push(h);
  h.onpointerdown=e=>{e.preventDefault();h.setPointerCapture(e.pointerId);h.classList.add('dragging');const start={x:e.clientX,y:e.clientY,value:values[kind]},total=q('viewwrap').clientHeight+q('ss-uvwrap').clientHeight;
   h.onpointermove=e=>{values[kind]=start.value+(kind==='left'?e.clientX-start.x:kind==='right'?start.x-e.clientX:(e.clientY-start.y)/(kind==='shelf'?root.clientHeight:total));apply();};
   h.onpointerup=h.onpointercancel=()=>{h.onpointermove=null;h.classList.remove('dragging');store();};
  };
  h.ondblclick=()=>{values[kind]=defaults[kind];apply();store();};
  h.onkeydown=e=>{if(e.key==='Home')values[kind]=defaults[kind];else if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){const sign=['ArrowRight','ArrowDown'].includes(e.key)?1:-1;values[kind]+=sign*(vertical?16:.03)*(e.shiftKey?3:1);}else return;e.preventDefault();apply();store();};
 }
 const reset=document.createElement('button');reset.textContent='Reset workspace';reset.id='workspace-reset';reset.onclick=()=>{values={...defaults};apply();store();};q('ss-fit').after(reset);
 new ResizeObserver(position).observe(preview);new ResizeObserver(position).observe(q('viewwrap'));new ResizeObserver(()=>{apply();}).observe(root);apply();
})();
