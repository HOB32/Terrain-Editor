"""Skin Transfer: take a finish authored for one model and put it on another.

The engine lives in ``asset_studio/transfer.py``; this module is the part that
knows about the hub - which catalogue entry or effect definition a source is,
which textures an actor actually uses, and how to hand the result to Skin Maker
as an ordinary draft so the existing preview, build and install path applies.

A transfer never edits an installed pack. It produces new texture bytes and new
parameter values in a project draft; building that draft is the same explicit
step it has always been.
"""
import base64
import hashlib
import json
import math
import re
import struct
import threading
import time
import uuid
from collections import defaultdict

from asset_studio import transfer as T
from asset_studio.appearance import compose
from asset_studio.packs import basename
from asset_studio.source_export import SEMANTICS
from asset_studio.textures import decode_dds, png

ROLE_ALIASES = {'colour': 'color', 'specular': 'spec', 'paint-mask': 'paintmask'}
SUFFIX_ROLES = {'color': ('_c.dds', '_d.dds'), 'normal': ('_n.dds',), 'spec': ('_s.dds',),
                'paintmask': ('_pm.dds',), 'detail': ('_ds.dds',)}
MIN_MAP, MAX_MAP = 256, T.MAX_MAP
PLAN_LIMIT = 8
SOLVE_LIMIT = 4
PREVIEW_VIEWS = ('rgb', 'alpha', 'over')


def resolve_textures(studio, adr, model):
    """Texture role -> installed filename, from the ADR aliases then DME suffixes."""
    textures = {}
    for alias in adr['aliases']:
        if alias.get('modelType', '0') != '0' or alias.get('materialIndex', '0') != '0':
            continue
        role = SEMANTICS.get(alias.get('semanticHash'))
        role = ROLE_ALIASES.get(role, role)
        if role and studio.packs.find(alias.get('textureName', '')):
            textures.setdefault(role, alias['textureName'])
    for role, suffixes in SUFFIX_ROLES.items():
        for name in model.textures:
            if name.lower().endswith(suffixes) and studio.packs.find(name):
                textures.setdefault(role, name)
    return textures


def texture_size(data):
    height, width = struct.unpack_from('<II', data, 12)
    return width, height


def natural_size(studio, textures, requested=None, largest=None):
    """Match the target's own texel budget unless the caller asked for a size.

    `largest` caps it: a first-person model carries a 2048 colour map, and baking
    four million texels in Python took a minute and a half with the progress bar
    parked at 62% - which read as a hang. Quick presets cap it at 1024."""
    if requested:
        return int(requested)
    if largest:
        return min(int(largest), natural_size(studio, textures))
    name = textures.get('color') or textures.get('paintmask')
    width = 512
    if name:
        try:
            width = texture_size(studio.packs.read(name))[0]
        except (ValueError, OSError, struct.error):
            width = 512
    size = 1 << max(0, (max(1, width)-1).bit_length())
    return max(MIN_MAP, min(MAX_MAP, size))


def decal_in_source_uv(image, size, parameters):
    from asset_studio.tint_projection import sample_decal
    out = bytearray(size*size*4)
    for y in range(size):
        for x in range(size):
            at=(y*size+x)*4
            out[at:at+4]=sample_decal(image,(x+.5)/size,(y+.5)/size,parameters)
    return out


def decal_placement(parameters):
    """The DecalTint placement, as (translation, scale, angle, flip)."""
    def vector(name, fallback):
        row = parameters.get(name)
        return tuple(float(row.get(f'FLOAT{i+1}_DEFAULT', value)) for i, value in enumerate(fallback)) if row else fallback
    translation = vector('DecalTintTranslation', (.5, .5))
    scale = vector('DecalTintScale', (1., 1.))
    angle = vector('DecalTintRotation', (0.,))[0]
    flip = bool(parameters.get('DecalTintFlipU', {}).get('BOOLEAN_DEFAULT', False))
    if abs(scale[0]) < 1e-9 or abs(scale[1]) < 1e-9:
        raise ValueError('DecalTintScale is zero; the decal has no placement')
    return translation, scale, angle, flip


def uses_decal_uv_set(parameters):
    """True when the decal is laid out in the model's second texcoord set.

    `DecalMainUV` false means "not the texture UVs" - the skin addresses the
    decal unwrap instead, which is a separate layout the artist made for exactly
    this. The Patriotic AR-15 is one: its stars and stripes are placed in that
    set, which is why drawing them in the texture UVs produced nothing like it.
    """
    if any(bool((parameters.get(k) or {}).get('BOOLEAN_DEFAULT'))
           for k in ('DecalTintUsePlanarFront', 'DecalTintUsePlanarSide', 'DecalTintUsePlanarTop')):
        # Projected in model space, so it lands on any model exactly as the game
        # would land it; the projection step handles it alongside the second UVs.
        return True
    return not bool((parameters.get('DecalMainUV') or {}).get('BOOLEAN_DEFAULT', False))


def is_planar_decal(parameters):
    """A decal the game projects through the model in model space (logos: Unicorn, Ninja, Mr Grimmz)."""
    return any(bool((parameters.get(k) or {}).get('BOOLEAN_DEFAULT'))
               for k in ('DecalTintUsePlanarFront', 'DecalTintUsePlanarSide', 'DecalTintUsePlanarTop'))


def _column(points, along, up, at, width):
    """The gun's extent up/down at one place along it: 3rd..97th percentile of the surface there."""
    ys = sorted(p[up] for p in points if abs(p[along] - at) <= width)
    if len(ys) < 8:
        return None
    return ys[int(len(ys)*0.03)], ys[min(len(ys)-1, int(len(ys)*0.97))]


def _stock_end(points, along, up, low, high):
    """+1 when the stock (the taller end) lies at the high end of `along`, -1 at the low end.
    Most weapon models run stock-to-muzzle one way; the MP7 runs the other."""
    span = high[along] - low[along]
    def height(a0, a1):
        ys = [p[up] for p in points if a0 <= p[along] <= a1]
        return (max(ys) - min(ys)) if ys else 0.0
    return 1 if height(high[along] - span*.25, high[along]) > height(low[along], low[along] + span*.25) else -1


