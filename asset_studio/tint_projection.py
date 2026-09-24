"""Colour-layer coordinates recovered from character.dx11efb pixel shader.

Decals use a border sampler; tiled tints wrap. Rasterisation into UV0 is a
bake: overlapping UV charts can only retain one of several surface values.
"""
import math
from .transfer import sample_bilinear

# The most UV tiles one face may be repeated through; more is broken geometry.
MAX_REPEAT_TILES = 16


def vector(params, key, fallback):
    row = params.get(key, {})
    return tuple(float(row.get(f'FLOAT{i+1}_DEFAULT', v)) for i, v in enumerate(fallback))


def enabled(params, key):
    return bool(params.get(key, {}).get('BOOLEAN_DEFAULT', False))


def decal_uv(u, v, params):
    tx, ty = vector(params, 'DecalTintTranslation', (0., 0.))
    sx, sy = vector(params, 'DecalTintScale', (1., 1.))
    if abs(sx) < 1e-9 or abs(sy) < 1e-9:
        raise ValueError('Decal scale must be nonzero')
    angle, = vector(params, 'DecalTintRotation', (0.,))
    c, s = math.cos(angle), math.sin(angle)
    x, y = (u-tx)/sx, (v-ty)/sy
    x, y = x*c-y*s, x*s+y*c
    return (.5-x if enabled(params, 'DecalTintFlipU') else .5+x), .5+y


def tile_uv(u, v, params):
    tx, ty = vector(params, 'TilingTintTranslation', (0., 0.))
    scale, = vector(params, 'TilingTintScale', (1.,))
    angle, = vector(params, 'TilingTintRotation', (0.,))
    c, s = math.cos(angle), math.sin(angle)
    x, y = (u-tx)*scale, (v-ty)*scale
    x, y = x*c-y*s, x*s+y*c
    return (-x if enabled(params, 'TilingTintFlipU') else x), y


def sample_decal(image, u, v, params):
    u, v = decal_uv(u, v, params)
    return sample_bilinear(image, u, v, False) if 0 <= u < 1 and 0 <= v < 1 else bytes(4)


def _planar_axes(params):
    return [axes for (key, axes) in [('Front', (1,0)), ('Top', (0,2)), ('Side', (1,2))]
            if enabled(params, 'DecalTintUsePlanar'+key)]


def readable_side(params):
    """(axis, sign): the side a single planar decal reads the right way round from.

    A planar decal goes straight through the model, so it reads correctly on one
    side and mirrored on the other. Where a model's two sides share texels, a bake
    can hold only one of them, and it should be the readable one: the far side then
    shows it mirrored, as the game draws it. From side s of the projection axis k,
    the camera looks along -s*k with Y up (Z up for a top projection); the logo reads
    correctly when the map from screen (right, up) to image (x, down) flips handedness,
    i.e. its determinant is negative. None when the decal is not one planar projection."""
    planar = _planar_axes(params)
    if len(planar) != 1:
        return None
    i, j = planar[0]
    k = 3 - i - j
    sx, sy = vector(params, 'DecalTintScale', (1., 1.))
    handed = (1 if sx*sy > 0 else -1) * (-1 if enabled(params, 'DecalTintFlipU') else 1)
    up = [0., 0., 1.] if k == 1 else [0., 1., 0.]
    for side in (1, -1):
        d = [0., 0., 0.]
        d[k] = -side
        right = [d[1]*up[2]-d[2]*up[1], d[2]*up[0]-d[0]*up[2], d[0]*up[1]-d[1]*up[0]]
        if (right[i]*up[j] - up[i]*right[j]) * handed < 0:
            return k, side
    return k, 1


def decal_vertex_coordinates(mesh, params):
    """Where each vertex falls in the decal, when the decal is not laid out in the main UVs.

    A decal placed through the second UV set, or projected in model space, is a
    property of the SURFACE. Baking it into the colour map only works where a
    texel belongs to one piece of surface, and cars do not honour that: the two
    sides of the police car share their texels, so "POLICE" and its mirror image
    were baked on top of each other, and most of the ATV lies outside the unit
    UV tile, so its hood decal had no texel to go to at all. A viewer can draw
    the decal where the game does - per vertex, in decal space, which is exact
    because the placement is affine. None when the decal belongs to the main
    UVs (a bake is then exact) or cannot be given as one coordinate set.
    """
    planar = _planar_axes(params)
    if len(planar) > 1:
        return None
    if planar:
        i, j = planar[0]
        size = max(.000001, vector(params, 'DecalTintModelSize', (100.,))[0]*.01)
        source = [(p[i]/size, p[j]/size) for p in mesh.positions]
    elif enabled(params, 'DecalMainUV') or not mesh.uvs1:
        # A main-UV decal bakes exactly while the mesh keeps to the unit tile.
        # Past it the colour map repeats and the decal does not: the game
        # samples a decal with a border, so a face unwrapped at u 1..2 shares
        # the texels of the decal without wearing it. That is how a car keeps
        # its decals off the interior, whose unwrap lies wholly outside the tile.
        if all(0 <= u <= 1 and 0 <= v <= 1 for u, v in mesh.uvs):
            return None
        source = mesh.uvs
    else:
        source = mesh.uvs1
    return [decal_uv(u, v, params) for u, v in source]


