import sys, re
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
for t in ("ImageSets.txt", "ClientItemDefinitions.txt", "ItemAppearanceDefinitions.txt", "ItemSkinDefinitions.txt"):
    try:
        lines = S.read_named(t).decode("latin-1").splitlines()
    except Exception as e:
        print(t, "missing", e); continue
    print("==", t, lines[0][:300])
    for l in lines[1:]:
        if re.search(r"showdown", l, re.I) and re.search(r"m16|ar15|ar-15|gold", l, re.I):
            print("  ", l[:400])
