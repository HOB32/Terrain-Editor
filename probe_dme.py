import sys, json
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, pack2formats as pf
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
names = [n for n in S.name_index() if n.endswith(".dme")]
print(len(names), "dme")
import collections
multi = collections.Counter(); shown = 0
for n in names[:1500]:
    try:
        d = S.read_named(n); m = pf.parse_dme(d)
    except Exception as e:
        multi["err"] += 1; continue
    k = (len(m["meshes"]), len(m["draw_calls"]))
    multi[k] += 1
    if (k[1] > k[0] or n.lower().startswith("weapons_magnum_3p_lod0")) and shown < 4:
        shown += 1
        print(n, [(x["draw_offset"], x["draw_count"], x["bone_count"], x["unknown"], x["vertex_count"], x["index_count"], x["index_size"]) for x in m["meshes"]])
        print("   draws", m["draw_calls"][:4], "trailing", len(d) - m["end"])
print(multi.most_common(12))
