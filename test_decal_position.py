"""A decal reaches another model by where it sits on the gun, not by its UV numbers.

The Patriotic AR-15's stripes are placed in the AR-15's decal unwrap. The M16A4's
decal unwrap is five times smaller and somewhere else, so the same placement
lands on nothing, and matching the two surfaces point by point fails as well - a
railed handguard and a round ribbed one do not correspond. The skin reached the
M16 with no stripes at all. These cases pin the replacement: the decal coordinate
is fitted over position along and up the source, then evaluated on the target.
"""
import unittest

from skin_transfer import decal_by_position


class Mesh:
    def __init__(self, positions, uvs, uvs1, indices):
        self.positions, self.uvs, self.uvs1, self.indices = positions, uvs, uvs1, indices


class Model:
    def __init__(self, *meshes):
        self.meshes = list(meshes)


def strip(length, height, cells, second):
    """A flat strip along z. `second(z, y)` gives the decal UVs of a point."""
    positions, uvs, uvs1, indices = [], [], [], []
    for i in range(cells+1):
        for j in (0, 1):
            z, y = length*i/cells, height*j
            positions.append((0.0, y, z))
            uvs.append((z/length, j*1.0))
            uvs1.append(second(z, y))
    for i in range(cells):
        a = i*2
        indices += [a, a+2, a+3, a, a+3, a+1]
    return Model(Mesh(positions, uvs, uvs1, indices))


RED = (4, 4, bytearray(b'\xff\x00\x00\xff'*16))
SIZE = 32


def placement(tx, ty, sx, sy):
    return {'DecalTintTranslation': {'FLOAT1_DEFAULT': tx, 'FLOAT2_DEFAULT': ty},
            'DecalTintScale': {'FLOAT1_DEFAULT': sx, 'FLOAT2_DEFAULT': sy}}


def columns_painted(rgba):
    """For each texture column, the share of its texels the decal reached."""
    return [sum(1 for y in range(SIZE) if rgba[(y*SIZE+x)*4+3])/SIZE for x in range(SIZE)]


class CarryingADecalByPosition(unittest.TestCase):
    def setUp(self):
        # Source: 1 m long, decal UVs at a uniform 1.4 per metre. The decal is
        # sized and placed to cover exactly the front half, z 0.5 to 1.0.
        self.source = strip(1.0, 0.2, 24, lambda z, y: (z*1.4, y*1.4))
        self.front_half = placement(1.05, 0.14, 0.70, 0.28)

    def test_it_lands_on_the_same_part_of_a_model_unwrapped_differently(self):
        # Target: twice as long, and its decal UVs are useless - all one point.
        target = strip(2.0, 0.5, 24, lambda z, y: (0.0, 0.0))
        rgba = decal_by_position(self.source, target, RED, SIZE, self.front_half)
        self.assertIsNotNone(rgba, 'a decal that covers half the source must be carried')
        painted = columns_painted(rgba)
        self.assertTrue(all(share == 0 for share in painted[:SIZE//2-2]), 'the rear half must stay clear')
        self.assertTrue(all(share > 0.9 for share in painted[SIZE//2+2:]), 'the front half must be covered')

    def test_the_artwork_arrives_not_just_the_outline(self):
        target = strip(2.0, 0.5, 24, lambda z, y: (0.0, 0.0))
        rgba = decal_by_position(self.source, target, RED, SIZE, self.front_half)
        at = (SIZE//2*SIZE + SIZE-4)*4
        self.assertEqual(bytes(rgba[at:at+4]), b'\xff\x00\x00\xff')

    def test_a_decal_that_covers_nothing_on_the_source_is_not_invented(self):
        nowhere = placement(40.0, 40.0, 0.70, 0.28)
        target = strip(2.0, 0.5, 24, lambda z, y: (0.0, 0.0))
        self.assertIsNone(decal_by_position(self.source, target, RED, SIZE, nowhere))

    def test_too_little_to_fit_a_position_from_is_refused(self):
        # Two cells of coverage is four triangles: not enough to trust a fit.
        sliver = placement(1.37, 0.14, 0.06, 0.28)
        target = strip(2.0, 0.5, 24, lambda z, y: (0.0, 0.0))
        self.assertIsNone(decal_by_position(self.source, target, RED, SIZE, sliver))


if __name__ == '__main__':
    unittest.main()
