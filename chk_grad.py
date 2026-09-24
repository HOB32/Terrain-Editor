import sys
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, skinmaker as sm
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
for n in ("material_gradient_01.dds", "tile_ice_01.dds", "material_paint_drips_01.dds", "material_ramp_25_ar15.dds"):
    w, h, px = sm.decode_dds(ed.SKINS.read_named(n))
    row = h // 2
    step = max(1, w // 16)
    print(n, w, h)
    for c, ch in enumerate("RGBA"):
        print("  ", ch, [px[(row * w + x) * 4 + c] for x in range(0, w, step)])
