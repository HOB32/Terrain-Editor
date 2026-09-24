"""OBJ <-> DME round trip.

export_obj(): positions, UVs and normals (derived from the packed tangent frame when the layout has no Normal).
import_obj(): rebuilds the vertex/index buffers of a DME from an edited OBJ while keeping the embedded
materials (DMAT), the draw-call/bone tables and the skeleton. Every new vertex starts as a byte copy of its
"donor" (same index when the topology is unchanged, otherwise the nearest original vertex), so bone weights,
bone indices, vertex colours and any attribute we do not understand survive; position, UV and the normal
frame are then overwritten from the OBJ.
"""
import math
import struct

import pack2formats as pf

HALF = struct.Struct("<e")


# ------------------------------------------------------------------ helpers
def _entries_for(mesh):
    strides = [s["stride"] for s in mesh["streams"]]
    return pf._match_layout(strides)


def _attr(entries, usage, index=0):
    """-> (stream, offset, type) of a layout entry."""
    offs = {}
    for s, t, u, i in entries or []:
        o = offs.get(s, 0)
        if u == usage and i == index:
            return s, o, t
        offs[s] = o + pf.TYPE_SIZES.get(t, 0)
    return None


def _unpack_n(data, p):
    return [b / 127.5 - 1.0 for b in data[p:p + 3]]


def _pack_n(v, w_byte):
    return bytes(max(0, min(255, int(round((c * 0.5 + 0.5) * 255)))) for c in v) + bytes((w_byte,))


