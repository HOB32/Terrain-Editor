import json, time, urllib.request, subprocess, sys, os
B = "http://127.0.0.1:8765"


def get(p):
    return json.load(urllib.request.urlopen(B + p, timeout=600))


def post(p, body):
    req = urllib.request.Request(B + p, data=json.dumps(body).encode(), method="POST", headers={"content-type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=600))


t = time.time()
d = get("/api/skin/bootstrap")
print(f"bootstrap {time.time() - t:.1f}s: weapons={len(d['weapons'])} effects={len(d['effects'])} textures={len(d['textures'])} skins={len(d['project']['skins'])}")
mag = [w for w in d["weapons"] if "magnum" in w["icon"].lower()]
print("magnum bases:", [(w["item_id"], w["label"], w["icon"]) for w in mag][:6])
gold = [e["name"] for e in d["effects"] if "gold" in e["name"].lower()]
print("gold templates:", gold)
if not any(s["name"] == "Golden Magnum" for s in d["project"]["skins"]):
    base = next(w for w in mag if not w["is_skin"]) if any(not w["is_skin"] for w in mag) else mag[0]
    r = post("/api/skin/save", {"name": "Golden Magnum", "base_item": base["item_id"], "template_effect": "Skin_Showdown_Magnum_GoldGlint",
                                "params": {"tint1": "1.000000 0.780000 0.160000 1.000000", "uvScroll": "-0.250000 0.000000 -0.120000 0.050000"},
                                "icon_tint": {"color": "#ffc828", "strength": 1.0, "brightness": 1.25, "lift": 0.08}, "as_skin_class": True})
    print("saved:", r["skin"]["id"], r["skin"]["name"])
t = time.time()
r = post("/api/skin/build", {"install": False})
print(f"build {time.time() - t:.1f}s:", r["pack"], r["assets"], "assets", r["bytes"], "bytes")
print(json.dumps(r["skins"], indent=1))
t = time.time()
png = urllib.request.urlopen(B + "/api/skin/texture?name=" + urllib.parse.quote(mag[0]["icon"]) + "&max=256").read()
print(f"icon png {len(png)} bytes in {time.time() - t:.1f}s")
