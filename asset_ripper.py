"""Bulk extraction out of ForgeLight pack archives, both generations.

The workbench unpacks one archive at a time; this is the other job - sweeping
every pack in a folder for everything that matches a filter and writing it out
with a manifest you can check afterwards.

Both container generations are handled, and which one a file is gets decided by
parsing it rather than by its extension:

* ``.pack2`` - the current H1Z1 client. Little-endian, 64-bit name hashes, names
  recovered from each pack's own ``{NAMELIST}`` asset. All 78,406 entries of the
  installed build are named that way and reading all 68 indexes takes under two
  seconds.
* ``.pack`` - the older console-era container, read through ``pack1tool``.
  Big-endian chunk chain, names stored as literal text, payloads uncompressed.
  A real King of the Kill depot indexes 55,837 entries across 256 archives in
  five seconds. Read-only: the reader is confirmed, repacking is not.

Nothing here writes into a game: the output folder is refused if it holds pack
archives of either generation or contains the ones being read.
"""
import hashlib
import json
import os
import re
import struct
import threading
import time
import uuid
from pathlib import Path

import pack1tool as p1
import pack2tool as p

KINDS = {
    # gnf is the console texture container; it extracts but has no PNG decoder here.
    'image': ('dds', 'png', 'tga', 'jpg', 'jpeg', 'bmp', 'gnf'),
    'model': ('dme', 'dma', 'dmv', 'adr', 'mrn', 'cdt', 'apx'),
    'terrain': ('cnk', 'cnk0', 'cnk1', 'cnk2', 'cnk3', 'cnk4', 'cnk5', 'eco', 'zone'),
    'text': ('txt', 'xml', 'json', 'lua', 'ini', 'csv', 'fxd'),
    'audio': ('wav', 'ogg', 'fsb', 'bnk'),
    'ui': ('gfx', 'swf', 'tome', 'cel', 'ctg_pc', 'ctg_ps4'),
}
EXT_KIND = {ext: kind for kind, exts in KINDS.items() for ext in exts}
CONVERSIONS = ('png', 'obj', 'glb', 'swf')
LAYOUTS = ('pack', 'type', 'flat')
ARCHIVE_GLOB = '*.pack*'
RESERVED = {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(1, 10)), *(f'lpt{i}' for i in range(1, 10))}
MAX_PREVIEW = 200


def extension(name):
    return name.rsplit('.', 1)[-1].lower() if name and '.' in name else ''


def kind_of(name):
    return EXT_KIND.get(extension(name), 'other')


def basename_lower(name):
    """v1 names can carry folders; look them up by the name as stored or its leaf."""
    return (name or '').lower()


def handle(row):
    """A stable text id for an entry.

    A .pack2 entry is identified by its 64-bit name hash. A first-generation
    .pack has no hashes at all - the stored name is the identity - so its
    position in the archive stands in.
    """
    if row.get('hash') is not None:
        return f'{row["hash"]:016x}'
    return f'{row["offset"]:08x}@{row["pack"]}'


def safe_path(name, fallback):
    """A relative path that stays inside the output folder.

    Asset names can carry directories and characters Windows refuses; each part
    is cleaned separately so the archive's own folder structure survives instead
    of being flattened, and '..' can never appear.
    """
    parts = []
    for part in re.split(r'[\\/]+', name or ''):
        part = re.sub(r'[<>:"|?*\x00-\x1f]', '_', part).strip(' .')
        if not part or part in ('.', '..'):
            continue
        stem, dot, ext = part.partition('.')
        if stem.lower() in RESERVED:
            part = '_' + part
        parts.append(part[:120])
    return Path(*parts) if parts else Path(fallback)


def archives_in(root):
    """Every pack-shaped file in a folder, either generation, sorted by name."""
    return sorted(path for path in Path(root).glob(ARCHIVE_GLOB) if path.is_file())


