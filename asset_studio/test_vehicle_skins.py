"""Vehicle skins in the catalogue, and how a multi-part model wears a skin.

The game keeps no record of which vehicle a skin is for: the item names a shader
group and the server hands that group to a vehicle. So these cases pin the rules
the library reads the vehicle by, the bodies it chooses, which parts of a car a
skin reaches, and the two things a baked colour map cannot carry on a car - a
decal on texels that two parts share, and anything on faces unwrapped outside
the unit UV tile.
"""
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from .appearance import compose, layer_maps, tinted_decal
from .catalog import Catalog, category, shipped_texture, vehicle_family
from .dme import material_hash
from .native_textures import skinned_meshes
from .test_tools import dds_fixture
from .tint_projection import decal_vertex_coordinates, project_layers

ITEM_COLUMNS = '#*ID^NAME_ID^CODE_FACTORY_NAME^PARAM1^IMAGE_SET_ID^CONTENT_ID^'
FACTORY = 'VehicleSkinShaderParameterGroupId'


def items(*rows):
    return (ITEM_COLUMNS+'\n'+''.join('^'.join(str(v) for v in row)+'^\n' for row in rows)).encode()


class Packs:
    """Item 3801 is an Offroader skin; its label comes from the dataset's item table."""
    def __init__(self, table, extra=()):
        self.data = {'Models.txt': b'#*ID^MODEL_FILE_NAME^\n10060^Common_OffRoader_Tintable.adr^\n',
                     'ClientItemDefinitions.txt': table,
                     'Images.txt': b'#*ID^FILE_NAME^\n1^Icon_OffRoader_Red.dds^\n2^Icon_Tshirt.dds^\n',
                     'ImageSetMappings.txt': b'#*IMAGE_SET_ID^IMAGE_TYPE^IMAGE_ID^\n12^4^1^\n13^4^2^\n',
                     'Common_OffRoader_Tintable.adr': b'<ActorRuntime/>', 'Icon_OffRoader_Red.dds': b'DDS ',
                     'Icon_Tshirt.dds': b'DDS ', 'Dirt_DT.dds': b'DDS ', 'white.dds': b'DDS ', 'white.tga': b'TGA'}
        self.data.update(dict.fromkeys(extra, b'<ActorRuntime/>'))

    def find(self, name):
        return name in self.data

    def read(self, name):
        return self.data[name]

    def models(self):
        return [{'id': '10060', 'name': 'Common_OffRoader_Tintable.adr', 'description': '', 'available': True, 'category': 'Vehicles'}]


GROUPS = [{'ID': 838, 'SHADER_PARAMETER_DATA': {'SEMANTIC': 'DecalTint', 'TEXTURE_DEFAULT': 'Dirt_DT.dds'}},
          {'ID': 838, 'SHADER_PARAMETER_DATA': {'SEMANTIC': 'PatternTintMask', 'TEXTURE_DEFAULT': 'X:/ND/Main/Art/Shaders/DefaultTextures/white.tga'}},
          {'ID': 838, 'SHADER_PARAMETER_DATA': {'SEMANTIC': 'TintGrunge', 'TEXTURE_DEFAULT': 'X:/ND/Main/Art/Shaders/DefaultTextures/black.tga'}},
          {'ID': 667, 'SHADER_PARAMETER_DATA': {'SEMANTIC': 'DecalTint', 'TEXTURE_DEFAULT': 'white.dds'}}]


def catalogue(table, recorded, strict=False, extra=()):
    with tempfile.TemporaryDirectory() as temporary:
        source = Path(temporary)
        (source/'sampleData').mkdir()
        (source/'dataSources').mkdir()
        (source/'sampleData/dynamicappearance.json').write_text(json.dumps(
            {'ITEM_APPEARANCE_DEFINITIONS': [], 'SHADER_PARAMETER_DEFINITIONS': GROUPS}))
        (source/'dataSources/ServerItemDefinitions.json').write_text(json.dumps(recorded))
        (source/'dataSources/Models.json').write_text('[]')
        with patch('asset_studio.catalog.discover', return_value={}):
            return Catalog(Packs(table, extra), source, source, strict_appearances=strict)


RECORDED = {'3801': {'NAME': 'Classic Red Offroader', 'NAME_ID': 500, 'CODE_FACTORY_NAME': FACTORY, 'PARAM1': 838}}


