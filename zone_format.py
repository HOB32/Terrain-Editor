"""The whole .zone file, read and written back byte for byte (KotK v5 and Steam v7).

A zone is a 76-byte header followed by seven sections, each located by the header's offset table:

    header   'ZONE' | u32 version | u32 unknown (7) | u32 offsets[7] | grid (9 x u32/f32/i32)
    ecos     ground types: texture maps, specular, physics material, flora layers + tints
    floras   grass/bush sprites: texture, model, five floats
    invisible_walls   always empty in H1Z1 (u32 count 0)
    objects  placed actors: name, render distance, instances (pos/rot/scale float4, id, tail)
    lights   empty in every shipped H1Z1 zone we have (Z2, PracticeZone, both clients)
    unknowns always empty (u32 count 0)
    decals   blood, scorch and bullet-hole decals: pos, rotation, id, name, surface normal

Layouts come from three sources that agree: our own objects parser (zone_build, 614 296
instances of the KotK Z2), h1emu-map-data-extraction's zone_schema.rs (ecos, floras, decals,
lights) and the byte counts of the files themselves - every section below parses to exactly
its offset. Version 7 (Steam 1.0.326) adds one u32 after each actor's render distance, after
each instance id and after each decal id; nothing else differs from v5.

Lights: no shipped zone has any, so their layout is h1emu's v3 light (which is exactly the 75
bytes h1emu reads opaquely for v4/v5 when the trailing string is empty). Treat writing lights as
unverified until the client is seen drawing one.

    py -3 zone_format.py info  Z2.zone
    py -3 zone_format.py export Z2.zone Z2.json [--no-instances]
    py -3 zone_format.py import Z2.json Z2.zone
    py -3 zone_format.py verify Z2.zone          # read + write, must be identical
"""
from __future__ import annotations

import json
import struct
import sys

SECTIONS = ('ecos', 'floras', 'invisible_walls', 'objects', 'lights', 'unknowns', 'decals')
GRID = ('quads_per_tile', 'tile_size', 'tile_height', 'verts_per_tile', 'tiles_per_chunk',
        'start_x', 'start_y', 'chunks_x', 'chunks_y')
GRID_FMT = '<IffIIiiII'
HEADER_SIZE = 76
# instance tuple order (compact: 614 296 of them in Z2)
INSTANCE = ('pos', 'rot', 'scale', 'id', 'v7', 'flag', 'weight', 'a', 'b', 'c', 'd', 'tail', 'end')


class ZoneFormatError(ValueError):
    pass


class _R:
    __slots__ = ('b', 'o')

    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def u8(self):
        self.o += 1
        return self.b[self.o - 1]

    def u32(self):
        v, = struct.unpack_from('<I', self.b, self.o)
        self.o += 4
        return v

    def f32(self):
        v, = struct.unpack_from('<f', self.b, self.o)
        self.o += 4
        return v

    def fs(self, n):
        v = struct.unpack_from(f'<{n}f', self.b, self.o)
        self.o += 4 * n
        return list(v)

    def s(self):
        e = self.b.index(b'\0', self.o)
        v = self.b[self.o:e].decode('latin-1')
        self.o = e + 1
        return v


def _s(text):
    return text.encode('latin-1') + b'\0'


# ------------------------------------------------------------------ read
def read(data, instances=True, sections=SECTIONS):
    """bytes -> dict. instances=False skips the (large) instance lists but keeps the counts;
    sections limits which sections are read (each is located by the offset table, so reading
    only the decals of Z2 is instant)."""
    if data[:4] != b'ZONE':
        raise ZoneFormatError('not a ZONE file')
    version, unknown = struct.unpack_from('<2I', data, 4)
    if version < 4:
        raise ZoneFormatError(f'ZONE v{version}: only the H1Z1 v4+ layout is handled (PlanetSide 2 v1/v2: use Mandible)')
    offsets = struct.unpack_from('<7I', data, 12)
    if list(offsets) != sorted(offsets) or offsets[0] != HEADER_SIZE:
        raise ZoneFormatError(f'unexpected section offsets {offsets}')
    ends = list(offsets[1:]) + [len(data)]
    zone = {'magic': 'ZONE', 'version': version, 'unknown': unknown,
            'grid': dict(zip(GRID, struct.unpack_from(GRID_FMT, data, 40)))}
    v7 = version >= 7
    for key, start, end in zip(SECTIONS, offsets, ends):
        if key not in sections:
            continue
        r = _R(data, start)
        n = r.u32()
        if key == 'ecos':
            zone[key] = [_read_eco(r, version) for _ in range(n)]
        elif key == 'floras':
            zone[key] = [{'name': r.s(), 'texture': r.s(), 'model': r.s(), 'flag': r.u8(), 'values': r.fs(5)}
                         for _ in range(n)]
        elif key == 'invisible_walls':
            zone[key] = [[r.u32()] + r.fs(3) for _ in range(n)]
        elif key == 'objects':
            zone[key] = [_read_object(r, v7, instances) for _ in range(n)]
            if not instances:
                r.o = end
        elif key == 'lights':
            zone[key] = [_read_light(r) for _ in range(n)]
        elif key == 'unknowns':
            if n:
                raise ZoneFormatError(f'unknowns section holds {n} entries; its layout is not known')
            zone[key] = []
        elif key == 'decals':
            zone[key] = [_read_decal(r, v7) for _ in range(n)]
        if r.o != end:
            raise ZoneFormatError(f'{key} parsed to {r.o}, section ends at {end}')
    return zone