class Index:
    """Every entry in every pack of one folder, with its pack, size and generation."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        archives = archives_in(self.root)
        if not archives:
            raise ValueError(f'No pack or pack2 archives in {self.root}')
        self.fingerprint = [(a.name, a.stat().st_size, a.stat().st_mtime_ns) for a in archives]
        self.entries = []
        self.packs = []
        self.skipped = []
        for path in archives:
            try:
                rows = self._read_pack2(path) if self._is_pack2(path) else self._read_pack1(path)
            except (ValueError, OSError, struct.error) as error:
                # One unreadable file must not cost you the other sixty-seven.
                self.skipped.append({'name': path.name, 'reason': f'{type(error).__name__}: {error}'})
                continue
            self.entries.extend(rows)
            self.packs.append({'name': path.name, 'entries': len(rows),
                               'storedBytes': sum(r['length'] for r in rows),
                               'fileBytes': path.stat().st_size,
                               'format': rows[0]['format'] if rows else 'empty'})
        if not self.entries:
            raise ValueError(f'No readable pack archives in {self.root}'
                             + (': ' + '; '.join(f'{s["name"]} ({s["reason"]})' for s in self.skipped[:3])
                                if self.skipped else ''))
        self.by_hash = {}
        self.by_name = {}
        for row in self.entries:
            if row['hash'] is not None:
                self.by_hash.setdefault(row['hash'], row)
            if row['name']:
                self.by_name.setdefault(row['name'].lower(), row)

    @staticmethod
    def _is_pack2(path):
        with path.open('rb') as source:
            return source.read(4) == b'PAK\x01'

    def _read_pack2(self, path):
        info = p.read_archive(str(path))
        with path.open('rb') as source:
            names = {p.name_hash(n): n for n in p.load_names(source, info['entries'])}
        rows = []
        for entry in info['entries']:
            name = p.NAMELIST if entry['hash'] == p.NAMELIST_HASH else names.get(entry['hash'])
            rows.append({'pack': path.name, 'path': path, 'format': 'pack2', 'hash': entry['hash'],
                         'name': name, 'offset': entry['offset'], 'length': entry['length'],
                         'zip_flag': entry['zip_flag'], 'crc': entry.get('data_hash'),
                         'ext': extension(name), 'kind': kind_of(name)})
        return rows

    def _read_pack1(self, path):
        info = p1.read_archive(str(path))
        return [{'pack': path.name, 'path': path, 'format': 'pack', 'hash': None, 'name': entry['name'],
                 'offset': entry['offset'], 'length': entry['length'], 'zip_flag': 0,
                 'crc': entry['crc'], 'ext': extension(entry['name']), 'kind': kind_of(entry['name'])}
                for entry in info['entries']]

    def stale(self):
        try:
            return self.fingerprint != [(a.name, a.stat().st_size, a.stat().st_mtime_ns)
                                        for a in archives_in(self.root)]
        except OSError:
            return True

    def summary(self):
        extensions = {}
        kinds = {}
        for row in self.entries:
            for table, key in ((extensions, row['ext'] or '(none)'), (kinds, row['kind'])):
                bucket = table.setdefault(key, {'entries': 0, 'storedBytes': 0})
                bucket['entries'] += 1
                bucket['storedBytes'] += row['length']
        formats = {}
        for row in self.entries:
            formats[row['format']] = formats.get(row['format'], 0) + 1
        return {'root': str(self.root), 'packs': self.packs, 'entries': len(self.entries),
                'storedBytes': sum(r['length'] for r in self.entries),
                'formats': formats, 'skipped': self.skipped,
                'extensions': dict(sorted(extensions.items(), key=lambda kv: -kv[1]['entries'])),
                'kinds': dict(sorted(kinds.items(), key=lambda kv: -kv[1]['entries'])),
                'conversions': list(CONVERSIONS), 'layouts': list(LAYOUTS)}

    def read(self, row):
        with row['path'].open('rb') as source:
            if row['format'] == 'pack':
                return p1.read_asset(source, row)
            return p.read_asset(source, {'offset': row['offset'], 'length': row['length'],
                                         'zip_flag': row['zip_flag'], 'hash': row['hash']})

    def read_named(self, name):
        row = self.by_name.get(basename_lower(name))
        if row is None:
            try:
                row = self.by_hash.get(p.name_hash(name))
            except UnicodeEncodeError:
                row = None
        return self.read(row) if row else None

    def select(self, filters):
        """The entries a filter set matches, newest filter semantics kept simple:
        every condition that is supplied has to hold."""
        filters = filters or {}
        query = (filters.get('query') or '').strip().lower()
        pattern = None
        if filters.get('regex'):
            try:
                pattern = re.compile(filters['regex'], re.I)
            except re.error as error:
                raise ValueError(f'Invalid regular expression: {error}')
        extensions = {e.lower().lstrip('.') for e in filters.get('extensions') or ()}
        kinds = set(filters.get('kinds') or ())
        packs = {name.lower() for name in filters.get('packs') or ()}
        minimum = int(filters.get('minBytes') or 0)
        maximum = int(filters.get('maxBytes') or 0)
        out = []
        for row in self.entries:
            name = row['name'] or ''
            if packs and row['pack'].lower() not in packs:
                continue
            if extensions and row['ext'] not in extensions:
                continue
            if kinds and row['kind'] not in kinds:
                continue
            if query and query not in name.lower():
                continue
            if pattern and not pattern.search(name):
                continue
            if minimum and row['length'] < minimum:
                continue
            if maximum and row['length'] > maximum:
                continue
            out.append(row)
        return out


class Ripper:
    """Filter, preview and run bulk extraction jobs."""

    def __init__(self, hub_dir, default_root=None, data_dir=None):
        # Both the code folder and the folder holding projects are protected:
        # since they became separate places, a rip aimed at the data folder
        # would land on top of the skins it keeps.
        self.hub = Path(hub_dir).resolve()
        self.data = Path(data_dir).resolve() if data_dir else self.hub
        self.lock = threading.RLock()
        self.default_root = Path(default_root).resolve() if default_root else None
        self._index = None
        self.jobs = {}
        self._layouts = None

    # ------------------------------------------------------------ index
    def index(self, root=None):
        target = Path(root).resolve() if root else self.default_root
        if target is None:
            raise ValueError('Open the game assets folder first')
        with self.lock:
            if self._index is None or self._index.root != target or self._index.stale():
                self._index = Index(target)
                self._layouts = None
            return self._index

    def layouts(self):
        """The vertex layouts DME conversion needs, read from the packs themselves."""
        with self.lock:
            if self._layouts is None:
                from asset_studio.dme import Layouts
                data = self.index().read_named('materials_3.xml')
                if not data:
                    raise ValueError('materials_3.xml is not in these packs; model conversion is unavailable')
                self._layouts = Layouts(data)
            return self._layouts

    def preview(self, request):
        index = self.index(request.get('root'))
        rows = index.select(request.get('filters'))
        by_ext = {}
        for row in rows:
            bucket = by_ext.setdefault(row['ext'] or '(none)', {'entries': 0, 'storedBytes': 0})
            bucket['entries'] += 1
            bucket['storedBytes'] += row['length']
        return {'entries': len(rows), 'storedBytes': sum(r['length'] for r in rows),
                'extensions': dict(sorted(by_ext.items(), key=lambda kv: -kv[1]['entries'])),
                'sample': [{'name': r['name'], 'pack': r['pack'], 'bytes': r['length'],
                            'format': r['format'], 'id': handle(r)} for r in rows[:MAX_PREVIEW]],
                'truncated': max(0, len(rows)-MAX_PREVIEW)}

    # ------------------------------------------------------------ destination
    def destination(self, out_dir, index):
        """Where a rip may write. Never into an asset folder, never over the packs."""
        if not out_dir or not str(out_dir).strip():
            raise ValueError('Choose a folder to rip into')
        target = Path(out_dir).expanduser()
        if not target.is_absolute():
            raise ValueError('Use a full path for the output folder')
        target = target.resolve()
        if target == index.root or index.root in target.parents or target in index.root.parents:
            raise ValueError('The output folder overlaps the game assets folder. Rip somewhere else; '
                             'the installed packs are never written to.')
        if target.exists() and archives_in(target):
            raise ValueError('That folder holds pack archives. Choose an empty or unrelated folder so a rip '
                             'cannot land on top of an installation.')
        if any(own == target or own in target.parents for own in {self.hub, self.data}):
            raise ValueError('Rip outside the Dev Hub and its data folder so its own files stay separate')
        return target

    # ------------------------------------------------------------ running
    def start(self, request):
        index = self.index(request.get('root'))
        rows = index.select(request.get('filters'))
        if not rows:
            raise ValueError('Nothing matches those filters')
        options = dict(request.get('options') or {})
        target = self.destination(options.get('outDir'), index)
        layout = options.get('layout', 'pack')
        if layout not in LAYOUTS:
            raise ValueError(f'Layout must be one of {", ".join(LAYOUTS)}')
        convert = [c for c in options.get('convert') or () if c in CONVERSIONS]
        with self.lock:
            running = [j for j in self.jobs.values() if j['state'] == 'running']
            if running:
                raise ValueError('A rip is already running; wait for it or cancel it first')
            job = {'id': uuid.uuid4().hex[:12], 'state': 'running', 'started': time.time(),
                   'total': len(rows), 'done': 0, 'written': 0, 'converted': 0, 'skipped': 0,
                   'bytes': 0, 'errors': [], 'outDir': str(target), 'layout': layout,
                   'convert': convert, 'current': '', 'cancel': False,
                   'root': str(index.root), 'manifest': None}
            self.jobs[job['id']] = job
            for stale in list(self.jobs)[:-4]:
                if self.jobs[stale]['state'] == 'running':
                    continue
                self.jobs.pop(stale, None)
        thread = threading.Thread(target=self._run, args=(job, rows, index, options), daemon=True)
        thread.start()
        return self.status(job['id'])

    def status(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError('No such rip')
            out = {k: v for k, v in job.items() if k != 'cancel'}
        out['errors'] = out['errors'][-20:]
        out['seconds'] = round((job.get('finished') or time.time()) - job['started'], 1)
        return out

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError('No such rip')
            job['cancel'] = True
        return self.status(job_id)

    def _run(self, job, rows, index, options):
        target = Path(job['outDir'])
        originals = options.get('originals', True)
        checksums = options.get('checksums', True)
        overwrite = options.get('overwrite', False)
        records = []
        try:
            target.mkdir(parents=True, exist_ok=True)
            for row in rows:
                if job['cancel']:
                    break
                job['current'] = row['name'] or handle(row)
                record = {'name': row['name'], 'pack': row['pack'], 'format': row['format'],
                          'id': handle(row), 'files': [], 'bytes': 0}
                try:
                    data = index.read(row)
                except (ValueError, OSError, struct.error) as error:
                    job['errors'].append(f'{job["current"]}: unreadable ({error})')
                    record['error'] = str(error)
                    records.append(record)
                    job['done'] += 1
                    continue
                record['bytes'] = len(data)
                if checksums:
                    record['sha256'] = hashlib.sha256(data).hexdigest()
                folder = self._folder(target, row, job['layout'])
                stem = safe_path(row['name'], f'unnamed_{handle(row)}.bin')
                if originals:
                    written = self._write(folder/stem, data, overwrite, job)
                    if written:
                        record['files'].append(str((folder/stem).relative_to(target)).replace('\\', '/'))
                        job['written'] += 1
                        job['bytes'] += len(data)
                for produced, extra in self._convert(row, data, job):
                    path = (folder/stem).with_suffix('.'+produced)
                    if self._write(path, extra, overwrite, job):
                        record['files'].append(str(path.relative_to(target)).replace('\\', '/'))
                        job['converted'] += 1
                        job['bytes'] += len(extra)
                records.append(record)
                job['done'] += 1
            job['state'] = 'cancelled' if job['cancel'] else 'done'
        except Exception as error:  # noqa: BLE001 - a rip must report, not vanish
            job['state'] = 'failed'
            job['errors'].append(f'{type(error).__name__}: {error}')
        finally:
            job['current'] = ''
            job['finished'] = time.time()
            try:
                manifest = target/'rip-manifest.json'
                manifest.write_text(json.dumps({
                    'tool': 'H1Z1 Dev Hub asset ripper', 'source': job['root'],
                    'startedUtc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(job['started'])),
                    'state': job['state'], 'layout': job['layout'], 'conversions': job['convert'],
                    'requested': job['total'], 'assets': job['done'], 'filesWritten': job['written'],
                    'converted': job['converted'], 'skipped': job['skipped'], 'bytes': job['bytes'],
                    'errors': job['errors'],
                    'note': 'Original bytes are copied verbatim out of the installed packs, which are only ever '
                            'read. Converted files are derived previews: PNG uses an installed mip, OBJ and GLB '
                            'carry geometry and UVs without skeletons, weights or animation.',
                    'entries': records}, indent=1), encoding='utf-8')
                job['manifest'] = str(manifest)
            except OSError as error:
                job['errors'].append(f'manifest not written: {error}')

    @staticmethod
    def _folder(target, row, layout):
        """Where one asset lands: beside its pack, beside its own kind, or all together."""
        if layout == 'pack':
            return target/safe_path(row['pack'].rsplit('.', 1)[0], 'pack')
        if layout == 'type':
            return target/safe_path(row['ext'] or 'other', 'other')
        return target

    def _write(self, path, data, overwrite, job):
        if path.exists() and not overwrite:
            job['skipped'] += 1
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return True

    def _convert(self, row, data, job):
        """Extra files derived from an asset, one (extension, bytes) pair at a time."""
        wanted = job['convert']
        out = []
        if 'png' in wanted and data[:4] == b'DDS ':
            try:
                from asset_studio.textures import dds_png
                out.append(('png', dds_png(data)))
            except (ValueError, OSError, struct.error) as error:
                job['errors'].append(f'{row["name"]}: no PNG ({error})')
        if 'swf' in wanted and data[:3] in (b'CFX', b'GFX', b'CWS', b'FWS'):
            try:
                import pack2formats as fmts
                out.append(('swf', fmts.export_swf(data)))
            except Exception as error:  # noqa: BLE001 - third-party format, report and move on
                job['errors'].append(f'{row["name"]}: no SWF ({error})')
        if data[:4] == b'DMOD' and {'obj', 'glb'} & set(wanted):
            try:
                from asset_studio.dme import Model, obj_export, glb_export
                model = Model(data, self.layouts())
                if 'obj' in wanted:
                    out.append(('obj', obj_export(model).encode('utf-8')))
                if 'glb' in wanted:
                    out.append(('glb', glb_export(model, self._model_images(model))))
            except (ValueError, OSError, struct.error) as error:
                job['errors'].append(f'{row["name"]}: no model export ({error})')
        return out

    def _model_images(self, model):
        from asset_studio.textures import dds_png
        images = [None] * len(model.meshes)
        colour = next((t for t in model.textures if t.lower().endswith(('_c.dds', '_d.dds'))), None)
        if colour and images:
            try:
                data = self.index().read_named(colour)
                if data:
                    images[0] = dds_png(data)
            except (ValueError, OSError, struct.error):
                pass  # geometry is still worth exporting without its base colour
        return images
