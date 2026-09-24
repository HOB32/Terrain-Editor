p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()


def rep(old, new, count=1):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, count)


# ---- shader: hue-preserving effect + quick region colours
rep("uniform vec4 uTil,uScr,uOff,uT1,uT2,uSel,uMSO;", "uniform vec4 uTil,uScr,uOff,uT1,uT2,uSel,uMSO,uRC0,uRC1,uRC2;")
rep("""      vec3 p1=toLin(texture2D(uP1,R*(vUV*uTil.xy)+uScr.xy*uTime+uOff.xy).rgb)*toLin(uT1.rgb); vec3 p2=toLin(texture2D(uP2,vUV*uTil.zw+uScr.zw*uTime+uOff.zw).rgb)*toLin(uT2.rgb);
      vec3 fx=(p1*uB1+p2*uB2)/max(uBloom,1.)*0.35;
      // skinned surface: the pattern replaces most of the base colour and adds emissive glow
      vec3 fxAlb=clamp(fx*0.5,0.,1.); albedo=mix(albedo,mix(albedo*0.25,fxAlb,0.85),m);""",
    """      // quick region colours (solid paint per paint-mask region, keeps the texture's surface detail)
      float lum0=dot(albedo,vec3(0.3,0.59,0.11)); float det=clamp(0.42+lum0*1.15,0.,1.25);
      albedo=mix(albedo,toLin(uRC0.rgb)*det,pm.r*uRC0.a); albedo=mix(albedo,toLin(uRC1.rgb)*det,pm.g*uRC1.a); albedo=mix(albedo,toLin(uRC2.rgb)*det,pm.b*uRC2.a);
      // pattern layers: intensity from the textures, hue from the tints (so bright settings never wash out to white)
      vec3 r1=toLin(texture2D(uP1,R*(vUV*uTil.xy)+uScr.xy*uTime+uOff.xy).rgb); vec3 r2=toLin(texture2D(uP2,vUV*uTil.zw+uScr.zw*uTime+uOff.zw).rgb);
      float i1=dot(r1,vec3(0.3,0.59,0.11)), i2=dot(r2,vec3(0.3,0.59,0.11)); float w1=uB1/max(uB1+uB2,1e-4);
      vec3 c1=mix(toLin(uT1.rgb),toLin(uT1.rgb)*r1/max(i1,1e-3),0.5), c2=mix(toLin(uT2.rgb),toLin(uT2.rgb)*r2/max(i2,1e-3),0.5);
      float inten=clamp(i1*w1+i2*(1.-w1),0.,1.); vec3 hue=c1*(i1*w1)+c2*(i2*(1.-w1)); hue=hue/max(inten,1e-3);
      float glow=clamp((uB1+uB2)/max(uBloom,1.)/45.,0.,1.4);
      vec3 fxAlb=clamp(hue*(0.22+0.78*inten),0.,1.); vec3 fx=hue*inten*glow;
      albedo=mix(albedo,fxAlb*clamp(det,0.75,1.1),m);""")
rep("'uSel','uMSO',", "'uSel','uMSO','uRC0','uRC1','uRC2',")
rep("gl.uniform4fv(U.uMSO,P.mso||[0,0,0,0]);", "gl.uniform4fv(U.uMSO,P.mso||[0,0,0,0]); gl.uniform4fv(U.uRC0,P.rc[0]); gl.uniform4fv(U.uRC1,P.rc[1]); gl.uniform4fv(U.uRC2,P.rc[2]);")
rep("sel:[0,0,0,0],b1:1,b2:1,bloom:1,roll:0}", "sel:[0,0,0,0],b1:1,b2:1,bloom:1,roll:0,rc:[[0,0,0,0],[0,0,0,0],[0,0,0,0]]}")

