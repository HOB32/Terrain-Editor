import sys, re
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, skinmaker as sm
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
effs = {e["name"]: e for e in S.effects()}
for n in ("Skin_Showdown_Magnum_GoldGlint", "Skin_Showdown2017_AR15_Paint", "Skin_Showdown2017_AR15_GoldGlint", "Skin_March2018_AR15_01_RedStripe", "Skin_Infernal_RiotShotgun_GreenFire", "Skin_SciFi_Gold_01_AR15"):
    e = effs[n]
    print(n, {p["name"]: p["value"] for p in e["params"] if p["name"] in ("maskTexture", "maskSelector", "patternTexture", "patternTexture2", "maskScaleOffset", "meshSize", "flowTexture")})
import collections
sel = collections.Counter(next(p["value"] for p in e["params"] if p["name"] == "maskSelector") for e in effs.values() if any(p["name"] == "maskSelector" for p in e["params"]))
msk = collections.Counter(next(p["value"] for p in e["params"] if p["name"] == "maskTexture").lower() for e in effs.values() if any(p["name"] == "maskTexture" for p in e["params"]))
print("maskSelector values:", sel.most_common(12))
print("maskTexture values:", msk.most_common(15))


def stats(name):
    w, h, px = sm.decode_dds(ed.dds_thumb(S.read_named(name), 256))
    n = w * h
    means = [sum(px[c::4]) / n / 255 for c in range(4)]
    cover = [sum(1 for v in px[c::4] if v > 128) / n for c in range(4)]
    print(f"{name:40} {w}x{h} mean RGBA={[round(x, 2) for x in means]} coverage>0.5={[round(x, 2) for x in cover]}")


for t in ("Weapons_Magnum_PM.dds", "Weapons_AR15_PM.dds", "White_Mask.dds", "Material_Mask_AR15_Stripes01.dds", "Weapons_Magnum_3P_S.dds", "Weapons_Magnum_DS.dds"):
    try:
        stats(t)
    except Exception as ex:
        print(t, "ERR", ex)
