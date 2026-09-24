#!/usr/bin/env python3
"""
pack2formats.py - structured decoders for the binary asset formats found inside
Forgelight (H1Z1 / PlanetSide 2) .pack2 archives.

Every decoder returns a plain dict (JSON-serialisable) with at least:
  {"format": <name>, "status": "decoded" | "partial" | "header-only" | "unknown", ...}

Decoders and what has been verified against real H1Z1 files (2026-09-16):
  DMAT (.dma)          material: texture list + parameters. Structure fully decoded (parses to
                       exact end of file on every sample). Parameter *names* are 32-bit hashes of
                       shader variable names that live in compiled .fxo shaders, not in any
                       shipped text file; texture parameters are resolved by ORDER (the texture
                       list order equals texture-parameter order), and the hash->name pairs are
                       learned from every material seen so embedded materials get names too.
                       Round-trips: parse -> serialize is byte-identical, so edits are safe.
  DMOD (.dme / .dmv)   model: embedded DMAT, bounding box, meshes (vertex streams, indices),
                       draw calls, bone map, bones.  Verified to parse to end-of-file (last 4
                       bytes are a trailing zero u32).  OBJ export uses stream 0 = float3 position;
                       UVs are recovered when materials_3.xml input layouts identify the stride.
  CFX  (.gfx)          Scaleform GFx: zlib-compressed SWF.  Inflated and tag-walked.  Extracts
                       exporter info, external image references (this is the img<hash>.dds ->
                       readable icon name mapping), symbol classes, fonts, export names.
  ZONE (.zone)         header + section offsets + eco/flora/object names (best effort).
  CNK0/CNK2/CTG1       terrain chunks / tiles: header decoded; payload is LZHAM-compressed
                       (no pure-Python LZHAM decoder is bundled).
  CDTA (.cdt)          collision: header + vertex-looking float triplets (partial).
  NxParameterized(.apx) NVIDIA APEX: header + class/string table.
  MRN, SRT, FXD, CEL   header + embedded strings.
"""
import re
import struct
import zlib

# ------------------------------------------------------------------ helpers
D3DX_CLASS = {0: "scalar", 1: "vector", 2: "matrix_rows", 3: "matrix_cols", 4: "object", 5: "struct"}
D3DX_TYPE = {0: "void", 1: "bool", 2: "int", 3: "float", 4: "string", 5: "texture", 6: "texture1d", 7: "texture2d",
             8: "texture3d", 9: "texturecube", 10: "sampler", 11: "sampler1d", 12: "sampler2d", 13: "sampler3d",
             14: "samplercube", 15: "pixelshader", 16: "vertexshader", 17: "pixelfragment", 18: "vertexfragment", 19: "unsupported"}
TEXTURE_HASHES = {}  # learned: uint32 -> texture file name


def strings_in(data, minlen=5, limit=400):
    return [s.decode("latin-1") for s in re.findall(rb"[\x20-\x7e]{%d,}" % minlen, data)[:limit]]


def u32(d, o):
    return struct.unpack_from("<I", d, o)[0]


def f32s(d, o, n):
    return [round(x, 5) for x in struct.unpack_from("<%df" % n, d, o)]


def sniff(name, data):
    """Pick a decoder from the payload magic / extension. Returns (format_id, decoder)."""
    ext = (name or "").rsplit(".", 1)[-1].lower() if name and "." in name else ""
    head = data[:4]
    if head == b"DMAT":
        return "DMAT", decode_dmat
    if head == b"DMOD":
        return "DMOD", decode_dme
    if head[:3] == b"CFX" or head[:3] in (b"CWS", b"FWS", b"ZWS"):
        return "GFX", decode_gfx
    if head == b"ZONE":
        return "ZONE", decode_zone
    if head[:3] in (b"CNK", b"CTG"):
        return head.decode("latin-1"), decode_chunk
    if head == b"CDTA":
        return "CDTA", decode_cdt
    if head == b"Z[\\]":
        return "APX", decode_apx
    if head == b"SRT ":
        return "SRT", decode_srt
    if ext == "mrn":
        return "MRN", decode_mrn
    if ext == "fxd":
        return "FXD", decode_fxd
    if ext == "cel" or head == b"\xee\xee\xcd\xab":
        return "CEL", decode_cel
    if ext == "lzham" or head[:2] == b"\x5e\xd1":
        return "LZHAM", decode_lzham
    return None, None


def decode(name, data):
    fmt, fn = sniff(name, data)
    if fn is None:
        return {"format": "unknown", "status": "unknown", "size": len(data), "strings": strings_in(data)}
    try:
        r = fn(data)
        r.setdefault("format", fmt)
        r.setdefault("status", "decoded")
        r["size"] = len(data)
        return r
    except Exception as ex:  # noqa: BLE001
        return {"format": fmt, "status": "error", "error": f"{type(ex).__name__}: {ex}", "size": len(data),
                "strings": strings_in(data)}


