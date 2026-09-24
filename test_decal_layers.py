import base64
import unittest
from asset_studio.textures import png
from skin_layers import flatten
from skin_finish import paint_pixels

def image(rgba):return 'data:image/png;base64,'+base64.b64encode(png(2,1,bytes(rgba))).decode()

class DecalLayersTests(unittest.TestCase):
    def test_decal_is_composited_after_part_corrections(self):
        original=bytes([128,128,128,255]*2)
        corrected=paint_pixels(2,1,original,2,1,[1,1],[{'on':True,'color':'#ff0000'}])
        decal={'image':image([0,0,255,255,0,0,0,0]),'after_paint':True,'blend':'normal','opacity':1}
        doc={'version':1,'base':image(original),'layers':[decal]}
        _,_,out=flatten(doc,(2,1,corrected))
        self.assertEqual(out[:4],bytes([0,0,255,255]))
        self.assertEqual(out[4:],corrected[4:])
        self.assertEqual(doc['base'],image(original))

    def test_decal_visibility_and_alpha_do_not_destroy_underlying_paint(self):
        corrected=bytes([170,20,30,255]*2)
        doc={'version':1,'base':image([0]*8),'layers':[{'color':'#0000ff','opacity':1,'visible':False,'after_paint':True}]}
        self.assertEqual(flatten(doc,(2,1,corrected))[2],corrected)

if __name__=='__main__':unittest.main()
