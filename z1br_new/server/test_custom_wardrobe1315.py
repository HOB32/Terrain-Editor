import copy
import hashlib
from pathlib import Path
import runpy
import tempfile
import unittest
import xml.etree.ElementTree as ET

wardrobe = runpy.run_path(str(Path(__file__).with_name('custom-wardrobe1315.py')))
models = runpy.run_path(str(Path(__file__).with_name('patch-preview-assets.py')))


class LocaleTests(unittest.TestCase):
    def test_magnum_region_colours_keep_native_types_and_remove_donor_decals(self):
        names = ['PatternTintBaseColor'+str(i) for i in range(3)] + [
            'ShowDecalTint','PunchThroughDecal','ShowTilingTint','UseSecondPattern',
            'ShowWearGrunge','UsePaintLayerWear','ShowPatternTint',
            'DecalTint','TilingTint','Pattern0TintMap','Pattern1TintMap']
        source = {'SHADER_PARAMETER_DEFINITIONS': [
            {'ID':3246, 'SHADER_PARAMETER_DATA': {
                'SEMANTIC':name, 'SHADER_VALUE_TYPE_ID':4 if 'BaseColor' in name else 5,
                'BOOLEAN_DEFAULT':True, 'TEXTURE_DEFAULT':'donor.dds',
                **{f'FLOAT{i}_DEFAULT':0 for i in range(1,5)}}} for name in names]}
        original = copy.deepcopy(source)
        regions = [{'region':r,'color':c} for r,c in zip('ABC',['#121212','#1f55c8','#4870c7'])]
        result = wardrobe['magnum_colours'](source, regions)
        for i, rgb in enumerate([(18,18,18),(31,85,200),(72,112,199)]):
            parameter = result['PatternTintBaseColor'+str(i)]
            self.assertEqual(parameter['SHADER_VALUE_TYPE_ID'], 4)
            self.assertEqual([parameter[f'FLOAT{n}_DEFAULT'] for n in range(1,5)],
                             [v/255 for v in rgb]+[1])
        self.assertTrue(result['ShowPatternTint']['BOOLEAN_DEFAULT'])
        self.assertFalse(result['ShowDecalTint']['BOOLEAN_DEFAULT'])
        self.assertFalse(result['PunchThroughDecal']['BOOLEAN_DEFAULT'])
        self.assertEqual(result['Pattern0TintMap']['TEXTURE_DEFAULT'], 'black.dds')
        self.assertEqual(source, original)
        with self.assertRaisesRegex(ValueError, 'region colour: C'):
            wardrobe['magnum_colours'](source, regions[:2])

    def test_magnum_effect_preserves_geometry_without_multiplying_disjoint_masks(self):
        effect = ET.Element('EffectDefinition')
        for name in ['meshSize','brightness1','brightness2','maskTexture','maskScaleOffset','uvScroll','flowAmount']:
            ET.SubElement(effect, 'Parameter', name=name, value='100')
        wardrobe['fit_magnum_effect'](effect)
        values = {p.get('name'):p.get('value') for p in effect}
        self.assertGreater(float(values['meshSize']), 0)
        self.assertLessEqual(float(values['meshSize']), 0.002)
        self.assertEqual(values['maskTexture'], 'White_Mask.dds')
        self.assertLess(float(values['brightness1']), 100)
        self.assertNotEqual(values['uvScroll'], '0.000000 0.000000 0.000000 0.000000')

    def test_authored_glove_variant_wins_over_generic_icon_without_shader_data(self):
        item = {'ID':'2284', 'NAME_ID':'12086', 'ITEM_CLASS':'25008'}
        base = 'Survivor<gender>_Hands_Gloves_Fingerless.adr'
        actual = base[:-4] + '_StitchedLeather_USFlag.adr'
        prior = dict(item, MODEL_NAME=actual)
        choose = models['baked_variant']
        self.assertEqual(choose(item, prior, base, set(), lambda _: []), actual)
        self.assertIsNone(choose(item, prior, base, {2284}, lambda _: []))
        self.assertIsNone(choose(item, prior, base, set(), lambda _: ['missing DDS']))
        self.assertIsNone(choose(item, dict(prior, NAME_ID='999'), base, set(), lambda _: []))
        self.assertIsNone(choose(item, dict(prior, MODEL_NAME='DifferentActor.adr'), base, set(), lambda _: []))

    def test_new_names_preserve_records_and_keep_offsets_increasing(self):
        with tempfile.TemporaryDirectory() as root:
            client = Path(root); locale = client/'Locale'; locale.mkdir()
            records = [b'1\tucdt\tFirst\nEmbedded line', b'4294967295\tucdt\tLast']
            data = b'\xef\xbb\xbf'; rows = []
            for record in records:
                rows.append(record.split(b'\t')[0].decode()+f'\t{len(data)}\t{len(record)}\td')
                data += record + b'\r\n'
            directory = '## Count:\t2\r\n## MD5Checksum: '+hashlib.md5(data).hexdigest().upper()+'\r\n'+'\r\n'.join(rows)+'\r\n'
            (locale/'en_us_data.dat').write_bytes(data)
            (locale/'en_us_data.dir').write_text(directory, newline='')
            wardrobe['stage_locale'](client, {920000:'Lightning Magnum [Local]'})
            new = (locale/'en_us_data.dat.tmp').read_bytes()
            index = (locale/'en_us_data.dir.tmp').read_text().splitlines()
            entries = [line.split('\t') for line in index if not line.startswith('#')]
            self.assertEqual(len(entries), 3)
            offsets = [int(row[1]) for row in entries]
            self.assertEqual(offsets, sorted(set(offsets)))
            self.assertEqual([int(row[0]) for row in entries], sorted(int(row[0]) for row in entries))
            self.assertTrue(all(record in new for record in records))
            for key, start, length, kind in entries:
                self.assertEqual(new[int(start):int(start)+int(length)].split(b'\t')[0], key.encode())
            self.assertIn('## MD5Checksum: '+hashlib.md5(new).hexdigest().upper(), index)
            self.assertEqual((locale/'en_us_data.dat').read_bytes(), data)

    def test_gq_gloves_are_not_silently_substituted(self):
        names = [row[0] for row in wardrobe['WEARABLES']]
        self.assertEqual(len(names), 17)
        self.assertNotIn('GQ Gloves', names)
        self.assertFalse(any('Driving' in row[2] for row in wardrobe['WEARABLES']))


