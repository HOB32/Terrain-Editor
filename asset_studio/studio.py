"""Local browser workbench. Python 3.10+; no third-party dependencies."""
import argparse
import base64
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
import webbrowser
import xml.etree.ElementTree as ET
import zipfile

from .packs import Packs, basename
from .dme import Layouts, Model, obj_export, glb_export, parse_obj, build_static
from .textures import dds_png
from .catalog import Catalog, DEFAULT_SERVER_DATA
from .appearance import bake

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import steam_paths  # noqa: E402
DEFAULT_ASSETS = Path(steam_paths.find_assets() or r'C:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
DEFAULT_PROJECTS = HERE.parent.parent / 'work' / 'z1br-assets'


class Studio:
    def __init__(self, assets, projects, server_data=DEFAULT_SERVER_DATA, exclude=(), reader=Packs, strict_appearances=False):
        # `reader` is what makes a second studio possible: the console-era depot
        # ships .pack rather than .pack2, and everything below this line is the
        # same once the archives are presented the same way.
        self.packs = reader(assets, exclude=exclude)
        self.layouts = Layouts(self.packs.read('materials_3.xml'))
        self.projects = Path(projects).resolve()
        # Writes go to a separate project tree, never the installed assets.
        if self.projects == self.packs.root or self.packs.root in self.projects.parents:
            raise ValueError('Projects must be outside the installed asset folder')
        self.projects.mkdir(parents=True, exist_ok=True)
        self.asset_catalog = Catalog(self.packs, self.projects, server_data, strict_appearances=strict_appearances)
        self.catalog = self.asset_catalog.rows
        self.by_id = {row['id']: row for row in self.catalog}
        self.token = secrets.token_urlsafe(32)

    @lru_cache(maxsize=16)
    def actor(self, identifier):
        name = self.by_id.get(identifier, {}).get('name', identifier)
        if not name.lower().endswith('.adr'):
            raise ValueError('Select an ADR model from the catalogue')
        raw = self.packs.read(name)
        root = ET.fromstring(raw)
        base = root.find('Base')
        if base is None or not base.get('fileName'):
            raise ValueError('Actor has no base model')
        lods = [{'name': base.get('fileName'), 'palette': base.get('paletteName', ''), 'label': 'LOD 0'}]
        for lod in root.findall('./Lods/Lod'):
            if lod.get('fileName'):
                lods.append({'name': lod.get('fileName'), 'palette': lod.get('paletteName', ''), 'label': f'LOD {len(lods)}'})
        dependencies = sorted({basename(value) for element in root.iter() for value in element.attrib.values()
                               if value.lower().endswith(('.dme', '.dma', '.dds', '.mrn', '.cdt', '.apx'))})
        aliases = [dict(alias.attrib) for alias in root.findall('./TextureAliases/Alias')]
        return {'name': basename(name), 'lods': lods, 'dependencies': dependencies, 'aliases': aliases, 'raw': raw}

    @lru_cache(maxsize=8)
    def model(self, identifier, lod=0):
        actor = self.actor(identifier)
        if not 0 <= lod < len(actor['lods']):
            raise ValueError('Invalid level of detail')
        selected = actor['lods'][lod]
        model = Model(self.packs.read(selected['name']), self.layouts)
        # Material texture tables are shared across meshes. Their order is not
        # the mesh order: attachments often use a second, different material.
        from native_import import mesh_textures
        chosen_actor = dict(actor, aliases=[dict(a, modelType='0') for a in actor['aliases']
                                          if a.get('modelType', '0') == str(lod)])
        bindings = mesh_textures(chosen_actor, model)
        colours = []
        for i, mesh in enumerate(model.meshes):
            if i < len(bindings) and bindings[i].get('color'):
                name = bindings[i]['color']
                from .native_textures import texture_sources
                colours.append(name if texture_sources(self).find(name) else None)
                continue
            options = [x['textureName'] for x in actor['aliases'] if x.get('materialIndex') == str(i)
                       and x.get('modelType', '0') == str(lod) and x.get('textureName', '').lower().endswith(('_c.dds', '_d.dds'))]
            if not options:
                options = [name for name in model.textures if name.lower().endswith(('_c.dds', '_d.dds'))]
                options = options[i:i+1] if len(model.meshes) > 1 else options[:1]
            colours.append(basename(options[0]) if options and self.packs.find(options[0]) else None)
        return actor, selected, model, colours

    @lru_cache(maxsize=16)
    def texture(self, name):
        if not name.lower().endswith('.dds'):
            raise ValueError('Expected DDS texture')
        from .native_textures import texture_sources
        return dds_png(texture_sources(self).read(name))

    def texture_images(self, colours):
        images, warnings = [], []
        for name in colours:
            try:
                images.append(self.texture(name) if name else None)
            except (ValueError, OSError) as error:
                images.append(None)
                warnings.append(str(error))
        return images, warnings

    def model_images(self, identifier, lod=0):
        """One colour map per mesh, the whole skin baked in: what an export carries.

        Composing a cosmetic takes 20-30 s of pure Python the first time (the KotK
        AK-47 "KiCK" draft: 19 s placing its tiling layer, 6 s composing), and the
        in-memory cache went with every hub restart - so opening the draft sat on
        "loading model" each time. The result is kept on disk, keyed by the
        install, the cosmetic and the code that composes it."""
        import hashlib
        stamp = '|'.join(f'{p.name}:{p.stat().st_mtime_ns}' for p in
                         (HERE/'native_textures.py', HERE/'appearance.py', HERE/'tint_projection.py', HERE/'catalog.py'))
        key = hashlib.sha1(f'{self.packs.root}|{identifier}|{lod}|{stamp}'.encode('utf-8')).hexdigest()[:24]
        path = self.projects/'cache'/'model-images'/f'{key}.json'
        try:
            saved = json.loads(path.read_text(encoding='utf-8'))
            return ([base64.b64decode(x) if x else None for x in saved['images']], saved['warnings'])
        except (OSError, ValueError, KeyError):
            pass
        images, warnings, _ = self.skin_images(identifier, lod, False)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'identifier': identifier, 'images': [base64.b64encode(x).decode() if x else None
                                                                             for x in images],
                                        'warnings': list(warnings)}), encoding='utf-8')
        except OSError:
            pass
        return images, warnings

    @lru_cache(maxsize=8)
    def skin_images(self, identifier, lod=0, overlay=False):
        """Colour maps, warnings and - with `overlay` - the decals a viewer draws itself.

        A decal placed through the second UVs cannot always be baked: where two
        parts of a model share texels the bake can keep only one of them. A
        viewer has no such limit, so the preview asks for those decals apart.
        """
        actor, selected, model, colours = self.model(identifier, lod)
        row = self.by_id.get(identifier, {})
        if row.get('kind') != 'skin':
            images, warnings = self.texture_images(colours)
            return images, warnings, [None]*len(images)
        parameters = self.asset_catalog.groups[row['shaderGroup']]
        images, warnings, decals = [], [], []
        from .native_textures import native_composite, texture_sources
        for mesh_index, colour in enumerate(colours):
            decals.append(None)
            if not colour:
                images.append(None)
                warnings.append('No verified base-colour texture for this mesh.')
                continue
            detail = next((name for name in model.textures if name.lower().endswith('_ds.dds')), None)
            try:
                product = native_composite(self, identifier, mesh_index, lod, 512, overlay)
                images.append(product['png'])
                warnings.extend(product['notes'])
                decals[-1] = product.get('decal')
            except ValueError as error:
                images.append(self.texture(colour))
                warnings.append(f'Cosmetic bake unavailable; showing the base material: {error}')
        warnings.extend(row.get('legacyNotes', []))
        missing = [n for n in row['missingTextures'] if not texture_sources(self).find(n)]
        if missing:
            warnings.append('Missing shader textures: ' + ', '.join(missing))
        return images, list(dict.fromkeys(warnings)), decals

    def payload(self, identifier, lod=0):
        actor, selected, model, colours = self.model(identifier, lod)
        images, warnings, decals = self.skin_images(identifier, lod, True)
        warnings = list(warnings)
        row = self.by_id.get(identifier, {})
        if row.get('kind') == 'skin':
            warnings.append(row.get('mappingNote') or f'Item {row["itemId"]} · shader group {row["shaderGroup"]}. Mapping from the local emulator; file references checked against installed packs.')
        if row.get('kind') == 'recovered':
            warnings.append('This actor exists in the packs but was not listed in Models.txt.')
        if model.skinned and row.get('vehicle'):
            warnings.append('Wheels, doors and canopy lines are shown in their stored pose. Rig and animations are not exported.')
        elif model.skinned:
            warnings.append('Character geometry is shown in its stored pose. Rig and animations are not exported.')
            warnings.append('Body, head and clothing are separate game assets; this view shows the selected piece.')
        warnings.append('Preview materials use base colour with reconstructed normals; game shader effects are not reproduced.')
        dependencies = sorted(set(actor['dependencies'] + [basename(t) for t in model.textures] + row.get('appearanceTextures', [])))
        geometry_entry = self.packs.find(selected['name'])
        return {'name': actor['name'], 'geometry': basename(selected['name']), 'lods': actor['lods'],
                'sourcePack': Path(geometry_entry.pack).name if geometry_entry else None,
                'sourceFormat': getattr(self.packs, 'format', 'pack2'),
                'displayName': row.get('displayName'), 'kind': row.get('kind'),
                'discoveryNote': row.get('discoveryNote'),
                'icon': f'/api/texture?name={row["icon"]}' if row.get('icon') else None,
                'summary': model.summary(), 'warnings': warnings,
                'dependencies': [{'name': name, 'available': entry is not None,
                                  'pack': Path(entry.pack).name if entry else None}
                                 for name, entry in ((n, self.packs.find(n)) for n in dependencies)],
                'vehicle': row.get('vehicle'),
                'meshes': self.mesh_payload(model, images, decals, self.skin_reach(identifier, lod))}

    def skin_reach(self, identifier, lod=0):
        """Per mesh: does this entry's skin reach it, and if not, why. None for a plain model."""
        if self.by_id.get(identifier, {}).get('kind') != 'skin':
            return None
        from .native_textures import skinned_meshes
        return [{'applied': reason is None, 'reason': reason} for reason in skinned_meshes(self, identifier, lod)]

    @staticmethod
    def mesh_payload(model, images, decals=None, reach=None):
        from .textures import png
        out = [{'positions': [v for row in mesh.positions for v in row],
                'normals': [v for row in mesh.normals for v in row],
                'uvs': [v for row in mesh.uvs for v in row], 'indices': mesh.indices,
                'texture': 'data:image/png;base64,' + base64.b64encode(images[i]).decode() if images[i] else None}
               for i, mesh in enumerate(model.meshes)]
        for i, decal in enumerate(decals or []):
            if decal:
                # Drawn by the viewer in the decal's own space: see decal_vertex_coordinates.
                width, height, rgba = decal['image']
                out[i]['decal'] = {'texture': 'data:image/png;base64,' + base64.b64encode(png(width, height, bytes(rgba))).decode(),
                                   'uvs': [round(v, 5) for row in decal['uvs'] for v in row]}
        for i, entry in enumerate(reach or []):
            if i < len(out):
                out[i]['skin'] = entry
        return out

    def new_project(self, label):
        identifier = secrets.token_hex(8)
        directory = self.projects / identifier
        directory.mkdir()
        return identifier, directory

    def finish_project(self, identifier, directory, manifest):
        (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        archive = directory / 'project.zip'
        with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED) as output:
            for path in directory.rglob('*'):
                if path.is_file() and path != archive:
                    output.write(path, path.relative_to(directory).as_posix())
        return {'id': identifier, 'download': f'/api/download?id={identifier}', 'folder': str(directory), 'manifest': manifest}

    def export(self, identifier, lod=0):
        actor, selected, model, colours = self.model(identifier, lod)
        images, warnings = self.model_images(identifier, lod)
        row = self.by_id.get(identifier, {})
        project, directory = self.new_project(actor['name'])
        (directory / 'model.obj').write_text(obj_export(model), encoding='utf-8')
        (directory / 'model.glb').write_bytes(glb_export(model, images))
        originals = directory / 'originals'
        originals.mkdir()
        (originals / actor['name']).write_bytes(actor['raw'])
        # Include every LOD and direct reference, plus textures from selected DME.
        dependencies = sorted(set(actor['dependencies'] + [basename(t) for t in model.textures] + row.get('appearanceTextures', [])))
        missing = []
        for name in dependencies:
            try:
                (originals / safe_asset_name(name)).write_bytes(self.packs.read(name))
            except (ValueError, OSError) as error:
                missing.append({'name': name, 'reason': str(error)})
        if row.get('kind') == 'skin':
            (directory / 'appearance.json').write_text(json.dumps({'entry': row,
                'parameters': self.asset_catalog.groups[row['shaderGroup']], 'previewIsApproximate': True}, indent=2), encoding='utf-8')
            if row.get('icon'):
                (directory / 'catalogue-icon.png').write_bytes(self.texture(row['icon']))
        return self.finish_project(project, directory, {'kind': 'asset-export', 'actor': actor['name'],
            'geometry': basename(selected['name']), 'catalogueEntry': row, **model.summary(), 'missingDependencies': missing,
            'warnings': warnings, 'inGameValidated': False})

    def build(self, text, name):
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{2,47}', name):
            raise ValueError('Name must start with a letter; use 3–48 letters, digits or underscores')
        mesh = parse_obj(text)
        template_name = 'RoadFlare_Base_LOD0.dme'
        template = Model(self.packs.read(template_name), self.layouts)
        data = build_static(template, mesh)
        checked = Model(data, self.layouts)
        project, directory = self.new_project(name)
        geometry, palette = name + '_LOD0.dme', name + '_LOD0.dma'
        (directory / geometry).write_bytes(data)
        (directory / palette).write_bytes(template.dmat)
        actor = ET.Element('ActorRuntime')
        ET.SubElement(actor, 'AnimationNetwork', fileName='', animSetName='')
        ET.SubElement(actor, 'Base', fileName=geometry, paletteName=palette, updateRadius='150.000000')
        ET.SubElement(actor, 'TextureAliases')
        ET.SubElement(actor, 'Lods')
        ET.SubElement(actor, 'CollisionData', fileName='', createAsKinematic='0', useBoundingBox='1')
        ET.SubElement(actor, 'Usage', actorUsage='0', borrowSkeleton='0', validatePcNpc='1')
        ET.SubElement(actor, 'MaterialType', type='METAL')
        (directory / (name + '.adr')).write_bytes(ET.tostring(actor, encoding='utf-8', xml_declaration=True))
        missing = []
        for texture in template.textures:
            try:
                (directory / safe_asset_name(texture)).write_bytes(self.packs.read(texture))
            except (ValueError, OSError) as error:
                missing.append({'name': basename(texture), 'reason': str(error)})
        colours = [next((basename(t) for t in template.textures if t.lower().endswith('_c.dds')), None)]
        images, warnings = self.texture_images(colours)
        (directory / 'model.glb').write_bytes(glb_export(checked, images))
        (directory / 'source.obj').write_text(text, encoding='utf-8')
        result = self.finish_project(project, directory, {'kind': 'experimental-static-prop', 'name': name,
            'template': template_name, **checked.summary(), 'missingDependencies': missing,
            'warnings': warnings, 'structureValidated': True, 'inGameValidated': False})
        result['preview'] = {'name': name, 'geometry': geometry, 'summary': checked.summary(),
                             'meshes': self.mesh_payload(checked, images), 'warnings': [
                                 'Experimental DME build. In-game loading is unverified; material is inherited from the road flare.']}
        return result


