import math
import unittest

from .dme import Layouts, Model
from . import transfer as T
from .test_tools import LAYOUTS, triangle_fixture


def quad_fixture(scale=1.0, uv_scale=1.0):
    """Two triangles forming a unit quad in the XY plane, scaled in world and UV.

    Scaling world and UV independently is the whole point: it is the only way to
    build a pair of models with a known, exact texel-density ratio.
    """
    import struct
    material = struct.pack('<4I', 123, 8, 1812334699, 0)
    dmat = b'DMAT' + struct.pack('<III', 1, 0, 1) + material
    data = b'DMOD' + struct.pack('<II', 4, len(dmat)) + dmat
    data += struct.pack('<6fI', 0, 0, 0, scale, scale, 0, 1)
    data += struct.pack('<8I', 0, 2, 0, 0xffffffff, 2, 2, 6, 4)
    corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
    data += struct.pack('<I', 12)
    for x, y in corners:
        data += struct.pack('<3f', x*scale, y*scale, 0)
    data += struct.pack('<I', 12)
    for x, y in corners:
        data += bytes([255, 128, 128, 0, 128, 255, 128, 255]) + struct.pack('<2e', x*uv_scale, y*uv_scale)
    data += struct.pack('<6H', 2, 1, 0, 3, 2, 0)
    data += struct.pack('<13I', 1, 0xffffffff, 0, 0, 0, 0, 0, 6, 0, 4, 0, 0, 0)
    return data


