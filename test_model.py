import sys, time, base64, struct
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
print("actors:", len(S.weapon_actors()))
for item in ("1718", "10", "2229", "67", "1373"):
    a = S.guess_actor(item)
    t = time.time()
    try:
        m = S.model(a)
        uv = m["meshes"][0]["uvs"]
        u = struct.unpack_from("<6f", base64.b64decode(uv)) if uv else None
        print(item, a, m["mesh"], [(x["layout"], x["vertices"], bool(x["uvs"])) for x in m["meshes"]], m["textures"], "uv sample", [round(x, 3) for x in u] if u else None, f"{time.time() - t:.2f}s")
    except Exception as ex:
        print(item, a, "ERROR", repr(ex))
