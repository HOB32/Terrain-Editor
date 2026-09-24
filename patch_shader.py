import re
p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()

i = s.index("  const FS=`")
j = s.index("`;", i) + 2
FS = r'''  const FS=`#extension GL_OES_standard_derivatives : enable
    precision highp float; varying vec2 vUV; varying vec3 vN; varying vec3 vP;
    uniform sampler2D uC,uS,uPM,uP1,uP2,uMask,uN; uniform vec4 uTil,uScr,uOff,uT1,uT2,uSel,uMSO; uniform float uB1,uB2,uBloom,uTime,uFx,uShowMask,uRoll,uRegions,uNrmOn,uExposure; uniform vec3 uLight,uEye;
    vec3 toLin(vec3 c){ return pow(max(c,vec3(0.)),vec3(2.2)); }
    vec3 envMap(vec3 r,float rough){ vec3 sky=mix(vec3(0.035,0.038,0.045),vec3(0.42,0.45,0.5),smoothstep(-0.35,0.65,r.y));
      float k=rough*0.55; float b1=smoothstep(0.80-k,0.985,dot(r,normalize(vec3(0.45,0.78,0.42)))); float b2=smoothstep(0.84-k,0.985,dot(r,normalize(vec3(-0.75,0.30,0.35))));
      float b3=smoothstep(0.86-k,0.99,dot(r,normalize(vec3(0.1,-0.2,-0.95)))); float strip=pow(max(0.,1.-abs(r.y-0.12)*3.2),2.)*0.22;
      vec3 c=sky+vec3(3.4,3.3,3.1)*b1+vec3(1.3,1.45,1.7)*b2+vec3(0.8)*b3+vec3(strip); return mix(c,vec3(0.26,0.275,0.30),rough*rough*0.9); }
    float ggx(float NoH,float a){ float a2=a*a; float d=NoH*NoH*(a2-1.)+1.; return a2/(3.14159*d*d+1e-5); }
    float smith(float NoV,float NoL,float a){ float k=(a+1.)*(a+1.)/8.; return (NoV/(NoV*(1.-k)+k))*(NoL/(NoL*(1.-k)+k)); }
    void main(){ vec3 Ng=normalize(vN); vec3 N=Ng;
      if(uNrmOn>0.5){ vec3 dp1=dFdx(vP), dp2=dFdy(vP); vec2 du1=dFdx(vUV), du2=dFdy(vUV); vec3 dp2p=cross(dp2,Ng), dp1p=cross(Ng,dp1); vec3 T=dp2p*du1.x+dp1p*du2.x; vec3 Bt=dp2p*du1.y+dp1p*du2.y;
        float inv=inversesqrt(max(max(dot(T,T),dot(Bt,Bt)),1e-12)); vec4 nt=texture2D(uN,vUV); vec2 nxy=vec2(nt.a,nt.g)*2.-1.; float nz=sqrt(max(0.,1.-dot(nxy,nxy))); N=normalize(T*inv*nxy.x+Bt*inv*nxy.y+Ng*nz); }
      vec3 V=normalize(uEye-vP); float NoV=max(dot(N,V),1e-3);
      vec3 albedo=toLin(texture2D(uC,vUV).rgb); vec4 sp=texture2D(uS,vUV); vec4 pm=texture2D(uPM,vUV);
      float metal=clamp(sp.r,0.,1.); float gloss=sp.a; float rough=clamp(1.-gloss*0.93,0.07,1.); float a=rough*rough;
      float sel=dot(uSel,vec4(1.))>0.001?clamp(dot(pm,uSel),0.,1.):1.; vec2 muv=(abs(uMSO.x)+abs(uMSO.y)>0.0001)?vUV*uMSO.xy+uMSO.zw:vUV; float mk=texture2D(uMask,muv).r; float m=sel*mk*uFx;
      float cr=cos(uRoll), sr=sin(uRoll); mat2 R=mat2(cr,-sr,sr,cr);
      vec3 p1=toLin(texture2D(uP1,R*(vUV*uTil.xy)+uScr.xy*uTime+uOff.xy).rgb)*toLin(uT1.rgb); vec3 p2=toLin(texture2D(uP2,vUV*uTil.zw+uScr.zw*uTime+uOff.zw).rgb)*toLin(uT2.rgb);
      vec3 fx=(p1*uB1+p2*uB2)/max(uBloom,1.)*0.35;
      // skinned surface: the pattern replaces most of the base colour and adds emissive glow
      vec3 fxAlb=clamp(fx*0.5,0.,1.); albedo=mix(albedo,mix(albedo*0.25,fxAlb,0.85),m);
      vec3 F0=mix(vec3(0.04),albedo,metal); vec3 diffc=albedo*(1.-metal);
      vec3 col=vec3(0.);
      for(int i=0;i<2;i++){ vec3 L=i==0?normalize(uLight):normalize(vec3(-uLight.x*0.8,0.25,-0.35+uLight.z*0.2)); vec3 lc=i==0?vec3(2.9,2.8,2.65):vec3(0.55,0.62,0.75);
        float NoL=max(dot(N,L),0.); vec3 H=normalize(L+V); float NoH=max(dot(N,H),0.); float VoH=max(dot(V,H),0.); vec3 F=F0+(1.-F0)*pow(1.-VoH,5.);
        vec3 spec=F*ggx(NoH,a)*smith(NoV,max(NoL,1e-3),rough)/(4.*NoV*max(NoL,1e-3)+1e-4); col+=(diffc/3.14159*(1.-F)+spec)*lc*NoL; }
      vec3 Fe=F0+(max(vec3(1.-rough),F0)-F0)*pow(1.-NoV,5.); col+=diffc*mix(vec3(0.10,0.105,0.12),vec3(0.30,0.32,0.36),N.y*0.5+0.5); col+=envMap(reflect(-V,N),rough)*Fe*(0.55+0.45*metal);
      col+=fx*m*0.55*(0.35+0.65*max(dot(N,normalize(uLight)),0.)+0.4);
      if(uShowMask>0.5){ col=mix(vec3(0.012),vec3(1.,0.55,0.03),m/max(uFx,0.001)); }
      if(uRegions>0.5){ vec3 rc=vec3(0.9,0.06,0.04)*pm.r+vec3(0.05,0.7,0.08)*pm.g+vec3(0.05,0.18,1.)*pm.b; float any=clamp(pm.r+pm.g+pm.b,0.,1.); float dl=0.3+0.7*max(dot(N,normalize(uLight)),0.); col=mix(vec3(0.04)*dl,rc*dl,any); }
      col*=uExposure; col=(col*(2.51*col+0.03))/(col*(2.43*col+0.59)+0.14);
      vec3 outc=pow(clamp(col,0.,1.),vec3(1./2.2)); if(uRegions>1.5) outc=vec3(pm.r>0.5?1.:0.,pm.g>0.5?1.:0.,pm.b>0.5?1.:0.);
      gl_FragColor=vec4(outc,1.); }`;'''