# ---- presets: prefer smooth patterns first
rep("Gold:{tint1:[1,.78,.16,1],tint2:[1,.55,.08,1],scroll:[-.12,0,-.06,.03],tex:/gold|metal|glint|noise/}", "Gold:{tint1:[1,.78,.16,1],tint2:[1,.55,.08,1],scroll:[-.12,0,-.06,.03],tex:/^material_gradient_01|^material_gradient|gradient|^white\\.dds$/}")
rep("Chrome:{tint1:[.9,.95,1,1],tint2:[.6,.7,.85,1],scroll:[-.3,0,-.15,.08],tex:/chrome|metal|glint|noise/}", "Chrome:{tint1:[.9,.95,1,1],tint2:[.6,.7,.85,1],scroll:[-.3,0,-.15,.08],tex:/^material_gradient_01|^material_gradient|gradient|^white\\.dds$/}")
rep("const tex=B.textures.find(t=>/^tile_/i.test(t)&&p.tex.test(t))||B.textures.find(t=>p.tex.test(t));",
    "const alts=p.tex.source.split('|').map(x=>new RegExp(x,'i')); let tex=null; for(const rx of alts){ tex=B.textures.find(t=>/^tile_/i.test(t)&&rx.test(t))||B.textures.find(t=>rx.test(t)); if(tex) break; }")

# ---- quick colour UI
rep("""            <div class="row"><label>Preset</label>""",
    """            <div class="row"><label>Quick colours</label><span id="qc" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
              <label style="color:#f06a5a"><input type="checkbox" data-qc="0"> A <input type="color" data-qcc="0" value="#1a1a1a"></label>
              <label style="color:#5fd475"><input type="checkbox" data-qc="1"> B <input type="color" data-qcc="1" value="#d4a017"></label>
              <label style="color:#6f9bff"><input type="checkbox" data-qc="2"> C <input type="color" data-qcc="2" value="#8a1f1f"></label>
              <button id="qc_clear" class="sm">clear</button></span></div>
            <div class="note" style="margin-left:126px">Paints a region a solid colour while keeping its surface detail. Pick a colour, or hold <b>Shift</b> and double-click a part of the gun to paint it with the last colour used. Each painted region becomes its own effect in the pack.</div>
            <div class="row"><label>Preset</label>""")
rep("function selVec(){", """// ---- quick region colours
function qcDefault(){ return [{on:false,color:'#1a1a1a'},{on:false,color:'#d4a017'},{on:false,color:'#8a1f1f'}]; }
let lastQC='#d4a017';
function syncQC(){ cur.region_colors=cur.region_colors||qcDefault(); cur.region_colors.forEach((r,i)=>{ $(`[data-qc="${i}"]`).checked=!!r.on; $(`[data-qcc="${i}"]`).value=r.color; const h=r.color; V.P.rc[i]=[parseInt(h.substr(1,2),16)/255,parseInt(h.substr(3,2),16)/255,parseInt(h.substr(5,2),16)/255,r.on?1:0]; }); }
document.querySelectorAll('[data-qc]').forEach(cb=>cb.onchange=()=>{ cur.region_colors[+cb.dataset.qc].on=cb.checked; syncQC(); });
document.querySelectorAll('[data-qcc]').forEach(ci=>ci.oninput=()=>{ const r=cur.region_colors[+ci.dataset.qcc]; r.color=ci.value; r.on=true; lastQC=ci.value; syncQC(); });
$('#qc_clear').onclick=()=>{ cur.region_colors=qcDefault(); syncQC(); };
function selVec(){""")
rep("window.onRegionPick=ch=>{", "window.onRegionPick=(ch,shift)=>{ if(shift){ cur.region_colors[ch]={on:true,color:lastQC}; syncQC(); msg(`Region ${'ABC'[ch]} painted ${lastQC}`,'ok'); return; }")
rep("if(ch>=0&&window.onRegionPick) window.onRegionPick(ch);", "if(ch>=0&&window.onRegionPick) window.onRegionPick(ch,e.shiftKey);")
rep("$('#delbtn').hidden=$('#dupbtn').hidden=!cur.id; renderParams();", "$('#delbtn').hidden=$('#dupbtn').hidden=!cur.id; syncQC(); renderParams();")
open(p, "w", encoding="utf-8").write(s)
print("ok", s.count("uRC0"), s.count("syncQC"))
