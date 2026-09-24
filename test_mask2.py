import sys, re, struct
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, skinmaker as sm, pack2formats as fmts
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
for name, out in (("Weapons_Magnum_PM.dds", "pm.png"), ("Weapons_Magnum_3P_C.dds", "c.png")):
    w, h, px = sm.decode_dds(ed.dds_thumb(S.read_named(name), 512))
    for i in range(3, len(px), 4):
        px[i] = 255
    open(r"C:\Users\Scott\Projects\h1z1_devhub\cache\_" + out, "wb").write(sm.encode_png(w, h, px))
    print(name, w, h)
# vertex layout of the magnum mesh: how many texcoord sets?
fmts.load_material_xml(S.read_named("materials_3.xml"))
print("CharacterVertColor layout:", fmts.INPUT_LAYOUTS.get("CharacterVertColor"))
adr = S.read_named("weapons_magnum_3p.adr").decode("utf-8", "replace")
print(re.findall(r"<Alias [^>]*>", adr)[:14])
dma = S.read_named("Weapons_Magnum_3P_Lod0.dma")
print("dma textures:", fmts.decode_dmat(dma)["textures"])
