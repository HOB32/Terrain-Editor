"""Where a pattern sits on a model, and which way it moves.

The shipped material effect animates a pattern with three vector4 parameters -
``uvTiling``, ``uvScroll``, ``uvOffset`` - each packing *two* 2D vectors, one per
pattern layer. Edited as four loose numbers they are close to unusable, for three
reasons this module exists to remove:

* **They are UV numbers, not directions.** ``uvScroll = 0.1 0 0 0`` runs from the
  muzzle to the stock on the AR-15 and from the stock to the muzzle on the
  Magnum flintlock, because the two models pack their charts with opposite
  conventions. Measured on the installed build, +U runs along the barrel at
  +0.27 m per UV unit on the AR-15 and -0.14 on the flintlock.
* **Scroll is in tile units, not UV units.** The shader samples
  ``pattern(R*(uv*tiling) + scroll*t + offset)``, so the scroll is added after
  the tiling divide: change the pattern size and the speed changes with it, and
  on non-square tiling the *direction* skews too.
* **Rotation does not carry.** ``textureRoll`` turns ``uv*tiling`` but not
  ``scroll``, so a rotated pattern crawls sideways across its own stripes.

So the tool works in what the eye actually judges - a direction along the model -
and solves for the numbers, while leaving the *magnitude* in the units the game's
own effects use, where every shipped value falls between 0.03 and 1.0. Everything
here is measured from the mesh; nothing is assumed about how a given model was
unwrapped, and where the measurement cannot support an answer the caller is told
rather than handed one.
"""
import math

# 0 deg points along the model's longest axis, 90 deg across it.
COMPASS = (('along', 0.0), ('diagonal', 45.0), ('across', 90.0),
           ('back-diagonal', 135.0), ('reverse', 180.0), ('across-back', 270.0))


def frame(model):
    """How the UV axes lie on the model, and how consistently.

    Returns the 2x2 matrix taking a UV rate to a rate in metres along the
    model's two longest bounding-box axes, plus a coherence in 0..1 saying how
    much the charts agree on that. A gun unwrapped in one piece scores near 1; a
    model whose charts are rotated against each other scores low, and no single
    scroll vector can make a pattern flow evenly over it - that is what the
    object-space "flow as one" mode is for, so the caller is told rather than
    handed a number that cannot work.
    """
    lows = [min(p[k] for m in model.meshes for p in m.positions) for k in range(3)]
    highs = [max(p[k] for m in model.meshes for p in m.positions) for k in range(3)]
    extent = [highs[k] - lows[k] for k in range(3)]
    order = sorted(range(3), key=lambda k: -extent[k])
    along, across = order[0], order[1]

    acc = [0.0, 0.0, 0.0, 0.0]
    total = 0.0
    heading = [0.0, 0.0]
    for mesh in model.meshes:
        positions, uvs, indices = mesh.positions, mesh.uvs, mesh.indices
        if not uvs:
            continue
        for i in range(0, len(indices) - 2, 3):
            a, b, c = indices[i], indices[i+1], indices[i+2]
            if max(a, b, c) >= len(positions) or max(a, b, c) >= len(uvs):
                continue
            e1 = [positions[b][k] - positions[a][k] for k in range(3)]
            e2 = [positions[c][k] - positions[a][k] for k in range(3)]
            du1, dv1 = uvs[b][0] - uvs[a][0], uvs[b][1] - uvs[a][1]
            du2, dv2 = uvs[c][0] - uvs[a][0], uvs[c][1] - uvs[a][1]
            determinant = du1*dv2 - du2*dv1
            if abs(determinant) < 1e-12:
                continue
            weight = abs(determinant)
            cell = [0.0, 0.0, 0.0, 0.0]
            for index, axis in ((0, along), (1, across)):
                cell[index] = (dv2*e1[axis] - dv1*e2[axis]) / determinant
            for index, axis in ((2, along), (3, across)):
                cell[index] = (-du2*e1[axis] + du1*e2[axis]) / determinant
            for k in range(4):
                acc[k] += cell[k] * weight
            length = math.hypot(cell[0], cell[1])
            if length > 1e-12:                    # which way +U points, unit length
                heading[0] += cell[0]/length * weight
                heading[1] += cell[1]/length * weight
            total += weight

    if not total:
        return {'axes': [along, across], 'matrix': [[0.0, 0.0], [0.0, 0.0]],
                'extent': extent, 'coherence': 0.0, 'conditioned': False,
                'metresPerU': 0.0, 'metresPerV': 0.0}
    acc = [v/total for v in acc]
    matrix = [[acc[0], acc[2]], [acc[1], acc[3]]]      # [[dU.along, dV.along], [dU.across, dV.across]]
    determinant = matrix[0][0]*matrix[1][1] - matrix[0][1]*matrix[1][0]
    scale = max(abs(v) for row in matrix for v in row) or 1.0
    return {'axes': [along, across], 'matrix': matrix, 'extent': extent,
            'coherence': round(math.hypot(heading[0]/total, heading[1]/total), 4),
            'conditioned': abs(determinant) > 1e-4 * scale * scale,
            'metresPerU': math.hypot(matrix[0][0], matrix[1][0]),
            'metresPerV': math.hypot(matrix[0][1], matrix[1][1])}


def _inverse(matrix):
    determinant = matrix[0][0]*matrix[1][1] - matrix[0][1]*matrix[1][0]
    if abs(determinant) < 1e-12:
        return None
    return [[matrix[1][1]/determinant, -matrix[0][1]/determinant],
            [-matrix[1][0]/determinant, matrix[0][0]/determinant]]