def opaque_box(image, threshold=16):
    """(u0, v0, u1, v1) of the visible part of a decal image, in its own 0..1 coordinates."""
    w, h, px = image
    xs, ys = [], []
    for y in range(0, h, max(1, h // 256)):
        row = y * w * 4
        for x in range(0, w, max(1, w // 256)):
            if px[row + x*4 + 3] > threshold:
                xs.append(x); ys.append(y)
    if not xs:
        return 0.0, 0.0, 1.0, 1.0
    return min(xs)/w, min(ys)/h, (max(xs)+1)/w, (max(ys)+1)/h


def decal_extent(parameters, box, size):
    """Model-space extent {axis: (low, high)} of the visible logo under a planar placement:
    the inverse of tint_projection.decal_uv applied to the corners of its opaque box."""
    from asset_studio.tint_projection import _planar_axes, vector, enabled
    (i, j), = _planar_axes(parameters)
    tx, ty = vector(parameters, 'DecalTintTranslation', (0., 0.))
    sx, sy = vector(parameters, 'DecalTintScale', (1., 1.))
    angle, = vector(parameters, 'DecalTintRotation', (0.,))
    c, s = math.cos(angle), math.sin(angle)
    flip = enabled(parameters, 'DecalTintFlipU')
    out = {i: [], j: []}
    for u, v in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])):
        xr = (0.5 - u) if flip else (u - 0.5)
        yr = v - 0.5
        x, y = xr*c + yr*s, -xr*s + yr*c           # undo the rotation
        out[i].append((x*sx + tx) * size)
        out[j].append((y*sy + ty) * size)
    return {k: (min(v), max(v)) for k, v in out.items()}


class _Silhouette:
    """The model seen from the decal's projection axis: which (along, up) points it covers."""

    def __init__(self, model, along, up, cells=256):
        pts = [p for m in model.meshes for p in m.positions]
        self.a0 = min(p[along] for p in pts); a1 = max(p[along] for p in pts)
        self.u0 = min(p[up] for p in pts); u1 = max(p[up] for p in pts)
        self.step = max(a1 - self.a0, u1 - self.u0) / cells
        self.w = int((a1 - self.a0) / self.step) + 2
        self.h = int((u1 - self.u0) / self.step) + 2
        self.grid = bytearray(self.w * self.h)
        for m in model.meshes:
            P, idx = m.positions, m.indices
            for t in range(0, len(idx) - 2, 3):
                tri = [((P[k][along]-self.a0)/self.step, (P[k][up]-self.u0)/self.step) for k in idx[t:t+3]]
                (ax, ay), (bx, by), (cx, cy) = tri
                area = (bx-ax)*(cy-ay) - (by-ay)*(cx-ax)
                if abs(area) < 1e-12:
                    continue
                for y in range(max(0, int(min(ay, by, cy))), min(self.h, int(max(ay, by, cy)) + 1)):
                    for x in range(max(0, int(min(ax, bx, cx))), min(self.w, int(max(ax, bx, cx)) + 1)):
                        px, py = x + .5, y + .5
                        w0 = ((bx-px)*(cy-py) - (cx-px)*(by-py)) / area
                        w1 = ((cx-px)*(ay-py) - (ax-px)*(cy-py)) / area
                        if w0 >= -1e-3 and w1 >= -1e-3 and 1 - w0 - w1 >= -1e-3:
                            self.grid[y*self.w + x] = 1

    def covers(self, a, u):
        x, y = int((a - self.a0)/self.step), int((u - self.u0)/self.step)
        return 0 <= x < self.w and 0 <= y < self.h and self.grid[y*self.w + x]


def _logo_samples(image, threshold=16, limit=1500):
    """Opaque pixels of a decal image, as (u, v) in its own 0..1 coordinates."""
    w, h, px = image
    step = max(1, int(math.sqrt(w * h / (limit * 4))))
    out = []
    for y in range(0, h, step):
        for x in range(0, w, step):
            if px[(y*w + x)*4 + 3] > threshold:
                out.append(((x + .5)/w, (y + .5)/h))
    return out


def _coverage(parameters, samples, silhouette, size, along, up):
    """Share of the logo's visible pixels that land on the model (seen along the projection)."""
    from asset_studio.tint_projection import _planar_axes, vector, enabled
    if not samples:
        return 1.0
    (i, j), = _planar_axes(parameters)
    tx, ty = vector(parameters, 'DecalTintTranslation', (0., 0.))
    sx, sy = vector(parameters, 'DecalTintScale', (1., 1.))
    angle, = vector(parameters, 'DecalTintRotation', (0.,))
    c, s = math.cos(angle), math.sin(angle)
    flip = enabled(parameters, 'DecalTintFlipU')
    hit = 0
    for u, v in samples:
        xr = (0.5 - u) if flip else (u - 0.5)
        yr = v - 0.5
        x, y = xr*c + yr*s, -xr*s + yr*c
        pos = {i: (x*sx + tx) * size, j: (y*sy + ty) * size}
        hit += bool(silhouette.covers(pos[along], pos[up]))
    return hit / len(samples)


def fit_planar_decal(parameters, source_model, target_model, image=None):
    """The same logo, placed on another gun the way the game places it.

    The game draws a planar decal in the shader: a model-space position p gives
    (p[i], p[j]) / (DecalTintModelSize/100), then (coord - translation) / scale,
    rotated and optionally flipped (tint_projection.decal_uv). Projecting straight
    through the model is what puts the logo on BOTH sides, the far one mirrored -
    how every one of these skins looks in game. Baking it into a colour map cannot
    do that on a model whose sides share texels: the two logos land on the same
    pixels and merge.

    So the logo stays live and only its placement is refitted, by a rule checked
    against the game's own multi-gun skins (the Rainbow Unicorn ships on the AR-15
    and the AK-47; predicted from one, the other lands within 2.5% of the gun's
    length and 13% of the artists' size):
      * along the gun: the same fraction of its length, measured from the stock end
        (the MP7 model runs the other way, so the end is found, not assumed);
      * up: the same distance below the top of the body there, scaled - a rifle's
        bounding box includes its magazine and grip, and fractions of that put the
        Unicorn above a shotgun's receiver with its head cut off;
      * size: one factor for both axes (the logo keeps its proportions), the mean of
        how the gun's length and its body height there change.
    Rotation and projection are kept; when the target runs the other way, the logo
    is mirrored along the gun so it still faces the muzzle as on the source.
    Given the decal `image`, as much of the logo must land on the gun as did on the
    source. Some logos are meant to run off an edge (the Unicorn's rainbow arcs over
    the receiver, on the game's own AK-47 too) - that is measured on the source, not
    corrected. But the Ninja spreads over an AR-15's magazine well, taller than a
    shotgun's whole receiver, so there its cape would hang in the air: when the
    target loses more than a tenth of the source's coverage, the logo is shrunk and
    moved up or down the body - the smallest change that wins the coverage back.

    Returns (fitted parameters, report)."""
    from asset_studio.tint_projection import _planar_axes, vector
    planar = _planar_axes(parameters)
    if len(planar) != 1:
        raise ValueError('only a decal projected along one axis can be refitted')
    i, j = planar[0]
    size = max(1e-6, vector(parameters, 'DecalTintModelSize', (100.,))[0] * .01)
    tx, ty = vector(parameters, 'DecalTintTranslation', (0., 0.))
    sx, sy = vector(parameters, 'DecalTintScale', (1., 1.))
    src = [p for m in source_model.meshes for p in m.positions]
    tgt = [p for m in target_model.meshes for p in m.positions]
    def bounds(points):
        return ([min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)])
    s_low, s_high = bounds(src)
    t_low, t_high = bounds(tgt)
    s_span = [max(1e-9, s_high[k]-s_low[k]) for k in range(3)]
    t_span = [max(1e-9, t_high[k]-t_low[k]) for k in range(3)]
    along, up = sorted((i, j), key=lambda k: -s_span[k])       # the longer planar axis runs along the gun
    centre = {i: tx*size, j: ty*size}                           # the logo's centre on the source, model space
    s_end = _stock_end(src, along, up, s_low, s_high)
    t_end = _stock_end(tgt, along, up, t_low, t_high)
    # fraction of the length from the stock end, carried to the target's stock end
    frac = ((s_high[along]-centre[along]) if s_end > 0 else (centre[along]-s_low[along])) / s_span[along]
    t_along = (t_high[along] - frac*t_span[along]) if t_end > 0 else (t_low[along] + frac*t_span[along])
    s_col = _column(src, along, up, centre[along], s_span[along]*0.04) or (s_low[up], s_high[up])
    t_col = _column(tgt, along, up, t_along, t_span[along]*0.04) or (t_low[up], t_high[up])
    grow_height = max(1e-9, t_col[1]-t_col[0]) / max(1e-9, s_col[1]-s_col[0])
    grow = math.sqrt(grow_height * (t_span[along]/s_span[along]))      # target units per source unit
    t_up = t_col[1] - (s_col[1]-centre[up])*grow
    new_centre = {along: t_along, up: t_up}
    mirror = s_end != t_end
    new_scale = {i: sx*grow, j: sy*grow}
    if mirror:
        new_scale[along] = -new_scale[along]
    out = {key: dict(row) for key, row in parameters.items()}

    def place():
        out['DecalTintTranslation'] = dict(out.get('DecalTintTranslation') or {},
                                           FLOAT1_DEFAULT=new_centre[i]/size, FLOAT2_DEFAULT=new_centre[j]/size)
        out['DecalTintScale'] = dict(out.get('DecalTintScale') or {}, FLOAT1_DEFAULT=new_scale[i], FLOAT2_DEFAULT=new_scale[j])
    place()
    fitted_to_body = False
    coverage = None
    if image is not None:
        samples = _logo_samples(image)
        wanted = _coverage(parameters, samples, _Silhouette(source_model, along, up), size, along, up)
        body = _Silhouette(target_model, along, up)
        coverage = _coverage(out, samples, body, size, along, up)
        if coverage < wanted * 0.9:
            base_scale, base_up = dict(new_scale), new_centre[up]
            height = t_col[1] - t_col[0]
            best = (coverage, 0, 1.0, 0.0)
            for rank, shrink in enumerate((1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4)):
                for shift in (0.0, -0.1, 0.1, -0.2, 0.2, -0.3, 0.3, -0.45, 0.45):
                    new_scale = {k: v*shrink for k, v in base_scale.items()}
                    new_centre[up] = base_up + shift*height
                    place()
                    got = _coverage(out, samples, body, size, along, up)
                    if got >= wanted * 0.9:
                        best = (got, rank, shrink, shift)
                        break
                    if got > best[0]:
                        best = (got, rank, shrink, shift)
                if best[0] >= wanted * 0.9:
                    break
            coverage, _, shrink, shift = best
            new_scale = {k: v*shrink for k, v in base_scale.items()}
            new_centre[up] = base_up + shift*height
            grow *= shrink
            place()
            fitted_to_body = (shrink, shift) != (1.0, 0.0)
        coverage = {'source': round(wanted, 3), 'target': round(coverage, 3)}
    report = {'axes': [i, j], 'along': along, 'up': up, 'scale': round(grow, 4), 'mirroredAlongGun': mirror,
              'fittedToBody': fitted_to_body, 'coverage': coverage,
              'sourceCentre': [round(centre[i], 4), round(centre[j], 4)],
              'targetCentre': [round(new_centre[i], 4), round(new_centre[j], 4)],
              'fractionFromStock': round(frac, 4)}
    return out, report


def decal_through_uv1(model, image, size, parameters, height=None):
    from asset_studio.tint_projection import project_layers
    params = dict(parameters, ShowDecalTint={'BOOLEAN_DEFAULT':True})
    height=height or size
    out=bytearray(size*height*4)
    for mesh in model.meshes:
        layer=project_layers(mesh, {'DecalTint':image}, params, size, height)['DecalTint'][2]
        for at in range(0,len(out),4):
            if layer[at+3]: out[at:at+4]=layer[at:at+4]
    return out


def _bounds(model):
    points = [p for mesh in model.meshes for p in mesh.positions]
    low = [min(p[k] for p in points) for k in range(3)]
    high = [max(p[k] for p in points) for k in range(3)]
    return low, [max(1e-9, high[k]-low[k]) for k in range(3)]


def _solve3(rows, values):
    """Least squares for value = a*x + b*y + c, by the normal equations."""
    m = [[0.0]*3 for _ in range(3)]
    v = [0.0]*3
    for (x, y, w), value in zip(rows, values):
        basis = (x, y, 1.0)
        for i in range(3):
            v[i] += w*basis[i]*value
            for j in range(3):
                m[i][j] += w*basis[i]*basis[j]

    def det3(c):
        return (c[0][0]*(c[1][1]*c[2][2]-c[1][2]*c[2][1]) - c[0][1]*(c[1][0]*c[2][2]-c[1][2]*c[2][0])
                + c[0][2]*(c[1][0]*c[2][1]-c[1][1]*c[2][0]))
    det = det3(m)
    if abs(det) < 1e-18:
        return None
    out = []
    for k in range(3):
        c = [row[:] for row in m]
        for i in range(3):
            c[i][k] = v[i]
        out.append(det3(c)/det)
    return out


