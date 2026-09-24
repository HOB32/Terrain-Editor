"""Aiming a pattern at a direction on the model, and cutting a model into parts.

Both of these used to be done by hand with raw numbers, and both had a failure
that only showed on real assets: a uvScroll typed in by eye runs the wrong way on
half the arsenal, and a band cut on running area leaves an empty part on a model
with few UV charts. The cases below pin the arithmetic; test_pack1.ClientModelParts
pins the same behaviour against the installed build.
"""
import math
import unittest

from asset_studio import motion
from asset_studio.paintmask import assign


class Mesh:
    def __init__(self, positions, uvs, indices):
        self.positions, self.uvs, self.indices = positions, uvs, indices


class Model:
    def __init__(self, *meshes):
        self.meshes = list(meshes)


def quad(u_axis=0, v_axis=1, u_scale=1.0, v_scale=1.0, flip=False):
    """A two-triangle patch whose +U runs along `u_axis` at `u_scale` metres."""
    def point(u, v):
        p = [0.0, 0.0, 0.0]
        p[u_axis] = (1 - u if flip else u) * u_scale
        p[v_axis] = v * v_scale
        return tuple(p)
    positions = [point(0, 0), point(1, 0), point(1, 1), point(0, 1)]
    uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    return Mesh(positions, uvs, [0, 1, 2, 0, 2, 3])


class MeasuringTheFrame(unittest.TestCase):
    def test_a_clean_unwrap_reads_its_own_scale(self):
        # +U spans 2 m along X, +V spans 1 m along Y; X is the longer axis.
        frame = motion.frame(Model(quad(0, 1, 2.0, 1.0)))
        self.assertEqual(frame['axes'], [0, 1])
        self.assertAlmostEqual(frame['metresPerU'], 2.0, places=5)
        self.assertAlmostEqual(frame['metresPerV'], 1.0, places=5)
        self.assertAlmostEqual(frame['coherence'], 1.0, places=5)
        self.assertTrue(frame['conditioned'])

    def test_charts_that_disagree_score_low(self):
        # Two patches of equal area with +U pointing opposite ways along X.
        together = motion.frame(Model(quad(0, 1, 2.0, 1.0), quad(0, 1, 2.0, 1.0, flip=True)))
        self.assertLess(together['coherence'], 0.05)
        alone = motion.frame(Model(quad(0, 1, 2.0, 1.0)))
        self.assertGreater(alone['coherence'], 0.99)

    def test_a_model_with_no_uvs_is_refused_rather_than_guessed(self):
        bare = Mesh([(0, 0, 0), (1, 0, 0), (1, 1, 0)], [], [0, 1, 2])
        frame = motion.frame(Model(bare))
        self.assertFalse(frame['conditioned'])
        self.assertIsNone(motion.scroll_for(frame, 0, 0.15))


