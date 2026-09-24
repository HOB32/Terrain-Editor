"""Real-asset regression checks. All generated files stay in a temporary project."""
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from asset_bridge import AssetBridge, normalize_effect
from asset_studio.catalog import table
from asset_studio.source_export import extract
from asset_studio import transfer as T
import pack2editor as hub
import skin_transfer
import skinmaker

ASSETS = Path(r'E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')


@unittest.skipUnless(ASSETS.is_dir(), 'Installed H1Z1 asset fixture unavailable')
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hub.STATE.add_path(str(ASSETS))
        cls.studio = hub.BRIDGE.studio()
        cls.temp = tempfile.TemporaryDirectory()
        cls.old_projects = cls.studio.projects
        cls.studio.projects = Path(cls.temp.name)/'sources'
        cls.studio.projects.mkdir()

    @classmethod
    def tearDownClass(cls):
        cls.studio.projects = cls.old_projects
        cls.temp.cleanup()

    def verify_export(self, result):
        folder = Path(result['folder'])
        with zipfile.ZipFile(folder/'project.zip') as archive:
            for file in result['manifest']['files']:
                raw = self.studio.packs.read(file['name'])
                self.assertEqual(archive.read(file['path']), raw)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), file['sha256'])
        return folder

    def test_magnum_all_views_lods_and_full_resolution_maps(self):
        result = extract(self.studio, 'Weapons_Magnum_3P.adr')
        self.verify_export(result)
        files = {f['name'].lower(): f for f in result['manifest']['files']}
        for actor_name in ('Weapons_Magnum_3P.adr', 'Weapons_Magnum.adr'):
            actor = self.studio.actor(actor_name)
            self.assertIn(actor_name.lower(), files)
            for lod in actor['lods']:
                self.assertIn(lod['name'].lower(), files)
        for tex in ('Weapons_Magnum_PM.dds', 'Weapons_Magnum_3P_N.dds', 'Weapons_Magnum_3P_S.dds'):
            self.assertIn(tex.lower(), files)
            self.assertEqual(files[tex.lower()]['texture']['resolution'], 'original, all mip levels')

    def test_watermelon_exact_appearance_and_both_fits(self):
        row = next(r for r in self.studio.catalog if r.get('itemId') == '6713' and r.get('gender') == 'Male')
        result = extract(self.studio, row['id'])
        folder = self.verify_export(result)
        data = json.loads((folder/'metadata/appearance.json').read_text())
        self.assertEqual({v['entry']['gender'] for v in data['variants']}, {'Male', 'Female'})
        self.assertEqual(data['variants'][0]['parameters'], self.studio.asset_catalog.groups[row['shaderGroup']])
        seed = hub.BRIDGE.seed(row['id'])
        self.assertEqual(seed['skin']['base_item'], '6713')
        self.assertEqual(seed['skin']['source_catalogue_id'], row['id'])
        self.assertIn('Watermelon', seed['skin']['source_icon'])
        self.assertIn('Watermelon', next(w['icon'] for w in hub.SKINS.weapons() if w['item_id'] == '6713'))

    def test_missing_dependency_is_reported_not_fabricated(self):
        result = extract(self.studio, 'Vehicle_Common_MountainBike01.adr')
        names = {r['name'] for r in result['manifest']['missingDependencies']}
        self.assertIn('Vehicles.mrn', names)
        self.assertFalse(result['manifest']['inGameValidated'])

    def test_exact_layout_and_paint_mask(self):
        model = hub.BRIDGE.skin_model('Weapons_Magnum_3P.adr')
        self.assertEqual(model['textures']['paintmask'], 'Weapons_Magnum_PM.dds')
        self.assertEqual(len(model['regions']), 3)
        self.assertTrue(all(m['uvs'] for m in model['meshes']))

    def test_native_effect_offset_and_colours_remain_separate(self):
        source = {'base_item': '1718', 'template_effect': 'Skin_Season02_Electricity_Tier02_GoldPlatinum',
                  'params': {'meshSize': '0.327376'}, 'region_colors': [{'on': True, 'color': '#123456'}]}
        original = json.dumps(source, sort_keys=True)
        params, notes = normalize_effect(source, hub.SKINS.effects())
        self.assertEqual(params['meshSize'], '0.001500')
        self.assertEqual(params['maskTexture'], 'White_Mask.dds')
        self.assertLess(float(params['brightness1']), 100)
        self.assertTrue(notes)
        self.assertEqual(json.dumps(source, sort_keys=True), original)

    def test_build_uses_source_class_and_exports_handoff(self):
        temp_hub = Path(self.temp.name)/'build-test'
        maker = skinmaker.SkinMaker(hub.STATE, str(temp_hub))
        maker.source_studio = self.studio
        maker.source_exporter = hub.BRIDGE.source_for_skin
        template = 'Skin_Season02_Electricity_Tier02_GoldPlatinum'
        project = {'skins': [{'id': 'test0001', 'name': 'Test Magnum', 'base_item': '1718',
                   'template_effect': template, 'params': {'meshSize': '0.327376'}, 'as_skin_class': True,
                   'region_colors': [{'on': True, 'color': '#123456'}]}]}
        maker.save_project(project)
        result = maker.build(install=False)
        folder = Path(result['build_dir'])
        rows = (folder/'files/ClientItemDefinitions.txt').read_text().splitlines()
        header = [k.lstrip('#*') for k in rows[0].split('^')]
        made = dict(zip(header, rows[-1].split('^')))
        original = dict(zip(maker.tables()['icols'], maker.tables()['items']['1718'].split('^')))
        self.assertEqual(made['ITEM_CLASS'], original['ITEM_CLASS'])
        self.assertEqual(made['CODE_FACTORY_NAME'], original['CODE_FACTORY_NAME'])
        self.assertTrue(result['skins'][0]['source_package'])
        self.assertIsNone(result['installed'])
        self.assertFalse(json.loads((folder/'build-manifest.json').read_text())['pack_is_runtime_ready'])
        effects = ET.parse(folder/'files/ActorModelMaterialDefinitions.xml')
        effect = next(e for e in effects.getroot() if e.get('id') == str(result['skins'][0]['material_effect_id']))
        self.assertEqual(next(p.get('value') for p in effect if p.get('name') == 'meshSize'), '0.001500')

    def transfer_engine(self):
        """A Skin Transfer engine whose drafts land in this test's own temporary project."""
        maker = skinmaker.SkinMaker(hub.STATE, str(Path(self.temp.name)/('transfer-'+self.id().rsplit('.', 1)[-1])))
        maker.source_studio = self.studio
        studio = self.studio

        class Shim:
            skins = maker
            def studio(self):
                return studio
            def project_for_ui(self):
                return maker.load_project()
        return skin_transfer.TransferEngine(Shim()), maker

    def test_shotgun_finish_onto_the_atv_rescales_and_reprojects(self):
        engine, maker = self.transfer_engine()
        plan = engine.plan({'source': {'kind': 'effect', 'effect': 'Skin_Invitational2017_RiotShotgun_Imperial'},
                            'target': {'actor': 'Vehicle_Common_ATV01.adr'}, 'options': {'size': 256}})
        self.assertEqual(plan['sourceActor'], 'Weapons_RiotShotgun_3P.adr')
        ratio = plan['report']['uvScaleRatio']
        self.assertGreater(ratio, 4)
        shipped = next(e for e in maker.effects() if e['name'] == plan['templateEffect'])
        original = {p['name']: p['value'] for p in shipped['params']}
        # The repeating pattern keeps its size in metres; the painted mask is
        # re-projected and its transform neutralised rather than applied twice.
        self.assertAlmostEqual(T.parse_vector(plan['params']['uvTiling'])[0],
                               T.parse_vector(original['uvTiling'])[0]*ratio, places=2)
        self.assertEqual(T.parse_vector(plan['params']['maskScaleOffset']), [0.0, 0.0, 0.0, 0.0])
        self.assertNotEqual(T.parse_vector(original['maskScaleOffset']), [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(plan['params']['patternTexture'], original['patternTexture'])
        self.assertEqual(plan['params']['flowTexture'], original['flowTexture'])
        mask = next(t for t in plan['textures'] if t['role'] == 'maskTexture')
        self.assertEqual(mask['from'], 'Material_Mask_RiotShotgun_Imperial.dds')
        self.assertNotEqual(plan['params']['maskTexture'], original['maskTexture'])
        pixels = engine.plans[plan['id']]['_pixels'][mask['name']]
        levels = {pixels[i] for i in range(0, len(pixels), 4)}
        self.assertGreater(len(levels), 8, 'a projected mask that is one flat value carries no artwork')

    def test_transferred_draft_builds_without_inventing_an_item(self):
        engine, maker = self.transfer_engine()
        plan = engine.plan({'source': {'kind': 'effect', 'effect': 'Skin_Invitational2017_RiotShotgun_Imperial'},
                            'target': {'actor': 'Vehicle_Common_ATV01.adr'}, 'options': {'size': 256}})
        skin = engine.draft(plan['id'])
        self.assertIsNone(skin['base_item'])
        self.assertTrue(skin['asset_only'])
        self.assertEqual(skin['actor'], 'Vehicle_Common_ATV01.adr')
        self.assertEqual({t['name'] for t in skin['custom_textures']}, {t['name'] for t in plan['textures']})
        result = maker.build(install=False)
        row = result['skins'][0]
        self.assertIsNone(row['item_id'])
        self.assertIsNone(row['base_item_id'])
        self.assertTrue(row['asset_only'])
        self.assertEqual(row['transfer']['targetActor'], 'Vehicle_Common_ATV01.adr')
        folder = Path(result['build_dir'])
        # No item, image-set or icon row is fabricated for a model that owns none,
        # and an untouched table is left out of the overlay rather than shadowed.
        for name in ('ClientItemDefinitions.txt', 'ImageSets.txt', 'Images.txt', 'ImageSetMappings.txt'):
            self.assertFalse((folder/'files'/name).exists(), name)
        effect = next(e for e in ET.parse(folder/'files/ActorModelMaterialDefinitions.xml').getroot()
                      if e.get('id') == str(row['material_effect_id']))
        values = {p.get('name'): p.get('value') for p in effect}
        self.assertEqual(values['maskTexture'], plan['params']['maskTexture'])
        self.assertTrue((folder/'files'/values['maskTexture']).is_file())
        self.assertIsNone(result['installed'])

    def test_a_finish_brings_the_part_colours_of_the_cosmetic_it_belongs_to(self):
        engine, _ = self.transfer_engine()
        plan = engine.plan({'source': {'kind': 'effect', 'effect': 'Skin_Invitational2017_RiotShotgun_Imperial'},
                            'target': {'actor': 'Weapons_AK47_3P.adr'}, 'options': {'size': 256}})
        # The animated finish and the base colours are two different records; moving
        # only the first is what left every transferred gun one flat colour.
        self.assertEqual(plan['baseAppearance']['shaderGroup'], 1863)
        self.assertIn('imperial', plan['baseAppearance']['matchedOn'])
        colours = plan['regionColours']
        self.assertEqual([r['region'] for r in colours], ['A', 'B', 'C'])
        self.assertTrue(all(r['on'] for r in colours))
        self.assertGreater(len({r['color'] for r in colours}), 1, 'three regions should not share one colour')
        self.assertEqual(sorted(plan['baseAppearance']['ramps']), ['A', 'B'])
        skin = engine.draft(plan['id'])
        self.assertEqual([r['color'] for r in skin['region_colors']], [r['color'] for r in colours])

    def test_animation_is_re_aimed_for_the_target_uv_layout(self):
        engine, _ = self.transfer_engine()
        request = {'source': {'kind': 'effect', 'effect': 'Skin_Invitational2017_RiotShotgun_Imperial'},
                   'target': {'actor': 'Weapons_AK47_3P.adr'}, 'options': {'size': 256}}
        aimed = engine.plan(request)
        kept = engine.plan({**request, 'options': {'size': 256, 'flow': 'keep'}})
        frames = aimed['uvFrames']

        def motion(frame, scroll):
            matrix = frame['matrix']
            return [matrix[0][0]*scroll[0] + matrix[0][1]*scroll[1],
                    matrix[1][0]*scroll[0] + matrix[1][1]*scroll[1]]

        def angle(a, b):
            dot = a[0]*b[0] + a[1]*b[1]
            return math.degrees(math.acos(max(-1., min(1., dot/(math.hypot(*a)*math.hypot(*b))))))

        shipped = T.parse_vector(next(p['value'] for p in
                                      next(e for e in hub.SKINS.effects() if e['name'] == request['source']['effect'])['params']
                                      if p['name'] == 'uvScroll'))
        wanted = motion(frames['source'], shipped)
        # The riot shotgun runs its animation down +V; the AK-47 runs the same way
        # down +U, so the shipped numbers alone send it across the gun instead.
        self.assertLess(angle(wanted, motion(frames['target'], T.parse_vector(aimed['params']['uvScroll']))), 1.0)
        self.assertGreater(angle(wanted, motion(frames['target'], T.parse_vector(kept['params']['uvScroll']))), 30.0)
        # Only the heading changes; the speed convention is left alone.
        self.assertAlmostEqual(math.hypot(*T.parse_vector(aimed['params']['uvScroll'])[:2]),
                               math.hypot(*shipped[:2]), places=5)
        self.assertTrue(any('re-aimed' in n for n in aimed['notes']))

    def test_a_finish_moved_onto_its_own_model_keeps_its_shipped_values(self):
        engine, _ = self.transfer_engine()
        plan = engine.plan({'source': {'kind': 'effect', 'effect': 'Skin_Invitational2017_RiotShotgun_Imperial'},
                            'target': {'actor': 'Weapons_RiotShotgun_3P.adr'}, 'options': {'size': 256}})
        self.assertAlmostEqual(plan['report']['uvScaleRatio'], 1.0, places=4)
        self.assertAlmostEqual(plan['correspondence']['meanNormalisedDistance'], 0.0, places=3)


if __name__ == '__main__':
    unittest.main()
