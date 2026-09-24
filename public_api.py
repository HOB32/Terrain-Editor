"""The public map viewer's local helper: read-only game data for a web page.

The public site (the Lovable project, h1z1-map-viewer) ships no game files. A
visitor runs this hub on their own PC, and the page reads the maps from THEIR
installed client through these endpoints:

    GET /api/public/v1/status                          hub, games, zones
    GET /api/public/v1/zones?game=
    GET /api/public/v1/overview?game=&zone=
    GET /api/public/v1/chunk?game=&name=&detail=
    GET /api/public/v1/objects?game=&zone=&x0=&z0=&x1=&z1=
    GET /api/public/v1/palette?game=&zone=
    GET /api/public/v1/texture?game=&name=&size=       PNG
    GET /api/public/v1/mesh?game=&actor=&far=
    GET /api/public/v1/vehicles?game=                  drivable vehicles from the game's own data
    GET /api/public/v1/places?game=&zone=              named towns and landmarks (when server data is present)
    GET /api/public/v1/mapimage?game=&zone=&style=     the in-game map (county | handdrawn) as PNG

Only these read-only routes are reachable from another origin, and only from the
origins in ALLOWED (the Lovable preview and published domains, local dev servers)
plus any listed in <data>/projects/public-origins.json. Everything else in the hub
keeps its same-origin rule. Preflights answer Private Network Access, which
browsers ask before a public https page may call 127.0.0.1.
"""
import base64
import fnmatch
import gzip
import json
import math
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

PREFIX = '/api/public/v1/'
VERSION = 1
ALLOWED = ('https://*.lovable.app', 'https://*.lovableproject.com', 'https://lovable.dev', 'https://*.lovable.dev',
           'http://localhost:*', 'http://127.0.0.1:*', 'https://localhost:*')

# The drivable vehicles, by the game's own vehicle id (Vehicles.txt): the tables
# EngineInfo/MoveInfo/SuspensionInfo/TireInfo/WheelInfo key their rows by id*10 (+n).
VEHICLES = {
    'offroader': {'id': 1, 'label': 'Offroader', 'actor': 'Common_OffRoader.adr', 'steer_bone_hint': 'steering wheel',
                  # Mass from its APEX vehicle asset (Common_OffRoader_COL.apx); the others likewise.
                  'mass': 1000.0},
    'atv': {'id': 5, 'label': 'ATV', 'actor': 'Vehicle_Common_ATV01.adr', 'steer_bone_hint': 'handlebars', 'mass': 200.0},
    'pickup': {'id': 2, 'label': 'Pickup truck', 'actor': 'Common_PickupTruck.adr', 'mass': 1500.0},
    'policecar': {'id': 3, 'label': 'Police car', 'actor': 'Common_Vehicle_PoliceCar01.adr', 'mass': 2000.0},
}


def origin_allowed(origin, extra=()):
    if not origin:
        return False
    return any(fnmatch.fnmatchcase(origin.lower(), pattern.lower()) for pattern in (*ALLOWED, *extra))