class WhichVehicleASkinIsFor(unittest.TestCase):
    def test_the_item_name_decides(self):
        self.assertEqual(vehicle_family('Patriotic Offroader')[0], 'Offroader')
        self.assertEqual(vehicle_family('Camo Pickup Truck')[0], 'Pickup Truck')
        self.assertEqual(vehicle_family('Police Car')[0], 'Police Car')
        self.assertEqual(vehicle_family('H1Z1 Parachute')[0], 'Parachute')

    def test_a_police_racer_is_a_racer(self):
        self.assertEqual(vehicle_family('Police Racer')[0], 'Racer')

    def test_the_name_outranks_a_misfiled_icon(self):
        # Mayhem ATV ships with an icon FILED as Icon_OffRoader_* that pictures an ATV.
        family, _, evidence = vehicle_family('Mayhem ATV', 'Icon_OffRoader_RedSilverGradient.dds')
        self.assertEqual((family, evidence), ('ATV', 'item name'))

    def test_icon_then_pattern_mask_are_the_fallbacks(self):
        self.assertEqual(vehicle_family('Nemesis', 'Icon_Vehicle_ARV01_2189.dds')[::2], ('ARV', 'icon file'))
        self.assertEqual(vehicle_family('Nemesis', '', 'Vehicle_Devil01_PM.dds')[::2], ('Racer', 'pattern mask'))

    def test_vehicle_paint_filed_as_a_t_shirt_names_no_vehicle(self):
        self.assertIsNone(vehicle_family('Yellow and Black T-shirt', 'Icon_Tshirt_YellowBlackStripes.dds', 'white.dds'))

    def test_the_pickup_twin_with_a_plain_normal_map_is_never_offered(self):
        # Vehicle_PickupTruck01_N carries normal data where the tintable body has
        # tint controls: a skin on it would flood the tyres and trim.
        self.assertNotIn('Vehicle_PickupTruck01.adr', vehicle_family('Camo Pickup Truck')[1])

    def test_a_parachute_is_filed_with_the_vehicles(self):
        self.assertEqual(category('Common_Parachute01.adr'), 'Vehicles')


class EngineDefaultTextures(unittest.TestCase):
    def test_a_tga_name_resolves_to_the_dds_the_client_ships(self):
        packs = Packs(items())
        self.assertEqual(shipped_texture(packs, 'X:/ND/Main/Art/Shaders/DefaultTextures/white.tga'), 'white.dds')

    def test_a_default_with_no_dds_sibling_is_missing_not_guessed(self):
        self.assertIsNone(shipped_texture(Packs(items()), 'X:/ND/Main/Art/Shaders/DefaultTextures/black.tga'))

    def test_the_layers_of_a_group_that_names_a_tga_still_load(self):
        # white.tga is in the packs, as a TGA. Reading it as DDS stopped the bake.
        class Textures:
            data = {'white.tga': b'not a dds at all', 'white.dds': dds_fixture(b'DXT1', struct.pack('<HHI', 0xffff, 0xffff, 0))}
            def find(self, name): return name in self.data
            def read(self, name): return self.data[name]
        maps = layer_maps(Textures(), {'PatternTintMask': {'TEXTURE_DEFAULT': 'X:/ND/Main/Art/Shaders/DefaultTextures/white.tga'}})
        self.assertEqual(maps['PatternTintMask'][:2], (4, 4))


