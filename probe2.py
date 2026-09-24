import sys
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, pack2formats as pf
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
pf.load_material_xml(S.read_named("materials_3.xml"))
for n in ("weapons_magnum_3p_lod0.dme", "weapons_ar15_lod0.dme"):
    try: d = S.read_named(n)
    except Exception as e: print(n, e); continue
    m = pf.parse_dme(d)
    for x in m["meshes"]:
        st = [s["stride"] for s in x["streams"]]
        ln, en = pf._match_layout(st)
        print(n, "mesh", x["draw_offset"], x["draw_count"], x["bone_count"], x["unknown"], "v", x["vertex_count"], "i", x["index_count"], x["index_size"], st, ln)
        print("   ", en)
    print("   draws", m["draw_calls"], "bonemap", len(m["bone_map"]), "bones", len(m["bones"]), "trailing", len(d) - m["end"])
