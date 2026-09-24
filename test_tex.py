import sys
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, skinmaker as sm
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
OUT = r"C:\Users\Scott\Projects\h1z1_devhub\cache\_"
for name in ("Weapons_Magnum_3P_N.dds", "Weapons_Magnum_3P_S.dds", "Weapons_Magnum_3P_C.dds", "Weapons_Magnum_DS.dds"):
    raw = S.read_named(name)
    import struct
    print(name, "fourcc", raw[84:88], "size", struct.unpack_from("<II", raw, 12), "mips", struct.unpack_from("<I", raw, 28)[0])
    w, h, px = sm.decode_dds(ed.dds_thumb(raw, 256))
    n = w * h
    for c, ch in enumerate("RGBA"):
        vals = px[c::4]
        print(f"   {ch}: mean {sum(vals) / n / 255:.3f} min {min(vals)} max {max(vals)}")
    # contact sheet: RGB | R | G | B | A
    sheet = bytearray(w * 5 * h * 4)
    for y in range(h):
        for x in range(w):
            o = (y * w + x) * 4
            r, g, b, a = px[o:o + 4]
            for k, (cr, cg, cb) in enumerate(((r, g, b), (r, r, r), (g, g, g), (b, b, b), (a, a, a))):
                d = (y * w * 5 + x + k * w) * 4
                sheet[d:d + 4] = bytes((cr, cg, cb, 255))
    open(OUT + name[:-4] + "_channels.png", "wb").write(sm.encode_png(w * 5, h, sheet))
