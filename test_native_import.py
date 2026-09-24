"""Import tests use real archive containers; game files are read-only fixtures."""
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET

import pack1tool
import pack2tool
from asset_studio.dme import Layouts, Model, material_hash
from asset_studio.packs1 import Packs1
from asset_studio.studio import Studio
from asset_studio.test_tools import LAYOUTS, triangle_fixture
from native_import import material, rewrite, dmat_bytes, prepare, references, require_ready, mesh_textures, bind_color_texture


def textured_triangle(texture='Body_C.dds'):
    original=triangle_fixture()
    tex=texture.encode()+b'\0'
    param=struct.pack('<5I', -1295769314 & 0xffffffff, 4, 5, 4, material_hash(texture.upper()))
    mat=b'DMAT'+struct.pack('<II',1,len(tex))+tex+struct.pack('<5I',1,123,len(param)+8,1812334699,1)+param
    return original[:8]+struct.pack('<I',len(mat))+mat+original[12+len(dmat_bytes(original)):]


class NativeArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.source=root/'old';self.source.mkdir()
        self.target=root/'new';self.target.mkdir()
        self.mesh=textured_triangle()
        self.files={'Weapon_Test.adr': b'<ActorRuntime><Base fileName="Body.dme" paletteName="Body.dma"/></ActorRuntime>',
                    'Body.dme':self.mesh,'Body.dma':dmat_bytes(self.mesh),'Body_C.dds':b'original DDS and mip bytes',
                    'materials_3.xml':LAYOUTS,'Models.txt':b'#ID^MODEL_FILE_NAME^DESCRIPTION\n1^Weapon_Test.adr^Test\n'}
        pack1tool.write_archive(self.source/'old.pack',list(self.files.items()))
        current=dict(self.files,**{'Body_C.dds':b'new client texture with the same filename'})
        pack2tool.write_archive(str(self.target/'new.pack2'),[(pack2tool.name_hash(k),v,True,1) for k,v in current.items()]+[
            (pack2tool.NAMELIST_HASH,pack2tool.build_namelist(current),True,1)])
        self.old=Studio(self.source,root/'old-projects',server_data=root/'none',reader=Packs1)
        self.new=Studio(self.target,root/'new-projects',server_data=root/'none',reader=Packs1)

    def tearDown(self): self.tmp.cleanup()

    def test_same_name_different_bytes_keeps_the_source_texture(self):
        files,r=prepare(self.old,self.new,'Weapon_Test.adr')
        self.assertTrue(r['ready'],r['errors']);self.assertEqual(r['collisionCount'],1)
        texture=next(x for x in r['files'] if x['name']=='Body_C.dds')
        self.assertEqual(files[texture['output']],self.files['Body_C.dds'])
        self.assertNotIn('Body_C.dds',files)
        for f in files.values():
            for ref in references(f): self.assertIn(ref,files)

    def test_binary_rewrite_preserves_geometry_and_updates_texture_hashes(self):
        changed=rewrite(self.mesh,{'body_c.dds':'Private_Body_C.dds'})
        oldmat=dmat_bytes(self.mesh);newmat=dmat_bytes(changed)
        self.assertEqual(self.mesh[12+len(oldmat):],changed[12+len(newmat):])
        _,names,bindings=material(newmat)
        self.assertEqual(names,['Private_Body_C.dds'])
        self.assertEqual(bindings,[{'color':'Private_Body_C.dds'}])
        self.assertEqual(Model(changed,self.new.layouts).summary(),Model(self.mesh,self.old.layouts).summary())

    def test_missing_texture_blocks_export_even_if_client_has_that_name(self):
        del self.files['Body_C.dds']
        pack1tool.write_archive(self.source/'old.pack',list(self.files.items()))
        self.old.packs=Packs1(self.source)
        _,r=prepare(self.old,self.new,'Weapon_Test.adr')
        self.assertFalse(r['ready'])
        with self.assertRaisesRegex(ValueError,'Missing Body_C.dds'):require_ready(r)

    def test_unknown_texture_hash_is_rejected(self):
        blob=bytearray(dmat_bytes(self.mesh));blob[-4:]=struct.pack('<I',0x12345678)
        with self.assertRaisesRegex(ValueError,'Unresolved texture hash'):material(bytes(blob),{'body_c.dds':'other.dds'})

    def test_mixed_pack_and_pack2_source_is_read_and_converted(self):
        pack2tool.write_archive(str(self.source/'extra.pack2'),[(pack2tool.name_hash('Extra.dds'),b'mips',True,1),
            (pack2tool.NAMELIST_HASH,pack2tool.build_namelist(['Extra.dds']),True,1)])
        self.old.packs=Packs1(self.source)
        self.assertEqual(set(self.old.packs.formats.values()),{'pack','pack2'})
        self.assertEqual(self.old.packs.read('Extra.dds'),b'mips')
        files,r=prepare(self.old,self.new,'Weapon_Test.adr');require_ready(r)
        out=Path(self.tmp.name)/'converted.pack2'
        pack2tool.write_archive(str(out),[(pack2tool.name_hash(k),v,True,1) for k,v in files.items()])
        info=pack2tool.read_archive(str(out));expected={pack2tool.name_hash(k):v for k,v in files.items()}
        with out.open('rb') as f:
            for row in info['entries']:self.assertEqual(pack2tool.read_asset(f,row),expected[row['hash']])

    def test_alias_overrides_the_material_of_only_its_own_mesh(self):
        model=SimpleNamespace(dmat=dmat_bytes(self.mesh))
        actor={'aliases':[{'modelType':'0','materialIndex':'0','semanticHash':str(-1295769314),'textureName':'Skin_C.dds'}]}
        self.assertEqual(mesh_textures(actor,model),[{'color':'Skin_C.dds'}])

    def test_uploaded_color_binds_dmat_and_alias_without_changing_geometry(self):
        files, report = prepare(self.old, self.new, 'Weapon_Test.adr')
        changed, bound = bind_color_texture(files, report, 'Uploaded.dds', 'skin-one')
        mesh = next(blob for blob in changed.values() if blob.startswith(b'DMOD'))
        self.assertEqual(material(dmat_bytes(mesh))[2], [{'color': 'Uploaded.dds'}])
        self.assertEqual(mesh[12+len(dmat_bytes(mesh)):], self.mesh[12+len(dmat_bytes(self.mesh)):])
        xml=b'<ActorRuntime><TextureAliases><Alias semanticHash="-1295769314" textureName="Old.dds"/><Alias semanticHash="789998085" textureName="Normal.dds"/></TextureAliases></ActorRuntime>'
        aliases=ET.fromstring(rewrite(xml, {}, 'Uploaded.dds')).findall('.//Alias')
        self.assertEqual([a.get('textureName') for a in aliases], ['Uploaded.dds','Normal.dds'])
        self.assertTrue(bound['colorTextureOverride']['boundToModels'])

    def test_two_custom_skins_of_same_model_have_independent_materials(self):
        files, report = prepare(self.old, self.new, 'Weapon_Test.adr')
        a, ar = bind_color_texture(files, report, 'Red.dds', 'skin-one')
        b, br = bind_color_texture(files, report, 'Blue.dds', 'skin-two')
        self.assertFalse(set(a) & set(b))
        self.assertNotEqual(ar['actor'], br['actor'])
        self.assertEqual(report['actor'], next(n for n in files if n.endswith('.adr')))


