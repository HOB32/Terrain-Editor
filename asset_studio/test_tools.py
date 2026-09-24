import json
import math
from pathlib import Path
import struct
import unittest

from .packs import name_hash
from .dme import Layouts, Model, material_hash, obj_export, parse_obj, build_static, glb_export
from .textures import decode_dds, png
from .studio import safe_asset_name


LAYOUTS = b'''<Object><Object Class="InputLayout" Name="BumpRigid"><Array>
<Object Class="LayoutEntry" Stream="0" Type="Float3" Usage="Position"/>
<Object Class="LayoutEntry" Stream="1" Type="ubyte4n" Usage="Tangent"/>
<Object Class="LayoutEntry" Stream="1" Type="ubyte4n" Usage="Binormal"/>
<Object Class="LayoutEntry" Stream="1" Type="Float16_2" Usage="Texcoord"/>
</Array></Object><Object Class="MaterialDefinition" Name="BumpRigid"><Array>
<Object Class="DrawStyle" InputLayout="BumpRigid"/></Array></Object></Object>'''


def triangle_fixture():
    # Hand-authored known DME, independent of the model builder.
    material = struct.pack('<4I', 123, 8, 1812334699, 0)
    dmat = b'DMAT' + struct.pack('<III', 1, 0, 1) + material
    data = b'DMOD' + struct.pack('<II', 4, len(dmat)) + dmat
    data += struct.pack('<6fI', 0, 0, 0, 1, 1, 0, 1)
    data += struct.pack('<8I', 0, 1, 0, 0xffffffff, 2, 2, 3, 3)
    data += struct.pack('<I9f', 12, 0, 0, 0, 1, 0, 0, 0, 1, 0)
    data += struct.pack('<I', 12)
    for uv in ((0, 0), (1, 0), (0, 1)):
        data += bytes([255, 128, 128, 0, 128, 255, 128, 255]) + struct.pack('<2e', *uv)
    data += struct.pack('<3H', 2, 1, 0)
    data += struct.pack('<13I', 1, 0xffffffff, 0, 0, 0, 0, 0, 3, 0, 3, 0, 0, 0)
    return data


def dds_fixture(fourcc, payload, width=4, height=4):
    header = bytearray(128)
    header[:4] = b'DDS '
    struct.pack_into('<I', header, 4, 124)
    struct.pack_into('<2I', header, 12, height, width)
    struct.pack_into('<I', header, 76, 32)
    header[84:88] = fourcc
    return bytes(header) + payload


