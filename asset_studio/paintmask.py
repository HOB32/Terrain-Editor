"""Derive paintable regions for a model that ships without a paint mask.

The current client marks up each model with a ``_PM.dds`` whose red, green and
blue channels select three paintable regions. The console-era depot has no such
file - not one, across all 55,837 of its assets - because that system did not
exist yet. A model taken from it is therefore one undivided surface, which is
why it registers as a single part.

What the model does carry is its geometry, and a weapon is modelled as separate
pieces: a stock, a receiver, a magazine, a barrel. Welding triangles by POSITION
recovers those pieces, and grouping whole pieces gives regions that fall where a
part list would - never through the middle of a magazine.

UV charts were the first thing tried and are not good enough on their own. An
artist cuts seams wherever the unwrap needs them, not where the parts divide, so
banding charts along the gun runs a vertical plane through the components: half a
receiver in one region and half in the next. Charts remain the fallback for a
model that welds into one closed shell, which has no pieces to group.

A mask produced here is a derived asset and says so. Where the depot mesh is
byte-identical to a client mesh that already has a hand-authored mask, use that
instead - :func:`matching_client_mask` finds those.
"""
import hashlib
import struct

# Parts are named A..Z then A2..Z2 and so on, because a model can have more of
# them than there are letters: the AK-47 Classic welds into 61 separate pieces and
# the M16A4 into 206. The index map stores a part NUMBER per texel, one byte, so
# 255 is the real ceiling.
# Two channels of the index map carry the part number, so the ceiling is the
# count a model can actually reach rather than 255.
MAX_REGIONS = 4096


def region_name(index):
    letter = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[index % 26]
    return letter if index < 26 else f'{letter}{index // 26 + 1}'


REGIONS = [region_name(i) for i in range(MAX_REGIONS)]

# Building one mask image per part is only worth doing while the build can still
# ship one material effect per part; past this a skin has to be baked instead.
EFFECT_REGION_LIMIT = 8

# A part longer than this fraction of the model is cut across, because at that
# size it is holding more than one thing the painter would name separately.
OVERSIZED = 0.20


