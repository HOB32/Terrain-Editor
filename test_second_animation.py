"""Adding an animation to a weapon that already has one.

Two things made this feel impossible on the Imperial and Nautilus shotguns, and
neither was the thing it looked like. A shipped finish brings its own mask, and
compile_finish multiplies that mask into whatever parts you pick - so a new
animation on the Imperial covered a fortieth of the gun instead of a fifth, and
looked like nothing happened. And a weapon whose shipped paint mask has three
regions silently ignored a fourth part while still shipping a lit effect over no
texels at all.
"""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import skin_finish
import skinmaker
from asset_studio.catalog import DEFAULT_SERVER_DATA
from asset_studio.studio import Studio

ASSETS = Path(r'E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets')
DISCOVERY = Path(r'E:\h1z1-devhub-data\projects\asset-studio\discovery.json')
SHOTGUN = 'Weapons_RiotShotgun_3P.adr'
IMPERIAL = 'Skin_Invitational2017_RiotShotgun_Imperial'


class State:
    archives = []


@unittest.skipUnless(ASSETS.is_dir(), 'installed game assets are not available')
class AnimatingAWeaponThatAlreadyHasAFinish(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix='devhub-anim-'))
        (cls.root/'s').mkdir(parents=True)
        if DISCOVERY.is_file():
            shutil.copy(DISCOVERY, cls.root/'s'/'discovery.json')
        with contextlib.redirect_stdout(io.StringIO()):
            cls.studio = Studio(str(ASSETS), cls.root/'s', server_data=DEFAULT_SERVER_DATA,
                                exclude=('zz_custom_skins_x64_0.pack2',))
        cls.maker = skinmaker.SkinMaker(State(), str(cls.root/'hub'))
        cls.maker.source_studio = cls.studio

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def finish(self, **extra):
        skin = {'id': 'probe', 'name': 'probe', 'base_item': None, 'asset_only': True,
                'actor': SHOTGUN, 'actor_source': 'client', 'template_effect': IMPERIAL,
                'params': {}, 'region_colors': [], 'custom_textures': [], **extra}
        return (skin_finish.compile_finish(self.maker, skin)['report'] or {})

    def test_a_shipped_finish_clips_a_new_animation_to_almost_nothing(self):
        """The behaviour being complained about, measured."""
        report = self.finish(anim_parts=[True, False, False])
        self.assertLess(report['animationCoverage'], 0.05,
                        "the Imperial's own mask should still shape the animation by default")

    def test_ignoring_that_mask_gives_the_whole_part(self):
        clipped = self.finish(anim_parts=[True, False, False])['animationCoverage']
        whole = self.finish(anim_parts=[True, False, False], ignore_template_mask=True)['animationCoverage']
        self.assertGreater(whole, clipped*5, 'ignoring the finish mask must actually free the part')
        self.assertGreater(whole, 0.15, 'part A is about a fifth of this model')

    def test_the_clipping_explains_itself(self):
        note = self.finish(anim_parts=[True, False, False]).get('animationNote') or ''
        self.assertIn('own mask', note)
        self.assertIn('Ignore the mask', note, 'the note must name the way out')

    def test_ignoring_the_mask_leaves_no_complaint(self):
        report = self.finish(anim_parts=[True, False, False], ignore_template_mask=True)
        self.assertIsNone(report.get('animationNote'))

    def test_a_part_the_weapons_mask_does_not_have_is_called_out(self):
        """It used to ship a lit effect covering nothing, and say nothing."""
        report = self.finish(anim_parts=[False, False, False, True], part_count=8)
        self.assertEqual(report['animationCoverage'], 0.0)
        note = report.get('animationNote') or ''
        self.assertIn('cover none of this model', note)
        self.assertIn('3 part', note, 'the note should say how many parts this weapon really has')

    def test_turning_the_finish_off_is_not_reported_as_a_fault(self):
        report = self.finish(anim_parts=[False, False, False])
        self.assertIsNone(report.get('animationNote'), 'no parts selected is a choice, not an error')

    def test_an_ordinary_selection_is_left_alone(self):
        """A finish with a neutral mask was never clipped and must stay that way."""
        report = self.finish(anim_parts=[True, True, True],
                             params={'maskTexture': 'White_Mask.dds'})
        self.assertGreater(report['animationCoverage'], 0.5)
        self.assertIsNone(report.get('animationNote'))


class TheSecondAnimationLayer(unittest.TestCase):
    """Multiscroll draws two layers; the editor used to show only one of them."""

    @unittest.skipUnless(ASSETS.is_dir(), 'installed game assets are not available')
    def test_the_unicorn_sparkles_are_the_second_layer(self):
        import re
        from asset_studio.packs import Packs
        with contextlib.redirect_stdout(io.StringIO()):
            packs = Packs(str(ASSETS), exclude=('zz_custom_skins_x64_0.pack2',))
        xml = packs.read('ActorModelMaterialDefinitions.xml').decode('utf-8', 'replace')
        found = re.search(r'<EffectDefinition name="Skin_Payload_AR15_Unicorn"[^>]*>(.*?)</EffectDefinition>', xml, re.S)
        self.assertIsNotNone(found, 'the Unicorn AR-15 effect should be in the shipped definitions')
        params = dict(re.findall(r'<Parameter name="([^"]+)" type="[^"]+" value="([^"]*)"', found.group(1)))
        self.assertEqual(params['patternTexture2'], 'Material_Sparkles_01.dds')
        self.assertNotEqual(params['patternTexture'], params['patternTexture2'],
                            'the two layers carry different patterns')
        self.assertGreater(float(params['brightness2']), 1.0, 'the sparkles are lit')

    @unittest.skipUnless(ASSETS.is_dir(), 'installed game assets are not available')
    def test_the_texture_list_spells_names_the_way_the_game_does(self):
        """The list was built from a lowercased index, so it disagreed with the effects."""
        root = Path(tempfile.mkdtemp(prefix='devhub-tex-'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root/'s').mkdir(parents=True)
        if DISCOVERY.is_file():
            shutil.copy(DISCOVERY, root/'s'/'discovery.json')
        with contextlib.redirect_stdout(io.StringIO()):
            studio = Studio(str(ASSETS), root/'s', server_data=DEFAULT_SERVER_DATA,
                            exclude=('zz_custom_skins_x64_0.pack2',))
        maker = skinmaker.SkinMaker(State(), str(root/'hub'))
        maker.source_studio = studio
        names = maker.textures()
        self.assertIn('Material_Sparkles_01.dds', names)
        spellings = {}
        for name in names:
            spellings.setdefault(name.lower(), []).append(name)
        repeated = [v for v in spellings.values() if len(v) > 1]
        self.assertFalse(repeated, f'a texture is offered twice in different cases: {repeated[:2]}')


if __name__ == '__main__':
    unittest.main()
