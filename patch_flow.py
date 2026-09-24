p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert old in s, old[:70]
    s = s.replace(old, new, 1)


# vertex shader: object-space position for a continuous projection
rep("uniform mat4 uMVP; uniform mat4 uModel; varying vec2 vUV; varying vec3 vN; varying vec3 vP;",
    "uniform mat4 uMVP; uniform mat4 uModel; uniform vec3 uCtr; uniform float uInvR; varying vec2 vUV; varying vec3 vN; varying vec3 vP; varying vec3 vO;")
rep("void main(){ vUV=aUV;", "void main(){ vUV=aUV; vO=(aPos-uCtr)*uInvR;")
rep("precision highp float; varying vec2 vUV; varying vec3 vN; varying vec3 vP;",
    "precision highp float; varying vec2 vUV; varying vec3 vN; varying vec3 vP; varying vec3 vO; uniform vec3 uAxU,uAxV; uniform float uFlowMesh;")
rep("vec4 s1=texture2D(uP1,R*(vUV*uTil.xy)+uScr.xy*uTime+uOff.xy), s2=texture2D(uP2,vUV*uTil.zw+uScr.zw*uTime+uOff.zw);",
    "vec2 fuv=uFlowMesh>0.5?vec2(dot(vO,uAxU),dot(vO,uAxV))*0.5+0.5:vUV; vec4 s1=texture2D(uP1,R*(fuv*uTil.xy)+uScr.xy*uTime+uOff.xy), s2=texture2D(uP2,fuv*uTil.zw+uScr.zw*uTime+uOff.zw);")
rep("'uRC0','uRC1','uRC2','uOver',", "'uRC0','uRC1','uRC2','uOver','uCtr','uInvR','uAxU','uAxV','uFlowMesh',")
rep("gl.uniform1f(U.uOver,P.over?1:0);",
    "gl.uniform1f(U.uOver,P.over?1:0); gl.uniform3f(U.uCtr,center[0],center[1],center[2]); gl.uniform1f(U.uInvR,1/radius); gl.uniform3fv(U.uAxU,axU); gl.uniform3fv(U.uAxV,axV); gl.uniform1f(U.uFlowMesh,P.flowMesh?1:0);")
rep("center=[(mn[0]+mx[0])/2,(mn[1]+mx[1])/2,(mn[2]+mx[2])/2];",
    "center=[(mn[0]+mx[0])/2,(mn[1]+mx[1])/2,(mn[2]+mx[2])/2]; { const ext=[0,1,2].map(k=>mx[k]-mn[k]); const ord=[0,1,2].sort((a,b)=>ext[b]-ext[a]); axU=[0,0,0]; axV=[0,0,0]; axU[ord[0]]=1; axV[ord[1]]=1; V_meshLen=ext[ord[0]]; }")
rep("  const mul=(a,b)=>{", "  let axU=[1,0,0], axV=[0,1,0], V_meshLen=1;\n  const mul=(a,b)=>{")
rep("return {S,P,setModel,", "return {get meshLen(){ return V_meshLen; },S,P,setModel,")

# UI
rep('<span class="note">tick <b>anim</b> on a part above',
    '<label title="One continuous pattern across every animated part, instead of following each part\'s own texture layout"><input type="checkbox" id="fin_flow"> Flow as one across the gun</label> <span class="note">tick <b>anim</b> on a part above')
rep("function autoFinishParts(){ V.P.over=true;",
    "function autoFinishParts(){ V.P.over=true; if(cur.flow_together===undefined) cur.flow_together=true; V.P.flowMesh=!!cur.flow_together; $('#fin_flow').checked=!!cur.flow_together; if(!$('#adv').open){ if(cur.flow_together) cur.params.meshSize=(V.meshLen||1).toFixed(6); else delete cur.params.meshSize; }")
rep("window.onPartClick=ch=>paintPart(ch);",
    "window.onPartClick=ch=>paintPart(ch);\n$('#fin_flow').onchange=e=>{ cur.flow_together=e.target.checked; autoFinishParts(); renderParams(); msg(cur.flow_together?'one continuous animation across the gun':'animation follows each part\\'s texture layout (how stock game skins behave)','ok'); };")
open(p, "w", encoding="utf-8").write(s)
print("ok")
