import importlib.util
import json
from pathlib import Path
import re
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('custom_skin_models1315', HERE / 'custom-skin-models1315.py')
models = importlib.util.module_from_spec(spec)
spec.loader.exec_module(models)


def pixel(*rgba):
    return bytes(rgba)


class ForkedSkinModels(unittest.TestCase):
    def test_embedded_texture_names_may_only_be_swapped_for_names_of_the_same_length(self):
        mesh = b'DMOD\x04\x00SurvivorMale_Head_PumpkinMask_C.dds\x00tail'
        patched = models._retoken(mesh, 'PumpkinMask', 'PumpkinGold')
        self.assertEqual(len(patched), len(mesh))  # offsets inside the mesh must not move
        self.assertIn(b'SurvivorMale_Head_PumpkinGold_C.dds', patched)
        self.assertNotIn(b'PumpkinMask', patched)
        with self.assertRaises(ValueError):
            models._retoken(mesh, 'PumpkinMask', 'PumpkinGolden')
        with self.assertRaises(ValueError):
            models._retoken(mesh, 'NotInThere', 'NotInThere')

    def test_the_tint_puts_the_colour_at_the_anchor_shades_below_it_and_blooms_above(self):
        gold = models._hex('#dfb03a')
        ramp = models.metal_ramp(gold, 0.8)
        for got, want in zip(ramp(0.8), gold):  # the anchor tone is the colour itself
            self.assertAlmostEqual(got, want, places=6)
        dark, bright = ramp(0.4), ramp(1.0)
        self.assertAlmostEqual(dark[0] / dark[1], gold[0] / gold[1], places=5)  # shading keeps the hue
        self.assertLess(sum(dark), sum(ramp(0.8)))
        self.assertGreater(bright[2], gold[2] + 0.05)  # hot spots bloom pale instead of clipping flat
        levels = [sum(ramp(i / 20)) for i in range(21)]
        self.assertEqual(levels, sorted(levels))  # the artwork's own shading order is preserved
        with self.assertRaises(ValueError):
            models._hex('gold')

    def test_the_anchor_follows_each_texture_so_dark_and_bright_art_both_read_as_metal(self):
        # A mostly dark source and a mostly bright one must both land their bulk on the colour.
        dark = models.average_tone(bytes([40, 40, 40, 255]) * 90 + bytes([220, 220, 220, 255]) * 10, 100, 1)
        bright = models.average_tone(bytes([200, 200, 200, 255]) * 90 + bytes([250, 250, 250, 255]) * 10, 100, 1)
        self.assertLess(dark, bright)
        self.assertLess(abs(dark - 40 / 255), 0.05)
        # Unused UV space is pure black and must not drag the anchor down.
        padded = models.average_tone(bytes([0, 0, 0, 255]) * 900 + bytes([200, 200, 200, 255]) * 100, 1000, 1)
        self.assertGreater(padded, 0.7)

    def test_recolour_maps_the_body_to_the_colour_and_leaves_teeth_and_accents_alone(self):
        regions = {'A': '#dfb03a', 'B': '#e0701a', 'C': '#b89a6a'}
        recolour = models.gold_recolour(regions, 0.8)
        body = recolour((200, 200, 200))
        self.assertTrue(body[0] > body[1] > body[2])          # gold: red > green > blue
        self.assertGreater(body[0] - body[2], 100)
        tooth = recolour((235, 235, 235))                      # bright and neutral stays ivory
        self.assertLess(max(tooth) - min(tooth), 60)
        gum = recolour((200, 60, 60))                          # already coloured: takes the accent
        self.assertTrue(gum[0] > gum[1] > gum[2] and gum[1] < 150)
        self.assertEqual(models.gold_recolour(regions, 0.8, keep_ivory=False)((235, 235, 235))[2] <
                         tooth[2], True)                       # without ivory even highlights gild
        self.assertLess(sum(recolour((40, 40, 40))), sum(body))  # shading order is kept

    def test_recolouring_a_dxt1_file_rewrites_only_its_endpoint_colours(self):
        import struct
        header = b'DDS ' + bytes(124)
        # Two blocks: one ordinary four-colour block, one already-flat block.
        first = struct.pack('<HHI', models._to565((200, 200, 200)), models._to565((40, 40, 40)), 0x1B1B1B1B)
        flat = struct.pack('<HHI', models._to565((128, 128, 128)), models._to565((128, 128, 128)), 0)
        out = models.recolour_dxt1(header + first + flat, models.gold_recolour({'A': '#dfb03a', 'B': '#e0701a'}, 0.8))
        self.assertEqual(len(out), len(header) + 16)
        self.assertEqual(out[:128], header)
        c0, c1, indices = struct.unpack_from('<HHI', out, 128)
        self.assertEqual(indices, 0x1B1B1B1B)      # every pixel keeps the index it shipped with
        self.assertGreater(c0, c1)                 # still four-colour, so index 3 is not transparent
        red, _, blue = models._from565(c0)
        self.assertGreater(red - blue, 60)         # the bright endpoint became gold
        # A block that shipped with equal endpoints keeps them equal, so its mode - and therefore
        # whether index 3 means transparent - is exactly what it was.
        flat_c0, flat_c1, _ = struct.unpack_from('<HHI', out, 136)
        self.assertEqual(flat_c0, flat_c1)
        flat_red, _, flat_blue = models._from565(flat_c0)
        self.assertGreater(flat_red - flat_blue, 40)  # and it is gold now, not grey

    def test_installed_forks_are_self_contained_and_never_shadow_stock_names(self):
        registry_file = HERE / 'custom-skins' / 'registry.json'
        if not registry_file.exists():
            self.skipTest('no skins imported')
        forked = {k: v['model'] for k, v in json.loads(registry_file.read_text())['skins'].items() if v.get('model')}
        if not forked:
            self.skipTest('no forked models')
        seen = {}
        for key, model in forked.items():
            folder = HERE / 'custom-skins' / '_models' / key
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(model['files']))  # order is irrelevant
            # Two skins share a file name only when it is the same file (a duplicated draft keeps
            # its uploaded texture); the build installs it once and refuses differing copies.
            for name in model['files']:
                data = (folder / name).read_bytes()
                self.assertEqual(seen.setdefault(name, data), data, name)
            for gender in ('Male', 'Female'):
                xml = (folder / model['actor'].replace('<gender>', gender)).read_text()
                refs = set(re.findall(r'(?:fileName|paletteName)="([^"]+)"', xml))
                refs |= {t for t in re.findall(r'textureName="([^"]+)"', xml) if 'Pumpkin' in t}
                self.assertTrue(refs)
                for ref in refs:
                    # Weapons.mrn is the shared stock animation network; the fork owns the
                    # geometry, palettes and colour maps but deliberately reuses this network.
                    if ref.lower() == 'weapons.mrn':
                        continue
                    self.assertIn(ref.lower(), {f.lower() for f in model['files']}, f'{key}: {ref}')
                self.assertNotIn('PumpkinMask', xml)


if __name__ == '__main__':
    unittest.main()
