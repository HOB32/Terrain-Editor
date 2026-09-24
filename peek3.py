import sys, re
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
t = S.read_named("clienteffects.txt").decode("latin-1").splitlines()
print(t[0][:200])
t = S.read_named("actorcompositeeffectdefinitions.xml").decode("utf-8", "replace")
for m in re.finditer(r'<CompositeEffectDefinition[^>]*>', t):
    if re.search(r"snow|blizzard|weather", m.group(0), re.I): print(m.group(0)[:220])
print("uses snow fx:", [x[:120] for x in re.findall(r'[^\n]*(?:snow_falling|snow_blowing|snowgust)[^\n]*', t, flags=re.I)][:8])
