import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from skin_finish import animation_pixels, paint_pixels, part_ids


class FinishPixelsTests(unittest.TestCase):
    def test_selected_parts_beyond_three_and_255_survive(self):
        ids=[0,1,3,17,257,300]
        enabled=[False]*300
        enabled[16]=enabled[256]=True
        self.assertEqual(list(animation_pixels(ids,enabled)[::4]),[0,0,0,255,255,0])
        self.assertEqual(part_ids(bytes([1,1,0,255]),True),[257])

    def test_no_animation_is_a_black_mask_not_full_coverage(self):
        self.assertEqual(list(animation_pixels([0,1,17],[False]*17)[::4]),[0,0,0])

    def test_paint_is_diffuse_and_keeps_unpainted_texels_and_alpha(self):
        base=bytes([128,128,128,99, 25,50,75,123])
        out=paint_pixels(2,1,base,2,1,[17,1],[None]*16+[{'on':True,'color':'#800000'}])
        self.assertGreater(out[0],0);self.assertEqual(out[1:4],bytes([0,0,99]))
        self.assertEqual(out[4:],base[4:])

    def test_normalization_resets_unpreviewed_geometry_but_preserves_brightness_zero(self):
        from asset_bridge import normalize_effect
        template={'name':'Test','effect_name':'Multiscroll','params':[
            {'name':k,'value':v} for k,v in [('squashX','0'),('alphaX','1'),('flowPulse','1'),('meshSize','0')]]}
        original={'template_effect':'Test','params':{'squashX':'10','alphaX':'4','flowPulse':'8','brightness1':'0','uvScroll':'0 .2 0 .1'}}
        out,notes=normalize_effect(original,[template])
        self.assertNotIn('squashX',out);self.assertNotIn('alphaX',out)
        self.assertEqual(out['brightness1'],'0');self.assertEqual(out['uvScroll'],'0 .2 0 .1')
        self.assertEqual(original['params']['squashX'],'10');self.assertTrue(notes)


LIVE=Path('E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
@unittest.skipUnless(LIVE.is_dir(),'Local assets unavailable')
class FinishBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pack2editor as h
        h.STATE.add_path(str(LIVE));cls.h=h;cls.client=h.BRIDGE.studio()

    def test_full_shotgun_build_bakes_43_parts_and_one_animation_mask(self):
        from skinmaker import SkinMaker,decode_dds
        from native_import import material,dmat_bytes
        enabled=[False]*43
        for i in (16,17,18,20,22,23,24,26,27,29,30,31,33,36,40):enabled[i]=True
        sample={'id':'finish-regression','name':'Blood Shotgun regression','base_item':'67',
                'actor':None,'part_count':4096,'flow_together':True,
                'template_effect':'Skin_Showdown2017_AR15_Paint',
                'params':{'squashX':'3.15','squashY':'5.23','squashZ':'10','alphaX':'4.16','alphaY':'4.23','alphaZ':'4.83',
                          'flowPulse':'8.26','flowPeriod':'7.85','maskSelector':'0 0 0 0','brightness1':'0'},
                'region_colors':[{'on':True,'color':'#6c1b19' if i in (0,8,9,10,31) else '#121212'} for i in range(43)],
                'anim_parts':enabled}
        with tempfile.TemporaryDirectory() as temp:
            maker=SkinMaker(self.h.STATE,temp);maker.source_studio=self.client
            maker.save_project({'skins':[sample]});built=maker.build(False)
            row=built['skins'][0];files=Path(built['build_dir'])/'files'
            self.assertEqual(row['region_effects'],[])
            report=row['appearance']['editorFinish']
            self.assertEqual(report['regionCount'],43)
            self.assertEqual(len(report['paintedParts']),43)
            self.assertEqual(report['animatedParts'],[i for i,v in enumerate(enabled) if v])
            self.assertGreater(report['animationCoverage'],0);self.assertLess(report['animationCoverage'],1)
            # The game reads a finish mask at the projected model position, never the UVs, so the
            # part mask is not shipped: the effect gets a whole-model mask and says why.
            self.assertEqual(report['animationMask'],'White_Mask.dds')
            self.assertFalse(list(files.glob('Finish_*_Animation.dds')))
            self.assertIn('whole model',report.get('gameMaskNote',''))
            effects=ET.parse(files/'ActorModelMaterialDefinitions.xml')
            effect=next(e for e in effects.findall('.//EffectDefinition') if e.get('name')==row['material_effect_name'])
            values={e.get('name'):e.get('value') for e in effect.findall('Parameter')}
            self.assertEqual(float(values['brightness1']),0)
            for key in ('squashX','squashY','squashZ'):self.assertEqual(float(values[key]),0)
            for key in ('alphaX','alphaY','alphaZ','flowPulse','flowPeriod'):self.assertEqual(float(values[key]),1)
            self.assertEqual(values['maskTexture'],report['animationMask'])
            self.assertEqual(values['maskSelector'],'1.000000 1.000000 1.000000 0.000000')
            colours={p['texture'] for p in report['paintTextures']}
            self.assertTrue(colours)
            record=next(r for r in row['native_import']['files'] if r['output'].lower().endswith('.dme') and any(
                m.get('color') in colours for m in material(dmat_bytes((files/r['output']).read_bytes()))[2]))
            original=self.client.packs.read(record['name']);converted=(files/record['output']).read_bytes()
            self.assertEqual(original[12+len(dmat_bytes(original)):],converted[12+len(dmat_bytes(converted)):])
            actor=ET.fromstring((files/row['actor']).read_bytes())
            alias=next(a for a in actor.iter('Alias') if a.get('semanticHash')=='739857270')
            _,_,parent=decode_dds((files/alias.get('textureName')).read_bytes())
            self.assertEqual(set(parent),{255})
            saved=maker.load_project()['skins'][0]
            self.assertEqual(saved['anim_parts'],enabled)
            self.assertEqual(saved['params']['brightness1'],'0')
            self.assertNotIn(report['animationMask'],saved['params'].values())


if __name__=='__main__':unittest.main()
