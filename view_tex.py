import sys
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, skinmaker as sm
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
for name in sys.argv[1:]:
    raw = S.read_named(name)
    w, h, px = sm.decode_dds(ed.dds_thumb(raw, 512))
    open(r"C:\Users\Scott\Projects\h1z1_devhub\cache\_view_" + name[:-4] + ".png", "wb").write(sm.encode_png(w, h, px))
    print(name, w, h, raw[84:88])
