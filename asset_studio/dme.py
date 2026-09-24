"""DME v4 inspection, portable geometry export and experimental static-prop builds.

Input layouts are resolved from this installation's materials_3.xml. Opaque
material bytes are retained when building; unsupported layouts are rejected.
"""
from dataclasses import dataclass
import json
import math
import struct
import xml.etree.ElementTree as ET

FORMATS = {'float1': 'f', 'float2': '2f', 'float3': '3f', 'float4': '4f',
           'float16_2': '2e', 'float16_4': '4e', 'short2': '2h', 'short4': '4h',
           'ubyte4n': '4B', 'd3dcolor': '4B'}


def signed(value):
    value &= 0xffffffff
    return value - 0x100000000 if value & 0x80000000 else value


def material_hash(name):
    value = 0
    for byte in name.encode('utf-8'):
        value = signed((value + (byte if byte < 128 else byte - 256)) * 1025)
        value ^= value >> 6
    value = signed(value * 9)
    value ^= value >> 11
    return value * 32769 & 0xffffffff


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, size):
        if size < 0 or self.at + size > len(self.data):
            raise ValueError('Truncated model data')
        result = self.data[self.at:self.at + size]
        self.at += size
        return result

    def unpack(self, fmt):
        return struct.unpack('<' + fmt, self.take(struct.calcsize('<' + fmt)))

    def count(self, maximum=1_000_000):
        value, = self.unpack('I')
        if value > maximum:
            raise ValueError('Model count exceeds supported limits')
        return value


class Layouts:
    def __init__(self, data):
        root = ET.fromstring(data)
        self.layouts, self.materials = {}, {}
        for obj in root.iter('Object'):
            if obj.get('Class') == 'InputLayout':
                offsets, fields = {}, []
                valid = True
                for entry in obj.iter('Object'):
                    if entry.get('Class') != 'LayoutEntry':
                        continue
                    stream = int(entry.get('Stream'))
                    kind = entry.get('Type').lower()
                    if kind not in FORMATS:
                        valid = False
                        break
                    offset = offsets.get(stream, 0)
                    fields.append((stream, offset, kind, entry.get('Usage').lower(), int(entry.get('UsageIndex', '0'))))
                    offsets[stream] = offset + struct.calcsize('<' + FORMATS[kind])
                if valid:
                    self.layouts[obj.get('Name')] = (offsets, fields)
            elif obj.get('Class') == 'MaterialDefinition':
                names = list(dict.fromkeys(x.get('InputLayout') for x in obj.iter('Object')
                                           if x.get('Class') == 'DrawStyle' and x.get('InputLayout')))
                self.materials[material_hash(obj.get('Name'))] = names

    def resolve(self, definition, strides):
        # A material can use different layouts for normal/shadow draw styles.
        for name in self.materials.get(definition, []):
            if name not in self.layouts:
                continue
            sizes, fields = self.layouts[name]
            # Instancing streams (usually stream 2) are supplied at runtime.
            if all(sizes.get(i) == stride for i, stride in enumerate(strides)) and all(
                    i < len(strides) or i >= 2 for i in sizes):
                return name, [field for field in fields if field[0] < len(strides)]
        raise ValueError(f'No verified vertex layout for material {definition:08x}, strides {strides}')


def vec_sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def unit(value):
    length = math.sqrt(sum(v*v for v in value))
    return tuple(v/length for v in value) if length > 1e-20 else (0., 1., 0.)


def normals(positions, indices):
    accum = [[0., 0., 0.] for _ in positions]
    for i in range(0, len(indices), 3):
        a, b, c = indices[i:i+3]
        n = cross(vec_sub(positions[b], positions[a]), vec_sub(positions[c], positions[a]))
        for vertex in (a, b, c):
            for axis in range(3):
                accum[vertex][axis] += n[axis]
    return [unit(n) for n in accum]


@dataclass
class Mesh:
    positions: list
    uvs: list
    indices: list
    normals: list
    layout: str
    bone_count: int
    strides: list
    uvs1: list = None          # the decal texcoord set, when the layout carries one