s = s[:i] + FS + s[j:]

s = s.replace("'uRegions','uLight','uEye']", "'uRegions','uNrmOn','uExposure','uN','uLight','uEye']", 1)
s = s.replace("const WHITE=solid(255,255,255), GREY=solid(128,128,128), BLACK=solid(0,0,0);",
              "const WHITE=solid(255,255,255), GREY=solid(128,128,128), BLACK=solid(0,0,0), FLATN=solid(128,128,255,128), DEFSPEC=solid(0,255,0,90);\n  const aniso=gl.getExtension('EXT_texture_filter_anisotropic');", 1)
s = s.replace("gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);",
              "gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR); if(aniso) gl.texParameterf(gl.TEXTURE_2D,aniso.TEXTURE_MAX_ANISOTROPY_EXT,8);", 1)
s = s.replace("bind(0,U.uC,tex.color,GREY); bind(1,U.uS,tex.spec,BLACK);", "bind(0,U.uC,tex.color,GREY); bind(1,U.uS,tex.spec,DEFSPEC); bind(6,U.uN,tex.normal,FLATN);", 1)
s = s.replace("gl.uniform1f(U.uRegions,pickMode?2:(S.regions?1:0));", "gl.uniform1f(U.uRegions,pickMode?2:(S.regions?1:0)); gl.uniform1f(U.uNrmOn,S.normals?1:0); gl.uniform1f(U.uExposure,S.exposure);", 1)
s = s.replace("regions:false,light:0.9,bg:'studio'}", "regions:false,normals:true,exposure:1.0,light:0.9,bg:'studio'}", 1)
s = s.replace("gl.uniform3f(U.uLight,Math.sin(S.light),0.55,Math.cos(S.light));", "gl.uniform3f(U.uLight,Math.sin(S.light)*0.8,0.62,Math.cos(S.light)*0.8+0.25);", 1)
s = s.replace("for(const k of ['color','spec','paintmask']) t[k]=await V.texture(m.textures[k]);", "for(const k of ['color','spec','paintmask','normal']) t[k]=await V.texture(m.textures[k]);", 1)
s = s.replace("&max=1024`", "&max=2048`", 1)
# viewer bar: model variant + normal map + exposure
s = s.replace('<label style="color:var(--dim)">Light <input id="v_light"',
              '<button id="v_nrm" class="sm on">Normal map</button><label style="color:var(--dim)">View <select id="v_variant"><option value="3p">third-person model</option><option value="1p">first-person model (high detail)</option></select></label>\n            <label style="color:var(--dim)">Exposure <input id="v_exp" type="range" min="0.4" max="2.5" step="0.01" value="1" style="width:70px"></label><label style="color:var(--dim)">Light <input id="v_light"', 1)
s = s.replace("tog('#v_regions','regions');", "tog('#v_regions','regions'); tog('#v_nrm','normals'); $('#v_exp').oninput=e=>V.S.exposure=+e.target.value; $('#v_variant').onchange=()=>loadModel();", 1)
s = s.replace("if(!actor){ actor=(await api('/api/skin/actors?item='+cur.base_item)).guess; }",
              "if(!actor){ actor=(await api('/api/skin/actors?item='+cur.base_item)).guess; if(actor&&$('#v_variant').value==='1p'){ const fp=actor.replace(/_3p\\.adr$/i,'.adr'); if(B.actors.includes(fp)) actor=fp; } }", 1)
open(p, "w", encoding="utf-8").write(s)
for k in ("uNrmOn", "uExposure", "FLATN", "v_variant", "toLin", "inversesqrt"):
    print(k, s.count(k))