class VehicleSkinsInTheCatalogue(unittest.TestCase):
    def test_a_vehicle_skin_item_becomes_one_skin_on_its_vehicle(self):
        rows = [r for r in catalogue(items((3801, 500, FACTORY, 838, 12, 1)), RECORDED).rows if r['kind'] == 'skin']
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row['name'], row['category'], row['vehicle']), ('Common_OffRoader_Tintable.adr', 'Vehicles', 'Offroader'))
        self.assertEqual((row['itemId'], row['shaderGroup'], row['modelId'], row['gender']), ('3801', 838, '10060', 'Unisex'))
        self.assertEqual(row['displayName'], 'Classic Red Offroader')  # no "· Unisex" on a car
        self.assertEqual(row['icon'], 'Icon_OffRoader_Red.dds')
        self.assertIn('Vehicle skins', row['tags'])

    def test_its_group_is_registered_for_the_renderer(self):
        self.assertIn(838, catalogue(items((3801, 500, FACTORY, 838, 12, 1)), RECORDED).groups)

    def test_engine_defaults_are_neither_listed_as_tga_nor_reported_missing_when_shipped(self):
        row = next(r for r in catalogue(items((3801, 500, FACTORY, 838, 12, 1)), RECORDED).rows if r['kind'] == 'skin')
        self.assertIn('white.dds', row['appearanceTextures'])
        self.assertNotIn('white.tga', row['appearanceTextures'])
        self.assertEqual(row['missingTextures'], ['black.tga'])  # this fake build ships no black.dds

    def test_paint_filed_under_a_clothing_name_is_left_out_and_audited(self):
        built = catalogue(items((3524, 501, FACTORY, 667, 13, 99)), {})
        self.assertFalse([r for r in built.rows if r['kind'] == 'skin'])
        self.assertTrue(any(s['itemId'] == '3524' and 'no vehicle' in s['reason'] for s in built.audit['skippedMappings']))

    def test_an_item_id_reused_for_something_else_in_the_dataset_is_no_conflict(self):
        reused = {'3801': {'NAME': 'Some Recipe', 'NAME_ID': 9, 'CODE_FACTORY_NAME': 'AccountRecipe', 'PARAM1': 0}}
        rows = [r for r in catalogue(items((3801, 500, FACTORY, 838, 12, 1)), reused).rows if r['kind'] == 'skin']
        self.assertEqual(len(rows), 1)

    def test_the_same_skin_recorded_under_another_group_is_refused(self):
        moved = {'3801': dict(RECORDED['3801'], PARAM1=999)}
        built = catalogue(items((3801, 500, FACTORY, 838, 12, 1)), moved)
        self.assertFalse([r for r in built.rows if r['kind'] == 'skin'])
        self.assertTrue(any('differs' in s['reason'] for s in built.audit['skippedMappings']))

    def test_a_group_the_dataset_does_not_have_is_refused(self):
        built = catalogue(items((3801, 500, FACTORY, 4242, 12, 1)), RECORDED)
        self.assertFalse([r for r in built.rows if r['kind'] == 'skin'])

    def test_an_older_build_takes_an_unrecorded_skin_only_if_it_ships_every_texture(self):
        # black.tga has no DDS here, and the dataset has no record of the item.
        strict = catalogue(items((3801, 500, FACTORY, 838, 12, 1)), {}, strict=True)
        self.assertFalse([r for r in strict.rows if r['kind'] == 'skin'])
        recorded = catalogue(items((3801, 500, FACTORY, 838, 12, 1)), RECORDED, strict=True)
        self.assertEqual(len([r for r in recorded.rows if r['kind'] == 'skin']), 1)

    def test_the_audit_counts_them_by_family(self):
        audit = catalogue(items((3801, 500, FACTORY, 838, 12, 1)), RECORDED).audit
        self.assertEqual((audit['vehicleSkins'], audit['vehicleSkinFamilies']), (1, {'Offroader': 1}))


def mesh(uvs, uvs1=None, indices=(0, 1, 2), positions=None):
    count = len(uvs)
    return SimpleNamespace(uvs=uvs, uvs1=uvs1, indices=list(indices), positions=positions or [(0., 0., 0.)]*count,
                           normals=[(0., 1., 0.)]*count)


SHOWN = {'ShowDecalTint': {'BOOLEAN_DEFAULT': True}}
WHOLE_TILE = {'DecalTintTranslation': {'FLOAT1_DEFAULT': .5, 'FLOAT2_DEFAULT': .5}}


