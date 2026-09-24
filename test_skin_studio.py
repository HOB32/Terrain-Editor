import base64
import copy
import json
import math
from pathlib import Path
import unittest

from asset_studio.textures import png
from asset_studio.appearance import compose, bezier
from asset_studio.tint_projection import decal_uv, sample_decal
from skin_layers import decode_image, flatten, blend_pixel
from skin_transfer import _png_rgba
from weapon_mesh import rebuild
from asset_studio.dme import Layouts, Model, obj_export
from asset_studio.test_tools import LAYOUTS, triangle_fixture


def image(data,w=4,h=4):
    return 'data:image/png;base64,'+base64.b64encode(png(w,h,data)).decode()

def vec(*v):return {f'FLOAT{i+1}_DEFAULT':n for i,n in enumerate(v)}


class NativeShaderTests(unittest.TestCase):
    def test_scale_precedes_counterclockwise_rotation(self):
        p={'DecalTintTranslation':vec(.2,.3),'DecalTintScale':vec(.2,.4),'DecalTintRotation':vec(math.pi/2)}
        u,v=decal_uv(.24,.42,p)
        self.assertAlmostEqual(u,.2);self.assertAlmostEqual(v,.7)
        self.assertEqual(sample_decal((1,1,b'\xff'*4),4,4,p),bytes(4))

    def test_quadratic_ramp_keeps_identity_and_uses_midtone_as_control(self):
        self.assertAlmostEqual(bezier(.3,(0,.5,1)),.3)
        self.assertAlmostEqual(bezier(.5,(0,1,0)),.5)

    def test_normal_red_selects_tint_b_then_a(self):
        p={}
        for suffix,col in [('A',(0,0,1)),('B',(1,0,0))]:
            for shade in ('Shadow','Midtone','Highlight'):p['BaseTint'+shade+suffix]=vec(*col)
        normal=(2,1,bytes([0,0,0,255,255,0,0,255]))
        out,_=compose(2,1,bytes([128,128,128,255]*2),p,{'NormalControls':normal})
        self.assertEqual(_png_rgba(out,2,1),bytes([255,0,0,255,0,0,255,255]))

    def test_tiling_alpha_is_not_colour_opacity(self):
        p={'ShowTilingTint':{'BOOLEAN_DEFAULT':True}}
        def run(alpha):
            result,_=compose(1,1,bytes([100,80,60,255]),p,{'NormalControls':(1,1,bytes([128,0,255,255])),
                'TilingTint':(1,1,bytes([255,255,255,alpha])),'ProjectedLayers':True})
            return _png_rgba(result,1,1)
        self.assertEqual(run(0),run(255));self.assertEqual(run(0),bytes([255]*4))


class LayerTests(unittest.TestCase):
    def test_mask_and_blend_leave_unselected_texels_unchanged(self):
        base=bytes([100,120,140,255]*16);mask=bytes([255]*4+[0]*60)
        d={'version':1,'base':image(base),'layers':[{'color':'#ff0000','opacity':.5,'blend':'multiply','mask':image(mask)}]}
        before=copy.deepcopy(d);w,h,out=flatten(d)
        self.assertEqual(out[:4],bytes([100,60,70,255]));self.assertEqual(out[4:],base[4:]);self.assertEqual(d,before)

    def test_overlay_and_transparent_source_over(self):
        self.assertEqual(blend_pixel((128,128,128,255),(255,0,0,255),1,'overlay'),(255,1,1,255))
        self.assertEqual(blend_pixel((0,0,0,0),(50,100,200,128),1,'normal'),(50,100,200,128))

    def test_order_visibility_and_opacity_zero(self):
        d={'version':1,'base':image(bytes([50,60,70,255]*16)),'layers':[
            {'color':'#ff0000','opacity':1,'blend':'normal'},
            {'color':'#00ff00','opacity':0,'blend':'normal'},
            {'color':'#0000ff','opacity':1,'blend':'normal','visible':False}]}
        self.assertEqual(flatten(d)[2][:4],bytes([255,0,0,255]))
        d['layers'][2]['visible']=True
        self.assertEqual(flatten(d)[2][:4],bytes([0,0,255,255]))

    def test_invalid_payload_or_wrong_mask_dimensions_fails(self):
        with self.assertRaises(ValueError):decode_image('https://example.com/image.png')
        d={'version':1,'base':image(bytes([128]*64)),'layers':[{'color':'#ffffff','mask':image(bytes([255]*4),1,1)}]}
        with self.assertRaises(ValueError):flatten(d)

    def test_browser_png_fixture_decodes_and_matches(self):
        path=Path(__file__).parents[1]/'studio-layer-fixture.json'
        if not path.is_file():self.skipTest('Run browser workflow first')
        for d in json.loads(path.read_text()).values():
            w,h,pixels=flatten(d)
            self.assertEqual(len(pixels),w*h*4)
            self.assertTrue(any(l.get('mask') for l in d['layers']))


class WeaponTests(unittest.TestCase):
    def test_new_topology_retains_material_and_parses(self):
        raw=triangle_fixture();layouts=Layouts(LAYOUTS)
        obj='v 0 0 0\nv 1 0 0\nv 0 1 0\nv .1 0 0\nvt 0 0\nvt 1 0\nvt 0 1\nvt .1 0\nf 1/1 4/4 3/3\nf 4/4 2/2 3/3\n'
        out,model,report=rebuild(raw,layouts,obj)
        self.assertEqual(model.dmat,Model(raw,layouts).dmat)
        self.assertEqual(len(model.meshes[0].positions),4);self.assertEqual(len(model.meshes[0].indices),6)
        self.assertTrue(report['rigBytesPreserved']);self.assertFalse(report['inGameValidated'])

    def test_missing_uv_or_wrong_scale_is_rejected(self):
        layouts=Layouts(LAYOUTS);raw=triangle_fixture()
        with self.assertRaisesRegex(ValueError,'texture coordinates'):rebuild(raw,layouts,'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3')
        with self.assertRaisesRegex(ValueError,'donor'):
            rebuild(raw,layouts,obj_export(Model(raw,layouts)).replace('v 0 0 0','v 5 5 5'))


if __name__=='__main__':unittest.main()