class Formats(unittest.TestCase):
    def setUp(self):
        self.layouts = Layouts(LAYOUTS)

    def test_hashes_match_known_installed_keys(self):
        self.assertEqual(name_hash('StringHashToValue.txt'), 0xc01788b0d19876a7)
        self.assertEqual(name_hash('Models.txt'), 0x3560c51bdb0b6d09)
        self.assertEqual(material_hash('BumpRigid'), 1812334699)
        self.assertEqual(material_hash('Character'), 2201291178)

    def test_decode_known_mesh_winding_and_uv(self):
        model = Model(triangle_fixture(), self.layouts)
        self.assertEqual(model.meshes[0].indices, [0, 1, 2])
        self.assertEqual(model.meshes[0].uvs[2], (0, 1))
        self.assertEqual(model.meshes[0].normals[0], (0, 0, 1))

    def test_new_geometry_replaces_template_and_retains_material(self):
        template = Model(triangle_fixture(), self.layouts)
        mesh = parse_obj('v 0 0 0\nv 2 0 0\nv 2 3 0\nv 0 3 0\nf 1 2 3\nf 1 3 4\n')
        result = Model(build_static(template, mesh), self.layouts)
        self.assertEqual(result.meshes[0].positions, mesh.positions)
        self.assertEqual(result.meshes[0].indices, [0, 1, 2, 0, 2, 3])
        self.assertEqual(result.bounds, (0, 0, 0, 2, 3, 0))
        self.assertEqual(result.dmat, template.dmat)
        self.assertEqual(result.draws[0][6:], (4, 0, 6))

    def test_obj_roundtrip_keeps_faces_positions_and_uvs(self):
        model = Model(triangle_fixture(), self.layouts)
        mesh = parse_obj(obj_export(model))
        self.assertEqual(mesh.indices, model.meshes[0].indices)
        self.assertEqual(mesh.positions, model.meshes[0].positions)
        self.assertEqual(mesh.uvs, model.meshes[0].uvs)

    def test_obj_seams_split_vertices_and_negative_indices_resolve(self):
        mesh = parse_obj('v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 1\nf -3/1 -2/1 -1/1\nf 1/2 2/1 3/1\n')
        self.assertEqual(len(mesh.positions), 4)
        self.assertEqual(mesh.indices, [0, 1, 2, 3, 1, 2])

    def test_invalid_obj_inputs_fail_before_build(self):
        base = 'v 0 0 0\nv 1 0 0\nv 0 1 0\n'
        for source in (base+'f 0 2 3', base+'f 1 2 100', base+'f 1 2 3 1',
                       'v nan 0 0\nf 1 1 1', base+'usemtl a\nf 1 2 3\nusemtl b\nf 1 2 3'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse_obj(source)

    def test_truncations_and_unknown_layouts_fail(self):
        fixture = triangle_fixture()
        for end in (0, 4, 10, 50, len(fixture)-8):
            with self.subTest(end=end), self.assertRaises(ValueError):
                Model(fixture[:end], self.layouts)
        with self.assertRaisesRegex(ValueError, 'verified vertex layout'):
            Model(fixture, Layouts(b'<Object/>'))

    def test_glb_has_aligned_bounded_views_and_real_positions(self):
        model = Model(triangle_fixture(), self.layouts)
        data = glb_export(model, [png(1, 1, b'\xff\x00\x00\xff')])
        self.assertEqual(struct.unpack_from('<4sII', data), (b'glTF', 2, len(data)))
        length, kind = struct.unpack_from('<I4s', data, 12)
        self.assertEqual(kind, b'JSON')
        doc = json.loads(data[20:20+length])
        binary = data[28+length:]
        for view in doc['bufferViews']:
            self.assertEqual(view['byteOffset'] % 4, 0)
            self.assertLessEqual(view['byteOffset']+view['byteLength'], len(binary))
        accessor = doc['accessors'][doc['meshes'][0]['primitives'][0]['attributes']['POSITION']]
        at = doc['bufferViews'][accessor['bufferView']]['byteOffset']
        self.assertEqual(struct.unpack_from('<9f', binary, at), (0, 0, 0, 1, 0, 0, 0, 1, 0))

    def test_dds_bc1_known_colours_and_transparency(self):
        width, height, rgba = decode_dds(dds_fixture(b'DXT1', struct.pack('<HHI', 0xf800, 0x001f, 0)))
        self.assertEqual((width, height), (4, 4))
        self.assertEqual(rgba, b'\xff\0\0\xff'*16)
        _, _, rgba = decode_dds(dds_fixture(b'DXT1', struct.pack('<HHI', 0, 0xffff, 0xffffffff)))
        self.assertEqual(rgba, b'\0'*64)

    def test_dds_bc2_bc3_alpha_and_odd_dimensions(self):
        block = struct.pack('<HHI', 0xf800, 0, 0)
        _, _, rgba = decode_dds(dds_fixture(b'DXT3', b'\x88'*8+block, 3, 2))
        self.assertEqual(rgba, b'\xff\0\0\x88'*6)
        _, _, rgba = decode_dds(dds_fixture(b'DXT5', bytes([123, 0])+b'\0'*6+block))
        self.assertEqual(rgba, b'\xff\0\0\x7b'*16)
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            decode_dds(dds_fixture(b'DXT5', b'\0'))

    def test_unsafe_export_names_rejected(self):
        self.assertEqual(safe_asset_name(r'..\GraphicsData\Resources\grey.dds'), 'grey.dds')
        for name in ('..', 'bad:stream.dds', 'trailing.','nul.dds'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_asset_name(name)


if __name__ == '__main__':
    unittest.main()
