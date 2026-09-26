#!/usr/bin/env python3
"""
skinmaker.py - Skin Maker backend for the H1Z1 dev hub.

A skin = a NEW item row (ClientItemDefinitions) + its own image set/icons + a material effect definition
(ActorModelMaterialDefinitions.xml, EffectName "Multiscroll") cloned from a template and re-parameterised.
Skins live in projects/skins_project.json; Build regenerates the custom pack from the project every time, so the
game's own packs are never edited in place.
"""
import base64
import collections
import hashlib
import gzip
import json
import os
import re
import shutil
import struct
import threading
import time
import uuid
from pathlib import Path

import pack2tool as p
from asset_studio.packs import basename
from png_helper import png as encode_png

ICON_TINT_DEFAULT = {"color": "#ffc828", "strength": 1.0, "brightness": 1.25, "lift": 0.08}
# Item rarity -> ClientItemDefinitions.RARITY. The same ids in the KotK depot's itemrarity.txt and
# Steam's ItemRarity.txt: 5 Green "Common", 6 Blue "Uncommon", 7 Purple "Rare", 8 Yellow/Gold
# "VeryRare" (the UI's UI.ItemRarity.UltraRare). The gear menu colours an item by it.
RARITIES = {"common": 5, "uncommon": 6, "rare": 7, "ultra": 8}
# A skin's own images besides its textures: the inventory icon, the kill-feed icon (a HUD image
# set, HUD_IMAGE_SET_ID) and the picture for where it came from (a crate or an event).
IMAGE_FIELDS = ("icon_pixels", "killfeed_pixels", "source_pixels")
CUSTOM_PACK = "zz_custom_skins_x64_0.pack2"
# The texture-alias semantic the client reads a paint mask from.
PAINT_MASK_SEMANTIC = "739857270"
PAINT_MASK_ALIAS = ('<Alias aliasName="default0" textureName="{name}" modelType="0" materialIndex="0" '
                    'semanticHash="' + PAINT_MASK_SEMANTIC + '" defaultTextureAlias="1" occlusionSlotBitmask="0" />')
DDS_THUMB = None  # set by the hub server: picks a small mip so previews decode fast