def project_layers(mesh, maps, params, width, height, prefer_readable=False):
    """Evaluate surface-space tint maps at UV0 texel centres.

    Where faces overlap in the colour map the last face in mesh order owns the
    texel. Faces are therefore walked backwards and a texel is evaluated once,
    by its owner: a parachute canopy stacks nine faces on every texel, and
    sampling all nine to keep one made its preview take two minutes.

    With prefer_readable, a planar decal's texels shared by both sides of the model
    go to the faces on its readable side (readable_side), so the bake holds one clean
    logo instead of the two projections interleaved - the "joined" logos. Texels only
    the far side uses still get the far side's own (mirrored) projection.
    """
    decal = maps.get('DecalTint') if enabled(params, 'ShowDecalTint') else None
    tile = maps.get('TilingTint') if enabled(params, 'ShowTilingTint') else None
    if not decal and not tile:
        return {}
    outputs = {name: bytearray(width*height*4) for name, image in
               [('DecalTint', decal), ('TilingTint', tile)] if image}
    placed_decal, placed_tile = outputs.get('DecalTint'), outputs.get('TilingTint')
    planar = _planar_axes(params)
    dsize = max(.000001, vector(params, 'DecalTintModelSize', (100.,))[0]*.01)
    tsize = max(.000001, vector(params, 'TilingTintModelSize', (100.,))[0]*.01)
    tri_tile = enabled(params, 'TilingTintUseTriPlanar')
    main_uv = enabled(params, 'DecalMainUV')
    second = mesh.uvs1 or mesh.uvs
    positions, normals = mesh.positions, mesh.normals
    need_position = bool((decal and planar) or (tile and tri_tile))
    empty = bytes(4)

    # The placements are constants of the skin: read them once, not per texel.
    if decal:
        d_tx, d_ty = vector(params, 'DecalTintTranslation', (0., 0.))
        d_sx, d_sy = vector(params, 'DecalTintScale', (1., 1.))
        if abs(d_sx) < 1e-9 or abs(d_sy) < 1e-9:
            raise ValueError('Decal scale must be nonzero')
        d_angle, = vector(params, 'DecalTintRotation', (0.,))
        d_c, d_s = math.cos(d_angle), math.sin(d_angle)
        d_flip = enabled(params, 'DecalTintFlipU')

        def stamp(u, v):
            x, y = (u-d_tx)/d_sx, (v-d_ty)/d_sy
            x, y = x*d_c-y*d_s, x*d_s+y*d_c
            u, v = (.5-x if d_flip else .5+x), .5+y
            return sample_bilinear(decal, u, v, False) if 0 <= u < 1 and 0 <= v < 1 else empty
    if tile:
        t_tx, t_ty = vector(params, 'TilingTintTranslation', (0., 0.))
        t_scale, = vector(params, 'TilingTintScale', (1.,))
        t_angle, = vector(params, 'TilingTintRotation', (0.,))
        t_c, t_s = math.cos(t_angle), math.sin(t_angle)
        t_flip = enabled(params, 'TilingTintFlipU')

        def read(u, v):
            x, y = (u-t_tx)*t_scale, (v-t_ty)*t_scale
            x, y = x*t_c-y*t_s, x*t_s+y*t_c
            return sample_bilinear(tile, (-x if t_flip else x) % 1, y % 1, True)

    # 2: owned by a face lying in the unit tile. 1: reached only by a face from
    # a further tile, through the repeat. 0: not reached.
    owner = bytearray(width*height)
    order = range(len(mesh.indices)//3*3-3, -1, -3)
    side = readable_side(params) if (decal and prefer_readable) else None
    if side and normals:
        k, sign = side
        # stable: within each side the usual last-face-wins order is kept
        order = sorted(order, key=lambda st: 0 if sum(normals[mesh.indices[st+q]][k] for q in range(3))*sign > 0 else 1)
    for start in order:
        i0, i1, i2 = mesh.indices[start:start+3]
        home = [(mesh.uvs[i][0]*width, mesh.uvs[i][1]*height) for i in (i0, i1, i2)]
        # The colour map repeats, and an ATV uses that: three quarters of its
        # surface lies in UV tiles beyond the first. Those faces read the same
        # texels, so a tiling layer has to be laid through them as well or the
        # pattern stops wherever the unwrap leaves the unit square. A decal is
        # not repeated this way: stamped on shared texels it would show up on
        # every face that shares them.
        low_u, low_v = math.floor(min(p[0] for p in home)/width), math.floor(min(p[1] for p in home)/height)
        tiles_u = range(low_u, max(low_u+1, math.ceil(max(p[0] for p in home)/width)))
        tiles_v = range(low_v, max(low_v+1, math.ceil(max(p[1] for p in home)/height)))
        if len(tiles_u)*len(tiles_v) > MAX_REPEAT_TILES:
            # A face spread over hundreds of UV tiles is broken geometry, not a
            # surface: the KotK AK-47 has two whose v runs 0..512, and laying the
            # tiling layer through every repeat of them took more time than the
            # other 5,173 faces together. Only its own tile is drawn.
            tiles_u = range(0, 1) if low_u <= 0 < tiles_u.stop else range(0)
            tiles_v = range(0, 1) if low_v <= 0 < tiles_v.stop else range(0)
        for tile_u in tiles_u:
            for tile_v in tiles_v:
                first = tile_u == 0 and tile_v == 0
                if not first and not tile:
                    continue
                rank = 2 if first else 1
                pts = [(p[0]-tile_u*width, p[1]-tile_v*height) for p in home]
                a, b, c = pts
                area = (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
                if abs(area) < 1e-9:
                    continue
                x_lo = max(0, math.floor(min(p[0] for p in pts)))
                x_hi = min(width, math.ceil(max(p[0] for p in pts)))
                for y in range(max(0, math.floor(min(p[1] for p in pts))), min(height, math.ceil(max(p[1] for p in pts)))):
                    py = y+.5
                    # Along a row each barycentric weight is linear in px, so the
                    # texels inside the triangle are one span, solved here, rather
                    # than every texel of the bounding box being tested. Long thin
                    # triangles lying diagonally in UV (the KotK AK-47) were almost
                    # all bounding box: 15 s of their 19 s went on rejected texels.
                    a0 = (b[0]*(c[1]-py)-c[0]*(b[1]-py))/area
                    s0 = (b[1]-c[1])/area
                    a1 = (c[0]*(a[1]-py)-a[0]*(c[1]-py))/area
                    s1 = (c[1]-a[1])/area
                    lo, hi = x_lo+.5, x_hi-.5
                    for base, slope in ((a0, s0), (a1, s1), (1-a0-a1, -s0-s1)):
                        if slope > 1e-12:
                            lo = max(lo, (-1e-6-base)/slope)
                        elif slope < -1e-12:
                            hi = min(hi, (-1e-6-base)/slope)
                        elif base < -1e-6:
                            lo, hi = 1., 0.
                            break
                    if lo > hi:
                        continue
                    # one texel of slack each side; the exact test below decides
                    for x in range(max(x_lo, math.ceil(lo-.5)-1), min(x_hi, math.floor(hi-.5)+2)):
                        if owner[y*width+x] >= rank:
                            continue
                        px = x+.5
                        w0 = ((b[0]-px)*(c[1]-py)-(c[0]-px)*(b[1]-py))/area
                        w1 = ((c[0]-px)*(a[1]-py)-(a[0]-px)*(c[1]-py))/area
                        w2 = 1-w0-w1
                        if w0 < -1e-6 or w1 < -1e-6 or w2 < -1e-6:
                            continue
                        owner[y*width+x] = rank
                        at = (y*width+x)*4
                        u1 = second[i0][0]*w0+second[i1][0]*w1+second[i2][0]*w2
                        v1 = second[i0][1]*w0+second[i1][1]*w1+second[i2][1]*w2
                        if need_position:
                            p = [positions[i0][k]*w0+positions[i1][k]*w1+positions[i2][k]*w2 for k in range(3)]
                        if decal and first:
                            coords = [(p[i]/dsize, p[j]/dsize) for i, j in planar] if planar else [((px/width, py/height) if main_uv else (u1, v1))]
                            value = empty
                            for u, v in coords:
                                value = stamp(u, v)
                                if value[3]:
                                    break
                            placed_decal[at:at+4] = value
                        if tile:
                            if tri_tile:
                                n = [normals[i0][k]*w0+normals[i1][k]*w1+normals[i2][k]*w2 for k in range(3)]
                                length = math.sqrt(sum(v*v for v in n)) or 1
                                wy, wz = abs(n[1]/length)**7, abs(n[2]/length)**7
                                tx, ty, tz = read(p[1]/tsize, p[2]/tsize), read(p[0]/tsize, p[2]/tsize), read(p[1]/tsize, p[0]/tsize)
                                value = bytes(round((tx[k]*(1-wy)+ty[k]*wy)*(1-wz)+tz[k]*wz) for k in range(4))
                            else:
                                value = read(u1, v1)
                            placed_tile[at:at+4] = value
    return {name: (width, height, rgba) for name, rgba in outputs.items()}
