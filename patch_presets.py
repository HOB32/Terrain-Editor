import re
p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)


# ---- shader: Multiscroll is an additive HDR glow over the untouched base material
rep("albedo=mix(albedo,fxAlb*clamp(det,0.75,1.1),m*mix(1.,inten*0.7,painted*uOver)); metal=mix(metal,max(metal,0.85),m);",
    "fx=(r1*toLin(uT1.rgb)*uT1.a*uB1+r2*toLin(uT2.rgb)*uT2.a*uB2)*0.06;")
rep("col+=fx*m*0.55*(0.35+0.65*max(dot(N,normalize(uLight)),0.)+0.4);", "col+=fx*m;")

# ---- presets = the game's own effect definitions, used verbatim
i = s.index("const PRESETS={")
j = s.index("}};", i) + 3
s = s[:i] + """const PRESETS={
  'Gold (paint + glint)':{effect:'Skin_Showdown2017_AR15_GoldGlint',paint:'#c9a227',icon:'#ffc828'},
  'Gold glint only':{effect:'Skin_Showdown2017_AR15_GoldGlint',icon:'#ffc828'},
  'SciFi gold':{effect:'Skin_SciFi_Gold_01_AR15',icon:'#ff9a3a'},
  'Blizzard ice':{effect:'Skin_Frostbite_AR15_Blizzard',icon:'#2a55e0'},
  'Fire':{effect:'Skin_AR15_Fire_01',icon:'#ff6a1a'},
  'Green fire':{effect:'Skin_Infernal_RiotShotgun_GreenFire',icon:'#3adf3a'},
  'Volcanic':{effect:'Skin_Nomad_AK47_Volcanic',icon:'#ff4a10'},
  'Toxic':{effect:'Skin_Payload_AR15_Toxic',icon:'#6aff3a'},
  'Electric':{effect:'Skin_Season02_Electricity_Tier02_GoldPlatinum',icon:'#3aa8ff'},
  'Galaxy':{effect:'Skin_Space_01_AR15',icon:'#9a5aff'},
  'Lunar':{effect:'Skin_Trickster_AR15_Xenomorph',icon:'#b0ffe0'}};
""" + s[j:]

i = s.index("$('#presets').onclick=ev=>{")
j = s.index("msg(`preset ", i)
j = s.index("};", j) + 2
s = s[:i] + """$('#presets').onclick=ev=>{ const name=ev.target.dataset.preset, p=PRESETS[name]; if(!p) return; const e=B.effects.find(x=>x.name===p.effect); if(!e){ msg('game effect '+p.effect+' not found in this install','err'); return; }
  cur.template_effect=e.name; $('#f_tmpl').value=e.name; cur.params={};   // exact game values, nothing overridden
  if(p.paint){ cur.region_colors=[0,1,2].map(()=>({on:true,color:p.paint})); cur.finish_over=true; syncQC(); }
  cur.icon_tint.color=p.icon; $('#i_color').value=p.icon;
  autoFinishParts(); renderParams(); syncEffect(); drawIcon(); msg(`${name}: using the game's ${e.name} (id ${e.id}) values`,'ok'); };""" + s[j:]
open(p, "w", encoding="utf-8").write(s)
print("ok")