def read_table(packs, name):
    """A caret-separated client table: {id: {column: value}}."""
    try:
        text = packs.read(name).decode('latin-1')
    except (ValueError, OSError, KeyError):
        return {}
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines or not lines[0].startswith('#'):
        return {}
    header = [h.lstrip('#*') for h in lines[0].split('^')]
    rows = {}
    for line in lines[1:]:
        cells = line.split('^')
        row = dict(zip(header, cells))
        try:
            rows[int(cells[0])] = row
        except ValueError:
            continue
    return rows


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class PublicAPI:
    def __init__(self, bridge):
        self.bridge = bridge
        self.cache = Path(bridge.data)/'cache'/'public'

    # ------------------------------------------------------------ CORS
    def extra_origins(self):
        try:
            rows = json.loads((Path(self.bridge.data)/'projects'/'public-origins.json').read_text(encoding='utf-8'))
            return tuple(str(r) for r in rows if isinstance(r, str))
        except (OSError, ValueError):
            return ()

    def cors(self, h):
        origin = h.headers.get('Origin')
        if not origin_allowed(origin, self.extra_origins()):
            return None
        return {'Access-Control-Allow-Origin': origin, 'Vary': 'Origin',
                'Access-Control-Allow-Methods': 'GET, OPTIONS',
                'Access-Control-Allow-Headers': 'Content-Type',
                'Access-Control-Allow-Private-Network': 'true',
                'Access-Control-Max-Age': '600'}

    def options(self, h, path):
        if not path.startswith(PREFIX):
            return False
        headers = self.cors(h)
        if headers is None:
            h.send_response(403)
            h.send_header('Content-Length', '0')
            h.end_headers()
            return True
        h.send_response(204)
        for k, v in headers.items():
            h.send_header(k, v)
        h.send_header('Content-Length', '0')
        h.end_headers()
        return True

    def get(self, h, path, q):
        if not path.startswith(PREFIX):
            return False
        origin = h.headers.get('Origin')
        headers = self.cors(h)
        if origin and headers is None:
            h._send(403, {'error': f'{origin} may not read from this hub. Add it to projects/public-origins.json.'})
            return True
        headers = headers or {}
        endpoint = path[len(PREFIX):]
        try:
            body, ctype = self.route(endpoint, q)
            if ctype.startswith('image/'):
                headers = {**headers, 'Cache-Control': 'max-age=86400'}
            h._send(200, body, ctype, headers)
        except (ValueError, KeyError) as error:
            h._send(400, {'error': str(error)}, 'application/json', headers)
        except Exception as error:     # a file this beta decoder cannot read
            h._send(500, {'error': f'{type(error).__name__}: {error}'}, 'application/json', headers)
        return True

    # ------------------------------------------------------------ routes
    def games(self):
        return self.bridge.terrain_games()['games']

    def service(self, q):
        game = q.get('game') or 'steam'
        if game not in ('steam', 'kotk'):
            raise ValueError('game must be steam or kotk')
        return self.bridge.terrain(game), game

    def route(self, endpoint, q):
        if endpoint == 'status':
            games = []
            for g in self.games():
                row = dict(g)
                if g['available']:
                    try:
                        row['zones'] = self.bridge.terrain(g['key']).zones()
                    except Exception as error:     # noqa: BLE001 - a missing client is reported, not fatal
                        row['available'], row['error'] = False, str(error)
                games.append(row)
            return {'app': 'h1z1-devhub', 'api': VERSION, 'games': games,
                    'vehicles': [{'key': k, 'label': v['label']} for k, v in VEHICLES.items()]}, 'application/json'
        t, game = self.service(q)
        if endpoint == 'zones':
            return {'zones': t.zones()}, 'application/json'
        if endpoint == 'overview':
            return t.overview(q.get('zone', 'Z1')), 'application/json'
        if endpoint == 'chunk':
            return t.chunk(q['name'], q.get('detail', 'medium')), 'application/json'
        if endpoint == 'objects':
            return t.objects(q.get('zone', 'Z1'), *(float(q[k]) for k in ('x0', 'z0', 'x1', 'z1'))), 'application/json'
        if endpoint == 'palette':
            return t.palette(q.get('zone', 'Z1')), 'application/json'
        if endpoint == 'texture':
            size = int(q.get('size', 256))
            if size not in (32, 64, 128, 256, 512, 1024):
                raise ValueError('size must be a power of two from 32 to 1024')
            return t.texture(q['name'], size), 'image/png'
        if endpoint == 'mesh':
            return t.mesh(q['actor'], q.get('far') == '1'), 'application/json'
        if endpoint == 'vehicles':
            return self.vehicles(t, game), 'application/json'
        if endpoint == 'places':
            try:
                return t.places(q.get('zone', 'Z1')), 'application/json'
            except Exception:       # noqa: BLE001 - the POI list comes from server data some hubs lack
                return {'places': []}, 'application/json'
        if endpoint == 'mapimage':
            return self.map_image(t, game, q.get('zone', 'Z1'), q.get('style', 'county')), 'image/png'
        raise KeyError(f'no public endpoint {endpoint!r}')

    # ------------------------------------------------------------ map images
    MAP_IMAGES = {
        ('Z1', 'county'): ('Map_Z1_County_2048.dds', 'Map_Z1_County.dds'),
        ('Z1', 'handdrawn'): ('Map_Z1_HandDrawn.dds',),
        ('Z2', 'county'): ('Map_Z2_County_2048.dds', 'Z2_CountyMap_2048.dds', 'Map_Z2_County.dds', 'Z2_CountyMap.dds'),
    }

    def map_image(self, t, game, zone, style):
        """The in-game map of a zone (the county map or the survivor's hand-drawn
        one), as a PNG of up to 2048 pixels, cached on disk."""
        from asset_studio.textures import decode_dds, png
        names = self.MAP_IMAGES.get((zone, style))
        if not names:
            raise ValueError(f'No {style} map for {zone}')
        packs = t.packs()
        name = next((n for n in names if packs.find(n)), None)
        if not name:
            raise ValueError(f'No {style} map for {zone} in this client')
        path = self.cache/f'map.{game}.{name}.png'
        try:
            return path.read_bytes()
        except OSError:
            pass
        w, h, px = decode_dds(packs.read(name), 2048)
        data = png(w, h, bytes(px))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data

    # ------------------------------------------------------------ vehicles
    def vehicles(self, t, game):
        path = self.cache/f'vehicles.{game}.v3.json.gz'
        try:
            return json.loads(gzip.decompress(path.read_bytes()))
        except (OSError, ValueError):
            pass
        packs = t.packs()
        tables = {name: read_table(packs, name + '.txt') for name in
                  ('EngineInfo', 'MoveInfo', 'SuspensionInfo', 'TireInfo', 'WheelInfo')}
        out = {'game': game, 'vehicles': {}, 'notes': []}
        for key, spec in VEHICLES.items():
            try:
                out['vehicles'][key] = self.vehicle(t, packs, key, spec, tables)
            except Exception as error:      # noqa: BLE001 - one missing vehicle does not hide the rest
                out['notes'].append(f'{spec["label"]}: {type(error).__name__}: {error}')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(json.dumps(out).encode()))
        return out

    def vehicle(self, t, packs, key, spec, tables):
        """One vehicle for the browser: its handling from the game's tables, its
        wheels from the model's bones, and its mesh split into body, wheels and
        steering part so the page can turn the wheels and steer."""
        from asset_studio.dme import Model, Layouts
        vid = spec['id']
        root = ET.fromstring(packs.read(spec['actor']))
        dme_name = root.find('Base').get('fileName')
        layouts = getattr(t, '_layouts', None) or Layouts(packs.read('materials_3.xml'))
        t._layouts = layouts
        model = Model(packs.read(dme_name), layouts)
        # bones: all inverse-bind matrices (12 floats), then all boxes (6 floats), then name hashes
        n = model.bone_count
        mats = [struct.unpack_from('<12f', model.bone_data, i*48) for i in range(n)]
        boxes = [struct.unpack_from('<6f', model.bone_data, n*48 + i*24) for i in range(n)]
        bones = []
        for i in range(n):
            pos = [-mats[i][9], -mats[i][10], -mats[i][11]]
            box = boxes[i]
            size = [box[3] - box[0], box[4] - box[1], box[5] - box[2]]
            bones.append({'index': i, 'pos': pos, 'size': size if all(0 < s < 100 for s in size) else None})
        # wheels: round in Y/Z, narrow in X, low and out at the corners
        wheels = [b for b in bones if b['size'] and abs(b['size'][1] - b['size'][2]) < 0.02*max(b['size'][1], 0.01)
                  and b['size'][0] < b['size'][1] and abs(b['pos'][0]) > 0.2]
        if len(wheels) > 4:        # keep the four biggest (the ATV has hubs and arms too)
            wheels = sorted(wheels, key=lambda b: -b['size'][1])[:4]
        if len(wheels) != 4:
            raise ValueError(f'expected 4 wheel bones, found {len(wheels)}')
        wheel_rows = []
        wheel_table = {r.get('WHEEL_FIRST') or r.get('WHEEL_SECOND') or r.get('WHEEL_THIRD') or r.get('WHEEL_FOURTH'): r
                       for i, r in tables['WheelInfo'].items() if i // 10 == vid}
        for w in sorted(wheels, key=lambda b: (-b['pos'][2], -b['pos'][0])):
            front = w['pos'][2] > 0
            left = w['pos'][0] > 0                 # +x is the vehicle's left (APEX FRONT_LEFT sits at +x)
            info = next((r for name, r in wheel_table.items() if name and ('Front' in name) == front
                         and (('Left' in name) == left or not ('Left' in name or 'Right' in name))), {})
            wheel_rows.append({'bone': w['index'], 'pos': [round(v, 4) for v in w['pos']],
                               'radius': round(w['size'][1]/2, 4), 'width': round(w['size'][0], 4),
                               'front': front, 'left': left,
                               'maxSteerDeg': _num(info.get('MAX_STEER')), 'maxBrake': _num(info.get('MAX_BRAKE')),
                               'maxHandBrake': _num(info.get('MAX_HAND_BRAKE'))})
        body = next((b for b in bones if b['size'] and b['index'] not in {w['bone'] for w in wheel_rows}
                     and b['size'][2] > 1.0), None)
        steer = None
        hint = spec.get('steer_bone_hint')
        if hint:
            others = [b for b in bones if b['size'] and b is not body and b['index'] not in {w['bone'] for w in wheel_rows}
                      and b['pos'][1] > 0.6 and b['pos'][2] > 0 and max(b['size']) < 1.2]
            steer = min(others, key=lambda b: abs(b['pos'][0])) if others else None
        # the model, split by where each triangle sits
        groups = self._split(model, wheel_rows, steer, packs, root, t)
        engine = tables['EngineInfo'].get(vid*10, {})
        moves = [tables['MoveInfo'][i] for i in sorted(tables['MoveInfo']) if i // 10 == vid]
        move = moves[0] if moves else {}
        susp = {('front' if 'Front' in (r.get('SUSPENSION_FIRST') or r.get('SUSPENSION_SECOND') or '') else 'rear'): r
                for i, r in tables['SuspensionInfo'].items() if i // 10 == vid}
        tires = [r for i, r in tables['TireInfo'].items() if i // 10 == vid]
        gears = [_num(engine.get(k)) for k in ('FIRST_GEAR', 'SECOND_GEAR', 'THIRD_GEAR', 'FOURTH_GEAR')]
        # MoveInfo has one row per movement mode: 1 driving, 2 boost (Shift), 9 airborne,
        # 8 airborne boosting, 10 flipped, 11/12 damaged driving/boosting
        mode_names = {1: 'normal', 2: 'boost', 9: 'air', 8: 'airBoost', 10: 'flipped', 11: 'damaged', 12: 'damagedBoost'}
        modes = {}
        for row in moves:
            name = mode_names.get(int(_num(row.get('MOVEMENT_MODE'), -1)))
            if not name or name in modes:
                continue
            modes[name] = {k: _num(row.get(c)) for k, c in (
                ('maxForward', 'MAX_FORWARD'), ('maxReverse', 'MAX_REVERSE'), ('accelForward', 'ACCEL_FORWARD'),
                ('maxRpmScalar', 'MAX_RPM_SCALAR'), ('turnRampUp', 'TURN_RAMP_UP'),
                ('moveRollRate', 'MOVE_ROLL_RATE'), ('moveYawRate', 'MOVE_YAW_RATE'), ('movePitchRate', 'MOVE_PITCH_RATE'),
                ('stillRollRate', 'STILL_ROLL_RATE'), ('angularDampening', 'ANGULAR_DAMPENING_SCALAR'),
                ('angularDampeningX', 'ANGULAR_DAMPENING_X'), ('angularDampeningY', 'ANGULAR_DAMPENING_Y'),
                ('angularDampeningZ', 'ANGULAR_DAMPENING_Z'), ('hillClimb', 'HILL_CLIMB'),
                ('hillClimbDecayRange', 'HILL_CLIMB_DECAY_RANGE'), ('hillClimbMinPower', 'HILL_CLIMB_MIN_POWER'),
                ('steerSpinFactor', 'STEER_SPIN_FACTOR'), ('steerSpinExponent', 'STEER_SPIN_EXPONENT'),
                ('steerCompensate', 'STEER_COMPENSATE_FACTOR'), ('estimatedMaxSpeed', 'ESTIMATED_MAX_SPEED'),
                ('shake', 'CAMERA_SHAKE_INTENSITY'), ('shakeSpeed', 'CAMERA_SHAKE_SPEED'),
                ('shakeInitial', 'CAMERA_SHAKE_INITIAL_INTENSITY'))}
        handling = {
            'mass': spec['mass'],
            'peakTorque': _num(engine.get('PEAK_TORQUE'), 800),
            'torqueCurveY': _num(engine.get('TORQUE_CURVE_Y'), 0.7),
            'clutchStrength': _num(engine.get('CLUTCH_STRENGTH'), 1),
            'gears': [g for g in gears if g > 0],
            'reverseGear': _num(engine.get('REVERSE_GEAR'), -30),
            'switchGearTime': _num(engine.get('SWITCH_GEAR_TIME'), 1),
            # MoveInfo speeds are km/h in the game's own tuning (Offroader 85, ATV 90-ish)
            'maxForwardKmh': _num(move.get('MAX_FORWARD'), 85),
            'maxReverseKmh': _num(move.get('MAX_REVERSE'), 0) or 25,
            'estimatedMaxSpeed': _num(move.get('ESTIMATED_MAX_SPEED')),
            'hillClimb': _num(move.get('HILL_CLIMB')),
            'modes': modes,
            'suspension': {k: {'frequency': _num(r.get('SPRING_FREQUENCY'), 16), 'damperRatio': _num(r.get('SPRING_DAMPER_RATIO'), 1.5)}
                           for k, r in susp.items()},
            'tires': [{'longStiff': _num(r.get('LONG_STIFF'), 1.25), 'camberStiff': _num(r.get('CAMBER_STIFF'), 1.5),
                       'name': next((r.get(c) for c in ('TIRE_FIRST', 'TIRE_SECOND', 'TIRE_THIRD', 'TIRE_FOURTH') if r.get(c)), '')}
                      for r in tires],
        }
        return {'key': key, 'label': spec['label'], 'actor': spec['actor'], 'model': dme_name,
                'bounds': [round(v, 4) for v in model.bounds], 'wheels': wheel_rows,
                'body': {'bone': body['index'], 'pos': body['pos']} if body else None,
                'steer': {'bone': steer['index'], 'pos': [round(v, 4) for v in steer['pos']], 'size': steer['size']} if steer else None,
                'handling': handling, 'groups': groups,
                'source': {'tables': 'EngineInfo, MoveInfo, SuspensionInfo, TireInfo, WheelInfo (row id ' + str(vid*10) + '+)',
                           'wheels': 'wheel bones of ' + dme_name, 'mass': 'APEX vehicle asset'}}

    def _split(self, model, wheels, steer, packs, root, t):
        """Triangles grouped as 'body', 'wheel0'..'wheel3' (positions relative to
        the wheel centre) and 'steer' (relative to its pivot), per texture."""
        textures = self._textures(model, root, packs, t)
        groups = {}

        def assign(p):
            for i, w in enumerate(wheels):
                c = w['pos']
                if abs(p[0] - c[0]) <= w['width']*0.6 and math.hypot(p[1] - c[1], p[2] - c[2]) <= w['radius']*1.03:
                    return f'wheel{i}', c
            if steer:
                c = steer['pos']
                half = [max(0.12, v*0.55) for v in (steer.get('size') or [0.6, 0.6, 0.6])]
                if all(abs(p[k] - c[k]) <= half[k] for k in range(3)):
                    return 'steer', c
            return 'body', (0.0, 0.0, 0.0)
        for mi, mesh in enumerate(model.meshes):
            texture = textures[mi] if mi < len(textures) else None
            per = {}
            for k in range(0, len(mesh.indices), 3):
                tri = mesh.indices[k:k+3]
                centre = [sum(mesh.positions[v][a] for v in tri)/3 for a in range(3)]
                name, origin = assign(centre)
                g = per.setdefault(name, {'origin': origin, 'map': {}, 'pos': [], 'nrm': [], 'uv': [], 'idx': []})
                for v in tri:
                    if v not in g['map']:
                        g['map'][v] = len(g['pos'])//3
                        g['pos'] += [mesh.positions[v][a] - g['origin'][a] for a in range(3)]
                        g['nrm'] += list(mesh.normals[v])
                        g['uv'] += list(mesh.uvs[v][:2])
                    g['idx'].append(g['map'][v])
            for name, g in per.items():
                groups.setdefault(name, []).append({
                    'texture': texture,
                    'positions': base64.b64encode(struct.pack(f'<{len(g["pos"])}f', *g['pos'])).decode(),
                    'normals': base64.b64encode(struct.pack(f'<{len(g["nrm"])}f', *g['nrm'])).decode(),
                    'uvs': base64.b64encode(struct.pack(f'<{len(g["uv"])}f', *g['uv'])).decode(),
                    'indices': base64.b64encode(struct.pack(f'<{len(g["idx"])}I', *g['idx'])).decode()})
        return groups

    def _textures(self, model, root, packs, t=None):
        """The colour map each sub-mesh draws with: the DME's material bindings,
        overridden by the ADR's texture aliases, as terrain_api.mesh does."""
        out = [None]*len(model.meshes)
        try:
            from native_import import material, ROLES
            _, _, bindings = material(model.dmat)
            for alias in root.iter('Alias'):
                if alias.get('modelType', '0') != '0':
                    continue
                role = ROLES.get(int(alias.get('semanticHash', 0)) & 0xffffffff)
                index = int(alias.get('materialIndex', 0))
                if role and 0 <= index < len(bindings):
                    bindings[index][role] = alias.get('textureName', '').rsplit('/', 1)[-1]
            for i in range(len(model.meshes)):
                name = bindings[i].get('color') if i < len(bindings) else None
                out[i] = name if name and packs.find(name) else None
        except Exception:        # noqa: BLE001 - untextured is still drivable
            pass
        fallback = next((n for n in model.textures if re.search(r'_[cd]\.dds$', n, re.I) and packs.find(n)), None)
        if t is not None and hasattr(t, '_layered_colour'):
            # parts on the layered structure shader take their colour from _L or a tinted overlay
            by_material = {}
            for alias in root.iter('Alias'):
                if alias.get('modelType', '0') == '0':
                    by_material.setdefault(int(alias.get('materialIndex', 0)), {})[
                        int(alias.get('semanticHash', 0)) & 0xffffffff] = alias.get('textureName', '').rsplit('/', 1)[-1]
            out = [o or t._layered_colour(packs, by_material.get(i) or by_material.get(0) or {}) for i, o in enumerate(out)]
        return [o or fallback for o in out]