def _read_eco(r, version):
    eco = {'index': r.u32(), 'name': r.s(), 'color_nx_map': r.s(), 'spec_blend_ny_map': r.s(),
           'detail_repeat': r.u32()}
    (eco['blend_strength'], eco['spec_min'], eco['spec_max'], eco['spec_smoothness_min'],
     eco['spec_smoothness_max']) = r.fs(5)
    eco['physics_material'] = r.s()
    eco['layers'] = []
    for _ in range(r.u32()):
        layer = dict(zip(('density', 'min_scale', 'max_scale', 'slope_peak', 'slope_extent', 'min_elevation',
                          'max_elevation'), r.fs(7)))
        layer['min_alpha'] = r.u8()
        layer['max_alpha'] = r.u8()
        layer['flora'] = r.s()
        layer['tints'] = [[r.u8(), r.u8(), r.u8(), r.u8(), r.u32()] for _ in range(r.u32())]   # r g b a, percentage
        eco['layers'].append(layer)
    return eco


def _read_object(r, v7, instances):
    obj = {'actor': r.s(), 'render_distance': r.f32()}
    if v7:
        obj['v7'] = r.u32()
    n = r.u32()
    obj['count'] = n
    rows = []
    b, o = r.b, r.o
    unpack = struct.unpack_from
    for _ in range(n):
        pos, rot, scale = list(unpack('<4f', b, o)), list(unpack('<4f', b, o + 16)), list(unpack('<4f', b, o + 32))
        iid, = unpack('<I', b, o + 48)
        o += 52
        extra = None
        if v7:
            extra, = unpack('<I', b, o)
            o += 4
        flag = b[o]
        weight, na = unpack('<fI', b, o + 1)
        o += 9
        a = [list(unpack('<2I', b, o + 8 * i)) for i in range(na)]
        o += 8 * na
        nb, = unpack('<I', b, o)
        o += 4
        bl = [list(unpack('<If', b, o + 8 * i)) for i in range(nb)]
        o += 8 * nb
        c, nd = unpack('<2I', b, o)
        o += 8
        d = [list(unpack('<I4f', b, o + 20 * i)) for i in range(nd)]
        o += 20 * nd
        tail, = unpack('<I', b, o)
        end = b[o + 4]
        o += 5
        if instances:
            rows.append((pos, rot, scale, iid, extra, flag, weight, a, bl, c, d, tail, end))
    r.o = o
    if instances:
        obj['instances'] = rows
    return obj


def _read_light(r):
    light = {'name': r.s(), 'color_name': r.s(), 'type': r.u8(), 'unknown_float': r.f32(), 'position': r.fs(4),
             'rotation': r.fs(4), 'range': r.f32(), 'inner_range': r.f32()}
    light['color_argb'] = [r.u8() for _ in range(4)]
    light['unknown_bytes'] = [r.u8() for _ in range(5)]
    light['unknown_vector'] = r.fs(4)
    light['unknown_string'] = r.s()
    light['id'] = r.u32()
    return light


def _read_decal(r, v7):
    decal = {'unknown': r.u32(), 'position': r.fs(4), 'rotation': r.fs(4), 'id': r.u32()}
    if v7:
        decal['v7'] = r.u32()
    decal['name'] = r.s()
    decal['normal'] = r.fs(4)
    return decal


# ------------------------------------------------------------------ write
def write(zone):
    """dict (as read() returns, instances included) -> bytes."""
    version = zone['version']
    v7 = version >= 7
    parts = []
    for key in SECTIONS:
        items = zone.get(key) or []
        out = bytearray(struct.pack('<I', len(items)))
        for item in items:
            if key == 'ecos':
                _write_eco(out, item)
            elif key == 'floras':
                out += _s(item['name']) + _s(item['texture']) + _s(item['model']) + bytes([item['flag']])
                out += struct.pack('<5f', *item['values'])
            elif key == 'invisible_walls':
                out += struct.pack('<I3f', *item)
            elif key == 'objects':
                _write_object(out, item, v7)
            elif key == 'lights':
                _write_light(out, item)
            elif key == 'unknowns':
                raise ZoneFormatError('unknowns entries cannot be written (layout not known)')
            elif key == 'decals':
                out += struct.pack('<I4f4fI', item.get('unknown', 0), *item['position'], *item['rotation'], item['id'])
                if v7:
                    out += struct.pack('<I', item.get('v7', 0))
                out += _s(item['name']) + struct.pack('<4f', *item['normal'])
        parts.append(bytes(out))
    offsets, at = [], HEADER_SIZE
    for p in parts:
        offsets.append(at)
        at += len(p)
    grid = zone['grid']
    header = (b'ZONE' + struct.pack('<2I', version, zone.get('unknown', 7)) + struct.pack('<7I', *offsets)
              + struct.pack(GRID_FMT, *(grid[k] for k in GRID)))
    return header + b''.join(parts)


