import sys, re
sys.path.insert(0, r"C:\Users\Scott\Projects\h1z1_devhub")
import pack2editor as ed
ed.STATE.add_path(r"E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets")
S = ed.SKINS
lines = S.read_named("ClientItemDefinitions.txt").decode("latin-1").splitlines()
hdr = lines[0].lstrip("#*").split("^")
for l in lines[1:]:
    c = l.split("^")
    if len(c) > 4 and c[4] in ("893", "895", "11642"):
        print({k: v for k, v in zip(hdr, c) if v not in ("", "0")})
# shader parameter groups
for t in ("ShaderParameterDefinitions.txt", "ShaderSemanticDefinitions.txt", "ClientShaderParameterGroups.txt"):
    try:
        x = S.read_named(t).decode("latin-1").splitlines(); print("==", t, len(x), x[0][:200])
    except Exception as e:
        print(t, "missing")