def checker(size, blocks=4):
    """A distinctive source texture: value encodes position, so a projection that
    moves or mirrors the image is visible in the numbers, not only by eye."""
    data = bytearray(size*size*4)
    for y in range(size):
        for x in range(size):
            at = (y*size+x)*4
            level = 255 if ((x*blocks//size) + (y*blocks//size)) % 2 else 40
            data[at:at+4] = bytes((level, x*255//max(1, size-1), y*255//max(1, size-1), 255))
    return size, size, bytes(data)


class Metrics(unittest.TestCase):
    def setUp(self):
        self.layouts = Layouts(LAYOUTS)

    def test_measures_world_and_uv_area_of_a_known_triangle(self):
        metrics = T.surface_metrics(Model(triangle_fixture(), self.layouts))
        self.assertAlmostEqual(metrics['worldArea'], 0.5, places=6)
        self.assertAlmostEqual(metrics['uvArea'], 0.5, places=4)
        self.assertAlmostEqual(metrics['uvPerMetre'], 1.0, places=4)
        self.assertEqual(metrics['degenerateUvTriangles'], 0)

    def test_texel_density_ratio_is_exact_for_a_known_pair(self):
        small = T.surface_metrics(Model(quad_fixture(scale=1.0), self.layouts))
        large = T.surface_metrics(Model(quad_fixture(scale=4.0), self.layouts))
        self.assertAlmostEqual(small['uvPerMetre'], 1.0, places=4)
        self.assertAlmostEqual(large['uvPerMetre'], 0.25, places=4)
        # Four times the surface under the same UV chart is four times coarser.
        self.assertAlmostEqual(T.scale_ratio(small, large), 4.0, places=4)
        self.assertAlmostEqual(T.scale_ratio(large, small), 0.25, places=4)

    def test_model_without_uvs_is_refused_rather_than_guessed(self):
        model = Model(quad_fixture(), self.layouts)
        for mesh in model.meshes:
            mesh.uvs = [(0., 0.)] * len(mesh.uvs)
        with self.assertRaisesRegex(ValueError, 'no usable UV'):
            T.surface_metrics(model)


class LayerClassification(unittest.TestCase):
    def test_a_mask_named_after_the_source_model_is_model_bound(self):
        self.assertTrue(T.model_bound('Material_Mask_RiotShotgun_Imperial.dds', 'Weapons_RiotShotgun_3P.adr'))
        # The actor carries a trailing number the texture does not.
        self.assertTrue(T.model_bound('Material_Mask_PumpShotgun_Imperial.dds', 'Weapons_PumpShotgun01_3P.adr'))
        self.assertTrue(T.model_bound('Material_Ramp_27_AR15.dds', 'Weapons_AR15_3P.adr'))

    def test_shared_textures_and_placeholders_are_not_model_bound(self):
        for name in ('Material_Alien_01.dds', 'FlowMap_02.dds', 'Beam_mask_Splash_02.dds',
                     'white_square.dds', 'White_Mask.dds'):
            self.assertFalse(T.model_bound(name, 'Weapons_RiotShotgun_3P.adr'), name)

    def test_family_words_alone_never_make_a_texture_model_bound(self):
        # "Weapons" and "Helmet" appear on hundreds of actors and identify nothing.
        self.assertFalse(T.model_bound('Material_Weapons_Grime_01.dds', 'Weapons_AK47_3P.adr'))
        self.assertFalse(T.model_bound('Material_Helmet_Scratch.dds', 'SurvivorMale_Head_Helmet_MotoCross.adr'))


class Retargeting(unittest.TestCase):
    source = {'uvPerMetre': 1.5498}
    target = {'uvPerMetre': 0.2942}

    def test_kept_repeating_layers_have_their_tiling_rescaled(self):
        params = {'uvTiling': '6.7 9.0 1.0 1.0', 'maskScaleOffset': '0.92 3.95 1.295 0.7',
                  'uvScroll': '-0.44 0.68 0 0'}
        out, notes = T.retarget_multiscroll(params, self.source, self.target)
        ratio = T.scale_ratio(self.source, self.target)
        self.assertAlmostEqual(T.parse_vector(out['uvTiling'])[0], 6.7*ratio, places=3)
        self.assertAlmostEqual(T.parse_vector(out['uvTiling'])[1], 9.0*ratio, places=3)
        self.assertAlmostEqual(T.parse_vector(out['maskScaleOffset'])[1], 3.95*ratio, places=3)
        # Offsets are not a rate, so they are carried unchanged.
        self.assertAlmostEqual(T.parse_vector(out['maskScaleOffset'])[2], 1.295, places=6)
        self.assertEqual(T.parse_vector(out['uvScroll']), T.parse_vector(params['uvScroll']))
        self.assertTrue(any('keeps its size in metres' in n for n in notes))

    def test_projected_layers_get_neutral_placement_instead_of_a_second_transform(self):
        params = {'uvTiling': '6.7 9.0 1.0 1.0', 'uvOffset': '0.2 0.3 0 0', 'textureRoll': '4.715',
                  'maskScaleOffset': '0.92 3.95 1.295 0.7'}
        out, notes = T.retarget_multiscroll(params, self.source, self.target,
                                            projected={'patternTexture', 'maskTexture'})
        self.assertEqual(T.parse_vector(out['uvTiling'])[:2], [1.0, 1.0])
        self.assertEqual(T.parse_vector(out['uvOffset'])[:2], [0.0, 0.0])
        self.assertEqual(out['textureRoll'], '0.000000')
        self.assertEqual(T.parse_vector(out['maskScaleOffset']), [0.0, 0.0, 0.0, 0.0])
        # patternTexture2 was not projected, so its half of uvTiling still rescales.
        self.assertGreater(T.parse_vector(out['uvTiling'])[2], 1.0)
        self.assertTrue(any('baked into the projected mask' in n for n in notes))

    def test_raw_uv_scroll_reading_rescales_the_flow_speed(self):
        out, _ = T.retarget_multiscroll({'uvScroll': '-0.44 0.68 0 0'}, self.source, self.target, scroll='uv')
        ratio = T.scale_ratio(self.source, self.target)
        self.assertAlmostEqual(T.parse_vector(out['uvScroll'])[0], -0.44/ratio, places=6)
        with self.assertRaises(ValueError):
            T.retarget_multiscroll({}, self.source, self.target, scroll='metres')

    def test_layer_transform_matches_the_material_reading(self):
        params = {'uvTiling': '2 3 4 5', 'uvOffset': '0.1 0.2 0.3 0.4',
                  'textureRoll': '1.5', 'maskScaleOffset': '0.92 3.95 1.295 0.7'}
        self.assertEqual(T.layer_transform(params, 'patternTexture'), (2.0, 3.0, 0.1, 0.2, 1.5))
        self.assertEqual(T.layer_transform(params, 'patternTexture2'), (4.0, 5.0, 0.3, 0.4, 0.0))
        self.assertEqual(T.layer_transform(params, 'maskTexture'), (0.92, 3.95, 1.295, 0.7, 0.0))
        # A zero mask scale is the shipped neutral value, not a collapse to a point.
        self.assertIsNone(T.layer_transform({'maskScaleOffset': '0 0 0 0'}, 'maskTexture'))
        self.assertIsNone(T.layer_transform({'uvTiling': '1 1 1 1'}, 'patternTexture'))


class Flow(unittest.TestCase):
    """The reason a finish copied by its numbers runs the wrong way on the next gun."""

    def setUp(self):
        self.layouts = Layouts(LAYOUTS)

    def frame(self, **kwargs):
        model = Model(quad_fixture(), self.layouts)
        return T.uv_frame(model, T.surface_metrics(model)), model

    def test_frame_measures_which_model_axis_each_uv_axis_follows(self):
        frame, _ = self.frame()
        # The quad lies in XY with U along X and V along Y; X and Y are the two
        # longest axes, so +U follows the first and +V the second.
        matrix = frame['matrix']
        self.assertTrue(frame['conditioned'])
        self.assertAlmostEqual(matrix[0][0], 1.0, places=3)
        self.assertAlmostEqual(matrix[0][1], 0.0, places=3)
        self.assertAlmostEqual(matrix[1][0], 0.0, places=3)
        self.assertAlmostEqual(matrix[1][1], 1.0, places=3)

    def test_a_model_whose_uvs_are_rotated_gets_the_scroll_turned_back(self):
        straight = {'matrix': [[1.0, 0.0], [0.0, 1.0]], 'conditioned': True}
        # A model where +U runs across and +V runs along: the two guns case.
        swapped = {'matrix': [[0.0, 1.0], [1.0, 0.0]], 'conditioned': True}
        out, note = T.retarget_flow([0.5, 0.0], straight, swapped)
        self.assertAlmostEqual(out[0], 0.0, places=6)
        self.assertAlmostEqual(out[1], 0.5, places=6)
        self.assertIn('re-aimed', note)
        # Speed is a separate question from direction, so it is untouched.
        self.assertAlmostEqual(math.hypot(*out), 0.5, places=6)

    def test_a_reversed_axis_reverses_the_scroll(self):
        straight = {'matrix': [[1.0, 0.0], [0.0, 1.0]], 'conditioned': True}
        reversed_u = {'matrix': [[-1.0, 0.0], [0.0, 1.0]], 'conditioned': True}
        out, _ = T.retarget_flow([0.4, 0.0], straight, reversed_u)
        self.assertAlmostEqual(out[0], -0.4, places=6)

    def test_manual_modes_and_unmeasurable_frames(self):
        straight = {'matrix': [[1.0, 0.0], [0.0, 1.0]], 'conditioned': True}
        self.assertEqual(T.retarget_flow([0.3, 0.2], straight, straight, 'keep')[0], [0.3, 0.2])
        self.assertEqual(T.retarget_flow([0.3, 0.2], straight, straight, 'flip-u')[0], [-0.3, 0.2])
        self.assertEqual(T.retarget_flow([0.3, 0.2], straight, straight, 'flip-v')[0], [0.3, -0.2])
        self.assertEqual(T.retarget_flow([0.3, 0.2], straight, straight, 'reverse')[0], [-0.3, -0.2])
        self.assertEqual(T.retarget_flow([0.3, 0.2], straight, straight, 'swap')[0], [0.2, 0.3])
        with self.assertRaises(ValueError):
            T.retarget_flow([0.3, 0.2], straight, straight, 'sideways')
        # An unmeasurable frame is reported, not silently guessed at.
        bad = {'matrix': [[1.0, 1.0], [1.0, 1.0]], 'conditioned': False}
        out, note = T.retarget_flow([0.3, 0.2], straight, bad)
        self.assertEqual(out, [0.3, 0.2])
        self.assertIn('by hand', note)

    def test_retarget_multiscroll_reaims_through_the_frames(self):
        straight = {'matrix': [[1.0, 0.0], [0.0, 1.0]], 'conditioned': True}
        swapped = {'matrix': [[0.0, 1.0], [1.0, 0.0]], 'conditioned': True}
        metrics = {'uvPerMetre': 1.0}
        out, notes = T.retarget_multiscroll({'uvScroll': '0.5 0 0 0'}, metrics, metrics,
                                            source_frame=straight, target_frame=swapped)
        self.assertAlmostEqual(T.parse_vector(out['uvScroll'])[1], 0.5, places=6)
        self.assertTrue(any('re-aimed' in n for n in notes))


class Projection(unittest.TestCase):
    def setUp(self):
        self.layouts = Layouts(LAYOUTS)
        self.model = Model(quad_fixture(), self.layouts)
        self.metrics = T.surface_metrics(self.model)

    def correspondence(self, target=None, **kwargs):
        target_model = target or self.model
        return T.Correspondence(self.model, target_model, self.metrics,
                                T.surface_metrics(target_model), **kwargs)

    def test_projecting_a_model_onto_itself_reproduces_the_source_image(self):
        raster = self.correspondence().rasterise(64)
        image = checker(64)
        out = T.project_texture(image, raster, passes=0)
        size, _, _, coverage = raster
        worst = max(abs(out[at*4+k] - image[2][at*4+k])
                    for at in range(size*size) if coverage[at] for k in range(3))
        self.assertLessEqual(worst, 8)
        self.assertGreater(sum(coverage)/len(coverage), 0.9)

    def test_a_four_times_larger_target_still_receives_the_whole_chart(self):
        big = Model(quad_fixture(scale=4.0), self.layouts)
        raster = self.correspondence(big).rasterise(64)
        out = T.project_texture(checker(64), raster, passes=0)
        size, _, _, coverage = raster
        # Box alignment maps extremes to extremes, so both corners of the source
        # image land on the target rather than a cropped middle.
        corners = [out[0:3], out[(size-1)*4:(size-1)*4+3],
                   out[(size*(size-1))*4:(size*(size-1))*4+3]]
        self.assertNotEqual(corners[0], corners[1])
        self.assertNotEqual(corners[0], corners[2])

    def test_baked_layer_transform_shifts_the_sampled_image(self):
        raster = self.correspondence().rasterise(64)
        plain = T.project_texture(checker(64), raster, passes=0)
        shifted = T.project_texture(checker(64), raster, passes=0, transform=(1.0, 1.0, 0.5, 0.0, 0.0))
        self.assertNotEqual(bytes(plain), bytes(shifted))
        # Half a wrap in U: the green channel encodes U, so it moves by ~128.
        deltas = [(shifted[at*4+1] - plain[at*4+1]) % 256 for at in range(0, 64*64, 97)]
        self.assertTrue(all(abs(d - 128) <= 6 for d in deltas), deltas[:8])

    def test_dilation_fills_uncovered_texels_without_touching_covered_ones(self):
        size = 8
        rgba = bytearray(size*size*4)
        coverage = bytearray(size*size)
        at = (3*size+3)
        rgba[at*4:at*4+4] = bytes((200, 100, 50, 255))
        coverage[at] = 1
        out = T.dilate(size, bytearray(rgba), coverage, passes=2)
        self.assertEqual(out[at*4:at*4+4], bytes((200, 100, 50, 255)))
        neighbour = (2*size+3)
        self.assertEqual(out[neighbour*4:neighbour*4+4], bytes((200, 100, 50, 255)))
        far = 0
        self.assertEqual(out[far*4:far*4+4], bytes(4))

    def test_axis_mapping_is_validated_and_flips_are_honoured(self):
        with self.assertRaises(ValueError):
            self.correspondence(axes='xxz')
        with self.assertRaises(ValueError):
            self.correspondence(projection='magic')
        flipped = self.correspondence(axes='-x y z').rasterise(32)
        straight = self.correspondence(axes='xyz').rasterise(32)
        image = checker(32)
        self.assertNotEqual(bytes(T.project_texture(image, flipped, passes=0)),
                            bytes(T.project_texture(image, straight, passes=0)))

    def test_uv_projection_copies_the_layout_without_a_surface_search(self):
        correspondence = self.correspondence(projection='uv')
        self.assertEqual(correspondence.mean_distance, 0.0)
        out = T.project_texture(checker(64), correspondence.rasterise(64), passes=0)
        self.assertGreater(sum(out), 0)


class Compatibility(unittest.TestCase):
    def setUp(self):
        self.layouts = Layouts(LAYOUTS)
        self.metrics = T.surface_metrics(Model(quad_fixture(), self.layouts))

    def test_mostly_degenerate_target_uvs_block_the_transfer(self):
        target = dict(self.metrics, degenerateUvTriangles=2, triangles=2)
        report = T.compatibility(self.metrics, target, {'kind': 'multiscroll'}, {})
        self.assertTrue(report['blocking'])

    def test_a_large_density_gap_is_a_warning_with_the_numbers_in_it(self):
        target = dict(self.metrics, uvPerMetre=self.metrics['uvPerMetre']/8)
        report = T.compatibility(self.metrics, target, {'kind': 'multiscroll'}, {'color': 'x_c.dds'})
        self.assertEqual(report['uvScaleRatio'], 8.0)
        self.assertTrue(any('8.00x' in w for w in report['warnings']))
        self.assertFalse(report['blocking'])


if __name__ == '__main__':
    unittest.main()
