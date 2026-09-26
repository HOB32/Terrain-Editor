"""Shared source catalogue and same-process Asset Studio integration."""
import base64
import hashlib
from functools import lru_cache
import json
from pathlib import Path
import re
import secrets
import shutil
import struct
import threading
import time
from urllib.parse import urlencode

from asset_studio.studio import Studio
from asset_studio.catalog import DEFAULT_SERVER_DATA, table
from asset_studio.source_export import extract, SEMANTICS
from asset_studio.packs import basename, name_hash
from asset_studio.packs1 import Packs1
from skin_transfer import TransferEngine, resolve_textures
from asset_ripper import Ripper
from native_import import NativeImports, mesh_textures
import steam_paths


class TransferCancelled(Exception):
    """A transfer job the page no longer wants (another one was started)."""


def normalize_effect(skin, effects):
    params = dict(skin.get('params', {}))
    notes = []
    template = next((e for e in effects if e['name'] == skin.get('template_effect')), None)
    if template and template.get('effect_name', '').lower() == 'multiscroll':
        defaults = {p['name']: p['value'] for p in template['params']}
        from skin_finish import STOCK_ONLY
        restored = []
        for key in STOCK_ONLY:
            if key in params and key in defaults:
                if params[key] != defaults[key]:restored.append(key)
                params.pop(key)
        if restored:
            notes.append('Restored stock effect geometry/opacity controls that the old editor did not preview: '+', '.join(restored)+'.')
        size = float(params.get('meshSize', defaults.get('meshSize', 0)))
        if not 0 <= size <= 0.002:
            params['meshSize'] = '0.001500'
            notes.append('Replaced model-length shell expansion with the verified 1.5 mm local surface offset.')
        # Preserve artistic settings generally; use the measured local Lightning Magnum correction only for its prototype/template.
        if str(skin.get('base_item')) == '1718' and skin.get('template_effect') == 'Skin_Season02_Electricity_Tier02_GoldPlatinum':
            params.setdefault('meshSize', '0.001500')
            for key, cap in [('brightness1', 25), ('brightness2', 18)]:
                if float(params.get(key, defaults.get(key, 0))) > cap:
                    params[key] = f'{cap:.6f}'
            params['maskTexture'] = 'White_Mask.dds'
            params['maskScaleOffset'] = '0.000000 0.000000 0.000000 0.000000'
    return params, notes


# Asset Studio runs once per game build. AS1 is the installed client; the rest
# are .pack builds, each pointed at its own Resources/Assets. A studio whose
# folder is missing simply says so instead of holding up the rest of the hub.
DEPOTS = {
    '/studio2': {'label': 'AS2 · KotK console depot', 'flag': 'ps3_assets',
                 'default': Path(steam_paths.find_assets(steam_paths.KOTK_DEPOT)
                                 or r'C:/Program Files (x86)/Steam/steamapps/content/app_433850/depot_433851/Resources/Assets')},
    '/studio3': {'label': 'AS3 · Just Survive', 'flag': 'js_assets',
                 'default': Path(steam_paths.find_assets(steam_paths.JUST_SURVIVE)
                                 or r'C:/Program Files (x86)/Steam/steamapps/common/Just Survive/Resources/Assets')},
}
STUDIOS = ('/studio', *DEPOTS)


class _CodeStamp:
    """What the running process loaded, against what is on disk right now.

    The page is read from disk on every request but the Python is not: it is
    whatever the process imported at start-up. Editing the tool and reloading the
    browser therefore gives a NEW page talking to an OLD server, which fails in
    ways that look like the feature is broken rather than like the server is
    stale - a new page asking for something the old server does not send. Worse,
    the launcher attaches to an already-running hub instead of replacing it, so
    "restart it" does nothing. So the server compares the two and says so.
    """

    SOURCES = ('pack2editor.py', 'skinmaker.py', 'asset_bridge.py', 'skin_transfer.py',
               'asset_ripper.py', 'native_import.py', 'weapon_catalog.py', 'pack1tool.py', 'pack2tool.py',
               'asset_studio/catalog.py', 'asset_studio/dme.py', 'asset_studio/textures.py',
               'lzham/lzdecomp.py', 'lzham/symbol_codec.py', 'lzham/prefix_coding.py', 'lzham/models.py',
               'lzham/__init__.py', 'lzham/fastdecomp.py', 'lzham/lzcomp.py', 'lzham/container.py', 'lzham/batch.py',
               'terrain.py', 'terrain_api.py',
               'pack2formats.py', 'server_allowlist.py',
               'asset_studio/paintmask.py', 'asset_studio/motion.py', 'asset_studio/studio.py',
               'asset_studio/transfer.py', 'asset_studio/source_export.py', 'asset_studio/packs.py',
               'steam_paths.py', 'public_api.py', 'zone_build.py', 'skin_layers.py','weapon_mesh.py', 'asset_studio/tint_projection.py', 'asset_studio/native_textures.py', 'asset_studio/appearance.py', 'asset_studio/localization.py', 'skin_finish.py', 'season_build.py', 'pack_slots.py',
               'codex/api.py', 'codex/db.py', 'codex/build.py', 'codex/importers.py', 'codex/knowledge.py',
               'codex/packets.py', 'codex/gameplay.py')

    def __init__(self, root):
        self.root = Path(root)
        self.loaded = self.current()

    def current(self):
        digest = hashlib.sha256()
        for name in self.SOURCES:
            try:
                digest.update(self.root.joinpath(name).read_bytes())
            except OSError:
                digest.update(b'<missing>')
        return digest.hexdigest()[:12]


code_stamp = _CodeStamp(Path(__file__).resolve().parent)