def uv_islands(mesh, grid=4096):
    """Connected components of the mesh in UV space.

    Connectivity is by UV POSITION, not by vertex index. These meshes are barely
    welded - the M16A4 uses each vertex index 1.46 times on average, against the
    ~6 of a welded mesh - so index connectivity shatters a chart into thousands
    of fragments. Two corners that sit on the same UV coordinate are the same
    point of the same chart however many times the exporter duplicated them.
    """
    parent = list(range(len(mesh.positions)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    indices = mesh.indices
    at_uv = {}
    for index, (u, v) in enumerate(mesh.uvs):
        key = (int(u*grid), int(v*grid))
        first = at_uv.setdefault(key, index)
        if first != index:
            union(first, index)
    for i in range(0, len(indices), 3):
        a, b, c = indices[i], indices[i+1], indices[i+2]
        union(a, b)
        union(a, c)
    islands = {}
    for i in range(0, len(indices), 3):
        tri = indices[i], indices[i+1], indices[i+2]
        uvs = [mesh.uvs[j] for j in tri]
        area = abs((uvs[1][0]-uvs[0][0]) * (uvs[2][1]-uvs[0][1])
                   - (uvs[2][0]-uvs[0][0]) * (uvs[1][1]-uvs[0][1])) / 2
        bucket = islands.setdefault(find(tri[0]), {'triangles': [], 'uvArea': 0.0,
                                                   'centre': [0.0, 0.0, 0.0], 'weight': 0.0})
        bucket['triangles'].append(tri)
        bucket['uvArea'] += area
        for j in tri:
            position = mesh.positions[j]
            for k in range(3):
                bucket['centre'][k] += position[k]
        bucket['weight'] += 3
    for bucket in islands.values():
        bucket['centre'] = [c/max(1.0, bucket['weight']) for c in bucket['centre']]
    return list(islands.values())


def solid_parts(mesh, grid=2048):
    """The mesh's actual separate pieces: triangles welded by 3D POSITION.

    This is what a hand-authored mask divides, and what UV charts do not. An
    artist cuts UV seams wherever the unwrap needs them - the length of a
    receiver, around a magazine - so banding charts along the gun slices a
    vertical plane straight through the parts: half a magazine in one region,
    half a receiver in another. Welding by position instead recovers the pieces
    the gun is actually built from, and a piece is never split.

    Measured on the installed build, the pieces are exactly what you would name:
    the AK-47 Classic welds into 61, the largest being the 49 cm stock-and-body
    at 31% of its surface, then the magazine at 15% and the barrel at 9%. The
    pump shotgun welds into 13 - stock 36%, barrel 18%, receiver 16%.
    """
    parent = list(range(len(mesh.positions)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    if not mesh.positions:
        return []
    lows = [min(p[k] for p in mesh.positions) for k in range(3)]
    highs = [max(p[k] for p in mesh.positions) for k in range(3)]
    spans = [max(1e-9, highs[k]-lows[k]) for k in range(3)]
    at_point = {}
    for index, position in enumerate(mesh.positions):
        key = tuple(int((position[k]-lows[k])/spans[k]*grid) for k in range(3))
        first = at_point.setdefault(key, index)
        if first != index:
            union(first, index)
    indices = mesh.indices
    for i in range(0, len(indices)-2, 3):
        a, b, c = indices[i], indices[i+1], indices[i+2]
        union(a, b)
        union(a, c)
    parts = {}
    for i in range(0, len(indices)-2, 3):
        tri = indices[i], indices[i+1], indices[i+2]
        uvs = [mesh.uvs[j] for j in tri] if mesh.uvs else [(0.0, 0.0)]*3
        area = abs((uvs[1][0]-uvs[0][0]) * (uvs[2][1]-uvs[0][1])
                   - (uvs[2][0]-uvs[0][0]) * (uvs[1][1]-uvs[0][1])) / 2
        bucket = parts.setdefault(find(tri[0]), {'triangles': [], 'uvArea': 0.0,
                                                 'centre': [0.0, 0.0, 0.0], 'weight': 0.0})
        bucket['triangles'].append(tri)
        bucket['uvArea'] += area
        for j in tri:
            position = mesh.positions[j]
            for k in range(3):
                bucket['centre'][k] += position[k]
        bucket['weight'] += 3
    for bucket in parts.values():
        bucket['centre'] = [c/max(1.0, bucket['weight']) for c in bucket['centre']]
    return list(parts.values())


def fine_parts(mesh, grid=2048, uv_grid=4096):
    """The model's parts: connected in 3D AND contiguous in UV.

    Welding by position alone is not fine enough, because a weapon is not modelled
    as the parts a painter sees. On the AK-47 Classic the stock and the receiver
    are one welded piece spanning z -0.268 to +0.226 - the whole back half of the
    gun - so no amount of 3D connectivity will separate them, and the stock cannot
    be painted or animated on its own.

    They are, however, separate UV charts, because the artist unwrapped them
    separately. Requiring both - two triangles share a part only if they meet at a
    vertex that is the same point in space *and* the same point in the layout -
    cuts at exactly the seams a part list would follow while still keeping
    physically separate pieces apart. On that model it turns 61 pieces into 214.
    """
    parent = list(range(len(mesh.positions)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    if not mesh.positions:
        return []
    lows = [min(p[k] for p in mesh.positions) for k in range(3)]
    highs = [max(p[k] for p in mesh.positions) for k in range(3)]
    spans = [max(1e-9, highs[k]-lows[k]) for k in range(3)]
    at_point = {}
    for index, position in enumerate(mesh.positions):
        u, v = mesh.uvs[index] if mesh.uvs else (0.0, 0.0)
        key = (tuple(int((position[k]-lows[k])/spans[k]*grid) for k in range(3)),
               int(u*uv_grid), int(v*uv_grid))
        first = at_point.setdefault(key, index)
        if first != index:
            union(first, index)
    indices = mesh.indices
    for i in range(0, len(indices)-2, 3):
        a, b, c = indices[i], indices[i+1], indices[i+2]
        union(a, b)
        union(a, c)
    parts = {}
    for i in range(0, len(indices)-2, 3):
        tri = indices[i], indices[i+1], indices[i+2]
        uvs = [mesh.uvs[j] for j in tri] if mesh.uvs else [(0.0, 0.0)]*3
        area = abs((uvs[1][0]-uvs[0][0]) * (uvs[2][1]-uvs[0][1])
                   - (uvs[2][0]-uvs[0][0]) * (uvs[1][1]-uvs[0][1])) / 2
        bucket = parts.setdefault(find(tri[0]), {'triangles': [], 'uvArea': 0.0,
                                                 'centre': [0.0, 0.0, 0.0], 'weight': 0.0})
        bucket['triangles'].append(tri)
        bucket['uvArea'] += area
        for j in tri:
            position = mesh.positions[j]
            for k in range(3):
                bucket['centre'][k] += position[k]
        bucket['weight'] += 3
    for bucket in parts.values():
        bucket['centre'] = [c/max(1.0, bucket['weight']) for c in bucket['centre']]
    return list(parts.values())


def cut_oversized(mesh, parts, limit, bins=40, depth=4):
    """Cut a part that the model fuses together and gives no seam to divide.

    The AK-47 Classic models its stock and its receiver as one piece: welded in
    space AND inside a single UV chart, 49 cm of an 87 cm gun, with no neck to
    find - the cross-section just tapers from 10 cm to 4 cm with no minimum. So
    nothing derived from connectivity or layout can separate the stock, and it
    stays attached however finely everything else is divided.

    A part longer than `limit` is therefore cut across its longest axis, at the
    plane with the least material crossing it - triangles crossed times the width
    there - searched only in the middle 70% so a cut cannot shave a sliver off an
    end. Repeating that until the pieces are short enough puts the AK's stock in
    its own part, spanning -0.268 to -0.087, which is where it meets the receiver.
    """
    def bounds(triangles):
        points = [mesh.positions[v] for t in triangles for v in t]
        return ([min(p[k] for p in points) for k in range(3)],
                [max(p[k] for p in points) for k in range(3)])

    def split(triangles):
        low, high = bounds(triangles)
        extent = [high[k]-low[k] for k in range(3)]
        axis = max(range(3), key=lambda k: extent[k])
        if extent[axis] < 1e-6:
            return None
        others = [k for k in range(3) if k != axis]
        best = None
        for step in range(int(bins*0.15), int(bins*0.85)+1):
            at = low[axis] + extent[axis]*step/bins
            near, crossing = [], 0
            for tri in triangles:
                along = [mesh.positions[v][axis] for v in tri]
                if min(along) <= at <= max(along):
                    crossing += 1
                    near.extend(mesh.positions[v] for v in tri)
            if not near:
                continue
            width = max(max(p[k] for p in near) - min(p[k] for p in near) for k in others)
            score = crossing * max(width, 1e-4)
            if best is None or score < best[0]:
                best = (score, at, axis)
        if best is None:
            return None
        _, at, axis = best
        near_side = [t for t in triangles if sum(mesh.positions[v][axis] for v in t)/3 <= at]
        far_side = [t for t in triangles if sum(mesh.positions[v][axis] for v in t)/3 > at]
        return (near_side, far_side) if near_side and far_side else None

    def recurse(triangles, level, out):
        low, high = bounds(triangles)
        if max(high[k]-low[k] for k in range(3)) <= limit or level >= depth or len(triangles) < 8:
            out.append(triangles)
            return
        halves = split(triangles)
        if halves is None:
            out.append(triangles)
            return
        for half in halves:
            recurse(half, level+1, out)

    result = []
    for part in parts:
        low, high = bounds(part['triangles'])
        if max(high[k]-low[k] for k in range(3)) <= limit:
            result.append(part)
            continue
        pieces = []
        recurse(part['triangles'], 0, pieces)
        if len(pieces) < 2:
            result.append(part)
            continue
        for triangles in pieces:
            area = 0.0
            centre = [0.0, 0.0, 0.0]
            for tri in triangles:
                uvs = [mesh.uvs[j] for j in tri] if mesh.uvs else [(0.0, 0.0)]*3
                area += abs((uvs[1][0]-uvs[0][0]) * (uvs[2][1]-uvs[0][1])
                            - (uvs[2][0]-uvs[0][0]) * (uvs[1][1]-uvs[0][1])) / 2
                for j in tri:
                    for k in range(3):
                        centre[k] += mesh.positions[j][k]
            weight = max(1, len(triangles)*3)
            result.append({'triangles': triangles, 'uvArea': area,
                           'centre': [c/weight for c in centre], 'weight': weight})
    return result


def assign_parts(parts, regions=3, axis=None, passes=3):
    """Group solid pieces around the model's major components.

    Banding pieces along the gun keeps each piece whole but still cuts the
    *assembly* with a flat plane, and a weapon is not built in slices: the M16A4
    welds into 206 pieces, so a plane through the middle of the upper receiver
    puts the rear half in one region and the front half in the next, which is
    what a length band produced and what it looked like.

    So the largest pieces are taken as the components a painter would name - on
    the M16A4 the receiver at 19%, the handguard-and-barrel at 18% and the stock
    at 10% - and every smaller piece joins whichever of them it sits nearest.
    The magazine and the carry handle then go with the receiver because that is
    what they are bolted to, instead of with whatever falls on their side of a
    line. Seeds are chosen for size *and* separation, so two seeds cannot land on
    the same component and leave a third of the gun unrepresented.
    """
    if len(parts) < regions:
        return assign(parts, regions, axis)
    if axis is None:
        axis = _longest_axis(parts)
    if len(parts) == regions:
        # every piece is its own region - what seeding would converge to, without
        # the cubic cost (739 pieces of the AR-15 took 27 s)
        groups = [[p] for p in sorted(parts, key=lambda p: p['centre'][axis])]
        return groups, [p['uvArea'] for p, in groups]
    ordered = sorted(parts, key=lambda p: -p['uvArea'])
    seeds = [ordered[0]]
    for _ in range(regions - 1):
        best, best_score = None, -1.0
        for part in ordered:
            if any(part is seed for seed in seeds):
                continue
            gap = min(_distance(part['centre'], seed['centre']) for seed in seeds)
            score = part['uvArea'] * gap
            if score > best_score:
                best, best_score = part, score
        if best is None:
            break
        seeds.append(best)
    centres = [list(seed['centre']) for seed in seeds]
    groups = [[] for _ in centres]
    for _ in range(max(1, passes)):
        groups = [[] for _ in centres]
        for part in parts:
            nearest = min(range(len(centres)), key=lambda i: _distance(part['centre'], centres[i]))
            groups[nearest].append(part)
        moved = False
        for index, group in enumerate(groups):
            if not group:
                continue
            weight = sum(p['uvArea'] for p in group) or float(len(group))
            centre = [sum(p['centre'][k]*(p['uvArea'] or 1.0) for p in group)/weight for k in range(3)]
            if _distance(centre, centres[index]) > 1e-6:
                moved = True
            centres[index] = centre
        if not moved:
            break
    # An empty region is unpaintable, so give it back the piece that most wants one.
    for index, group in enumerate(groups):
        if group:
            continue
        donor = max(range(len(groups)), key=lambda i: len(groups[i]))
        if len(groups[donor]) < 2:
            return assign(parts, regions, axis)
        take = max(groups[donor], key=lambda p: _distance(p['centre'], centres[donor]))
        groups[donor].remove(take)
        groups[index] = [take]
        centres[index] = list(take['centre'])
    # Name them along the model so A and C are its two ends, whatever order the
    # seeds were found in - the labels have to mean the same thing every time.
    order = sorted(range(len(groups)), key=lambda i: centres[i][axis])
    groups = [groups[i] for i in order]
    return groups, [sum(p['uvArea'] for p in group) for group in groups]


def _distance(a, b):
    return ((a[0]-b[0])**2 + (a[1]-b[1])**2 + (a[2]-b[2])**2) ** 0.5


def assign(islands, regions=3, axis=None):
    """Group islands into bands along the model's longest axis.

    Balancing by area alone scatters the regions: a rifle has hundreds of small
    charts, and spreading them evenly paints the gun in confetti rather than in
    parts. Sorting by position along the longest axis first keeps each region
    contiguous on the model - muzzle, receiver, stock - and worth painting
    separately.

    Where to cut needs more care than crossing each third of the running area.
    One island can be most of the model: the machete is three charts, the first
    holding 76% of the UV area, and a running-total cut jumps straight from band
    A to band C and leaves **band B empty** - a part the user can select, paint,
    and see nothing happen. So each band closes at whichever island leaves it
    nearest its fair share of what is left, and never closes empty, which costs
    nothing on models with hundreds of charts and is the whole difference on
    models with three.
    """
    if axis is None:
        axis = _longest_axis(islands)
    order = sorted(islands, key=lambda i: i['centre'][axis])
    out = [[] for _ in range(regions)]
    totals = [0.0] * regions
    remaining = sum(i['uvArea'] for i in order)
    band = 0
    for index, island in enumerate(order):
        after = len(order) - index - 1            # islands past this one
        bands_after = regions - band - 1          # bands still to open after this one
        if out[band] and band < regions - 1 and after >= bands_after - 1:
            target = remaining/(regions - band)
            held = totals[band]
            stopping_is_closer = abs(held - target) <= abs(held + island['uvArea'] - target)
            if stopping_is_closer or after < bands_after:
                remaining -= held
                band += 1
        out[band].append(island)
        totals[band] += island['uvArea']
    return out, totals


def _longest_axis(islands):
    if not islands:
        return 0
    lows = [min(i['centre'][k] for i in islands) for k in range(3)]
    highs = [max(i['centre'][k] for i in islands) for k in range(3)]
    return max(range(3), key=lambda k: highs[k] - lows[k])


def _piece(mesh, triangles):
    area, centre = 0.0, [0.0, 0.0, 0.0]
    for tri in triangles:
        uvs = [mesh.uvs[j] for j in tri] if mesh.uvs else [(0.0, 0.0)]*3
        area += abs((uvs[1][0]-uvs[0][0]) * (uvs[2][1]-uvs[0][1])
                    - (uvs[2][0]-uvs[0][0]) * (uvs[1][1]-uvs[0][1])) / 2
        for j in tri:
            for k in range(3):
                centre[k] += mesh.positions[j][k]
    weight = max(1, len(triangles)*3)
    return {'triangles': triangles, 'uvArea': area, 'centre': [c/weight for c in centre], 'weight': weight}


def split_by_facing(mesh, parts, limit, grid=2048):
    """Divide worn items by which way their surface faces, not by flat planes.

    A shirt or a helmet is one welded shell with a few large UV charts, so the
    weapon rule - cut anything too long across its longest axis - slices a torso
    into horizontal slabs. Grouping its triangles by the dominant direction of
    their normal instead gives the regions a painter names: front, back, the two
    sides, top and underside (a visor, a crown, sleeves pointing out sideways),
    each kept as connected surface so a region never scatters across the model.
    """
    if not mesh.positions:
        return parts
    lows = [min(p[k] for p in mesh.positions) for k in range(3)]
    spans = [max(1e-9, max(p[k] for p in mesh.positions) - lows[k]) for k in range(3)]
    welded = {}
    point = [welded.setdefault(tuple(int((p[k]-lows[k])/spans[k]*grid) for k in range(3)), i)
             for i, p in enumerate(mesh.positions)]
    out = []
    for part in parts:
        tris = part['triangles']
        points = [mesh.positions[v] for t in tris for v in t]
        extent = max(max(p[k] for p in points) - min(p[k] for p in points) for k in range(3))
        if extent <= limit or len(tris) < 16:
            out.append(part)
            continue
        facing = {}
        for tri in tris:
            a, b, c = (mesh.positions[v] for v in tri)
            u = [b[k]-a[k] for k in range(3)]
            w = [c[k]-a[k] for k in range(3)]
            n = [u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0]]
            axis = max(range(3), key=lambda k: abs(n[k]))
            facing.setdefault((axis, n[axis] >= 0), []).append(tri)
        pieces = []
        for group in facing.values():
            # connected surface within one facing, joined through welded corners
            parent = {}

            def find(x):
                parent.setdefault(x, x)
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x
            for tri in group:
                r = find(point[tri[0]])
                for v in tri[1:]:
                    other = find(point[v])
                    if other != r:
                        parent[other] = r
            buckets = {}
            for tri in group:
                buckets.setdefault(find(point[tri[0]]), []).append(tri)
            pieces.extend(buckets.values())
        if len(pieces) < 2:
            out.append(part)
        else:
            out.extend(_piece(mesh, p) for p in pieces)
    return out


# A piece holding less than this share of the mesh's UV area is a button, a seam
# strip or a stitch, not a part anyone paints on its own.
MIN_PART_SHARE = 0.004


def merge_small(mesh, parts, keep=3):
    total = sum(p['uvArea'] for p in parts) or 1.0
    big = [p for p in parts if p['uvArea'] >= total*MIN_PART_SHARE]
    small = [p for p in parts if p['uvArea'] < total*MIN_PART_SHARE]
    if len(big) < keep or not small:
        return parts
    merged = {id(p): list(p['triangles']) for p in big}
    for s in small:
        host = min(big, key=lambda p: _distance(p['centre'], s['centre']))
        merged[id(host)].extend(s['triangles'])
    return [_piece(mesh, merged[id(p)]) for p in big]


def render(model, size=512, regions=3, organic=False):
    """Paint-mask images in the model's own UV layout.

    Returns the classic RGBA mask - one channel per region, which is the format
    the client's own ``_PM.dds`` uses and all its shader can select - plus, when
    more than three regions are asked for, one single-channel image per region.

    Three is not a limit of the model or of this tool; it is how many colour
    channels one mask has. The build already gives every region its *own*
    material effect, and an effect carries its own ``maskTexture``, sampled as
    red and multiplied into its coverage. Handing each region effect its own
    image instead of a channel of a shared one lifts the ceiling from three to
    as many regions as the client will stack, which is why A to H is possible at
    all. How many it will actually stack has not been confirmed in game.
    """
    if not 16 <= size <= 4096 or size & (size-1):
        raise ValueError('Mask size must be a power of two between 16 and 4096')
    grouped, totals, regions, asked, islands, axis, basis = group_parts(model, regions, organic)
    return _draw(model, size, grouped, totals, regions, asked, islands, axis, basis)


def group_parts(model, regions=3, organic=False):
    """The model's parts grouped into regions, in the order ``render`` numbers them
    (group i is part number i+1 in the index map)."""
    if not 2 <= regions <= MAX_REGIONS:
        raise ValueError(f'Regions must be between 2 and {MAX_REGIONS}')
    asked = regions
    islands = []
    for number, mesh in enumerate(model.meshes):
        reach = max((max(p[k] for p in mesh.positions) - min(p[k] for p in mesh.positions))
                    for k in range(3)) if mesh.positions else 1.0
        # Worn items (helmets, clothing, packs) are divided by surface facing;
        # weapons keep the across-the-longest-axis cut that finds stocks and barrels.
        pieces = (split_by_facing(mesh, fine_parts(mesh), reach * OVERSIZED) if organic
                  else cut_oversized(mesh, fine_parts(mesh), reach * OVERSIZED))
        if organic:
            pieces = merge_small(mesh, pieces, keep=min(regions, 3))
        for piece in pieces:
            piece['mesh'] = number       # triangles index THIS mesh's vertices
        islands.extend(pieces)
    # Fall back only when the model genuinely has nothing to group - not merely
    # fewer pieces than were asked for. Comparing against the request meant that
    # asking for every part of the M16A4 (206 pieces) decided 206 was "not enough"
    # for 255 and threw the pieces away for 424 UV charts, which is the thing the
    # pieces exist to replace. The count is capped to what exists a few lines down.
    solid = len(islands) >= min(regions, 3)
    basis = ("the model's own parts, cut where it is separate in space or in its UV layout, "
             "and across anything still too long to be one part")
    if not solid:
        # A model built as one closed shell welds into a single piece, and there
        # is nothing to group. Its UV charts are then the only division it has.
        islands = []
        for number, mesh in enumerate(model.meshes):
            for island in uv_islands(mesh):
                island['mesh'] = number
                islands.append(island)
        basis = 'UV islands of the model itself, banded'
    if not islands:
        raise ValueError('This model has no geometry to divide into parts')
    # A model cannot be cut into more parts than it is built from. Asking for
    # eight on a four-piece model used to return four regions and four blank ones
    # the user could select and paint to no effect, so the count is capped at what
    # the geometry actually offers and the report says what was given.
    regions = max(1, min(regions, len(islands)))
    axis = _longest_axis(islands)
    grouped, totals = (assign_parts(islands, regions, axis) if solid
                       else assign(islands, regions, axis))
    return grouped, totals, regions, asked, islands, axis, basis


def _draw(model, size, grouped, totals, regions, asked, islands, axis, basis):
    pixels = bytearray(size*size*4)
    # Which region each texel belongs to, as a level in red: region i reads back as
    # (i+1)/8. One image the preview can decode for any number of regions, where a
    # channel-per-region mask runs out at three.
    index_map = bytearray(size*size*4)
    separate = []
    for index, group in enumerate(grouped):
        own = bytearray(size*size*4) if 3 < regions <= EFFECT_REGION_LIMIT else None
        number = index + 1                   # the part number itself, stored exactly
        for island in group:
            for tri in island['triangles']:
                corners = [_uv_of(model, tri, k, island.get('mesh')) for k in range(3)]
                if index < 3:
                    _fill(pixels, size, corners, index)
                _fill(index_map, size, corners, 0, value=number & 255)
                if number > 255:
                    _fill(index_map, size, corners, 1, value=number >> 8)
                if own is not None:
                    for channel in range(3):
                        _fill(own, size, corners, channel)
        if own is not None:
            for at in range(3, len(own), 4):
                own[at] = 255
            separate.append(own)
    for at in range(3, len(index_map), 4):
        index_map[at] = 255
    for at in range(3, len(pixels), 4):
        pixels[at] = 255
    covered = sum(1 for at in range(0, len(pixels), 4) if any(pixels[at:at+3]))
    total = sum(totals) or 1
    report = {'size': size, 'islands': len(islands), 'axis': 'xyz'[axis],
              'regions': [{'region': REGIONS[i], 'islands': len(grouped[i]),
                           'shareOfUvArea': round(totals[i]/total, 4)} for i in range(regions)],
              'coverage': round(covered/(size*size), 4),
              'parts': len(islands), 'regionCount': regions, 'regionsAsked': asked,
              'perRegionMasks': bool(separate),
              'tooManyForEffects': regions > EFFECT_REGION_LIMIT,
              'derivedFrom': basis + ' along its longest axis'}
    return pixels, report, separate, index_map


def _uv_of(model, tri, k, mesh_index=None):
    # A piece's triangles index its own mesh. Searching every mesh for the first
    # one long enough read mesh 0's UVs for pieces of meshes 1+, which painted
    # the parts of multi-mesh models (a body and its clothing) into wrong texels.
    if mesh_index is not None and mesh_index < len(model.meshes):
        uvs = model.meshes[mesh_index].uvs
        return uvs[tri[k]] if tri[k] < len(uvs) else (0.0, 0.0)
    for mesh in model.meshes:
        if tri[k] < len(mesh.uvs):
            return mesh.uvs[tri[k]]
    return (0.0, 0.0)


def _fill(pixels, size, uvs, channel, value=255):
    points = [(u*size, v*size) for u, v in uvs]
    area = ((points[1][0]-points[0][0]) * (points[2][1]-points[0][1])
            - (points[2][0]-points[0][0]) * (points[1][1]-points[0][1]))
    if abs(area) < 1e-9:
        return
    x0 = max(0, int(min(p[0] for p in points)))
    x1 = min(size-1, int(max(p[0] for p in points)) + 1)
    y0 = max(0, int(min(p[1] for p in points)))
    y1 = min(size-1, int(max(p[1] for p in points)) + 1)
    for y in range(y0, y1+1):
        py = y + 0.5
        for x in range(x0, x1+1):
            px = x + 0.5
            w0 = ((points[1][0]-px)*(points[2][1]-py) - (points[2][0]-px)*(points[1][1]-py)) / area
            if w0 < -1e-6:
                continue
            w1 = ((points[2][0]-px)*(points[0][1]-py) - (points[0][0]-px)*(points[2][1]-py)) / area
            if w1 < -1e-6:
                continue
            if 1.0 - w0 - w1 < -1e-6:
                continue
            at = (y*size + x)*4
            pixels[at+channel] = value


def mesh_fingerprint(model):
    """Identity of a model's geometry, for spotting the same mesh in another build."""
    digest = hashlib.sha256()
    for mesh in model.meshes:
        digest.update(struct.pack('<I', len(mesh.positions)))
        for position in mesh.positions:
            digest.update(struct.pack('<3f', *position))
    return digest.hexdigest()


PAINT_MASK_SEMANTIC = '739857270'
# An actor can declare a flat placeholder against the paint-mask semantic, which
# means "no regions". Borrowing one gives a single undivided surface - the exact
# problem a derived mask exists to solve - so it does not count as having a mask.
NEUTRAL_MASKS = ('white.dds', 'white_mask.dds', 'black.dds', 'grey.dds', 'gray.dds')


def declared_mask(studio, actor_name):
    """The paint mask an actor declares, which lives in its ADR aliases.

    Not in the mesh: a DME lists the textures its material block binds, and the
    paint mask is not one of them - the ADR names it against the paint-mask
    semantic. Looking only at the mesh misses every mask there is.
    """
    try:
        actor = studio.actor(actor_name)
    except (ValueError, OSError, KeyError):
        return None
    for alias in actor.get('aliases', []):
        if alias.get('semanticHash') != PAINT_MASK_SEMANTIC:
            continue
        name = alias.get('textureName', '')
        if name and name.lower() not in NEUTRAL_MASKS and studio.packs.find(name):
            return name
    return None


def matching_client_mask(model, client_studio, candidates):
    """A hand-authored mask from the installed client, when its mesh is the same one.

    Exact beats derived: if the older model and a client model are the same
    geometry, the client's own mask lands on the right parts and nothing has to
    be inferred.
    """
    wanted = mesh_fingerprint(model)
    for actor in candidates:
        name = declared_mask(client_studio, actor)
        if not name:
            continue
        try:
            _, _, other, _ = client_studio.model(actor)
        except (ValueError, OSError, KeyError):
            continue
        if mesh_fingerprint(other) == wanted:
            return actor, name
    return None, None
