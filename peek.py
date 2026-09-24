import sys
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
for n in ("snow_falling_01.xml", "sky.xml"):
    t = S.read_named(n).decode("utf-8", "replace")
    print("=====", n, len(t)); print(t[:1500])
import re
t = S.read_named("lighting_z2.txt").decode("latin-1")
print(re.findall(r"^\[.*?\]", t, re.M)[:30])
