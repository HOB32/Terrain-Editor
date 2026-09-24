import sys
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
for n in ("CompositeEffectDefinitions.txt", "ClientEffectDefinitions.txt", "EffectDefinitions.txt", "ParticleEffectDefinitions.txt", "CompositeEffects.txt"):
    try: t = S.read_named(n).decode("latin-1").splitlines()
    except Exception: print(n, "missing"); continue
    print("==", n, len(t), t[0][:160])
    for l in t[1:]:
        if "snow" in l.lower(): print("   ", l[:170])
