p = r"C:\Users\Scott\Projects\h1z1_devhub\hub.html"
s = open(p, encoding="utf-8").read()


def rep(old, new):
    global s
    assert old in s, old[:60]
    s = s.replace(old, new, 1)


rep("float inten=clamp(i1*w1+i2*(1.-w1),0.,1.); vec3 hue=c1*(i1*w1)+c2*(i2*(1.-w1)); hue=hue/max(inten,1e-3);",
    "float inten=clamp(i1*w1+i2*(1.-w1),0.,1.); float k1=i1*w1+0.02*w1+1e-4, k2=i2*(1.-w1)+0.02*(1.-w1)+1e-4; vec3 hue=(c1*k1+c2*k2)/(k1+k2);")
rep("vec3 fxAlb=clamp(hue*(0.22+0.78*inten),0.,1.); vec3 fx=hue*inten*glow;",
    "vec3 fxAlb=clamp(hue*(0.5+0.5*inten),0.,1.); vec3 fx=hue*inten*glow;")
rep("albedo=mix(albedo,fxAlb*clamp(det,0.75,1.1),m);",
    "albedo=mix(albedo,fxAlb*clamp(det,0.75,1.1),m); metal=mix(metal,max(metal,0.85),m);")
open(p, "w", encoding="utf-8").write(s)
print("ok")
