import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .catalog import Catalog, inferred_tags, table
from .appearance import bake
from .test_tools import dds_fixture
import struct


class FakePacks:
    def __init__(self):
        self.data = {'Models.txt': b'#*ID^MODEL_FILE_NAME^\n7^New.adr^\n',
                     'ClientItemDefinitions.txt': b'#*ID^NAME_ID^CONTENT_ID^\n10^99^122^\n',
                     'Images.txt': b'#*ID^FILE_NAME^\n1^Icon.dds^\n',
                     'ImageSetMappings.txt': b'#*IMAGE_SET_ID^IMAGE_TYPE^IMAGE_ID^\n12^4^1^\n',
                     'Old.adr': b'<ActorRuntime/>', 'New.adr': b'<ActorRuntime/>',
                     'Extra.adr': b'<ActorRuntime/>', 'Extra_LOD0.dme': b'DMOD',
                     'Icon.dds': b'DDS ', 'Daybreak_01_DT.dds': b'DDS '}

    def find(self, name):
        return name in self.data

    def read(self, name):
        return self.data[name]

    def models(self):
        return [{'id': '7', 'name': 'New.adr', 'description': '', 'available': True, 'category': 'Props'}]


class CatalogTests(unittest.TestCase):
    def test_table_normalizes_star_fields_and_blank_lines(self):
        self.assertEqual(table(FakePacks(), 'ImageSetMappings.txt')[0]['IMAGE_SET_ID'], '12')

    def test_legacy_ids_resolve_by_verified_filename_and_keep_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            (source/'sampleData').mkdir()
            (source/'dataSources').mkdir()
            appearance = {'ITEM_APPEARANCE_DEFINITIONS': [
                {'ITEM_APPEARANCE_DATA': {'ITEM_ID': 10, 'MODEL_ID': 7, 'GENDER_ID': 1, 'SHADER_PARAMETER_GROUP_ID': 150}},
                {'ITEM_APPEARANCE_DATA': {'ITEM_ID': 10, 'MODEL_ID': 7, 'GENDER_ID': 1, 'SHADER_PARAMETER_GROUP_ID': 150}},
                {'ITEM_APPEARANCE_DATA': {'ITEM_ID': 11, 'MODEL_ID': 8, 'GENDER_ID': 1, 'SHADER_PARAMETER_GROUP_ID': 150}}],
                'SHADER_PARAMETER_DEFINITIONS': [{'ID': 150, 'SHADER_PARAMETER_DATA':
                    {'SEMANTIC': 'DecalTint', 'TEXTURE_DEFAULT': 'Daybreak_01_DT.dds'}}]}
            (source/'sampleData/dynamicappearance.json').write_text(json.dumps(appearance))
            (source/'dataSources/ServerItemDefinitions.json').write_text(json.dumps({'10':
                {'NAME': 'Daybreak Eyepatch', 'NAME_ID': 90, 'IMAGE_SET_ID': 12}}))
            (source/'dataSources/Models.json').write_text(json.dumps([{'ID': 7, 'MODEL_FILE_NAME': 'Old.adr'},
                                                                    {'ID': 8, 'MODEL_FILE_NAME': 'Absent.adr'}]))
            with patch('asset_studio.catalog.discover', return_value={'1': 'Extra_LOD0.dme'}):
                catalog = Catalog(FakePacks(), source, source)
            skins = [row for row in catalog.rows if row['kind'] == 'skin']
            self.assertEqual(len(skins), 1)  # Same model/group/gender is deduplicated.
            self.assertEqual(skins[0]['name'], 'Old.adr')  # Never reuse the reassigned ID's new actor.
            self.assertEqual(skins[0]['icon'], 'Icon.dds')
            self.assertEqual(len(skins[0]['legacyNotes']), 2)
            self.assertIn('Just Survive metadata', skins[0]['tags'])
            self.assertEqual(catalog.audit['recoveredActors'], 1)
            self.assertEqual(len(catalog.audit['skippedMappings']), 1)

            # A newer appearance whose model is absent from the legacy table
            # must resolve through the installed table when its item agrees.
            (source/'dataSources/Models.json').write_text('[]', encoding='utf-8')
            (source/'dataSources/ServerItemDefinitions.json').write_text(json.dumps({'10':
                {'NAME': 'Daybreak Eyepatch', 'NAME_ID': 99, 'IMAGE_SET_ID': 12}}), encoding='utf-8')
            with patch('asset_studio.catalog.discover', return_value={}):
                current = Catalog(FakePacks(), source, source)
            recovered = [row for row in current.rows if row['kind'] == 'skin']
            self.assertEqual(len(recovered), 1)
            self.assertEqual(recovered[0]['name'], 'New.adr')
            self.assertEqual(recovered[0]['modelMappingSource'], 'Installed Models.txt')
            self.assertEqual(current.audit['recoveredModelMappings'], 1)
            self.assertEqual(len(current.audit['skippedMappings']), 1)

    def test_admin_building_is_not_tagged_as_an_admin_skin(self):
        self.assertNotIn('Development assets', inferred_tags('Common_School_AdminBuilding.adr'))
        self.assertIn('Development assets', inferred_tags('Common_Props_TestPhysics_Cube.adr'))

    def test_colour_bake_uses_verified_decal_and_preserves_source_bytes(self):
        class Textures:
            def __init__(self):
                self.data = {'base.dds': dds_fixture(b'DXT1', struct.pack('<HHI', 0xffff, 0, 0)),
                             'decal.dds': dds_fixture(b'DXT1', struct.pack('<HHI', 0xf800, 0, 0))}
            def read(self, name): return self.data[name]
            def find(self, name): return name in self.data
        textures = Textures()
        before = dict(textures.data)
        # The placement is stated rather than left to a default: the engine's own
        # default translation is (0, 0), which centres a decal on the UV origin and
        # covers one quadrant. This test is about the bake using the decal and
        # leaving the source bytes alone, so it asks for the whole texture.
        params = {'ShowDecalTint': {'BOOLEAN_DEFAULT': True}, 'DecalMainUV': {'BOOLEAN_DEFAULT': True},
                  'DecalTint': {'TEXTURE_DEFAULT': 'decal.dds'},
                  'DecalTintTranslation': {'FLOAT1_DEFAULT': 0.5, 'FLOAT2_DEFAULT': 0.5}}
        result, notes = bake(textures, 'base.dds', params)
        self.assertTrue(result.startswith(b'\x89PNG'))
        import zlib
        offset, compressed = 8, b''
        while offset < len(result):
            count, kind = struct.unpack_from('>I4s', result, offset)
            if kind == b'IDAT': compressed += result[offset+8:offset+8+count]
            offset += 12+count
        self.assertEqual(zlib.decompress(compressed), (b'\0'+b'\xff\0\0\xff'*4)*4)
        self.assertEqual(textures.data, before)
        self.assertTrue(any('approximation' in note for note in notes))


if __name__ == '__main__':
    unittest.main()
