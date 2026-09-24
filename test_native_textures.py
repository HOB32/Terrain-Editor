import hashlib
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
import zipfile

from asset_studio.appearance import compose
from asset_studio.localization import plain_label
from asset_studio.native_textures import TextureSources, native_composite, export_textures
from skin_transfer import _png_rgba, decal_through_uv1


def vec(*values):
    return {f'FLOAT{i+1}_DEFAULT':v for i,v in enumerate(values)}


class ColourTests(unittest.TestCase):
    def test_identity_decal_ramp_preserves_coloured_artwork(self):
        art=bytes([194,118,23,255,10,145,226,255])
        parameters={'ShowDecalTint':{'BOOLEAN_DEFAULT':True},'DecalMainUV':{'BOOLEAN_DEFAULT':True},'DecalTintTranslation':vec(.5,.5),
                    'DecalTintShadow':vec(0,0,0),'DecalTintMidtone':vec(.5,.5,.5),'DecalTintHighlight':vec(1,1,1)}
        image,_=compose(2,1,bytes([128,128,128,255]*2),parameters,{'DecalTint':(2,1,art)})
        self.assertEqual(bytes(_png_rgba(image,2,1)),art)

    def test_greyscale_decal_still_reads_coloured_ramp(self):
        parameters={'ShowDecalTint':{'BOOLEAN_DEFAULT':True},'DecalMainUV':{'BOOLEAN_DEFAULT':True},'DecalTintTranslation':vec(.5,.5),
                    'DecalTintShadow':vec(0,0,0),'DecalTintMidtone':vec(.5,0,0),'DecalTintHighlight':vec(1,0,0)}
        image,_=compose(1,1,bytes([32,32,32,255]),parameters,{'DecalTint':(1,1,bytes([255]*4))})
        self.assertEqual(bytes(_png_rgba(image,1,1)),bytes([255,0,0,255]))

    def test_decal_uv_projection_uses_border_outside_authored_rectangle(self):
        mesh=SimpleNamespace(positions=[(0,0,0),(1,0,0),(0,1,0)],normals=[(0,0,1)]*3,uvs=[(0,0),(1,0),(0,1)],uvs1=[(2,0),(3,0),(2,1)],indices=[0,1,2])
        rgba=decal_through_uv1(SimpleNamespace(meshes=[mesh]),(1,1,bytes([30,80,120,255])),8,{},height=4)
        self.assertEqual(len(rgba),8*4*4)
        self.assertEqual(sum(a>0 for a in rgba[3::4]),0)

    def test_game_formatting_is_removed_from_names(self):
        self.assertEqual(plain_label('<font color="#0a9dce">Hugz &amp; friends</font>'),'Hugz & friends')

    def test_fallback_is_exact_texture_only_and_primary_wins(self):
        def packs(root,files):
            return SimpleNamespace(root=Path(root),find=lambda n:SimpleNamespace(pack=Path(root)/'data.pack') if n in files else None,read=lambda n:files[n])
        primary=packs('old',{'same.dds':b'old DDS'})
        fallback=packs('new',{'same.dds':b'new DDS','shared.dds':b'DDS shared','Model.dme':b'model'})
        reader=TextureSources(primary,fallback)
        self.assertEqual(reader.read('same.dds'),b'old DDS')
        self.assertEqual(reader.read('shared.dds'),b'DDS shared')
        self.assertIsNone(reader.find('Model.dme'))
        self.assertIsNone(reader.find('shared_02.dds'))


LIVE=Path('E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
@unittest.skipUnless(LIVE.is_dir(),'Local assets unavailable')
class NativeTextureIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pack2editor as h
        h.STATE.add_path(str(LIVE));cls.h=h;cls.s=h.BRIDGE.depot_studio('/studio3')

    def test_patriotic_resolves_shared_stripes_and_keeps_provenance(self):
        from native_import import prepare,require_ready
        files,report=prepare(self.s,self.h.BRIDGE.studio(),'skin:2593:9591:1:167')
        require_ready(report)
        entry=next(r for r in report['sharedTextures'] if r['name']=='Stripes_03_DT.dds')
        raw=self.h.BRIDGE.studio().packs.read(entry['name'])
        self.assertEqual(entry['sha256'],hashlib.sha256(raw).hexdigest())
        output=next(r['output'] for r in report['files'] if r['name']==entry['name'])
        self.assertEqual(files[output],raw)
        self.assertFalse(self.s.packs.find(entry['name']))

    def test_patriotic_preserves_native_red_blue_and_reports_decal_coverage(self):
        product=native_composite(self.h.BRIDGE.depot_studio('/studio2'),'skin:2593:9591:1:167',maximum=256)
        placed=product['layers']['placed-DecalTint'][2]
        if not any(placed[3::4]):
            self.assertTrue(any('covers no texels' in note for note in product['notes']))
        pixels=_png_rgba(product['png'],product['width'],product['height'])
        red=sum(pixels[i]>pixels[i+1]+30 and pixels[i]>pixels[i+2]+30 for i in range(0,len(pixels),4))
        self.assertGreater(red,1000)
        blue=sum(pixels[i+2]>pixels[i]+15 and pixels[i+2]>pixels[i+1]+10 for i in range(0,len(pixels),4))
        self.assertGreater(blue,1000)
        self.assertGreater(sum(a==0 for a in placed[3::4]),1000)

    def test_hugz_export_has_full_resolution_png_layers_and_exact_dds(self):
        original=self.s.projects
        with tempfile.TemporaryDirectory() as temp:
            self.s.projects=Path(temp)
            try:result=export_textures(self.s,'skin:2803:9564:1:188')
            finally:self.s.projects=original
            folder=Path(result['folder']);manifest=result['manifest']
            self.assertNotIn('<font',manifest['label'])
            path=folder/manifest['editable'][0]['path'];image=path.read_bytes()
            width,height=struct.unpack_from('>II',image,16)
            raw=self.s.packs.read('SurvivorMale_Chest_Shirt_Scrubs_C.dds')
            self.assertEqual((height,width),struct.unpack_from('<II',raw,12))
            self.assertTrue((folder/'layers/mesh-01-DecalTint.png').is_file())
            self.assertTrue((folder/'editable/mesh-01-uv.svg').is_file())
            self.assertEqual((folder/'originals/KuramaTeddy_01_DT.dds').read_bytes(),self.s.packs.read('KuramaTeddy_01_DT.dds'))
            with zipfile.ZipFile(folder/'project.zip') as archive:
                self.assertIn('editable/mesh-01-colour.png',archive.namelist())
                self.assertIn('metadata/appearance.json',archive.namelist())
            pixels=_png_rgba(image,width,height)
            self.assertGreater(sum(pixels[i]>pixels[i+1]+30 and pixels[i+1]>pixels[i+2]+20 for i in range(0,len(pixels),4)),100)


if __name__=='__main__':unittest.main()
