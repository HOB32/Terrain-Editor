"""Move a skin from the model it was authored on to a different model.

Two things change when a skin crosses models, and both are measured from the
meshes rather than guessed:

* the **UV layout** - a mask or decal authored in the shotgun's UV charts means
  nothing in the ATV's charts, so the layer textures are re-projected through a
  surface correspondence into the target's own UV space;
* the **size of a UV unit** - the riot shotgun packs 1.55 UV units per metre of
  surface, the ATV 0.29, so a pattern copied verbatim would appear 5.3x larger
  on the ATV. Every UV-rate parameter is rescaled by the measured ratio.

Nothing here writes to the installed packs, and nothing invents a texture: a
layer that has no usable source is reported, not fabricated.
"""
import array
import math
import re

from .packs import basename

# Multiscroll tiling terms. Rescaling one by the texel-density ratio keeps a
# REPEATING texture the same physical size; a texture that was painted onto one
# specific model is re-projected instead, and then its tiling term is carried
# unchanged because the projection has already put the artwork where it belongs.
PATTERN_TILING = 'uvTiling'
# The first two components of maskScaleOffset behave as an extra tiling term
# (nine shipped skins ship 0,0,0,0 with a real mask, so zero is neutral and
# rescaling leaves it neutral); the last two are offsets, carried unchanged.
MASK_TRANSFORM = 'maskScaleOffset'
TEXTURE_PARAMETERS = ('patternTexture', 'patternTexture2', 'maskTexture', 'flowTexture')
# A flow map stores a direction per texel. Resampling it into another layout
# moves the vectors without rotating them, so flow is never re-projected.
DIRECTIONAL_ROLES = ('flowTexture',)
# Names that are neutral placeholders rather than artwork.
NEUTRAL_TEXTURES = ('white.dds', 'white_mask.dds', 'white_square.dds', 'no_flow.dds', 'grey.dds', 'black.dds')
# Words that appear across whole families of actors and therefore identify
# nothing: matching on them would call every shared texture model specific.
STOP_TOKENS = {'weapons', 'weapon', 'survivor', 'suvivor', 'common', 'vehicle', 'vehicles',
               'material', 'mask', 'adr', 'dds', 'lod0', 'base', 'props', 'prop', '3p', '1p',
               'head', 'chest', 'legs', 'feet', 'hands', 'back', 'face', 'eyes', 'hair', 'body',
               'male', 'female', 'helmet', 'shirt', 'jacket', 'boots', 'gloves', 'pants', 'shorts',
               'hat', 'cap', 'vest', 'armor', 'armour', 'backpack', 'attachments', 'destroyed',
               'proxy', 'parts', 'wear', 'icon', 'skin'}
MIN_TOKEN = 4

AXIS_INDEX = {'x': 0, 'y': 1, 'z': 2}
PROJECTIONS = ('surface', 'uv', 'tile', 'channel')
FITS = ('box', 'uniform', 'parts')
SCROLL_CONVENTIONS = ('cycles', 'uv')
FLOW_MODES = ('auto', 'keep', 'flip-u', 'flip-v', 'swap', 'reverse')
MAX_MAP = 2048