def _write_eco(out, eco):
    out += struct.pack('<I', eco['index']) + _s(eco['name']) + _s(eco['color_nx_map']) + _s(eco['spec_blend_ny_map'])
    out += struct.pack('<I5f', eco['detail_repeat'], eco['blend_strength'], eco['spec_min'], eco['spec_max'],
                       eco['spec_smoothness_min'], eco['spec_smoothness_max'])
    out += _s(eco['physics_material']) + struct.pack('<I', len(eco['layers']))
    for L in eco['layers']:
        out += struct.pack('<7f2B', L['density'], L['min_scale'], L['max_scale'], L['slope_peak'], L['slope_extent'],
                           L['min_elevation'], L['max_elevation'], L['min_alpha'], L['max_alpha'])
        out += _s(L['flora']) + struct.pack('<I', len(L['tints']))
        for r, g, b, a, pct in L['tints']:
            out += struct.pack('<4BI', r, g, b, a, pct)


def instance(pos, rot=(0, 0, 0), scale=(1, 1, 1), iid=0):
    """A new placement in the compact tuple form: rot is yaw, pitch, roll in radians. The tail
    matches the plainest stock instances (flag 0, weight 1.0, no lists, tail 0, end 1)."""
    return (list(pos[:3]) + [1.0], list(rot[:3]) + [0.0], list(scale[:3]) + [1.0], iid, 0, 0, 1.0, [], [], 0, [], 0, 1)


def _as_tuple(row):
    return tuple(row[k] for k in INSTANCE) if isinstance(row, dict) else row


def _write_object(out, obj, v7):
    rows = obj.get('instances')
    if rows is None:
        raise ZoneFormatError(f"object {obj['actor']} was read without instances; re-read with instances=True")
    out += _s(obj['actor']) + struct.pack('<f', obj['render_distance'])
    if v7:
        out += struct.pack('<I', obj.get('v7', 0))
    out += struct.pack('<I', len(rows))
    pack = struct.pack
    for row in rows:
        pos, rot, scale, iid, extra, flag, weight, a, bl, c, d, tail, end = _as_tuple(row)
        out += pack('<12fI', *pos, *rot, *scale, iid)
        if v7:
            out += pack('<I', extra or 0)
        out += pack('<BfI', flag, weight, len(a))
        for k, v in a:
            out += pack('<2I', k, v)
        out += pack('<I', len(bl))
        for k, v in bl:
            out += pack('<If', k, v)
        out += pack('<2I', c, len(d))
        for row_d in d:
            out += pack('<I4f', *row_d)
        out += pack('<IB', tail, end)


def _write_light(out, L):
    out += _s(L['name']) + _s(L['color_name']) + struct.pack('<Bf4f4f2f', L['type'], L.get('unknown_float', 0.0),
                                                             *L['position'], *L['rotation'], L['range'],
                                                             L['inner_range'])
    out += bytes(L['color_argb']) + bytes(L.get('unknown_bytes') or [0] * 5)
    out += struct.pack('<4f', *(L.get('unknown_vector') or [0, 0, 0, 0])) + _s(L.get('unknown_string', ''))
    out += struct.pack('<I', L['id'])


# ------------------------------------------------------------------ JSON
def to_json(zone):
    """JSON-ready copy: instances as objects with named fields."""
    z = dict(zone)
    z['objects'] = []
    for obj in zone.get('objects', []):
        o = {k: v for k, v in obj.items() if k != 'instances'}
        if 'instances' in obj:
            o['instances'] = [dict(zip(INSTANCE, row)) if not isinstance(row, dict) else row for row in obj['instances']]
        z['objects'].append(o)
    return z


def summary(zone):
    objects = zone.get('objects', [])
    return {'version': zone['version'], 'grid': zone['grid'], 'ecos': len(zone.get('ecos', [])),
            'floras': len(zone.get('floras', [])), 'actors': len(objects),
            'instances': sum(o['count'] for o in objects), 'lights': len(zone.get('lights', [])),
            'decals': len(zone.get('decals', []))}


def main(argv):
    if len(argv) < 2 or argv[0] not in ('info', 'export', 'import', 'verify'):
        print(__doc__)
        return 2
    cmd, src = argv[0], argv[1]
    if cmd == 'import':
        with open(src, encoding='utf-8') as f:
            zone = json.load(f)
        with open(argv[2], 'wb') as f:
            f.write(write(zone))
        return 0
    with open(src, 'rb') as f:
        data = f.read()
    if cmd == 'info':
        print(json.dumps(summary(read(data, instances=False)), indent=1))
    elif cmd == 'export':
        zone = read(data, instances='--no-instances' not in argv)
        with open(argv[2], 'w', encoding='utf-8') as f:
            json.dump(to_json(zone), f)
    elif cmd == 'verify':
        again = write(read(data))
        same = again == data
        print('identical' if same else f'DIFFERS (read {len(data)} bytes, wrote {len(again)})')
        return 0 if same else 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