if __name__ == '__main__':
    unittest.main()


class TintRampTest(unittest.TestCase):
    """The ramp IS the colour for this family, so a recolour must move it, not flatten it.

    Read out of the shipped data: the stock pumpkin (group 815) enables no tint layers and its
    orange lives entirely in BaseTint*A/B, while the shipped Showdown Gold AR-15 (group 261) has
    near-black BaseTint stops and gets its gold from the decal and tiling layers it switches on.
    So 0/0.5/1 is not an identity - it repaints the model black-to-white, which is what made the
    forked helmets dark.
    """

    STOCK = {'BaseTintShadowA': (0.135, 0.059, 0.000), 'BaseTintMidtoneA': (0.393, 0.234, 0.355),
             'BaseTintHighlightA': (0.826, 0.390, 0.000), 'BaseTintShadowB': (0.140, 0.055, 0.061),
             'BaseTintMidtoneB': (0.596, 0.338, 0.107), 'BaseTintHighlightB': (0.663, 0.559, 0.398)}

    def parameters(self):
        return {name: {'SEMANTIC': name, 'FLOAT1_DEFAULT': rgb[0], 'FLOAT2_DEFAULT': rgb[1],
                       'FLOAT3_DEFAULT': rgb[2], 'FLOAT4_DEFAULT': 0.5}
                for name, rgb in self.STOCK.items()}

    def luminance(self, rgb):
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

    def test_every_stop_keeps_its_brightness(self):
        result = wardrobe['recolour_ramp'](self.parameters())
        for name, original in self.STOCK.items():
            recoloured = [result[name][f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3)]
            self.assertAlmostEqual(self.luminance(recoloured), self.luminance(original), places=3,
                                   msg=f'{name} changed brightness')

    def test_the_hue_is_gold_and_no_stop_is_black(self):
        result = wardrobe['recolour_ramp'](self.parameters())
        for name in self.STOCK:
            red, green, blue = (result[name][f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3))
            self.assertGreater(red, blue, f'{name} is not warm')
            self.assertGreater(green, blue, f'{name} is not gold')
            # A stop that collapses to black is exactly the bug this replaced.
            self.assertGreater(red + green + blue, 0.0, name)
            self.assertEqual(result[name]['FLOAT4_DEFAULT'], 0.5, "alpha is the donor's")

    def test_a_group_without_the_ramp_is_an_error(self):
        with self.assertRaises(ValueError):
            wardrobe['recolour_ramp']({'ShowPatternTint': {'SEMANTIC': 'ShowPatternTint'}})

    def test_only_the_decal_stamp_is_switched_off(self):
        # Switching every layer off is what made the helmets black; only the donor's decal
        # artwork has to go, because a fork does not want it painted over its own texture.
        self.assertEqual(set(wardrobe['DECAL_LAYERS']), {'ShowDecalTint', 'PunchThroughDecal'})


