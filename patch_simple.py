p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)


# ---- shader: painted parts win over the animated finish
rep("float m=sel*mk*uFx;",
    "float painted=clamp(pm.r*uRC0.a+pm.g*uRC1.a+pm.b*uRC2.a,0.,1.); float m=sel*mk*uFx*(1.-painted);")

# ---- click (no drag) = paint
rep("let downAt=null; cv.addEventListener('dblclick',",
    "let downAt=null; cv.addEventListener('mousedown',e=>{ downAt={x:e.clientX,y:e.clientY,b:e.button}; }); "
    "cv.addEventListener('mouseup',e=>{ if(!downAt||downAt.b!==0||Math.hypot(e.clientX-downAt.x,e.clientY-downAt.y)>4) return; "
    "const ch=pick(e.clientX,e.clientY); if(ch>=0&&window.onPartClick) window.onPartClick(ch); }); cv.addEventListener('dblclick',")

# ---- UI
old_ui_start = s.index('            <div class="row"><label>Applies to</label>')
old_ui_end = s.index('            <div id="customtex" class="note"></div>') + len('            <div id="customtex" class="note"></div>')
old_block = s[old_ui_start:old_ui_end]
adv = old_block.replace('<div class="row"><label>Quick colours</label><span id="qc" style="display:flex;',
                        '<div class="row" hidden><label>Quick colours</label><span id="qc" style="display:flex;')
# drop the old quick-colour note (the paint bar replaces it)
n0 = adv.index('            <div class="note" style="margin-left:126px">Paints a region')
n1 = adv.index("</div>", n0) + 6
adv = adv[:n0] + adv[n1:].lstrip("\n")
# presets move out of Advanced
pr = '            <div class="row"><label>Preset</label><span style="display:flex;gap:4px;flex-wrap:wrap" id="presets"></span></div>\n'
assert pr in adv
adv = adv.replace(pr, "")
new_ui = '''            <div class="step"><b>Paint the gun</b> &mdash; pick a colour, then click a part of the gun in the 3D view.</div>
            <div id="palette" class="palette"></div>
            <div id="parts" class="parts"></div>
            <div class="step" style="margin-top:12px"><b>Animated finish</b> (optional) &mdash; a moving shine on every part you have not painted.</div>
            <div style="display:flex;gap:4px;flex-wrap:wrap;margin:6px 0 4px" id="presets"></div>
            <details id="adv" style="margin-top:12px"><summary style="cursor:pointer;color:var(--dim)">Advanced: effect regions, template, raw parameters, texture upload</summary>
''' + adv + '''
            </details>'''
s = s[:old_ui_start] + new_ui + s[old_ui_end:]

rep("</style>", """.step{color:var(--fg,#ddd);font-size:13px;margin:4px 0 6px}
.palette{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.sw{width:30px;height:30px;border-radius:6px;border:2px solid #0006;cursor:pointer;padding:0;position:relative}
.sw.on{outline:2px solid var(--acc,#e8a33a);outline-offset:2px}
.sw.erase{background:repeating-conic-gradient(#555 0 25%,#333 0 50%) 0 0/12px 12px;color:#fff;font-size:15px;line-height:26px}
.parts{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.part{display:flex;align-items:center;gap:6px;padding:4px 8px;border:1px solid #fff2;border-radius:6px;font-size:12px;cursor:pointer;background:#fff1}
.part i{width:14px;height:14px;border-radius:3px;border:1px solid #0008;display:inline-block}
</style>""")

# ---- JS
rep("// ---- quick region colours", """// ---- simple paint tool
const PALETTE=[['Gold','#d4a017'],['Steel','#b9bec6'],['Black','#121212'],['White','#f2f2f2'],['Red','#b3191f'],['Orange','#e0701a'],['Yellow','#f0d020'],['Green','#2f8f3a'],['Olive','#5a6332'],['Teal','#18a0a0'],['Blue','#1f55c8'],['Purple','#7a2fc0'],['Pink','#e0569a'],['Tan','#b89a6a']];
let brush='#d4a017';
function drawPalette(){ const el=$('#palette'); el.innerHTML=''; for(const [n,c] of PALETTE){ const b=document.createElement('button'); b.className='sw'+(brush===c?' on':''); b.style.background=c; b.title=n; b.onclick=()=>{ brush=c; drawPalette(); }; el.append(b); }
  const ci=document.createElement('input'); ci.type='color'; ci.title='custom colour'; ci.value=brush&&brush[0]==='#'?brush:'#d4a017'; ci.style.cssText='width:34px;height:32px;padding:0;border:0;background:none;cursor:pointer'; ci.oninput=()=>{ brush=ci.value; el.querySelectorAll('.sw').forEach(x=>x.classList.remove('on')); }; el.append(ci);
  const er=document.createElement('button'); er.className='sw erase'+(brush===null?' on':''); er.textContent='\\u00d7'; er.title='Eraser: click a part to remove its paint'; er.onclick=()=>{ brush=null; drawPalette(); }; el.append(er);
  const all=document.createElement('button'); all.className='sm'; all.textContent='Paint whole gun'; all.onclick=()=>{ [0,1,2].forEach(paintPart); }; el.append(all); }
function drawParts(){ const el=$('#parts'); if(!el||!cur) return; el.innerHTML=''; const cov=(window.lastRegions||[]); (cur.region_colors||[]).forEach((r,i)=>{ const d=document.createElement('span'); d.className='part'; d.title='Click to paint this part with the selected colour'; d.innerHTML=`<i style="background:${r.on?r.color:'transparent'}"></i>Part ${'ABC'[i]}${cov[i]!=null?` <small style="opacity:.6">${Math.round(cov[i]*100)}%</small>`:''} <small style="opacity:.7">${r.on?'painted':'original'}</small>`; d.onclick=()=>paintPart(i); el.append(d); }); }
function paintPart(ch){ cur.region_colors=cur.region_colors||qcDefault(); if(brush===null){ cur.region_colors[ch].on=false; msg(`Part ${'ABC'[ch]} back to original`,'ok'); } else { cur.region_colors[ch]={on:true,color:brush}; lastQC=brush; msg(`Part ${'ABC'[ch]} painted ${brush}`,'ok'); } syncQC(); }
window.onPartClick=ch=>paintPart(ch);
// ---- quick region colours""")
rep("V.P.rc[i]=[parseInt(h.substr(1,2),16)/255,parseInt(h.substr(3,2),16)/255,parseInt(h.substr(5,2),16)/255,r.on?1:0]; }); }",
    "V.P.rc[i]=[parseInt(h.substr(1,2),16)/255,parseInt(h.substr(3,2),16)/255,parseInt(h.substr(5,2),16)/255,r.on?1:0]; }); drawParts(); }")
rep("const m=await api('/api/skin/model?actor='+encodeURIComponent(actor)); if(token!==modelToken) return;",
    "const m=await api('/api/skin/model?actor='+encodeURIComponent(actor)); if(token!==modelToken) return; window.lastRegions=m.regions||[]; drawParts();")
s = s.replace("function qcDefault(){", "drawPalette();\nfunction qcDefault(){", 1)
open(p, "w", encoding="utf-8").write(s)
print("ok")