# ---------------------------------------------------------------- measurement
def surface_metrics(model):
    """Measured world area, UV area and texel density for a parsed DME.

    uvPerMetre is sqrt(uv area / world area): the number of UV units one metre
    of surface spans. It is the only honest way to compare pattern scale across
    two models, because bounding boxes ignore how the charts were packed.
    """
    world = uv = 0.0
    degenerate = 0
    triangles = 0
    per_mesh = []
    for mesh in model.meshes:
        positions, uvs, indices = mesh.positions, mesh.uvs, mesh.indices
        mesh_world = mesh_uv = 0.0
        for i in range(0, len(indices), 3):
            a, b, c = indices[i], indices[i+1], indices[i+2]
            e1 = [positions[b][k] - positions[a][k] for k in range(3)]
            e2 = [positions[c][k] - positions[a][k] for k in range(3)]
            nx = e1[1]*e2[2] - e1[2]*e2[1]
            ny = e1[2]*e2[0] - e1[0]*e2[2]
            nz = e1[0]*e2[1] - e1[1]*e2[0]
            area = 0.5 * math.sqrt(nx*nx + ny*ny + nz*nz)
            span = 0.5 * abs((uvs[b][0]-uvs[a][0]) * (uvs[c][1]-uvs[a][1])
                             - (uvs[c][0]-uvs[a][0]) * (uvs[b][1]-uvs[a][1]))
            mesh_world += area
            mesh_uv += span
            triangles += 1
            if span <= 1e-12 and area > 1e-12:
                degenerate += 1
        world += mesh_world
        uv += mesh_uv
        per_mesh.append({'worldArea': mesh_world, 'uvArea': mesh_uv, 'vertices': len(positions),
                         'triangles': len(indices)//3, 'layout': mesh.layout})
    if world <= 0:
        raise ValueError('Model has no surface area to measure')
    if uv <= 0:
        raise ValueError('Model has no usable UV coordinates; this skin cannot be projected onto it')
    low = model.bounds[:3]
    high = model.bounds[3:]
    return {'worldArea': world, 'uvArea': uv, 'uvPerMetre': math.sqrt(uv/world),
            'metresPerUv': math.sqrt(world/uv), 'bounds': list(model.bounds),
            'extent': [high[i]-low[i] for i in range(3)], 'triangles': triangles,
            'degenerateUvTriangles': degenerate, 'meshes': per_mesh,
            'skinned': model.skinned, 'textures': [basename(t) for t in model.textures]}


def scale_ratio(source, target):
    """UV units per metre on the source divided by the same on the target."""
    return source['uvPerMetre'] / target['uvPerMetre']


def name_tokens(name):
    """Identifying words in an asset filename, minus the words its family shares.

    Both the digit-suffixed and letters-only forms are kept, so PumpShotgun01 in
    an actor name still recognises PumpShotgun in a texture name.
    """
    stem = re.sub(r'\.(adr|dme|dds)$', '', basename(name), flags=re.I)
    tokens = set()
    for part in re.split(r'[_\W]+', stem):
        for token in re.findall(r'[A-Za-z]+\d*', part) + re.findall(r'[A-Za-z]+', part) + [part]:
            token = token.lower()
            if len(token) >= MIN_TOKEN and re.search(r'[a-z]', token) and token not in STOP_TOKENS:
                tokens.add(token)
    return tokens


def model_bound(texture, source_actor):
    """Was this texture painted for one specific model?

    The decision is evidence-based rather than a guess: a layer whose filename
    carries an identifying word from the actor it was authored on (RiotShotgun in
    Material_Mask_RiotShotgun_Imperial, on Weapons_RiotShotgun_3P) addresses that
    model's UV charts and has to be re-projected. Anything else - Material_Alien_01,
    FlowMap_02 - is a repeating texture that is correct on any model once its
    tiling is rescaled.
    """
    if not texture or basename(texture).lower() in NEUTRAL_TEXTURES:
        return False
    actor = name_tokens(source_actor)
    return any(a == t or (len(t) >= MIN_TOKEN and t in a) or (len(a) >= MIN_TOKEN and a in t)
               for t in name_tokens(texture) for a in actor)


def uv_frame(model, metrics):
    """How the UV axes lie on the model, measured from the mesh.

    Returns the 2x2 matrix that turns a UV rate into a rate along the model's
    two longest bounding-box axes, area-weighted over every triangle. Two guns
    can have opposite conventions - on the riot shotgun +V runs down the barrel,
    on the pump shotgun +U does - so a scroll copied by its numbers alone
    animates across one model and along the other.
    """
    extent = metrics['extent']
    order = sorted(range(3), key=lambda k: -extent[k])
    along, across = order[0], order[1]
    acc = [0.0, 0.0, 0.0, 0.0]
    total = 0.0
    for mesh in model.meshes:
        positions, uvs, indices = mesh.positions, mesh.uvs, mesh.indices
        for i in range(0, len(indices), 3):
            a, b, c = indices[i], indices[i+1], indices[i+2]
            e1 = [positions[b][k]-positions[a][k] for k in range(3)]
            e2 = [positions[c][k]-positions[a][k] for k in range(3)]
            du1, dv1 = uvs[b][0]-uvs[a][0], uvs[b][1]-uvs[a][1]
            du2, dv2 = uvs[c][0]-uvs[a][0], uvs[c][1]-uvs[a][1]
            determinant = du1*dv2 - du2*dv1
            if abs(determinant) < 1e-12:
                continue
            weight = abs(determinant)
            for index, axis in ((0, along), (1, across)):
                acc[index] += (dv2*e1[axis] - dv1*e2[axis])/determinant * weight
                acc[index+2] += (-du2*e1[axis] + du1*e2[axis])/determinant * weight
            total += weight
    if total:
        acc = [v/total for v in acc]
    # [[dU.along, dV.along], [dU.across, dV.across]]
    matrix = ((acc[0], acc[2]), (acc[1], acc[3]))
    determinant = matrix[0][0]*matrix[1][1] - matrix[0][1]*matrix[1][0]
    scale = max(abs(v) for row in matrix for v in row) or 1.0
    return {'axes': [along, across], 'matrix': [list(row) for row in matrix],
            'determinant': determinant, 'conditioned': abs(determinant) > 1e-4 * scale * scale}


def _apply(matrix, vector):
    return [matrix[0][0]*vector[0] + matrix[0][1]*vector[1],
            matrix[1][0]*vector[0] + matrix[1][1]*vector[1]]


def retarget_flow(scroll, source_frame, target_frame, mode='auto'):
    """Point the animation the same way along the target as it ran on the source.

    'auto' reads the flow as a direction on the model, not a pair of UV numbers:
    it converts the source scroll into a movement along the model's own axes and
    solves for the target scroll that reproduces it, keeping the original
    magnitude so the speed convention is untouched. The manual modes are there
    for when the measurement and the eye disagree.
    """
    if mode not in FLOW_MODES:
        raise ValueError(f'Unknown flow mode {mode!r}')
    values = list(scroll[:2])
    if mode == 'keep' or (values[0] == 0 and values[1] == 0):
        return values, 'uvScroll direction carried unchanged.'
    if mode == 'flip-u':
        return [-values[0], values[1]], 'uvScroll U reversed by hand.'
    if mode == 'flip-v':
        return [values[0], -values[1]], 'uvScroll V reversed by hand.'
    if mode == 'reverse':
        return [-values[0], -values[1]], 'uvScroll reversed by hand.'
    if mode == 'swap':
        return [values[1], values[0]], 'uvScroll U and V swapped by hand.'
    if not (source_frame.get('conditioned') and target_frame.get('conditioned')):
        return values, ('uvScroll left alone: one of the models packs its UV axes too nearly parallel for '
                        'the flow direction to be measured. Set the direction by hand if it looks wrong.')
    motion = _apply(source_frame['matrix'], values)
    matrix = target_frame['matrix']
    determinant = matrix[0][0]*matrix[1][1] - matrix[0][1]*matrix[1][0]
    inverse = ((matrix[1][1]/determinant, -matrix[0][1]/determinant),
               (-matrix[1][0]/determinant, matrix[0][0]/determinant))
    solved = _apply(inverse, motion)
    length = math.hypot(*solved)
    original = math.hypot(*values)
    if length < 1e-9:
        return values, 'uvScroll left alone: the solved direction collapsed to zero.'
    out = [solved[0]/length*original, solved[1]/length*original]
    turn = math.degrees(math.atan2(out[1], out[0]) - math.atan2(values[1], values[0]))
    turn = (turn + 180) % 360 - 180
    return out, (f'uvScroll re-aimed {turn:+.0f} deg so the animation runs the same way along the target as it '
                 f'did on the source; its speed is unchanged.')


# ---------------------------------------------------------------- correspondence
def _closest_on_triangle(point, a, b, c):
    """Closest point on a triangle plus its barycentric weights (Ericson)."""
    ab = [b[i]-a[i] for i in range(3)]
    ac = [c[i]-a[i] for i in range(3)]
    ap = [point[i]-a[i] for i in range(3)]
    d1 = sum(ab[i]*ap[i] for i in range(3))
    d2 = sum(ac[i]*ap[i] for i in range(3))
    if d1 <= 0 and d2 <= 0:
        return a, (1.0, 0.0, 0.0)
    bp = [point[i]-b[i] for i in range(3)]
    d3 = sum(ab[i]*bp[i] for i in range(3))
    d4 = sum(ac[i]*bp[i] for i in range(3))
    if d3 >= 0 and d4 <= d3:
        return b, (0.0, 1.0, 0.0)
    vc = d1*d4 - d3*d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        t = d1/(d1-d3) if d1 != d3 else 0.0
        return [a[i]+ab[i]*t for i in range(3)], (1-t, t, 0.0)
    cp = [point[i]-c[i] for i in range(3)]
    d5 = sum(ab[i]*cp[i] for i in range(3))
    d6 = sum(ac[i]*cp[i] for i in range(3))
    if d6 >= 0 and d5 <= d6:
        return c, (0.0, 0.0, 1.0)
    vb = d5*d2 - d1*d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        t = d2/(d2-d6) if d2 != d6 else 0.0
        return [a[i]+ac[i]*t for i in range(3)], (1-t, 0.0, t)
    va = d3*d6 - d5*d4
    if va <= 0 and (d4-d3) >= 0 and (d5-d6) >= 0:
        t = (d4-d3)/((d4-d3)+(d5-d6)) if (d4-d3)+(d5-d6) != 0 else 0.0
        return [b[i]+(c[i]-b[i])*t for i in range(3)], (0.0, 1-t, t)
    total = va + vb + vc
    if total <= 0:
        return a, (1.0, 0.0, 0.0)
    v, w = vb/total, vc/total
    return [a[i]+ab[i]*v+ac[i]*w for i in range(3)], (1-v-w, v, w)


class Surface:
    """Source triangles in normalised model space with a uniform lookup grid."""

    def __init__(self, model, metrics, fit='box'):
        low = metrics['bounds'][:3]
        extent = [max(e, 1e-6) for e in metrics['extent']]
        if fit == 'uniform':
            span = max(extent)
            centre = [low[i] + extent[i]/2 for i in range(3)]
            def place(p):
                return tuple(0.5 + (p[i]-centre[i])/span for i in range(3))
        else:
            def place(p):
                return tuple((p[i]-low[i])/extent[i] for i in range(3))
        self.points = []
        self.uvs = []
        self.normals = []
        for mesh in model.meshes:
            positions, uvs, indices = mesh.positions, mesh.uvs, mesh.indices
            for i in range(0, len(indices), 3):
                tri = indices[i], indices[i+1], indices[i+2]
                placed = tuple(place(positions[j]) for j in tri)
                self.points.append(placed)
                self.uvs.append(tuple(uvs[j] for j in tri))
                self.normals.append(_unit_normal(*placed))
        count = max(1, len(self.points))
        # Roughly one triangle per cell: the closest-point test is the expensive
        # part, so it is worth spending memory on a finer grid to avoid it.
        self.divisions = max(4, min(64, int(count ** (1/3)) + 1))
        self.cells = {}
        # Centroid and radius per triangle, for a cheap reject before the full test.
        self.spheres = []
        step = 1.0 / self.divisions
        for index, tri in enumerate(self.points):
            centre = tuple(sum(p[k] for p in tri)/3 for k in range(3))
            radius = max(sum((p[k]-centre[k])**2 for k in range(3)) for p in tri) ** 0.5
            self.spheres.append((centre[0], centre[1], centre[2], radius))
            lo = [min(p[k] for p in tri) for k in range(3)]
            hi = [max(p[k] for p in tri) for k in range(3)]
            ranges = []
            for k in range(3):
                a = max(0, min(self.divisions-1, int(lo[k]/step)))
                b = max(0, min(self.divisions-1, int(hi[k]/step)))
                ranges.append(range(a, b+1))
            for x in ranges[0]:
                for y in ranges[1]:
                    for z in ranges[2]:
                        self.cells.setdefault((x, y, z), []).append(index)
        self.cache = {}

    # A source triangle facing away from the query is only used when nothing
    # facing the same way is near: the two sides of a thin stock, or the left and
    # right of a receiver, sit millimetres apart and carry different artwork.
    FACING = 0.3
    AWAY_PENALTY = 0.05 ** 2

    def nearest(self, point, normal=None):
        """(triangle index, barycentric weights, distance) of the closest source
        point, preferring triangles that face the way `normal` does.

        Ties matter more than they look. A UV seam duplicates vertices at one
        position, so the triangles on either side of it are equally close; taking
        whichever the grid returned first sent a third of a model mapped onto
        itself to the wrong chart. Facing breaks those ties, and the per-triangle
        solve in Correspondence then never interpolates across a seam at all.
        """
        key = (int(point[0]*4096), int(point[1]*4096), int(point[2]*4096),
               None if normal is None else tuple(int(round(n*4)) for n in normal))
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        divisions, cells, spheres, points, normals = self.divisions, self.cells, self.spheres, self.points, self.normals
        step = 1.0 / divisions
        px, py, pz = point
        base = [max(0, min(divisions-1, int(c/step))) for c in (px, py, pz)]
        best, best_score = None, float('inf')
        seen = set()
        for radius in range(divisions + 1):
            for x in range(max(0, base[0]-radius), min(divisions, base[0]+radius+1)):
                dx = abs(x-base[0])
                for y in range(max(0, base[1]-radius), min(divisions, base[1]+radius+1)):
                    dy = abs(y-base[1])
                    edge = radius if (dx == radius or dy == radius) else None
                    zs = (range(max(0, base[2]-radius), min(divisions, base[2]+radius+1)) if edge is not None
                          else [z for z in (base[2]-radius, base[2]+radius) if 0 <= z < divisions])
                    for z in zs:
                        for index in cells.get((x, y, z), ()):
                            if index in seen:
                                continue
                            seen.add(index)
                            cx, cy, cz, cr = spheres[index]
                            gap = ((cx-px)**2 + (cy-py)**2 + (cz-pz)**2) ** 0.5 - cr
                            if gap > 0 and gap*gap >= best_score:
                                continue
                            a, b, c = points[index]
                            closest, weights = _closest_on_triangle(point, a, b, c)
                            distance = ((closest[0]-px)**2 + (closest[1]-py)**2 + (closest[2]-pz)**2)
                            score = distance
                            if normal is not None and normals[index] is not None:
                                facing = sum(normal[k]*normals[index][k] for k in range(3))
                                score += self.AWAY_PENALTY if facing < self.FACING else -1e-9*facing
                            if score < best_score:
                                best_score = score
                                best = (index, weights, distance)
            if best is not None and (radius * step) ** 2 > best_score:
                break
        if best is None:
            raise ValueError('Source model produced no triangles to project from')
        result = (best[0], best[1], math.sqrt(best[2]))
        self.cache[key] = result
        return result

    def uv_at(self, index, weights):
        ua, ub, uc = self.uvs[index]
        return (weights[0]*ua[0] + weights[1]*ub[0] + weights[2]*uc[0],
                weights[0]*ua[1] + weights[1]*ub[1] + weights[2]*uc[1])

    def nearest_uv(self, point, normal=None):
        """Source UV of the closest point on the source surface, and its distance."""
        index, weights, distance = self.nearest(point, normal)
        return self.uv_at(index, weights), distance


def _unit_normal(a, b, c):
    u = [b[k]-a[k] for k in range(3)]
    w = [c[k]-a[k] for k in range(3)]
    n = [u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0]]
    length = math.sqrt(sum(x*x for x in n))
    return None if length < 1e-12 else tuple(x/length for x in n)


def _plane_weights(p, a, b, c):
    """Barycentric weights of p projected onto the plane of abc, NOT clamped, so
    a triangle's UV mapping can be extended linearly past its edges."""
    v0 = [b[k]-a[k] for k in range(3)]
    v1 = [c[k]-a[k] for k in range(3)]
    v2 = [p[k]-a[k] for k in range(3)]
    d00 = sum(x*x for x in v0)
    d01 = sum(v0[k]*v1[k] for k in range(3))
    d11 = sum(x*x for x in v1)
    d20 = sum(v2[k]*v0[k] for k in range(3))
    d21 = sum(v2[k]*v1[k] for k in range(3))
    den = d00*d11 - d01*d01
    if abs(den) < 1e-18:
        return None
    v = (d11*d20 - d01*d21)/den
    w = (d00*d21 - d01*d20)/den
    return (1-v-w, v, w)


def _area_cdf(values, weights, bins=64):
    """Cumulative share of surface area along one normalised axis, as bin edges."""
    hist = [0.0]*bins
    for value, weight in zip(values, weights):
        hist[max(0, min(bins-1, int(value*bins)))] += weight
    total = sum(hist) or 1.0
    floor = total*0.02/bins            # empty stretches still advance, so the map stays monotonic
    hist = [h + floor for h in hist]
    total = sum(hist)
    cdf, running = [0.0], 0.0
    for h in hist:
        running += h
        cdf.append(running/total)
    return cdf


def _cdf_lookup(cdf, t):
    bins = len(cdf)-1
    t = min(1.0, max(0.0, t))
    i = min(bins-1, int(t*bins))
    f = t*bins - i
    return cdf[i] + (cdf[i+1]-cdf[i])*f


def _cdf_inverse(cdf, q):
    bins = len(cdf)-1
    q = min(1.0, max(0.0, q))
    lo, hi = 0, bins
    while hi - lo > 1:
        mid = (lo+hi)//2
        if cdf[mid] <= q:
            lo = mid
        else:
            hi = mid
    span = cdf[hi]-cdf[lo]
    f = 0.0 if span <= 0 else (q-cdf[lo])/span
    return (lo + f)/bins


def _axis_plan(axes):
    """'xyz', '-z y x' … -> [(index, flip), …] mapping target axes onto source axes."""
    tokens = re.findall(r'-?[xyz]', (axes or 'xyz').lower())
    if len(tokens) != 3 or len({t[-1] for t in tokens}) != 3:
        raise ValueError('Axis mapping must name x, y and z once each, optionally negated')
    return [(AXIS_INDEX[t[-1]], t.startswith('-')) for t in tokens]


class Correspondence:
    """Target triangle -> source surface, solved once and reused by every layer bake.

    Each target triangle is matched to ONE source triangle (the nearest facing
    the same way, found from its centre) and that triangle's UV mapping is
    extended across all three corners. Matching vertices independently and
    interpolating broke at every UV seam: seam vertices share a position, picked
    a chart at random, and the triangles between them fell back to flat
    nearest-corner rectangles - 22-40% of a transferred gun. A triangle whose
    corners would need the source mapping stretched too far past its match, or
    that faces nothing on the source, is resolved per texel instead.

    ``fit='parts'`` lines the two models up by where their material is, not by
    their bounding boxes: along each axis the target's cumulative surface area is
    mapped onto the source's, so a revolver's grip meets a rifle's grip and its
    muzzle the muzzle, instead of the rifle's stock being stretched over the grip.
    """

    # How far past its matched source triangle a corner may extend that
    # triangle's UV mapping (in barycentric units) before the whole target
    # triangle is resolved texel by texel instead.
    extension = 0.35
    # kept for summary() and callers that read them
    seam_factor = 8.0
    seam_floor = 0.02

    def __init__(self, source_model, target_model, source_metrics, target_metrics,
                 fit='box', axes='xyz', projection='surface', progress=None):
        if projection not in PROJECTIONS:
            raise ValueError(f'Unknown projection {projection!r}')
        self.projection = projection
        self.target_model = target_model
        self.expected = scale_ratio(source_metrics, target_metrics)
        self.distances = []
        self.vertex_uvs = []
        self.fit = fit
        if projection != 'surface':
            for mesh in target_model.meshes:
                self.vertex_uvs.append([tuple(uv) for uv in mesh.uvs])
            self.mean_distance = 0.0
            self.max_distance = 0.0
            return
        surface = self.surface = Surface(source_model, source_metrics, 'box' if fit == 'parts' else fit)
        plan = _axis_plan(axes)
        low = target_metrics['bounds'][:3]
        extent = [max(e, 1e-6) for e in target_metrics['extent']]
        if fit == 'uniform':
            span = max(extent)
            centre = [low[i] + extent[i]/2 for i in range(3)]
            def place(p):
                return [0.5 + (p[i]-centre[i])/span for i in range(3)]
        else:
            def place(p):
                return [(p[i]-low[i])/extent[i] for i in range(3)]
        self.placed = []
        for mesh in target_model.meshes:
            points = []
            for position in mesh.positions:
                normalised = place(position)
                points.append([(1.0 - normalised[index]) if flip else normalised[index]
                               for index, flip in plan])
            self.placed.append(points)
        if fit == 'parts':
            self._match_parts(source_metrics)
        self.triangle_uvs = []
        self.texel_triangles = 0
        total = sum(len(m.indices)//3 for m in target_model.meshes) or 1
        done = 0
        for mesh, points in zip(target_model.meshes, self.placed):
            solved = []
            indices = mesh.indices
            for i in range(0, len(indices) - 2, 3):
                done += 1
                if progress and done % 500 == 0:
                    progress(done/total)
                a, b, c = (points[indices[i+k]] for k in range(3))
                normal = _unit_normal(a, b, c)
                centre = [(a[k]+b[k]+c[k])/3 for k in range(3)]
                index, _, distance = surface.nearest(centre, normal)
                self.distances.append(distance)
                sa, sb, sc = surface.points[index]
                corners = []
                for p in (a, b, c):
                    weights = _plane_weights(p, sa, sb, sc)
                    if weights is None or min(weights) < -self.extension:
                        corners = None
                        break
                    corners.append(surface.uv_at(index, weights))
                if corners is None and normal is not None:
                    # Bigger than its match: solve the corners separately (still
                    # facing-aware) and interpolate, unless they land in different
                    # source charts - only a real seam needs the per-texel search.
                    hits = [surface.nearest(p, normal) for p in (a, b, c)]
                    corners = [surface.uv_at(h[0], h[1]) for h in hits]
                    tuv = [mesh.uvs[indices[i+k]] for k in range(3)]
                    pairs = ((0, 1), (1, 2), (0, 2))
                    source_span = max(abs(corners[x][k]-corners[y][k]) for x, y in pairs for k in (0, 1))
                    target_span = max(abs(tuv[x][k]-tuv[y][k]) for x, y in pairs for k in (0, 1))
                    if source_span > max(self.seam_floor, target_span*self.expected*self.seam_factor):
                        # A real seam: each texel picks among the source triangles
                        # its corners and centre matched, not the whole model.
                        corners = ('texel', tuple({index, *(h[0] for h in hits)}))
                if corners is None or corners[0] == 'texel':
                    self.texel_triangles += 1
                solved.append(corners)
            self.triangle_uvs.append(solved)
        self.mean_distance = sum(self.distances)/len(self.distances) if self.distances else 0.0
        self.max_distance = max(self.distances) if self.distances else 0.0

    def _match_parts(self, source_metrics):
        """Remap target positions so their area distribution matches the source's."""
        surface = self.surface
        src_values = [[], [], []]
        src_weights = []
        for tri in surface.points:
            area = _triangle_area(*tri)
            src_weights.append(area)
            for k in range(3):
                src_values[k].append(sum(p[k] for p in tri)/3)
        tgt_values = [[], [], []]
        tgt_weights = []
        for mesh, points in zip(self.target_model.meshes, self.placed):
            indices = mesh.indices
            for i in range(0, len(indices) - 2, 3):
                tri = [points[indices[i+k]] for k in range(3)]
                tgt_weights.append(_triangle_area(*tri))
                for k in range(3):
                    tgt_values[k].append(sum(p[k] for p in tri)/3)
        extent = source_metrics['extent']
        longest = max(range(3), key=lambda k: extent[k])
        maps = []
        for k in range(3):
            src_cdf = _area_cdf(src_values[k], src_weights)
            tgt_cdf = _area_cdf(tgt_values[k], tgt_weights)
            # Full redistribution along the barrel, half across it: the cross
            # section of two guns differs less, and over-fitting it twists parts.
            blend = 1.0 if k == longest else 0.5
            maps.append((src_cdf, tgt_cdf, blend))
        for points in self.placed:
            for p in points:
                for k, (src_cdf, tgt_cdf, blend) in enumerate(maps):
                    matched = _cdf_inverse(src_cdf, _cdf_lookup(tgt_cdf, p[k]))
                    p[k] = p[k]*(1-blend) + matched*blend

    def rasterise(self, size, progress=None):
        """Target UV texel -> source UV, as two float arrays plus a coverage mask."""
        if not 16 <= size <= MAX_MAP or size & (size-1):
            raise ValueError(f'Map size must be a power of two between 16 and {MAX_MAP}')
        count = size*size
        self.seams = 0
        us = array.array('f', bytes(4*count))
        vs = array.array('f', bytes(4*count))
        coverage = bytearray(count)
        surface = getattr(self, 'surface', None)
        meshes = self.target_model.meshes
        total = sum(len(m.indices)//3 for m in meshes) or 1
        done = 0
        for number, mesh in enumerate(meshes):
            uvs, indices = mesh.uvs, mesh.indices
            for t, i in enumerate(range(0, len(indices) - 2, 3)):
                done += 1
                if progress and done % 500 == 0:
                    progress(done/total)
                tri = indices[i], indices[i+1], indices[i+2]
                p = [(uvs[j][0]*size, uvs[j][1]*size) for j in tri]
                if surface is None:
                    source = [self.vertex_uvs[number][j] for j in tri]
                    per_texel = False
                else:
                    source = self.triangle_uvs[number][t]
                    candidates = source[1] if source is not None and source[0] == 'texel' else None
                    per_texel = source is None or candidates is not None
                    if per_texel:
                        corners3d = [self.placed[number][j] for j in tri]
                        normal = _unit_normal(*corners3d)
                area = (p[1][0]-p[0][0])*(p[2][1]-p[0][1]) - (p[2][0]-p[0][0])*(p[1][1]-p[0][1])
                if abs(area) < 1e-9:
                    continue
                x0 = max(0, int(min(q[0] for q in p)))
                x1 = min(size-1, int(math.ceil(max(q[0] for q in p))))
                y0 = max(0, int(min(q[1] for q in p)))
                y1 = min(size-1, int(math.ceil(max(q[1] for q in p))))
                for y in range(y0, y1+1):
                    py = y + 0.5
                    for x in range(x0, x1+1):
                        px = x + 0.5
                        w0 = ((p[1][0]-px)*(p[2][1]-py) - (p[2][0]-px)*(p[1][1]-py)) / area
                        if w0 < -1e-6:
                            continue
                        w1 = ((p[2][0]-px)*(p[0][1]-py) - (p[0][0]-px)*(p[2][1]-py)) / area
                        if w1 < -1e-6:
                            continue
                        w2 = 1.0 - w0 - w1
                        if w2 < -1e-6:
                            continue
                        at = y*size + x
                        if coverage[at]:
                            continue
                        if per_texel:
                            self.seams += 1
                            point = [w0*corners3d[0][k] + w1*corners3d[1][k] + w2*corners3d[2][k] for k in range(3)]
                            if candidates:
                                best = None
                                for index in candidates:
                                    closest, weights = _closest_on_triangle(point, *surface.points[index])
                                    d = sum((closest[k]-point[k])**2 for k in range(3))
                                    if best is None or d < best[0]:
                                        best = (d, index, weights)
                                us[at], vs[at] = surface.uv_at(best[1], best[2])
                            else:
                                us[at], vs[at] = surface.nearest_uv(point, normal)[0]
                        else:
                            us[at] = w0*source[0][0] + w1*source[1][0] + w2*source[2][0]
                            vs[at] = w0*source[0][1] + w1*source[1][1] + w2*source[2][1]
                        coverage[at] = 1
        return size, us, vs, coverage

    def summary(self):
        return {'projection': self.projection, 'fit': self.fit,
                'seamFallbacks': getattr(self, 'seams', 0),
                'perTexelTriangles': getattr(self, 'texel_triangles', 0),
                'meanNormalisedDistance': round(self.mean_distance, 5),
                'maxNormalisedDistance': round(self.max_distance, 5),
                'targetVertices': sum(len(m.positions) for m in self.target_model.meshes)}


def _triangle_area(a, b, c):
    u = [b[k]-a[k] for k in range(3)]
    w = [c[k]-a[k] for k in range(3)]
    n = [u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0]]
    return math.sqrt(sum(x*x for x in n))/2


# ---------------------------------------------------------------- texture work
def sample_bilinear(image, u, v, wrap=True):
    width, height, data = image
    if wrap:
        u, v = u % 1.0, v % 1.0
    else:
        u, v = min(1.0, max(0.0, u)), min(1.0, max(0.0, v))
    fx, fy = u*width - 0.5, v*height - 0.5
    x0, y0 = math.floor(fx), math.floor(fy)
    tx, ty = fx - x0, fy - y0
    out = bytearray(4)
    for k in range(4):
        total = 0.0
        for dy, wy in ((0, 1-ty), (1, ty)):
            if wy == 0:
                continue
            y = (y0+dy) % height if wrap else min(height-1, max(0, y0+dy))
            for dx, wx in ((0, 1-tx), (1, tx)):
                if wx == 0:
                    continue
                x = (x0+dx) % width if wrap else min(width-1, max(0, x0+dx))
                total += data[(y*width+x)*4+k] * wx * wy
        out[k] = min(255, max(0, int(total+0.5)))
    return out


def dilate(size, rgba, coverage, passes=16):
    """Bleed colour into uncovered texels so bilinear filtering and mips do not
    drag empty space across island borders.

    Ring by ring from the covered texels outward, visiting only the frontier -
    a full-image scan per pass made more than four passes too slow, and four
    left mip levels pulling black in from the gaps between UV charts."""
    filled = bytearray(coverage)
    frontier = set()
    for at in range(size*size):
        if filled[at]:
            continue
        y, x = divmod(at, size)
        for dy in (-1, 0, 1):
            ny = y+dy
            if 0 <= ny < size:
                for dx in (-1, 0, 1):
                    nx = x+dx
                    if 0 <= nx < size and filled[ny*size+nx]:
                        frontier.add(at)
                        break
                else:
                    continue
                break
    for _ in range(passes):
        if not frontier:
            break
        additions = []
        for at in frontier:
            y, x = divmod(at, size)
            total = [0, 0, 0, 0]
            found = 0
            for dy in (-1, 0, 1):
                ny = y+dy
                if not 0 <= ny < size:
                    continue
                for dx in (-1, 0, 1):
                    nx = x+dx
                    if not 0 <= nx < size or (dx == 0 and dy == 0):
                        continue
                    other = ny*size + nx
                    if filled[other]:
                        found += 1
                        for k in range(4):
                            total[k] += rgba[other*4+k]
            if found:
                additions.append((at, bytes(v//found for v in total)))
        nxt = set()
        for at, value in additions:
            rgba[at*4:at*4+4] = value
            filled[at] = 1
        for at, _ in additions:
            y, x = divmod(at, size)
            for dy in (-1, 0, 1):
                ny = y+dy
                if not 0 <= ny < size:
                    continue
                for dx in (-1, 0, 1):
                    nx = x+dx
                    if 0 <= nx < size and not filled[ny*size+nx]:
                        nxt.add(ny*size+nx)
        frontier = nxt
    return rgba


def project_texture(image, raster, wrap=True, passes=16, transform=None):
    """Resample a source-UV texture into the target's UV layout.

    ``transform`` is the (scaleU, scaleV, offsetU, offsetV, roll) the material
    applied to this layer on the source model. Baking it in here and emitting
    neutral parameters is the only correct move: the shader would otherwise
    apply that transform a second time, to target UVs it was never authored
    against, and slide the artwork off the surface it was placed on.
    """
    size, us, vs, coverage = raster
    out = bytearray(size*size*4)
    if transform:
        sx, sy, ox, oy, roll = transform
        cosine, sine = math.cos(roll), math.sin(roll)
        for at in range(size*size):
            if not coverage[at]:
                continue
            u, v = us[at]*sx, vs[at]*sy
            out[at*4:at*4+4] = sample_bilinear(image, cosine*u - sine*v + ox, sine*u + cosine*v + oy, wrap)
    else:
        for at in range(size*size):
            if not coverage[at]:
                continue
            out[at*4:at*4+4] = sample_bilinear(image, us[at], vs[at], wrap)
    return dilate(size, out, coverage, passes)


def layer_transform(params, role):
    """The UV transform a Multiscroll material applies to one of its layers.

    Read off the hub's own shader: pattern 1 samples at roll * (uv * uvTiling.xy)
    + uvOffset.xy, pattern 2 at uv * uvTiling.zw + uvOffset.zw, and the mask at
    uv * maskScaleOffset.xy + maskScaleOffset.zw, with a zero scale meaning
    untransformed. The per-second scroll term is deliberately excluded: it is
    animation, not placement.
    """
    if role == 'maskTexture':
        values = parse_vector(params.get(MASK_TRANSFORM, '0 0 0 0'))
        if abs(values[0]) + abs(values[1]) < 1e-4:
            return None
        return (values[0], values[1], values[2], values[3], 0.0)
    if role not in ('patternTexture', 'patternTexture2'):
        return None
    tiling = parse_vector(params.get(PATTERN_TILING, '1 1 1 1'))
    offset = parse_vector(params.get('uvOffset', '0 0 0 0'))
    at = 0 if role == 'patternTexture' else 2
    roll = float(parse_vector(params.get('textureRoll', '0'), 1)[0]) if role == 'patternTexture' else 0.0
    scale = (tiling[at] or 1.0, tiling[at+1] or 1.0)
    if abs(scale[0]-1) < 1e-6 and abs(scale[1]-1) < 1e-6 and not any(offset[at:at+2]) and not roll:
        return None
    return (scale[0], scale[1], offset[at], offset[at+1], roll)


def tile_texture(image, size, repeats, coverage=None):
    """Repeat a source texture across the target chart at a chosen period.

    Used when the source layer is a repeating pattern rather than a placement
    map, so there is nothing model-specific to project.
    """
    out = bytearray(size*size*4)
    for y in range(size):
        v = (y+0.5)/size * repeats[1]
        for x in range(size):
            at = y*size + x
            if coverage is not None and not coverage[at]:
                continue
            out[at*4:at*4+4] = sample_bilinear(image, (x+0.5)/size * repeats[0], v, True)
    return out


def channel_mask(image, size, selector, raster=None):
    """Build a mask from the target's own paint mask, one channel per selector bit."""
    out = bytearray(size*size*4)
    width, height, data = image
    for y in range(size):
        for x in range(size):
            at = y*size + x
            if raster is not None and not raster[3][at]:
                continue
            sx, sy = min(width-1, int((x+0.5)/size*width)), min(height-1, int((y+0.5)/size*height))
            src = (sy*width+sx)*4
            value = max(int(data[src+k]*selector[k]) for k in range(3)) if any(selector[:3]) else 255
            out[at*4:at*4+4] = bytes((value, value, value, 255))
    return out


def encoded_texture(name, width, rgba, height=None):
    """The shape skinmaker.build already accepts for an uploaded custom texture."""
    import base64
    return {'name': name, 'w': width, 'h': height or width,
            'rgba': base64.b64encode(bytes(rgba)).decode()}


# ---------------------------------------------------------------- base colours
def _float(parameters, name, index, fallback=0.0):
    row = parameters.get(name)
    return float(row.get(f'FLOAT{index+1}_DEFAULT', fallback)) if row else fallback


def ramp(parameters, variant):
    """The three stops of one base-tint ramp, shadow to highlight."""
    return [tuple(_float(parameters, 'BaseTint'+stop+variant, i, default[i]) for i in range(3))
            for stop, default in (('Shadow', (0., 0., 0.)), ('Midtone', (.5, .5, .5)), ('Highlight', (1., 1., 1.)))]


def ramp_colour(stops, luminance):
    """Where a given albedo luminance lands on a three-stop ramp."""
    luminance = min(1.0, max(0.0, luminance))
    low, high, amount = (stops[0], stops[1], luminance*2) if luminance < .5 else (stops[1], stops[2], luminance*2-1)
    return tuple(a+(b-a)*amount for a, b in zip(low, high))


def hex_colour(rgb):
    return '#' + ''.join(f'{min(255, max(0, round(c*255))):02x}' for c in rgb[:3])


def region_colours(parameters, paint_mask, albedo, assignment=('A', 'B', 'B'), minimum=0.002):
    """The colour each paint-mask region takes under a cosmetic's base tints.

    A cosmetic carries two tint ramps, A and B, and the model carries three paint
    regions. Which ramp drives which region is NOT in any table the hub can read -
    the detail-select map that the preview once used for it never drops below 97
    in its green channel on any installed weapon, so it selects nothing - and this
    function does not pretend otherwise. What it does measure is real: how much of
    the model each region covers and how bright the albedo is inside it, which is
    what decides where on a ramp that region lands. The ramp-to-region assignment
    is a stated default, changed with one click in Skin Maker's paint row.
    """
    if not paint_mask:
        return []
    ramps = {'A': ramp(parameters, 'A'), 'B': ramp(parameters, 'B')}
    if not any(key.startswith('BaseTint') for key in parameters):
        return []
    if ramps['A'] == ramps['B']:
        assignment = ('A', 'A', 'A')
    width, height, mask = paint_mask
    covered = [0, 0, 0]
    luminance = [0.0, 0.0, 0.0]
    for y in range(height):
        for x in range(width):
            at = (y*width+x)*4
            channel = max(range(3), key=lambda k: mask[at+k])
            if mask[at+channel] < 128:
                continue
            covered[channel] += 1
            if albedo:
                texel = sample_bilinear(albedo, (x+0.5)/width, (y+0.5)/height)
                luminance[channel] += (0.299*texel[0] + 0.587*texel[1] + 0.114*texel[2])/255
    total = max(1, sum(covered))
    out = []
    for channel in range(3):
        share = covered[channel]/total
        pick = assignment[channel]
        mean = luminance[channel]/covered[channel] if covered[channel] and albedo else 0.5
        row = {'region': 'ABC'[channel], 'ramp': pick, 'coverage': round(share, 4),
               'meanLuminance': round(mean, 4), 'color': hex_colour(ramp_colour(ramps[pick], mean)),
               'alternate': hex_colour(ramp_colour(ramps['B' if pick == 'A' else 'A'], mean)),
               'on': share >= minimum}
        if not row['on']:
            row['note'] = 'the source model barely uses this region'
        out.append(row)
    return out


def ramp_swatches(parameters):
    """Both tint ramps as hex, for showing what a cosmetic has to offer."""
    if not any(key.startswith('BaseTint') for key in parameters):
        return {}
    return {variant: [hex_colour(c) for c in ramp(parameters, variant)] for variant in ('A', 'B')}


# ---------------------------------------------------------------- style reading
def parse_vector(text, count=4):
    parts = [float(v) for v in str(text).replace(',', ' ').split()]
    return (parts + [0.0]*count)[:count]


def format_vector(values):
    return ' '.join(f'{float(v):.6f}' for v in values)


def multiscroll_style(effect):
    """A Skin_* effect definition reduced to the values a transfer needs."""
    params = {p['name']: p['value'] for p in effect['params']}
    return {'kind': 'multiscroll', 'effect': effect['name'], 'effectName': effect.get('effect_name', ''),
            'templateParams': effect['params'], 'params': params,
            'textures': {key: params[key] for key in TEXTURE_PARAMETERS if params.get(key)}}


def appearance_style(parameters):
    """A native shader parameter group reduced to the values a transfer needs."""
    textures = {semantic: row['TEXTURE_DEFAULT'] for semantic, row in parameters.items()
                if row.get('TEXTURE_DEFAULT')}
    return {'kind': 'appearance', 'parameters': parameters, 'textures': textures}


# ---------------------------------------------------------------- retargeting
def retarget_multiscroll(params, source_metrics, target_metrics, scroll='cycles', projected=(),
                        source_frame=None, target_frame=None, flow='auto'):
    """Rescale the tiling terms so the finish keeps its physical size.

    A tiling term means repeats per UV unit, so preserving a REPEATING texture's
    size in metres is a multiplication by the texel-density ratio. A layer that
    was painted for one model and has been re-projected is a different case: its
    transform is baked into the projected texture, so the parameter is set to
    neutral instead. Applying it again would tile placed artwork on top of itself.

    uvScroll keeps its speed - the material adds it after tiling, so it is
    already in pattern periods per second and model independent, and the 'uv'
    reading rescales it instead for a shader that scrolls raw UVs. Its
    DIRECTION is re-aimed from the measured UV frames, because the same two
    numbers point along one model and across another.
    """
    if scroll not in SCROLL_CONVENTIONS:
        raise ValueError(f'Unknown scroll convention {scroll!r}')
    ratio = scale_ratio(source_metrics, target_metrics)
    density = f'{source_metrics["uvPerMetre"]:.4f} -> {target_metrics["uvPerMetre"]:.4f} UV units per metre'
    out = dict(params)
    notes = []
    tiling = parse_vector(out.get(PATTERN_TILING, '1 1 1 1'))
    offset = parse_vector(out.get('uvOffset', '0 0 0 0'))
    for role, at in (('patternTexture', 0), ('patternTexture2', 2)):
        if PATTERN_TILING not in out and 'uvOffset' not in out:
            break
        if role in projected:
            tiling[at], tiling[at+1] = 1.0, 1.0
            offset[at], offset[at+1] = 0.0, 0.0
            if role == 'patternTexture' and 'textureRoll' in out:
                out['textureRoll'] = '0.000000'
            notes.append(f'{role} placement (tiling, offset'
                         + (', roll' if role == 'patternTexture' else '')
                         + ') baked into the projected texture and reset to neutral.')
        else:
            tiling[at] *= ratio
            tiling[at+1] *= ratio
    if PATTERN_TILING in out:
        out[PATTERN_TILING] = format_vector(tiling)
        if not {'patternTexture', 'patternTexture2'} & set(projected):
            notes.append(f'{PATTERN_TILING} scaled by {ratio:.3f}x ({density}) so the repeat keeps its size in metres.')
    if 'uvOffset' in out:
        out['uvOffset'] = format_vector(offset)
    if MASK_TRANSFORM in out:
        if 'maskTexture' in projected:
            out[MASK_TRANSFORM] = format_vector([0, 0, 0, 0])
            notes.append(f'{MASK_TRANSFORM} baked into the projected mask and set to neutral; the material would '
                         f'otherwise transform artwork that is already in place.')
        else:
            values = parse_vector(out[MASK_TRANSFORM])
            values[0] *= ratio
            values[1] *= ratio
            out[MASK_TRANSFORM] = format_vector(values)
            notes.append(f'{MASK_TRANSFORM} tiling scaled by {ratio:.3f}x; its offsets are carried unchanged.')
    if 'uvScroll' in out:
        values = parse_vector(out['uvScroll'])
        if source_frame and target_frame:
            aimed, note = retarget_flow(values, source_frame, target_frame, flow)
            values[0], values[1] = aimed
            notes.append(note)
        if scroll == 'uv':
            values[0] /= ratio
            values[1] /= ratio
            out['uvScroll'] = format_vector(values)
            notes.append('uvScroll rescaled to hold the flow speed in metres per second (raw-UV reading).')
        else:
            out['uvScroll'] = format_vector(values)
            notes.append('uvScroll speed kept as authored: the material adds it after tiling, so it is already '
                         'in pattern periods per second and model independent.')
    return out, notes


def retarget_appearance(parameters, source_metrics, target_metrics):
    """Rescale a native shader group's UV-rate terms for the target model."""
    ratio = scale_ratio(source_metrics, target_metrics)
    out = {key: dict(row) for key, row in parameters.items()}
    notes = []
    if 'TilingTintScale' in out and 'FLOAT1_DEFAULT' in out['TilingTintScale']:
        value = float(out['TilingTintScale']['FLOAT1_DEFAULT']) * ratio
        out['TilingTintScale']['FLOAT1_DEFAULT'] = value
        notes.append(f'TilingTintScale scaled by {ratio:.3f}x to hold the tile size in metres.')
    if 'DecalTintScale' in out:
        notes.append('DecalTint is re-projected into the target UV layout, so its placement '
                     'parameters are reset to a full-chart decal.')
        for index, key in enumerate(('FLOAT1_DEFAULT', 'FLOAT2_DEFAULT')):
            if key in out['DecalTintScale']:
                out['DecalTintScale'][key] = 1.0
        if 'DecalTintTranslation' in out:
            for key in ('FLOAT1_DEFAULT', 'FLOAT2_DEFAULT'):
                if key in out['DecalTintTranslation']:
                    out['DecalTintTranslation'][key] = 0.5
        if 'DecalTintRotation' in out and 'FLOAT1_DEFAULT' in out['DecalTintRotation']:
            out['DecalTintRotation']['FLOAT1_DEFAULT'] = 0.0
    return out, notes


# ---------------------------------------------------------------- compatibility
def compatibility(source_metrics, target_metrics, style, target_textures):
    """What will and will not survive this particular move, stated before it runs."""
    ratio = scale_ratio(source_metrics, target_metrics)
    report = {'uvScaleRatio': round(ratio, 4),
              'sourceUvPerMetre': round(source_metrics['uvPerMetre'], 4),
              'targetUvPerMetre': round(target_metrics['uvPerMetre'], 4),
              'sourceWorldArea': round(source_metrics['worldArea'], 4),
              'targetWorldArea': round(target_metrics['worldArea'], 4),
              'blocking': [], 'warnings': []}
    if target_metrics['degenerateUvTriangles']:
        share = target_metrics['degenerateUvTriangles'] / max(1, target_metrics['triangles'])
        message = (f'{target_metrics["degenerateUvTriangles"]} of {target_metrics["triangles"]} target '
                   f'triangles have no UV area; those faces cannot receive a projected layer.')
        (report['blocking'] if share > 0.5 else report['warnings']).append(message)
    if ratio > 4 or ratio < 0.25:
        report['warnings'].append(
            f'Texel density differs by {ratio:.2f}x. Parameters are rescaled, but the target texture '
            f'carries {1/ratio:.2f}x the detail per metre, so fine pattern work will look softer or harsher.')
    if not target_textures.get('color'):
        report['warnings'].append('The target has no verified base colour texture; a baked colour map cannot be produced.')
    if style['kind'] == 'multiscroll' and not target_textures.get('paintmask'):
        report['warnings'].append('The target has no paint mask, so channel-driven region selection is unavailable; '
                                  'maskSelector will address the projected mask only.')
    if target_metrics['skinned'] != source_metrics['skinned']:
        report['warnings'].append('Source and target differ in rigging; the projection uses stored bind poses, '
                                  'which is exact for props and vehicles and approximate for posed characters.')
    return report
