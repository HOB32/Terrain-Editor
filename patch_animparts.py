p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)


# pattern layers are weighted by their own alpha (paint drips etc. are cut-outs)
rep("vec3 r1=toLin(texture2D(uP1,R*(vUV*uTil.xy)+uScr.xy*uTime+uOff.xy).rgb); vec3 r2=toLin(texture2D(uP2,vUV*uTil.zw+uScr.zw*uTime+uOff.zw).rgb);",
    "vec4 s1=texture2D(uP1,R*(vUV*uTil.xy)+uScr.xy*uTime+uOff.xy), s2=texture2D(uP2,vUV*uTil.zw+uScr.zw*uTime+uOff.zw); vec3 r1=toLin(s1.rgb)*s1.a; vec3 r2=toLin(s2.rgb)*s2.a;")

# per-part animation replaces the global "on top" checkbox
rep('<label><input type="checkbox" id="fin_over"> Animation on top of painted parts</label>', '<span class="note">tick <b>anim</b> on a part above to play the finish on it, painted or not</span>')
i = s.index("$('#fin_over').onchange=")
j = s.index("};", i) + 2
s = s[:i] + s[j:]
i = s.index("function autoFinishParts(){")
j = s.index("\n", i)
s = s[:i] + """function animParts(){ if(!cur.anim_parts){ const sv=selVec(); cur.anim_parts=sv.slice(0,3).every(x=>x<0.01)?[true,true,true]:sv.slice(0,3).map(x=>x>0.01); } return cur.anim_parts; }
function autoFinishParts(){ V.P.over=true; if(!$('#adv').open){ const wm=B.textures.find(t=>/^white_mask\\.dds$/i.test(t)); if(wm){ cur.params.maskTexture=wm; cur.params.maskScaleOffset='0.000000 0.000000 0.000000 0.000000'; } }
  const ap=animParts(); if(ap.some(x=>x)){ for(const k of ['brightness1','brightness2']) if(parseFloat(cur.params[k])===0) delete cur.params[k]; setSelector([ap[0]?1:0,ap[1]?1:0,ap[2]?1:0,0]); } else { cur.params.brightness1='0.000000'; cur.params.brightness2='0.000000'; renderParams(); syncEffect(); } drawParts(); }""" + s[j:]
rep("<small style=\"opacity:.7\">${r.on?'painted':'original'}</small>`; d.onclick=()=>paintPart(i);",
    "<small style=\"opacity:.7\">${r.on?'painted':'original'}</small> <label style=\"margin-left:4px\" title=\"play the animated finish on this part\"><input type=\"checkbox\" data-anim=\"${i}\" ${animParts()[i]?'checked':''}> anim</label>`; d.onclick=()=>paintPart(i); const cb=d.querySelector('[data-anim]'); cb.parentElement.onclick=e=>e.stopPropagation(); cb.onchange=()=>{ cur.anim_parts[i]=cb.checked; autoFinishParts(); };")
# presets: animate everywhere by default; "No finish" clears all parts
rep("cur.region_colors=[0,1,2].map(()=>({on:true,color:p.paint})); cur.finish_over=true; syncQC(); }", "cur.region_colors=[0,1,2].map(()=>({on:true,color:p.paint})); syncQC(); } if(!animParts().some(x=>x)) cur.anim_parts=[true,true,true];")
i = s.index("$('#fin_none').onclick=")
j = s.index("};", i) + 2
s = s[:i] + "$('#fin_none').onclick=()=>{ cur.anim_parts=[false,false,false]; autoFinishParts(); msg('animated finish removed - only your paint shows','ok'); };" + s[j:]
open(p, "w", encoding="utf-8").write(s)
print("ok")
