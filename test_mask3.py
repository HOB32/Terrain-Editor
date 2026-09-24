import sys, json
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, pack2formats as fmts
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
for dma in ("Weapons_Magnum_3P_Lod0.dma", "Weapons_AR15_3P_Lod0.dma", "Weapons_PumpShotgun01_3P_Lod0.dma"):
    d = fmts.decode_dmat(S.read_named(dma))
    print("\n==", dma, "textures:", d["textures"])
    for mi, m in enumerate(d["materials"]):
        print(" material", mi, "def", m["definition_hash"], "params", len(m["params"]))
        for p in m["params"]:
            v = p["value"]
            if isinstance(v, list):
                print("   vec", p["semantic"], [round(x, 3) for x in v])
            elif "texture" in p:
                print("   tex", p["semantic"], p["texture"])
            elif isinstance(v, (int, float)) and v not in (0, 0.0):
                print("   val", p["semantic"], round(v, 4) if isinstance(v, float) else v)