class Model:
    def __init__(self, data, layouts):
        reader = Reader(data)
        if reader.take(4) != b'DMOD' or reader.count() != 4:
            raise ValueError('Only DMOD version 4 is supported')
        size = reader.count(16*1024*1024)
        self.dmat = reader.take(size)
        mat = Reader(self.dmat)
        if mat.take(4) != b'DMAT' or mat.count() != 1:
            raise ValueError('Only DMAT version 1 is supported')
        self.textures = [s.decode('utf-8') for s in mat.take(mat.count()).split(b'\0') if s]
        self.materials = []
        # Which parameters each material declares, by name hash. A shader group
        # can only reach a material through parameters it has: a car interior
        # built on a no-tint material cannot take a skin, whatever its mesh order.
        self.material_parameters = []
        for _ in range(mat.count(1024)):
            start = mat.at
            name, length, definition, count = mat.unpack('4I')
            if count > 4096:
                raise ValueError('Too many material parameters')
            declared = set()
            for _ in range(count):
                param, kind, datatype, length_param = mat.unpack('4I')
                mat.take(length_param)
                declared.add(param)
            if mat.at - start != length + 8:
                raise ValueError('Inconsistent material length')
            self.materials.append(definition)
            self.material_parameters.append(frozenset(declared))
        if mat.at != len(self.dmat):
            raise ValueError('Unexpected material trailer')
        self.bounds = reader.unpack('6f')
        self.meshes = []
        for mesh_index in range(reader.count(256)):
            draw_offset, draw_count, bone_count, marker = reader.unpack('4I')
            stream_count, index_size, index_count, vertex_count = reader.unpack('4I')
            if marker != 0xffffffff or not 1 <= stream_count <= 8 or vertex_count > 500_000 or index_count > 3_000_000:
                raise ValueError('Unsupported or oversized mesh')
            if index_size not in (2, 4, 0x80000004) or index_count % 3:
                raise ValueError('Unsupported triangle index format')
            index_size &= 0xff
            strides, streams = [], []
            for _ in range(stream_count):
                stride = reader.count(1024)
                strides.append(stride)
                streams.append(reader.take(stride * vertex_count))
            indices = [x[0] for x in struct.iter_unpack('<H' if index_size == 2 else '<I', reader.take(index_size * index_count))]
            if any(index >= vertex_count for index in indices):
                raise ValueError('Triangle references a missing vertex')
            # Forgelight faces are clockwise; OBJ/glTF use counter-clockwise.
            indices = [v for i in range(0, len(indices), 3) for v in reversed(indices[i:i+3])]
            if mesh_index >= len(self.materials):
                raise ValueError('Mesh material is missing')
            layout, fields = layouts.resolve(self.materials[mesh_index], strides)
            def field_values(usage, components, index=0):
                found = next((x for x in fields if x[3:] == (usage, index)), None)
                if found is None:
                    return None
                stream, offset, kind, _, _ = found
                fmt = '<' + FORMATS[kind]
                values = [struct.unpack_from(fmt, streams[stream], offset + i * strides[stream])[:components] for i in range(vertex_count)]
                if any(not math.isfinite(v) for row in values for v in row):
                    raise ValueError('Non-finite vertex attribute')
                return values
            positions = field_values('position', 3)
            if positions is None or any(len(p) != 3 for p in positions):
                raise ValueError('Missing position attribute')
            uvs = field_values('texcoord', 2) or [(0., 0.)] * vertex_count
            # The second texcoord set is the decal layout. Every weapon checked has
            # one - AR-15, M16A4, AK-47, riot shotgun all carry texcoord index 1 -
            # and the shipped cosmetics that place stars, stripes or emblems set
            # DecalMainUV false, meaning "use that set, not the main one". Reading
            # only index 0 was why those skins could not be reproduced at all.
            uvs1 = field_values('texcoord', 2, 1)
            self.meshes.append(Mesh(positions, uvs, indices, normals(positions, indices), layout,
                                    bone_count, strides, uvs1))
            # Which bone each vertex follows (first of up to four). Vehicles use it
            # to tell the wheels from the body, so the wheels can turn and steer.
            try:
                blend = field_values('blendindices', 4)
            except (ValueError, struct.error):
                blend = None
            self.meshes[-1].blend = [int(b[0]) for b in blend] if blend else None
            try:
                self.meshes[-1].colors = field_values('color', 4)
            except (ValueError, struct.error):
                self.meshes[-1].colors = None
        self.draws = [reader.unpack('9I') for _ in range(reader.count(4096))]
        self.bone_map = reader.take(reader.count(4096) * 4)
        self.bone_count = reader.count(4096)
        # 76 bytes a bone: a 4x3 inverse-bind matrix, a bounding box (min, max)
        # and the bone's name hash. Kept for vehicles, whose wheel bones give
        # where the wheels are and how big.
        self.bone_data = reader.take(self.bone_count * 76)
        self.trailer = reader.take(len(data) - reader.at)
        if self.trailer not in (b'', b'\0\0\0\0'):
            raise ValueError('Unknown DME trailer')

    @property
    def skinned(self):
        return bool(self.bone_count or any(mesh.bone_count for mesh in self.meshes))

    def summary(self):
        return {'vertices': sum(len(m.positions) for m in self.meshes),
                'triangles': sum(len(m.indices)//3 for m in self.meshes),
                'meshes': len(self.meshes), 'bones': self.bone_count, 'skinned': self.skinned,
                'layouts': [m.layout for m in self.meshes], 'bounds': self.bounds}


def obj_export(model):
    lines = ['# Z1BR Asset Studio: bind-pose geometry, metres, Y up. No animation or rig.',
             '# Blender import: Forward -Z, Up Y. Preserve UVs.']
    offset = 1
    for i, mesh in enumerate(model.meshes):
        lines.append(f'o mesh_{i}')
        lines += ['v ' + ' '.join(format(v, '.9g') for v in row) for row in mesh.positions]
        lines += ['vt ' + ' '.join(format(v, '.9g') for v in (row[0], 1-row[1])) for row in mesh.uvs]
        lines += ['vn ' + ' '.join(format(v, '.9g') for v in row) for row in mesh.normals]
        for j in range(0, len(mesh.indices), 3):
            lines.append('f ' + ' '.join(f'{n+offset}/{n+offset}/{n+offset}' for n in mesh.indices[j:j+3]))
        offset += len(mesh.positions)
    return '\n'.join(lines) + '\n'


def parse_obj(text):
    """Read triangulated, one-material OBJ without opening external MTL files."""
    if len(text) > 8*1024*1024:
        raise ValueError('OBJ exceeds 8 MiB')
    positions, uvs, ns, output, faces, references = [], [], [], [], [], {}
    used_materials = set()
    for number, line in enumerate(text.splitlines(), 1):
        words = line.split('#', 1)[0].split()
        if not words:
            continue
        kind, parts = words[0], words[1:]
        if kind in ('v', 'vt', 'vn'):
            count = 2 if kind == 'vt' else 3
            if len(parts) < count:
                raise ValueError(f'Incomplete vertex at line {number}')
            values = tuple(float(v) for v in parts[:count])
            if any(not math.isfinite(v) or abs(v) > 1_000_000 for v in values):
                raise ValueError(f'Invalid vertex at line {number}')
            {'v': positions, 'vt': uvs, 'vn': ns}[kind].append(values)
        elif kind == 'usemtl':
            used_materials.add(' '.join(parts))
        elif kind == 'f':
            if len(parts) != 3:
                raise ValueError(f'Triangulate the OBJ in Blender before exporting (line {number})')
            for ref in parts:
                values = ref.split('/')
                if len(values) > 3:
                    raise ValueError(f'Invalid face at line {number}')
                resolved = []
                for i, source in enumerate((positions, uvs, ns)):
                    item = values[i] if i < len(values) else ''
                    index = int(item) if item else None
                    if index == 0:
                        raise ValueError('OBJ indices start at 1')
                    index = (index-1 if index > 0 else len(source)+index) if index is not None else None
                    if index is not None and not 0 <= index < len(source):
                        raise ValueError(f'Invalid OBJ reference at line {number}')
                    resolved.append(index)
                if resolved[0] is None:
                    raise ValueError('Missing OBJ position')
                key = tuple(resolved)
                if key not in references:
                    references[key] = len(output)
                    output.append((positions[key[0]], uvs[key[1]] if key[1] is not None else (0., 0.),
                                   unit(ns[key[2]]) if key[2] is not None else None))
                faces.append(references[key])
    if len(used_materials) > 1:
        raise ValueError('The static builder supports one material per prop')
    if not faces or len(output) > 65535 or len(faces) > 600000:
        raise ValueError('Use a nonempty mesh with at most 65,535 split vertices and 200,000 triangles')
    pos = [row[0] for row in output]
    computed = normals(pos, faces)
    return Mesh(pos, [(row[1][0], 1-row[1][1]) for row in output], faces,
                [row[2] or computed[i] for i, row in enumerate(output)], 'BumpRigid', 0, [12, 12])


def build_static(template, mesh):
    """Rebuild static BumpRigid geometry, preserving the installed material block."""
    if template.skinned or len(template.meshes) != 1 or template.meshes[0].layout != 'BumpRigid' or template.meshes[0].strides != [12, 12]:
        raise ValueError('Building requires a static, one-mesh BumpRigid template with strides 12/12')
    if len(mesh.positions) > 65535:
        raise ValueError('Too many split vertices for a 16-bit model')
    tangents, bitangents = [[0., 0., 0.] for _ in mesh.positions], [[0., 0., 0.] for _ in mesh.positions]
    for i in range(0, len(mesh.indices), 3):
        a, b, c = mesh.indices[i:i+3]
        edge1, edge2 = vec_sub(mesh.positions[b], mesh.positions[a]), vec_sub(mesh.positions[c], mesh.positions[a])
        uv1, uv2 = vec_sub(mesh.uvs[b], mesh.uvs[a]), vec_sub(mesh.uvs[c], mesh.uvs[a])
        determinant = uv1[0]*uv2[1]-uv1[1]*uv2[0]
        if abs(determinant) < 1e-12:
            continue
        for index in (a, b, c):
            for axis in range(3):
                tangents[index][axis] += (edge1[axis]*uv2[1]-edge2[axis]*uv1[1])/determinant
                bitangents[index][axis] += (edge2[axis]*uv1[0]-edge1[axis]*uv2[0])/determinant
    stream0 = b''.join(struct.pack('<3f', *p) for p in mesh.positions)
    stream1 = bytearray()
    for i, normal in enumerate(mesh.normals):
        dot = sum(a*b for a, b in zip(normal, tangents[i]))
        tangent = tuple(tangents[i][a]-normal[a]*dot for a in range(3))
        if sum(v*v for v in tangent) < 1e-12:
            tangent = cross((0., 1., 0.) if abs(normal[1]) < .9 else (1., 0., 0.), normal)
        tangent = unit(tangent)
        bitangent = unit(cross(normal, tangent))
        sign = -1 if sum(a*b for a, b in zip(bitangent, bitangents[i])) < 0 else 1
        bitangent = tuple(sign*v for v in bitangent)
        encode = lambda v: max(0, min(255, round((v+1)*127.5)))
        # Native ubyte4n basis vectors map [0,255] to [-1,1].
        stream1 += bytes([*(encode(v) for v in tangent), 0 if sign > 0 else 255,
                          *(encode(v) for v in bitangent), 255])
        try:
            stream1 += struct.pack('<2e', *mesh.uvs[i])
        except (OverflowError, struct.error) as error:
            raise ValueError('UV values exceed the half-float range') from error
    bounds = [fn(p[a] for p in mesh.positions) for fn in (min, max) for a in range(3)]
    count, indices = len(mesh.positions), len(mesh.indices)
    native_indices = [n for i in range(0, indices, 3) for n in reversed(mesh.indices[i:i+3])]
    data = b'DMOD' + struct.pack('<II', 4, len(template.dmat)) + template.dmat
    data += struct.pack('<6fI', *bounds, 1)
    data += struct.pack('<8I', 0, 1, 0, 0xffffffff, 2, 2, indices, count)
    data += struct.pack('<I', 12) + stream0 + struct.pack('<I', 12) + stream1
    data += struct.pack('<'+'H'*indices, *native_indices)
    data += struct.pack('<10I', 1, 0xffffffff, 0, 0, 0, 0, 0, count, 0, indices)
    data += struct.pack('<II', 0, 0) + template.trailer
    return data


def glb_export(model, texture_pngs):
    """Portable GLB: bind-pose meshes with approximate base-colour materials."""
    document = {'asset': {'version': '2.0', 'generator': 'Z1BR Asset Studio'},
                'scene': 0, 'scenes': [{'nodes': []}], 'nodes': [], 'meshes': [],
                'buffers': [{}], 'bufferViews': [], 'accessors': [], 'materials': [],
                'images': [], 'textures': [], 'samplers': [{'magFilter': 9729, 'minFilter': 9729, 'wrapS': 10497, 'wrapT': 10497}]}
    binary = bytearray()
    def view(data):
        binary.extend(b'\0' * (-len(binary) % 4))
        result = len(document['bufferViews'])
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(binary), 'byteLength': len(data)})
        binary.extend(data)
        return result
    def attribute(values, width, component=5126, bounds=False):
        data = b''.join(struct.pack('<' + ('f' if component == 5126 else 'I')*width, *row) for row in values)
        result = len(document['accessors'])
        accessor = {'bufferView': view(data), 'componentType': component, 'count': len(values),
                    'type': {1:'SCALAR', 2:'VEC2', 3:'VEC3'}[width]}
        if bounds:
            accessor.update(min=[min(row[a] for row in values) for a in range(width)],
                            max=[max(row[a] for row in values) for a in range(width)])
        document['accessors'].append(accessor)
        return result
    for i, mesh in enumerate(model.meshes):
        pbr = {'baseColorFactor': [1, 1, 1, 1], 'metallicFactor': 0, 'roughnessFactor': .85}
        png = texture_pngs[i] if i < len(texture_pngs) else None
        if png:
            texture = len(document['textures'])
            document['images'].append({'bufferView': view(png), 'mimeType': 'image/png'})
            document['textures'].append({'source': texture, 'sampler': 0})
            pbr['baseColorTexture'] = {'index': texture}
        document['materials'].append({'name': f'material_{i}', 'pbrMetallicRoughness': pbr, 'doubleSided': True})
        primitive = {'attributes': {'POSITION': attribute(mesh.positions, 3, bounds=True),
                                    'NORMAL': attribute(mesh.normals, 3), 'TEXCOORD_0': attribute(mesh.uvs, 2)},
                     'indices': attribute([(v,) for v in mesh.indices], 1, 5125), 'material': i}
        document['meshes'].append({'name': f'mesh_{i}', 'primitives': [primitive]})
        document['nodes'].append({'mesh': i, 'name': f'mesh_{i}'})
        document['scenes'][0]['nodes'].append(i)
    for key in ('images', 'textures', 'samplers'):
        if key != 'samplers' and not document[key]:
            document.pop(key)
    document['buffers'][0]['byteLength'] = len(binary)
    encoded = json.dumps(document, separators=(',', ':')).encode()
    encoded += b' ' * (-len(encoded) % 4)
    binary.extend(b'\0' * (-len(binary) % 4))
    return struct.pack('<4sII', b'glTF', 2, 28+len(encoded)+len(binary)) + struct.pack('<I4s', len(encoded), b'JSON') + encoded + struct.pack('<I4s', len(binary), b'BIN\0') + binary