class ADecalTheViewerDraws(unittest.TestCase):
    def test_a_main_uv_decal_inside_the_unit_tile_is_left_to_the_bake(self):
        params = dict(SHOWN, DecalMainUV={'BOOLEAN_DEFAULT': True})
        self.assertIsNone(decal_vertex_coordinates(mesh([(0, 0), (1, 0), (0, 1)], [(5, 5)]*3), params))

    def test_a_second_uv_decal_is_given_per_vertex_in_decal_space(self):
        placed = dict(SHOWN, DecalTintTranslation={'FLOAT1_DEFAULT': 2., 'FLOAT2_DEFAULT': 2.},
                      DecalTintScale={'FLOAT1_DEFAULT': 2., 'FLOAT2_DEFAULT': 2.})
        coordinates = decal_vertex_coordinates(mesh([(0, 0), (1, 0), (0, 1)], [(2, 2), (3, 2), (2, 3)]), placed)
        self.assertEqual(coordinates, [(.5, .5), (1., .5), (.5, 1.)])

    def test_a_main_uv_decal_on_faces_beyond_the_tile_uses_the_unwrapped_uvs(self):
        # The colour map repeats; a border-sampled decal does not. The face at
        # u 1..2 shares the decal's texels and must not wear it.
        params = dict(SHOWN, DecalMainUV={'BOOLEAN_DEFAULT': True}, **WHOLE_TILE)
        coordinates = decal_vertex_coordinates(mesh([(1.25, .5), (1.75, .5), (1.5, .75)]), params)
        self.assertTrue(all(u > 1 for u, _ in coordinates))

    def test_two_planar_projections_cannot_be_one_coordinate_set(self):
        params = dict(SHOWN, DecalTintUsePlanarSide={'BOOLEAN_DEFAULT': True}, DecalTintUsePlanarTop={'BOOLEAN_DEFAULT': True})
        self.assertIsNone(decal_vertex_coordinates(mesh([(0, 0), (1, 0), (0, 1)]), params))

    def test_the_tinted_decal_is_what_the_bake_would_have_blended(self):
        red = (1, 1, bytearray(b'\xff\x00\x00\x80'))
        params = dict(SHOWN, DecalMainUV={'BOOLEAN_DEFAULT': True}, **WHOLE_TILE)
        _, _, tinted = tinted_decal(red, params)
        alpha = tinted[3]/255
        expected = [round((100/255*(1-alpha)+tinted[k]/255*alpha)*255) for k in range(3)]
        base = bytes([100, 100, 100, 255])
        image, _ = compose(1, 1, base, params, {'DecalTint': red})
        import zlib
        at, packed = 8, b''
        while at < len(image):
            count, kind = struct.unpack_from('>I4s', image, at)
            if kind == b'IDAT':
                packed += image[at+8:at+8+count]
            at += 12+count
        self.assertEqual(list(zlib.decompress(packed)[1:4]), expected)


TILED = {'ShowTilingTint': {'BOOLEAN_DEFAULT': True}}
WHITE = (1, 1, bytearray(b'\xff\xff\xff\xff'))


class FacesBeyondTheUnitTile(unittest.TestCase):
    def test_a_tiling_layer_reaches_texels_that_only_a_further_tile_uses(self):
        # An ATV keeps three quarters of its surface outside the first UV tile.
        far = mesh([(1, 0), (2, 0), (1, 1)])
        placed = project_layers(far, {'TilingTint': WHITE}, TILED, 4, 4)['TilingTint'][2]
        self.assertTrue(any(placed[3::4]), 'the pattern must follow the repeat of the colour map')

    def test_a_decal_is_not_repeated_onto_them(self):
        far = mesh([(1, 0), (2, 0), (1, 1)])
        params = dict(SHOWN, DecalMainUV={'BOOLEAN_DEFAULT': True}, **WHOLE_TILE)
        placed = project_layers(far, {'DecalTint': WHITE}, params, 4, 4)['DecalTint'][2]
        self.assertFalse(any(placed[3::4]))

    def test_where_faces_overlap_the_last_face_in_mesh_order_owns_the_texel(self):
        # Walking the faces backwards and sampling once must not change who wins.
        both = mesh([(0, 0), (1, 0), (0, 1)]*2, [(0, 0)]*3+[(.75, .75)]*3, indices=(0, 1, 2, 3, 4, 5))
        ramp = (2, 2, bytearray(b'\x10\x10\x10\xff\x20\x20\x20\xff\x30\x30\x30\xff\x40\x40\x40\xff'))
        placed = project_layers(both, {'TilingTint': ramp}, TILED, 4, 4)['TilingTint'][2]
        alone = project_layers(mesh([(0, 0), (1, 0), (0, 1)], [(.75, .75)]*3), {'TilingTint': ramp}, TILED, 4, 4)['TilingTint'][2]
        self.assertEqual(placed, alone)