def safe_asset_name(name):
    name = basename(name)
    if (not name or name in ('.', '..') or re.search(r'[<>:"|?*\x00-\x1f]', name) or name.endswith((' ', '.'))
            or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', name)):
        raise ValueError('Unsafe asset filename')
    return name


class Handler(BaseHTTPRequestHandler):
    server_version = 'Z1BRAssetStudio/0.1'

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, *_):
        pass

    def allowed(self, mutation=False):
        host = self.headers.get('Host', '')
        allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        origin = self.headers.get('Origin')
        return host in allowed and (not origin or origin in {'http://' + h for h in allowed}) and (
            not mutation or secrets.compare_digest(self.headers.get('X-Studio-Token', ''), self.server.studio.token))

    def send(self, status, data, kind='application/json', filename=None):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {'error': 'Local access only'})
        request = urlsplit(self.path)
        query = parse_qs(request.query)
        arg = lambda key, default='': query.get(key, [default])[0]
        studio = self.server.studio
        try:
            if request.path == '/api/health':
                return self.send(200, {'application': 'z1br-asset-studio', 'version': '0.2'})
            if request.path == '/api/catalog':
                return self.send(200, {'models': studio.catalog, 'assets': len(studio.packs.entries),
                    'archives': studio.packs.archive_count, 'token': studio.token, 'projects': str(studio.projects),
                    'audit': {key: value for key, value in studio.asset_catalog.audit.items() if key != 'skippedMappings'}})
            if request.path == '/api/audit':
                return self.send(200, studio.asset_catalog.audit)
            if request.path == '/api/texture':
                return self.send(200, studio.texture(arg('name')), 'image/png')
            if request.path == '/api/model':
                return self.send(200, studio.payload(arg('id'), int(arg('lod', '0'))))
            if request.path == '/api/download':
                identifier = arg('id')
                if not re.fullmatch('[0-9a-f]{16}', identifier):
                    raise ValueError('Invalid project ID')
                return self.send(200, (studio.projects / identifier / 'project.zip').read_bytes(), 'application/zip', 'z1br-project.zip')
            files = {'/': ('index.html', 'text/html; charset=utf-8'),
                     '/style.css': ('style.css', 'text/css; charset=utf-8'),
                     '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                     '/viewer.js': ('viewer.js', 'text/javascript; charset=utf-8'),
                     '/example.obj': ('example.obj', 'text/plain; charset=utf-8')}
            if request.path in files:
                name, mime = files[request.path]
                return self.send(200, (HERE / 'web' / name).read_bytes(), mime)
            return self.send(404, {'error': 'Not found'})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, KeyError, OSError, ET.ParseError) as error:
            return self.send(400, {'error': str(error)})

    def do_POST(self):
        if not self.allowed(True):
            return self.send(403, {'error': 'Open the local studio before creating a project'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 9*1024*1024 or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('Expected JSON, at most 9 MiB')
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError('Incomplete request')
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError('Expected an object')
            studio = self.server.studio
            if self.path == '/api/export':
                return self.send(200, studio.export(str(body.get('id', '')), int(body.get('lod', 0))))
            if self.path == '/api/build':
                if not isinstance(body.get('obj'), str):
                    raise ValueError('Upload a triangulated OBJ file')
                return self.send(200, studio.build(body['obj'], body.get('name', '')))
            return self.send(404, {'error': 'Not found'})
        except (ValueError, TypeError, KeyError, OSError, ET.ParseError) as error:
            return self.send(400, {'error': str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=DEFAULT_ASSETS)
    parser.add_argument('--projects', type=Path, default=DEFAULT_PROJECTS)
    parser.add_argument('--server-data', type=Path, default=DEFAULT_SERVER_DATA, help='Local emulator data/2016 folder for cosmetic appearance mappings')
    parser.add_argument('--port', type=int, default=8095)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--check', action='store_true', help='Validate index, representative models and an OBJ round trip, then exit')
    args = parser.parse_args()
    if not args.check and not args.no_browser:
        try:
            with urlopen(f'http://127.0.0.1:{args.port}/api/health', timeout=1) as response:
                existing = json.load(response)
            if existing.get('application') == 'z1br-asset-studio':
                webbrowser.open(f'http://127.0.0.1:{args.port}')
                print('Opened the running Asset Studio in your browser.')
                return
        except (OSError, ValueError):
            pass
    studio = Studio(args.assets, args.projects, args.server_data)
    if args.check:
        for name in ('RoadFlare_Base.adr', 'Common_Props_Meat_MeatRaw.adr', 'SurvivorFemale_Skin_01.adr'):
            _, _, model, _ = studio.model(name)
            print(name, json.dumps(model.summary()))
            if not model.skinned:
                rebuilt = Model(build_static(model, parse_obj(obj_export(model))), studio.layouts)
                if model.summary()['triangles'] != rebuilt.summary()['triangles']:
                    raise ValueError('Round-trip triangle count mismatch')
        print(f'Checked {len(studio.packs.entries):,} indexed assets and {len(studio.catalog):,} model catalogue rows.')
        return
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.daemon_threads = True
    server.studio = studio
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'Z1BR Asset Studio: {url}\n{len(studio.catalog):,} models | {len(studio.packs.entries):,} assets\nProjects: {studio.projects}\nClose this process to stop the studio.', flush=True)
    if not args.no_browser:
        threading.Timer(.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as error:
        print(f'Asset Studio: {error}', file=sys.stderr)
        sys.exit(1)