def decal_by_position(source_model, target_model, image, size, placement, height=None):
    """Lay a decal on the target where it sits on the source, by position on the gun.

    A decal's placement addresses the decal unwrap of the model it was made for,
    and another model's unwrap has no reason to agree with it: the M16A4 packs its
    handguard at 0.27 UV per metre where the AR-15 uses 1.41, five times smaller
    and somewhere else entirely. Matching the two surfaces point by point does not
    rescue it either - a railed handguard and a round ribbed one do not
    correspond - so the Patriotic skin reached the M16 with no stripes at all.

    What does carry is where the decal lies ON THE GUN. On the source, the decal
    coordinate is fitted as a plane over position along the gun and up it, both
    taken as a fraction of the model, from the faces the decal actually covers.
    The target is then painted by evaluating that same plane at its own
    positions. A rifle is a side-on object, so a handguard-sized decal lands on
    the handguard, and the stripes stay continuous because the mapping is smooth.
    Returns None when the source gives too little to fit.
    """
    from asset_studio.tint_projection import decal_uv
    height = height or size
    low, span = _bounds(source_model)
    order = sorted(range(3), key=lambda k: -span[k])
    along, up, through = order[0], order[1], order[2]
    rows = {1: [], -1: []}
    du_values = {1: [], -1: []}
    dv_values = {1: [], -1: []}
    centre = low[through] + span[through]/2
    for mesh in source_model.meshes:
        second = mesh.uvs1 or mesh.uvs
        if not second:
            continue
        for i in range(0, len(mesh.indices)-2, 3):
            ids = mesh.indices[i:i+3]
            if max(ids) >= len(second):
                continue
            pts = [mesh.positions[k] for k in ids]
            u1 = sum(second[k][0] for k in ids)/3
            v1 = sum(second[k][1] for k in ids)/3
            du, dv = decal_uv(u1, v1, placement)
            if not (0 <= du < 1 and 0 <= dv < 1):
                continue
            e1 = [pts[1][k]-pts[0][k] for k in range(3)]
            e2 = [pts[2][k]-pts[0][k] for k in range(3)]
            n = (e1[1]*e2[2]-e1[2]*e2[1], e1[2]*e2[0]-e1[0]*e2[2], e1[0]*e2[1]-e1[1]*e2[0])
            area = 0.5*math.sqrt(sum(c*c for c in n))
            if area < 1e-12:
                continue
            mid = [sum(p[k] for p in pts)/3 for k in range(3)]
            side = 1 if mid[through] >= centre else -1
            rows[side].append(((mid[along]-low[along])/span[along], (mid[up]-low[up])/span[up], area))
            du_values[side].append(du)
            dv_values[side].append(dv)
    side = max((1, -1), key=lambda k: sum(r[2] for r in rows[k]))
    if len(rows[side]) < 12:
        return None
    fit_u = _solve3(rows[side], du_values[side])
    fit_v = _solve3(rows[side], dv_values[side])
    if not fit_u or not fit_v:
        return None

    t_low, t_span = _bounds(target_model)
    t_order = sorted(range(3), key=lambda k: -t_span[k])
    t_along, t_up = t_order[0], t_order[1]
    out = bytearray(size*height*4)
    for mesh in target_model.meshes:
        if not mesh.uvs:
            continue
        for i in range(0, len(mesh.indices)-2, 3):
            ids = mesh.indices[i:i+3]
            pts = [(mesh.uvs[k][0]*size, mesh.uvs[k][1]*height) for k in ids]
            a, b, c = pts
            area = (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
            if abs(area) < 1e-9:
                continue
            # The decal coordinate is a plane over position, so taking it at the
            # corners and interpolating is exact, not an approximation.
            corners = []
            for k in ids:
                position = mesh.positions[k]
                zn = (position[t_along]-t_low[t_along])/t_span[t_along]
                yn = (position[t_up]-t_low[t_up])/t_span[t_up]
                corners.append((fit_u[0]*zn+fit_u[1]*yn+fit_u[2], fit_v[0]*zn+fit_v[1]*yn+fit_v[2]))
            if all(not (-0.2 <= u <= 1.2 and -0.2 <= v <= 1.2) for u, v in corners):
                continue
            for y in range(max(0, math.floor(min(q[1] for q in pts))), min(height, math.ceil(max(q[1] for q in pts)))):
                for x in range(max(0, math.floor(min(q[0] for q in pts))), min(size, math.ceil(max(q[0] for q in pts)))):
                    px, py = x+.5, y+.5
                    w0 = ((b[0]-px)*(c[1]-py)-(c[0]-px)*(b[1]-py))/area
                    w1 = ((c[0]-px)*(a[1]-py)-(a[0]-px)*(c[1]-py))/area
                    w2 = 1-w0-w1
                    if min(w0, w1, w2) < -1e-6:
                        continue
                    du = corners[0][0]*w0+corners[1][0]*w1+corners[2][0]*w2
                    dv = corners[0][1]*w0+corners[1][1]*w1+corners[2][1]*w2
                    if 0 <= du < 1 and 0 <= dv < 1:
                        out[(y*size+x)*4:(y*size+x)*4+4] = T.sample_bilinear(image, du, dv, False)
    return out if any(out[3::4]) else None


class TransferEngine:
    """Builds and remembers transfer plans for the running hub."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = threading.RLock()
        self.plans = {}
        self._solved = {}
        # set per worker thread by a transfer job, so plan() can say how far it is
        self._local = threading.local()

    # ------------------------------------------------------------ inputs
    def studio(self):
        return self.bridge.studio()

    def sources(self):
        """Every skin that can be moved: shipped finishes, catalogue cosmetics, own drafts."""
        skins = self.bridge.skins
        effects = [{'id': f'effect:{e["name"]}', 'kind': 'effect', 'label': e['name'],
                    'effect': e['name'], 'effectName': e['effect_name'],
                    'actor': self.guess_source_actor(e['name'])} for e in skins.effects()]
        catalogue = [{'id': f'appearance:{row["id"]}', 'kind': 'appearance',
                      'label': row.get('displayName') or row['name'], 'actor': row['name'],
                      'itemId': row.get('itemId'), 'shaderGroup': row.get('shaderGroup'),
                      'icon': row.get('icon')}
                     for row in self.studio().catalog if row.get('kind') == 'skin' and not row.get('vehicle')]
        # Vehicle skins stay out of this list. Everything downstream reads ONE
        # material of the source actor, the first, and on a car that is the
        # windscreen: the part colours and the baked map would come from glass.
        drafts = []
        for skin in skins.load_project()['skins']:
            drafts.append({'id': f'project:{skin["id"]}', 'kind': 'project', 'label': skin.get('name') or skin['id'],
                           'effect': skin.get('template_effect'),
                           'actor': skin.get('actor') or skins.guess_actor(skin.get('base_item'))})
        catalogue.sort(key=lambda r: r['label'].lower())
        return {'effects': effects, 'appearances': catalogue, 'drafts': drafts,
                'token': self.studio().token}

    def targets(self):
        """Every actor a skin can be moved onto, grouped the way the catalogue groups them."""
        out = []
        for row in self.studio().catalog:
            if row.get('kind') == 'skin' or not row.get('available'):
                continue
            out.append({'id': row['id'], 'actor': row['name'], 'category': row.get('category', 'Props'),
                        'label': row.get('displayName') or row['name'], 'kind': row.get('kind')})
        out.sort(key=lambda r: (r['category'], r['label'].lower()))
        return out

    def client_actor(self, actor):
        """The installed client's own spelling of a model.

        A draft opened from the KotK depot names its model the depot's way
        (Weapon_AK47_3P.adr); the client ships the same gun as Weapons_AK47_3P.adr,
        and the transfer reads the client. Anything else is returned unchanged,
        so a model that truly is absent still says so."""
        packs = self.studio().packs
        if packs.find(actor):
            return actor
        stem = re.sub(r'\.adr$', '', basename(actor), flags=re.I)
        tail = re.sub(r'^weapons?_', '', stem, flags=re.I)
        for candidate in (f'Weapons_{tail}.adr', f'Weapon_{tail}.adr', f'Weapons_{tail}_3P.adr',
                          f'Weapons_{re.sub(r"_3p$", "", tail, flags=re.I)}_3P.adr'):
            if packs.find(candidate):
                return candidate
        return actor

    def guess_source_actor(self, effect_name):
        """Match the model token inside a Skin_* name against an installed actor."""
        studio = self.studio()
        tokens = [t for t in re.split(r'[_\W]+', effect_name) if len(t) > 3 and t.lower() != 'skin']
        names = [row['name'] for row in studio.catalog if row['name'].lower().endswith('.adr')]
        best = None
        for token in tokens:
            lowered = token.lower()
            for name in names:
                stem = name.lower()
                if lowered not in stem:
                    continue
                score = (stem.endswith('_3p.adr'), len(lowered), -len(stem))
                if best is None or score > best[0]:
                    best = (score, name)
        return best[1] if best else None

    def paired_appearance(self, effect_name, actor):
        """The cosmetic whose base colours belong with this animated finish.

        A shipped skin is two things: a Skin_* material effect that animates, and
        a native shader group that recolours the model's parts. Moving only the
        effect is what makes every transferred gun come out one flat colour, so
        the finish is matched back to its cosmetic - same actor, and a word of the
        finish name that is not just the model's own name.
        """
        actor_words = T.name_tokens(actor)
        # The game keeps no table from a skin item to its Skin_* effect - the server
        # sent that id - so the pair is read from the names. Only the finish's own
        # words may count: "Shotgun" in Skin_Shotgun_Stars_01 matched "Toxic Riot
        # Shotgun", which is a different skin on the same gun.
        generic = {'skin', 'shotgun', 'riot', 'riotshotgun', 'pump', 'pumpshotgun', 'rifle', 'pistol', 'weapon',
                   'weapons', 'ar15', 'ak47', 'auto', '45auto', 'magnum', 'smg', 'mp7', 'helmet', 'tilingtint',
                   'tintmaska', 'tintmaskb', 'backlog', 'male', 'female'}
        wanted = {w for w in T.name_tokens(effect_name) - actor_words
                  if w not in generic and not re.fullmatch(r'[a-z]*\d+', w)}
        if not wanted:
            return None
        best = None
        for row in self.studio().catalog:
            if row.get('kind') != 'skin' or row['name'].lower() != basename(actor).lower():
                continue
            shared = wanted & T.name_tokens((row.get('displayName') or '') + '_' + (row.get('description') or ''))
            if not shared:
                continue
            score = (len(shared), row.get('gender') == 'Male', -int(row.get('itemId') or 0))
            if best is None or score > best[0]:
                best = (score, row, sorted(shared))
        if not best:
            return None
        row = best[1]
        parameters = self.studio().asset_catalog.groups.get(row['shaderGroup'])
        if not parameters:
            return None
        return {'parameters': parameters, 'matchedOn': best[2], 'catalogueId': row['id'],
                'label': row.get('displayName') or row['name'], 'shaderGroup': row['shaderGroup'],
                'itemId': row.get('itemId'), 'icon': row.get('icon'),
                'missingTextures': row.get('missingTextures', [])}

    # The gun a Skin_* finish names, as the word in its name: which model it was
    # painted for and what to call that gun.
    GUNS = (('RiotShotgun', 'Riot Shotgun', r'riotshotgun'), ('PumpShotgun', 'Pump Shotgun', r'pumpshotgun'),
            ('AR15', 'AR-15', r'ar15'), ('AK47', 'AK-47', r'ak47'), ('45Auto', 'M1911A1', r'45auto'),
            ('Magnum', 'Magnum', r'magnum'), ('SMG', 'SMG', r'smg'), ('MP7', 'MP7', r'mp7'), ('M9', 'M9', r'_m9'),
            ('Shotgun', 'Riot Shotgun', r'riotshotgun'))

    def _gun(self, effect_name):
        """(gun label, weapon actor) of the gun a finish was made for, or (None, None)."""
        words = effect_name.split('_')
        weapons = [row['name'] for row in self.studio().catalog
                   if re.match(r'weapons?_', row['name'], re.I) and row['name'].lower().endswith('.adr')]
        for token, label, pattern in self.GUNS:
            if token not in words:
                continue
            found = [w for w in weapons if re.search(pattern, w.lower())]
            found.sort(key=lambda w: (not w.lower().endswith('_3p.adr'), len(w)))
            return label, (found[0] if found else None)
        return None, None

    @staticmethod
    def _preset_label(name):
        s = re.sub(r'^Skin_', '', name)
        s = re.sub(r'_(TilingTint|TintMaskA|TintMaskB|a)$', '', s)
        gun = {g[0].lower() for g in TransferEngine.GUNS}
        words = [w for w in s.split('_') if w.lower() not in gun and w.lower() != 'backlog' and not re.fullmatch(r'\d{1,2}', w)]
        words = [re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d{4})', ' ', w) for w in words]
        return ' '.join(words) or name

    def animated_presets(self):
        """The game's own animated finishes as ready-made presets.

        One row per distinct animation (the Backlog finishes ship three copies each
        that differ only in which mask they read), with everything it is made of:
        the pattern textures and flow map, both tints and glows, how fast each
        layer scrolls, the gun it was made for and the cosmetic that supplies its
        base colours - which is what "Make full skin" rebuilds on another gun."""
        cached = getattr(self, '_presets', None)
        if cached is not None:
            return cached
        blank = {'', 'white.dds', 'white_square.dds', 'black.dds', 'grey.dds'}
        vec = lambda text, n=4: ([float(x) for x in str(text or '').split()] + [0.0]*n)[:n]
        hexc = lambda v: '#' + ''.join(f'{max(0, min(255, round(c*255))):02x}' for c in v[:3])
        rows, seen = [], {}
        for effect in self.bridge.skins.effects():
            p = {q['name']: q['value'] for q in effect['params']}
            pattern, pattern2 = p.get('patternTexture'), p.get('patternTexture2')
            if not pattern:
                continue
            scroll, flow = vec(p.get('uvScroll')), str(p.get('flowMap') or p.get('flowTexture') or '')
            moves = any(abs(x) > 1e-4 for x in scroll) or (flow and flow.lower() != 'no_flow.dds')
            if not moves:
                continue
            key = (pattern.lower(), str(pattern2).lower(), p.get('tint1'), p.get('tint2'), p.get('uvScroll'))
            gun, weapon_actor = self._gun(effect['name'])
            guessed = self.guess_source_actor(effect['name'])
            if not weapon_actor and guessed and re.match(r'weapons?_', guessed, re.I):
                weapon_actor = guessed
            source_actor = weapon_actor or guessed
            appearance = self.paired_appearance(effect['name'], source_actor) if source_actor else None
            layers = []
            for n, texture in ((1, pattern), (2, pattern2)):
                if not texture or texture.lower() in blank:
                    continue
                layers.append({'texture': texture, 'tint': hexc(vec(p.get(f'tint{n}'))),
                               'strength': round(vec(p.get(f'tint{n}'))[3], 3),
                               'brightness': round(float(p.get(f'brightness{n}') or 1), 3),
                               'scroll': [round(x, 4) for x in scroll[(n-1)*2:(n-1)*2+2]],
                               'tiling': [round(x, 4) for x in vec(p.get('uvTiling', '1 1 1 1'))[(n-1)*2:(n-1)*2+2]]})
            shipped = re.sub(r'\s*·\s*(Male|Female)$', '', appearance['label']) if appearance else None
            row = {'effect': effect['name'], 'id': effect['id'], 'label': shipped or self._preset_label(effect['name']),
                         'finish': self._preset_label(effect['name']),
                         'matchedOn': appearance and appearance.get('matchedOn'),
                         'gun': gun, 'weapon': bool(weapon_actor),
                         # a finish made for a helmet, a backpack or nothing in particular is
                         # a tiling pattern: it is laid out as if on an AR-15
                         'sourceActor': weapon_actor or 'Weapons_AR15_3P.adr',
                         'authoredOn': weapon_actor or guessed,
                         'layers': layers, 'flowMap': flow if flow.lower() != 'no_flow.dds' else None,
                         'mask': p.get('maskTexture') or p.get('mask'),
                         'shippedOn': shipped,
                         'itemId': appearance and appearance.get('itemId'), 'icon': appearance and appearance.get('icon'),
                         'catalogueId': appearance and appearance.get('catalogueId')}
            # The Backlog finishes ship three copies each, and a few finishes twice on
            # different guns (Lunar on the SMG and the M1911A1): keep the copy with the
            # most to go on - a gun model, then a cosmetic of its own.
            score = (bool(weapon_actor), bool(shipped), -len(effect['name']))
            if key in seen and seen[key][0] >= score:
                continue
            if key in seen:
                rows.remove(seen[key][1])
            seen[key] = (score, row)
            rows.append(row)
        # A cosmetic's name is the title only when one finish claims it; the four
        # Showdown finishes all match "Showdown Gold AR-15" and keep their own names.
        claims = defaultdict(int)
        for row in rows:
            claims[row['shippedOn']] += 1
        for row in rows:
            if row['shippedOn'] and claims[row['shippedOn']] > 1:
                row['label'] = row['finish']
        rows.sort(key=lambda r: (not r['weapon'], not r['shippedOn'], r['label'].lower()))
        self._presets = rows
        return rows

    def read_source(self, source):
        """Normalise a source selection into (style, actor, label)."""
        kind = source.get('kind')
        skins = self.bridge.skins
        if kind == 'effect':
            effect = next((e for e in skins.effects() if e['name'] == source.get('effect')), None)
            if not effect:
                raise ValueError(f'No installed finish named {source.get("effect")!r}')
            actor = source.get('actor') or self.guess_source_actor(effect['name'])
            if not actor:
                raise ValueError('Choose the model this finish was authored on; it could not be identified from the name')
            style = T.multiscroll_style(effect)
            style['appearance'] = self.paired_appearance(effect['name'], actor)
            return style, actor, effect['name']
        if kind == 'project':
            # A draft is read for its artwork here, so its pixels come with it.
            skin = next((s for s in skins.load_project(pixels=True)['skins'] if s['id'] == source.get('skinId')), None)
            if not skin:
                raise ValueError('That draft is no longer in the project')
            template = next((e for e in skins.effects() if e['name'] == skin.get('template_effect')), None)
            if not template:
                raise ValueError(f'Draft {skin["name"]!r} has no resolvable effect template')
            style = T.multiscroll_style(template)
            style['params'] = {**style['params'], **(skin.get('params') or {})}
            style['sourceCustomTextures'] = skin.get('custom_textures', [])
            actor = source.get('actor') or skin.get('actor') or skins.guess_actor(skin.get('base_item'))
            if not actor:
                raise ValueError('That draft has no source model selected')
            return style, actor, skin.get('name') or skin['id']
        if kind == 'appearance':
            studio = self.studio()
            row = studio.by_id.get(source.get('catalogueId'))
            if not row or row.get('kind') != 'skin':
                raise ValueError('Choose a cosmetic variant from the catalogue')
            parameters = studio.asset_catalog.groups.get(row['shaderGroup'])
            if not parameters:
                raise ValueError('That cosmetic has no shader parameter group in the local dataset')
            style = T.appearance_style(parameters)
            style['catalogue'] = {k: row.get(k) for k in ('id', 'itemId', 'shaderGroup', 'displayName', 'icon')}
            return style, source.get('actor') or row['name'], row.get('displayName') or row['name']
        raise ValueError('Unknown skin source')

    def read_texture(self, name, custom=()):
        """A decoded (w, h, rgba) for an installed texture or a draft's own upload."""
        for entry in custom or ():
            if entry['name'].lower() == basename(name).lower():
                return entry['w'], entry['h'], bytearray(base64.b64decode(entry['rgba']))
        return decode_dds(self.studio().packs.read(name), maximum=MAX_MAP)

    # ------------------------------------------------------------ planning
    def report(self, stage, fraction):
        callback = getattr(self._local, 'progress', None)
        if callback:
            callback(stage, max(0.0, min(1.0, fraction)))

    def plan(self, request):
        studio = self.studio()
        options = dict(request.get('options') or {})
        self.report('Reading the skin', 0.02)
        style, source_actor, label = self.read_source(request.get('source') or {})
        target_actor = (request.get('target') or {}).get('actor')
        if not target_actor:
            raise ValueError('Choose the model to move this skin onto')
        self.report('Loading both models', 0.06)
        target_actor = self.client_actor(target_actor)
        source_adr, _, source_model, _ = studio.model(source_actor)
        target_adr, target_lod, target_model, _ = studio.model(target_actor, int(options.get('lod', 0)))
        source_metrics = T.surface_metrics(source_model)
        target_metrics = T.surface_metrics(target_model)
        source_frame = T.uv_frame(source_model, source_metrics)
        target_frame = T.uv_frame(target_model, target_metrics)
        source_textures = resolve_textures(studio, source_adr, source_model)
        target_textures = resolve_textures(studio, target_adr, target_model)
        size = natural_size(studio, target_textures, options.get('size'), options.get('maxSize'))
        if not MIN_MAP <= size <= MAX_MAP or size & (size-1):
            raise ValueError(f'Map size must be a power of two between {MIN_MAP} and {MAX_MAP}')
        projection = options.get('projection', 'surface')
        report = T.compatibility(source_metrics, target_metrics, style, target_textures)
        if report['blocking']:
            raise ValueError('; '.join(report['blocking']))
        started = time.time()
        self.report('Matching the two surfaces', 0.12)
        correspondence, raster = self.solve(source_model, target_model, source_metrics, target_metrics,
                                            source_adr['name'], target_adr['name'], options, projection, size)
        report['surfaceFit'] = correspondence.summary()
        if correspondence.mean_distance > 0.1:
            report['warnings'].append(
                f'The two shapes differ a lot: the target surface sits {correspondence.mean_distance*100:.0f}% of a '
                f'bounding-box width away from the source on average. The artwork is spread proportionally over the '
                f'target rather than tracing matching features; check the preview before building.')
        notes = []
        frames = (source_frame, target_frame)
        options['_pair'] = (source_adr['name'], target_adr['name'])
        self.report('Reshaping the artwork onto the new model', 0.62)
        if style['kind'] == 'multiscroll':
            result = self._plan_multiscroll(style, raster, size, source_metrics, target_metrics,
                                            target_textures, options, notes, source_adr['name'], frames,
                                            source_textures, target_model, source_model)
        else:
            result = self._plan_appearance(style, raster, size, source_metrics, target_metrics,
                                           target_textures, options, notes, source_textures, target_model,
                                           source_model)
        self.report('Finishing', 0.97)
        plan_id = uuid.uuid4().hex[:12]
        record = {'id': plan_id, 'label': label, 'sourceActor': source_adr['name'], 'targetActor': target_adr['name'],
                  'targetGeometry': basename(target_lod['name']), 'kind': style['kind'],
                  'sourceMetrics': _rounded(source_metrics), 'targetMetrics': _rounded(target_metrics),
                  'report': report, 'correspondence': correspondence.summary(), 'mapSize': size,
                  'options': {'projection': projection, 'fit': options.get('fit', 'box'),
                              'axes': options.get('axes', 'xyz'), 'size': size,
                              'scroll': options.get('scroll', 'cycles'), 'lod': int(options.get('lod', 0)),
                              'flow': options.get('flow', 'auto'),
                              'baseColours': bool(options.get('baseColours', True)),
                              'bakeColour': bool(options.get('bakeColour', True))},
                  'sourceTextures': source_textures, 'targetTextures': target_textures,
                  'notes': notes + result['notes'], 'textures': result['textures'],
                  'params': result.get('params'), 'parameters': result.get('parameters'),
                  'baseColour': result.get('baseColour'), 'regionColours': result.get('regionColours'),
                  'baseAppearance': result.get('appearance') or (style.get('catalogue') if style['kind'] != 'multiscroll' else None),
                  'uvFrames': {'source': source_frame, 'target': target_frame},
                  'templateEffect': style.get('effect'), 'effectName': style.get('effectName'),
                  'decalOverlay': result.get('decalOverlay'),
                  'seconds': round(time.time()-started, 2)}
        with self.lock:
            self.plans[plan_id] = {**record, '_pixels': result['pixels']}
            for stale in list(self.plans)[:-PLAN_LIMIT]:
                self.plans.pop(stale, None)
        return record

    def solve(self, source_model, target_model, source_metrics, target_metrics,
              source_actor, target_actor, options, projection, size):
        """Correspondence and raster for this model pair, reused across re-plans.

        Solving the surface correspondence is the slow part; changing the scroll
        convention or which layers move does not change it, so it is kept keyed
        by everything that actually affects it.
        """
        key = (source_actor.lower(), target_actor.lower(), int(options.get('lod', 0)),
               options.get('fit', 'box'), options.get('axes', 'xyz'), projection, size)
        with self.lock:
            hit = self._solved.get(key)
        if hit:
            return hit
        correspondence = T.Correspondence(source_model, target_model, source_metrics, target_metrics,
                                          fit=options.get('fit', 'box'), axes=options.get('axes', 'xyz'),
                                          projection=projection,
                                          progress=lambda f: self.report('Matching the two surfaces', 0.12 + f*0.3))
        raster = correspondence.rasterise(size, progress=lambda f: self.report('Laying the match into the texture', 0.42 + f*0.2))
        with self.lock:
            self._solved[key] = (correspondence, raster)
            for stale in list(self._solved)[:-SOLVE_LIMIT]:
                self._solved.pop(stale, None)
        return correspondence, raster

    def region_colours(self, parameters, source_textures, notes):
        """What each paint-mask region becomes under a cosmetic's base tints.

        Read from the SOURCE model's own paint mask, detail-select map and albedo,
        so the colours are the ones that model actually shows rather than a guess
        at which tint ramp belongs where.
        """
        packs = self.studio().packs

        def read(role, maximum=128):
            name = source_textures.get(role)
            if not name:
                return None
            try:
                return decode_dds(packs.read(name), maximum=maximum)
            except (ValueError, OSError):
                return None
        mask = read('paintmask')
        if not mask:
            notes.append('Part colours could not be split up: the source model has no paint mask, so nothing '
                         'says which part is which. Paint the target\'s own regions in Skin Maker instead.')
            return []
        rows = T.region_colours(parameters, mask, read('color'))
        used = [r for r in rows if r.get('on')]
        if used:
            notes.append('Part colours: '
                         + ', '.join(f'{r["region"]} {r["color"]} (tint ramp {r["ramp"]}, covering '
                                     f'{r["coverage"]*100:.0f}% of the source)' for r in used)
                         + '. Each is that ramp read at the region\'s own measured brightness. Which ramp drives '
                           'which region is not recorded anywhere the hub can read, so the pairing is a default: '
                           'click a colour in Skin Maker\'s paint row to change it.')
        else:
            notes.append('This cosmetic carries no base tint ramps, so it has no part colours to move.')
        return rows

    def _plan_multiscroll(self, style, raster, size, source_metrics, target_metrics, target_textures,
                          options, notes, source_actor, frames=(None, None), source_textures=None,
                          target_model=None, source_model=None):
        custom = style.get('sourceCustomTextures', ())
        passes = int(options.get('dilate', 4))
        projection = options.get('projection', 'surface')
        layers = options.get('layers', 'auto')
        ratio = T.scale_ratio(source_metrics, target_metrics)
        textures, pixels, renamed = [], {}, {}
        projected_roles = set()
        for role in T.TEXTURE_PARAMETERS:
            name = style['params'].get(role)
            if not name:
                continue
            short = basename(name)
            bound = T.model_bound(name, source_actor)
            if role in T.DIRECTIONAL_ROLES:
                if bound:
                    notes.append(f'{role} {short} looks model specific, but a flow map stores a direction per '
                                 f'texel and resampling it would move the vectors without rotating them. '
                                 f'It is kept as authored - check the flow direction on the target.')
                else:
                    notes.append(f'{role} {short} is a shared flow map; it is model independent and kept as is.')
                continue
            if layers == 'keep' or (layers == 'auto' and not bound):
                reason = 'forced to keep' if layers == 'keep' else 'a repeating texture, not artwork painted on the source model'
                notes.append(f'{role} {short} kept: {reason}. Its tiling is rescaled instead.')
                continue
            try:
                image = self.read_texture(name, custom)
            except (ValueError, OSError) as error:
                notes.append(f'{role} {short} could not be read ({error}); the original reference is kept and its '
                             f'layout is NOT corrected for the target.')
                continue
            if projection == 'tile':
                rgba = T.tile_texture(image, size, (max(1e-3, ratio), max(1e-3, ratio)), raster[3])
                notes.append(f'{role} {short} repeated {ratio:.2f}x across the target chart instead of being projected.')
            elif projection == 'channel' and target_textures.get('paintmask'):
                selector = T.parse_vector(style['params'].get('maskSelector', '1 1 1 0'))
                rgba = T.channel_mask(self.read_texture(target_textures['paintmask']), size, selector, raster)
                notes.append(f'{role} rebuilt from the target paint mask, using the channels maskSelector names.')
            elif projection == 'channel':
                notes.append(f'{role} {short} could not use the paint-mask route: the target has no paint mask. '
                             f'It was re-projected instead.')
                rgba = T.project_texture(image, raster, wrap=True, passes=passes)
            else:
                rgba = T.project_texture(image, raster, wrap=True, passes=passes,
                                         transform=T.layer_transform(style['params'], role))
                notes.append(f'{role} {short} re-projected from the source UV layout into the target\'s.')
            new_name = _generated_name(style.get('effect') or style.get('kind'), role, target_metrics)
            textures.append({'role': role, 'from': short, 'name': new_name, 'size': size})
            pixels[new_name] = rgba
            renamed[role] = new_name
            projected_roles.add(role)
        params, scale_notes = T.retarget_multiscroll(
            style['params'], source_metrics, target_metrics, options.get('scroll', 'cycles'), projected_roles,
            frames[0], frames[1], options.get('flow', 'auto'))
        params.update(renamed)
        notes.extend(scale_notes)
        if not textures:
            notes.append('Every layer of this finish is a repeating texture, so nothing had to be re-projected: '
                         'the transfer is the rescaled tiling alone.')
        appearance, parameters, baked, regions = style.get('appearance'), None, None, None
        overlay = {}
        if appearance and options.get('baseColours', True):
            notes.append(f'Base colours taken from the cosmetic this finish belongs to: {appearance["label"]} '
                         f'(shader group {appearance["shaderGroup"]}), matched on '
                         f'{", ".join(appearance["matchedOn"])}.')
            regions = self.region_colours(appearance['parameters'], source_textures or {}, notes)
            appearance = dict(appearance, ramps=T.ramp_swatches(appearance['parameters']))
            parameters, more, more_pixels, baked = self._appearance_colour(
                appearance['parameters'], {k: v['TEXTURE_DEFAULT'] for k, v in appearance['parameters'].items()
                                           if v.get('TEXTURE_DEFAULT')},
                raster, size, source_metrics, target_metrics, target_textures,
                dict(options, bakeColour=options.get('bakeColour', False)), notes, appearance['label'],
                target_model, regions, source_model, overlay)
            textures.extend(more)
            pixels.update(more_pixels)
        elif appearance:
            notes.append(f'Base colours NOT moved: {appearance["label"]} carries them and "Move base colours" is off, '
                         f'so the target keeps its own colours under the animated finish.')
        else:
            notes.append('No cosmetic could be matched to this finish, so only the animated layer moves. '
                         'The target keeps its own base colours; transfer a cosmetic variant separately to recolour it.')
        regions = _exclusive(regions, baked, notes)
        return {'params': params, 'textures': textures, 'pixels': pixels, 'parameters': parameters,
                'baseColour': baked, 'regionColours': regions, 'notes': [], 'decalOverlay': overlay or None,
                'appearance': {k: v for k, v in (appearance or {}).items() if k != 'parameters'} or None}

    def _appearance_colour(self, parameters, source_textures, raster, size, source_metrics, target_metrics,
                           target_textures, options, notes, label, target_model=None, region_hint=None,
                           source_model=None, overlay=None):
        """Re-project a shader group's layers and bake a colour map in target UV space.

        The base colours of a real skin are a native shader group, not the animated
        material, which is why a finish moved on its own arrives flat. Composing the
        group against the TARGET's own base colour keeps that model's wear, panel
        lines and ambient shading and gives it the skin's part colours.
        """
        studio = self.studio()
        # Keep the placement before retargeting resets it: a decal laid out in the
        # decal UV set keeps its placement, because the target is unwrapped for
        # decals on the same convention. Only a decal being carried through the
        # texture UVs has to have its placement neutralised.
        placement = {k: dict(v) for k, v in (parameters or {}).items()}
        parameters, scale_notes = T.retarget_appearance(parameters, source_metrics, target_metrics)
        notes.extend(scale_notes)
        passes = int(options.get('dilate', 16))
        textures, pixels, projected = [], {}, {}
        fitted_mask = False
        for semantic in ('PatternTintMask', 'DecalTint'):
            name = source_textures.get(semantic)
            if not name:
                continue
            if basename(name).lower() in T.NEUTRAL_TEXTURES:
                # a blank layer (white.dds) looks the same on every model
                continue
            try:
                image = self.read_texture(name)
            except (ValueError, OSError) as error:
                notes.append(f'{semantic} {basename(name)} could not be read ({error}); it is left pointing at the original.')
                continue
            if (semantic == 'DecalTint' and target_model is not None and source_model is not None
                    and is_planar_decal(placement)):
                # A logo the game projects through the model (Unicorn, Ninja, Mr Grimmz)
                # stays LIVE: painting it into the colour map merges the two sides on a
                # model whose sides share texels. Only its placement is refitted, and the
                # game - or the preview - draws it on both sides, the far one mirrored.
                try:
                    fitted, fit = fit_planar_decal(placement, source_model, target_model, image)
                except ValueError as error:
                    notes.append(f'DecalTint {basename(name)}: {error}; it is left out.')
                    continue
                for key, row in fitted.items():
                    if key.startswith(('DecalTint', 'ShowDecalTint', 'DecalMainUV', 'PunchThrough')):
                        parameters[key] = dict(row)
                parameters['DecalTint'] = dict(parameters.get('DecalTint') or {}, TEXTURE_DEFAULT=basename(name))
                parameters['ShowDecalTint'] = dict(parameters.get('ShowDecalTint') or {}, BOOLEAN_DEFAULT=True)
                if overlay is not None:
                    overlay.update(texture=basename(name),
                                   parameters={k: v for k, v in parameters.items()
                                               if k.startswith(('DecalTint', 'ShowDecalTint', 'DecalMainUV', 'PunchThrough'))},
                                   fit=fit)
                cov = fit.get('coverage') or {}
                notes.append(f'DecalTint {basename(name)} kept as a live logo, the way the game draws it: projected '
                             f'through the gun so it shows on both sides, the far side mirrored. Refitted to this gun '
                             f'at {fit["scale"]:.2f}x, {fit["fractionFromStock"]:.0%} of the way from the stock'
                             + (f'; {cov["target"]:.0%} of it lands on the gun (source {cov["source"]:.0%})' if cov else '')
                             + ('; shrunk/moved to stay on the body' if fit.get('fittedToBody') else '')
                             + ('; mirrored along the gun, which runs the other way' if fit.get('mirroredAlongGun') else '')
                             + '. It is not painted into the colour map.')
                continue
            through_decal_uvs = (semantic == 'DecalTint' and target_model is not None
                                 and uses_decal_uv_set(placement))
            if through_decal_uvs:
                try:
                    rgba = decal_through_uv1(target_model, image, size, placement)
                except ValueError as error:
                    notes.append(f'DecalTint not placed: {error}')
                    continue
                # Only keep it if it actually drew something. The placement
                # convention these parameters use is not fully pinned down, and a
                # decal layer that comes out empty is worse than the older, rougher
                # projection - so that is what it falls back to.
                covered = sum(1 for at in range(3, len(rgba), 4) if rgba[at]) / max(1, size*size)
                carried = False
                if covered < 0.002 and source_model is not None:
                    # The skin's placement addresses the decal unwrap of the model it
                    # was authored on. A different model's decal unwrap need not pass
                    # through that spot at all - the Patriotic AR-15's decal sits at
                    # u 1.08..1.53, and the M16A4's second UVs stop at u 1.0 - so the
                    # game itself would show no decal there. What can be carried is
                    # the decal as it truly lies on the SOURCE: placed through the
                    # source's own second UVs into its texture layout, then moved
                    # across by surface. The old fallback drew it in the texture UVs
                    # with parameters that never addressed them, which smeared it over
                    # the whole gun and buried the base tints underneath.
                    try:
                        by_position = decal_by_position(source_model, target_model, image, size, placement)
                    except ValueError:
                        by_position = None
                    if by_position:
                        rgba = by_position
                        carried = True
                        notes.append(f"DecalTint {basename(name)}: the target's decal unwrap does not pass under this "
                                     "skin's placement, so the decal was laid on the target where it sits on the "
                                     "source - by position along and up the gun - at the skin's own size and angle.")
                    else:
                        try:
                            on_source = decal_through_uv1(source_model, image, size, placement)
                        except ValueError:
                            on_source = None
                        if on_source and any(on_source[3::4]):
                            rgba = T.project_texture((size, size, on_source), raster, wrap=False, passes=0)
                            carried = True
                            notes.append(f"DecalTint {basename(name)}: taken as it lies on the source model and "
                                         "carried across by surface, because its position could not be fitted.")
                if not carried:
                    if covered < 0.002:
                        notes.append(f'DecalTint {basename(name)} lands nowhere on this model and could not be '
                                     'carried from the source, so this skin arrives without its decal.')
                    else:
                        has_own = any(m.uvs1 for m in target_model.meshes)
                        where = "own decal UV set" if has_own else "texture UVs, which is all it has"
                        notes.append(f"DecalTint {basename(name)} placed through the target's {where}, at the "
                                     "skin's own scale, rotation and offset - no surface match needed.")
            if not through_decal_uvs:
                if semantic == 'DecalTint':
                    try:
                        placed = decal_in_source_uv(image, size, parameters)
                    except ValueError as error:
                        notes.append(f'DecalTint not projected: {error}')
                        continue
                    source_image = (size, size, placed)
                else:
                    source_image = image
                if (semantic == 'PatternTintMask' and options.get('projection') == 'channel'
                        and target_model is not None and source_model is not None and options.get('_pair')):
                    rgba = self._fit_mask(image, source_model, target_model, source_metrics, target_metrics,
                                          size, options, notes)
                    fitted_mask = True
                else:
                    rgba = T.project_texture(source_image, raster, wrap=(semantic != 'DecalTint'), passes=passes)
            new_name = _generated_name(label, semantic, target_metrics)
            textures.append({'role': semantic, 'from': basename(name), 'name': new_name, 'size': size})
            pixels[new_name] = rgba
            projected[semantic] = (size, size, rgba)
            parameters.setdefault(semantic, {})['TEXTURE_DEFAULT'] = new_name
            if not through_decal_uvs:
                notes.append(f'{semantic} {basename(name)} re-projected into the target UV layout.')
        baked = None
        if options.get('bakeColour', True):
            colour = target_textures.get('color')
            if not colour:
                notes.append('No baked colour map: the target has no verified base colour texture.')
            else:
                width, height, base = decode_dds(studio.packs.read(colour), maximum=size)
                maps = dict(projected)
                tiling = source_textures.get('TilingTint')
                if tiling and studio.packs.find(tiling):
                    try:
                        maps['TilingTint'] = decode_dds(studio.packs.read(tiling), maximum=size)
                    except ValueError:
                        pass
                # The tiling layer is where a skin's repeating artwork lives - the
                # Patriotic AR-15's star field is DiagonalStars_01_TT - and the game
                # lays it over the model through the second UVs or tri-planar in
                # model space, masked by the normal map's blue channel. Handing the
                # compositor the raw tile made it repeat in plain texture-UV space
                # instead, so a transferred skin arrived with its stripes but without
                # its stars. Placing it on the target mesh with the same projection
                # the native path uses needs no surface match at all: it is what the
                # game itself would do with this shader group on that model.
                if target_model is not None and 'TilingTint' in maps:
                    from asset_studio.tint_projection import project_layers
                    switched = dict(placement, ShowTilingTint={'BOOLEAN_DEFAULT': True})
                    placed = bytearray(width*height*4)
                    for number, mesh in enumerate(target_model.meshes):
                        self.report('Placing the tiling pattern on this model',
                                    0.72 + 0.06*number/max(1, len(target_model.meshes)))
                        layer = project_layers(mesh, {'TilingTint': maps['TilingTint']}, switched,
                                               width, height).get('TilingTint')
                        if not layer:
                            continue
                        for at in range(0, len(placed), 4):
                            if layer[2][at+3]:
                                placed[at:at+4] = layer[2][at:at+4]
                    if any(placed[3::4]):
                        maps['TilingTint'] = (width, height, placed)
                        # Every layer in `maps` is now in the target's texture space,
                        # so the compositor samples them directly rather than placing
                        # them a second time.
                        maps['ProjectedLayers'] = True
                        notes.append(f'TilingTint {basename(tiling)} placed on the target through its own second UVs '
                                     'or tri-planar projection, as the game would place it.')
                # A decal in `projected` is already in the target's texture space too,
                # so with no raw tile left in play it must not be placed a second time.
                if projected and not maps.get('ProjectedLayers') and 'TilingTint' not in maps:
                    maps['ProjectedLayers'] = True
                detail = next((n for n in (target_textures.get('detail'),) if n), None)
                detail_image = None
                if detail:
                    try:
                        detail_image = decode_dds(studio.packs.read(detail), maximum=size)
                    except (ValueError, OSError):
                        detail_image = None
                # Native tint ownership is encoded by the normal map's red channel.
                normal = target_textures.get('normal')
                if normal:
                    maps['NormalControls'] = decode_dds(studio.packs.read(normal), maximum=size)
                ramps = tuple((row.get('ramp') or 'A') for row in (region_hint or ())) or ('A', 'B', 'B')
                if len(ramps) < 3:
                    ramps = (ramps + ('A', 'B', 'B'))[:3]
                fitted = fitted_mask and 'PatternTintMask' in maps
                self.report('Baking the colour map', 0.78)
                data, bake_notes = compose(width, height, base, parameters, maps, detail_image, ramps,
                                           mask_owns=fitted,
                                           progress=lambda f: self.report('Baking the colour map', 0.78 + f*0.18))
                if fitted:
                    notes.append('Base colours follow the fitted part regions (' + ', '.join(
                        f'{"RGB"[k]} ramp {ramps[k]}' for k in range(3)) + '), as the skin reads on its own '
                        'model; parts outside every region keep the ramp this model assigns them.')
                baked = _generated_name(label, 'Colour', target_metrics)
                textures.append({'role': 'color', 'from': basename(colour), 'name': baked,
                                 'size': width, 'height': height, 'baked': True})
                pixels[baked] = bytearray(_png_rgba(data, width, height))
                notes.extend(bake_notes)
                notes.append(f'Baked a target-space colour map from {basename(colour)}: the target keeps its own '
                             f'wear, panel lines and ambient shading, and takes the skin\'s part colours.')
        return parameters, textures, pixels, baked

    def _part_match(self, source_model, target_model, options, size):
        """Which source parts each target part is most like.

        Copying texels across either chops the artwork up (surface match on a
        different shape) or scrambles it (sampling at the target's own UVs, which
        only works for models sharing one layout), and a surface match votes by
        position alone - the pump shotgun's long thin barrel landed on the
        AR-15's fat white handguard while the AR-15's own barrel is pink.

        So parts are matched as parts: every piece of both models is described
        by where it sits along, up and across the model and how thick and long
        it is, and each target piece is paired with the few source pieces most
        like it - barrel to barrel, stock to stock, grip to grip. Returns the
        source pieces, the target's part-index map and the weighted pairs.
        """
        from asset_studio import paintmask
        from skinmaker import is_worn
        source_actor, target_actor = options['_pair']
        key = (source_actor, target_actor, size)
        cache = self.__dict__.setdefault('_part_matches', {})
        if key in cache:
            return cache[key]
        self.report('Matching the parts of both models', 0.68)
        source_groups = paintmask.group_parts(source_model, paintmask.MAX_REGIONS,
                                              organic=is_worn(source_actor))[0]
        source_frame, target_frame = _model_frame(source_model), _model_frame(target_model)
        source_shapes = [_part_shape(source_model, g, source_frame) for g in source_groups]
        source_areas = [sum(i['uvArea'] for i in g) for g in source_groups]
        grouped, totals, regions, asked, islands, axis, basis = paintmask.group_parts(
            target_model, paintmask.MAX_REGIONS, organic=is_worn(target_actor))
        index = paintmask._draw(target_model, size, grouped, totals, regions, asked, islands, axis, basis)[3]
        pairs = {}
        for number, group in enumerate(grouped, 1):
            shape = _part_shape(target_model, group, target_frame)
            ranked = sorted(range(len(source_groups)),
                            key=lambda i: _shape_distance(shape, source_shapes[i]))[:4]
            pairs[number] = [(i, max(source_areas[i], 1e-9) ** 0.5
                              / (_shape_distance(shape, source_shapes[i]) + 0.03) ** 2) for i in ranked]
        match = (source_groups, index, pairs)
        if len(cache) > 8:
            cache.clear()
        cache[key] = match
        return match

    @staticmethod
    def _part_means(image, model, groups):
        """The mean RGBA each part of a model wears in `image`, read at its own UVs."""
        w, h, data = image
        means = []
        for group in groups:
            colour, weight = [0.0, 0.0, 0.0, 0.0], 0.0
            for island in group:
                mesh = model.meshes[island.get('mesh', 0)]
                if not mesh.uvs:
                    continue
                for tri in island['triangles']:
                    uv = [mesh.uvs[j] if j < len(mesh.uvs) else (0.0, 0.0) for j in tri]
                    area = abs((uv[1][0]-uv[0][0])*(uv[2][1]-uv[0][1])
                               - (uv[2][0]-uv[0][0])*(uv[1][1]-uv[0][1])) + 1e-9
                    # the centroid and each corner pulled inwards, so a thin strip still reads its own texels
                    samples = [((uv[0][0]+uv[1][0]+uv[2][0])/3, (uv[0][1]+uv[1][1]+uv[2][1])/3)]
                    samples += [((2*uv[k][0]+uv[(k+1) % 3][0]+uv[(k+2) % 3][0])/4,
                                 (2*uv[k][1]+uv[(k+1) % 3][1]+uv[(k+2) % 3][1])/4) for k in range(3)]
                    for u, v in samples:
                        o = ((int((v % 1.0)*h) % h)*w + int((u % 1.0)*w) % w)*4
                        for k in range(4):
                            colour[k] += data[o+k]*area
                        weight += area
            means.append([c/weight for c in colour] if weight else None)
        return means

    def _fit_parts(self, image, source_model, target_model, size, options, snap):
        """`image` (in the source's UVs) carried onto the target part by part: each
        target part is filled with `snap(mean)` of what its matched source parts
        wear. Texels outside every part are left transparent."""
        source_groups, index, pairs = self._part_match(source_model, target_model, options, size)
        means = self._part_means(image, source_model, source_groups)
        fills = {}
        for number, ranked in pairs.items():
            vote, total = [0.0, 0.0, 0.0, 0.0], 0.0
            for i, weight in ranked:
                if means[i] is None:
                    continue
                for k in range(4):
                    vote[k] += means[i][k]*weight
                total += weight
            if total:
                fills[number] = bytes(snap([v/total for v in vote]))
        count = size*size
        out = bytearray(count*4)
        for at in range(count):
            fill = fills.get(index[at*4] + 256*index[at*4+1])
            if fill:
                out[at*4:at*4+4] = fill
        return out, fills

    def _fit_mask(self, image, source_model, target_model, source_metrics, target_metrics, size, options, notes):
        """The skin's colour regions laid onto the TARGET's own parts, one region
        per part, so the edges are the target's own part edges."""
        self.report('Filling each part with its colour region', 0.64)

        def one_region(mean):
            strongest = max(range(3), key=lambda k: mean[k])
            rgb = [0, 0, 0]
            if mean[strongest] >= 40:
                rgb[strongest] = 255
            return (*rgb, int(mean[3]))
        out, fills = self._fit_parts(image, source_model, target_model, size, options, one_region)
        notes.append(f'Part colours fitted to the target: each of its {len(fills)} pieces takes the colour region '
                     'worn by the most similar part of the source (by place along the gun, height, thickness and '
                     "length), so a barrel takes the barrel's colour and colours follow this model's own part edges.")
        count = size*size
        return T.dilate(size, out, bytearray(1 if out[i*4+3] or any(out[i*4:i*4+3]) else 0 for i in range(count)), 16)

    def _plan_appearance(self, style, raster, size, source_metrics, target_metrics, target_textures, options,
                         notes, source_textures=None, target_model=None, source_model=None):
        label = (style.get('catalogue') or {}).get('displayName') or 'appearance'
        overlay = {}
        regions = self.region_colours(style['parameters'], source_textures or {}, notes) \
            if options.get('baseColours', True) else None
        parameters, textures, pixels, baked = self._appearance_colour(
            style['parameters'], style['textures'], raster, size, source_metrics, target_metrics,
            target_textures, options, notes, label, target_model, regions, source_model, overlay)
        regions = _exclusive(regions, baked, notes)
        return {'parameters': parameters, 'textures': textures, 'pixels': pixels,
                'baseColour': baked, 'regionColours': regions, 'notes': [], 'decalOverlay': overlay or None,
                'appearance': dict(style.get('catalogue') or {}, ramps=T.ramp_swatches(style['parameters']))}

    # ------------------------------------------------------------ outputs
    def preview(self, plan_id, name, view='rgb'):
        """A generated map as PNG. 'rgb' and 'alpha' show the channels opaquely -
        a mask is mostly transparent, so a straight RGBA preview reads as blank -
        and 'over' composites it on the target's own colour map."""
        if view not in PREVIEW_VIEWS:
            raise ValueError(f'View must be one of {", ".join(PREVIEW_VIEWS)}')
        with self.lock:
            plan = self.plans.get(plan_id)
        if not plan:
            raise ValueError('That transfer plan has expired; run the analysis again')
        entry = next((t for t in plan['textures'] if t['name'] == name), None)
        if not entry:
            raise ValueError('Unknown texture in this plan')
        pixels = plan['_pixels'][name]
        width = entry.get('size')
        height = entry.get('height', width)
        if view == 'alpha':
            out = bytearray(width*height*4)
            for at in range(width*height):
                value = pixels[at*4+3]
                out[at*4:at*4+4] = bytes((value, value, value, 255))
        elif view == 'over':
            colour = plan['targetTextures'].get('color')
            if not colour:
                raise ValueError('The target has no base colour texture to composite over')
            base_w, base_h, base = decode_dds(self.studio().packs.read(colour), maximum=max(width, height))
            tint = T.parse_vector((plan.get('params') or {}).get('tint1', '1 1 1 1'))
            out = bytearray(base_w*base_h*4)
            for y in range(base_h):
                for x in range(base_w):
                    at = (y*base_w+x)*4
                    layer = T.sample_bilinear((width, height, pixels), (x+.5)/base_w, (y+.5)/base_h, False)
                    weight = max(layer[:3])/255
                    out[at:at+4] = bytes(
                        [min(255, int(base[at+k]*(1-weight) + 255*tint[k]*weight)) for k in range(3)] + [255])
            return png(base_w, base_h, out)
        else:
            out = bytearray(pixels)
            out[3::4] = bytes([255])*(width*height)
        return png(width, height, out)

    def draft(self, plan_id, overrides=None):
        """Turn a plan into an ordinary Skin Maker draft and save it."""
        with self.lock:
            plan = self.plans.get(plan_id)
        if not plan:
            raise ValueError('That transfer plan has expired; run the analysis again')
        overrides = overrides or {}
        if plan['kind'] != 'multiscroll' and not (plan.get('baseColour')
                                                 or any(r.get('on') for r in (plan.get('regionColours') or []))):
            raise ValueError('This cosmetic produced neither part colours nor a baked colour map, so there is '
                             'nothing for Skin Maker to show. Turn on "Base colours" or "Bake colour map", or '
                             'use Download transfer package for the shader parameters.')
        skins = self.bridge.skins
        base_item = overrides.get('base_item')
        if base_item is None:
            base_item = self.guess_target_item(plan['targetActor'])
        custom = [T.encoded_texture(t['name'], t['size'], plan['_pixels'][t['name']], t.get('height'))
                  for t in plan['textures']]
        skin = {'name': overrides.get('name') or f'{plan["label"]} on {re.sub(r"\.adr$", "", plan["targetActor"], flags=re.I)}',
                'base_item': base_item, 'actor': plan['targetActor'],
                'template_effect': plan['templateEffect'], 'params': plan['params'] or {},
                'base_color': plan.get('baseColour'),
                'custom_textures': custom, 'as_skin_class': False,
                # a logo the game projects through the model, kept live and refitted
                'decal_overlay': plan.get('decalOverlay'),
                'region_colors': [{'on': bool(r.get('on')), 'color': r['color'], 'region': r.get('region'),
                                   'ramp': r.get('ramp'), 'coverage': r.get('coverage')}
                                  for r in (plan.get('regionColours') or [])],
                'transfer': {'planId': plan['id'], 'sourceActor': plan['sourceActor'],
                             'targetActor': plan['targetActor'], 'options': plan['options'],
                             'report': plan['report'], 'correspondence': plan['correspondence'],
                             'sourceUvPerMetre': plan['sourceMetrics']['uvPerMetre'],
                             'targetUvPerMetre': plan['targetMetrics']['uvPerMetre'],
                             'baseAppearance': plan.get('baseAppearance'),
                             'appearanceParameters': plan.get('parameters'),
                             'generatedTextures': plan['textures'], 'notes': plan['notes'],
                             'inGameValidated': False}}
        if base_item is None:
            skin['asset_only'] = True
        return skins.upsert_skin(skin)

    def guess_target_item(self, actor):
        """The client item this actor belongs to, if the installed tables name one.

        Weapons mostly leave MODEL_NAME empty, so the declared link is tried
        first, then Skin Maker's own icon-family resolution run backwards, then
        a catalogue cosmetic that already maps an item to this model. When none
        of the three finds anything the transfer is asset-only, which is the
        normal case for vehicles and recovered wearables.
        """
        skins = self.bridge.skins
        tables = skins.tables()
        stem = re.sub(r'\.adr$', '', basename(actor), flags=re.I).lower()
        alternatives = {stem, re.sub(r'_3p$', '', stem), stem + '_3p'}
        for item_id, line in tables['items'].items():
            row = dict(zip(tables['icols'], line.split('^')))
            model = re.sub(r'\.adr$', '', basename(row.get('MODEL_NAME', '')), flags=re.I).lower()
            if model and model in alternatives:
                return item_id
        for weapon in skins.weapons():
            try:
                guess = skins.guess_actor(weapon['item_id'])
            except (KeyError, ValueError):
                continue
            if guess and re.sub(r'\.adr$', '', basename(guess), flags=re.I).lower() in alternatives:
                return weapon['item_id']
        for row in self.studio().catalog:
            if row.get('kind') == 'skin' and row.get('itemId') and not row.get('legacyNotes') and not row.get('vehicle') \
                    and re.sub(r'\.adr$', '', row['name'], flags=re.I).lower() in alternatives:
                return row['itemId']
        return None

    def package(self, plan_id):
        """A self-contained folder of everything the transfer produced."""
        with self.lock:
            plan = self.plans.get(plan_id)
        if not plan:
            raise ValueError('That transfer plan has expired; run the analysis again')
        studio = self.studio()
        identifier, directory = studio.new_project(f'transfer-{plan["id"]}')
        maps = directory/'maps'
        maps.mkdir()
        for entry in plan['textures']:
            width = entry.get('size')
            height = entry.get('height', width)
            (maps/(re.sub(r'\.dds$', '', entry['name'], flags=re.I)+'.png')).write_bytes(
                png(width, height, plan['_pixels'][entry['name']]))
        manifest = {k: v for k, v in plan.items() if not k.startswith('_')}
        manifest['kindOfOutput'] = ('Multiscroll material effect parameters plus re-projected layer maps'
                                    if plan['kind'] == 'multiscroll' else
                                    'Native shader parameter group plus re-projected layer maps and a baked colour map')
        (directory/'transfer.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        return studio.finish_project(identifier, directory, manifest)


def _exclusive(regions, baked, notes):
    """Part colours and a baked colour map both colour the model, so only one is
    switched on; the other is kept in the draft a click away."""
    if not regions or not baked:
        return regions
    for row in regions:
        row['on'] = False
    notes.append('Part colours are kept but switched off, because the baked colour map already carries them. '
                 'Tick a region in Skin Maker to use the flat colours instead.')
    return regions


def _generated_name(label, role, target_metrics):
    """A stable name: the same transfer re-run produces the same filename, so a
    rebuilt draft replaces its texture instead of accumulating orphans."""
    stem = re.sub(r'[^A-Za-z0-9]+', '', str(label or 'Skin'))[:40]
    seed = f'{stem}|{role}|{target_metrics["uvPerMetre"]:.6f}|{target_metrics["worldArea"]:.6f}'
    digest = hashlib.sha256(seed.encode()).hexdigest()[:6]
    return f'Xfer_{stem}_{role}_{digest}.dds'


def _png_rgba(data, width, height):
    """compose() hands back a PNG; the draft path wants raw pixels again."""
    import zlib
    at = 8
    pixels = b''
    while at < len(data):
        length, kind = struct.unpack_from('>I4s', data, at)
        if kind == b'IDAT':
            pixels += data[at+8:at+8+length]
        at += 12 + length
    raw = zlib.decompress(pixels)
    stride = width*4
    return b''.join(raw[y*(stride+1)+1:(y+1)*(stride+1)] for y in range(height))


def _rounded(metrics):
    out = {}
    for key, value in metrics.items():
        if isinstance(value, float):
            out[key] = round(value, 6)
        elif isinstance(value, list) and value and isinstance(value[0], float):
            out[key] = [round(v, 6) for v in value]
        elif key == 'meshes':
            out[key] = [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in row.items()} for row in value]
        else:
            out[key] = value
    return out


def _model_frame(model):
    """Bounding box of a model with its axes ordered longest, middle, shortest -
    along the gun, up it and across it for a weapon."""
    points = [p for mesh in model.meshes for p in mesh.positions]
    if not points:
        return [0, 1, 2], [0.0]*3, [1.0]*3
    lows = [min(p[k] for p in points) for k in range(3)]
    highs = [max(p[k] for p in points) for k in range(3)]
    order = sorted(range(3), key=lambda k: -(highs[k]-lows[k]))
    return order, lows, [max(1e-6, highs[k]-lows[k]) for k in range(3)]


def _part_shape(model, group, frame):
    """Where a part sits and what it looks like, relative to its whole model:
    (along, up, across, thickness, length), all 0..1."""
    order, lows, extents = frame
    lo, hi = [float('inf')]*3, [float('-inf')]*3
    for island in group:
        positions = model.meshes[island.get('mesh', 0)].positions
        for tri in island['triangles']:
            for j in tri:
                p = positions[j]
                for k in range(3):
                    if p[k] < lo[k]:
                        lo[k] = p[k]
                    if p[k] > hi[k]:
                        hi[k] = p[k]
    if lo[0] == float('inf'):
        return (0.5, 0.5, 0.5, 0.0, 0.0)
    along, up, across = order
    centre = [((lo[k]+hi[k])/2 - lows[k])/extents[k] for k in range(3)]
    thickness = max(hi[up]-lo[up], hi[across]-lo[across]) / extents[up]
    return (centre[along], centre[up], centre[across], thickness, (hi[along]-lo[along])/extents[along])


def _shape_distance(a, b):
    # thickness is what tells a barrel from the handguard around it, so it weighs
    # nearly as much as position along the gun; sqrt keeps thin parts apart
    return (abs(a[0]-b[0]) + 0.6*abs(a[1]-b[1]) + 0.2*abs(a[2]-b[2])
            + 0.9*abs(a[3]**0.5 - b[3]**0.5) + 0.3*abs(a[4]-b[4]))