def _norm(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return [v[0] / l, v[1] / l, v[2] / l]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _rotate_to(v, a, b):
    """Rotate v by the rotation that takes unit vector a onto unit vector b (Rodrigues)."""
    c = _dot(a, b)
    if c > 0.99999:
        return v
    if c < -0.99999:
        return [-v[0], -v[1], -v[2]]
    k = _cross(a, b)
    s = math.sqrt(_dot(k, k))
    k = [k[0] / s, k[1] / s, k[2] / s]
    kv = _cross(k, v)
    kd = _dot(k, v) * (1 - c)
    return [v[i] * c + kv[i] * s + k[i] * kd for i in range(3)]


def _read_indices(data, mesh):
    fmt = "<%d%s" % (mesh["index_count"], "H" if mesh["index_size"] == 2 else "I")
    return struct.unpack_from(fmt, data, mesh["index_offset"])


def _frame_sign(data, mesh, entries):
    """+1/-1 so that sign*cross(T,B) points out of the surface (the game winds triangles clockwise)."""
    ta, ba = _attr(entries, "Tangent"), _attr(entries, "Binormal")
    if not ta or not ba:
        return 0
    idx = _read_indices(data, mesh)
    s0 = mesh["streams"][0]
    st, sb = mesh["streams"][ta[0]], mesh["streams"][ba[0]]
    vote = 0
    step = max(3, (len(idx) // 3 // 400) * 3)
    for t in range(0, len(idx) - 2, step):
        a, b, c = idx[t], idx[t + 1], idx[t + 2]
        pa, pb, pc = (struct.unpack_from("<3f", data, s0["offset"] + i * s0["stride"]) for i in (a, b, c))
        geo = _cross([pb[k] - pa[k] for k in range(3)], [pc[k] - pa[k] for k in range(3)])
        out = [-geo[0], -geo[1], -geo[2]]
        T = _unpack_n(data, st["offset"] + a * st["stride"] + ta[1])
        B = _unpack_n(data, sb["offset"] + a * sb["stride"] + ba[1])
        vote += 1 if _dot(_cross(T, B), out) > 0 else -1
    return 1 if vote >= 0 else -1


# ------------------------------------------------------------------ export
def export_obj(data, name="model"):
    m = pf.parse_dme(data)
    out = [f"# exported by H1Z1 Dev Hub from {name}", "# keep the 'g meshN' groups; re-import with Model Round-trip", f"o {name}"]
    base = 1
    for mi, mesh in enumerate(m["meshes"]):
        lname, entries = _entries_for(mesh)
        vc = mesh["vertex_count"]
        s0 = mesh["streams"][0]
        for v in range(vc):
            out.append("v %.6f %.6f %.6f" % struct.unpack_from("<3f", data, s0["offset"] + v * s0["stride"]))
        uv = _attr(entries, "Texcoord")
        for v in range(vc):
            if uv:
                st = mesh["streams"][uv[0]]
                p = st["offset"] + v * st["stride"] + uv[1]
                u, w = struct.unpack_from("<2f", data, p) if uv[2] == "Float2" else struct.unpack_from("<2e", data, p)
            else:
                u = w = 0.0
            out.append("vt %.6f %.6f" % (u, 1 - w))
        nrm = _attr(entries, "Normal")
        ta, ba = _attr(entries, "Tangent"), _attr(entries, "Binormal")
        sign = _frame_sign(data, mesh, entries) if (not nrm and ta and ba) else 0
        for v in range(vc):
            if nrm and nrm[2] == "Float3":
                st = mesh["streams"][nrm[0]]
                n = struct.unpack_from("<3f", data, st["offset"] + v * st["stride"] + nrm[1])
            elif sign:
                st, sb = mesh["streams"][ta[0]], mesh["streams"][ba[0]]
                n = _cross(_unpack_n(data, st["offset"] + v * st["stride"] + ta[1]), _unpack_n(data, sb["offset"] + v * sb["stride"] + ba[1]))
                n = _norm([sign * c for c in n])
            else:
                n = (0.0, 1.0, 0.0)
            out.append("vn %.5f %.5f %.5f" % tuple(n))
        out.append(f"g mesh{mi}" + (f"_{lname}" if lname else ""))
        idx = _read_indices(data, mesh)
        for t in range(0, len(idx) - 2, 3):
            a, b, c = (idx[t + k] + base for k in range(3))
            out.append(f"f {a}/{a}/{a} {b}/{b}/{b} {c}/{c}/{c}")
        base += vc
    return ("\n".join(out) + "\n").encode("utf-8")


# ------------------------------------------------------------------ OBJ parsing
def parse_obj(text):
    """-> {mesh_index: [(vi, ti, ni) triangles...]}, positions, uvs, normals. Faces are triangulated (fan)."""
    V, VT, VN = [], [], []
    groups = {}
    cur = 0
    seen_group = False
    for line in text.splitlines():
        if not line or line[0] == "#":
            continue
        p = line.split()
        if not p:
            continue
        k = p[0]
        if k == "v":
            V.append((float(p[1]), float(p[2]), float(p[3])))
        elif k == "vt":
            VT.append((float(p[1]), float(p[2]) if len(p) > 2 else 0.0))
        elif k == "vn":
            VN.append((float(p[1]), float(p[2]), float(p[3])))
        elif k in ("g", "o") and len(p) > 1:
            nm = p[1].lower()
            if nm.startswith("mesh"):
                digits = ""
                for ch in nm[4:]:
                    if ch.isdigit():
                        digits += ch
                    else:
                        break
                if digits:
                    cur = int(digits)
                    seen_group = True
        elif k == "f":
            corners = []
            for c in p[1:]:
                q = c.split("/")
                vi = int(q[0])
                ti = int(q[1]) if len(q) > 1 and q[1] else 0
                ni = int(q[2]) if len(q) > 2 and q[2] else 0
                corners.append((vi - 1 if vi > 0 else len(V) + vi, (ti - 1 if ti > 0 else len(VT) + ti) if ti else -1,
                                (ni - 1 if ni > 0 else len(VN) + ni) if ni else -1))
            tris = groups.setdefault(cur, [])
            for i in range(1, len(corners) - 1):
                tris.append((corners[0], corners[i], corners[i + 1]))
    return groups, V, VT, VN, seen_group


class _Grid:
    """Nearest-neighbour lookup over the original vertices."""

    def __init__(self, pts):
        self.pts = pts
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
        ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs), 1e-6)
        self.cell = ext / max(4.0, round(len(pts) ** (1 / 3.0)) * 2)
        self.map = {}
        for i, p in enumerate(pts):
            self.map.setdefault(self._key(p), []).append(i)

    def _key(self, p):
        c = self.cell
        return (int(math.floor(p[0] / c)), int(math.floor(p[1] / c)), int(math.floor(p[2] / c)))

    def nearest(self, p):
        kx, ky, kz = self._key(p)
        best, bd = -1, 1e30
        r = 1
        while True:
            for x in range(kx - r, kx + r + 1):
                for y in range(ky - r, ky + r + 1):
                    for z in range(kz - r, kz + r + 1):
                        if max(abs(x - kx), abs(y - ky), abs(z - kz)) != r and r > 1:
                            continue
                        for i in self.map.get((x, y, z), ()):
                            q = self.pts[i]
                            d = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 + (q[2] - p[2]) ** 2
                            if d < bd:
                                best, bd = i, d
            if best >= 0 and math.sqrt(bd) <= (r - 0.5) * self.cell or r > 64:
                if best >= 0:
                    return best, math.sqrt(bd)
            r += 1
            if r > 200:
                break
        # fallback: brute force
        for i, q in enumerate(self.pts):
            d = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 + (q[2] - p[2]) ** 2
            if d < bd:
                best, bd = i, d
        return best, math.sqrt(bd)


# ------------------------------------------------------------------ import
def import_obj(orig, obj_text):
    """-> (new_dme_bytes, report dict)."""
    m = pf.parse_dme(orig)
    groups, V, VT, VN, grouped = parse_obj(obj_text)
    if not groups:
        raise ValueError("the OBJ has no faces")
    if not grouped and len(m["meshes"]) > 1:
        raise ValueError(f"this model has {len(m['meshes'])} meshes: keep the 'g mesh0', 'g mesh1' ... group names from the export so faces can be routed")
    for gi in groups:
        if gi >= len(m["meshes"]):
            raise ValueError(f"OBJ group mesh{gi} does not exist in the original ({len(m['meshes'])} meshes)")
    report = {"meshes": []}
    mesh_blobs = []
    new_counts = []
    allp = []
    for mi, mesh in enumerate(m["meshes"]):
        lname, entries = _entries_for(mesh)
        vc0 = mesh["vertex_count"]
        streams = mesh["streams"]
        if mi not in groups:          # untouched mesh: copy as is
            start = streams[0]["offset"] - 4 - 32
            end = mesh["index_offset"] + mesh["index_size"] * mesh["index_count"]
            mesh_blobs.append(orig[start:end])
            new_counts.append((vc0, mesh["index_count"]))
            s0 = streams[0]
            allp += [struct.unpack_from("<3f", orig, s0["offset"] + v * s0["stride"]) for v in range(vc0)]
            report["meshes"].append({"mesh": mi, "status": "unchanged", "vertices": vc0, "triangles": mesh["index_count"] // 3})
            continue
        if not entries:
            raise ValueError(f"mesh{mi}: vertex layout not recognised (strides {[s['stride'] for s in streams]}), cannot rebuild it safely")
        tris = groups[mi]
        pos_a = _attr(entries, "Position")
        uv_a = _attr(entries, "Texcoord")
        n_a = _attr(entries, "Normal")
        t_a, b_a = _attr(entries, "Tangent"), _attr(entries, "Binormal")
        sign = _frame_sign(orig, mesh, entries) if (t_a and b_a) else 0
        s0 = streams[0]
        opos = [struct.unpack_from("<3f", orig, s0["offset"] + v * s0["stride"]) for v in range(vc0)]

        # unique corner -> new vertex
        corner_ids = {}
        verts = []          # (vi, ti, ni)
        indices = []
        for tri in tris:
            for c in tri:
                j = corner_ids.get(c)
                if j is None:
                    j = corner_ids[c] = len(verts)
                    verts.append(c)
                indices.append(j)
        used_v = sorted({c[0] for c in verts})
        # same-topology fast path: the group's OBJ vertices map 1:1 onto the original vertex order
        gmin = used_v[0]
        same = (len(verts) <= vc0 and all(c[0] - gmin < vc0 for c in verts)
                and all((c[1] in (-1, c[0])) and (c[2] in (-1, c[0])) for c in verts) and used_v[-1] - gmin < vc0)
        if same:
            order = list(range(gmin, gmin + vc0))
            remap = {vi: vi - gmin for vi in order}
            verts = [(vi, vi if vi < len(VT) else -1, vi if vi < len(VN) else -1) for vi in order if vi < len(V)]
            if len(verts) != vc0:
                same = False
            else:
                indices = [remap[c[0]] for tri in tris for c in tri]
                donors = list(range(vc0))
        if not same:
            verts = list(corner_ids.keys())
            indices = [corner_ids[c] for tri in tris for c in tri]
            grid = _Grid(opos)
            cache = {}
            donors = []
            for c in verts:
                d = cache.get(c[0])
                if d is None:
                    d = cache[c[0]] = grid.nearest(V[c[0]])[0]
                donors.append(d)
        vc = len(verts)
        bufs = [bytearray(vc * s["stride"]) for s in streams]
        moved = 0
        maxd = 0.0
        for j, (vi, ti, ni) in enumerate(verts):
            d = donors[j]
            for si, s in enumerate(streams):
                bufs[si][j * s["stride"]:(j + 1) * s["stride"]] = orig[s["offset"] + d * s["stride"]:s["offset"] + (d + 1) * s["stride"]]
            p = V[vi]
            dist = math.dist(p, opos[d])
            if dist > 1e-6:
                moved += 1
                maxd = max(maxd, dist)
            struct.pack_into("<3f", bufs[pos_a[0]], j * streams[pos_a[0]]["stride"] + pos_a[1], *p)
            if uv_a and ti >= 0:
                u, w = VT[ti][0], 1 - VT[ti][1]
                o = j * streams[uv_a[0]]["stride"] + uv_a[1]
                if uv_a[2] == "Float2":
                    struct.pack_into("<2f", bufs[uv_a[0]], o, u, w)
                else:
                    struct.pack_into("<2e", bufs[uv_a[0]], o, max(-65000, min(65000, u)), max(-65000, min(65000, w)))
            if ni >= 0:
                n = _norm(VN[ni])
                if n_a and n_a[2] == "Float3":
                    struct.pack_into("<3f", bufs[n_a[0]], j * streams[n_a[0]]["stride"] + n_a[1], *n)
                elif sign and t_a[2].lower() == "ubyte4n" and b_a[2].lower() == "ubyte4n":
                    st, sb = streams[t_a[0]], streams[b_a[0]]
                    po, bo = st["offset"] + d * st["stride"] + t_a[1], sb["offset"] + d * sb["stride"] + b_a[1]
                    T, B = _unpack_n(orig, po), _unpack_n(orig, bo)
                    n0 = _norm([sign * c for c in _cross(T, B)])
                    if _dot(n0, n) < 0.9995:     # only re-orient the frame when the normal really changed
                        T2, B2 = _norm(_rotate_to(T, n0, n)), _norm(_rotate_to(B, n0, n))
                        bufs[t_a[0]][j * st["stride"] + t_a[1]:j * st["stride"] + t_a[1] + 4] = _pack_n(T2, orig[po + 3])
                        bufs[b_a[0]][j * sb["stride"] + b_a[1]:j * sb["stride"] + b_a[1] + 4] = _pack_n(B2, orig[bo + 3])
        isz = mesh["index_size"] if (mesh["index_size"] == 4 or vc <= 65535) else 4
        hdr = struct.pack("<8I", mesh["draw_offset"], mesh["draw_count"], mesh["bone_count"], mesh["unknown"], len(streams), isz, len(indices), vc)
        blob = bytearray(hdr)
        for si, s in enumerate(streams):
            blob += struct.pack("<I", s["stride"]) + bufs[si]
        blob += struct.pack("<%d%s" % (len(indices), "H" if isz == 2 else "I"), *indices)
        mesh_blobs.append(bytes(blob))
        new_counts.append((vc, len(indices)))
        allp += [V[c[0]] for c in verts]
        report["meshes"].append({"mesh": mi, "status": "same topology (exact donors)" if same else "new topology (nearest-vertex donors)",
                                 "layout": lname, "vertices": vc, "was_vertices": vc0, "triangles": len(indices) // 3,
                                 "was_triangles": mesh["index_count"] // 3, "moved_vertices": moved, "max_move": round(maxd, 5),
                                 "uvs_from_obj": bool(uv_a and any(c[1] >= 0 for c in verts)), "normals_from_obj": any(c[2] >= 0 for c in verts),
                                 "index_size": isz})

    # ---- reassemble
    dmat_end = 12 + struct.unpack_from("<I", orig, 8)[0]
    mesh_end = m["meshes"][-1]["index_offset"] + m["meshes"][-1]["index_size"] * m["meshes"][-1]["index_count"]
    ndraw = struct.unpack_from("<I", orig, mesh_end)[0]
    draws = bytearray(orig[mesh_end + 4:mesh_end + 4 + 36 * ndraw])
    for mi, mesh in enumerate(m["meshes"]):
        vc, ic = new_counts[mi]
        if mesh["draw_count"] != 1:
            if (vc, ic) != (mesh["vertex_count"], mesh["index_count"]):
                raise ValueError(f"mesh{mi} has {mesh['draw_count']} draw calls; only single-draw meshes can change size")
            continue
        o = mesh["draw_offset"] * 36
        struct.pack_into("<4I", draws, o + 20, 0, vc, 0, ic)
    xs = [p[0] for p in allp]; ys = [p[1] for p in allp]; zs = [p[2] for p in allp]
    bbox = struct.pack("<6f", min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
    out = bytearray(orig[:dmat_end]) + bbox + struct.pack("<I", len(m["meshes"]))
    for b in mesh_blobs:
        out += b
    out += struct.pack("<I", ndraw) + draws + orig[mesh_end + 4 + 36 * ndraw:]
    chk = pf.parse_dme(bytes(out))           # must parse back cleanly
    if chk["end"] != m["end"] + (len(out) - len(orig)):
        raise ValueError("rebuilt model failed its self-check")
    report.update({"bytes": len(out), "was_bytes": len(orig), "bones": len(m["bones"]), "materials_kept": True,
                   "bbox": [round(x, 4) for x in struct.unpack("<6f", bbox)]})
    return bytes(out), report