# ------------------------------------------------------------------ DMAT
def parse_dmat(d, off=0):
    if d[off:off + 4] != b"DMAT":
        raise ValueError("no DMAT magic")
    version, tex_len = struct.unpack_from("<II", d, off + 4)
    o = off + 12
    textures = [t.decode("latin-1") for t in d[o:o + tex_len].split(b"\0") if t]
    o += tex_len
    mat_count = u32(d, o)
    o += 4
    materials = []
    for _ in range(mat_count):
        name_hash, data_len, def_hash, param_count = struct.unpack_from("<IIII", d, o)
        o += 16
        params = []
        for _ in range(param_count):
            sem, cls, typ, ln = struct.unpack_from("<IIII", d, o)
            o += 16
            params.append({"semantic": f"{sem:08x}", "class": cls, "type": typ, "raw": d[o:o + ln]})
            o += ln
        materials.append({"name_hash": f"{name_hash:08x}", "definition_hash": f"{def_hash:08x}",
                          "data_len": data_len, "params": params})
    return {"version": version, "textures": textures, "materials": materials}, o


def _param_value(prm):
    raw, cls, typ = prm["raw"], prm["class"], prm["type"]
    n = len(raw)
    if cls == 4 and n == 4:
        return {"texture_hash": f"{u32(raw, 0):08x}"}
    if typ == 3 and n % 4 == 0 and n:
        vals = list(struct.unpack_from("<%df" % (n // 4), raw, 0))  # exact, so re-serialising is byte-identical
        return vals[0] if n == 4 else vals
    if typ in (1, 2) and n == 4:
        return struct.unpack_from("<i", raw, 0)[0]
    return {"hex": raw.hex()}


def _dmat_public(parsed):
    """JSON view: values typed, texture params resolved by order."""
    out = {"version": parsed["version"], "textures": list(parsed["textures"]), "materials": []}
    for m in parsed["materials"]:
        tex_iter = iter(parsed["textures"])
        params = []
        for prm in m["params"]:
            v = _param_value(prm)
            p = {"semantic": prm["semantic"], "class": D3DX_CLASS.get(prm["class"], prm["class"]),
                 "type": D3DX_TYPE.get(prm["type"], prm["type"]), "value": v}
            if isinstance(v, dict) and "texture_hash" in v:
                h = int(v["texture_hash"], 16)
                if h:
                    tname = next(tex_iter, None)
                    if tname:
                        p["texture"] = tname
                        TEXTURE_HASHES.setdefault(h, tname)
                    elif h in TEXTURE_HASHES:
                        p["texture"] = TEXTURE_HASHES[h]
                else:
                    p["texture"] = None
            params.append(p)
        out["materials"].append({"name_hash": m["name_hash"], "definition_hash": m["definition_hash"], "params": params})
    return out


def decode_dmat(data):
    parsed, end = parse_dmat(data)
    r = _dmat_public(parsed)
    r["editable"] = True
    r["trailing_bytes"] = len(data) - end
    r["notes"] = ("Parameter names are hashes of shader variable names (not shipped); texture parameters are matched "
                  "to the texture list by order. Edit textures[] / values and Apply to stage a rebuilt file.")
    return r


def serialize_dmat(doc):
    """Rebuild DMAT bytes from the public JSON form (as produced by decode_dmat, possibly edited)."""
    tex_blob = b"".join(t.encode("latin-1") + b"\0" for t in doc["textures"])
    out = bytearray(b"DMAT" + struct.pack("<II", doc.get("version", 1), len(tex_blob)) + tex_blob)
    out += struct.pack("<I", len(doc["materials"]))
    class_ids = {v: k for k, v in D3DX_CLASS.items()}
    type_ids = {v: k for k, v in D3DX_TYPE.items()}
    name_to_hash = {v: k for k, v in TEXTURE_HASHES.items()}
    for m in doc["materials"]:
        body = bytearray()
        for p in m["params"]:
            cls = p["class"] if isinstance(p["class"], int) else class_ids[p["class"]]
            typ = p["type"] if isinstance(p["type"], int) else type_ids[p["type"]]
            v = p["value"]
            if isinstance(v, dict) and "texture_hash" in v:
                # The same texture name carries different values in different materials, so the
                # value is not a plain name hash: always write back exactly what the document holds.
                raw = struct.pack("<I", int(v["texture_hash"], 16))
            elif isinstance(v, dict) and "hex" in v:
                raw = bytes.fromhex(v["hex"])
            elif isinstance(v, list):
                raw = struct.pack("<%df" % len(v), *[float(x) for x in v])
            elif typ == 3:
                raw = struct.pack("<f", float(v))
            else:
                raw = struct.pack("<i", int(v))
            body += struct.pack("<IIII", int(p["semantic"], 16), cls, typ, len(raw)) + raw
        out += struct.pack("<IIII", int(m["name_hash"], 16), len(body) + 8, int(m["definition_hash"], 16), len(m["params"]))
        out += body
    return bytes(out)


# ------------------------------------------------------------------ DMOD (.dme / .dmv)
INPUT_LAYOUTS = None  # filled by load_material_xml: name -> [(stream, type, usage, index)]
TYPE_SIZES = {"Float3": 12, "Float2": 8, "Float1": 4, "Float4": 16, "D3dcolor": 4, "ubyte4n": 4, "Float16_2": 4,
              "Float16_4": 8, "Short2": 4, "Short4": 8, "byte4": 4, "ubyte4": 4, "Short2n": 4, "Short4n": 8,
              "float16_2": 4, "float16_4": 8, "UByte4N": 4, "D3DCOLOR": 4}


def load_material_xml(xml_bytes):
    """Parse InputLayouts from materials_3.xml so vertex streams can be interpreted."""
    global INPUT_LAYOUTS
    text = xml_bytes.decode("utf-8", "replace")
    layouts = {}
    parts = re.split(r'<Object Class="InputLayout" Name="', text)[1:]
    for part in parts:
        name = part.split('"', 1)[0]
        body = part.split("</Array>", 1)[0]
        entries = re.findall(r'<Object Class="LayoutEntry"\s+Stream="(\d+)"\s+Type="([^"]+)"\s+Usage="([^"]+)"\s+UsageIndex="(\d+)"', body)
        layouts[name] = [(int(s), t, u, int(i)) for s, t, u, i in entries]
    INPUT_LAYOUTS = layouts
    return len(layouts)


def _layout_strides(entries):
    strides = {}
    for s, t, _, _ in entries:
        strides[s] = strides.get(s, 0) + TYPE_SIZES.get(t, 0)
    return strides


def _match_layout(stream_strides):
    if not INPUT_LAYOUTS:
        return None, None
    sig = {i: s for i, s in enumerate(stream_strides)}
    for name, entries in INPUT_LAYOUTS.items():
        if _layout_strides(entries) == sig and any(u == "Texcoord" for _, _, u, _ in entries):
            return name, entries
    for name, entries in INPUT_LAYOUTS.items():
        if _layout_strides(entries) == sig:
            return name, entries
    return None, None


def parse_dme(d):
    if d[:4] != b"DMOD":
        raise ValueError("no DMOD magic")
    version, dmat_len = struct.unpack_from("<II", d, 4)
    dmat, o = parse_dmat(d, 12)
    if o != 12 + dmat_len:
        raise ValueError("embedded DMAT length mismatch")
    bbox = f32s(d, o, 6)
    o += 24
    mesh_count = u32(d, o)
    o += 4
    meshes = []
    for _ in range(mesh_count):
        draw_offset, draw_count, bone_count, unk, stream_count, index_size, index_count, vertex_count = struct.unpack_from("<8I", d, o)
        o += 32
        streams = []
        for _ in range(stream_count):
            stride = u32(d, o)
            o += 4
            streams.append({"stride": stride, "offset": o})
            o += stride * vertex_count
        meshes.append({"draw_offset": draw_offset, "draw_count": draw_count, "bone_count": bone_count, "unknown": unk,
                       "index_size": index_size, "index_count": index_count, "vertex_count": vertex_count,
                       "streams": streams, "index_offset": o})
        o += index_size * index_count
    draw_call_count = u32(d, o)
    o += 4
    draws = []
    for i in range(draw_call_count):
        f = struct.unpack_from("<9I", d, o)
        o += 36
        draws.append({"unknown0": f[0] if f[0] != 0xFFFFFFFF else -1, "bone_start": f[1], "bone_count": f[2], "delta": f[3],
                      "unknown1": f[4], "vertex_offset": f[5], "vertex_count": f[6], "index_offset": f[7], "index_count": f[8]})
    bone_map_count = u32(d, o)
    o += 4
    bone_map = [struct.unpack_from("<HH", d, o + 4 * i) for i in range(bone_map_count)]
    o += 4 * bone_map_count
    bone_count = u32(d, o)
    o += 4
    bones = []
    inv_o, bb_o, nm_o = o, o + 48 * bone_count, o + 72 * bone_count
    for i in range(bone_count):
        bones.append({"inverse_bind_pose": f32s(d, inv_o + 48 * i, 12), "bbox": f32s(d, bb_o + 24 * i, 6),
                      "name_hash": f"{u32(d, nm_o + 4 * i):08x}"})
    o = nm_o + 4 * bone_count
    return {"version": version, "dmat": dmat, "bbox": bbox, "meshes": meshes, "draw_calls": draws,
            "bone_map": bone_map, "bones": bones, "end": o}


def decode_dme(data):
    m = parse_dme(data)
    meshes = []
    for i, mesh in enumerate(m["meshes"]):
        strides = [s["stride"] for s in mesh["streams"]]
        lname, _ = _match_layout(strides)
        meshes.append({"index": i, "vertices": mesh["vertex_count"], "indices": mesh["index_count"],
                       "triangles": mesh["index_count"] // 3, "index_size": mesh["index_size"],
                       "vertex_streams": strides, "input_layout_guess": lname,
                       "draw_offset": mesh["draw_offset"], "draw_count": mesh["draw_count"], "bone_count": mesh["bone_count"]})
    dmat = _dmat_public(m["dmat"])
    return {"version": m["version"], "bounding_box": {"min": m["bbox"][:3], "max": m["bbox"][3:]},
            "materials": dmat, "meshes": meshes, "draw_calls": m["draw_calls"],
            "bone_map": [{"bone": a, "global": b} for a, b in m["bone_map"]], "bones": m["bones"],
            "trailing_bytes": len(data) - m["end"], "exports": ["obj"],
            "notes": "Vertex stream 0 is float3 position. UV/normal layout is guessed from materials_3.xml input layouts when loaded."}


def _read_attr(d, base, stride, entries, usage, idx=0):
    """Return (offset_in_vertex, type) of a layout entry inside a stream."""
    off = 0
    for s, t, u, i in entries:
        if s != idx:
            continue
        if u == usage:
            return off, t
        off += TYPE_SIZES.get(t, 0)
    return None, None


def _half(h):
    s = (h >> 15) & 1
    e = (h >> 10) & 0x1F
    f = h & 0x3FF
    if e == 0:
        v = (f / 1024.0) * 2 ** -14
    elif e == 31:
        v = float("inf") if f == 0 else float("nan")
    else:
        v = (1 + f / 1024.0) * 2 ** (e - 15)
    return -v if s else v


def export_obj(data, name="model"):
    m = parse_dme(data)
    lines = [f"# exported by pack2editor from {name}", f"o {name}"]
    vbase = 1
    tbase = 1
    nbase = 1
    for mi, mesh in enumerate(m["meshes"]):
        strides = [s["stride"] for s in mesh["streams"]]
        lname, entries = _match_layout(strides)
        s0 = mesh["streams"][0]
        vc = mesh["vertex_count"]
        for v in range(vc):
            x, y, z = struct.unpack_from("<3f", data, s0["offset"] + v * s0["stride"])
            lines.append(f"v {x:.6f} {y:.6f} {z:.6f}")
        has_uv = has_n = False
        if entries:
            for si, st in enumerate(mesh["streams"]):
                sub = [(s, t, u, i) for s, t, u, i in entries if s == si]
                uoff, utype = _read_attr(data, 0, st["stride"], entries, "Texcoord", si)
                noff, ntype = _read_attr(data, 0, st["stride"], entries, "Normal", si)
                if uoff is not None and not has_uv and utype in ("Float2", "Float16_2", "float16_2"):
                    has_uv = True
                    for v in range(vc):
                        p = st["offset"] + v * st["stride"] + uoff
                        if utype == "Float2":
                            u, w = struct.unpack_from("<2f", data, p)
                        else:
                            a, b = struct.unpack_from("<2H", data, p)
                            u, w = _half(a), _half(b)
                        lines.append(f"vt {u:.6f} {1 - w:.6f}")
                if noff is not None and not has_n and ntype == "Float3":
                    has_n = True
                    for v in range(vc):
                        x, y, z = struct.unpack_from("<3f", data, st["offset"] + v * st["stride"] + noff)
                        lines.append(f"vn {x:.6f} {y:.6f} {z:.6f}")
        lines.append(f"g mesh{mi}" + (f"_{lname}" if lname else ""))
        fmt = "<H" if mesh["index_size"] == 2 else "<I"
        isz = mesh["index_size"]
        ic = mesh["index_count"]
        io = mesh["index_offset"]
        for t in range(ic // 3):
            a, b, c = (struct.unpack_from(fmt, data, io + (t * 3 + k) * isz)[0] for k in range(3))
            def vref(i):
                s = str(i + vbase)
                if has_uv and has_n:
                    return f"{s}/{i + tbase}/{i + nbase}"
                if has_uv:
                    return f"{s}/{i + tbase}"
                if has_n:
                    return f"{s}//{i + nbase}"
                return s
            lines.append(f"f {vref(a)} {vref(b)} {vref(c)}")
        vbase += vc
        if has_uv:
            tbase += vc
        if has_n:
            nbase += vc
    return ("\n".join(lines) + "\n").encode("utf-8")


# ------------------------------------------------------------------ GFX / SWF
SWF_TAGS = {0: "End", 1: "ShowFrame", 2: "DefineShape", 4: "PlaceObject", 5: "RemoveObject", 6: "DefineBits", 7: "DefineButton",
            8: "JPEGTables", 9: "SetBackgroundColor", 10: "DefineFont", 11: "DefineText", 12: "DoAction", 13: "DefineFontInfo",
            14: "DefineSound", 15: "StartSound", 17: "DefineButtonSound", 18: "SoundStreamHead", 19: "SoundStreamBlock",
            20: "DefineBitsLossless", 21: "DefineBitsJPEG2", 22: "DefineShape2", 23: "DefineButtonCxform", 24: "Protect",
            26: "PlaceObject2", 28: "RemoveObject2", 32: "DefineShape3", 33: "DefineText2", 34: "DefineButton2",
            35: "DefineBitsJPEG3", 36: "DefineBitsLossless2", 37: "DefineEditText", 39: "DefineSprite", 43: "FrameLabel",
            45: "SoundStreamHead2", 46: "DefineMorphShape", 48: "DefineFont2", 56: "ExportAssets", 57: "ImportAssets",
            58: "EnableDebugger", 59: "DoInitAction", 60: "DefineVideoStream", 61: "VideoFrame", 62: "DefineFontInfo2",
            64: "EnableDebugger2", 65: "ScriptLimits", 66: "SetTabIndex", 69: "FileAttributes", 70: "PlaceObject3",
            71: "ImportAssets2", 73: "DefineFontAlignZones", 74: "CSMTextSettings", 75: "DefineFont3", 76: "SymbolClass",
            77: "Metadata", 78: "DefineScalingGrid", 82: "DoABC", 83: "DefineShape4", 84: "DefineMorphShape2",
            86: "DefineSceneAndFrameLabelData", 87: "DefineBinaryData", 88: "DefineFontName", 89: "StartSound2",
            90: "DefineBitsJPEG4", 91: "DefineFont4",
            1000: "GFX_ExporterInfo", 1001: "GFX_DefineExternalImage", 1002: "GFX_FontTextureInfo",
            1003: "GFX_DefineExternalGradient", 1004: "GFX_DefineGradientMap", 1005: "GFX_DefineCompactedFont",
            1006: "GFX_DefineExternalSound", 1007: "GFX_DefineExternalStreamSound", 1008: "GFX_DefineSubImage",
            1009: "GFX_DefineExternalImage2"}


def gfx_inflate(data):
    """Return (swf_body_without_header, version, declared_len, was_compressed)."""
    sig = data[:3]
    version = data[3]
    declared = u32(data, 4)
    if sig in (b"CFX", b"CWS"):
        body = zlib.decompress(data[8:])
    elif sig in (b"GFX", b"FWS"):
        body = data[8:]
    elif sig == b"ZWS":
        raise ValueError("LZMA-compressed SWF not supported")
    else:
        raise ValueError("not a SWF/GFx file")
    return body, version, declared, sig


def _pstr(d, o):
    n = d[o]
    return d[o + 1:o + 1 + n].decode("latin-1", "replace"), o + 1 + n


def _cstr(d, o):
    e = d.index(b"\0", o)
    return d[o:e].decode("latin-1", "replace"), e + 1


def decode_gfx(data):
    body, version, declared, sig = gfx_inflate(data)
    nbits = body[0] >> 3
    rect_bytes = (5 + 4 * nbits + 7) // 8
    o = rect_bytes
    bits = int.from_bytes(body[:rect_bytes], "big")
    total_bits = rect_bytes * 8
    def field(k):
        shift = total_bits - 5 - nbits * (k + 1)
        v = (bits >> shift) & ((1 << nbits) - 1)
        if v & (1 << (nbits - 1)):
            v -= 1 << nbits
        return v / 20.0
    stage = {"xmin": field(0), "xmax": field(1), "ymin": field(2), "ymax": field(3)}
    frame_rate = struct.unpack_from("<H", body, o)[0] / 256.0
    frame_count = struct.unpack_from("<H", body, o + 2)[0]
    o += 4
    tags = []
    counts = {}
    images, symbols, fonts, exports, abc, exporter, labels, fontinfo = [], [], [], [], [], None, [], []
    while o + 2 <= len(body):
        hdr = struct.unpack_from("<H", body, o)[0]
        code, ln = hdr >> 6, hdr & 0x3F
        o += 2
        if ln == 0x3F:
            ln = u32(body, o)
            o += 4
        t = body[o:o + ln]
        name = SWF_TAGS.get(code, f"tag{code}")
        counts[name] = counts.get(name, 0) + 1
        try:
            if code in (1001, 1009):
                p = 0
                cid = struct.unpack_from("<H", t, p)[0] if code == 1001 else u32(t, p)
                p += 2 if code == 1001 else 4
                fmt, w, h = struct.unpack_from("<HHH", t, p)
                p += 6
                exp, p = _pstr(t, p)
                fn, p = _pstr(t, p)
                images.append({"id": cid, "export_name": exp, "file": fn, "width": w, "height": h, "bitmap_format": fmt})
            elif code == 1000:
                p = 0
                ver = struct.unpack_from("<H", t, p)[0]
                p += 2
                flags = None
                if ver >= 0x10A:
                    flags = u32(t, p)
                    p += 4
                fmt = struct.unpack_from("<H", t, p)[0]
                p += 2
                prefix, p = _pstr(t, p)
                nm, p = _pstr(t, p)
                exporter = {"version": f"{ver >> 8}.{ver & 0xFF}", "flags": flags, "bitmap_format": fmt, "prefix": prefix, "name": nm}
            elif code == 76:
                n = struct.unpack_from("<H", t, 0)[0]
                p = 2
                for _ in range(n):
                    cid = struct.unpack_from("<H", t, p)[0]
                    nm, p = _cstr(t, p + 2)
                    symbols.append({"id": cid, "class": nm})
            elif code == 56:
                n = struct.unpack_from("<H", t, 0)[0]
                p = 2
                for _ in range(n):
                    cid = struct.unpack_from("<H", t, p)[0]
                    nm, p = _cstr(t, p + 2)
                    exports.append({"id": cid, "name": nm})
            elif code in (48, 75):
                fid = struct.unpack_from("<H", t, 0)[0]
                flags = t[2]
                nmlen = t[4]
                fonts.append({"id": fid, "name": t[5:5 + nmlen].decode("latin-1", "replace"), "tag": name,
                              "bold": bool(flags & 1), "italic": bool(flags & 2)})
            elif code == 88:
                fid = struct.unpack_from("<H", t, 0)[0]
                nm, p = _cstr(t, 2)
                cp, p = _cstr(t, p)
                fontinfo.append({"id": fid, "name": nm, "copyright": cp})
            elif code == 82:
                nm, p = _cstr(t, 4)
                abc.append({"name": nm, "bytes": ln - p})
            elif code == 43:
                nm, _ = _cstr(t, 0)
                labels.append(nm)
            elif code == 1002:
                fid = struct.unpack_from("<H", t, 0)[0]
                tid = struct.unpack_from("<H", t, 2)[0]
                fontinfo.append({"id": fid, "texture_id": tid, "tag": name})
        except Exception as ex:  # noqa: BLE001
            tags.append({"tag": name, "len": ln, "error": str(ex)})
        if len(tags) < 4000:
            tags.append({"tag": name, "len": ln})
        o += ln
        if code == 0:
            break
    return {"format": "GFX", "signature": sig.decode("latin-1"), "swf_version": version, "declared_length": declared,
            "inflated_length": len(body), "stage": stage, "frame_rate": frame_rate, "frame_count": frame_count,
            "exporter": exporter, "external_images": images, "symbol_classes": symbols, "export_assets": exports,
            "fonts": fonts, "font_info": fontinfo, "abc_scripts": abc, "frame_labels": labels,
            "tag_counts": dict(sorted(counts.items(), key=lambda kv: -kv[1])), "tags": tags, "exports": ["swf"],
            "notes": "external_images maps the hashed img*.dds texture names in the same archive to the icon's export name."}


def export_swf(data):
    body, version, declared, sig = gfx_inflate(data)
    return b"FWS" + bytes([version]) + struct.pack("<I", len(body) + 8) + body


# ------------------------------------------------------------------ ZONE
def _zstr(d, o):
    n = u32(d, o)
    return d[o + 4:o + 4 + n].decode("latin-1", "replace").rstrip("\0"), o + 4 + n


def decode_zone(data):
    version = u32(data, 4)
    hdr = struct.unpack_from("<12I", data, 0)
    r = {"format": "ZONE", "version": version, "status": "partial", "header_u32": list(hdr[1:])}
    # Offsets table (H1Z1 v7 has an extra u32 after the version; PS2 v1 has 6 offsets immediately)
    if version >= 4:
        offs = struct.unpack_from("<7I", data, 12)
        keys = ["ecos", "floras", "invisible_walls", "objects", "lights", "unknowns", "decals"]
        po = 40
    else:
        offs = struct.unpack_from("<6I", data, 8)
        keys = ["ecos", "floras", "invisible_walls", "objects", "lights", "unknowns"]
        po = 32
    r["offsets"] = dict(zip(keys, offs))
    r["quads_per_tile"], = struct.unpack_from("<I", data, po)
    r["tile_size"], r["tile_height"] = struct.unpack_from("<2f", data, po + 4)
    r["verts_per_tile"], r["tiles_per_chunk"] = struct.unpack_from("<2I", data, po + 12)
    r["start_x"], r["start_y"], r["chunks_x"], r["chunks_y"] = struct.unpack_from("<4i", data, po + 20)
    secs = {}
    for k, off in r["offsets"].items():
        nxt = min([x for x in offs if x > off] + [len(data)])
        secs[k] = {"offset": off, "length": nxt - off, "strings": strings_in(data[off:nxt], 4, 300)}
    r["sections"] = secs
    # objects (v7 layout, derived from LoginZone.zone): count; per object: actor cstring, f32 render distance,
    # u32 unk, u32 instance count; per instance: pos float4, rot float4 (radians), scale float4, u32 id,
    # u32 unk, u8 unk, f32 unk(1.0), then counted lists: A x u32, B x {u32 n, n x {param hash, f32}},
    # C x (unknown, always 0 seen), D x {u32 hash, float4}, then 5 trailing bytes.
    try:
        o = r["offsets"]["objects"]
        n = u32(data, o)
        o += 4
        objs = []
        total_inst = 0
        for _ in range(n):
            e = data.index(b"\0", o)
            actor = data[o:e].decode("latin-1")
            o = e + 1
            # v7 carries an extra u32 before the instance count; v5 (the KotK depot's
            # Z2, 789 actors / 614 296 instances, parsed to the byte) does not.
            if version >= 7:
                rd, unk, ic = struct.unpack_from("<fII", data, o)
                o += 12
            else:
                rd, ic = struct.unpack_from("<fI", data, o)
                o += 8
            inst = []
            for _ in range(ic):
                pos = f32s(data, o, 4)
                rot = f32s(data, o + 16, 4)
                scl = f32s(data, o + 32, 4)
                iid = u32(data, o + 48)
                o += 57 if version >= 7 else 53  # 48 + u32 id (+ u32 unk in v7) + u8 unk
                one = struct.unpack_from("<f", data, o)[0]
                o += 4
                a = u32(data, o)
                o += 4
                hashes = [{"hash": f"{u32(data, o + 8 * i):08x}", "value": u32(data, o + 8 * i + 4)} for i in range(a)]
                o += 8 * a
                b = u32(data, o)
                o += 4
                overrides = []
                for _ in range(b):
                    ph, val = struct.unpack_from("<If", data, o)
                    overrides.append({"param": f"{ph:08x}", "value": round(val, 5)})
                    o += 8
                c = u32(data, o)
                o += 4
                if c:
                    raise ValueError(f"unexpected list C={c} in instance of {actor}")
                dcount = u32(data, o)
                o += 4
                extra = []
                for _ in range(dcount):
                    extra.append({"hash": f"{u32(data, o):08x}", "vec": f32s(data, o + 4, 4)})
                    o += 20
                o += 5
                d = {"pos": pos[:3], "rot": rot[:3], "scale": scl[:3], "id": iid}
                if hashes:
                    d["hashes"] = hashes
                if overrides:
                    d["material_overrides"] = overrides
                if extra:
                    d["extra"] = extra
                inst.append(d)
            total_inst += ic
            objs.append({"actor": actor, "render_distance": round(rd, 3), "instances": inst})
        r["objects"] = objs
        r["object_count"] = n
        r["instance_count"] = total_inst
        if o == r["offsets"]["lights"]:
            r["status"] = "decoded" if version in (5, 7) else "partial"
        else:
            r["objects_parse_note"] = f"object section ended at {o}, lights start at {r['offsets']['lights']}"
    except Exception as ex:  # noqa: BLE001
        r["objects_error"] = str(ex)
    # ecos: count; per eco: name, colour map, spec map, u32 detail repeat, floats, physics material, ...
    try:
        o = r["offsets"]["ecos"]
        n = u32(data, o)
        o += 4
        ecos = []
        for _ in range(n):
            idx = u32(data, o)
            o += 4
            name, o = _cstr(data, o)
            cnx, o = _cstr(data, o)
            sbny, o = _cstr(data, o)
            detail_repeat = u32(data, o)
            blend, spec_min, spec_max, smooth_min, smooth_max = struct.unpack_from("<5f", data, o + 4)
            o += 24
            phys, o = _cstr(data, o)
            ecos.append({"index": idx, "name": name, "colour_nx_map": cnx, "spec_blend_ny_map": sbny, "detail_repeat": detail_repeat,
                         "blend_strength": round(blend, 4), "spec_min": round(spec_min, 4), "spec_max": round(spec_max, 4),
                         "physics_material": phys})
            # layer block: u32 count of layers, each: f32 density, f32 min scale, f32 max scale, f32 slope peak, f32 slope extent,
            # f32 min elevation, f32 max elevation, u8 min alpha, cstring flora, u32 count of tint entries x (4 bytes rgba + u32)
            lc = u32(data, o)
            o += 4
            layers = []
            for _ in range(lc):
                dens, smin, smax, speak, sext, emin, emax = struct.unpack_from("<7f", data, o)
                o += 28
                min_alpha = data[o]
                o += 1
                flora, o = _cstr(data, o)
                tc = u32(data, o)
                o += 4
                tints = [(data[o + 8 * i:o + 8 * i + 4].hex(), u32(data, o + 8 * i + 4)) for i in range(tc)]
                o += 8 * tc
                layers.append({"flora": flora, "density": round(dens, 4), "scale": [round(smin, 3), round(smax, 3)],
                               "slope": [round(speak, 3), round(sext, 3)], "elevation": [round(emin, 2), round(emax, 2)],
                               "min_alpha": min_alpha, "tints": tints})
            ecos[-1]["flora_layers"] = layers
        r["ecos"] = ecos
        if o != r["offsets"]["floras"]:
            r["ecos_parse_note"] = f"eco section ended at {o}, floras start at {r['offsets']['floras']}"
    except Exception as ex:  # noqa: BLE001
        r["ecos_error"] = str(ex)
    return r


# ------------------------------------------------------------------ chunks / tiles / lzham
def unwrap_chunk(data):
    """The decompressed contents of a terrain chunk, and what its header claimed.

    Raises ValueError if the stream will not decode. The stream ends with an
    adler32 of its own contents, so a returned payload has already agreed with
    both that checksum and the size in the header.
    """
    from lzham import LzhamDecompressError, decompress_stream
    magic = data[:4].decode("latin-1")
    version, unc, comp = struct.unpack_from("<III", data, 4)
    if 16 + comp != len(data):
        raise ValueError(f"{magic}: payload is {len(data)-16} bytes, header says {comp}")
    try:
        payload = decompress_stream(data[16:])
    except LzhamDecompressError as error:
        raise ValueError(f"{magic}: {error}") from error
    if len(payload) != unc:
        raise ValueError(f"{magic}: decoded {len(payload)} bytes, header says {unc}")
    return magic, version, payload


def decode_chunk(data):
    magic = data[:4].decode("latin-1")
    version, unc, comp = struct.unpack_from("<III", data, 4)
    row = {"format": magic, "version": version, "uncompressed_size": unc, "compressed_size": comp,
           "payload_offset": 16, "compression": "LZHAM (alpha bitstream, 1 MiB window)"}
    try:
        _, _, payload = unwrap_chunk(data)
    except (ValueError, ImportError) as error:
        row.update(status="header-only", notes=f"LZHAM payload did not decode: {error}")
        return row
    # A decode that gets here matched the stream's own adler32, so the bytes are
    # the game's, not a plausible-looking reconstruction.
    row.update(status="decoded", decompressed_bytes=len(payload),
               ratio=round(len(payload)/max(1, comp), 2), first_bytes=payload[:32].hex(),
               notes="Payload decompressed and checked against the adler32 the stream carries. "
                     "The layout inside a chunk is not parsed here.")
    return row


def decode_lzham(data):
    from lzham import LzhamDecompressError, decompress_stream
    row = {"format": "LZHAM", "first_bytes": data[:16].hex()}
    try:
        payload = decompress_stream(data)
    except (LzhamDecompressError, ImportError) as error:
        row.update(status="header-only", notes=f"Raw LZHAM stream that did not decode: {error}")
        return row
    row.update(status="decoded", decompressed_bytes=len(payload), first_bytes_out=payload[:32].hex(),
               notes="Raw LZHAM stream, decompressed and checked against its own adler32.")
    return row


def decode_cel(data):
    return {"format": "CEL", "status": "header-only", "magic": data[:4].hex(), "header_u32": list(struct.unpack_from("<8I", data, 4)),
            "strings": strings_in(data)}


# ------------------------------------------------------------------ CDTA collision
def decode_cdt(data):
    version = u32(data, 4)
    hdr = list(struct.unpack_from("<8I", data, 0))
    r = {"format": "CDTA", "status": "partial", "version": version, "header_u32": hdr[1:]}
    # float-looking region: scan first 4 KB after the header for plausible vertex triplets
    verts = []
    def plausible(o):
        x, y, z = struct.unpack_from("<3f", data, o)
        return all(abs(v) < 10000 and (v == 0 or abs(v) > 1e-6) for v in (x, y, z))
    o = next((s for s in range(0x20, min(len(data) - 24, 0x60), 4) if plausible(s) and plausible(s + 12)), 0x20)
    r["vertex_data_offset_guess"] = o
    while o + 12 <= min(len(data), o + 12 * 64):
        x, y, z = struct.unpack_from("<3f", data, o)
        if all(abs(v) < 10000 and (v == 0 or abs(v) > 1e-6) for v in (x, y, z)):
            verts.append([round(x, 4), round(y, 4), round(z, 4)])
            o += 12
        else:
            break
    r["leading_float_triplets"] = verts
    r["strings"] = strings_in(data)
    r["notes"] = "Collision mesh format is only partially understood: header + leading float triplets shown."
    return r


# ------------------------------------------------------------------ APX / MRN / SRT / FXD
def decode_apx(data):
    hdr = list(struct.unpack_from("<8I", data, 0))
    strs = strings_in(data, 4, 600)
    return {"format": "APX (NvParameterized)", "status": "partial", "header_u32": hdr, "strings": strs,
            "classes": sorted({s for s in strs if re.match(r"^[A-Z][A-Za-z0-9]+(Param|Asset|Shape|Material)", s)})}


def decode_mrn(data):
    hdr = list(struct.unpack_from("<8I", data, 0))
    strs = strings_in(data, 3, 2000)
    bones = [s for s in strs if re.match(r"^[LR]_|^(root|worldRoot|pelvis|spine|neck|head|hip|knee|ankle|toe|shoulder|elbow|wrist|hand|finger|thumb|jaw|eye)", s, re.I)]
    return {"format": "MRN (morpheme network)", "status": "partial", "header_u32": hdr, "bone_like_names": bones, "strings": strs[:400]}


def decode_srt(data):
    return {"format": "SRT (SpeedTree)", "status": "header-only", "version": data[:16].split(b"\0")[0].decode("latin-1"),
            "strings": strings_in(data, 5, 200)}


FXD_TAGS = {"PATD": "particle emitter", "REED": "emitter renderer / rate curve", "NUTD": "nut / attachment node", "LITD": "light",
            "METD": "mesh emitter", "AUDI": "audio event", "PLAY": "playback control", "VUUB": "vertex / bounds block", "BRTD": "beam / ribbon",
            "RREE": "ribbon renderer", "FLIE": "flipbook", "HIDE": "hide model", "DEEE": "decal", "LOD0": "LOD block"}


def fxd_inflate(data):
    """FXD = 8-byte id, 'FXD ', u32 version, u32 uncompressed, u32 compressed, 'RSRC', u32, zlib stream."""
    if data[8:12] != b"FXD ":
        raise ValueError("no FXD tag")
    version = struct.unpack_from("<I", data, 12)[0]
    ul, cl = struct.unpack_from("<II", data, 16)
    body = zlib.decompress(data[32:32 + cl])
    if len(body) != ul:
        raise ValueError("inflated size mismatch")
    return body, version, struct.unpack_from("<I", data, 28)[0]


def _word_guess(b, o):
    """Render 4 bytes as float when it looks like one, else as int."""
    i = struct.unpack_from("<i", b, o)[0]
    f = struct.unpack_from("<f", b, o)[0]
    if f == f and abs(f) < 1e6 and (abs(f) > 1e-4 or f == 0) and i not in range(-64, 4096):
        return round(f, 5)
    return i


def decode_fxd(data):
    body, version, x = fxd_inflate(data)
    n = len(body)
    comps = []
    counts = {}
    for m in re.finditer(rb"(?<![A-Za-z0-9_])(?:PATD|REED|NUTD|LITD|METD|AUDI|PLAY|VUUB|BRTD|RREE|FLIE|HIDE|DEEE)(?![A-Za-z0-9_])", body):
        tag = m.group(0).decode()
        counts[tag] = counts.get(tag, 0) + 1
        o = m.end()
        vals = [_word_guess(body, o + 4 * i) for i in range(min(12, (n - o) // 4))]
        comps.append({"tag": tag, "meaning": FXD_TAGS.get(tag, "?"), "offset": m.start(), "values_after": vals})
    refs = sorted({s.decode("latin-1") for s in re.findall(rb"[A-Za-z0-9_\-.]+\.(?:dds|dme|dma|bnk|adr|fxd|apx|wav|png|tga)", body, re.I)})
    ptrs = 0
    for o in range(0, n - 8, 8):
        v = struct.unpack_from("<Q", body, o)[0]
        if 0 < v < n and v % 16 == 0:
            ptrs += 1
    head = [round(f, 4) for f in struct.unpack_from("<8f", body, 0)] if n >= 32 else []
    return {"format": "FXD (effect definition)", "status": "partial", "id": data[:8].hex(), "version": f"{version:#x}", "rsrc_flags": f"{x:#x}",
            "compressed_bytes": len(data) - 32, "inflated_bytes": n, "header_values": head, "component_counts": counts, "components": comps,
            "references": refs, "pointer_like_words": ptrs, "exports": ["fxdraw"],
            "notes": "Payload is a zlib-compressed, pointer-relocated C++ object graph ('RSRC'). Header, component tags, leading values and "
                     "referenced textures/models/sound banks are recovered; exact field meanings need the engine's struct layouts. "
                     "Export the inflated payload to inspect it with the hex view of any editor.", "strings": strings_in(body, 5, 200)}