def dmat(materials):
    """A DMAT whose materials are (definition name, {parameter name: texture name or None})."""
    names = sorted({t for _, parameters in materials for t in parameters.values() if t})
    table = b''.join(n.encode()+b'\0' for n in names)
    out = b'DMAT'+struct.pack('<II', 1, len(table))+table+struct.pack('<I', len(materials))
    for definition, parameters in materials:
        body = b''
        for semantic, texture in parameters.items():
            key = {'Bump': 789998085, 'BaseDiffuse': -1295769314 & 0xffffffff}.get(semantic, material_hash(semantic))
            value = struct.pack('<I', material_hash(texture.upper())) if texture else struct.pack('<f', 0.)
            body += struct.pack('<4I', key, 4 if texture else 1, 0, 4)+value
        out += struct.pack('<4I', 1, len(body)+8, material_hash(definition), len(parameters))+body
    return out


NEUTRAL = dds_fixture(b'DXT1', struct.pack('<HHI', 16 << 11 | 32 << 5, 16 << 11 | 32 << 5, 0))   # red 0.51, blue 0
PAINTED = dds_fixture(b'DXT1', struct.pack('<HHI', 0xf81f, 0xf81f, 0))                           # red 1, blue 1
TINT = {'BaseTintMidtoneA': None, 'DecalTint': None}


def car(materials, textures):
    data = dmat(materials)
    model = SimpleNamespace(dmat=data, meshes=[object()]*len(materials),
                            materials=[material_hash(d) for d, _ in materials],
                            material_parameters=[frozenset({'Bump': 789998085}.get(s, material_hash(s)) for s in p) for _, p in materials])
    packs = SimpleNamespace(find=lambda name: name in textures, read=lambda name: textures[name])
    actor = {'name': 'Car.adr', 'aliases': []}

    class Studio:   # hashable, as the real one is: skinned_meshes is cached per studio
        def model(self, identifier, lod=0):
            return actor, {'name': 'Car_LOD0.dme'}, model, [None]*len(materials)
    studio = Studio()
    studio.packs = packs
    return studio


class WhichPartsOfACarWearTheSkin(unittest.TestCase):
    def setUp(self):
        skinned_meshes.cache_clear()

    def test_a_single_mesh_always_does(self):
        studio = car([('Character', TINT)], {})
        self.assertEqual(skinned_meshes(studio, 'gun'), (None,))

    def test_glass_and_an_untintable_interior_do_not(self):
        studio = car([('VehicleGlass', TINT), ('Vehicle', dict(TINT, Bump='Body_N.dds')), ('CharacterNoTint', {'Bump': 'Seat_N.dds'})],
                     {'Body_N.dds': PAINTED, 'Seat_N.dds': NEUTRAL})
        reasons = skinned_meshes(studio, 'offroader')
        self.assertIn('glass', reasons[0])
        self.assertIsNone(reasons[1])
        self.assertIn('no tint parameters', reasons[2])

    def test_an_interior_on_the_bodys_own_material_is_told_by_its_normal_map(self):
        # Pickup truck and police car: the interior is a full Vehicle material.
        studio = car([('Vehicle', dict(TINT, Bump='Body_N.dds')), ('Vehicle', dict(TINT, Bump='Seat_N.dds'))],
                     {'Body_N.dds': PAINTED, 'Seat_N.dds': NEUTRAL})
        reasons = skinned_meshes(studio, 'pickup')
        self.assertIsNone(reasons[0])
        self.assertIn('interior', reasons[1])

    def test_mesh_order_is_not_assumed(self):
        studio = car([('Vehicle', dict(TINT, Bump='Seat_N.dds')), ('Vehicle', dict(TINT, Bump='Body_N.dds'))],
                     {'Body_N.dds': PAINTED, 'Seat_N.dds': NEUTRAL})
        self.assertEqual([r is None for r in skinned_meshes(studio, 'reversed')], [False, True])

    def test_when_nothing_tells_the_parts_apart_every_part_is_skinned_as_before(self):
        studio = car([('Vehicle', dict(TINT, Bump='A_N.dds')), ('Vehicle', dict(TINT, Bump='B_N.dds'))],
                     {'A_N.dds': NEUTRAL, 'B_N.dds': NEUTRAL})
        self.assertEqual(skinned_meshes(studio, 'plain'), (None, None))


if __name__ == '__main__':
    unittest.main()