def _rotate(vector, radians):
    cos, sin = math.cos(radians), math.sin(radians)
    return [vector[0]*cos - vector[1]*sin, vector[0]*sin + vector[1]*cos]


def scroll_for(frame_, degrees, magnitude, tiling=(1.0, 1.0), roll=0.0):
    """The uvScroll pair that runs at `degrees` on the model, at `magnitude`.

    The frame sets the *direction* only; the magnitude is passed through in the
    game's own units, and that split is deliberate. Solving for a speed in
    centimetres per second means dividing by the measured metres-per-UV, and on
    a model whose charts disagree that average collapses towards zero and the
    answer explodes: the AK-47 asks for a uvScroll of -16.3 to move 15 cm/s,
    where no effect the game ships exceeds 1.0. Aiming a unit vector and keeping
    the length the author chose cannot blow up, and it keeps every value this
    tool writes inside the range the shipped effects already occupy.

    Tiling is applied before the direction is normalised, because the shader
    divides by it - the same scroll skews as the pattern is stretched - and the
    roll is applied after, because the shader rotates the layout but not the
    scroll, so a rotated pattern otherwise crawls across its own stripes.
    """
    inverse = _inverse(frame_['matrix'])
    if inverse is None or not frame_['conditioned']:
        return None
    radians = math.radians(degrees)
    wanted = [math.cos(radians), math.sin(radians)]
    uv = [inverse[0][0]*wanted[0] + inverse[0][1]*wanted[1],
          inverse[1][0]*wanted[0] + inverse[1][1]*wanted[1]]
    scaled = [-uv[0]*(tiling[0] or 1.0), -uv[1]*(tiling[1] or 1.0)]
    length = math.hypot(*scaled)
    if length < 1e-12:
        return None
    unit = _rotate([scaled[0]/length, scaled[1]/length], roll)
    return [unit[0]*magnitude, unit[1]*magnitude]


def read_scroll(frame_, scroll, tiling=(1.0, 1.0), roll=0.0):
    """Direction in degrees and magnitude for a uvScroll pair already set."""
    if not frame_['conditioned']:
        return None
    magnitude = math.hypot(scroll[0], scroll[1])
    if magnitude < 1e-12:
        return {'degrees': 0.0, 'magnitude': 0.0}
    unrolled = _rotate(list(scroll[:2]), -roll)
    uv = [-unrolled[0]/(tiling[0] or 1.0), -unrolled[1]/(tiling[1] or 1.0)]
    matrix = frame_['matrix']
    motion = [matrix[0][0]*uv[0] + matrix[0][1]*uv[1],
              matrix[1][0]*uv[0] + matrix[1][1]*uv[1]]
    if math.hypot(*motion) < 1e-15:
        return {'degrees': 0.0, 'magnitude': magnitude}
    return {'degrees': round(math.degrees(math.atan2(motion[1], motion[0])) % 360, 1),
            'magnitude': magnitude}


def speed_metres(frame_, scroll, tiling=(1.0, 1.0)):
    """How fast that scroll actually travels over the surface, in m/s.

    Only meaningful where the charts agree on a direction, so the caller is
    expected to show it alongside the coherence rather than on its own.
    """
    if not frame_['conditioned']:
        return None
    uv = [-scroll[0]/(tiling[0] or 1.0), -scroll[1]/(tiling[1] or 1.0)]
    matrix = frame_['matrix']
    motion = [matrix[0][0]*uv[0] + matrix[0][1]*uv[1],
              matrix[1][0]*uv[0] + matrix[1][1]*uv[1]]
    return math.hypot(*motion)


def tiling_for(frame_, metres):
    """The uvTiling pair that makes one tile span `metres` on the model.

    One tile covers ``1/tiling`` of a UV unit, so its physical length is that
    over the metres-per-UV the frame measured. Driving tiling from a real size
    is what keeps a pattern looking the same on a pistol and on a rifle instead
    of eight times coarser on the shorter model.
    """
    if metres <= 0 or not frame_['conditioned']:
        return None
    u = frame_['metresPerU']/metres
    v = frame_['metresPerV']/metres
    if u < 1e-6 or v < 1e-6:
        return None
    return [u, v]


def read_tiling(frame_, tiling):
    """Tile size in metres for a uvTiling pair, averaged over the two axes."""
    if not frame_['conditioned']:
        return None
    sizes = [frame_['metresPerU']/tiling[0] if tiling[0] else 0.0,
             frame_['metresPerV']/tiling[1] if tiling[1] else 0.0]
    sizes = [s for s in sizes if s > 1e-6]
    return sum(sizes)/len(sizes) if sizes else None


def describe(frame_):
    """A plain reading of how this model is unwrapped, for the UI to show."""
    axes = 'XYZ'
    along, across = frame_['axes']
    matrix = frame_['matrix']
    u_along, v_along = matrix[0][0], matrix[0][1]
    dominant = 'U' if abs(u_along) >= abs(v_along) else 'V'
    sign = u_along if dominant == 'U' else v_along
    return {'longAxis': axes[along], 'acrossAxis': axes[across],
            'lengthAlong': round(frame_['extent'][along], 4),
            'runsAlong': f'{"+" if sign >= 0 else "-"}{dominant}',
            'coherence': frame_.get('coherence', 0.0),
            'usable': bool(frame_['conditioned'])}