LIVE=Path(r'E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
JS=Path(r'E:/Program Files (x86)/Steam/steamapps/common/Just Survive/Resources/Assets')

@unittest.skipUnless(LIVE.is_dir() and JS.is_dir(),'Local asset fixtures unavailable')
class RealLegacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pack2editor as h
        h.STATE.add_path(str(LIVE));cls.hub=h
        cls.client=h.BRIDGE.studio();cls.old=h.BRIDGE.depot_studio('/studio3')

    def test_just_survive_m16_keeps_both_normal_maps_and_all_views(self):
        files,r=prepare(self.old,self.client,'Weapon_M16A4_3P.adr')
        self.assertTrue(r['ready'],r['errors'])
        self.assertEqual(len(r['actors']),3)
        conflicts={x['name'].lower() for x in r['files'] if x['clientMatch']=='different'}
        self.assertTrue({'m16a4_n.dds','m16a4_n_3p.dds'}<=conflicts)
        for row in r['files']:
            original=self.old.packs.read(row['name']);out=files[row['output']]
            if row['name'].lower().endswith('.dds'):self.assertEqual(original,out)
            if out.startswith(b'DMOD'):
                self.assertEqual(original[12+len(dmat_bytes(original)):],out[12+len(dmat_bytes(out)):])
                Model(out,self.client.layouts)

    def test_native_skin_build_binds_the_imported_actor_and_adds_no_effect(self):
        import skinmaker
        with tempfile.TemporaryDirectory() as folder:
            maker=skinmaker.SkinMaker(self.hub.STATE,folder)
            maker.source_studio=self.client;maker.depots={'studio3':self.old}
            maker.save_project({'skins':[{'id':'native-m16','name':'M16 original','base_item':'10',
                'actor':'Weapon_M16A4_3P.adr','actor_source':'studio3','native_import':True,
                'template_effect':None,'params':{},'region_colors':[]}]})
            result=maker.build(False)
            row=result['skins'][0]
            self.assertTrue(row['actor'].startswith('Hub_studio3_'))
            self.assertEqual(row['appearance']['method'],'original-model-materials')
            self.assertIsNone(row['material_effect_id'])
            self.assertFalse(row['in_game_validated'])
            self.assertEqual(row['item_class'],25036)
            files=Path(result['build_dir'])/'files'
            self.assertFalse((files/'ActorModelMaterialDefinitions.xml').exists())
            lines=(files/'ClientItemDefinitions.txt').read_text().splitlines()
            columns=[c.lstrip('#*') for c in lines[0].split('^')]
            item=next(dict(zip(columns,line.split('^'))) for line in lines[1:] if line.split('^')[0]==str(row['item_id']))
            self.assertEqual(item['MODEL_NAME'],row['actor'])
            self.assertEqual(item['ITEM_CLASS'],'25036')
            self.assertIsInstance(row['model_id'],int)
            self.assertIn(f"{row['model_id']}^{row['actor']}^",(files/'Models.txt').read_text())
            self.assertFalse(any('paintmask' in f.name.lower() for f in files.iterdir()))

    def test_asset_only_native_project_can_be_built_twice(self):
        import skinmaker
        with tempfile.TemporaryDirectory() as folder:
            maker=skinmaker.SkinMaker(self.hub.STATE,folder)
            maker.source_studio=self.client;maker.depots={'studio3':self.old}
            maker.save_project({'skins':[{'id':'model-only','name':'Model only','base_item':None,'asset_only':True,
                'actor':'Weapon_M16A4_3P.adr','actor_source':'studio3','native_import':True,
                'template_effect':None,'params':{}}]})
            first=maker.build(False);result=maker.build(False)
            self.assertEqual(first['skins'][0]['model_id'],result['skins'][0]['model_id'])
            self.assertIsNone(result['skins'][0]['item_id'])
            self.assertFalse((Path(result['build_dir'])/'files'/'ClientItemDefinitions.txt').exists())

    def test_named_just_survive_skin_preserves_appearance_groups_and_texture_references(self):
        row=next(r for r in self.old.catalog if r.get('kind')=='skin' and r.get('itemId')=='2592')
        files,r=prepare(self.old,self.client,row['id'])
        self.assertTrue(r['ready'],r['errors'])
        self.assertTrue(r['appearances'])
        for appearance in r['appearances']:
            self.assertEqual(appearance['sourceItemId'],'2592')
            self.assertTrue(appearance['actor'].startswith('Hub_studio3_'))
            for parameter in appearance['parameters'].values():
                if parameter.get('TEXTURE_DEFAULT'):
                    self.assertIn(parameter['TEXTURE_DEFAULT'],files)

    def test_all_native_weapon_families_are_selectable_as_base_items(self):
        weapons={w['item_id']:w for w in self.hub.SKINS.weapons()}
        families=self.hub.SKINS.weapon_catalog().families
        self.assertEqual(len(families),14)
        for family in families:
            self.assertFalse(weapons[family['id']]['is_skin'],family['label'])
            self.assertIsNotNone(self.hub.SKINS.guess_actor(family['id']))

    def test_named_skin_with_a_missing_decal_records_shared_texture_source(self):
        row=next(r for r in self.old.catalog if r.get('kind')=='skin' and r.get('itemId')=='2593')
        _,r=prepare(self.old,self.client,row['id'])
        self.assertTrue(r['ready'],r['errors'])
        self.assertIn('Stripes_03_DT.dds',[x['name'] for x in r['sharedTextures']])
        self.assertFalse(self.old.packs.find('Stripes_03_DT.dds'))
        require_ready(r)

    def test_customising_an_import_retains_the_original_skin_groups(self):
        import skinmaker
        row=next(r for r in self.old.catalog if r.get('kind')=='skin' and r.get('itemId')=='2592')
        with tempfile.TemporaryDirectory() as folder:
            maker=skinmaker.SkinMaker(self.hub.STATE,folder)
            maker.source_studio=self.client;maker.depots={'studio3':self.old}
            maker.save_project({'skins':[{'id':'custom-original','name':'Custom original','base_item':'10',
                'actor':row['name'],'actor_source':'studio3','source_catalogue_id':row['id'],
                'native_import':False,'template_effect':'Skin_Showdown2017_AR15_GoldGlint','params':{}}]})
            built=maker.build(False)['skins'][0]
            self.assertTrue(built['appearance']['groups'])
            self.assertTrue(built['actor'].startswith('Hub_studio3_'))
            self.assertIsNotNone(built['material_effect_id'])

    def test_uploaded_texture_build_keeps_two_edits_independent_in_every_view(self):
        import base64
        import skinmaker
        row=next(r for r in self.old.catalog if r.get('kind')=='skin' and r.get('itemId')=='2592')
        with tempfile.TemporaryDirectory() as folder:
            maker=skinmaker.SkinMaker(self.hub.STATE,folder)
            maker.source_studio=self.client;maker.depots={'studio3':self.old}
            skins=[]
            for color, rgba in [('Red',bytes([255,0,0,255])*16),('Blue',bytes([0,0,255,255])*16)]:
                texture=color+'.dds'
                skins.append({'id':color,'name':color,'base_item':'10','actor':row['name'],
                              'actor_source':'studio3','source_catalogue_id':row['id'],
                              'native_import':False,'template_effect':None,'params':{},
                              'base_color':texture,'texture_override':True,
                              'custom_textures':[{'name':texture,'w':4,'h':4,'rgba':base64.b64encode(rgba).decode()}]})
            maker.save_project({'skins':skins})
            result=maker.build(False);files=Path(result['build_dir'])/'files'
            a,b=result['skins'];self.assertNotEqual(a['actor'],b['actor'])
            for built in result['skins']:
                expected=built['name']+'.dds'
                self.assertEqual(built['appearance']['method'],'custom-color-texture')
                self.assertFalse(built['appearance']['requires_actor_binding'])
                self.assertFalse(built['native_import']['appearances'])
                self.assertTrue(built['native_import']['sourceAppearances'])
                self.assertTrue((files/expected).is_file())
                for record in built['native_import']['files']:
                    if record['output'].lower().endswith('.dme'):
                        original=self.old.packs.read(record['name']);changed=(files/record['output']).read_bytes()
                        bindings=material(dmat_bytes(changed))[2]
                        self.assertTrue(any(m.get('color')==expected for m in bindings))
                        self.assertEqual(original[12+len(dmat_bytes(original)):], changed[12+len(dmat_bytes(changed)):])

    def test_upload_on_current_client_uses_private_actor_and_current_item(self):
        import base64
        import skinmaker
        with tempfile.TemporaryDirectory() as folder:
            maker=skinmaker.SkinMaker(self.hub.STATE,folder);maker.source_studio=self.client
            maker.save_project({'skins':[{'id':'current-blue','name':'Current blue','base_item':'10',
                'actor':None,'native_import':False,'template_effect':None,'params':{},
                'base_color':'CurrentBlue.dds','texture_override':True,
                'custom_textures':[{'name':'CurrentBlue.dds','w':4,'h':4,
                                   'rgba':base64.b64encode(bytes([0,32,255,255])*16).decode()}]}]})
            result=maker.build(False);built=result['skins'][0]
            self.assertTrue(built['actor'].startswith('Skin_'))
            self.assertEqual(built['native_import']['source'],'client')
            self.assertFalse(built['appearance']['requires_actor_binding'])
            self.assertEqual(built['base_item_id'],10)
            output=Path(result['build_dir'])/'files'
            self.assertTrue((output/built['actor']).is_file())
            self.assertTrue((output/'CurrentBlue.dds').is_file())


if __name__=='__main__':unittest.main()
