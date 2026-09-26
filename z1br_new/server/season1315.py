"""Christmas in the Z1BR (new) combat training zone (PracticeZone, Steam H1Z1 client 1315).

The hub's Christmas builder (season_build.py) was written for the KotK depot's Z2. This
builds the same Christmas - snowy ground, frosted grass, falling snow, fireworks, lit
campfires and Christmas lights - for PracticeZone on the Steam client, delivered the way
this client's other local changes are (patch-preview-assets.py):

  * Everything the effects need lives in data_x64_0.pack2 (PracticeZoneAreas.xml, the
    Actor*Definitions tables, Snow_Falling_01.xml), the pack PreviewAssets already rebuilds.
    The Christmas files go into that rebuild from <client>/season/data_x64_0/.
  * Ground and grass textures live in the assets_x64_N packs, and which copy of a name
    wins across .pack2 files is not known - patch-preview-assets refuses "a replacement
    that belongs to another pack" for that reason. So nothing is overridden: the snowy
    textures are NEW names in data_x64_0, and PracticeZone.zone's ground types and flora
    point at them. Each new name has the same length as the one it replaces, so the zone
    file changes only in those strings - no offset moves. The zone lives in
    PracticeZone_x64_0.pack2, rebuilt as an independent copy in PreviewAssets (the Steam
    pack itself is never written; the copy replaces the hard link, listed in
    PreviewAssets/season-packs.json so patch-preview-assets accepts it).
  * The engine's snow shader is NOT used (it hid the ground in the KotK client).
  * Nothing changes on the server: the zone keeps its static 1 pm and z1br weather; the
    bulbs, fireworks and fires are glowing effects, visible in daylight.

    py -3 z1br_new/server/season1315.py --install      (game closed; runs setup_client --skins-only)
    py -3 z1br_new/server/season1315.py --uninstall
    py -3 z1br_new/server/season1315.py --build        (write the files, change nothing in the client)
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import runpy
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parents[1]
sys.path.insert(0, str(HUB))

import season_build as sb                                   # noqa: E402
from asset_studio.packs import Packs                        # noqa: E402

ZONE = 'PracticeZone'
ZONE_PACK = 'PracticeZone_x64_0.pack2'
DATA_PACK = 'data_x64_0.pack2'
_P = runpy.run_path(str(HERE / 'patch-preview-assets.py'))  # name_hash, index, stored, decode
name_hash, index, stored, decode = _P['name_hash'], _P['index'], _P['stored'], _P['decode']


def frost_dxt(dds, amount, snow=(0.93, 0.955, 1.0), detail=0.35):
    """A DXT1 or DXT5 texture pushed toward snow white, every mip, without re-encoding.

    As season_build.frost_dxt5, only each block's two colour endpoints change (an affine map,
    so the interpolated colours follow). DXT1 blocks pick 4-colour or 3-colour-plus-transparent
    mode by the endpoints' order, which a remap can flip: the order is restored by swapping the
    endpoints and their indices, so a cut-out (a leaf's transparent edge) stays exactly as it was."""
    fourcc = dds[84:88]
    if dds[:4] != b'DDS ' or fourcc not in (b'DXT1', b'DXT5'):
        raise ValueError('expected a DXT1 or DXT5 texture')
    out = bytearray(dds)
    k, (sr, sg, sb) = 1.0 - amount, snow

    def remap(c):
        r, g, b = ((c >> 11) & 31) / 31.0, ((c >> 5) & 63) / 63.0, (c & 31) / 31.0
        t = (1.0 - detail) + detail * 2.0 * (0.3 * r + 0.59 * g + 0.11 * b)
        r, g, b = r * k + sr * t * amount, g * k + sg * t * amount, b * k + sb * t * amount
        return (min(31, max(0, round(r * 31))) << 11) | (min(63, max(0, round(g * 63))) << 5) | min(31, max(0, round(b * 31)))
    cache = {}
    step, colour_at = (8, 0) if fourcc == b'DXT1' else (16, 8)
    four = {0: 1, 1: 0, 2: 3, 3: 2}          # 4-colour mode: c0<->c1 swaps the two thirds as well
    three = {0: 1, 1: 0, 2: 2, 3: 3}         # 3-colour mode: the midpoint and transparent stay
    for at in range(128, len(out) - step + 1, step):
        c = at + colour_at
        c0, c1 = struct.unpack_from('<HH', out, c)
        n0 = cache.get(c0)
        if n0 is None:
            n0 = cache[c0] = remap(c0)
        n1 = cache.get(c1)
        if n1 is None:
            n1 = cache[c1] = remap(c1)
        if fourcc == b'DXT1' and (c0 > c1) != (n0 > n1):
            if n0 == n1:                                   # nudge apart instead of swapping
                if c0 > c1:
                    n0, n1 = (n0 + 1, n1) if n0 < 0xFFFF else (n0, n1 - 1)
                else:
                    n0, n1 = (n0 - 1, n1) if n0 > 0 else (n0, n1 + 1)
            else:                                          # swap endpoints and their indices
                n0, n1 = n1, n0
                table = four if c0 > c1 else three
                bits = struct.unpack_from('<I', out, c + 4)[0]
                swapped = 0
                for i in range(16):
                    swapped |= table[(bits >> (2 * i)) & 3] << (2 * i)
                struct.pack_into('<I', out, c + 4, swapped)
        struct.pack_into('<HH', out, c, n0, n1)
    return bytes(out)


# Christmas lights on buildings only (user, 2026-09-25): strings along each building's eaves.
BUILDING_SKIP = re.compile(r'(?i)sidewalk|road|walkway|slab|blockade|fence|gate|door|window|wall|floor|'
                           r'awning|_int_|stair|railing|debris|pole|sign|props|curb|trim|pipe|vent|ladder|'
                           r'foundation|roof_|chimney|pillar|column')
# What counts as snowy for the trees: colour maps (not normals/specular), leaves more than bark.
TREE_NOT_COLOUR = re.compile(r'(?i)(_normal|_n|_spec(ular)?|_s|_detail_n)\.dds$')


def client_dir():
    return Path(os.environ.get('Z1BR_CLIENT') or Path(os.environ['LOCALAPPDATA']) / 'z1br-new' / 'client')


def steam_assets():
    import steam_paths
    found = steam_paths.find_assets()
    if not found:
        raise SystemExit('Steam H1Z1 Resources\\Assets not found')
    return Path(found)


def project_path():
    """The hub's saved Christmas project (the Terrain tool's Christmas tab)."""
    root = None
    try:
        import pack2editor
        root = pack2editor.data_root()
    except Exception:
        pass
    root = Path(root) if root else Path.home() / 'h1z1-devhub-data'
    return root / 'projects' / 'seasons' / 'christmas.json'


class PracticeSeason(sb.SeasonBuild):
    """season_build.SeasonBuild aimed at PracticeZone on the Steam client."""
    zone = ZONE
    lighting_source = 'Lighting.txt'

    def __init__(self, steam, client):
        self.steam, self.client = Path(steam), Path(client)
        super().__init__(Packs(self.steam), self.client / 'PreviewAssets', self.client / 'season',
                         HERE)
        self.out = self.client / 'season'
        self.record = self.out / 'manifest.json'
        self.renames = {}
        objects = self.zone_objects()
        xs = [i['pos'] for o in objects for i in o['instances']]
        cx = (min(p[0] for p in xs) + max(p[0] for p in xs)) / 2
        cz = (min(p[2] for p in xs) + max(p[2] for p in xs)) / 2
        span = max(max(p[0] for p in xs) - min(p[0] for p in xs), max(p[2] for p in xs) - min(p[2] for p in xs))
        self.map_centre, self.map_radius = (cx, 0.0, cz), span * 0.75 + 200

    # every read comes from Steam's own packs, never from the rebuilt PreviewAssets copies
    def stock(self, name):
        row = self.packs.find(name)
        if row is None:
            raise ValueError(f'{name} is not in the Steam client')
        return self.packs.read(name)

    def zone_bytes(self):
        if getattr(self, '_zone', None) is None:
            self._zone = self.stock(f'{ZONE}.zone')
        return self._zone

    def zone_decoded(self):
        if getattr(self, '_decoded', None) is None:
            import pack2formats
            self._decoded = pack2formats.decode_zone(self.zone_bytes())
        return self._decoded

    def zone_objects(self):
        return self.zone_decoded().get('objects', [])

    def zone_ecos(self):
        return self.zone_decoded().get('ecos', [])

    def rename(self, name):
        """A new asset name of the same length (so the zone file keeps every offset)."""
        if name in self.renames:
            return self.renames[name]
        swaps = {'z2_': 'xm_', 'Z2_': 'XM_', 'z_': 'x_', 'Z_': 'X_'}
        candidates = [swaps[p] + name[len(p):] for p in swaps if name.startswith(p)]
        candidates += [a + b + name[2:] for a in 'XQJ' for b in 'mnq']
        for new in candidates:
            if len(new) == len(name) and self.packs.find(new) is None and new not in self.renames.values():
                self.renames[name] = new
                return new
        raise ValueError(f'no free same-length name for {name}')

    def ground_textures(self):
        """The theme's ground (season_build.ground_plan) under new same-length names."""
        snow_c = snow_s = None
        files, notes = {}, []
        for step in sb.ground_plan(self.zone_ecos(), self.theme, *self.ground_style()):
            cnx, sbny, name = step['cnx'], step['sbny'], step['name']
            if cnx in self.renames:
                continue
            if step['mode'] == 'snow':
                if snow_c is None:
                    snow_c, snow_s = (self.stock(n) for n in sb.SNOW_TEXTURE)
                files[self.rename(cnx)] = snow_c
                if sbny and sbny.lower() != sb.SNOW_TEXTURE[1]:
                    files[self.rename(sbny)] = snow_s
                notes.append(f'{name}: snow')
                continue
            try:
                files[self.rename(cnx)] = sb.frost_dxt5(self.stock(cnx), step['amount'], snow=step['colour'],
                                                        detail=step['detail'])
                notes.append(f"{name}: {step['mode']} {round(step['amount'] * 100)}%")
            except ValueError as error:
                notes.append(f'{name}: left as is ({error})')
        return files, notes

    def theme_colour(self):
        """What frosting means for this theme: snow white, or Halloween's dead-leaf orange."""
        return (0.93, 0.955, 1.0) if self.theme == 'christmas' else sb.AUTUMN_FLORA

    def flora_textures(self):
        d = self.zone_decoded()
        o = d['offsets']
        section = self.zone_bytes()[o['floras']:o['invisible_walls']]
        used = {m.decode() for m in re.findall(rb'[\x20-\x7e]{4,}', section) if m.lower().endswith(b'.dds')}
        out = {}
        for name in sorted(used):
            amount = sb.FLORA_FROST.get(name, 0.45 if 'rock' in name.lower() else 0.85)
            if name.lower() == 'default.dds' or (self.theme != 'christmas' and 'rock' in name.lower()):
                continue
            if self.theme != 'christmas':
                amount *= 0.75
            try:
                out[self.rename(name)] = sb.frost_dxt5(self.stock(name), amount, snow=self.theme_colour(), detail=0.25)
            except ValueError:
                continue
        return out

    def renamed_zone(self):
        """PracticeZone.zone with its ground-type and flora texture names swapped for the
        snowy copies. Only the eco and flora sections are touched, and only whole
        NUL-terminated names; every replacement has the same length."""
        raw = bytearray(self.zone_bytes())
        o = self.zone_decoded()['offsets']
        lo, hi = o['ecos'], o['invisible_walls']
        region = bytes(raw[lo:hi])
        count = 0
        for old, new in self.renames.items():
            pattern = re.compile(rb'(?<![\x21-\x7e])' + re.escape(old.encode('latin-1')) + rb'\x00')
            region, n = pattern.subn(new.encode('latin-1') + b'\x00', region)
            count += n
        if len(region) != hi - lo:
            raise AssertionError('zone section length changed')
        raw[lo:hi] = region
        import pack2formats
        check = pack2formats.decode_zone(bytes(raw))
        if len(check.get('objects', [])) != len(self.zone_objects()):
            raise AssertionError('the renamed zone no longer decodes the same objects')
        return bytes(raw), count

    # ------------------------------------------------------------ buildings, trees, far ground, night
    def actor_outline(self, actor):
        """(x0, z0, x1, z1, eave height, top) of an actor's mesh in its own space, or None.
        The eave is the highest point within 0.6 m of the footprint's edge, so a string hangs
        where a sloped roof meets the walls rather than floating at the ridge height."""
        cache = self.__dict__.setdefault('_outlines', {})
        if actor in cache:
            return cache[actor]
        cache[actor] = None
        try:
            import xml.etree.ElementTree as ET
            from asset_studio.dme import Model, Layouts
            if not hasattr(self, '_layouts'):
                self._layouts = Layouts(self.packs.read('materials_3.xml'))
            root = ET.fromstring(self.packs.read(actor))
            lods = [lod.get('fileName') for lod in root.findall('./Lods/Lod') if lod.get('fileName')]
            base = root.find('Base')
            mesh = next((f for f in reversed(lods) if self.packs.find(f)), None) or (base.get('fileName') if base is not None else None)
            if not mesh or not self.packs.find(mesh):
                return None
            pts = [p for m in Model(self.packs.read(mesh), self._layouts).meshes for p in m.positions]
        except Exception:
            return None
        if len(pts) < 8:
            return None
        xs, ys, zs = [p[0] for p in pts], [p[1] for p in pts], [p[2] for p in pts]
        x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
        edge = [p[1] for p in pts if min(p[0] - x0, x1 - p[0], p[2] - z0, z1 - p[2]) <= 0.6]
        cache[actor] = (x0, z0, x1, z1, max(edge) if edge else max(ys), max(ys))
        return cache[actor]

    def building_decor(self, scheme='multi', limit=900, light_every=6):
        """Light strings round the eaves of every building (big enough to be one): the four
        edges of its footprint at eave height, turned with the instance. Nothing on streets."""
        out, buildings = [], 0
        for obj in self.zone_objects():
            actor = obj['actor']
            if '_structures_' not in actor.lower() or BUILDING_SKIP.search(actor):
                continue
            box = self.actor_outline(actor)
            if not box:
                continue
            x0, z0, x1, z1, eave, top = box
            if x1 - x0 < 5 or z1 - z0 < 5 or eave < 3:
                continue
            for inst in obj['instances']:
                px, py, pz = inst['pos'][:3]
                yaw = (inst.get('rot') or [0, 0, 0])[0]
                sx, sy, sz = (inst.get('scale') or [1, 1, 1])[:3]
                if max(sx, sy, sz) > 3 or min(sx, sy, sz) <= 0:      # invisible walls and the like
                    continue
                cy, sn = math.cos(yaw), math.sin(yaw)
                y = py + (eave + 0.15) * sy

                def world(x, z):
                    x, z = x * sx, z * sz
                    return [round(px + cy * x + sn * z, 2), round(y, 2), round(pz - sn * x + cy * z, 2)]
                corners = [world(x0, z0), world(x1, z0), world(x1, z1), world(x0, z1)]
                for i in range(4):
                    out.append({'kind': 'string', 'a': corners[i], 'b': corners[(i + 1) % 4], 'sag': 0.0, 'spacing': 1.1,
                                'colour': scheme, 'twinkle': True, 'light': i == 0 and buildings % light_every == 0,
                                'auto': 'buildings'})
                buildings += 1
                if len(out) >= limit:
                    return out, buildings
        return out, buildings

    def tree_files(self):
        """Snow on the SpeedTree trees (they are not zone objects: TreeStateMappings.txt names
        each tree's .srt, and the .srt names its textures). Every colour map - leaves, needles,
        bark, and the far billboards - is frosted under a new same-length name, each .srt is
        copied under a new name with those texture names swapped, and TreeStateMappings.txt
        points at the copies. Stock trees and textures are untouched; this is global (the
        menu's trees are frosted too) because tree models are not chosen per zone."""
        table = self.stock('TreeStateMappings.txt').decode('latin-1')
        files, notes, frosted = {}, [], {}
        rows = table.split('\n')
        header = rows[0].lstrip('#*').rstrip('\r').split('^')
        col = header.index('FILENAME')
        for i, line in enumerate(rows[1:], 1):
            fields = line.rstrip('\r').split('^')
            if len(fields) <= col or not fields[col].lower().endswith('.srt'):
                continue
            path = fields[col]
            base = re.split(r'[\\/]', path)[-1]
            if not self.packs.find(base):
                notes.append(f'{base}: not in the client')
                continue
            srt = self.stock(base)
            for tex in dict.fromkeys(m.decode('latin-1') for m in re.findall(rb'[\w\-]+\.dds', srt)):
                if TREE_NOT_COLOUR.search(tex) or not self.packs.find(tex):
                    continue
                if tex not in frosted:
                    low = tex.lower()
                    amount = 0.35 if 'bark' in low else 0.3 if 'boulder' in low else 0.6
                    if self.theme != 'christmas':
                        if 'bark' in low or 'boulder' in low:
                            continue
                        amount = 0.5
                    try:
                        new = self.rename(tex)
                        files[new] = frost_dxt(self.stock(tex), amount, snow=self.theme_colour(), detail=0.3)
                        frosted[tex] = new
                    except ValueError as error:
                        notes.append(f'{tex}: left green ({error})')
                        continue
                pattern = re.compile(rb'(?<![\w\-])' + re.escape(tex.encode('latin-1')) + rb'(?![\w\-])')
                srt = pattern.sub(frosted[tex].encode('latin-1'), srt)
            new_srt = self.rename(base)
            files[new_srt] = srt
            fields[col] = path[:len(path) - len(base)] + new_srt
            rows[i] = '^'.join(fields) + ('\r' if line.endswith('\r') else '')
        files['TreeStateMappings.txt'] = '\n'.join(rows).encode('latin-1')
        return files, {'trees': sum(1 for n in files if n.lower().endswith('.srt')), 'tree_textures': len(frosted),
                       'notes': notes}

    def moonlit_lighting(self, mood=None):
        """Lighting.txt with a moonlit night: the moon, the moon-lit ambient and the sky raised
        in the Twilight and Night sections (the combat zone's 21:00 falls between them). The
        day sections - the menu's 1 pm - are unchanged."""
        # The theme's moon colours (the night only: the day sections are the menu's 1 pm)
        text = sb.apply_mood(self.stock('Lighting.txt').decode('latin-1'), mood, sections=('Night', 'Twilight'))
        # The moon's LIGHT (MoonBrightness) and the ambient are raised; the moon DISC is not. A bright
        # disc (MoonSatelliteBrightness, stock 3.7, was 6.0 here) drives the auto-exposure: looking at
        # the moon stopped the iris down and blacked the scene out (seen in game 2026-09-25). So the disc
        # is dimmer than stock and the night's iris may close at most to EV 2.0 (stock 4.2).
        values = {'Night': {'MoonBrightness': 6.5, 'DirAmbientBrightness': 6.0, 'SkyBrightness': 4.0,
                            'MoonSatelliteBrightness': 1.8, 'EvComp': 3.0, 'IrisClampHigh': 2.0, 'PostBloom': 0.12},
                  'Twilight': {'MoonBrightness': 6.0, 'DirAmbientBrightness': 5.5, 'MoonSatelliteBrightness': 2.4,
                               'IrisClampHigh': 3.0}}
        for section, changes in values.items():
            m = re.search(r'(\[' + section + r'\]\r?\n)(.*?)(?=\r?\n\[|\Z)', text, re.S)
            body = m.group(2)
            for key, value in changes.items():
                body, n = re.subn(r'(?m)^(' + key + r'\s*=\s*)[-\d.]+', lambda mm, v=value: mm.group(1) + f'{v}', body)
                if n != 1:
                    raise ValueError(f'Lighting.txt [{section}] has no single {key}')
            text = text[:m.start(2)] + body + text[m.end(2):]
        return text.encode('latin-1')

    def far_ground_files(self, amount=0.85):
        """Snow to the horizon: the baked far-ground colour maps (.ctg_pc at LOD 1 and up, eight
        512 px maps each, the even ones colour) frosted, per zone pack. Near the player the
        ground types already point at snow. Written back as stored LZHAM blocks (raw blocks
        are part of the format; no re-compression)."""
        from lzham.container import read_container, write_container, ctg_textures
        by_pack, count = {}, 0
        for pack in sorted(self.steam.glob(f'{ZONE}_x64_*.pack2')):
            for name in self.pack_names(pack):
                m = re.match(re.escape(ZONE) + r'_-?\d+_-?\d+_(\d)\.ctg_pc$', name)
                if not m or m.group(1) == '0':
                    continue
                c = read_container(self.stock(name))
                payload = bytearray()
                for i, tex in enumerate(ctg_textures(c.decode())):
                    if i % 2 == 0:
                        tex = frost_dxt(tex, amount if self.theme == 'christmas' else 0.35, snow=self.theme_colour(),
                                        detail=0.3)
                    payload += struct.pack('<I', len(tex)) + tex
                by_pack.setdefault(pack.name, {})[name] = write_container(c.magic, c.version, bytes(payload), compress=False)
                count += 1
        return by_pack, count

    def pack_names(self, pack):
        header, rows = index(pack)
        nl = name_hash('{NAMELIST}')
        row = next((r for r in rows if r[0] == nl), None)
        return [n.strip() for n in decode(stored(pack, row)).decode('latin-1').split('\n') if n.strip()] if row else []

    # ------------------------------------------------------------ build / install
    def build_files(self, project):
        self.renames = {}
        files, _server, report, project = self.build(project)
        if project['snow']['ground'] or self.theme == 'christmas':
            trees, tree_report = self.tree_files()
            files.update(trees)
            report.update(tree_report)
        files['Lighting.txt'] = self.moonlit_lighting(project['lighting'].get('mood'))
        zone, count = self.renamed_zone()
        report['zone_names_swapped'] = count
        props = [d for d in project['decor'] if d.get('kind') == 'prop']
        if props:
            baked, rename = self.baked_props(props)      # tint-driven props (the pumpkin bag) baked
            files.update(baked)
            zone = self.zone_with_props(zone, props, rename)
        report['renames'] = dict(self.renames)
        return files, zone, report

    def write(self, project, install=False):
        files, zone, report = self.build_files(project)
        # only an install writes where patch-preview-assets looks (season/data_x64_0); a plain
        # build goes to season/preview so the next skins rebuild cannot pick it up by accident
        data = self.out / ('data_x64_0' if install else 'preview')
        if data.exists():
            shutil.rmtree(data)
        data.mkdir(parents=True)
        for name, content in files.items():
            (data / name).write_bytes(content)
        (data.parent / f'{ZONE}.{"installed" if install else "preview"}.zone').write_bytes(zone)
        result = {'files': len(files), 'report': {k: v for k, v in report.items() if k != 'renames'},
                  'renames': report['renames'], 'built': str(self.out), 'installed': None}
        (self.out / 'build.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
        if install:
            # OFF by default: the frosted far-ground tiles, written as stored LZHAM blocks, never
            # load in the game (2026-09-25: "Bubble not ready, Lod:1 TilesRequested:49
            # TilesRecieved:0" - an endless loading screen into the combat zone). Our decoder reads
            # them; the game's does not. Z1BR_SEASON_FAR_GROUND=1 re-enables them for testing.
            far, tiles = self.far_ground_files() if os.environ.get('Z1BR_SEASON_FAR_GROUND') == '1' else ({}, 0)
            result['report']['far_ground_tiles'] = tiles
            result['installed'] = self.install_zone_packs(zone, far)
            result['apply'] = apply_to_client()
            self.write_project(project)
        return result

    def write_project(self, project):
        """<client>/season/project.json: the installed version, which world1315.cjs seasonFor()
        reads for the combat zone's theme, weather and clock (weather/time in its own terms)."""
        p = sb.SeasonBuild.normalise(dict(project, target='combat'))
        s, hours = p['snow'], p['lighting']['time']
        p['weather'] = {'temperature': s['end_temp'], 'fog': s['fog'], 'overcast': s['overcast'], 'wind': s['wind']}
        p['time'] = f'{int(hours):02d}:{int(round(hours % 1 * 60)) % 60:02d}'
        (self.out / 'project.json').write_text(json.dumps(p, indent=1), encoding='utf-8')

    def install_zone_packs(self, zone, far):
        """PreviewAssets/PracticeZone_x64_N.pack2 as independent copies of Steam's: pack 0 with
        the renamed zone file, every pack with its frosted far-ground tiles. Steam's packs (and
        the hard links' target) are never written; each copy replaces its hard link and is
        listed in PreviewAssets/season-packs.json so patch-preview-assets accepts it."""
        changes = {ZONE_PACK: {f'{ZONE}.zone': zone}}
        for pack, files in far.items():
            changes.setdefault(pack, {}).update(files)
        overlay = self.client / 'PreviewAssets'
        listed = self.season_packs()
        written = []
        for pack, files in sorted(changes.items()):
            source = self.steam / pack
            target, tmp = overlay / pack, overlay / (pack + '.season.tmp')
            header, rows = index(source)
            by_key = {name_hash(n): data for n, data in files.items()}
            missing = set(by_key) - {r[0] for r in rows}
            if missing:
                raise ValueError(f'{len(missing)} season file(s) are not in {pack}')
            with tmp.open('wb') as f:
                f.write(header)
                new_rows = []
                for row in rows:
                    k, _, _, flags, crc = row
                    raw = stored(source, row)
                    if k in by_key:
                        data = by_key[k]
                        if raw[:4] == b'\xa1\xb2\xc3\xd4':      # keep the stock file's zlib wrapping
                            raw = b'\xa1\xb2\xc3\xd4' + struct.pack('>I', len(data)) + zlib.compress(data, 9)
                        else:
                            raw = data
                        crc = zlib.crc32(raw) & 0xFFFFFFFF
                    f.write(b'\0' * (-f.tell() % 256))
                    new_rows.append((k, f.tell(), len(raw), flags, crc))
                    f.write(raw)
                f.write(b'\0' * (-f.tell() % 256))
                at = f.tell()
                for row in sorted(new_rows):
                    f.write(struct.pack('<QQQII', *row))
                f.write(b'\0' * (-f.tell() % 256))
                length = f.tell()
                f.seek(8)
                f.write(struct.pack('<QQ', length, at))
                f.seek(4)
                f.write(struct.pack('<I', len(new_rows)))
            verified = {r[0]: r for r in index(tmp)[1]}
            for row in rows:
                raw = stored(tmp, verified[row[0]])
                if row[0] in by_key:
                    assert decode(raw) == by_key[row[0]], 'a season file did not read back'
                else:
                    assert raw == stored(source, row), 'an unrelated asset changed'
            if target.exists():
                target.unlink()                     # the hard link goes; Steam's file is untouched
            os.replace(tmp, target)
            listed[pack] = {'source': str(source), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
                            'why': 'Christmas: ' + ('the zone file points at snowy ground and grass; ' if pack == ZONE_PACK else '')
                                   + f'{sum(1 for n in files if n.endswith(".ctg_pc"))} far-ground tiles frosted'}
            written.append(pack)
        # a zone pack an earlier install rebuilt but this one leaves alone goes back to Steam's
        for pack in [n for n in listed if n.startswith(ZONE + '_x64_') and n not in changes]:
            target = overlay / pack
            if target.exists():
                target.unlink()
            os.link(self.steam / pack, target)
            listed.pop(pack)
        (overlay / 'season-packs.json').write_text(json.dumps(listed, indent=1), encoding='utf-8')
        rec = {'zone_pack': str(overlay / ZONE_PACK), 'zone_packs': written, 'data_files': str(self.out / 'data_x64_0'),
               'installed_at': datetime.datetime.now().isoformat(timespec='seconds')}
        self.record.write_text(json.dumps(rec, indent=1), encoding='utf-8')
        return rec

    def season_packs(self):
        try:
            return json.loads((self.client / 'PreviewAssets' / 'season-packs.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return {}

    def status(self):
        listed = self.season_packs()
        try:
            installed = json.loads((self.out / 'project.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            installed = {}
        return {'installed': ZONE_PACK in listed and (self.client / 'PreviewAssets' / ZONE_PACK).is_file()
                and (self.out / 'data_x64_0').is_dir(), 'client': str(self.client),
                'version': installed.get('name'), 'theme': installed.get('theme')}

    def uninstall(self, apply=True):
        overlay = self.client / 'PreviewAssets'
        removed = []
        if (self.out / 'project.json').exists():
            (self.out / 'project.json').unlink()
            removed.append(str(self.out / 'project.json'))
        if (self.out / 'data_x64_0').exists():
            shutil.rmtree(self.out / 'data_x64_0')
            removed.append(str(self.out / 'data_x64_0'))
        listed = self.season_packs()
        for pack in [n for n in listed if n.startswith(ZONE + '_x64_')]:
            target = overlay / pack
            if target.exists():
                target.unlink()
            os.link(self.steam / pack, target)        # back to a hard link to Steam's pack
            listed.pop(pack)
            removed.append(str(target) + ' (hard link restored)')
        (overlay / 'season-packs.json').write_text(json.dumps(listed, indent=1), encoding='utf-8')
        self.record.unlink(missing_ok=True)
        result = {'removed': removed}
        if apply:
            result['apply'] = apply_to_client()
        return result


def apply_to_client():
    """Rebuild PreviewAssets/data_x64_0.pack2 with the season files (and the skins, as
    always). The game must be closed."""
    run = subprocess.run([sys.executable, str(HUB / 'z1br_new' / 'setup_client.py'), '--skins-only'],
                         cwd=str(HUB), capture_output=True, text=True)
    tail = (run.stdout + run.stderr).strip().splitlines()[-6:]
    if run.returncode:
        raise RuntimeError('setup_client --skins-only failed:\n' + '\n'.join(tail))
    return tail


def christmas_project(season, project):
    """The season project as PracticeZone uses it (the command line and the hub's season tab
    both build from this; the name stays for the hub's older route). Decorations placed by
    hand in the Terrain tool (and props) are kept; the automatic ones come from the zone
    itself, as the project's `auto` switches say. Lights on buildings only (user, 2026-09-25):
    the street garlands, lit trees and town cones hung in the air where their props had not
    streamed in. Campfires and fireworks stay. Bulbs and real lights are dimmer than the Z2
    defaults. Halloween's lights take its orange/purple/green scheme."""
    project = sb.SeasonBuild.normalise(dict(project or {}, target='combat'))
    auto = project['auto']
    scheme = sb.THEMES[project['theme']]['scheme']
    options = {'streets': False, 'trees': False, 'towns': False, 'fences': False, 'campfires': auto['campfires'],
               'fireworks': auto['fireworks'], 'max': 800, 'scheme': scheme}
    hand = [d for d in project['decor'] if not d.get('auto')]
    buildings = season.building_decor(scheme=scheme)[0] if auto['buildings'] else []
    project['decor'] = hand + buildings + sb.auto_decorate(season.zone_objects(), options)
    project['lights'] = dict(project['lights'], brightness=min(project['lights']['brightness'], 0.35))
    return project


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--build', action='store_true')
    g.add_argument('--install', action='store_true')
    g.add_argument('--uninstall', action='store_true')
    g.add_argument('--status', action='store_true')
    ap.add_argument('--project', type=Path, help='a Christmas project json (default: the hub\'s saved one)')
    a = ap.parse_args()
    season = PracticeSeason(steam_assets(), client_dir())
    if a.status:
        print(json.dumps(season.status(), indent=1))
        return
    if a.uninstall:
        print(json.dumps(season.uninstall(), indent=1))
        return
    path = a.project or project_path()
    project = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    # Z2 decorations mean nothing here: decorate PracticeZone from its own lamps and campfires
    result = season.write(christmas_project(season, project), install=a.install)
    print(json.dumps({k: v for k, v in result.items() if k != 'renames'}, indent=1))


if __name__ == '__main__':
    main()
