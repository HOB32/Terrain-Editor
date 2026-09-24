import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('appearance', Path(__file__).with_name('prepare-appearance1315.py'))
appearance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appearance)


class AppearanceFormatTests(unittest.TestCase):
    def prepare(self, texture=''):
        tables = {'Models.txt': [{'ID': '88', 'MODEL_FILE_NAME': 'SurvivorFemale_Test.adr'}],
                  'ClientItemDefinitions.txt': [{'ID': '22', 'IMAGE_SET_ID': '1', 'ACTIVE_EQUIP_SLOT_ID': '0'}],
                  'Images.txt': [], 'ImageSetMappings.txt': []}
        source = {'ITEM_APPEARANCE_DEFINITIONS': [{'ID': 9, 'ITEM_APPEARANCE_DATA': {
                    'ID': 9, 'ITEM_ID': 22, 'MODEL_ID': 88, 'GENDER_ID': 0, 'SHADER_PARAMETER_GROUP_ID': 123}}],
                  'SHADER_PARAMETER_DEFINITIONS': [{'ID': 123, 'SHADER_PARAMETER_DATA': {
                    'SEMANTIC': 'DecalTint', 'FLOAT1_DEFAULT': 1, 'FLOAT2_DEFAULT': 0,
                    'FLOAT3_DEFAULT': 0, 'FLOAT4_DEFAULT': 1, 'BOOLEAN_DEFAULT': False,
                    'TEXTURE_DEFAULT': texture, 'SHADER_VALUE_TYPE_ID': 5}}]}
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / 'reference.json'
            file.write_text(json.dumps(source))
            return appearance.prepare(file, lambda name: tables[name],
                lambda name: name == 'white.dds', lambda name: [], lambda rows: (None, None, rows))

    def test_requirement_precedes_shader_group_and_installed_gender_wins(self):
        _, data, report = self.prepare()
        self.assertEqual(struct.unpack_from('<8I', data), (1, 9, 9, 22, 88, 2, 0, 123))
        self.assertEqual(report['appearanceRecords'], 1)
        self.assertEqual(report['shaderGroups'], 1)

    def test_missing_textures_excluded_and_authoring_defaults_resolved(self):
        _, _, missing = self.prepare('Missing.dds')
        self.assertEqual(missing['appearanceRecords'], 0)
        _, data, resolved = self.prepare('X:/Art/white.tga')
        self.assertEqual(resolved['appearanceRecords'], 1)
        self.assertIn(b'white.dds', data)
        self.assertNotIn(b'X:/', data)


if __name__ == '__main__':
    unittest.main()
