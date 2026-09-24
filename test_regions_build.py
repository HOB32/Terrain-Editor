import sys, tempfile, json, re, os
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed, skinmaker as sm
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
tmp = tempfile.mkdtemp(prefix="skt_", dir=r"C:\Users\Scott\Projects\h1z1_devhub\cache")
S = sm.SkinMaker(ed.STATE, tmp)
S.name_index = ed.SKINS.name_index if isinstance(getattr(ed.SKINS, "name_index", None), dict) else S.name_index
mag = [w for w in S.weapons() if "magnum" in w["icon"].lower() and not w["is_skin"]][0]
sk = S.upsert_skin({"name": "Region Test", "base_item": mag["item_id"], "template_effect": "Skin_Showdown_Magnum_GoldGlint",
                    "params": {"maskSelector": "0.000000 1.000000 0.000000 0.000000"}, "as_skin_class": True,
                    "region_colors": [{"on": True, "color": "#121212"}, {"on": False, "color": "#d4a017"}, {"on": True, "color": "#b3191f"}]})
r = S.build(install=False)
print(r["pack"], r["assets"], "assets")
print(json.dumps(r["skins"], indent=1)[:900])
for root, _, files in os.walk(tmp):
    for f in files:
        if f.lower() == "actormodelmaterialdefinitions.xml":
            x = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
            for m in re.finditer(r'<EffectDefinition[^>]*name="[^"]*Region Test[^"]*"[^>]*>|<EffectDefinition[^>]*name="[^"]*Region_?Test[^"]*"[^>]*>', x):
                print(m.group(0)[:200])