class AimingTheScroll(unittest.TestCase):
    def setUp(self):
        self.frame = motion.frame(Model(quad(0, 1, 2.0, 1.0)))

    def test_the_direction_round_trips(self):
        for degrees in (0, 37, 90, 180, 250, 359):
            scroll = motion.scroll_for(self.frame, degrees, 0.2, (1.5, 3.0))
            back = motion.read_scroll(self.frame, scroll, (1.5, 3.0))
            gap = abs((back['degrees'] - degrees + 180) % 360 - 180)
            self.assertLess(gap, 0.5, f'{degrees} came back as {back["degrees"]}')

    def test_reversing_negates_the_vector_exactly(self):
        forward = motion.scroll_for(self.frame, 0, 0.2, (1.5, 3.0))
        back = motion.scroll_for(self.frame, 180, 0.2, (1.5, 3.0))
        for a, b in zip(forward, back):
            self.assertAlmostEqual(a, -b, places=9)

    def test_the_magnitude_is_whatever_was_asked_for(self):
        # The point of aiming a unit vector: a badly conditioned frame can skew
        # the direction but can never inflate the numbers out of the game's range.
        awkward = motion.frame(Model(quad(0, 1, 2.0, 1.0), quad(0, 1, 0.02, 0.9)))
        for frame in (self.frame, awkward):
            for degrees in (0, 45, 200):
                scroll = motion.scroll_for(frame, degrees, 0.15, (2.0, 5.0))
                self.assertAlmostEqual(math.hypot(*scroll), 0.15, places=9)

    def test_rotation_is_carried_into_the_scroll(self):
        roll = math.radians(45)
        scroll = motion.scroll_for(self.frame, 0, 0.2, (1.0, 1.0), roll)
        self.assertAlmostEqual(motion.read_scroll(self.frame, scroll, (1.0, 1.0), roll)['degrees'] % 360,
                               0.0, places=3)
        # Reading it as the shader's own layout rotation would - which is what
        # editing uvScroll by hand does - misses by the roll itself.
        # How far out depends on how anisotropic the unwrap is: 26.6 deg on this
        # patch, 33 deg on the installed AR-15. Either way the pattern crawls
        # visibly across its own stripes instead of along them.
        naive = motion.read_scroll(self.frame, scroll, (1.0, 1.0), 0.0)['degrees']
        self.assertGreater(abs((naive + 180) % 360 - 180), 20)

    def test_tiling_skews_the_direction_and_is_accounted_for(self):
        square = motion.scroll_for(self.frame, 45, 0.2, (1.0, 1.0))
        stretched = motion.scroll_for(self.frame, 45, 0.2, (1.0, 6.0))
        self.assertGreater(abs(math.atan2(*square[::-1]) - math.atan2(*stretched[::-1])), 0.2)
        for tiling in ((1.0, 1.0), (1.0, 6.0)):
            scroll = motion.scroll_for(self.frame, 45, 0.2, tiling)
            self.assertLess(abs(motion.read_scroll(self.frame, scroll, tiling)['degrees'] - 45), 0.5)

    def test_a_still_pattern_reads_as_still(self):
        self.assertEqual(motion.read_scroll(self.frame, [0.0, 0.0])['magnitude'], 0.0)

    def test_speed_follows_the_measured_scale(self):
        # 2 m per U unit, one tile per UV unit: one tile per second is 2 m/s.
        speed = motion.speed_metres(self.frame, [1.0, 0.0], (1.0, 1.0))
        self.assertAlmostEqual(speed, 2.0, places=5)
        self.assertAlmostEqual(motion.speed_metres(self.frame, [1.0, 0.0], (2.0, 1.0)), 1.0, places=5)


class SizingThePattern(unittest.TestCase):
    def test_a_tile_can_be_asked_for_in_metres(self):
        frame = motion.frame(Model(quad(0, 1, 2.0, 1.0)))
        tiling = motion.tiling_for(frame, 0.5)
        self.assertAlmostEqual(tiling[0], 4.0, places=5)
        self.assertAlmostEqual(tiling[1], 2.0, places=5)
        self.assertAlmostEqual(motion.read_tiling(frame, tiling), 0.5, places=5)

    def test_a_nonsense_size_is_refused(self):
        frame = motion.frame(Model(quad(0, 1, 2.0, 1.0)))
        self.assertIsNone(motion.tiling_for(frame, 0))
        self.assertIsNone(motion.tiling_for(frame, -1))


def islands(*areas, spread=1.0):
    """Islands strung out along Z, in the order given."""
    return [{'centre': (0.0, 0.0, index*spread), 'uvArea': area, 'triangles': []}
            for index, area in enumerate(areas)]


class CuttingIntoParts(unittest.TestCase):
    def test_one_dominant_chart_no_longer_empties_a_region(self):
        # The machete: three charts, the first holding three quarters of the UV
        # area. Cutting on the running total skipped band B entirely.
        groups, totals = assign(islands(0.76, 0.12, 0.12), 3, axis=2)
        self.assertTrue(all(groups), 'every part must own at least one chart')
        self.assertTrue(all(t > 0 for t in totals), totals)

    def test_even_charts_split_evenly(self):
        groups, totals = assign(islands(*([1.0]*30)), 3, axis=2)
        for total in totals:
            self.assertAlmostEqual(total, 10.0, delta=1.0)

    def test_parts_stay_contiguous_along_the_axis(self):
        groups, _ = assign(islands(*([1.0]*12)), 3, axis=2)
        seen = [i['centre'][2] for group in groups for i in group]
        self.assertEqual(seen, sorted(seen), 'a part must not straddle another')

    def test_exactly_as_many_charts_as_parts(self):
        groups, totals = assign(islands(5.0, 1.0, 1.0), 3, axis=2)
        self.assertEqual([len(g) for g in groups], [1, 1, 1])

    def test_fewer_charts_than_parts_is_not_an_error(self):
        groups, totals = assign(islands(1.0, 1.0), 3, axis=2)
        self.assertEqual(sum(len(g) for g in groups), 2)

    def test_no_charts_at_all(self):
        groups, totals = assign([], 3, axis=2)
        self.assertEqual(totals, [0.0, 0.0, 0.0])


if __name__ == '__main__':
    unittest.main()