# ------------------------------------------------------------------ pixel helpers (pure python)
def c565(v):
    return (((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31)


def decode_dds(d):
    """DXT1 / DXT3 / DXT5 / uncompressed 32-bit -> (w, h, rgba bytearray). First mip only."""
    h, w = struct.unpack_from("<II", d, 12)
    pf_flags = struct.unpack_from("<I", d, 80)[0]
    fourcc = d[84:88]
    out = bytearray(w * h * 4)
    if pf_flags & 0x4 and fourcc in (b"DXT1", b"DXT3", b"DXT5"):
        bs = 8 if fourcc == b"DXT1" else 16
        pos = 128
        for by in range((h + 3) // 4):
            for bx in range((w + 3) // 4):
                blk = d[pos:pos + bs]
                pos += bs
                alpha = [255] * 16
                cb = blk
                if fourcc == b"DXT5":
                    a0, a1 = blk[0], blk[1]
                    tab = [a0, a1] + ([((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)] if a0 > a1
                                      else [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255])
                    bits = int.from_bytes(blk[2:8], "little")
                    alpha = [tab[(bits >> (3 * i)) & 7] for i in range(16)]
                    cb = blk[8:]
                elif fourcc == b"DXT3":
                    alpha = [((blk[i >> 1] >> ((i & 1) * 4)) & 15) * 17 for i in range(16)]
                    cb = blk[8:]
                c0, c1 = struct.unpack("<HH", cb[:4])
                a, b = c565(c0), c565(c1)
                four = c0 > c1 or bs == 16
                cs = [a, b, tuple((2 * x + y) // 3 for x, y in zip(a, b)), tuple((x + 2 * y) // 3 for x, y in zip(a, b))] if four \
                    else [a, b, tuple((x + y) // 2 for x, y in zip(a, b)), (0, 0, 0)]
                idx = int.from_bytes(cb[4:8], "little")
                for i in range(16):
                    px, py = bx * 4 + i % 4, by * 4 + i // 4
                    if px >= w or py >= h:
                        continue
                    ci = (idx >> (2 * i)) & 3
                    r, g, bl = cs[ci]
                    o = (py * w + px) * 4
                    out[o:o + 4] = bytes((r, g, bl, 0 if (not four and ci == 3) else alpha[i]))
    elif not (pf_flags & 0x4) and struct.unpack_from("<I", d, 88)[0] == 32:
        body = d[128:128 + w * h * 4]
        for i in range(0, len(body), 4):
            out[i:i + 4] = bytes((body[i + 2], body[i + 1], body[i], body[i + 3]))
    else:
        raise ValueError("unsupported DDS format " + fourcc.decode("latin-1", "replace"))
    return w, h, out


def _to565(r, g, b):
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def encode_raw(w, h, rgba):
    """RGBA -> uncompressed 32-bit DDS, byte for byte.

    The part-index map stores a part NUMBER per texel, so it cannot be block
    compressed: DXT5 keeps colour as 5-bit red endpoints interpolated across a
    4x4 block, which is 32 distinct values for what may be 200 parts, and it
    invents intermediate values at every boundary - each of which is a different
    part. One megabyte of exact bytes is the cheaper answer.
    """
    header = bytearray(128)
    header[0:4] = b'DDS '
    struct.pack_into('<I', header, 4, 124)
    struct.pack_into('<I', header, 8, 0x1 | 0x2 | 0x4 | 0x8 | 0x1000)   # caps|height|width|pitch|pixelformat
    struct.pack_into('<I', header, 12, h)
    struct.pack_into('<I', header, 16, w)
    struct.pack_into('<I', header, 20, w * 4)
    struct.pack_into('<I', header, 28, 1)                               # one mip: never filter an index
    struct.pack_into('<I', header, 76, 32)                              # pixel format size
    struct.pack_into('<I', header, 80, 0x1 | 0x40)                      # alpha | rgb
    struct.pack_into('<I', header, 88, 32)                              # bits per pixel
    struct.pack_into('<I', header, 92, 0x00FF0000)                      # red
    struct.pack_into('<I', header, 96, 0x0000FF00)                      # green
    struct.pack_into('<I', header, 100, 0x000000FF)                     # blue
    struct.pack_into('<I', header, 104, 0xFF000000)                     # alpha
    struct.pack_into('<I', header, 108, 0x1000)                         # DDSCAPS_TEXTURE
    body = bytearray(w * h * 4)
    for at in range(0, len(body), 4):                                   # RGBA -> BGRA
        body[at] = rgba[at+2]
        body[at+1] = rgba[at+1]
        body[at+2] = rgba[at]
        body[at+3] = rgba[at+3]
    return bytes(header) + bytes(body)


def encode_dxt5(w, h, rgba, mips=False):
    """RGBA -> DXT5 DDS. Delegates to dds_encode: the same bytes, cached and parallel."""
    import dds_encode
    return dds_encode.encode_dxt5(w, h, rgba, mips=mips)


# Bump when the source-package layout changes, so reused packages are re-exported.
SNAPSHOT_VERSION = 1


def _encode_dxt5_reference(w, h, rgba, mips=False):
    """The original pure-Python encoder, kept as the reference dds_encode is tested against.
    RGBA -> DXT5 DDS (bounding-box endpoints). mips=True adds a full mip chain (box filter)."""
    levels = []
    cw, ch, cur = w, h, rgba
    while True:
        levels.append((cw, ch, cur))
        if not mips or (cw == 1 and ch == 1):
            break
        nw, nh = max(1, cw // 2), max(1, ch // 2)
        nxt = bytearray(nw * nh * 4)
        for y in range(nh):
            for x in range(nw):
                acc = [0, 0, 0, 0]
                for dy in (0, 1):
                    for dx in (0, 1):
                        sx, sy = min(cw - 1, x * 2 + dx), min(ch - 1, y * 2 + dy)
                        o = (sy * cw + sx) * 4
                        for k in range(4):
                            acc[k] += cur[o + k]
                o2 = (y * nw + x) * 4
                nxt[o2:o2 + 4] = bytes(v // 4 for v in acc)
        cw, ch, cur = nw, nh, nxt
    body = bytearray()
    for lw, lh, px in levels:
        for by in range((lh + 3) // 4):
            for bx in range((lw + 3) // 4):
                block = []
                for i in range(16):
                    x, y = min(lw - 1, bx * 4 + i % 4), min(lh - 1, by * 4 + i // 4)
                    o = (y * lw + x) * 4
                    block.append(px[o:o + 4])
                al = [c[3] for c in block]
                a0, a1 = max(al), min(al)
                if a0 == a1:
                    body += bytes((a0, a1)) + b"\0" * 6
                else:
                    tab = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
                    bits = 0
                    for i, a in enumerate(al):
                        best = min(range(8), key=lambda k: abs(tab[k] - a))
                        bits |= best << (3 * i)
                    body += bytes((a0, a1)) + bits.to_bytes(6, "little")
                mn = [min(c[k] for c in block) for k in range(3)]
                mx = [max(c[k] for c in block) for k in range(3)]
                c0, c1 = _to565(*mx), _to565(*mn)
                if c0 < c1:
                    c0, c1 = c1, c0
                if c0 == c1:
                    body += struct.pack("<HHI", c0, c1, 0)
                    continue
                e0, e1 = c565(c0), c565(c1)
                pal = [e0, e1, tuple((2 * x + y) // 3 for x, y in zip(e0, e1)), tuple((x + 2 * y) // 3 for x, y in zip(e0, e1))]
                idx = 0
                for i, c in enumerate(block):
                    best = min(range(4), key=lambda k: (pal[k][0] - c[0]) ** 2 + (pal[k][1] - c[1]) ** 2 + (pal[k][2] - c[2]) ** 2)
                    idx |= best << (2 * i)
                body += struct.pack("<HHI", c0, c1, idx)
    hdr = bytearray(128)
    hdr[0:4] = b"DDS "
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x80000 | (0x20000 if len(levels) > 1 else 0)
    struct.pack_into("<IIIIII", hdr, 4, 124, flags, h, w, max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 16, 0)
    struct.pack_into("<I", hdr, 28, len(levels))
    struct.pack_into("<II", hdr, 76, 32, 0x4)
    hdr[84:88] = b"DXT5"
    struct.pack_into("<I", hdr, 108, 0x1000 | (0x400008 if len(levels) > 1 else 0))
    return bytes(hdr) + bytes(body)


def tint_icon(rgba, tint):
    """Luminance-preserving recolour used for generated icons (same formula as the JS preview)."""
    t = {**ICON_TINT_DEFAULT, **(tint or {})}
    col = t["color"].lstrip("#")
    cr, cg, cb = int(col[0:2], 16), int(col[2:4], 16), int(col[4:6], 16)
    s = max(0.0, min(1.0, float(t["strength"])))
    br, lift = float(t["brightness"]), float(t["lift"])
    out = bytearray(len(rgba))
    for i in range(0, len(rgba), 4):
        r, g, b, a = rgba[i:i + 4]
        lum = min(1.0, (0.299 * r + 0.587 * g + 0.114 * b) / 255 * br + lift)
        out[i] = int(r * (1 - s) + cr * lum * s)
        out[i + 1] = int(g * (1 - s) + cg * lum * s)
        out[i + 2] = int(b * (1 - s) + cb * lum * s)
        out[i + 3] = a
    return out


# ------------------------------------------------------------------ the tool
def is_worn(actor_name):
    """Helmets, clothing, masks, packs and armour: split into parts by surface
    facing rather than cut across their length like a weapon."""
    return bool(re.match(r'(?i)(su[r]?vivor|character|armor)', re.sub(r'.*[\\/]', '', actor_name or '')))


class SkinMaker:
    def __init__(self, state, hub_dir):
        self.state = state
        self.hub = hub_dir
        self.lock = threading.RLock()
        self.project_path = os.path.join(hub_dir, "projects", "skins_project.json")
        self.cache_dir = os.path.join(hub_dir, "cache")
        self.build_dir = os.path.join(hub_dir, "build", "skins")
        self._tables = None
        self._index = None
        self._actors = None
        self.source_studio = None
        self.depots = {}   # 'studio2', 'studio3', … one Asset Studio per .pack build
        # The depot studios are built on demand. A build has to be able to ask for
        # one itself: waiting for the browser to open that tab first made building
        # a depot-sourced draft fail with a message telling you to pass flags that
        # were already on the command line.
        self.open_depot = None   # set by the bridge to its depot_studio
        self.depot_bases = ()    # every depot base it knows how to open
        self._masks = {}   # derived paint masks, keyed by (source, actor)
        self._mask_dds = {}   # the same masks as encoded DDS, keyed by filename
        self._region_masks = {}   # one image per region past the third, keyed by filename
        self.mask_note = None
        for d in (os.path.dirname(self.project_path), self.texture_store, self.cache_dir, self.build_dir):
            os.makedirs(d, exist_ok=True)
        # Encoded textures are kept under a hash of their pixels: an unchanged
        # texture is never encoded twice (see dds_encode).
        import dds_encode
        dds_encode.CACHE_DIR = os.path.join(self.cache_dir, 'dds')

    # -------------------------------------------------------------- game data access
    def assets_dir(self):
        for a in self.state.archives:
            if a.name.lower() == "data_x64_0.pack2" and not getattr(a, "closed", False):
                return os.path.dirname(a.path)
        raise RuntimeError("data_x64_0.pack2 is not registered; open the game's Resources\\Assets folder first")

    def name_index(self):
        """lower asset name -> pack path, for every pack in the Assets folder (cached on disk)."""
        with self.lock:
            if self.source_studio is not None:
                return {n.lower(): self.source_studio.packs.find(n).pack.name
                        for n in self.source_studio.asset_catalog.known_names.values()}
            if self._index is not None:
                return self._index
            adir = self.assets_dir()
            cache = os.path.join(self.cache_dir, "name_index.json")
            packs = sorted(f for f in os.listdir(adir) if f.lower().endswith(".pack2") and f != CUSTOM_PACK)
            stamp = {f: os.path.getmtime(os.path.join(adir, f)) for f in packs}
            if os.path.exists(cache):
                c = json.load(open(cache))
                if c.get("stamp") == stamp:
                    self._index = c["index"]
                    return self._index
            index = {}
            for f in packs:
                path = os.path.join(adir, f)
                info = p.read_archive(path)
                with open(path, "rb") as fh:
                    for n in p.load_names(fh, info["entries"]):
                        index.setdefault(n.lower(), f)
            json.dump({"stamp": stamp, "index": index}, open(cache, "w"))
            self._index = index
            return index

    def read_named(self, name):
        if self.source_studio is not None:
            return self.source_studio.packs.read(name)
        pack = self.name_index().get(name.lower())
        if not pack:
            raise KeyError(f"asset not found in any pack: {name}")
        path = os.path.join(self.assets_dir(), pack)
        info = p.read_archive(path)
        h = p.name_hash(name)
        with open(path, "rb") as f:
            for e in info["entries"]:
                if e["hash"] == h:
                    return p.read_asset(f, e)
        raise KeyError(name)

    # ---------------------------------------------------------- console depot (AS2)
    def studio_for_source(self, source):
        """The studio a model comes from. 'client' is the installed build."""
        if source in (None, '', 'client'):
            if self.source_studio is None:
                raise ValueError('The installed client is not indexed yet')
            return self.source_studio
        return self.depot_for(source)

    def depot_for(self, source):
        """The studio a draft's model comes from.

        Drafts written before there was more than one depot say 'pack'; they can
        only have meant the single depot that existed then, so they resolve to
        whichever one is configured.
        """
        wanted = [b for b in self.depot_bases if b.strip('/') == source.strip('/')] or list(self.depot_bases)
        if source not in self.depots and self.open_depot is not None:
            for base in wanted:
                try:
                    self.open_depot(base)
                except (ValueError, OSError):
                    continue
                if source in self.depots or source == 'pack':
                    break
        if source in self.depots:
            return self.depots[source]
        if source == 'pack' and self.depots:
            return next(iter(self.depots.values()))
        raise ValueError(f'No asset studio is configured for {source!r}. Start the hub with --ps3-assets '
                         f'or --js-assets pointing at that build\'s Resources/Assets.')

    def depot_closure(self, actor_name, source='pack'):
        """Every file the installed client would need in order to load a depot actor.

        The actor itself, each LOD mesh and its palette, everything the ADR names,
        and the textures each mesh's own material block references.
        """
        studio = self.depot_for(source)
        from asset_studio.dme import Model
        from asset_studio.packs import basename as leaf
        actor = studio.actor(actor_name)
        names = {actor['name'], *actor['dependencies']}
        for lod in actor['lods']:
            names.add(lod['name'])
            if lod.get('palette'):
                names.add(lod['palette'])
            try:
                names |= {leaf(t) for t in Model(studio.packs.read(lod['name']), studio.layouts).textures}
            except (ValueError, OSError, KeyError):
                continue  # a LOD this reader cannot parse still ships its own bytes
        return {n for n in names if n and studio.packs.find(n)}

    def paint_mask_for(self, actor_name, source='pack', size=512, regions=3):
        """A paint mask for a model that has no usable one.

        Two cases, and the second is easy to miss. The older builds ship almost no
        ``_PM.dds`` at all. The installed client ships 25 of them, but most of its
        weapons declare the flat ``white.dds`` placeholder instead - the pump
        shotgun does - and a flat mask means all three regions cover the whole
        model, so there is nothing to paint separately.

        An exact mask is preferred when one exists: if the same geometry is in the
        installed client and that copy has a hand-authored mask, it lands on the
        right parts and nothing is inferred. Otherwise the regions are derived
        from the model's own UV charts.
        """
        from asset_studio import paintmask
        regions = max(2, min(paintmask.MAX_REGIONS, int(regions or 3)))
        key = (source, actor_name.lower(), regions)
        with self.lock:
            if key in self._masks:
                return self._masks[key]
        studio = self.studio_for_source(source)
        _, _, model, _ = studio.model(actor_name)
        borrowed_from, borrowed_name = None, None
        if self.source_studio is not None and studio is not self.source_studio:
            from asset_studio import transfer as T
            wanted = T.name_tokens(actor_name)
            scored = []
            for row in self.source_studio.catalog:
                name = row.get('name', '')
                if not row.get('available') or not name.lower().endswith('.adr'):
                    continue
                shared = wanted & T.name_tokens(name)
                if shared:
                    scored.append((len(shared), name))
            # Fingerprinting every installed actor would be far too slow; the same
            # mesh in two builds keeps a recognisable name, so look at those first.
            scored.sort(key=lambda row: -row[0])
            borrowed_from, borrowed_name = paintmask.matching_client_mask(
                model, self.source_studio, [name for _, name in scored[:8]])
        if borrowed_name:
            width, height, rgba = decode_dds(self.source_studio.packs.read(borrowed_name))
            separate, index_map = [], None
            report = {'origin': 'installed client', 'mask': borrowed_name, 'actor': borrowed_from,
                      'note': 'Same geometry as an installed model, so its hand-authored mask was used as is.'}
        else:
            rgba, detail, separate, index_map = paintmask.render(model, size, regions,
                                                                 organic=is_worn(actor_name))
            width = height = size
            report = {'origin': 'derived', **detail,
                      'note': 'No usable paint mask ships for this model, so its parts were derived from ' +
                              detail['derivedFrom'] + '. Repaint any of them in Skin Maker if the split is not '
                              'where you want it.'}
        stem = re.sub(r'[^A-Za-z0-9]+', '', re.sub(r'\.adr$', '', basename(actor_name), flags=re.I))[:36]
        digest = hashlib.sha256(f'{source}|{actor_name}|{report["origin"]}|{width}|{regions}'.encode()).hexdigest()[:6]
        name = f'Xpm_{stem}_{digest}.dds'
        result = {'name': name, 'w': width, 'h': height, 'rgba': bytes(rgba), 'report': report}
        # Past three, a region cannot be a channel of the shared mask, so it gets an
        # image of its own for its region effect's maskTexture to sample.
        parts = []
        for index, own in enumerate(separate or []):
            letter = paintmask.REGIONS[index]
            part = {'region': letter, 'name': self.region_mask_name(name, letter),
                    'w': width, 'h': height, 'rgba': bytes(own)}
            parts.append(part)
            with self.lock:
                self._region_masks[part['name']] = part
        result['parts'] = parts
        report['regionMasks'] = [part['name'] for part in parts]
        if index_map is not None:
            index_name = name.replace('.dds', '_idx.dds')
            with self.lock:
                self._region_masks[index_name] = {'name': index_name, 'w': width, 'h': height,
                                                  'rgba': bytes(index_map)}
            result['index'] = index_name
            report['indexMap'] = index_name
        with self.lock:
            self._masks[key] = result
        return result

    def region_mask_name(self, base, letter):
        return base.replace('.dds', '') + '_' + letter + '.dds'

    def mask_dds(self, name):
        """A derived mask as DDS, for the preview and the pack alike."""
        with self.lock:
            if name in self._mask_dds:
                return self._mask_dds[name]
            mask = (self._region_masks.get(name)
                    or next((m for m in self._masks.values() if m['name'] == name), None))
        if mask is None:
            raise KeyError(name)
        # An index map is part numbers, not colour: store it exactly and unfiltered.
        if name.lower().endswith('_idx.dds'):
            encoded = encode_raw(mask['w'], mask['h'], bytearray(mask['rgba']))
        else:
            encoded = encode_dxt5(mask['w'], mask['h'], bytearray(mask['rgba']), mips=True)
        with self.lock:
            self._mask_dds[name] = encoded
        return encoded

    @staticmethod
    def with_paint_mask(adr_bytes, mask_name, force=False):
        """Point an ADR's paint-mask alias at `mask_name`.

        Most client weapons DO declare the paint-mask semantic - they just point
        it at the flat ``white.dds``. Treating "the semantic is present" as "this
        model already has a mask" silently leaves the blank one in place, which is
        the whole reason those models had nothing to paint. A neutral alias is
        rewritten; a real one is left alone; a missing one is inserted.
        """
        from asset_studio.paintmask import NEUTRAL_MASKS
        text = adr_bytes.decode('utf-8', 'replace')
        alias = PAINT_MASK_ALIAS.format(name=mask_name)
        existing = re.search(r'<Alias\b[^>]*semanticHash="' + PAINT_MASK_SEMANTIC + r'"[^>]*/>', text)
        if existing is None:
            existing = re.search(r'<Alias\b(?=[^>]*semanticHash="' + PAINT_MASK_SEMANTIC + r'")[^>]*/>', text)
        if existing:
            current = re.search(r'textureName="([^"]*)"', existing.group(0))
            if not force and current and current.group(1).lower() not in NEUTRAL_MASKS:
                return adr_bytes, False          # a real mask already; do not touch it
            return (text[:existing.start()] + alias + text[existing.end():]).encode('utf-8'), True
        if '<TextureAliases>' in text:
            return text.replace('<TextureAliases>', '<TextureAliases>\n        ' + alias, 1).encode('utf-8'), True
        if '<TextureAliases />' in text:
            return text.replace('<TextureAliases />',
                                '<TextureAliases>\n        ' + alias + '\n    </TextureAliases>', 1).encode('utf-8'), True
        return adr_bytes, False

    def needs_derived_mask(self, actor_name, source='client', regions=3):
        """True when this actor has no usable paint mask of its own, or more parts
        are asked for than a shipped three-channel mask can hold."""
        from asset_studio import paintmask
        if int(regions or 3) > 3:
            return True
        studio = self.studio_for_source(source)
        declared = paintmask.declared_mask(studio, actor_name)
        return declared is None

    def client_mask_assets(self, actor_name, regions=3):
        """The derived mask and a repointed ADR, for an installed-client model.

        Most of the client's weapons declare the flat ``white.dds`` against the
        paint-mask semantic, so their three regions each cover the whole model and
        nothing can be painted separately. Giving the model a real mask needs the
        actor repointed at it, which means the overlay carries that ADR.

        That is a smaller change than it sounds: a paint mask alters nothing on
        its own, because nothing samples it unless a material effect does, and
        every point of the model lands inside a UV chart, so an effect selecting
        all three channels still covers the whole model exactly as before.
        """
        mask = self.paint_mask_for(actor_name, 'client', regions=regions)
        files = {mask['name']: self.mask_dds(mask['name'])}
        for part in mask.get('parts') or []:
            files[part['name']] = self.mask_dds(part['name'])
        actor_file = basename(actor_name)
        adr, changed = self.with_paint_mask(self.source_studio.packs.read(actor_file), mask['name'],
                                            force=int(regions or 3) > 3)
        if changed:
            files[actor_file] = adr
        return files, dict(mask['report'], texture=mask['name'], aliasAdded=changed,
                           actorOverridden=actor_file if changed else None)

    def depot_assets(self, actor_name, source='pack', native=False, regions=3, color_texture=None, identity=None, compiled=False):
        """Import private copies, preserving same-name assets from both builds."""
        from native_import import prepare, require_ready
        studio = self.studio_for_source(source)
        add, report = prepare(studio, self.source_studio, actor_name, source)
        require_ready(report)
        if color_texture or compiled:
            from native_import import bind_color_texture
            add, report = bind_color_texture(add, report, color_texture, identity)
        self.depot_note = report
        self.mask_note = None
        if compiled and self.needs_derived_mask(actor_name, source, regions):
            # The effect's own mask now holds all selected parts. A three-channel
            # parent mask must not clip parts 4..4096 back out of it.
            neutral = 'Finish_WhiteMask.dds'
            add[neutral] = encode_raw(4,4,bytearray([255]*64))
            for output in report['actors'].values():
                add[output], changed = self.with_paint_mask(add[output], neutral, force=True)
                if not changed:raise ValueError('Cannot bind animation coverage to '+output)
            for record in report['files']:
                raw=add[record['output']]
                record.update(bytes=len(raw),outputSha256=hashlib.sha256(raw).hexdigest(),
                              preservedBytes=record['sourceSha256']==hashlib.sha256(raw).hexdigest())
        elif not compiled and not native and self.needs_derived_mask(actor_name, source, regions):
            mask = self.paint_mask_for(actor_name, source, regions=regions)
            add[mask['name']] = self.mask_dds(mask['name'])
            for part in mask.get('parts') or []:
                add[part['name']] = self.mask_dds(part['name'])
            actor_file = report['actor']
            add[actor_file], changed = self.with_paint_mask(add[actor_file], mask['name'],
                                                            force=int(regions or 3) > 3)
            self.mask_note = dict(mask['report'], texture=mask['name'], aliasAdded=changed)
        return add, []

    def client_has(self, name):
        try:
            if self.source_studio is not None:
                return self.source_studio.packs.find(name) is not None
            return name.lower() in self.name_index()
        except (KeyError, ValueError, OSError):
            return False

    def tables(self):
        with self.lock:
            if self._tables:
                return self._tables
            t = {}
            for n in ("ClientItemDefinitions.txt", "Images.txt", "ImageSets.txt", "ImageSetMappings.txt", "ActorModelMaterialDefinitions.xml", "Models.txt"):
                t[n] = self.read_named(n).decode("utf-8", "replace")
            lines = t["ClientItemDefinitions.txt"].replace("\r", "").split("\n")
            t["icols"] = [c.lstrip("*") for c in lines[0][1:].split("^")]
            t["items"] = {l.split("^")[0]: l for l in lines[1:] if l and not l.startswith("#")}
            t["images"] = {l.split("^")[0]: l.split("^")[1] for l in t["Images.txt"].replace("\r", "").split("\n")[1:] if "^" in l}
            t["sets"] = {l.split("^")[0]: l.split("^")[1] for l in t["ImageSets.txt"].replace("\r", "").split("\n")[1:] if "^" in l}
            maps = collections.defaultdict(list)
            for l in t["ImageSetMappings.txt"].replace("\r", "").split("\n")[1:]:
                c = l.split("^")
                if len(c) > 2:
                    maps[c[0]].append((c[1], c[2]))
            t["maps"] = maps
            t["nl"] = "\r\n" if "\r\n" in t["ClientItemDefinitions.txt"] else "\n"
            self._tables = t
            return t

    # -------------------------------------------------------------- catalog for the UI
    def weapon_catalog(self):
        from weapon_catalog import WeaponCatalog
        if getattr(self, '_weapon_catalog', None) is None:
            self._weapon_catalog = WeaponCatalog(self.source_studio)
        return self._weapon_catalog

    def weapons(self):
        t = self.tables()
        idx = self.name_index()
        # A vehicle skin is a catalogue skin with an item id too, but it is not
        # something a weapon or clothing skin can be based on: it has no model,
        # no item class and no equip slot. It belongs in the library, not here.
        appearance_items = {r.get('itemId') for r in self.source_studio.catalog
                            if not r.get('legacyNotes') and not r.get('vehicle')} if self.source_studio else set()
        source_icons = self.source_icons()
        catalog = self.weapon_catalog() if self.source_studio else None
        families = {item: f for f in catalog.families for item in f['itemIds']} if catalog else {}
        prototypes = {f['id'] for f in catalog.families} if catalog else set()
        out, seen = [], set()
        for iid, line in t["items"].items():
            r = dict(zip(t["icols"], line.split("^")))
            if r["CODE_FACTORY_NAME"] != "Weapon" and not r.get("MODEL_NAME", "").lower().endswith(".adr") and iid not in appearance_items:
                continue
            icon = next((t["images"].get(img, "") for _, img in t["maps"].get(r["IMAGE_SET_ID"], [])
                         if t["images"].get(img, "").lower().endswith(".dds") and t["images"].get(img, "").lower() in idx), "")
            icon = source_icons.get(iid, icon)
            if not icon:
                continue
            label = t["sets"].get(r["IMAGE_SET_ID"], "") or icon
            key = iid  # Different items can legitimately share the same icon.
            if key in seen:
                continue
            seen.add(key)
            fam = re.sub(r"(?i)^icon_(weapons?_)?|_\d+\.dds$|\.dds$", "", icon)
            family = families.get(iid)
            if family:
                fam = family['label']
                label = (catalog.labels.get(r['NAME_ID']) or label).strip()
            out.append({"item_id": iid, "label": label, "icon": icon, "family": fam, "item_class": r["ITEM_CLASS"],
                        "model_name": r["MODEL_NAME"], "is_skin": iid not in prototypes and iid in appearance_items})
        out.sort(key=lambda w: (w["family"].lower(), int(w["item_id"])))
        return out

    def source_icons(self):
        icons = {}
        if self.source_studio:
            for row in self.source_studio.catalog:
                if row.get('itemId') and row.get('icon') and not row.get('legacyNotes') and not row.get('vehicle'):
                    icons.setdefault(row['itemId'], row['icon'])
        return icons

    def effects(self):
        xml = self.tables()["ActorModelMaterialDefinitions.xml"]
        out = []
        for m in re.finditer(r'<EffectDefinition name="([^"]+)" id="(\d+)"([^>]*)>(.*?)</EffectDefinition>', xml, re.S):
            name, eid, attrs, body = m.groups()
            en = re.search(r'EffectName="([^"]+)"', attrs)
            if not name.startswith("Skin_"):
                continue
            params = [{"name": a, "type": b, "value": c} for a, b, c in re.findall(r'<Parameter name="([^"]+)" type="([^"]+)" value="([^"]*)"', body)]
            out.append({"name": name, "id": int(eid), "effect_name": en.group(1) if en else "", "params": params})
        return out

    def textures(self):
        """Pattern textures for the effect editor, spelled the way the game spells them.

        name_index() is keyed by lowercase name because that is what lookups
        need, but handing those keys to the editor made the list disagree with
        the game's own effects: a shipped effect names Material_Sparkles_01.dds
        while the list offered material_sparkles_01.dds, so the same texture
        appeared twice in the dropdown, once in each case. Asset lookup upper-
        cases before hashing so either spelling loads, but only one of them
        looks like the file.
        """
        pat = re.compile(r"^(tile_|material_|white_mask|no_flow|.*_flow|.*noise)", re.I)
        proper = {}
        if self.source_studio is not None:
            for name in self.source_studio.asset_catalog.known_names.values():
                proper.setdefault(name.lower(), name)
        return sorted((proper.get(n, n) for n in self.name_index()
                       if n.endswith(".dds") and pat.search(n)), key=str.lower)

    def texture_png(self, name, max_dim=256):
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name.lower())
        cache = os.path.join(self.cache_dir, f"{safe}.{max_dim}.png")
        if os.path.exists(cache):
            return open(cache, "rb").read()
        raw = self.read_named(name)
        w, h, rgba = decode_dds(DDS_THUMB(raw, max_dim) if DDS_THUMB else raw)
        data = encode_png(w, h, rgba)
        open(cache, "wb").write(data)
        return data

    # -------------------------------------------------------------- 3D preview data
    SEMANTIC = {"-1295769314": "color", "789998085": "normal", "67211600": "spec", "739857270": "paintmask", "1716414136": "detail"}

    def weapon_actors(self):
        # Scanning the 36k-name index per call made repeated guess_actor lookups
        # (Skin Transfer resolves an actor back to its item) quadratic.
        with self.lock:
            if getattr(self, "_actors", None) is None:
                self._actors = sorted(n for n in self.name_index() if n.endswith(".adr") and re.match(r"(?:weapons?_|survivor|suvivor)", n))
            return self._actors

    def guess_actor(self, item_id):
        """Best third-person actor for a base item: explicit MODEL_NAME, else match the icon family against actor names."""
        t = self.tables()
        if self.source_studio is not None:
            catalog = self.weapon_catalog()
            # Weapons and worn items alike: helmets, clothing and packs resolve
            # through their verified appearance records, the same way weapons do.
            if str(item_id) in catalog.items:
                actor = catalog.resolve_item(str(item_id))[0]
                if actor:
                    return actor
                # unresolved by the catalogue: the name match below still applies
        row = dict(zip(t["icols"], t["items"][str(item_id)].split("^")))
        actors = self.weapon_actors()
        if row["MODEL_NAME"]:
            m = row["MODEL_NAME"].lower()
            third = re.sub(r"(_3p)?\.adr$", "_3p.adr", m)
            return third if third in actors else (m if m in actors else None)
        icon = next((t["images"].get(img, "") for _, img in t["maps"].get(row["IMAGE_SET_ID"], [])), "")
        fam = re.sub(r"(?i)^icon_(weapons?_)?|_\d+\.dds$|\.dds$", "", icon).lower()
        alias = {"m16a4": "ar15", "pumpshotgun01": "pumpshotgun01", "m24": "m24", "m40sniper": "m40sniper", "44magnum": "magnum", "pistol_44magnum01": "magnum"}
        fam = alias.get(fam, fam)
        for pat in (rf"^weapons?_{re.escape(fam)}_3p\.adr$", rf"^weapons?_{re.escape(fam)}\.adr$", rf"^weapons?_.*{re.escape(fam)}.*_3p\.adr$"):
            hit = [a for a in actors if re.match(pat, a)]
            if hit:
                return hit[0]
        return None

    def model(self, actor):
        import pack2formats as fmts
        if not fmts.INPUT_LAYOUTS:
            fmts.load_material_xml(self.read_named("materials_3.xml"))
        adr = self.read_named(actor).decode("utf-8", "replace")
        base = re.search(r'<Base fileName="([^"]+)"', adr)
        if not base:
            raise RuntimeError(f"{actor}: no <Base> mesh")
        textures = {}
        for tex, sem in re.findall(r'<Alias aliasName="default0?" textureName="([^"]+)"[^>]*semanticHash="(-?\d+)"', adr):
            key = self.SEMANTIC.get(sem)
            if key and key not in textures and tex.lower() in self.name_index():
                textures[key] = tex
        data = self.read_named(base.group(1))
        m = fmts.parse_dme(data)
        meshes = []
        for mesh in m["meshes"]:
            vc, streams = mesh["vertex_count"], mesh["streams"]
            lname, entries = fmts._match_layout([s["stride"] for s in streams])
            s0 = streams[0]
            pos = bytearray()
            for v in range(vc):
                pos += data[s0["offset"] + v * s0["stride"]: s0["offset"] + v * s0["stride"] + 12]
            uvs = None
            if entries:
                for si, st in enumerate(streams):
                    uoff, utype = fmts._read_attr(data, 0, st["stride"], entries, "Texcoord", si)
                    if uoff is not None and utype in ("Float2", "Float16_2", "float16_2"):
                        uvs = bytearray()
                        for v in range(vc):
                            o = st["offset"] + v * st["stride"] + uoff
                            if utype == "Float2":
                                uvs += data[o:o + 8]
                            else:
                                a, b = struct.unpack_from("<2H", data, o)
                                uvs += struct.pack("<2f", fmts._half(a), fmts._half(b))
                        break
            isz, ic, io = mesh["index_size"], mesh["index_count"], mesh["index_offset"]
            idx = struct.unpack_from("<%d%s" % (ic, "H" if isz == 2 else "I"), data, io)
            meshes.append({"layout": lname, "vertices": vc, "positions": base64.b64encode(bytes(pos)).decode(),
                           "uvs": base64.b64encode(bytes(uvs)).decode() if uvs else None,
                           "indices": base64.b64encode(struct.pack("<%dI" % ic, *idx)).decode()})
        regions = None
        if textures.get("paintmask"):
            try:
                raw = self.read_named(textures["paintmask"])
                w, h, px = decode_dds(DDS_THUMB(raw, 128) if DDS_THUMB else raw)
                n = max(1, w * h)
                regions = [round(sum(1 for v in px[c::4] if v > 128) / n, 3) for c in range(3)]
            except Exception:  # noqa: BLE001
                regions = None
        return {"actor": actor, "mesh": base.group(1), "bbox": m["bbox"], "meshes": meshes, "textures": textures, "regions": regions}

    def raw_texture(self, name, max_dim=1024):
        raw = self.read_named(name)
        return DDS_THUMB(raw, max_dim) if DDS_THUMB and raw[:4] == b"DDS " else raw

    # -------------------------------------------------------------- project
    #
    # An uploaded texture is pixels, and pixels do not belong in a document that
    # is read, rewritten and copied whole on every save. Embedded as base64 they
    # made the project 1.2 GB - 97% of it pixels - which took half a minute to
    # open, needed a browser to hold a string larger than one can, and wrote
    # another 650 MB copy into the history on every save until the disk filled.
    #
    # Each texture is now a file of its own named by the hash of its pixels, and
    # the project keeps the name, size and that hash. Identical pixels are one
    # file however many skins use them, which matters here because skins are
    # copied and edited. The project itself becomes small enough to read in a
    # blink, and its history copies with it.
    #
    # Pixels are never deleted, even when no skin refers to them any more: a
    # history copy is only worth keeping if the pixels it names are still there.
    PIXEL_FIELDS = ("rgba", "preview")

    @staticmethod
    def blobs(skin):
        """Every large embedded payload in a skin, as (holder, key) pairs.

        Uploaded pixels are the obvious ones, but a painted skin also carries a
        layer document per material - a base image and every layer, mask and
        source, each a data URL - and an imported model carries its OBJ text.
        Those were 158 MB of the project on their own. They are artwork and
        geometry, not description: the same reason keeps all of them out here.
        """
        for texture in skin.get("custom_textures") or []:
            yield texture, "rgba"
            yield texture, "preview"
        for field in IMAGE_FIELDS:
            image = skin.get(field)
            if isinstance(image, dict):
                # An icon, kill-feed icon or source picture: the same shape as a texture.
                yield image, "rgba"
                yield image, "preview"
        for document in (skin.get("layer_documents") or {}).values():
            if not isinstance(document, dict):
                continue
            yield document, "base"
            for layer in document.get("layers") or []:
                if isinstance(layer, dict):
                    for key in ("image", "mask", "source"):
                        yield layer, key
        for edit in (skin.get("model_edits") or {}).values():
            if isinstance(edit, dict):
                yield edit, "obj"

    @property
    def texture_store(self):
        # Derived from the project rather than stored beside it: the two must
        # never disagree about where a skin’s pixels are.
        return Path(self.project_path).parent/"textures"

    def _store_path(self, digest):
        return self.texture_store/digest[:2]/(digest+".bin")

    @staticmethod
    def _as_bytes(field, value):
        return base64.b64decode(value, validate=True) if field == "rgba" else str(value).encode("utf-8")

    @staticmethod
    def _as_field(field, raw):
        # Only rgba is base64 of raw pixels. Every other payload - previews,
        # layer images, masks, an imported OBJ - is already text.
        return base64.b64encode(raw).decode() if field == "rgba" else raw.decode("utf-8")

    def keep_pixels(self, raw):
        """Write bytes to the store under their own hash and return it."""
        digest = hashlib.sha256(raw).hexdigest()
        target = self._store_path(digest)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            pending = target.with_suffix(".tmp")
            pending.write_bytes(raw)
            os.replace(pending, target)
        return digest, len(raw)

    def read_pixels(self, digest):
        try:
            return self._store_path(digest).read_bytes()
        except OSError as error:
            raise ValueError(f"The pixels of one of this skin's textures are missing from the texture store "
                             f"({digest[:12]}). Nothing was changed.") from error

    def store_pixels(self, project):
        """Move every embedded payload out of a project and into the store."""
        moved = 0
        for skin in project.get("skins") or []:
            for holder, field in self.blobs(skin):
                value = holder.get(field)
                if not value:
                    continue
                digest, size = self.keep_pixels(self._as_bytes(field, value))
                holder[field+"_id"] = digest
                holder[field+"_bytes"] = size
                del holder[field]
                moved += 1
        return moved

    def icon_preview(self, skin):
        """Put back only the icon image, which the skin list draws a thumbnail from."""
        icon = skin.get("icon_pixels")
        if isinstance(icon, dict) and icon.get("preview_id") and not icon.get("preview"):
            try:
                icon["preview"] = self._as_field("preview", self.read_pixels(icon["preview_id"]))
            except ValueError:
                pass      # a thumbnail is not worth failing the whole list for
        return skin

    def hydrate(self, skin):
        """Put a skin's payloads back, so every reader downstream sees what it always did."""
        for holder, field in self.blobs(skin):
            digest = holder.get(field+"_id")
            if digest and not holder.get(field):
                holder[field] = self._as_field(field, self.read_pixels(digest))
        return skin

    def hydrated(self, project):
        for skin in project.get("skins") or []:
            self.hydrate(skin)
        return project

    def load_project(self, pixels=False):
        """The project as stored: texture pixels are in the store, not in here.

        `pixels=True` puts them back for callers that need the artwork itself -
        a build, an export - rather than the shape of the project.
        """
        if os.path.exists(self.project_path):
            project = json.loads(Path(self.project_path).read_text(encoding="utf-8"))
        else:
            project = {"skins": [], "next_item_id": None, "next_effect_id": 9001}
        return self.hydrated(project) if pixels else project

    # Twelve copies of a project that embeds its texture pixels is not a fixed
    # cost: at 650 MB a copy it reached 6.3 GB and left the disk too full to
    # write the next save, which is the one thing this history exists to
    # protect. Keep recent copies until they reach a budget instead, and never
    # fewer than three, so the count falls as the project grows.
    PROJECT_BACKUPS = 12
    PROJECT_HISTORY_BYTES = 3*1024**3
    PROJECT_HISTORY_MINIMUM = 3

    def save_project(self, proj):
        """Write the project, keeping the previous copy.

        This file is the only record of every skin: its parameters, part colours,
        uploaded texture pixels and baked colour maps, none of which exist
        anywhere else. It was overwritten in place with nothing kept, so a single
        bad write - a caller handing `build` a filtered list, a crash midway
        through an edit - took skins with it and left nothing to go back to.
        Compressed history retains the complete project without multiplying the
        space occupied by embedded textures on every save.
        """
        # Whatever pixels arrive embedded go to the store first, so that what is
        # written here - and copied into the history - is only ever the document.
        self.store_pixels(proj)
        previous = Path(self.project_path)
        if previous.exists():
            store = previous.parent/"project-history"
            store.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000_000:09d}"
            keep = store/f"{previous.stem}-{stamp}.json.gz"
            if not keep.exists():
                pending = keep.with_suffix('.gz.tmp')
                try:
                    digest = hashlib.sha256()
                    with previous.open('rb') as source, gzip.open(pending, 'wb', compresslevel=1) as target:
                        while block := source.read(1024*1024):
                            target.write(block); digest.update(block)
                    verified = hashlib.sha256()
                    with gzip.open(pending, 'rb') as saved:
                        while block := saved.read(1024*1024): verified.update(block)
                    if verified.digest() != digest.digest(): raise OSError('Recovery copy verification failed')
                    os.replace(pending, keep)
                except OSError:
                    pending.unlink(missing_ok=True)
                    # The atomic save still preserves the existing project on failure.
            old = sorted([*store.glob(f"{previous.stem}-*.json"), *store.glob(f"{previous.stem}-*.json.gz")])
            budget, keeping = self.PROJECT_HISTORY_BYTES, 0
            for copy in reversed(old):        # newest first
                try:
                    budget -= copy.stat().st_size
                except OSError:
                    continue
                keeping += 1
                if budget <= 0 and keeping >= self.PROJECT_HISTORY_MINIMUM:
                    break
            for stale in old[:-max(keeping, self.PROJECT_HISTORY_MINIMUM)] if keeping else []:
                try:
                    stale.unlink()
                except OSError:
                    pass
            for stale in old[:-self.PROJECT_BACKUPS]:
                try:
                    stale.unlink()
                except OSError:
                    pass
        tmp = self.project_path + ".tmp"
        try:
            with open(tmp, 'w', encoding='utf-8', newline='\n') as output:
                json.dump(proj, output, indent=1)
                output.flush()
                os.fsync(output.fileno())
            os.replace(tmp, self.project_path)
        except Exception:
            # A partial temporary file is never the saved project.
            try:
                Path(tmp).unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def upsert_skin(self, skin):
        with self.lock:
            proj = self.load_project()
            if not skin.get("id"):
                skin["id"] = uuid.uuid4().hex[:12]
                skin["created"] = time.strftime("%Y-%m-%d %H:%M")
            skin["updated"] = time.strftime("%Y-%m-%d %H:%M")
            old = next((s for s in proj["skins"] if s["id"] == skin["id"]), None)
            self._restore_pixels(skin, old)
            if old:
                for k in ("item_id", "image_set_id", "image_ids", "effect_id", "region_effect_ids", "native_model_ids",
                          "hud_image_set_id", "hud_image_id", "created"):
                    if k in old:
                        skin.setdefault(k, old[k])
                proj["skins"][proj["skins"].index(old)] = skin
            else:
                proj["skins"].append(skin)
            self.save_project(proj)
            return skin

    @classmethod
    def _restore_pixels(cls, skin, stored):
        """Never let a skin arrive without the pixels it already has on disk.

        The page is sent each skin's textures by name and size only, because the
        whole project is too large for a browser to hold, and fetches the pixels
        when a skin is opened. If a skin that was never opened - or a page that
        went wrong - were saved back as it was listed, the texture entries would
        arrive without their pixels and overwrite the ones on disk. That would be
        silent, total loss of the skin's artwork, so it is closed off here rather
        than trusted to the page: a texture without pixels takes them from the
        stored copy by name, and one that has none anywhere is refused.

        Pixels now live in the texture store, so what a texture must carry is
        either the pixels themselves or the hash naming them. Either is enough.
        """
        skin.pop('_slim', None)
        for field in IMAGE_FIELDS:
            image, was = skin.get(field), (stored or {}).get(field)
            if isinstance(image, dict) and isinstance(was, dict) and not (image.get('rgba') or image.get('rgba_id')):
                # Listed without its pixels and saved back: keep the stored image
                # rather than write an empty one. Clearing it sends null, not this.
                skin[field] = was
        for heavy in ('layer_documents', 'model_edits'):
            incoming = skin.get(heavy)
            if not isinstance(incoming, dict):
                continue
            previous = (stored or {}).get(heavy) or {}
            for key, value in list(incoming.items()):
                # The list is sent these as a marker rather than the megabytes
                # themselves. Saved back as the marker, they would wipe a whole
                # painting; the stored one is what that marker stands for.
                if isinstance(value, dict) and set(value) <= {'stored'}:
                    if key not in previous:
                        raise ValueError(f"The {heavy.replace('_', ' ')} for {key!r} arrived as a placeholder and "
                                         "nothing is stored under that name. Nothing was saved. Reopen the skin "
                                         "and try again.")
                    incoming[key] = previous[key]
        kept = {str(t.get('name', '')).lower(): t for t in (stored or {}).get('custom_textures') or []}
        for texture in skin.get('custom_textures') or []:
            texture.pop('stored', None)
            if texture.get('rgba') or texture.get('rgba_id'):
                continue
            original = kept.get(str(texture.get('name', '')).lower())
            if not original or not (original.get('rgba') or original.get('rgba_id')):
                raise ValueError(f"Texture {texture.get('name')!r} arrived without its pixels and none are stored "
                                 "for it. Nothing was saved. Reopen the skin and try again.")
            for field in ('rgba', 'rgba_id', 'rgba_bytes', 'preview_id', 'preview_bytes', 'w', 'h'):
                if field in original:
                    texture[field] = original[field]
                else:
                    texture.pop(field, None)

    def delete_skin(self, sid):
        with self.lock:
            proj = self.load_project()
            proj["skins"] = [s for s in proj["skins"] if s["id"] != sid]
            self.save_project(proj)

    # -------------------------------------------------------------- build
    # Fields that change on every save or build without changing what a skin looks like.
    SNAPSHOT_VOLATILE = ('updated', 'created', 'finish_binding', 'native_binding', 'paint_mask', 'icon_pixels')
    # What a skin's finish and source package are actually made from. The caches are
    # keyed on these alone: keying on "everything but a few" missed on every build,
    # because saving from the editor rewrites bookkeeping fields that change nothing.
    OUTPUT_FIELDS = ('id', 'name', 'actor', 'actor_source', 'actor_source_root', 'source_catalogue_id', 'base_item',
                     'native_import', 'template_effect', 'params', 'region_colors', 'anim_parts', 'part_count',
                     'layer_documents', 'custom_textures', 'base_color', 'texture_override', 'model_edits',
                     'ignore_template_mask', 'flow_together', 'helmet_finish', 'decal_overlay')

    def output_signature(self, skin, *extra):
        content = {k: skin.get(k) for k in self.OUTPUT_FIELDS}
        # an upload is identified by its pixels, not by the preview the editor adds to it
        content['custom_textures'] = [{k: t.get(k) for k in ('name', 'w', 'h', 'rgba')}
                                      for t in (skin.get('custom_textures') or [])]
        return hashlib.sha1(json.dumps([content, *extra], sort_keys=True, default=str).encode('utf-8')).hexdigest()

    def source_snapshot(self, skin):
        """The skin's source package, re-exported only when the skin or its model changed.

        Every build used to write a brand-new package for every draft - a full copy
        of the model, its textures and a GLB preview - so building 61 drafts meant 61
        exports each time, and the projects folder had grown to 6.6 GB of copies. The
        previous package is reused while the draft's content and the source build
        it reads are unchanged and the folder is still on disk."""
        source = skin.get('actor_source') or 'client'
        try:
            root = str(self.studio_for_source(source).packs.root)
        except Exception:      # noqa: BLE001 - an unavailable source is reported by the export itself
            root = source
        signature = self.output_signature(skin, root, SNAPSHOT_VERSION)
        index_path = Path(self.hub) / 'projects' / 'source-snapshots.json'
        with self.lock:
            try:
                index = json.loads(index_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                index = {}
        previous = index.get(skin['id'])
        if previous and previous.get('signature') == signature and Path(previous['package'].get('folder', '')).is_dir():
            return previous['package']
        package = self.source_exporter(skin)
        with self.lock:
            try:
                index = json.loads(index_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                index = {}
            index[skin['id']] = {'signature': signature, 'package': package}
            index_path.parent.mkdir(parents=True, exist_ok=True)
            index_path.write_text(json.dumps(index, indent=1), encoding='utf-8')
        return package

    # Modules whose code decides what compile_finish produces: a change to any of
    # them makes every cached finish stale.
    FINISH_CODE = ('skin_finish.py', 'skin_layers.py', 'asset_studio/paintmask.py', 'asset_studio/native_textures.py',
                   'asset_studio/appearance.py', 'asset_studio/tint_projection.py', 'weapon_mesh.py', 'dds_encode.py')

    _CODE_DIGESTS = {}

    @classmethod
    def _code_digest(cls, path):
        """sha1 of a source file, remembered while its size and time stay the same."""
        stat = path.stat()
        known = cls._CODE_DIGESTS.get(str(path))
        if known and known[0] == (stat.st_size, stat.st_mtime_ns):
            return known[1]
        digest = hashlib.sha1(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()[:16]
        cls._CODE_DIGESTS[str(path)] = ((stat.st_size, stat.st_mtime_ns), digest)
        return digest

    def cached_finish(self, skin):
        """compile_finish, kept on disk per draft.

        Baking painted parts and texture layers is pure Python and was the bulk of
        a rebuild - 95 s of 130 for 63 drafts - though most drafts had not changed
        since the last build. It depends only on the draft, the build its model
        comes from and the code that compiles it, so that is the key."""
        from skin_finish import compile_finish
        here = Path(__file__).resolve().parent
        # By content, not modification time: a save, a OneDrive sync or a checkout that changes
        # nothing used to throw every cached finish away, and the next build recompiled them all.
        code = '|'.join(f'{name}:{self._code_digest(here / name)}' for name in self.FINISH_CODE if (here / name).exists())
        source = skin.get('actor_source') or 'client'
        try:
            root = str(self.studio_for_source(source).packs.root)
        except Exception:      # noqa: BLE001 - compile_finish reports an unavailable source itself
            root = source
        key = self.output_signature(skin, root, code)
        folder = Path(self.cache_dir) / 'finish' / key
        try:
            meta = json.loads((folder / 'finish.json').read_text(encoding='utf-8'))
            meta['assets'] = {name: (folder / f'{n}.bin').read_bytes() for n, name in enumerate(meta.pop('asset_names'))}
            return meta
        except (OSError, ValueError, KeyError):
            pass
        result = compile_finish(self, skin)
        try:
            tmp = folder.with_name(key + f'.{os.getpid()}.tmp')
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            names = list(result['assets'])
            for n, name in enumerate(names):
                (tmp / f'{n}.bin').write_bytes(result['assets'][name])
            (tmp / 'finish.json').write_text(json.dumps({**{k: v for k, v in result.items() if k != 'assets'},
                                                         'asset_names': names}, default=str), encoding='utf-8')
            shutil.rmtree(folder, ignore_errors=True)
            os.replace(tmp, folder)
        except OSError:
            pass
        return result

    def build(self, install=False, bind_colours=False, progress=None):
        """Build every draft into the overlay pack.

        `bind_colours` puts a draft's baked colour map (a transfer's, say) on a
        private copy of its model even without "texture override": the Z1BR build
        needs every look carried by a model, because there the server only points
        an item at a model and a shader group.
        `progress(fraction, stage)`, when given, hears where the build is (per draft)."""
        report = progress or (lambda fraction, stage: None)
        report(0.01, 'Reading the game tables')
        with self.lock:
            t = self.tables()
            proj = self.load_project(pixels=True)
            if not proj["skins"]:
                raise RuntimeError("the project has no skins yet")
            sources = {}
            for skin in proj['skins']:
                # A depot model needs its depot whatever else the skin is, so this
                # is checked before the asset-only shortcut below.
                if skin.get('actor_source') and skin['actor_source'] != 'client':
                    if not skin.get('actor'):
                        raise ValueError(f"{skin['name']} takes its model from another build but names no actor")
                    self.depot_for(skin['actor_source'])   # raises with the flag to pass
                if skin.get('asset_only') and not skin.get('base_item'):
                    # A transferred finish can target a model that owns no client item
                    # (vehicles, recovered wearables). It builds textures and an effect
                    # definition only; there is nothing to clone an item row from.
                    continue
                if str(skin.get('base_item')) not in t['items']:
                    raise ValueError('Unknown base item: '+str(skin.get('base_item')))
                if hasattr(self, 'source_exporter'):
                    sources[skin['id']] = self.source_snapshot(skin)
            icols, nl = t["icols"], t["nl"]
            used_items = {int(k) for k in t["items"]}
            used_sets = {int(k) for k in t["sets"]}
            used_imgs = {int(k) for k in t["images"]}
            used_eff = {int(x) for x in re.findall(r'<EffectDefinition name="[^"]+" id="(\d+)"', t["ActorModelMaterialDefinitions.xml"])}
            model_lines = t['Models.txt'].splitlines()
            model_columns = [c.lstrip('#*') for c in model_lines[0].split('^')]
            model_rows = [dict(zip(model_columns, line.split('^'))) for line in model_lines[1:] if line and not line.startswith('#')]
            used_models = {int(r['ID']) for r in model_rows}
            stock_model_ids = set(used_models)
            for s in proj["skins"]:  # keep ids already assigned to project skins reserved
                used_items.add(s.get("item_id", -1))
                used_sets.add(s.get("image_set_id", -1))
                used_eff.add(s.get("effect_id", -1))
                used_eff.update(v for v in s.get("region_effect_ids", []) if v is not None)
                used_imgs.update(s.get("image_ids", []))
                used_sets.add(s.get("hud_image_set_id", -1))
                used_imgs.add(s.get("hud_image_id", -1))
                used_models.update(s.get('native_model_ids', {}).values())
            # "Duplicate skin" used to copy its original's kill-feed ids, so both drafts wrote the same
            # HUD image set and one showed the other's kill-feed icon. The first keeps them; any later
            # draft holding the same id gets a fresh one below (alloc skips the reserved originals).
            seen_hud = set()
            for s in proj["skins"]:
                for k in ("hud_image_set_id", "hud_image_id"):
                    if s.get(k) is None:
                        continue
                    if (k, s[k]) in seen_hud:
                        del s[k]
                    else:
                        seen_hud.add((k, s[k]))

            def alloc(used, start):
                n = max(start, max((x for x in used if isinstance(x, int)), default=-1) + 1)
                used.add(n)
                return n

            new_assets, rows_items, rows_sets, rows_imgs, rows_maps, effects, server = {}, [], [], [], [], [], []
            new_model_rows, built_model_ids = [], {}
            for number, s in enumerate(proj["skins"]):
                # drafts are most of the time: models, textures, finishes (0.05 .. 0.9)
                report(0.05 + 0.85 * number / len(proj["skins"]),
                       f'Building {s.get("name") or "a draft"} ({number + 1}/{len(proj["skins"])})')
                asset_only = bool(s.get("asset_only")) and not s.get("base_item")
                base = t["items"].get(str(s["base_item"])) if not asset_only else None
                if not base and not asset_only:
                    raise RuntimeError(f"{s['name']}: base item {s['base_item']} does not exist")
                row = dict(zip(icols, base.split("^"))) if base else {}
                # Resolve the model before writing the item row. Previously the
                # item still named its current-client model after an old model
                # had been imported, so the new assets were never selected.
                native = bool(s.get('native_import'))
                finish = self.cached_finish(s)
                color_override = s.get('base_color') if (s.get('texture_override') or bind_colours) and not native else None
                if color_override and not any(t['name'] == color_override for t in s.get('custom_textures', [])):
                    raise ValueError(f"{s['name']}: the applied colour texture is missing; import it again")
                color_override = finish['colours'] or color_override
                s['finish_binding'] = finish['report']
                depot_files, depot_skipped = {}, []
                if s.get('model_edits') or native or color_override or finish['report'] or s.get('actor_source_root') or s.get('actor_source') not in (None, '', 'client'):
                    if s.get('actor_source_root') and Path(s['actor_source_root']).resolve() != self.studio_for_source(s.get('actor_source') or 'client').packs.root:
                        raise ValueError(f"{s['name']}: its source folder changed. Reconnect the original folder or import a new draft.")
                    depot_files, depot_skipped = self.depot_assets(
                        s.get('source_catalogue_id') or s.get('actor') or self.guess_actor(s['base_item']), s.get('actor_source') or 'client', native=native,
                        regions=s.get('part_count') or 3, color_texture=color_override, identity=s['id'], compiled=bool(finish['report'] or s.get('model_edits')))
                    if s.get('model_edits'):
                        from weapon_mesh import apply_edits
                        apply_edits(self.studio_for_source(s.get('actor_source') or 'client'),depot_files,self.depot_note,s['model_edits'])
                    s['native_binding'] = self.depot_note
                    from asset_studio.catalog import table
                    source_models = {r['MODEL_FILE_NAME'].lower(): r for r in
                                     table(self.studio_for_source(s.get('actor_source') or 'client').packs, 'Models.txt')}
                    saved_ids = s.setdefault('native_model_ids', {})
                    for source_actor, imported_actor in self.depot_note['actors'].items():
                        if imported_actor in built_model_ids:
                            saved_ids[imported_actor] = built_model_ids[imported_actor]
                            continue
                        model_id = saved_ids.get(imported_actor)
                        if model_id is None or model_id in stock_model_ids:
                            model_id = alloc(used_models, 20000)
                        saved_ids[imported_actor] = built_model_ids[imported_actor] = model_id
                        original = source_models.get(source_actor.lower(), {})
                        model_row = {c: original.get(c, '0' if c not in ('', 'DESCRIPTION', 'DESCRIPTOR', 'SERVER_MODEL_NAME_OVERRIDE') else '') for c in model_columns}
                        model_row.update(ID=str(model_id), MODEL_FILE_NAME=imported_actor,
                                         SCALE=original.get('SCALE') or '1', DESCRIPTION=s['name'])
                        new_model_rows.append('^'.join(str(model_row[c]) for c in model_columns))
                    self.depot_note['modelIds'] = {n: built_model_ids[n] for n in self.depot_note['actors'].values()}
                    if self.mask_note:
                        s['paint_mask'] = self.mask_note
                    if row:
                        row['MODEL_NAME'] = self.depot_note['actor']
                from asset_bridge import normalize_effect
                s["params"], effect_notes = normalize_effect(s, self.effects())
                if s.get('flow_together'):
                    effect_notes.append('Animation uses model UVs. The former object-space preview was not exported by the game effect.')
                slug = re.sub(r"[^A-Za-z0-9]+", "", s["name"]) or s["id"]
                s.setdefault("effect_id", alloc(used_eff, 9001))
                files, img_ids = {}, []
                if asset_only:
                    # The target model owns no client item, so no item row, image set or
                    # icon is invented. The effect definition and its textures still build.
                    s.setdefault("item_id", None)
                    s.setdefault("image_set_id", None)
                else:
                    base_set = row["IMAGE_SET_ID"]
                    if s.get('item_id') is None:
                        s['item_id'] = alloc(used_items, 20000)
                    if s.get('image_set_id') is None:
                        s['image_set_id'] = alloc(used_sets, 30000)
                    # icons: one new file per distinct base icon file
                    need = [(ty, img) for ty, img in t["maps"].get(base_set, []) if t["images"].get(img, "").lower().endswith(".dds")]
                    if not need and s.get("icon_pixels"):
                        need = [("4", "__custom_icon__")]
                    while len(s.setdefault("image_ids", [])) < len(need):
                        s["image_ids"].append(alloc(used_imgs, 50000))
                    for (ity, img), new_img in zip(need, s["image_ids"]):
                        fn = s.get('source_icon') or self.source_icons().get(str(s['base_item'])) or ("CustomIcon.dds" if img == "__custom_icon__" else t["images"][img])
                        if fn not in files:
                            newfn = f"Icon_Custom_{slug}_{s['id']}_{len(files)}.dds"
                            if s.get("icon_pixels"):
                                ip = s["icon_pixels"]
                                w, h, rgba = ip["w"], ip["h"], bytearray(base64.b64decode(ip["rgba"]))
                            else:
                                raw_icon = (self.studio_for_source(s['source_icon_source']).packs.read(fn)
                                            if s.get('source_icon') and s.get('source_icon_source') else self.read_named(fn))
                                w, h, rgba = decode_dds(raw_icon)
                                rgba = tint_icon(rgba, s.get("icon_tint"))
                            new_assets[newfn] = encode_dxt5(w, h, rgba)
                            files[fn] = newfn
                        rows_imgs.append(f"{new_img}^{files[fn]}^0^")
                        rows_maps.append(f"{s['image_set_id']}^{ity}^{new_img}^")
                        img_ids.append(new_img)
                    rows_sets.append(f"{s['image_set_id']}^Custom.{slug}^")
                    row.update({"ID": str(s["item_id"]), "IMAGE_SET_ID": str(s["image_set_id"]), "STEAM_ITEM_ID": "", "NO_TRADE": "1"})
                    if s.get("rarity") in RARITIES and "RARITY" in row:
                        row["RARITY"] = str(RARITIES[s["rarity"]])
                    # kill-feed icon: a HUD image set of its own (HUD_IMAGE_SET_ID)
                    kf = s.get("killfeed_pixels")
                    if isinstance(kf, dict) and kf.get("rgba") and "HUD_IMAGE_SET_ID" in row:
                        s["hud_image_set_id"] = s.get("hud_image_set_id") or alloc(used_sets, 30000)
                        s["hud_image_id"] = s.get("hud_image_id") or alloc(used_imgs, 50000)
                        kfn = self.extra_image_name(s, "killfeed")
                        rows_imgs.append(f"{s['hud_image_id']}^{kfn}^0^")
                        rows_maps.extend(f"{s['hud_image_set_id']}^{ity}^{s['hud_image_id']}^" for ity in ("4", "5", "6", "7"))
                        rows_sets.append(f"{s['hud_image_set_id']}^Custom.{slug}.KillFeed^")
                        row["HUD_IMAGE_SET_ID"] = str(s["hud_image_set_id"])
                    # BR1315: retain the installed prototype class; 25036 belongs to another data version.
                    rows_items.append("^".join(row[c] for c in icols))
                # the kill-feed icon and the source picture, as game textures (the KotK build
                # reads them from here too, item or not)
                for field, suffix in (("killfeed_pixels", "killfeed"), ("source_pixels", "source"),
                                      *((("icon_pixels", "icon"),) if asset_only else ())):
                    image = s.get(field)
                    if isinstance(image, dict) and image.get("rgba"):
                        new_assets[self.extra_image_name(s, suffix)] = encode_dxt5(
                            image["w"], image["h"], bytearray(base64.b64decode(image["rgba"])))
                # a model taken from the console depot travels with its own files
                depot_added, depot_skipped = [], []
                actor_name = s.get("actor") or (self.guess_actor(s["base_item"]) if s.get("base_item") else None)
                if depot_files:
                    for name, blob in depot_files.items():
                        new_assets[name] = blob
                        depot_added.append(name)
                elif actor_name and self.source_studio is not None:
                    # An installed-client model with a blank mask gets a real one,
                    # so the regions this skin paints actually exist in game.
                    try:
                        if self.needs_derived_mask(actor_name, 'client', s.get('part_count') or 3):
                            mask_files, note = self.client_mask_assets(actor_name, s.get('part_count') or 3)
                            for name, blob in mask_files.items():
                                new_assets[name] = blob
                                depot_added.append(name)
                            s["paint_mask"] = note
                    except (ValueError, OSError, KeyError) as error:
                        s["paint_mask"] = {'error': str(error)}
                # custom textures uploaded for this skin
                for tex in s.get("custom_textures", []):
                    new_assets[tex["name"]] = encode_dxt5(tex["w"], tex["h"], bytearray(base64.b64decode(tex["rgba"])), mips=True)
                new_assets.update(finish['assets'])
                if s.get('helmet_finish'):
                    from helmet_finish import compile_helmet
                    compile_helmet(s, new_assets, list(self.depot_note['actors'].values()),
                                   self.studio_for_source(s.get('actor_source') or 'client').packs)
                # effect definition; a transferred base-colour skin may have no animated layer at all
                region_effects = []
                if not s.get("template_effect"):
                    if not s.get("base_color") and not native and not finish['colours']:
                        raise RuntimeError(f"{s['name']}: no effect template and no baked colour map")
                    server.append(self._server_row(s, row, [], None, None, sorted(set(files.values())), asset_only, sources,
                                                   depot_added=depot_added, depot_skipped=depot_skipped))
                    continue
                tmpl = next((e for e in self.effects() if e["name"] == s["template_effect"]), None)
                if not tmpl:
                    raise RuntimeError(f"{s['name']}: effect template {s['template_effect']} not found")
                ename = f"Skin_Custom_{slug}_{s['id']}"
                plines = []
                for prm in tmpl["params"]:
                    val = finish['params'].get(prm['name'], s.get("params", {}).get(prm["name"], prm["value"]))
                    from xml.sax.saxutils import escape
                    val = escape(str(val), {chr(34): "&quot;"})
                    plines.append(f'\t\t<Parameter name="{prm["name"]}" type="{prm["type"]}" value="{val}"/>')
                effects.append(f'\t<EffectDefinition name="{ename}" id="{s["effect_id"]}" loadType="0" EffectName="{tmpl["effect_name"]}" fadeInTime="0.000000" '
                               f'fadeOutTime="0.000000" hideBaseModel="0" reverseTransition="0" parityWithParent="0">\n' + "\n".join(plines) + "\n\t</EffectDefinition>")
                # quick region colours: one solid-colour effect per painted paint-mask region
                from asset_studio.paintmask import REGIONS as REGION_LETTERS
                rc = [] if finish['colours'] else (s.get("region_colors") or [])[:len(REGION_LETTERS)]
                # Past the third part there is no channel of the shared mask left to
                # select, so that part's effect samples an image of its own instead.
                region_masks = ((s.get("paint_mask") or {}).get("regionMasks")) or []
                ids = s.setdefault("region_effect_ids", [])
                while len(ids) < len(rc):
                    ids.append(None)
                painted_beyond = [i for i, r in enumerate(rc)
                                  if r and r.get("on") and i >= 3 and i >= len(region_masks)]
                if painted_beyond:
                    # One note, not two hundred. Past a handful of parts the pack would
                    # need a material effect each, which is not something the client has
                    # ever been asked to do; baking the colour map is the way to ship it.
                    effect_notes.append(
                        f'{len(painted_beyond)} painted part(s) past {REGION_LETTERS[len(region_masks) or 3]} '
                        'were left out of the pack: a part past the third needs a mask image and a material '
                        'effect of its own, and this many cannot be stacked. Bake the colour map to ship them.')
                for ci, r in enumerate(rc):
                    if not r or not r.get("on"):
                        continue
                    if ci >= 3 and ci >= len(region_masks):
                        continue
                    if not ids[ci]:
                        ids[ci] = alloc(used_eff, 9001)
                    hx = r["color"].lstrip("#")
                    col = " ".join(f"{int(hx[k:k + 2], 16) / 255:.6f}" for k in (0, 2, 4)) + " 1.000000"
                    if region_masks and ci < len(region_masks):
                        own_mask, sel = region_masks[ci], "1.000000 1.000000 1.000000 0.000000"
                    else:
                        own_mask = "White_Mask.dds"
                        sel = " ".join("1.000000" if k == ci else "0.000000" for k in range(3)) + " 0.000000"
                    over = {"patternTexture": "white.dds", "patternTexture2": "white.dds", "maskTexture": own_mask, "flowTexture": "No_Flow.dds",
                            "tint1": col, "tint2": col, "maskSelector": sel, "uvScroll": "0.000000 0.000000 0.000000 0.000000",
                            "uvTiling": "1.000000 1.000000 1.000000 1.000000", "maskScaleOffset": "0.000000 0.000000 0.000000 0.000000",
                            "brightness1": "1.000000", "brightness2": "1.000000", "bloomReduction": "1.000000", "flowAmount": "0.000000", "textureRoll": "0.000000"}
                    rname = f"{ename}_Region{REGION_LETTERS[ci]}"
                    rl = [f'\t\t<Parameter name="{prm["name"]}" type="{prm["type"]}" value="{over.get(prm["name"], prm["value"])}"/>' for prm in tmpl["params"]]
                    effects.append(f'\t<EffectDefinition name="{rname}" id="{ids[ci]}" loadType="0" EffectName="{tmpl["effect_name"]}" fadeInTime="0.000000" '
                                   f'fadeOutTime="0.000000" hideBaseModel="0" reverseTransition="0" parityWithParent="0">\n' + "\n".join(rl) + "\n\t</EffectDefinition>")
                    region_effects.append({"region": REGION_LETTERS[ci], "color": r["color"],
                                           "material_effect_id": ids[ci], "material_effect_name": rname,
                                           "mask_texture": own_mask})
                server.append(self._server_row(s, row, region_effects, s["effect_id"], ename,
                                               sorted(set(files.values())), asset_only, sources, effect_notes,
                                               depot_added, depot_skipped))
            self.save_project(proj)

            def app(text, new_rows):
                return text.rstrip("\r\n") + nl + nl.join(new_rows) + nl

            # A table that gained no rows is left out of the overlay entirely, so an
            # asset-only transfer does not shadow four untouched game tables with
            # byte-different copies of themselves.
            patched = {name: app(t[name], rows) for name, rows in (
                ("ClientItemDefinitions.txt", rows_items), ("Images.txt", rows_imgs),
                ("ImageSets.txt", rows_sets), ("ImageSetMappings.txt", rows_maps), ('Models.txt', new_model_rows)) if rows}
            if effects:
                patched["ActorModelMaterialDefinitions.xml"] = t["ActorModelMaterialDefinitions.xml"].replace(
                    "</Definitions>", "\n".join(effects) + "\n</Definitions>")
            # Only remove the exact generated build directory inside this hub.
            expected_build = (Path(self.hub) / "build" / "skins").resolve()
            if Path(self.build_dir).resolve() != expected_build or expected_build.parent != (Path(self.hub) / "build").resolve():
                raise ValueError("Invalid skin build directory")
            report(0.92, 'Writing the pack and its files')
            shutil.rmtree(self.build_dir, ignore_errors=True)
            os.makedirs(os.path.join(self.build_dir, "files"), exist_ok=True)
            for n, txt in patched.items():
                (Path(self.build_dir)/"files"/n).write_text(txt, encoding="utf-8", newline="")
            for n, b in new_assets.items():
                (Path(self.build_dir)/"files"/n).write_bytes(b)
            assets = [(p.name_hash(n), b, True, 0x01) for n, b in new_assets.items()]
            assets += [(p.name_hash(n), txt.encode("utf-8"), True, 0x01) for n, txt in patched.items()]
            assets.append((p.NAMELIST_HASH, p.build_namelist(list(new_assets) + list(patched)), True, 0x01))
            pack_path = os.path.join(self.build_dir, CUSTOM_PACK)
            size, count = p.write_archive(pack_path, assets)
            (Path(self.build_dir)/"server_items.json").write_text(json.dumps(server, indent=1), encoding="utf-8")
            contract = {"schema_version": 1, "client": "Z1BR BR1315", "skins": server,
                        "pack_is_runtime_ready": False,
                        "required_runtime_steps": ["prototype/reward/recipe registration", "category group and input links",
                           "for asset_only transfers: bind the material effect to the target actor server-side; there is no item row",
                           "for a transferred base colour: register its appearance parameters, or repoint the actor texture alias at the baked map",
                           "native pattern-tint appearance groups for base colours", "material effect binding for animation",
                           "inventory grants/equip handling", "localized names and item-source lookup"],
                        "note": "Building assets does not perform server registration. The existing local Magnum importer remains a separate step."}
            (Path(self.build_dir)/"build-manifest.json").write_text(json.dumps(contract, indent=2), encoding="utf-8")
            result = {"pack": pack_path, "bytes": size, "assets": count, "skins": server, "build_dir": self.build_dir, "installed": None}
            if install:
                dest = os.path.join(self.assets_dir(), CUSTOM_PACK)
                shutil.copyfile(pack_path, dest)
                result["installed"] = dest
                # The server kicks a client for any pack file it does not know,
                # and an overlay is by definition one of those. Registering it
                # is the difference between the skins loading and the player
                # being thrown out the moment asset validation is on.
                try:
                    import server_allowlist
                    result["allowlist"] = server_allowlist.register(dest)
                except (ValueError, OSError) as refused:
                    result["allowlist"] = {"changed": False, "reason": str(refused)}
            return result

    def _server_row(self, s, row, region_effects, effect_id, effect_name, icon_files, asset_only, sources,
                    effect_notes=(), depot_added=(), depot_skipped=()):
        """One entry of the runtime hand-off contract for a built skin."""
        appearance = {"method": "native-pattern-tint", "requires_server_mapping": True}
        if s.get('native_import'):
            appearance = {'method': 'original-model-materials', 'requires_server_mapping': True,
                          'groups': (s.get('native_binding') or {}).get('appearances', []),
                          'note': 'Original material parameters and aliases are preserved. Named cosmetics include source shader groups for runtime registration; no effect or paint mask was generated.'}
        transfer = s.get("transfer") or {}
        if (s.get('native_binding') or {}).get('appearances'):
            appearance['groups'] = s['native_binding']['appearances']
        if s.get("base_color"):
            # A transferred base colour is a real texture in the pack, but the model
            # only picks it up once the appearance group is registered server-side or
            # the actor's own texture alias is repointed at it.
            appearance.update(baked_color_texture=s["base_color"],
                              parameters=transfer.get("appearanceParameters"),
                              source_cosmetic=transfer.get("baseAppearance"),
                              requires_actor_binding=True)
            binding = (s.get('native_binding') or {}).get('colorTextureOverride')
            if binding:
                appearance.update(method='custom-color-texture', requires_actor_binding=False,
                                  texture_binding=binding,
                                  note='Colour map is bound in private model materials. Item/effect registration is still required.')
        if s.get("paint_mask"):
            appearance["paint_mask"] = s["paint_mask"]
        if s.get('finish_binding'):
            appearance['editorFinish'] = s['finish_binding']
            if s['finish_binding'].get('paintTextures'):
                appearance.update(method='baked-part-paint', requires_actor_binding=False,
                                  note='All painted parts are baked into private colour maps. Animation uses one mask for every selected part.')
        if s.get("actor_source") not in (None, "", "client"):
            appearance["model_source"] = {
                "studio": s.get("actor_source"), "actor": s.get("actor"),
                "paint_mask": s.get("paint_mask"),
                "files_added_to_overlay": sorted(depot_added),
                "already_in_client": sorted(depot_skipped),
                "note": "The source files are imported with private names and rewritten references. "
                        "Same-name current-client files are never substituted for source bytes."}
        return {"region_effects": region_effects, "name": s["name"], "item_id": s.get("item_id"),
                "base_item_id": int(s["base_item"]) if s.get("base_item") else None,
                # "Fix this skin": Z1BR (new) repaints this existing skin item in place - same item,
                # name, icon and menu slot - instead of adding the build as a new item.
                "fixes_item_id": int(s["base_item"]) if s.get("fix_in_place") and s.get("base_item") else None,
                "image_set_id": s.get("image_set_id"),
                "material_effect_id": effect_id, "material_effect_name": effect_name, "icon_files": icon_files,
                "item_class": int(row["ITEM_CLASS"]) if row.get("ITEM_CLASS") else None,
                "actor": (s.get('native_binding') or {}).get('actor') or s.get("actor") or (self.guess_actor(s["base_item"]) if s.get("base_item") else None),
                "native_import": s.get('native_binding'),
                "model_id": (s.get('native_model_ids') or {}).get((s.get('native_binding') or {}).get('actor')),
                "asset_only": asset_only, "transfer": s.get("transfer"),
                "source_catalogue_id": s.get("source_catalogue_id"), "region_colors": s.get("region_colors", []),
                "appearance": appearance, "effect_notes": list(effect_notes),
                "source_package": sources.get(s["id"]), "in_game_validated": False,
                # the in-game item card: rarity, where it came from, and its kill-feed icon
                "rarity": s.get("rarity") if s.get("rarity") in RARITIES else None,
                "rarity_id": RARITIES.get(s.get("rarity")),
                "source_text": (s.get("source_text") or "").strip() or None,
                **{f"{suffix}_file": self.extra_image_name(s, suffix) if isinstance(s.get(field), dict) else None
                   for field, suffix in (("killfeed_pixels", "killfeed"), ("source_pixels", "source"))},
                # an item-less draft's own icon (an item's icon is in icon_files)
                "icon_file": self.extra_image_name(s, "icon") if asset_only and isinstance(s.get("icon_pixels"), dict) else None,
                "hud_image_set_id": s.get("hud_image_set_id")}

    @staticmethod
    def extra_image_name(s, suffix):
        """The texture a skin's kill-feed icon or source picture is written as (see build)."""
        slug = re.sub(r"[^A-Za-z0-9]+", "", s["name"]) or s["id"]
        return f"Icon_Custom_{slug}_{s['id']}_{suffix}.dds"

    def uninstall(self):
        dest = os.path.join(self.assets_dir(), CUSTOM_PACK)
        if os.path.exists(dest):
            os.remove(dest)
            return dest
        return None
