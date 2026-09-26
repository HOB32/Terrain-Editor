import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def load(library_root):
    spec = importlib.util.spec_from_file_location('custom_skins1315', HERE / 'custom-skins1315.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.LIBRARY = Path(library_root)
    return module


class CustomSkinLibrary(unittest.TestCase):
    def test_ids_are_allocated_once_and_never_collide_with_the_installed_magnum(self):
        with tempfile.TemporaryDirectory() as root:
            library = load(root)
            registry = library.load_registry()
            magnum = library.allocate(registry, library.MAGNUM_KEY, 4)
            first = library.allocate(registry, 'Skin_Custom_A', 4)
            second = library.allocate(registry, 'Skin_Custom_B', 4)
            # The Magnum keeps the ids saved outfits already reference.
            self.assertEqual((magnum['reward'], magnum['recipe'], magnum['imageSet']), (20000, 20001, 30000))
            self.assertEqual(library.allocate(registry, 'Skin_Custom_A', 4), first)  # stable on re-import
            for field in ('reward', 'recipe', 'number', 'imageSet', 'imageBase', 'shaderGroup'):
                self.assertEqual(len({magnum[field], first[field], second[field]}), 3, field)
            # Blocks of eight images/effects never overlap, and stay clear of the 20100-20133 wardrobe.
            self.assertGreaterEqual(second['imageBase'] - first['imageBase'], 8)
            self.assertGreaterEqual(second['effectBase'] - first['effectBase'], 8)
            self.assertGreater(first['reward'], 20133)
            with self.assertRaises(ValueError):
                library.allocate(registry, 'Skin_Custom_C', 9)
            library.save_registry(registry)
            self.assertEqual(library.load_registry()['skins']['Skin_Custom_B'], second)

    def test_a_skin_can_fix_an_existing_skin_instead_of_adding_one(self):
        with tempfile.TemporaryDirectory() as root:
            library = load(root)
            registry = library.load_registry()
            library.allocate(registry, 'Skin_Custom_GirlAR', 1)
            library.allocate(registry, 'Skin_Custom_Other', 1)
            library.save_registry(registry)
            folder = Path(root) / 'Skin_Custom_GirlAR'
            folder.mkdir()
            (folder / 'skin.json').write_text(json.dumps({'entry': {'base_item_id': 4110}}))
            # Defaults to the stock skin it was built on; the ids it was allocated are untouched.
            before = dict(library.load_registry()['skins']['Skin_Custom_GirlAR'])
            self.assertEqual(library.set_fix('GirlAR'), ('Skin_Custom_GirlAR', 4110))
            after = library.load_registry()['skins']['Skin_Custom_GirlAR']
            self.assertEqual({k: v for k, v in after.items() if k != 'fixes'}, before)
            with self.assertRaises(ValueError):          # one library skin per fixed item
                library.set_fix('Skin_Custom_Other', 4110)
            self.assertEqual(library.set_fix('GirlAR', 0), ('Skin_Custom_GirlAR', None))
            self.assertNotIn('fixes', library.load_registry()['skins']['Skin_Custom_GirlAR'])
            with self.assertRaises(ValueError):
                library.set_fix(library.MAGNUM_KEY if library.MAGNUM_KEY in registry['skins'] else 'missing', 1)

    def test_a_skin_finds_its_menu_category(self):
        library = load(tempfile.gettempdir())
        by_id = {10: {'MODEL_NAME': 'Weapons_AR15_3P.adr'}, 4110: {'MODEL_NAME': ''},
                 1373: {'MODEL_NAME': 'Weapons_M40Sniper_3P.adr'}, 8145: {'MODEL_NAME': ''},
                 1374: {'MODEL_NAME': 'Weapons_RiotShotgun_3P.adr'}, 67: {'MODEL_NAME': 'Weapons_PumpShotgun01.adr'}}
        groups = {10: {16, 25, 29}, 4110: {29}, 1373: {31}, 1374: {26}}
        entry = lambda base, actor: {'name': 'x', 'base_item_id': base, 'actor': actor}
        self.assertEqual(library.prototype_for(entry(4110, 'weapons_ar15_3p.adr'), by_id, groups), (4110, 'base item'))
        self.assertEqual(library.prototype_for(entry(8145, 'weapons_m40sniper_3p.adr'), by_id, groups)[0], 1373)
        # The rebased pump shotgun already shares the BR1315 shotgun actor family.
        self.assertEqual(library.prototype_for(entry(67, 'weapons_pumpshotgun01_3p.adr'), by_id, groups),
                         (1374, 'item sharing the actor model'))
        with self.assertRaises(ValueError):
            library.prototype_for(entry(999, 'weapons_unknown_3p.adr'), by_id, groups)
        # The model decides, not the builder's base: a pumpkin mask built on a bandana base must
        # join the game's own pumpkin masks (head), whatever gender spelling the tables use.
        by_id.update({4951: {'MODEL_NAME': 'Survivor<gender>_Face_Bandana.adr'},
                      2748: {'MODEL_NAME': 'Survivormale_Head_Mask_Pumpkin.adr'}})
        groups.update({4951: {18}, 2748: {4}})
        self.assertEqual(library.prototype_for(entry(4951, 'survivorfemale_head_mask_pumpkin.adr'), by_id, groups),
                         (2748, 'item sharing the actor model'))

    def test_a_renamed_rebuild_takes_over_the_entry_instead_of_listing_the_skin_twice(self):
        with tempfile.TemporaryDirectory() as root:
            library = load(root)
            registry = library.load_registry()
            old = dict(library.allocate(registry, 'Skin_Custom_LightningM40A3_aaa', 4))
            library.allocate(registry, 'Skin_Custom_Other_bbb', 4)
            library.save_registry(registry)
            (library.LIBRARY / 'Skin_Custom_LightningM40A3_aaa').mkdir()
            library.set_display('LightningM40A3_aaa', 'Lightning M40A3 - Ultra Rare', 'Electric Crate')
            ids = library.supersede('Skin_Custom_LightningM40A3_aaa', 'Skin_Custom_LightningM40A3Rare_ccc')
            # Same item numbers (saved outfits keep working) and the chosen text is kept.
            self.assertEqual({k: ids[k] for k in old}, old)
            self.assertEqual(ids['display']['description'], 'Electric Crate')
            skins = library.load_registry()['skins']
            self.assertNotIn('Skin_Custom_LightningM40A3_aaa', skins)
            self.assertEqual(len(skins), 2)
            # Nothing is deleted: the replaced files are parked, and a later import allocates no new block.
            self.assertTrue((library.LIBRARY / '_retired' / 'Skin_Custom_LightningM40A3_aaa').is_dir())
            self.assertEqual(library.allocate(library.load_registry(), 'Skin_Custom_LightningM40A3Rare_ccc', 4)['reward'], old['reward'])
            for bad in (('Skin_Custom_Missing', 'Skin_Custom_New'), ('Skin_Custom_Other_bbb', 'Skin_Custom_LightningM40A3Rare_ccc'),
                        ('Skin_Custom_Other_bbb', 'not a key')):
                with self.assertRaises(ValueError):
                    library.supersede(*bad)

    def test_display_text_survives_in_the_registry_and_rejects_table_breaking_characters(self):
        with tempfile.TemporaryDirectory() as root:
            library = load(root)
            registry = library.load_registry()
            library.allocate(registry, 'Skin_Custom_LightningM40A3_abc', 4)
            library.save_registry(registry)
            key, display = library.set_display('LightningM40A3', 'Lightning M40A3 - Ultra Rare', 'Electric Crate')
            self.assertEqual(key, 'Skin_Custom_LightningM40A3_abc')
            self.assertEqual(library.load_registry()['skins'][key]['display'], display)
            # A re-import allocates nothing new and keeps the text.
            self.assertEqual(library.allocate(library.load_registry(), key, 4)['display']['description'], 'Electric Crate')
            for bad in ('two\nlines', 'caret^cell', 'tab\there', ' ', 'x' * 81):
                with self.assertRaises(ValueError):
                    library.set_display(key, bad)
            with self.assertRaises(ValueError):
                library.set_display('NoSuchSkin', 'x')
            # The screen appends the rarity label, so the tier is stored, not spelled in the name.
            self.assertEqual(library.set_display(key, rarity=8)[1]['rarity'], 8)
            self.assertEqual(library.load_registry()['skins'][key]['display']['name'], 'Lightning M40A3 - Ultra Rare')
            for bad in (1, 99, -8):
                with self.assertRaises(ValueError):
                    library.set_display(key, rarity=bad)
            # BR1315 carries the Riot shotgun; a skin authored on the pump model must follow it.
            self.assertEqual(library.MODEL_SUBSTITUTE['weapons_pumpshotgun01_3p.adr'], 'Weapons_PumpShotgun01_3P.adr')

    def test_the_installed_library_remaps_every_skin_into_its_own_block(self):
        library = load(HERE / 'custom-skins')
        if not (library.LIBRARY / 'registry.json').exists():
            self.skipTest('no skins imported')
        skins = library.skins()
        effects, images, rewards = [], [], []
        for skin in skins:
            effects += list(skin['effectMap'].values()); images += list(skin['imageMap'].values())
            rewards += [skin['ids']['reward'], skin['ids']['recipe']]
            entry = skin['record']['entry']
            # An animated effect is optional; a skin that has one must map it into its block.
            if entry.get('material_effect_id'):
                self.assertIn(entry['material_effect_id'], skin['effectMap'])
            self.assertEqual(len(skin['effects']), len(skin['effectMap']))
            # Imported builds list icon_files; hand-made records name their icon in the image rows.
            for name in entry.get('icon_files') or [r['FILE_NAME'] for r in skin['record'].get('images', [])]:
                self.assertTrue((skin['folder'] / 'files' / name).read_bytes().startswith(b'DDS '))
        for ids in (effects, images, rewards):
            self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(rewards) & set(range(20100, 20134)))


if __name__ == '__main__':
    unittest.main()
