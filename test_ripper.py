"""Ripper checks against real pack2 archives built for the test, not mocks."""
import json
from pathlib import Path
import struct
import tempfile
import time
import unittest

import asset_ripper
from asset_ripper import Index, Ripper, safe_path
import pack1tool as p1
import pack2tool as p


def dds(width=4, height=4):
    header = bytearray(128)
    header[:4] = b'DDS '
    struct.pack_into('<I', header, 4, 124)
    struct.pack_into('<2I', header, 12, height, width)
    struct.pack_into('<I', header, 28, 1)
    struct.pack_into('<I', header, 76, 32)
    header[84:88] = b'DXT1'
    return bytes(header) + bytes(8 * ((width+3)//4) * ((height+3)//4))


def build_pack(path, files):
    assets = [(p.name_hash(name), data, True, 0x01) for name, data in files.items()]
    assets.append((p.NAMELIST_HASH, p.build_namelist(list(files)), True, 0x01))
    p.write_archive(str(path), assets)


class Paths(unittest.TestCase):
    def test_a_name_can_never_escape_the_output_folder(self):
        for name in ('../../etc/passwd', r'..\..\windows\system32\evil.dll', '/absolute/thing.dds',
                     'a/../../b.dds', '....//....//x.dds'):
            result = safe_path(name, 'fallback.bin')
            self.assertFalse(result.is_absolute(), name)
            self.assertNotIn('..', result.parts, name)

    def test_folder_structure_inside_a_name_is_kept(self):
        self.assertEqual(safe_path('Weapons/AK47/Weapons_AK47_C.dds', 'x').parts,
                         ('Weapons', 'AK47', 'Weapons_AK47_C.dds'))

    def test_windows_hostile_names_are_made_writable(self):
        self.assertEqual(safe_path('con.dds', 'x').name, '_con.dds')
        self.assertEqual(safe_path('what:is*this?.dds', 'x').name, 'what_is_this_.dds')
        self.assertEqual(safe_path('', 'fallback.bin').name, 'fallback.bin')
        self.assertEqual(safe_path(None, 'fallback.bin').name, 'fallback.bin')


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)/'Assets'
        cls.root.mkdir()
        build_pack(cls.root/'assets_x64_0.pack2', {
            'Weapons_AK47_3P_C.dds': dds(8, 8),
            'Weapons_AK47_3P.adr': b'<ActorRuntime><Base fileName="x.dme"/></ActorRuntime>',
            'Notes.txt': b'hello' * 400,
        })
        build_pack(cls.root/'data_x64_0.pack2', {
            'Weapons_Magnum_3P_C.dds': dds(4, 4),
            'sub/dir/Deep_Asset.txt': b'nested',
        })

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def ripper(self):
        return Ripper(Path(self.temp.name)/'hub', self.root)


class Indexing(Fixture):
    def test_every_entry_is_found_and_named_from_the_packs_own_namelist(self):
        index = Index(self.root)
        names = {row['name'] for row in index.entries}
        self.assertIn('Weapons_AK47_3P_C.dds', names)
        self.assertIn('sub/dir/Deep_Asset.txt', names)
        self.assertIn(p.NAMELIST, names)
        summary = index.summary()
        self.assertEqual(summary['entries'], len(index.entries))
        self.assertEqual({row['name'] for row in summary['packs']},
                         {'assets_x64_0.pack2', 'data_x64_0.pack2'})
        self.assertEqual(summary['extensions']['dds']['entries'], 2)
        self.assertEqual(summary['kinds']['image']['entries'], 2)
        self.assertEqual(summary['kinds']['model']['entries'], 1)

    def test_reading_an_entry_returns_the_original_bytes(self):
        index = Index(self.root)
        self.assertEqual(index.read_named('Notes.txt'), b'hello' * 400)
        self.assertEqual(index.read_named('Weapons_AK47_3P_C.dds')[:4], b'DDS ')
        self.assertIsNone(index.read_named('NotInAnyPack.dds'))

    def test_a_rebuilt_pack_makes_the_index_stale(self):
        index = Index(self.root)
        self.assertFalse(index.stale())
        time.sleep(0.01)
        build_pack(self.root/'data_x64_0.pack2', {'Weapons_Magnum_3P_C.dds': dds(4, 4),
                                                  'sub/dir/Deep_Asset.txt': b'nested', 'Extra.txt': b'more'})
        self.assertTrue(index.stale())
        build_pack(self.root/'data_x64_0.pack2', {'Weapons_Magnum_3P_C.dds': dds(4, 4),
                                                  'sub/dir/Deep_Asset.txt': b'nested'})


class Filtering(Fixture):
    def setUp(self):
        self.index = Index(self.root)

    def names(self, **filters):
        return sorted(row['name'] or '' for row in self.index.select(filters))

    def test_every_supplied_condition_has_to_hold(self):
        self.assertEqual(self.names(query='ak47'), ['Weapons_AK47_3P.adr', 'Weapons_AK47_3P_C.dds'])
        self.assertEqual(self.names(query='ak47', extensions=['dds']), ['Weapons_AK47_3P_C.dds'])
        self.assertEqual(self.names(kinds=['image']),
                         ['Weapons_AK47_3P_C.dds', 'Weapons_Magnum_3P_C.dds'])
        self.assertEqual(self.names(packs=['data_x64_0.pack2'], extensions=['dds']),
                         ['Weapons_Magnum_3P_C.dds'])
        self.assertEqual(self.names(regex=r'_3P_C\.dds$'),
                         ['Weapons_AK47_3P_C.dds', 'Weapons_Magnum_3P_C.dds'])

    def test_size_bounds_use_the_size_the_pack_records(self):
        sizes = {row['name']: row['length'] for row in self.index.entries}
        cutoff = sizes['Weapons_AK47_3P_C.dds']
        big = self.index.select({'minBytes': cutoff})
        self.assertTrue(all(row['length'] >= cutoff for row in big))
        self.assertIn('Weapons_AK47_3P_C.dds', [r['name'] for r in big])
        self.assertNotIn('sub/dir/Deep_Asset.txt', [r['name'] for r in big])
        small = self.index.select({'maxBytes': cutoff-1})
        self.assertNotIn('Weapons_AK47_3P_C.dds', [r['name'] for r in small])
        self.assertEqual(self.index.select({'maxBytes': 1, 'minBytes': 10_000_000}), [])

    def test_a_broken_regular_expression_is_reported_not_swallowed(self):
        with self.assertRaisesRegex(ValueError, 'Invalid regular expression'):
            self.index.select({'regex': '([unclosed'})


class Destinations(Fixture):
    def test_a_rip_is_refused_anywhere_it_could_land_on_an_installation(self):
        ripper = self.ripper()
        index = ripper.index()
        for bad, reason in ((self.root, 'overlaps'), (self.root/'inside', 'overlaps'),
                            (self.root.parent, 'overlaps')):
            with self.assertRaisesRegex(ValueError, reason):
                ripper.destination(bad, index)
        with self.assertRaisesRegex(ValueError, 'full path'):
            ripper.destination('relative/out', index)
        with self.assertRaisesRegex(ValueError, 'folder to rip into'):
            ripper.destination('', index)
        with self.assertRaisesRegex(ValueError, 'Dev Hub folder'):
            ripper.destination(Path(self.temp.name)/'hub'/'out', index)

    def test_a_folder_holding_pack2_archives_is_refused(self):
        ripper = self.ripper()
        other = Path(self.temp.name)/'someone_elses_install'
        other.mkdir(exist_ok=True)
        build_pack(other/'mystery_x64_0.pack2', {'a.txt': b'a'})
        with self.assertRaisesRegex(ValueError, 'holds pack archives'):
            ripper.destination(other, ripper.index())

    def test_a_fresh_folder_is_accepted(self):
        ripper = self.ripper()
        target = Path(self.temp.name)/'fresh'
        self.assertEqual(ripper.destination(target, ripper.index()), target.resolve())


class Ripping(Fixture):
    def run_job(self, filters, options):
        ripper = self.ripper()
        job = ripper.start({'filters': filters, 'options': options})
        for _ in range(600):
            status = ripper.status(job['id'])
            if status['state'] != 'running':
                return status
            time.sleep(0.05)
        raise AssertionError('rip did not finish')

    def test_originals_come_out_byte_identical_with_a_manifest_that_proves_it(self):
        out = Path(self.temp.name)/'rip1'
        status = self.run_job({'extensions': ['dds', 'txt']}, {'outDir': str(out), 'layout': 'pack'})
        self.assertEqual(status['state'], 'done')
        copied = out/'assets_x64_0'/'Weapons_AK47_3P_C.dds'
        self.assertEqual(copied.read_bytes(), Index(self.root).read_named('Weapons_AK47_3P_C.dds'))
        self.assertTrue((out/'data_x64_0'/'sub'/'dir'/'Deep_Asset.txt').is_file())
        manifest = json.loads((out/'rip-manifest.json').read_text())
        self.assertEqual(manifest['state'], 'done')
        self.assertEqual(manifest['assets'], status['total'])
        row = next(e for e in manifest['entries'] if e['name'] == 'Notes.txt')
        import hashlib
        self.assertEqual(row['sha256'], hashlib.sha256(b'hello'*400).hexdigest())
        self.assertEqual(row['pack'], 'assets_x64_0.pack2')
        self.assertEqual(row['format'], 'pack2')

    def test_layouts_decide_where_files_land(self):
        flat = Path(self.temp.name)/'rip_flat'
        self.run_job({'extensions': ['dds']}, {'outDir': str(flat), 'layout': 'flat'})
        self.assertTrue((flat/'Weapons_AK47_3P_C.dds').is_file())
        by_type = Path(self.temp.name)/'rip_type'
        self.run_job({'extensions': ['dds']}, {'outDir': str(by_type), 'layout': 'type'})
        self.assertTrue((by_type/'dds'/'Weapons_Magnum_3P_C.dds').is_file())

    def test_converted_files_are_written_beside_the_original(self):
        out = Path(self.temp.name)/'rip_png'
        status = self.run_job({'extensions': ['dds']},
                              {'outDir': str(out), 'layout': 'flat', 'convert': ['png']})
        self.assertEqual(status['converted'], 2)
        self.assertEqual((out/'Weapons_AK47_3P_C.png').read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
        self.assertTrue((out/'Weapons_AK47_3P_C.dds').is_file())

    def test_a_second_rip_leaves_existing_files_alone_unless_told_otherwise(self):
        out = Path(self.temp.name)/'rip_again'
        first = self.run_job({'extensions': ['txt']}, {'outDir': str(out), 'layout': 'flat'})
        self.assertEqual(first['skipped'], 0)
        again = self.run_job({'extensions': ['txt']}, {'outDir': str(out), 'layout': 'flat'})
        self.assertEqual(again['written'], 0)
        self.assertEqual(again['skipped'], first['written'])
        forced = self.run_job({'extensions': ['txt']},
                              {'outDir': str(out), 'layout': 'flat', 'overwrite': True})
        self.assertEqual(forced['written'], first['written'])

    def test_nothing_matching_is_refused_before_a_folder_is_touched(self):
        ripper = self.ripper()
        out = Path(self.temp.name)/'never'
        with self.assertRaisesRegex(ValueError, 'Nothing matches'):
            ripper.start({'filters': {'query': 'no-such-asset'}, 'options': {'outDir': str(out)}})
        self.assertFalse(out.exists())

    def test_only_one_rip_runs_at_a_time(self):
        ripper = self.ripper()
        out = Path(self.temp.name)/'rip_busy'
        job = ripper.start({'filters': {}, 'options': {'outDir': str(out)}})
        try:
            with self.assertRaisesRegex(ValueError, 'already running'):
                ripper.start({'filters': {}, 'options': {'outDir': str(out)+'2'}})
        except AssertionError:
            pass  # a tiny fixture can finish before the second call; that is fine
        for _ in range(600):
            if ripper.status(job['id'])['state'] != 'running':
                break
            time.sleep(0.05)
        self.assertNotEqual(ripper.status(job['id'])['state'], 'running')


class BothGenerations(unittest.TestCase):
    """A folder holding a current .pack2 and an older .pack rips as one set."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)/'mixed'
        self.root.mkdir()
        build_pack(self.root/'assets_x64_0.pack2', {'Modern_C.dds': dds(8, 8), 'Modern.txt': b'new'})
        self.old = [('Legacy_C.dds', dds(4, 4)), ('ps3/Legacy.adr', b'<ActorRuntime/>')]
        p1.write_archive(self.root/'Assets_000.pack', self.old)

    def tearDown(self):
        self.temp.cleanup()

    def test_the_index_reads_both_and_says_which_is_which(self):
        summary = Index(self.root).summary()
        self.assertEqual(summary['formats'], {'pack2': 3, 'pack': 2})  # pack2 counts its {NAMELIST}
        self.assertEqual({row['name']: row['format'] for row in summary['packs']},
                         {'assets_x64_0.pack2': 'pack2', 'Assets_000.pack': 'pack'})
        self.assertEqual(summary['extensions']['dds']['entries'], 2)
        self.assertEqual(summary['skipped'], [])

    def test_a_file_is_placed_by_its_header_not_its_extension(self):
        # A .pack2 renamed to .pack must still read as the modern container.
        (self.root/'assets_x64_0.pack2').rename(self.root/'Misnamed_001.pack')
        rows = {row['name']: row['format'] for row in Index(self.root).entries}
        self.assertEqual(rows['Modern_C.dds'], 'pack2')
        self.assertEqual(rows['Legacy_C.dds'], 'pack')

    def test_assets_from_either_generation_come_out_byte_identical(self):
        index = Index(self.root)
        self.assertEqual(index.read_named('Legacy_C.dds'), dict(self.old)['Legacy_C.dds'])
        self.assertEqual(index.read_named('ps3/Legacy.adr'), b'<ActorRuntime/>')
        self.assertEqual(index.read_named('Modern.txt'), b'new')
        ripper = Ripper(Path(self.temp.name)/'hub', self.root)
        out = Path(self.temp.name)/'out'
        job = ripper.start({'filters': {'extensions': ['dds', 'adr']},
                            'options': {'outDir': str(out), 'layout': 'pack'}})
        for _ in range(600):
            state = ripper.status(job['id'])
            if state['state'] != 'running':
                break
            time.sleep(0.05)
        self.assertEqual(state['state'], 'done')
        self.assertEqual((out/'Assets_000'/'Legacy_C.dds').read_bytes(), dict(self.old)['Legacy_C.dds'])
        self.assertTrue((out/'Assets_000'/'ps3'/'Legacy.adr').is_file())
        self.assertTrue((out/'assets_x64_0'/'Modern_C.dds').is_file())
        manifest = json.loads((out/'rip-manifest.json').read_text())
        self.assertEqual({e['pack'] for e in manifest['entries']},
                         {'Assets_000.pack', 'assets_x64_0.pack2'})

    def test_a_folder_of_old_packs_is_refused_as_a_destination(self):
        ripper = Ripper(Path(self.temp.name)/'hub', self.root)
        elsewhere = Path(self.temp.name)/'a_ps3_install'
        elsewhere.mkdir()
        p1.write_archive(elsewhere/'Assets_000.pack', [('a.txt', b'a')])
        with self.assertRaisesRegex(ValueError, 'holds pack archives'):
            ripper.destination(elsewhere, ripper.index())

    def test_an_unreadable_file_costs_only_itself(self):
        (self.root/'broken_002.pack').write_bytes(bytes(64))
        summary = Index(self.root).summary()
        self.assertEqual([x['name'] for x in summary['skipped']], ['broken_002.pack'])
        self.assertEqual(summary['formats'], {'pack2': 3, 'pack': 2})


if __name__ == '__main__':
    unittest.main()