class AssetBridge:
    def __init__(self, state, skins, root, data=None):
        # `root` is where the code and its pages live; `data` is where this
        # installation keeps what it produces. They were one directory, which
        # put gigabytes of extraction snapshots on the system drive beside the
        # source. Pages are still read from `root` so editing them takes effect
        # without moving anything.
        self.state, self.skins, self.root = state, skins, Path(root)
        self.data = Path(data or root)
        self.server_data = DEFAULT_SERVER_DATA
        self.depot_roots = {base: row['default'] for base, row in DEPOTS.items()}
        self._studio = None
        self._depots = {}
        # so a build can open a depot studio without the browser having visited it
        self.skins.open_depot = self.depot_studio
        self.skins.depot_bases = tuple(DEPOTS)
        self.lock = threading.RLock()
        self.transfer = TransferEngine(self)
        self._ripper = Ripper(self.root, data_dir=self.data)
        self.imports = NativeImports(self)
        try:
            saved = json.loads((self.data/'projects'/'asset-sources.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            saved = {}
        # A folder chosen on another PC (another drive letter) must not replace
        # what Steam says is installed here; it is kept only while it exists.
        for key, value in saved.items():
            if key in self.depot_roots and Path(value).is_dir():
                self.depot_roots[key] = Path(value)
            elif key == 'server_data' and Path(value).is_dir():
                self.server_data = Path(value)

    def save_sources(self):
        path = self.data/'projects'/'asset-sources.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps({**{k: str(v) for k, v in self.depot_roots.items()},
                                   'server_data': str(self.server_data)}, indent=2), encoding='utf-8')
        tmp.replace(path)

    def studio(self):
        with self.lock:
            source = Path(self.skins.assets_dir()).resolve()
            if self._studio is None or self._studio.packs.root != source:
                self._studio = Studio(source, self.data/'projects'/'asset-studio', self.server_data,
                                      exclude=('zz_custom_skins_x64_0.pack2',))
                self.skins.source_studio = self._studio
                self.skins._tables = self.skins._index = self.skins._actors = None
                self.skins._weapon_catalog = None
            return self._studio

    def depot_studio(self, base):
        """Asset Studio over one .pack build.

        The same catalogue, model reader and exporter as AS1; only the container
        differs. External appearance records must match this source's item
        identity and exact model filename. Reused numeric IDs alone never
        establish a link between different builds.
        """
        if base not in DEPOTS:
            raise ValueError(f'Unknown studio {base}')
        with self.lock:
            root = Path(self.depot_roots[base]).resolve()
            if not root.is_dir():
                raise ValueError(f'{DEPOTS[base]["label"]} has no folder at {root}. Start the hub with '
                                 f'--{DEPOTS[base]["flag"].replace("_", "-")} pointing at its Resources/Assets.')
            existing = self._depots.get(base)
            if existing is None or existing.packs.root != root:
                existing = Studio(root, self.data/'projects'/f'asset-studio-{base.strip("/")}',
                                  server_data=self.server_data, reader=Packs1, strict_appearances=True)
                self._depots[base] = existing
            existing.texture_fallback = self.studio().packs
            # Skin Maker needs them too: a draft built from one of these models
            # carries that model's own files into the overlay pack.
            self.skins.depots[base.strip('/')] = existing
            return existing

    def studio_for(self, base):
        return self.studio() if base == '/studio' else self.depot_studio(base)

    def local(self, handler, mutation=False):
        hosts = {f'127.0.0.1:{handler.server.server_port}', f'localhost:{handler.server.server_port}'}
        if handler.headers.get('Host') not in hosts or handler.headers.get('Origin') not in (None, *('http://'+h for h in hosts)):
            raise ValueError('Local same-origin access only')
        if mutation and not secrets.compare_digest(handler.headers.get('X-Studio-Token', ''), self.studio().token):
            raise ValueError('Open Asset Studio before creating its projects')

    def public_api(self):
        if getattr(self, '_public', None) is None:
            from public_api import PublicAPI
            self._public = PublicAPI(self)
        return self._public

    def options(self, h, path):
        """CORS preflight: only the public map viewer's read-only routes answer."""
        return self.public_api().options(h, path)

    def get(self, h, path, q):
        if path.startswith('/api/public/'):
            # the public map viewer reads the visitor's own client from here (public_api.py)
            return self.public_api().get(h, path, q)
        if path in ('/skin-studio.js','/skin-studio.css','/skin-decal.js','/skin-workspace.js','/ui.css','/ui-shell.js','/ui-frame.css','/skin-anim-layers.js','/skin-texture-layers.js','/skin-layer-fx.js'):
            self.local(h)
            h._send(200,(self.root/path[1:]).read_bytes(),'text/javascript; charset=utf-8' if path.endswith('.js') else 'text/css; charset=utf-8')
            return True
        if path == '/api/skin/donor-obj':
            self.local(h)
            from asset_studio.dme import obj_export
            studio=self.imports.studio(q.get('source','client'))
            _,_,model,_=studio.model(q['actor'])
            h._send(200,obj_export(model).encode(),'text/plain',{'Content-Disposition':'attachment; filename="weapon-donor.obj"'})
            return True
        if path in ('/terrain/', '/terrain/app.js', '/terrain/area.js', '/terrain/season.js'):
            self.local(h)
            name, content_type = {'/terrain/': ('terrain.html', 'text/html; charset=utf-8'),
                                  '/terrain/app.js': ('terrain.js', 'text/javascript; charset=utf-8'),
                                  '/terrain/area.js': ('terrain-area.js', 'text/javascript; charset=utf-8'),
                                  '/terrain/season.js': ('terrain-season.js', 'text/javascript; charset=utf-8')}[path]
            h._send(200, (self.root/name).read_bytes(), content_type)
            return True
        if path == '/codex/':
            self.local(h)
            h._send(200, (self.root/'codex'/'codex.html').read_bytes(), 'text/html; charset=utf-8')
            return True
        if path.startswith('/api/codex/'):
            # the game codex (codex/): packets, tables, ids, addresses, notes - read-only queries
            self.local(h)
            from codex import api as codex_api
            endpoint = path.removeprefix('/api/codex/')
            try:
                h._send(200, codex_api.GET[endpoint](q))
            except KeyError as error:
                h._send(404 if endpoint not in codex_api.GET else 400, {'error': f'missing {error}'})
            except ValueError as error:
                h._send(400, {'error': str(error)})
            return True
        if path.startswith('/api/terrain/'):
            self.local(h)
            endpoint = path.removeprefix('/api/terrain/')
            try:
                if endpoint == 'games':
                    h._send(200, self.terrain_games())
                    return True
                if endpoint == 'game':
                    self.terrain_game = q.get('set') if q.get('set') in ('steam', 'kotk') else 'steam'
                    h._send(200, self.terrain_games())
                    return True
                if endpoint == 'builds':
                    h._send(200, {'builds': self.zone_builds()})
                    return True
                if endpoint == 'season':
                    h._send(200, self.season_info(q))
                    return True
                t = self.terrain()
                if endpoint == 'zones':
                    h._send(200, {'zones': t.zones()})
                elif endpoint == 'overview':
                    h._send(200, t.overview(q.get('zone', 'Z1')))
                elif endpoint == 'chunk':
                    h._send(200, t.chunk(q['name'], q.get('detail', 'medium')))
                elif endpoint == 'objects':
                    h._send(200, t.objects(q.get('zone', 'Z1'), *(float(q[k]) for k in ('x0', 'z0', 'x1', 'z1'))))
                elif endpoint == 'palette':
                    h._send(200, t.palette(q.get('zone', 'Z1')))
                elif endpoint == 'layers':
                    h._send(200, {'layers': t.layers(q.get('zone', 'Z1'))})
                elif endpoint == 'markers':
                    h._send(200, t.markers(q.get('zone', 'Z1'), *(float(q[k]) for k in ('x0', 'z0', 'x1', 'z1'))))
                elif endpoint == 'trees':
                    h._send(200, t.trees(q.get('zone', 'Z1'), *(float(q[k]) for k in ('x0', 'z0', 'x1', 'z1'))))
                elif endpoint == 'places':
                    h._send(200, t.places(q.get('zone', 'Z1')))
                elif endpoint == 'texture':
                    h._send(200, t.texture(q['name'], int(q.get('size', 256))), 'image/png')
                elif endpoint == 'actors':
                    h._send(200, {'actors': t.actors(q.get('zone', 'Z1'))})
                elif endpoint == 'rooms':
                    # the token lets this page save rooms; same-origin only, like /api/imports/options
                    h._send(200, {'rooms': self.rooms().list(), 'token': self.studio().token})
                elif endpoint == 'room':
                    h._send(200, self.rooms().get(q['name']))
                elif endpoint == 'areas':
                    h._send(200, {'areas': self.areas().list(), 'token': self.studio().token})
                elif endpoint == 'area':
                    h._send(200, self.areas().get(q['name']))
                elif endpoint == 'mesh':
                    h._send(200, t.mesh(q['actor'], q.get('far') == '1'))
                else:
                    h._send(404, {'error': 'Not found'})
            except (ValueError, KeyError) as error:
                h._send(400, {'error': str(error)})
            except Exception as error:   # a chunk this beta decoder cannot read yet
                h._send(500, {'error': f'{type(error).__name__}: {error}'})
            return True
        if path in ('/library/', '/library/app.js', '/library/style.css'):
            self.local(h)
            name, content_type = {'/library/': ('library.html', 'text/html; charset=utf-8'),
                                  '/library/app.js': ('library.js', 'text/javascript; charset=utf-8'),
                                  '/library/style.css': ('library.css', 'text/css; charset=utf-8')}[path]
            h._send(200, (self.root/name).read_bytes(), content_type)
            return True
        if path.startswith('/api/imports/'):
            self.local(h)
            endpoint = path.removeprefix('/api/imports/')
            source = q.get('source', 'studio3')
            if endpoint == 'sources':
                h._send(200, self.imports.sources())
            elif endpoint == 'options':
                # The library needs item choices, not hundreds of MB of saved
                # project textures. Keep its startup independent of Skin Maker.
                self.studio()
                h._send(200, {'weapons': self.skins.weapons(), 'studio_token': self.studio().token})
            elif endpoint == 'catalog':
                h._send(200, self.imports.catalog(source))
            elif endpoint == 'preview':
                h._send(200, self.imports.studio(source).payload(q['actor']))
            elif endpoint == 'texture-png':
                from asset_studio.native_textures import native_composite
                product = native_composite(self.imports.studio(source), q['actor'], int(q.get('mesh', 0)), maximum=None)
                h._send(200, product['png'], 'image/png',
                        {'Content-Disposition': 'attachment; filename="native-skin-colour.png"'})
            else:
                h._send(404, {'error': 'Not found'})
            return True
        if path == '/api/health':
            loaded, current = code_stamp.loaded, code_stamp.current()
            h._send(200, {'application': 'h1z1-devhub', 'version': '0.5-layer-studio', 'assetStudio': True,
                          'code': loaded, 'onDisk': current, 'stale': loaded != current})
            return True
        if path.startswith('/api/transfer/'):
            self.local(h)
            return self.transfer_get(h, path.removeprefix('/api/transfer/'), q)
        if path.startswith('/api/rip/'):
            self.local(h)
            return self.rip_get(h, path.removeprefix('/api/rip/'), q)
        base = next((b for b in STUDIOS if path == b or path.startswith(b+'/') or path.startswith('/api'+b+'/')), None)
        if base is None:
            return False
        self.local(h)
        if not path.startswith('/api'):
            file = path.removeprefix(base+'/').strip('/') if path not in (base, base+'/') else 'index.html'
            types = {'index.html': 'text/html; charset=utf-8', 'app.js': 'text/javascript; charset=utf-8',
                     'viewer.js': 'text/javascript; charset=utf-8', 'style.css': 'text/css; charset=utf-8', 'example.obj': 'text/plain'}
            if file not in types:
                h._send(404, {'error': 'Not found'})
            else:
                h._send(200, (self.root/'asset_studio'/'web'/file).read_bytes(), types[file])
            return True
        s = self.studio_for(base)
        endpoint = path.removeprefix('/api'+base+'/')
        if endpoint == 'catalog':
            h._send(200, {'models': s.catalog, 'assets': len(s.packs.entries), 'archives': s.packs.archive_count,
                         'audit': {k: v for k, v in s.asset_catalog.audit.items() if k != 'skippedMappings'},
                         'token': s.token, 'projects': str(s.projects),
                         'format': getattr(s.packs, 'format', 'pack2'), 'root': str(s.packs.root),
                         'label': DEPOTS.get(base, {}).get('label', 'AS1 · installed client')})
        elif endpoint == 'audit':
            h._send(200, s.asset_catalog.audit)
        elif endpoint == 'model':
            data = s.payload(q['id'], int(q.get('lod', 0)))
            if data.get('icon'):
                data['icon'] = data['icon'].replace('/api/', '/api'+base+'/')
            h._send(200, data)
        elif endpoint == 'texture':
            h._send(200, s.texture(q['name']), 'image/png')
        elif endpoint == 'textures':
            h._send(200, self.find_textures(s, q.get('q', ''), int(q.get('limit', 120))))
        elif endpoint == 'download':
            if not re.fullmatch('[0-9a-f]{16}', q.get('id', '')):
                raise ValueError('Invalid source package ID')
            h._send(200, (s.projects/q['id']/'project.zip').read_bytes(), 'application/zip',
                    {'Content-Disposition': 'attachment; filename="h1z1-source-project.zip"'})
        elif endpoint == 'seed':
            h._send(200, self.seed(q['id']) if base == '/studio' else self.seed_depot(q['id'], base))
        elif endpoint == 'workbench':
            actor = s.actor(q['id'])['name']
            entry = s.packs.find(actor)
            archive = self.state.add_path(str(entry.pack))[0]
            h._send(200, {'url': '/workbench?'+urlencode({'a': self.state.index_of(archive), 'h': f'{name_hash(actor):016x}', 'search': actor})})
        else:
            h._send(404, {'error': 'Not found'})
        return True

    def ripper(self):
        # The installed assets folder is the default, but a rip can be pointed at
        # any folder of packs - a PS3-era .pack set does not live in a Steam
        # install and must not need one registered before it can be read.
        try:
            self._ripper.default_root = Path(self.skins.assets_dir()).resolve()
        except (RuntimeError, ValueError, OSError):
            pass
        return self._ripper

    def rip_get(self, h, endpoint, q):
        if endpoint == 'index':
            summary = self.ripper().index(q.get('root')).summary()
            summary['defaultOut'] = str(Path.home()/'Documents'/'h1z1_ripped')
            h._send(200, summary)
        elif endpoint == 'status':
            h._send(200, self._ripper.status(q['job']))
        else:
            h._send(404, {'error': 'Not found'})
        return True

    def rip_post(self, h, endpoint, body):
        if endpoint == 'preview':
            h._send(200, self.ripper().preview(body))
        elif endpoint == 'start':
            h._send(200, self.ripper().start(body))
        elif endpoint == 'cancel':
            h._send(200, self._ripper.cancel(body.get('job', '')))
        else:
            h._send(404, {'error': 'Not found'})
        return True

    def transfer_get(self, h, endpoint, q):
        if endpoint == 'job':
            job = getattr(self, '_jobs', {}).get(q.get('id', ''))
            if not job:
                h._send(404, {'error': 'That transfer is no longer running; start it again.'})
            else:
                job['polled'] = time.time()
                h._send(200, {k: job[k] for k in ('id', 'stage', 'progress', 'done', 'error', 'result')}
                        | {'seconds': round(time.time()-job['started'], 1)})
            return True
        if endpoint == 'sources':
            h._send(200, self.transfer.sources())
        elif endpoint == 'targets':
            h._send(200, {'targets': self.transfer.targets()})
        elif endpoint == 'presets':
            h._send(200, {'presets': self.transfer.animated_presets(), 'token': self.studio().token})
        elif endpoint == 'preview':
            h._send(200, self.transfer.preview(q['plan'], q['name'], q.get('view', 'rgb')), 'image/png')
        else:
            h._send(404, {'error': 'Not found'})
        return True

    # ------------------------------------------------------------ terrain: which game, and zone builds
    TERRAIN_GAMES = {'steam': 'H1Z1 (Steam install)', 'kotk': 'KotK depot (the playable local client)'}

    def terrain(self, game=None):
        """The terrain service for the chosen game. The Steam install is the one the
        rest of the hub reads; the KotK depot is the client the local launcher runs,
        so areas meant to be built into the game are made there."""
        from terrain_api import TerrainService
        game = game or getattr(self, 'terrain_game', 'steam')
        services = self.__dict__.setdefault('_terrain_services', {})
        if game not in services:
            if game == 'kotk':
                services[game] = TerrainService(lambda: self.depot_studio('/studio2').packs, self.data/'cache'/'kotk',
                                                lambda: None)
            else:
                services[game] = TerrainService(lambda: self.studio().packs, self.data/'cache', lambda: self.server_data)
        return services[game]

    def terrain_games(self):
        rows = []
        for key, label in self.TERRAIN_GAMES.items():
            root = self.depot_roots['/studio2'] if key == 'kotk' else None
            rows.append({'key': key, 'label': label,
                         'available': Path(root).is_dir() if root else True,
                         'buildable': key == 'kotk'})
        return {'games': rows, 'current': getattr(self, 'terrain_game', 'steam')}

    def _builds_path(self):
        return self.data/'projects'/'zone-builds.json'

    def zone_builds(self):
        try:
            rows = json.loads(self._builds_path().read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            rows = {}
        for row in rows.values():
            row['installed_now'] = bool(row.get('installed')) and Path(row['installed']).is_file()
        return rows

    def _save_builds(self, rows):
        path = self._builds_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, indent=1), encoding='utf-8')

    def build_zone(self, body):
        """Build a saved area into a new zone for the KotK client, and optionally
        install it as its own overlay pack. Nothing the game ships is overwritten:
        the pack takes the first free Assets_NNN name at 256 or above, and every
        file this writes is recorded so Uninstall can remove exactly that."""
        import zone_build
        import pack1tool
        area = self.areas().get(body.get('name'))
        if area.get('game') != 'kotk' or area.get('zone') != 'Z2':
            raise ValueError('Only areas made on the KotK depot\'s Z2 can be built for the game. Switch the Terrain '
                             'tool to "KotK depot", make the area there, and save it.')
        zone = str(body.get('zone') or '').strip()
        packs = self.depot_studio('/studio2').packs
        rows = self.zone_builds()
        previous = rows.get(zone)
        if previous and previous.get('installed_now'):
            # rebuilding: the old copy of this zone is ours, so it may be replaced
            pass
        elif packs.find(zone + '.zone'):
            raise ValueError(f'{zone} already exists in the client; pick another zone name')
        files, report = zone_build.build_dev_zone(packs, area, zone)
        out_dir = self.data/'projects'/'zone-builds'/zone
        out_dir.mkdir(parents=True, exist_ok=True)
        assets = Path(self.depot_roots['/studio2'])
        if previous and previous.get('pack'):
            pack_name = previous['pack']
        else:
            taken = {path.name.lower() for path in assets.glob('*.pack*')}
            taken |= {row.get('pack', '').lower() for row in rows.values()}
            # numbers other overlays need for their pack order (skins 261, Christmas 262-264 + 287)
            taken |= {f'assets_{n}.pack' for n in (261, 262, 263, 264, 287)}
            pack_name = next(f'Assets_{i:03d}.pack' for i in range(256, 1000) if f'assets_{i:03d}.pack' not in taken)
        built = out_dir/pack_name
        size = pack1tool.write_archive(built, sorted(files.items()))
        # read it back: every file must come out of the pack exactly as written
        index = {e['name']: e for e in pack1tool.read_archive(built)['entries']}
        with open(built, 'rb') as handle:
            for name, data in files.items():
                if pack1tool.read_asset(handle, index[name]) != data:
                    raise ValueError(f'{name} did not read back from the pack intact')
        row = {'zone': zone, 'area': area['name'], 'pack': pack_name, 'built': str(built), 'bytes': size,
               'files': sorted(files), 'report': report, 'installed': None,
               'lighting': 'Lighting_Z2.txt', 'built_at': time.strftime('%Y-%m-%d %H:%M:%S')}
        if body.get('install'):
            dest = assets/pack_name
            if dest.exists() and not (previous and previous.get('installed') == str(dest)):
                raise ValueError(f'{dest} exists and was not written by the dev hub; not overwriting it')
            shutil.copyfile(built, dest)
            row['installed'] = str(dest)
        rows[zone] = row
        self._save_builds(rows)
        row['installed_now'] = bool(row['installed'])
        row['launch'] = {'env': {'Z1BR_ZONE': zone, 'Z1BR_LIGHTING': 'Lighting_Z2.txt', 'Z1BR_MENU_VIEWS': '1'},
                         # the zone is moved to a centred grid: the area's middle, in the new zone's coordinates
                         'camera': [area['origin'][0] + area['size']/2 + report['offset'][0], None,
                                    area['origin'][1] + area['size']/2 + report['offset'][1]]}
        return row

    def uninstall_zone(self, body):
        rows = self.zone_builds()
        row = rows.get(str(body.get('zone') or ''))
        if not row:
            raise ValueError('No dev hub zone build by that name')
        removed = None
        if row.get('installed') and Path(row['installed']).is_file():
            Path(row['installed']).unlink()
            removed = row['installed']
        row['installed'] = None
        self._save_builds(rows)
        return {'zone': row['zone'], 'removed': removed}

    # ------------------------------------------------------------ terrain: Christmas season for Z2
    def season(self):
        """The Christmas overlay for the KotK client's own Z2 (season_build.py)."""
        from season_build import SeasonBuild
        return SeasonBuild(self.depot_studio('/studio2').packs, self.depot_roots['/studio2'], self.data,
                           self.root/'launcher'/'server')

    def season_store(self):
        from season_build import SeasonStore
        return SeasonStore(self.data)

    @staticmethod
    def _season_target(value):
        import season_build as sb
        return value if value in sb.TARGETS else 'kotk'

    def season_project(self, target='kotk', version=None):
        return self.season_store().get(self._season_target(target), version)

    def season_save(self, body):
        target = self._season_target(body.get('target') or (body.get('project') or body).get('target'))
        project = body.get('project') if isinstance(body.get('project'), dict) else body
        path, project = self.season_store().save(target, project)
        if target == 'kotk':
            # the older single-project file other tools still read (launcher, world1315 fallback)
            legacy = self.data/'projects'/'seasons'/'christmas.json'
            if project['theme'] == 'christmas':
                legacy.write_text(json.dumps(project, indent=1), encoding='utf-8')
        return {'saved': str(path), 'decor': len(project['decor']), 'project': project,
                'versions': self.season_store().list(target)}

    def season_delete(self, body):
        target = self._season_target(body.get('target'))
        removed = self.season_store().delete(target, str(body.get('slug') or ''))
        return {'removed': removed, 'versions': self.season_store().list(target)}

    def season_info(self, q=None):
        import season_build as sb
        q = q or {}
        target = self._season_target(q.get('target'))
        spec = sb.TARGETS[target]
        status = {'installed': False}
        if target == 'kotk':
            try:
                status = self.season().status()
                status.update({k: status.get('record', {}).get(k) for k in ('version', 'theme')})
            except ValueError as error:
                status = {'installed': False, 'error': str(error)}
        store = self.season_store()
        project = store.get(target, q.get('version'))
        # themed props this client has, and each theme's ground plan (for the 3D preview)
        props, ground, ground_styles = {}, {}, {}
        try:
            t = self.terrain(spec['game'])
            packs = t.packs()
            props = {theme: [{'actor': a, 'label': label, **({'effect': sb.EFFECT_PROPS[a]} if a in sb.EFFECT_PROPS else {})}
                             for a, label in rows if packs.find(a)]
                     for theme, rows in sb.PROPS.items()}
            ecos = t._zone(spec['zone']).get('ecos', [])
            ground = {theme: {str(r['index']): [r['mode'], r['amount'], list(r['colour']), r['detail']]
                              for r in sb.ground_plan(ecos, theme)} for theme in sb.THEMES}
            # each Halloween ground style (the preview applies the project's amount over it)
            ground_styles = {style: {str(r['index']): [r['mode'], r['amount'], list(r['colour']), r['detail']]
                                     for r in sb.ground_plan(ecos, 'halloween', style)} for style in sb.HALLOWEEN_GROUND}
        except (ValueError, OSError) as error:
            status.setdefault('warning', str(error))
        return {'target': target, 'targets': sb.TARGETS, 'themes': {k: v['label'] for k, v in sb.THEMES.items()},
                'theme_schemes': {k: v['scheme'] for k, v in sb.THEMES.items()},
                'project': project, 'versions': store.list(target), 'status': status, 'schemes': list(sb.SCHEMES),
                'colours': sb.COLOURS, 'snowfall': list(sb.SNOWFALL), 'bats': list(sb.BAT_RATES),
                'props': props, 'ground': ground, 'ground_styles': ground_styles, 'moods': list(sb.MOODS),
                'packs': [f'Assets_{n:03d}.pack' for n in sb.PACK_NUMBERS], 'token': self.studio().token}

    def season_new(self, body):
        """A fresh version of a theme for a target (not saved until Save)."""
        import season_build as sb
        target = self._season_target(body.get('target'))
        theme = body.get('theme') if body.get('theme') in sb.THEMES else 'christmas'
        project = sb.default_project(theme, target)
        if body.get('name'):
            project['name'] = str(body['name'])[:60]
        return {'project': sb.SeasonBuild.normalise(project)}

    def season_decorate(self, body):
        import season_build as sb
        target = self._season_target(body.get('target'))
        spec = sb.TARGETS[target]
        objects = self.terrain(spec['game'])._zone(spec['zone']).get('objects', [])
        bounds = body.get('bounds')
        bounds = [float(v) for v in bounds] if isinstance(bounds, list) and len(bounds) == 4 else None
        return {'decor': sb.auto_decorate(objects, body.get('options') or {}, bounds)}

    def season_z1br_new(self, body):
        """Christmas in Z1BR (new)'s combat training zone (PracticeZone, Steam client 1315):
        z1br_new/server/season1315.py. action: status | install | uninstall. Install and
        uninstall rebuild the client's PreviewAssets, so the game must be closed."""
        import importlib.util
        path = self.root/'z1br_new'/'server'/'season1315.py'
        spec = importlib.util.spec_from_file_location('z1br_season1315', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        season = mod.PracticeSeason(mod.steam_assets(), mod.client_dir())
        action = body.get('action', 'status')
        if action == 'status':
            return season.status()
        if action == 'uninstall':
            return {**season.uninstall(), 'status': season.status()}
        if action not in ('install', 'build'):
            raise ValueError('action must be status, build, install or uninstall')
        chosen = body.get('project')
        if isinstance(chosen, dict):
            saved = self.season_save({'target': 'combat', 'project': chosen})['project']
        else:
            saved = self.season_project('combat', body.get('version'))
        project = mod.christmas_project(season, saved)
        # build = files to season/preview only (nothing in the client changes; the game may run)
        result = season.write(project, install=action == 'install')
        return {'files': result['files'], 'report': result['report'], 'apply': result.get('apply'),
                'status': season.status(), 'version': saved['name'], 'theme': saved['theme']}

    def season_build(self, body):
        saved = self.season_save({'target': 'kotk', 'project': body.get('project') or self.season_project('kotk')})
        result = self.season().write(saved['project'], install=bool(body.get('install')))
        status = self.season().status()
        status.update({k: status.get('record', {}).get(k) for k in ('version', 'theme')})
        result['status'] = status
        return result

    def areas(self):
        if getattr(self, '_areas', None) is None:
            from terrain_api import Areas
            self._areas = Areas(self.data)
        return self._areas

    def rooms(self):
        if getattr(self, '_rooms', None) is None:
            from terrain_api import Rooms
            self._rooms = Rooms(self.data)
        return self._rooms

    # Seconds without a status poll before a transfer job gives up. Chrome runs a
    # hidden tab's timers about once a minute, so less would cancel real work.
    JOB_UNWATCHED = 90

    def transfer_job(self, body):
        """Run a transfer plan in the background and report its stage.

        A plan takes 10-40 s of pure-Python geometry. Answering only when it
        finished left the page on one unchanging line for all of that, which
        reads as frozen - the thing users reported as "never does anything"."""
        job = {'id': secrets.token_hex(6), 'stage': 'Waiting for the previous transfer', 'progress': 0.0, 'done': False,
               'error': None, 'result': None, 'started': time.time(), 'polled': time.time(), 'cancel': False}
        # A job nobody is watching any more - the dialog closed, the page reloaded -
        # stops itself. Left running they queued behind each other on the gate and
        # kept the hub busy for minutes, which is what made Skin Maker load slowly
        # or not at all: every request waited on the same interpreter.
        abandoned = lambda: time.time() - job['polled'] > self.JOB_UNWATCHED
        with self.lock:
            jobs = self.__dict__.setdefault('_jobs', {})
            jobs[job['id']] = job
            for stale in list(jobs)[:-20]:
                jobs.pop(stale, None)

        def work():
            def progress(stage, fraction):
                if job['cancel'] or abandoned():
                    raise TransferCancelled()
                job['stage'], job['progress'] = stage, round(fraction, 3)
            # One at a time: several plans at once share one interpreter lock and
            # every one of them slows to a crawl.
            gate = self.__dict__.setdefault('_transfer_gate', threading.Lock())
            with gate:
                if job['cancel'] or abandoned():
                    job['error'], job['done'] = 'Cancelled', True
                    return
                self.transfer._local.progress = progress
                try:
                    job['result'] = self.transfer.plan(body)
                    job['stage'], job['progress'] = 'Done', 1.0
                except TransferCancelled:
                    job['error'] = 'Cancelled'
                except Exception as error:     # reported to the page, which shows it
                    job['error'] = str(error) or type(error).__name__
                finally:
                    self.transfer._local.progress = None
                    job['done'] = True
        threading.Thread(target=work, daemon=True, name='transfer-'+job['id']).start()
        return {'job': job['id']}

    def transfer_post(self, h, endpoint, body):
        if endpoint == 'plan':
            h._send(200, self.transfer.plan(body))
        elif endpoint == 'start':
            h._send(200, self.transfer_job(body))
        elif endpoint == 'cancel':
            job = getattr(self, '_jobs', {}).get(body.get('job', ''))
            if job and not job['done']:
                job['cancel'] = True
            h._send(200, {'cancelled': bool(job)})
        elif endpoint == 'draft':
            skin = self.transfer.draft(body.get('planId', ''), body.get('overrides'))
            # The saved skin keeps its pixels in the texture store; the editor needs
            # them back, or it opens a draft whose textures cannot be decoded.
            h._send(200, {'skin': self.skin_for_ui(skin['id']), 'project': self.project_for_ui()})
        elif endpoint == 'package':
            result = self.transfer.package(body.get('planId', ''))
            result['download'] = result['download'].replace('/api/', '/api/studio/')
            h._send(200, result)
        else:
            h._send(404, {'error': 'Not found'})
        return True

    def post(self, h, path, q):
        if path == '/api/skin/weapon-import':
            self.local(h)
            if not 0<int(h.headers.get('Content-Length',0))<=10*1024*1024:raise ValueError('OBJ request exceeds 10 MiB')
            from weapon_mesh import inspect
            body=h._json()
            h._send(200,inspect(self.imports.studio(body.get('source','client')),body))
            return True
        if path.startswith('/api/imports/'):
            endpoint = path.removeprefix('/api/imports/')
            self.local(h, mutation=endpoint in ('package', 'configure', 'textures'))
            limit = 24*1024*1024 if endpoint == 'source' else 64*1024
            if not 0 < int(h.headers.get('Content-Length', 0)) <= limit:
                raise ValueError('Expected a small JSON import request')
            body = h._json()
            if endpoint == 'inspect':
                result = self.imports.inspect(body)
            elif endpoint == 'draft':
                result = self.imports.draft(body)
            elif endpoint == 'package':
                result = self.imports.package(body)
            elif endpoint == 'textures':
                from asset_studio.native_textures import export_textures
                source = body.get('source', 'studio3')
                studio = self.skins.depot_for(source) if source == 'pack' else self.imports.studio(source)
                result = export_textures(studio, body['actor'])
                base = '/studio' if source == 'client' else '/'+source
                if source == 'pack':base = next(k for k,v in self._depots.items() if v is studio)
                result['download'] = result['download'].replace('/api/', '/api'+base+'/')
            elif endpoint == 'source':
                skin = body.get('skin') or {}
                source = skin.get('actor_source') or 'client'
                studio = self.studio() if source == 'client' else self.skins.depot_for(source)
                identifier = skin.get('source_catalogue_id') or skin.get('actor') or self.skins.guess_actor(skin.get('base_item'))
                if not identifier:
                    raise ValueError('Choose a source model first')
                result = extract(studio, identifier, skin=skin, effects=self.skins.effects(),
                                 fallback=None if source == 'client' else self.studio())
                base = '/studio' if source == 'client' else '/'+source
                if source == 'pack':
                    base = next(k for k, v in self._depots.items() if v is studio)
                result['download'] = result['download'].replace('/api/', '/api'+base+'/')
            elif endpoint == 'configure':
                base = '/'+str(body.get('source'))
                if base not in self.depot_roots:
                    raise ValueError('Only the Just Survive and KotK source folders can be changed here')
                root = Path(body.get('root', '')).resolve()
                reader = Packs1(root)
                if not reader.find('materials_3.xml') or not reader.find('Models.txt'):
                    raise ValueError('Choose a complete Resources/Assets folder containing materials_3.xml and Models.txt')
                self.depot_roots[base] = root
                self._depots.pop(base, None)
                self.skins.depots.pop(base.strip('/'), None)
                self.save_sources()
                result = self.imports.sources()
            else:
                h._send(404, {'error': 'Not found'})
                return True
            h._send(200, result)
            return True
        if path.startswith('/api/rip/'):
            # Same-origin local access only, like every other endpoint here. A rip
            # reads packs and writes to a folder the operator typed, so it does not
            # also require an Asset Studio session the way project writes do.
            self.local(h)
            return self.rip_post(h, path.removeprefix('/api/rip/'), h._json())
        if path in ('/api/terrain/areas/build', '/api/terrain/builds/uninstall'):
            self.local(h, mutation=True)
            body = h._json()
            h._send(200, self.build_zone(body) if path.endswith('/build') else self.uninstall_zone(body))
            return True
        if path.startswith('/api/codex/'):
            self.local(h)
            from codex import api as codex_api
            endpoint = path.removeprefix('/api/codex/')
            if endpoint not in codex_api.POST:
                h._send(404, {'error': 'Not found'})
                return True
            if not 0 < int(h.headers.get('Content-Length', 0)) <= 4*1024*1024:
                raise ValueError('Expected a request up to 4 MiB')
            h._send(200, codex_api.POST[endpoint](h._json()))
            return True
        if path in ('/api/terrain/season', '/api/terrain/season/build', '/api/terrain/season/uninstall',
                    '/api/terrain/season/decorate', '/api/terrain/season/z1br-new', '/api/terrain/season/delete',
                    '/api/terrain/season/new'):
            self.local(h, mutation=True)
            if not 0 < int(h.headers.get('Content-Length', 0)) <= 16*1024*1024:
                raise ValueError('Expected a season project up to 16 MiB')
            body = h._json()
            action = path.removeprefix('/api/terrain/season').strip('/') or 'save'
            h._send(200, {'save': lambda: self.season_save(body), 'build': lambda: self.season_build(body),
                          'uninstall': lambda: self.season().uninstall(),
                          'decorate': lambda: self.season_decorate(body),
                          'delete': lambda: self.season_delete(body), 'new': lambda: self.season_new(body),
                          'z1br-new': lambda: self.season_z1br_new(body)}[action]())
            return True
        if path in ('/api/terrain/areas', '/api/terrain/areas/delete'):
            self.local(h, mutation=True)
            # a 1 km area is ~1 MB of heights, 1 MB of water and 1 MB of ground, as base64
            if not 0 < int(h.headers.get('Content-Length', 0)) <= 32*1024*1024:
                raise ValueError('Expected an area up to 32 MiB')
            body = h._json()
            h._send(200, self.areas().delete(body.get('name')) if path.endswith('/delete') else self.areas().save(body))
            return True
        if path in ('/api/terrain/rooms', '/api/terrain/rooms/delete'):
            self.local(h, mutation=True)
            if not 0 < int(h.headers.get('Content-Length', 0)) <= 4*1024*1024:
                raise ValueError('Expected a room up to 4 MiB')
            body = h._json()
            h._send(200, self.rooms().delete(body.get('name')) if path.endswith('/delete') else self.rooms().save(body))
            return True
        if path.startswith('/api/transfer/'):
            endpoint = path.removeprefix('/api/transfer/')
            self.local(h, mutation=endpoint in ('draft', 'package'))
            length = int(h.headers.get('Content-Length', 0))
            if length > 4*1024*1024:
                raise ValueError('Expected a JSON transfer request up to 4 MiB')
            return self.transfer_post(h, endpoint, h._json())
        base = next((b for b in STUDIOS if path.startswith('/api'+b+'/')), None)
        if base is None:
            return False
        self.local(h, mutation=path != '/api'+base+'/source')
        length = int(h.headers.get('Content-Length', 0))
        if not 0 < length <= 24*1024*1024:
            raise ValueError('Expected a JSON source request up to 24 MiB')
        body = h._json()
        s = self.studio_for(base)
        if path == '/api'+base+'/source':
            skin = body.get('skin')
            if skin and base != '/studio':
                raise ValueError('A skin source package is assembled against the installed client. Use Export '
                                 'here for the model and its own files.')
            if skin:
                skin = dict(skin)
                skin['params'], _ = normalize_effect(skin, self.skins.effects())
                identifier = skin.get('source_catalogue_id') or skin.get('actor') or self.skins.guess_actor(skin['base_item'])
                if not identifier:
                    raise ValueError('Choose an exact source actor before extracting this skin')
            else:
                identifier = str(body.get('id', ''))
            result = extract(s, identifier, int(body.get('lod', 0)), skin, self.skins.effects())
        elif path == '/api'+base+'/export':
            result = s.export(str(body.get('id', '')), int(body.get('lod', 0)))
        elif path == '/api'+base+'/build':
            result = s.build(body.get('obj'), body.get('name', ''))
        else:
            h._send(404, {'error': 'Not found'})
            return True
        result['download'] = result['download'].replace('/api/', '/api'+base+'/')
        h._send(200, result)
        return True

    def seed(self, identifier):
        s = self.studio()
        row = s.by_id.get(identifier)
        if not row:
            raise ValueError('Choose a catalogue entry')
        if row.get('vehicle'):
            # Its "own item" is the vehicle skin item itself, and a draft built on
            # that would clone a shader-group item under a private model name.
            raise ValueError('A vehicle skin has no base item to build on: the server gives its shader group to a vehicle. '
                             'It can be viewed and its textures extracted, but not opened in Skin Maker.')
        candidates = self.skins.weapons()
        selected = next((w for w in candidates if w['item_id'] == row.get('itemId') and not row.get('legacyNotes')), None)
        if not selected:
            selected = next((w for w in candidates if w['model_name'].lower() == row['name'].lower()), None)
        if not selected:
            linked_ids = {r['itemId'] for r in s.catalog if r.get('itemId') and not r.get('legacyNotes') and
                          not r.get('vehicle') and r['name'].lower() == row['name'].lower()}
            matches = [w for w in candidates if w['item_id'] in linked_ids]
            # A model commonly carries several cosmetic items; requiring exactly one
            # made every such pre-made skin unopenable. Pick deterministically instead
            # and report the choice, rather than refusing the entry.
            selected = min(matches, key=lambda w: int(w['item_id'])) if matches else None
        if not selected and row.get('kind') == 'skin' and row.get('itemId'):
            # The entry names its own item; fall back to it even when the item is not
            # in the Skin Maker base list (typically no resolvable inventory icon).
            selected = {'item_id': row['itemId'], 'label': row.get('displayName') or row['name'],
                        'icon': row.get('icon') or '', 'model_name': row['name'], 'unlisted_base': True}
        if not selected:
            raise ValueError('This recovered model has no verified base item. Extract its skin source, then choose a compatible base item in Skin Maker and select this actor explicitly.')
        seeded = {'skin': {'name': (row.get('displayName') or selected['label'])+' Custom',
                           'base_item': selected['item_id'], 'actor': row['name'].lower(),
                           'source_catalogue_id': row['id'], 'source_icon': row.get('icon') or selected['icon'], 'as_skin_class': False},
                  'note': 'Exact actor selected. Source appearance is retained in the source ZIP; the animated finish editor is a separate material layer.'}
        if selected.get('unlisted_base'):
            seeded['note'] += ' This item is not in the Skin Maker base list; its own item ID was used.'
        # The installed appearance of a pre-made skin is a native shader parameter group,
        # not a Skin_* material effect, so it cannot be loaded into the finish editor.
        # Return it alongside the draft so the original can be shown and worked from
        # instead of being discarded, which left every pre-made skin opening blank.
        group = row.get('shaderGroup')
        if row.get('kind') == 'skin' and group in s.asset_catalog.groups:
            seeded['sourceAppearance'] = {
                'shaderGroup': group, 'itemId': row.get('itemId'), 'model': row['name'],
                'displayName': row.get('displayName'), 'icon': row.get('icon'),
                'parameters': s.asset_catalog.groups[group],
                'textures': row.get('appearanceTextures', []),
                'missingTextures': row.get('missingTextures', []),
                'legacyNotes': row.get('legacyNotes', []),
                'note': 'Installed native appearance parameters, read from the local appearance dataset. '
                        'These are the original values; the finish editor below is a separate animated material layer.'}
        return seeded

    @staticmethod
    def find_textures(studio, query, limit=120):
        """Every DDS in this build whose name contains `query`.

        A .pack build names every entry in its own headers and a pack2 install
        has its recovered name list, so both can be searched without opening a
        single archive.
        """
        query = (query or '').strip().lower()
        limit = max(1, min(400, limit))
        names = getattr(studio.packs, 'names', None)
        pool = names.values() if names is not None else studio.asset_catalog.known_names.values()
        matches = sorted({name for name in pool
                          if name.lower().endswith('.dds') and (not query or query in name.lower())},
                         key=str.lower)
        out = []
        for name in matches[:limit]:
            entry = studio.packs.find(name)
            out.append({'name': name, 'bytes': entry.size if entry else 0,
                        'pack': Path(entry.pack).name if entry else None})
        return {'textures': out, 'total': len(matches), 'query': query,
                'format': getattr(studio.packs, 'format', 'pack2')}

    def seed_depot(self, identifier, base='/studio2'):
        """Start a Skin Maker draft from a console-depot model.

        The item being skinned still has to exist in the installed client - that
        is the row the overlay clones - but the MODEL can come from the depot,
        and its files ride along in the pack. The closest installed item is
        offered as a starting point rather than assumed to be right.
        """
        from asset_studio import transfer as T
        studio = self.depot_studio(base)
        source = base.strip('/')
        row = studio.by_id.get(identifier)
        if not row:
            raise ValueError('Choose a catalogue entry')
        actor = row['name']
        wanted = T.name_tokens(actor)
        # The icon family says what an item IS; MODEL_NAME can point anywhere. The
        # client ships a "Burlap Bag" whose MODEL_NAME is the .45 Auto pistol, and
        # scoring the two equally hands you a bag when you asked for a pistol.
        best = None
        for candidate in self.skins.weapons():
            family = wanted & T.name_tokens(candidate.get('family') or '')
            model = wanted & T.name_tokens(candidate.get('model_name') or '')
            if not (family or model):
                continue
            score = (len(family), len(model), not candidate.get('is_skin'), -int(candidate['item_id']))
            if best is None or score > best[0]:
                best = (score, candidate, family or model)
        files, skipped = self.skins.depot_assets(actor, source)
        note = (f'Model taken from {DEPOTS[base]["label"]}. {len(files)} files will be imported with private '
                f'names and rewritten references, preserving the original textures.')
        seeded = {'skin': {'name': re.sub(r'\.adr$', '', actor, flags=re.I) + ' Custom',
                           'actor': actor, 'actor_source': source, 'as_skin_class': False},
                  'depot': {'actor': actor, 'source': source, 'label': DEPOTS[base]['label'],
                            'filesToAdd': sorted(files), 'alreadyInClient': skipped,
                            'bytes': sum(len(b) for b in files.values())}}
        if best:
            _, candidate, shared = best
            seeded['skin']['base_item'] = candidate['item_id']
            note += (f" Base item {candidate['item_id']} ({candidate['label']}, family {candidate['family']}) "
                     f"was matched on {', '.join(sorted(shared))} - change it if that is the wrong item.")
        else:
            note += ' No installed item matched this name, so pick the base item to skin yourself.'
        seeded['note'] = note
        return seeded

    # Pixel payloads a skin carries. They are most of a project - 544 MB of a 560 MB
    # file - and the page needs them for one skin at a time, the one being edited.
    HEAVY_TEXTURE_FIELDS = ('rgba', 'preview')

    def _for_ui(self, skin):
        skin['params'], notes = normalize_effect(skin, self.skins.effects())
        skin['as_skin_class'] = False
        if notes:
            skin['migration_notes'] = notes
        return skin

    def project_for_ui(self):
        """The project without any skin's texture pixels.

        Sending every skin's pixels in one JSON stopped working the day the project
        passed about 512 MB: a browser cannot hold a string that long, so the page
        received the reply, could not read it, and reported an empty response -
        with no skin lost and nothing on disk wrong. Each skin's textures are now
        listed by name and size only, and fetched with skin_for_ui when it is opened.
        """
        project = self.skins.load_project()
        for skin in project['skins']:
            self._for_ui(skin)
            textures = skin.get('custom_textures') or []
            # Pixels live in the texture store, so a stored project is already
            # listed this way; a skin that still carries them - one saved before
            # the store existed - is reduced to the same shape here.
            if any(field in t or field+'_id' in t for t in textures for field in self.HEAVY_TEXTURE_FIELDS):
                skin['custom_textures'] = [dict({k: v for k, v in t.items() if k not in self.HEAVY_TEXTURE_FIELDS},
                                                stored=True) for t in textures]
                skin['_slim'] = True
            # Layer documents and imported geometry are in the store too, and are
            # far larger than the pixels were; the list needs neither. It does
            # need each skin's own icon, which is what it draws in the thumbnail.
            for heavy in ('layer_documents', 'model_edits'):
                if skin.get(heavy):
                    skin[heavy] = {key: {'stored': True} for key in skin[heavy]}
                    skin['_slim'] = True
            self.skins.icon_preview(skin)
        return project

    def skin_for_ui(self, identifier):
        """One skin complete with its pixels, for the editor to open."""
        for skin in self.skins.load_project()['skins']:
            if skin.get('id') == identifier:
                return self._for_ui(self.skins.hydrate(skin))
        raise ValueError('That skin is no longer in the project')

    def skin_model(self, actor, source=None, regions=3, native=False):
        """Use Studio's material-hash vertex layout selection instead of stride guesses."""
        s = self.skins.depot_for(source) if source and source != 'client' else self.studio()
        adr, selected, model, colours = s.model(actor)
        textures = resolve_textures(s, adr, model)
        per_mesh = mesh_textures(adr, model)
        appearance_preview = None
        appearance_notes = []
        if s.by_id.get(actor, {}).get('kind') == 'skin':
            images, appearance_notes = s.model_images(actor)
            appearance_preview = ['data:image/png;base64,' + base64.b64encode(data).decode() if data else None
                                  for data in images]
        def encoded(fmt, values):
            return base64.b64encode(struct.pack('<'+str(len(values))+fmt, *values)).decode()
        meshes = [{'layout': m.layout, 'vertices': len(m.positions),
                   'positions': encoded('f', [v for p in m.positions for v in p]),
                   'uvs': encoded('f', [v for p in m.uvs for v in p]), 'indices': encoded('I', m.indices)} for m in model.meshes]
        # A model with no usable paint mask gets one derived from its own UV
        # charts, so its parts are paintable here and not just at build time.
        # A declared white.dds counts as having none: every region would cover the
        # whole model, which is what left most weapons with a single part.
        from asset_studio.paintmask import NEUTRAL_MASKS
        declared = textures.get('paintmask')
        if declared and basename(declared).lower() in NEUTRAL_MASKS:
            textures.pop('paintmask', None)
            declared = None
        generated = None
        # More than three parts cannot live in a shipped RGB mask, so asking for
        # them derives parts from the geometry even where a mask ships.
        if (not declared or int(regions or 3) > 3) and not native:
            try:
                mask = self.skins.paint_mask_for(adr['name'], source or 'client', regions=regions)
                textures['paintmask'] = mask['name']
                generated = mask['report']
            except (ValueError, OSError, KeyError) as error:
                generated = {'error': str(error)}
        # Coverage per part. A derived mask already measured it while grouping, and
        # past three parts there is no channel left to count anyway.
        coverage = None
        index_map = None
        if generated and 'error' not in generated:
            coverage = [round(row['shareOfUvArea'] * generated.get('coverage', 1.0), 3)
                        for row in generated['regions']]
            index_map = generated.get('indexMap')
        elif textures.get('paintmask'):
            from asset_studio.textures import decode_dds
            w, height, pixels = decode_dds(s.packs.read(textures['paintmask']), 128)
            coverage = [round(sum(v > 128 for v in pixels[c::4])/(w*height), 3) for c in range(3)]
        # How the UV axes lie on this model, so the pattern's direction and size can
        # be set in centimetres along the gun rather than in raw uvScroll numbers.
        from asset_studio import motion as motion_mod
        try:
            frame = motion_mod.frame(model)
            reading = motion_mod.describe(frame)
        except (ValueError, ZeroDivisionError) as error:
            frame, reading = None, {'error': str(error)}
        return {'actor': adr['name'], 'mesh': selected['name'], 'bbox': model.bounds,
                'meshes': meshes, 'textures': textures, 'meshTextures': per_mesh,
                'appearancePreview': appearance_preview, 'appearanceNotes':appearance_notes, 'regions': coverage,
                'indexMap': index_map, 'regionCount': len(coverage) if coverage else None,
                'generatedPaintMask': generated,
                'motion': None if frame is None else {
                    'matrix': frame['matrix'], 'axes': frame['axes'], 'extent': frame['extent'],
                    'coherence': frame['coherence'], 'conditioned': frame['conditioned'],
                    'metresPerU': frame['metresPerU'], 'metresPerV': frame['metresPerV'],
                    'reading': reading},
                'source': getattr(s.packs, 'format', 'pack2')}

    def source_for_skin(self, skin):
        # Snapshot the skin from the build its model actually came from. Reading
        # every skin out of the installed client meant a draft using an AS2 or AS3
        # model could not be built at all: the export asked the client for an actor
        # only the depot has and stopped with "Asset is absent".
        source = skin.get('actor_source')
        s = self.studio() if source in (None, '', 'client') else self.skins.depot_for(source)
        chosen = skin.get('source_catalogue_id')
        if chosen and skin.get('actor') and s.by_id.get(chosen, {}).get('name', '').lower() != skin['actor'].lower():
            raise ValueError('Source catalogue entry and selected actor disagree. Select the model again in Asset Studio.')
        chosen = chosen or skin.get('actor') or self.skins.guess_actor(skin['base_item'])
        if not chosen:
            raise ValueError('Select a source actor for '+skin['name'])
        skin = dict(skin)
        skin['params'], _ = normalize_effect(skin, self.skins.effects())
        result = extract(s, chosen, skin=skin, effects=self.skins.effects(),
                         fallback=None if s is self.studio() else self.studio(), editable_maps=False)
        missing = [r['name'] for r in result['manifest']['missingDependencies'] if r['requiredForSkin']]
        if missing:
            raise ValueError('Required skin source files are missing: '+', '.join(missing)+'. Report: '+result['folder'])
        return {'id': result['id'], 'folder': result['folder'], 'files': len(result['manifest']['files']),
                'missingOptionalDependencies': result['manifest']['missingDependencies']}