class ForkGroupTest(unittest.TestCase):
    """Never remove a donor's only source of colour."""

    # Scaled from the stock pumpkin's own ramp, so the fixture has a real falloff to read rather
    # than six identical stops.
    FALLOFF = {'Shadow': 0.16, 'Midtone': 0.48, 'Highlight': 1.0}

    def ramp(self, rgb):
        return {f'BaseTint{level}{channel}': {
                    'SEMANTIC': f'BaseTint{level}{channel}',
                    'FLOAT1_DEFAULT': round(rgb[0] * scale, 6),
                    'FLOAT2_DEFAULT': round(rgb[1] * scale, 6),
                    'FLOAT3_DEFAULT': round(rgb[2] * scale, 6),
                    'FLOAT4_DEFAULT': 0.5}
                for level, scale in self.FALLOFF.items() for channel in 'AB'}

    def donor(self, rgb, decal=True):
        parameters = self.ramp(rgb)
        for name in wardrobe['DECAL_LAYERS']:
            parameters[name] = {'SEMANTIC': name, 'BOOLEAN_DEFAULT': decal}
        return list(parameters.values())

    def test_a_coloured_ramp_is_recoloured_and_the_decal_dropped(self):
        # The pumpkin pattern: colour in the ramp, so the donor's artwork can go.
        # The pumpkin's own shape: strongly hued, so the ramp is the colour source.
        result = wardrobe['fork_group'](self.donor((0.826, 0.390, 0.000)), hue=wardrobe['GOLD'], ramped=True)
        self.assertGreater(result['BaseTintHighlightA']['FLOAT1_DEFAULT'],
                           result['BaseTintHighlightA']['FLOAT3_DEFAULT'], 'should be warm')
        for name in wardrobe['DECAL_LAYERS']:
            self.assertFalse(result[name]['BOOLEAN_DEFAULT'])

    def test_a_black_ramp_keeps_its_layers_untouched(self):
        # The ape and Showdown Gold AR-15 pattern: the layers ARE the colour.
        # The ape's shape: near-grey shading, colour supplied by the layers.
        result = wardrobe['fork_group'](self.donor((0.136, 0.121, 0.163)), hue=wardrobe['GOLD'], ramped=True)
        for name in wardrobe['DECAL_LAYERS']:
            self.assertTrue(result[name]['BOOLEAN_DEFAULT'],
                            'switching this off leaves a silhouette')
        self.assertEqual(result['BaseTintHighlightA']['FLOAT1_DEFAULT'], 0.136,
                         'a grey shading ramp must not be recoloured')

    def test_the_donor_is_not_mutated(self):
        donor = self.donor((0.826, 0.390, 0.000))
        before = {p['SEMANTIC']: p['FLOAT1_DEFAULT'] for p in donor if 'FLOAT1_DEFAULT' in p}
        wardrobe['fork_group'](donor, hue=wardrobe['GOLD'], ramped=True)
        after = {p['SEMANTIC']: p['FLOAT1_DEFAULT'] for p in donor if 'FLOAT1_DEFAULT' in p}
        self.assertEqual(before, after, 'the donor group must not be mutated in place')
        self.assertEqual(before['BaseTintHighlightA'], 0.826)

    def test_a_grey_ramp_is_told_apart_from_a_hued_one(self):
        # Brightness does not separate them - the ape's ramp sums brighter than the Showdown
        # AR-15's and both are shading. Saturation does.
        coloured = {p['SEMANTIC']: p for p in self.donor((0.826, 0.390, 0.000))}
        grey = {p['SEMANTIC']: p for p in self.donor((0.136, 0.121, 0.163))}
        self.assertTrue(wardrobe['ramp_carries_colour'](coloured))
        self.assertFalse(wardrobe['ramp_carries_colour'](grey))

    def test_the_diagnostic_is_off_unless_a_file_asks_for_it(self):
        # tint_hue() reads state/skin-diagnostic.json; with no valid file it must be plain gold
        # and not flat, so a normal build is never accidentally a diagnostic build.
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / 'skin-diagnostic.json'
            hue, flat, shape = wardrobe['tint_hue'](missing)
            self.assertEqual(hue, wardrobe['GOLD'], 'no file means the built-in gold')
            self.assertFalse(flat, 'a normal build is never a flat-colour diagnostic')
            self.assertIsNone(shape)
            # A malformed file must not change behaviour either.
            missing.write_text('not json at all')
            self.assertEqual(wardrobe['tint_hue'](missing)[0], wardrobe['GOLD'])
            # The control mode asks for the donor's own ramp, signalled by no hue.
            missing.write_text('{"stock": true}')
            self.assertIsNone(wardrobe['tint_hue'](missing)[0])
        # The hue is tunable, so assert what it has to BE rather than one exact triple: warm, and
        # saturated enough that scaling it toward the shadow stop stays gold instead of going
        # olive, which is what a desaturated gold did on the mask.
        red, green, blue = wardrobe['GOLD']
        self.assertEqual(red, 1.0)
        self.assertGreater(red, green)
        self.assertGreater(green, blue)
        self.assertGreater((red - blue) / red, 0.8, 'a desaturated gold dims to khaki')

    def test_both_ramps_take_the_new_colour(self):
        """Recolouring only ramp A rendered the mask dark maroon in game.

        Ramp B's stock shadow stop is (0.140, 0.055, 0.061) and it dominates the visible surface,
        so leaving it at the donor's values paints the body that colour. Both ramps gold is the
        only configuration that has produced a good golden pumpkin on screen. Separating the teeth
        needs a paint mask, not a different split of these two.
        """
        result = wardrobe['fork_group'](self.donor((0.826, 0.390, 0.000)), hue=wardrobe['GOLD'])
        for channel in 'AB':
            highlight = [result[f'BaseTintHighlight{channel}'][f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3)]
            self.assertEqual(highlight, list(wardrobe['GOLD']), f'ramp {channel} must be recoloured')
            shadow = [result[f'BaseTintShadow{channel}'][f'FLOAT{n}_DEFAULT'] for n in (1, 2, 3)]
            self.assertGreater(shadow[0], shadow[2], 'the dark end stays warm, not maroon')
            self.assertLess(shadow[0], 0.35 * highlight[0], 'real depth for the carving')

    def test_the_falloff_is_read_from_the_donor_not_invented(self):
        donor = self.donor((0.826, 0.390, 0.000))
        shape = wardrobe['donor_falloff']({p['SEMANTIC']: p for p in donor}, 'A')
        self.assertEqual(shape['Highlight'], 1.0, 'normalised to the brightest stop')
        self.assertLess(shape['Shadow'], shape['Midtone'])
        # A donor with no usable ramp falls back rather than dividing by zero.
        black = {p['SEMANTIC']: p for p in self.donor((0.0, 0.0, 0.0))}
        self.assertIsNone(wardrobe['donor_falloff'](black, 'A'))

    def test_the_diagnostic_is_off_unless_a_file_asks_for_it(self):
        # tint_hue() reads state/skin-diagnostic.json; with no valid file it must be plain gold
        # and not flat, so a normal build is never accidentally a diagnostic build.
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / 'skin-diagnostic.json'
            hue, flat, shape = wardrobe['tint_hue'](missing)
            self.assertEqual(hue, wardrobe['GOLD'], 'no file means the built-in gold')
            self.assertFalse(flat, 'a normal build is never a flat-colour diagnostic')
            self.assertIsNone(shape)
            # A malformed file must not change behaviour either.
            missing.write_text('not json at all')
            self.assertEqual(wardrobe['tint_hue'](missing)[0], wardrobe['GOLD'])
            # The control mode asks for the donor's own ramp, signalled by no hue.
            missing.write_text('{"stock": true}')
            self.assertIsNone(wardrobe['tint_hue'](missing)[0])
        # The hue is tunable, so assert what it has to BE rather than one exact triple: warm, and
        # saturated enough that scaling it toward the shadow stop stays gold instead of going
        # olive, which is what a desaturated gold did on the mask.
        red, green, blue = wardrobe['GOLD']
        self.assertEqual(red, 1.0)
        self.assertGreater(red, green)
        self.assertGreater(green, blue)
        self.assertGreater((red - blue) / red, 0.8, 'a desaturated gold dims to khaki')


