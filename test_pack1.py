"""First-generation .pack container: the reader, and the workbench opening one.

Two layers. The synthetic classes round-trip the reader against archives this
module writes itself and pin what has to happen when a file is NOT one of these -
it is refused, loudly, rather than read as something else. RealDepot runs the
same reader over an installed console-era King of the Kill depot, which is what
took the layout from written-to-spec to confirmed, and is skipped when no depot
is present.
"""
import binascii
from pathlib import Path
import struct
import tempfile
import math
import gzip
import unittest
import xml.etree.ElementTree as ET
from unittest import mock
import time
import json

import pack1tool as p1
import pack2tool as p2
import pack2editor as hub
import skinmaker
from asset_ripper import Index
from asset_studio.studio import Studio
from asset_studio.packs1 import Packs1
from asset_studio import paintmask
import tempfile as _tf
import shutil as _shutil

# Every folder these tests make is removed when the module finishes. They used to
# be left behind - a Studio cache, a built pack, an extracted snapshot each time -
# and a few hundred runs of that is what filled the system drive.
_made_here = []
_mkdtemp = _tf.mkdtemp


def _tracked_mkdtemp(*args, **kwargs):
    made = _mkdtemp(*args, **kwargs)
    _made_here.append(made)
    return made


def setUpModule():
    _tf.mkdtemp = _tracked_mkdtemp


def tearDownModule():
    _tf.mkdtemp = _mkdtemp
    for made in _made_here:
        _shutil.rmtree(made, ignore_errors=True)
    _made_here.clear()


# A real console-era King of the Kill depot, if this machine has one.
DEPOT = Path(r'E:/Program Files (x86)/Steam/steamapps/content/app_433850/depot_433851/Resources/Assets')
JUST_SURVIVE = Path(r'E:/Program Files (x86)/Steam/steamapps/common/Just Survive/Resources/Assets')


FILES = [('Weapons_AK47_C.dds', b'DDS ' + bytes(300)),
         ('sub/dir/Notes.txt', b'hello' * 60),
         ('Actor.adr', b'<ActorRuntime/>')]


class Format(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'Assets_000.pack'

    def tearDown(self):
        self.temp.cleanup()

    def test_a_written_archive_reads_back_byte_for_byte(self):
        p1.write_archive(self.path, FILES)
        info = p1.read_archive(self.path)
        self.assertEqual(info['version'], 1)
        self.assertEqual([e['name'] for e in info['entries']], [name for name, _ in FILES])
        with self.path.open('rb') as source:
            for entry, (name, data) in zip(info['entries'], FILES):
                self.assertEqual(p1.read_asset(source, entry), data, name)
                self.assertIs(p1.verify(entry, data), True, name)

    def test_the_chunk_chain_is_followed_across_several_chunks(self):
        p1.write_archive(self.path, FILES, per_chunk=1)
        info = p1.read_archive(self.path)
        self.assertEqual(info['chunks'], 3)
        self.assertEqual(len(info['entries']), 3)

    def test_a_pack2_is_never_mistaken_for_a_pack(self):
        other = Path(self.temp.name)/'assets_x64_0.pack2'
        p2.write_archive(str(other), [(p2.name_hash('a.txt'), b'a', True, 1)])
        self.assertFalse(p1.looks_like(other))
        with self.assertRaises(p1.NotPack1):
            p1.read_archive(other)

    def test_a_corrupt_header_is_refused_rather_than_read_as_something_else(self):
        cases = {
            'count beyond any real archive': struct.pack('>2I', 0, 10_000_000) + bytes(64),
            'payload past the end of the file': struct.pack('>2I', 0, 1) + struct.pack('>I', 4) + b'a.gz'
                                               + struct.pack('>3I', 0, 1 << 30, 0),
            'name length out of range': struct.pack('>2I', 0, 1) + struct.pack('>I', 99999) + b'a',
            'next chunk points backwards': struct.pack('>2I', 4, 1) + struct.pack('>I', 1) + b'a'
                                           + struct.pack('>3I', 0, 0, 0),
            'truncated record': struct.pack('>2I', 0, 2) + struct.pack('>I', 1) + b'a',
        }
        for reason, blob in cases.items():
            self.path.write_bytes(blob)
            with self.assertRaises(p1.NotPack1, msg=reason):
                p1.read_archive(self.path)

    def test_a_control_character_in_a_name_is_refused(self):
        body = struct.pack('>2I', 0, 1) + struct.pack('>I', 4) + b'a\x00b\x01' + struct.pack('>3I', 0, 0, 0)
        self.path.write_bytes(body + bytes(16))
        with self.assertRaisesRegex(p1.NotPack1, 'control characters'):
            p1.read_archive(self.path)

    def test_a_wrong_checksum_is_reported_not_raised(self):
        p1.write_archive(self.path, FILES)
        entry = p1.read_archive(self.path)['entries'][0]
        self.assertIs(p1.verify(entry, b'different bytes'), False)
        self.assertIsNone(p1.verify({'crc': 0}, b'anything'))


class Workbench(unittest.TestCase):
    """The workbench opens a .pack beside a .pack2 and refuses to write to it."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        p1.write_archive(self.root/'Assets_000.pack', FILES)
        p2.write_archive(str(self.root/'assets_x64_0.pack2'),
                         [(p2.name_hash('Modern.dds'), b'DDS ' + bytes(60), True, 1),
                          (p2.NAMELIST_HASH, p2.build_namelist(['Modern.dds']), True, 1)])
        self.archives = hub.STATE.add_path(str(self.root))

    def tearDown(self):
        hub.STATE.close([hub.STATE.index_of(a) for a in self.archives])
        self.temp.cleanup()

    def test_both_generations_are_picked_up_from_one_folder(self):
        self.assertEqual({Path(a.path).name for a in self.archives},
                         {'Assets_000.pack', 'assets_x64_0.pack2'})

    def test_a_pack_lists_its_assets_with_the_names_it_stores(self):
        archive = next(a for a in self.archives if a.name.endswith('.pack'))
        archive.load()
        self.assertEqual(archive.version, 1)
        self.assertTrue(archive.read_only)
        names = {e['name'] for e in archive.current()}
        self.assertEqual(names, {name for name, _ in FILES})
        wanted = next(e for e in archive.current() if e['name'] == 'Weapons_AK47_C.dds')
        self.assertEqual(archive.get_data(wanted['hash']), dict(FILES)['Weapons_AK47_C.dds'])
        self.assertEqual(wanted['kind'], 'image')
        self.assertFalse(wanted['compressed'])

    def test_every_way_of_writing_to_a_pack_is_refused_with_a_reason(self):
        archive = next(a for a in self.archives if a.name.endswith('.pack'))
        archive.load()
        entry = next(iter(archive.entries))
        for call in (lambda: archive.replace(entry, b'x'),
                     lambda: archive.add('new.txt', b'x'),
                     lambda: archive.delete([entry]),
                     lambda: archive.rename(entry, 'other.txt'),
                     lambda: archive.revert([entry]),
                     lambda: archive.set_compressed(entry, True),
                     lambda: archive.save()):
            with self.assertRaisesRegex(ValueError, 'does not write them'):
                call()
        self.assertEqual(archive.pending(), 0)

    def test_the_pack2_beside_it_is_still_fully_writable(self):
        archive = next(a for a in self.archives if a.name.endswith('.pack2'))
        archive.load()
        self.assertEqual(archive.version, 2)
        self.assertFalse(archive.read_only)
        archive.add('Extra.txt', b'fine')
        self.assertEqual(archive.pending(), 1)


@unittest.skipUnless(DEPOT.is_dir(), 'Console-era .pack depot unavailable')
class RealDepot(unittest.TestCase):
    """The checks that took the reader from written-to-spec to confirmed."""

    @classmethod
    def setUpClass(cls):
        cls.packs = sorted(DEPOT.glob('*.pack'))

    def test_every_archive_in_the_depot_parses(self):
        self.assertGreater(len(self.packs), 100)
        total = 0
        for path in self.packs:
            info = p1.read_archive(path)
            self.assertEqual(info['version'], 1)
            self.assertGreaterEqual(info['chunks'], 1)
            self.assertTrue(info['entries'])
            total += len(info['entries'])
        self.assertGreater(total, 50_000)

    def test_stored_checksums_match_the_payloads(self):
        # Every entry of a spread of archives, read and checked byte for byte.
        checked = 0
        for path in self.packs[::64]:
            info = p1.read_archive(path)
            with path.open('rb') as source:
                for entry in info['entries']:
                    self.assertIs(p1.verify(entry, p1.read_asset(source, entry)), True,
                                  f'{path.name}:{entry["name"]}')
                    checked += 1
        self.assertGreater(checked, 500)

    def test_names_are_plain_text_and_unique_across_the_depot(self):
        seen = {}
        for path in self.packs:
            for entry in p1.read_archive(path)['entries']:
                self.assertTrue(entry['name'].isprintable(), entry['name'])
                self.assertNotIn(entry['name'].lower(), seen, f'{entry["name"]} is in two archives')
                seen[entry['name'].lower()] = path.name
        self.assertIn('head_female_asian.adr', seen)

    def test_the_ripper_indexes_the_depot_as_one_set(self):
        index = Index(DEPOT)
        self.assertEqual(index.skipped, [])
        summary = index.summary()
        self.assertEqual(set(summary['formats']), {'pack'})
        self.assertEqual(len(summary['packs']), len(self.packs))
        self.assertGreater(summary['extensions']['dds']['entries'], 1000)
        first = index.by_name['head_female_asian.adr']
        self.assertTrue(index.read(first).startswith(b'<'))

    def test_as2_serves_the_depot_and_never_the_installed_client(self):
        """The id spaces of the two builds overlap and mean different actors.

        Models.txt numbers restart per build, so id 23 is one weapon in the
        console depot and another in the installed client. A studio that mixes
        them up shows the wrong model for the right name, which is exactly what
        a shared endpoint did.
        """
        live = Path(r'E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
        root = Path(_tf.mkdtemp())
        as2 = Studio(DEPOT, root/'as2', server_data=DEPOT/'(none)', reader=Packs1)
        self.assertEqual(as2.packs.format, 'pack')
        payload = as2.payload(as2.catalog[0]['id'])
        self.assertEqual(payload['sourceFormat'], 'pack')
        self.assertTrue(payload['sourcePack'].lower().endswith('.pack'), payload['sourcePack'])
        for dep in payload['dependencies']:
            if dep['available']:
                self.assertTrue(dep['pack'].lower().endswith('.pack'), dep)
        if not live.is_dir():
            self.skipTest('installed client unavailable')
        as1 = Studio(live, root/'as1', server_data=live/'(none)',
                     exclude=('zz_custom_skins_x64_0.pack2',))
        self.assertEqual(as1.packs.format, 'pack2')
        shared = [row['id'] for row in as2.catalog
                  if row['id'] in as1.by_id and as1.by_id[row['id']]['name'] != row['name']]
        self.assertTrue(shared, 'expected the two builds to reuse model ids for different actors')
        one = shared[0]
        self.assertNotEqual(as2.by_id[one]['name'], as1.by_id[one]['name'])

    def test_a_depot_model_can_be_skinned_into_the_client_overlay(self):
        """Skin Maker patches the installed client, so a depot model only works
        if its own files travel with it - and never on top of a live asset."""
        live = Path(r'E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
        if not live.is_dir():
            self.skipTest('installed client unavailable')
        root = Path(_tf.mkdtemp())
        as1 = Studio(live, root/'as1', server_data=live/'(none)', exclude=('zz_custom_skins_x64_0.pack2',))
        as2 = Studio(DEPOT, root/'as2', server_data=DEPOT/'(none)', reader=Packs1)

        class State:
            archives = []
        maker = skinmaker.SkinMaker(State(), str(root/'hub'))
        maker.source_studio, maker.depots = as1, {'studio2': as2}

        actor = 'Weapon_M16A4_OnGround.adr'      # in the depot only
        self.assertIsNone(as1.packs.find(actor))
        add, skipped = maker.depot_assets(actor, 'studio2')
        self.assertTrue(add, 'the depot model should bring files of its own')
        self.assertFalse(skipped, 'same filenames do not prove the source bytes are identical')
        self.assertTrue(maker.depot_note['ready'])
        for name in add:
            self.assertIsNone(as1.packs.find(name), f'{name} is in the client and must not be copied')
        for name in skipped:
            self.assertIsNotNone(as1.packs.find(name))

        base = next(w for w in maker.weapons() if w['item_id'] in maker.tables()['items'])
        maker.save_project({'skins': [{'id': 'depot01', 'name': 'Depot Model Test',
                                       'base_item': base['item_id'], 'actor': actor, 'actor_source': 'studio2',
                                       'template_effect': 'Skin_Showdown2017_AR15_GoldGlint',
                                       'params': {}, 'region_colors': []}]})
        result = maker.build(install=False)
        source = result['skins'][0]['appearance']['model_source']
        self.assertEqual(source['studio'], 'studio2')
        self.assertEqual(sorted(source['files_added_to_overlay']), sorted(add))

        built = p2.read_archive(result['pack'])
        with open(result['pack'], 'rb') as handle:
            packed = {n.lower() for n in p2.load_names(handle, built['entries'])}
        for name in add:
            self.assertIn(name.lower(), packed, f'{name} never reached the overlay')
        for name in skipped:
            self.assertNotIn(name.lower(), packed, f'{name} would shadow the installed asset')
        self.assertIsNone(result['installed'])

    def test_a_model_without_a_paint_mask_gets_one_and_the_actor_points_at_it(self):
        live = Path(r'E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')
        if not live.is_dir():
            self.skipTest('installed client unavailable')
        root = Path(_tf.mkdtemp())
        as1 = Studio(live, root/'as1', server_data=live/'(none)', exclude=('zz_custom_skins_x64_0.pack2',))
        as2 = Studio(DEPOT, root/'as2', server_data=DEPOT/'(none)', reader=Packs1)

        class State:
            archives = []
        maker = skinmaker.SkinMaker(State(), str(root/'hub'))
        maker.source_studio, maker.depots = as1, {'studio2': as2}

        actor = 'Weapon_M16A4_OnGround.adr'
        mask = maker.paint_mask_for(actor, 'studio2')
        self.assertEqual(mask['report']['origin'], 'derived')
        self.assertEqual(len(mask['report']['regions']), 3)

        add, _ = maker.depot_assets(actor, 'studio2')
        self.assertIn(mask['name'], add)
        patched = add[maker.depot_note['actor']].decode('utf-8', 'replace')
        self.assertIn(skinmaker.PAINT_MASK_SEMANTIC, patched)
        self.assertIn(mask['name'], patched)

        base = next(w for w in maker.weapons() if w['item_id'] in maker.tables()['items'])
        maker.save_project({'skins': [{'id': 'pm1', 'name': 'Parts Test', 'base_item': base['item_id'],
                                       'actor': actor, 'actor_source': 'studio2',
                                       'template_effect': 'Skin_Showdown2017_AR15_GoldGlint',
                                       'params': {}, 'region_colors': []}]})
        result = maker.build(install=False)
        built = p2.read_archive(result['pack'])
        with open(result['pack'], 'rb') as handle:
            packed = {n.lower() for n in p2.load_names(handle, built['entries'])}
        self.assertIn(mask['name'].lower(), packed)
        recorded = result['skins'][0]['appearance']['model_source']['paint_mask']
        self.assertTrue(recorded['aliasAdded'])
        self.assertEqual(recorded['origin'], 'derived')

    def test_a_depot_draft_without_a_depot_configured_is_refused(self):
        root = Path(_tf.mkdtemp())

        class State:
            archives = []
        maker = skinmaker.SkinMaker(State(), str(root/'hub'))
        maker.source_studio = Studio(DEPOT, root/'as2', server_data=DEPOT/'(none)', reader=Packs1)
        maker.depots = {}      # nothing configured, which is the case under test
        maker.save_project({'skins': [{'id': 'x', 'name': 'No Depot', 'base_item': None,
                                       'asset_only': True, 'actor': 'Weapon_M16A4_OnGround.adr',
                                       'actor_source': 'studio2', 'template_effect': 'x'}]})
        with self.assertRaisesRegex(ValueError, 'No asset studio is configured'):
            maker.build(install=False)

    def test_the_workbench_opens_one_read_only(self):
        archives = hub.STATE.add_path(str(self.packs[0]))
        try:
            archive = archives[0]
            archive.load()
            self.assertEqual(archive.version, 1)
            self.assertTrue(archive.read_only)
            self.assertTrue(archive.current())
            with self.assertRaisesRegex(ValueError, 'does not write them'):
                archive.save()
        finally:
            hub.STATE.close([hub.STATE.index_of(a) for a in archives])


class DerivedParts(unittest.TestCase):
    """Regions for models from builds that never had a paint mask."""

    def setUp(self):
        self.layouts = __import__('asset_studio.dme', fromlist=['Layouts']).Layouts(
            __import__('asset_studio.test_tools', fromlist=['LAYOUTS']).LAYOUTS)

    def model(self, scale=1.0):
        from asset_studio.test_transfer import quad_fixture
        from asset_studio.dme import Model
        return Model(quad_fixture(scale=scale), self.layouts)

    def test_a_mask_covers_the_charts_and_marks_one_channel_each(self):
        model = self.model()
        pixels, report, per_region, index_map = paintmask.render(model, 64)
        self.assertEqual(per_region, [], "three regions still fit the shared mask's channels")
        self.assertEqual(report['size'], 64)
        self.assertGreaterEqual(report['islands'], 1)
        # This fixture is a single piece, so one part is all it truthfully has;
        # it used to report three, two of them covering nothing at all.
        self.assertEqual([r['region'] for r in report['regions']],
                         list(paintmask.REGIONS[:report['regionCount']]))
        self.assertEqual(report['regionCount'], report['parts'])
        self.assertAlmostEqual(sum(r['shareOfUvArea'] for r in report['regions']), 1.0, places=3)
        self.assertGreater(report['coverage'], 0.5)
        for at in range(0, len(pixels), 4):
            self.assertEqual(pixels[at+3], 255)                      # opaque everywhere
            self.assertLessEqual(sum(1 for k in range(3) if pixels[at+k]), 1)   # never two regions at once
        # The index map names the same regions as levels, so a preview can tell
        # them apart past the three a channel-per-region mask can hold.
        levels = {index_map[at] for at in range(0, len(index_map), 4)} - {0}
        self.assertTrue(levels <= set(range(1, report['regionCount']+1)), levels)

    def test_a_model_is_not_cut_into_more_parts_than_it_has(self):
        # One quad is one piece. Handing back six regions would give five the user
        # could select and paint with nothing happening.
        pixels, report, per_region, index_map = paintmask.render(self.model(), 64, regions=6)
        self.assertEqual(report['regionsAsked'], 6)
        self.assertEqual(report['regionCount'], report['parts'])
        self.assertLess(report['regionCount'], 6)
        self.assertEqual([r['region'] for r in report['regions']],
                         list(paintmask.REGIONS[:report['regionCount']]))
        for row in report['regions']:
            self.assertGreater(row['islands'], 0, 'no region may be left with nothing in it')
        for own in per_region:
            self.assertTrue(any(own[at] for at in range(0, len(own), 4)), 'no region may be blank')

    def test_the_region_count_is_bounded(self):
        # One part is not a division, and the ceiling is what two index channels
        # and a 256x256 palette can address. Anything in between is legal and is
        # capped to what the model actually has, not refused.
        for bad in (1, 0, -3, paintmask.MAX_REGIONS + 1, paintmask.MAX_REGIONS * 2):
            with self.assertRaises(ValueError):
                paintmask.render(self.model(), 64, regions=bad)
        for fine in (2, 3, 64, paintmask.MAX_REGIONS):
            _, report, _, _ = paintmask.render(self.model(), 64, regions=fine)
            self.assertLessEqual(report['regionCount'], fine)
            self.assertEqual(report['regionsAsked'], fine)

    def test_islands_weld_by_uv_position_not_vertex_index(self):
        # These meshes barely share indices, so index connectivity shatters a chart.
        model = self.model()
        mesh = model.meshes[0]
        self.assertEqual(len(paintmask.uv_islands(mesh)), 1, 'one quad is one chart')

    def test_a_flat_placeholder_is_not_treated_as_a_mask(self):
        for name in ('white.dds', 'White_Mask.dds', 'black.dds', 'grey.dds'):
            self.assertIn(name.lower(), paintmask.NEUTRAL_MASKS)

    def test_a_bad_size_is_refused(self):
        with self.assertRaises(ValueError):
            paintmask.render(self.model(), 100)


LIVE_CLIENT = Path(r'E:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets')


class ASlimSkinCannotEraseItsOwnPixels(unittest.TestCase):
    """The page is sent skins without their texture pixels; saving one must not lose them.

    All the skins' pixels together passed what a browser can hold in one reply
    (the project reached 560 MB, 97% of it pixels), so the page now gets each
    skin's textures by name and size and fetches the pixels when a skin is opened.
    The danger that creates is a skin being saved back in the form it was listed.
    """

    def maker(self):
        made = skinmaker.SkinMaker.__new__(skinmaker.SkinMaker)
        made.lock = __import__('threading').RLock()
        made.project_path = str(Path(_tf.mkdtemp())/'projects'/'skins_project.json')
        Path(made.project_path).parent.mkdir(parents=True, exist_ok=True)
        return made

    def full(self):
        return {'id': 'abc', 'name': 'Painted', 'custom_textures': [
            {'name': 'Custom_Flag.dds', 'w': 4, 'h': 4, 'rgba': 'UElYRUxT', 'preview': 'data:image/png;base64,AAAA'}]}

    def test_pixels_come_back_from_disk_when_a_skin_arrives_without_them(self):
        made = self.maker()
        made.upsert_skin(self.full())
        listed = {'id': 'abc', 'name': 'Renamed', '_slim': True,
                  'custom_textures': [{'name': 'Custom_Flag.dds', 'w': 4, 'h': 4, 'stored': True}]}
        made.upsert_skin(listed)
        saved = made.load_project(pixels=True)['skins'][0]
        self.assertEqual(saved['name'], 'Renamed', 'the edit itself must still land')
        self.assertEqual(saved['custom_textures'][0]['rgba'], 'UElYRUxT', 'the pixels must survive')
        self.assertNotIn('_slim', saved)
        self.assertNotIn('stored', saved['custom_textures'][0])
        # The project itself names the pixels; it does not carry them.
        stored = made.load_project()['skins'][0]['custom_textures'][0]
        self.assertNotIn('rgba', stored)
        self.assertEqual(stored['rgba_bytes'], 6)

    def test_a_texture_with_no_pixels_anywhere_is_refused_and_nothing_changes(self):
        made = self.maker()
        made.upsert_skin(self.full())
        broken = {'id': 'abc', 'name': 'Broken',
                  'custom_textures': [{'name': 'Never_Uploaded.dds', 'w': 4, 'h': 4, 'stored': True}]}
        with self.assertRaises(ValueError):
            made.upsert_skin(broken)
        saved = made.load_project(pixels=True)['skins'][0]
        self.assertEqual(saved['name'], 'Painted', 'a refused save must leave the project as it was')
        self.assertEqual(saved['custom_textures'][0]['rgba'], 'UElYRUxT')

    def test_a_normal_save_with_pixels_is_untouched(self):
        made = self.maker()
        made.upsert_skin(self.full())
        edited = self.full(); edited['custom_textures'][0]['rgba'] = 'TkVXUElY'
        made.upsert_skin(edited)
        self.assertEqual(made.load_project(pixels=True)['skins'][0]['custom_textures'][0]['rgba'], 'TkVXUElY')

    def test_a_painting_listed_as_a_placeholder_cannot_replace_the_real_one(self):
        """Layer documents are 158 MB of the project, so the list gets a marker.

        Saved back as that marker, a whole painting would be gone - the same
        danger as the pixels, one field further in.
        """
        made = self.maker()
        painted = dict(self.full(), layer_documents={'weapon_c.dds': {
            'version': 1, 'width': 4, 'height': 4, 'base': 'data:image/png;base64,QkFTRQ==', 'layers': []}})
        made.upsert_skin(painted)
        listed = dict(self.full(), name='Renamed', _slim=True, layer_documents={'weapon_c.dds': {'stored': True}})
        made.upsert_skin(listed)
        saved = made.load_project(pixels=True)['skins'][0]
        self.assertEqual(saved['name'], 'Renamed')
        self.assertEqual(saved['layer_documents']['weapon_c.dds']['base'], 'data:image/png;base64,QkFTRQ==')

    def test_a_painting_that_was_never_stored_is_refused(self):
        made = self.maker()
        made.upsert_skin(self.full())
        with self.assertRaises(ValueError):
            made.upsert_skin(dict(self.full(), layer_documents={'unknown.dds': {'stored': True}}))
        self.assertEqual(made.load_project()['skins'][0]['name'], 'Painted')

    def test_the_same_pixels_in_two_skins_are_one_file(self):
        made = self.maker()
        made.upsert_skin(self.full())
        made.upsert_skin(dict(self.full(), id='def', name='A copy'))
        # Skins get copied and edited here, so identical artwork is common.
        self.assertEqual(len(list(made.texture_store.rglob('*.bin'))), 2, 'one file of pixels, one of preview')


class KeepingTheProjectRecoverable(unittest.TestCase):
    """The project file is the only copy of every skin, so a save keeps the last one.

    It used to be replaced in place with nothing kept. A caller that handed
    `build` a filtered list of skins - or a crash part way through an edit - wrote
    that list back as the whole project, and the skins left out were gone with
    nothing to recover them from.
    """

    def maker(self):
        made = skinmaker.SkinMaker.__new__(skinmaker.SkinMaker)
        made.project_path = str(Path(_tf.mkdtemp())/'projects'/'skins_project.json')
        Path(made.project_path).parent.mkdir(parents=True, exist_ok=True)
        return made

    def history(self, made):
        # Recovery copies are gzip-compressed and verified on write: the project
        # embeds texture pixels, so plain copies multiplied megabytes on every save.
        return sorted((Path(made.project_path).parent/'project-history').glob('*.json.gz'))

    def read(self, copy):
        with gzip.open(copy, 'rt', encoding='utf-8') as source:
            return json.loads(source.read())

    def test_the_first_save_has_nothing_to_keep(self):
        made = self.maker()
        made.save_project({'skins': [{'id': 'a'}]})
        self.assertEqual(self.history(made), [])
        self.assertEqual(made.load_project()['skins'], [{'id': 'a'}])

    def test_a_save_that_drops_skins_leaves_them_recoverable(self):
        made = self.maker()
        made.save_project({'skins': [{'id': 'a'}, {'id': 'b'}]})
        made.save_project({'skins': [{'id': 'a'}]})          # the accident
        kept = self.history(made)
        self.assertEqual(len(kept), 1)
        self.assertEqual([s['id'] for s in self.read(kept[0])['skins']], ['a', 'b'])

    def test_it_does_not_grow_without_bound(self):
        made = self.maker()
        made.PROJECT_BACKUPS = 3
        for index in range(6):
            made.save_project({'skins': [{'id': str(index)}]})
            time.sleep(0.01)
        kept = self.history(made)
        # Six saves leave five previous versions; only the newest three survive.
        # Counting alone is not enough - zero files would also be "at most three".
        self.assertEqual(len(kept), 3)
        self.assertEqual([self.read(c)['skins'][0]['id'] for c in kept], ['2', '3', '4'])

    def test_history_stops_at_a_size_not_just_a_count(self):
        """Twelve copies of a growing project filled the disk it protects.

        The project embeds its texture pixels, so a copy is not a fixed cost: at
        650 MB each, twelve reached 6.3 GB and left too little room to write the
        next save. The count is a ceiling, not the rule.
        """
        made = self.maker()
        made.PROJECT_HISTORY_MINIMUM = 2
        made.PROJECT_HISTORY_BYTES = 1     # one byte: every copy is over budget
        for index in range(5):
            made.save_project({'skins': [{'id': str(index)}]})
            time.sleep(0.01)
        kept = self.history(made)
        self.assertEqual([self.read(c)['skins'][0]['id'] for c in kept], ['2', '3'],
                         'the newest copies stay, within the smallest number the rule allows')

    def test_a_small_project_still_keeps_its_full_history(self):
        made = self.maker()
        made.PROJECT_BACKUPS = 4
        for index in range(5):
            made.save_project({'skins': [{'id': str(index)}]})
            time.sleep(0.01)
        # Tiny copies are nowhere near the budget, so the count is what bites.
        self.assertEqual([self.read(c)['skins'][0]['id'] for c in self.history(made)], ['0', '1', '2', '3'])

    def test_a_backup_that_cannot_be_written_does_not_stop_the_save(self):
        made = self.maker()
        made.save_project({'skins': [{'id': 'a'}]})
        store = Path(made.project_path).parent/'project-history'
        store.mkdir(parents=True, exist_ok=True)
        with mock.patch('gzip.open', side_effect=OSError('read-only')):
            made.save_project({'skins': [{'id': 'b'}]})
        self.assertEqual(made.load_project()['skins'], [{'id': 'b'}])
        self.assertEqual(self.history(made), [], 'a failed copy must not leave a half-written file behind')


class OpeningADepotWhenABuildNeedsOne(unittest.TestCase):
    """A build must be able to open a depot studio itself.

    The studios are built on demand, and `skins.depots` used to be filled only
    when somebody opened that tab in the browser. Building a depot-sourced draft
    in a fresh session therefore failed, and the message told you to start the hub
    with flags that were already on the command line.
    """

    def maker(self, bases=('/studio2', '/studio3'), broken=()):
        made = skinmaker.SkinMaker.__new__(skinmaker.SkinMaker)
        made.depots = {}
        made.opened = []

        def open_depot(base):
            made.opened.append(base)
            if base in broken:
                raise ValueError('no folder there')
            made.depots[base.strip('/')] = 'studio' + base
        made.open_depot = open_depot
        made.depot_bases = bases
        return made

    def test_it_opens_the_one_that_was_asked_for(self):
        made = self.maker()
        self.assertEqual(made.depot_for('studio3'), 'studio/studio3')
        self.assertEqual(made.opened, ['/studio3'], 'must not open every build to find one')

    def test_a_legacy_pack_draft_takes_the_first_configured_depot(self):
        made = self.maker()
        self.assertEqual(made.depot_for('pack'), 'studio/studio2')

    def test_an_already_open_depot_is_not_reopened(self):
        made = self.maker()
        made.depot_for('studio2')
        made.depot_for('studio2')
        self.assertEqual(made.opened, ['/studio2'])

    def test_a_depot_that_will_not_open_is_skipped_not_fatal(self):
        made = self.maker(broken=('/studio2',))
        self.assertEqual(made.depot_for('pack'), 'studio/studio3')

    def test_with_nothing_to_open_it_still_says_so(self):
        made = self.maker(bases=())
        with self.assertRaises(ValueError) as caught:
            made.depot_for('pack')
        self.assertIn('--ps3-assets', str(caught.exception))


@unittest.skipUnless(DEPOT.is_dir() and LIVE_CLIENT.is_dir(), 'Depot or client unavailable')
class SnapshottingADepotSkin(unittest.TestCase):
    """The source snapshot has to follow the skin to the build its model is in.

    It always read the installed client, so a draft on an AS2 or AS3 model could
    not be built at all: the export asked the client for an actor only the depot
    has. And once it reads the depot, the client's own effect textures are not
    there - which is fine, they exist at runtime - so they are borrowed rather
    than counted as missing.
    """

    @classmethod
    def setUpClass(cls):
        cls.root = Path(_tf.mkdtemp())
        cls.client = Studio(LIVE_CLIENT, cls.root/'as1', server_data=LIVE_CLIENT/'(none)',
                            exclude=('zz_custom_skins_x64_0.pack2',))
        cls.depot = Studio(DEPOT, cls.root/'as2', server_data=DEPOT/'(none)', reader=Packs1)

    def snapshot(self, actor, template):
        from asset_studio.source_export import extract
        maker = skinmaker.SkinMaker(hub.STATE, str(self.root/'hub'))
        maker.source_studio = self.client
        return extract(self.depot, actor, skin={'template_effect': template, 'params': {}},
                       effects=maker.effects(), fallback=self.client)

    def test_the_actor_comes_from_the_depot_and_the_effect_from_the_client(self):
        result = self.snapshot('Weapon_M16A4_OnGround.adr', 'Skin_Showdown2017_AR15_GoldGlint')
        manifest = result['manifest']
        required = [m['name'] for m in manifest['missingDependencies'] if m['requiredForSkin']]
        self.assertEqual(required, [], 'nothing required may be missing once the client can be asked')
        borrowed = {row['name'].lower() for row in manifest['borrowedFromClient']}
        self.assertTrue(borrowed, 'the effect names client textures the depot does not carry')
        self.assertTrue(manifest['requiredDependenciesPresent'])

    def test_without_the_client_those_files_are_reported_missing(self):
        from asset_studio.source_export import extract
        maker = skinmaker.SkinMaker(hub.STATE, str(self.root/'hub2'))
        maker.source_studio = self.client
        alone = extract(self.depot, 'Weapon_M16A4_OnGround.adr',
                        skin={'template_effect': 'Skin_Showdown2017_AR15_GoldGlint', 'params': {}},
                        effects=maker.effects())
        self.assertEqual(alone['manifest']['borrowedFromClient'], [])
        self.assertTrue([m for m in alone['manifest']['missingDependencies'] if m['requiredForSkin']],
                        'this is the state that used to stop the build')


class BlankMaskAlias(unittest.TestCase):
    """A declared white.dds is not a paint mask, and must be replaced."""

    ADR = ('<ActorRuntime><TextureAliases>'
           '<Alias aliasName="default0" textureName="{mask}" modelType="0" materialIndex="0" '
           'semanticHash="739857270" defaultTextureAlias="1" occlusionSlotBitmask="0" />'
           '</TextureAliases></ActorRuntime>')

    def rewrite(self, current):
        maker = skinmaker.SkinMaker.__new__(skinmaker.SkinMaker)
        return maker.with_paint_mask(self.ADR.format(mask=current).encode(), 'Xpm_New.dds')

    def test_a_flat_placeholder_is_replaced(self):
        for placeholder in ('white.dds', 'White_Mask.dds', 'black.dds', 'grey.dds'):
            out, changed = self.rewrite(placeholder)
            text = out.decode()
            self.assertTrue(changed, placeholder)
            self.assertIn('Xpm_New.dds', text)
            self.assertNotIn(placeholder, text)
            self.assertEqual(text.count('semanticHash="739857270"'), 1, 'must replace, not duplicate')

    def test_a_real_mask_is_left_alone(self):
        out, changed = self.rewrite('Weapons_AR15_PM.dds')
        self.assertFalse(changed)
        self.assertIn('Weapons_AR15_PM.dds', out.decode())

    def test_an_actor_with_no_alias_at_all_gets_one(self):
        maker = skinmaker.SkinMaker.__new__(skinmaker.SkinMaker)
        out, changed = maker.with_paint_mask(b'<ActorRuntime><TextureAliases /></ActorRuntime>', 'Xpm_New.dds')
        self.assertTrue(changed)
        self.assertIn('semanticHash="739857270"', out.decode())
        self.assertIn('Xpm_New.dds', out.decode())


@unittest.skipUnless(LIVE_CLIENT.is_dir(), 'Installed client unavailable')
class TheIndexMapSurvivesTheRoundTrip(unittest.TestCase):
    """The part-index texture has to come back out as the same part numbers.

    It stores a part NUMBER as a red level, not a colour, so anything that
    averages it - DXT5 block interpolation, mipmaps, linear filtering - turns
    part 3 and part 5 into part 4. The viewer uploads it with NEAREST and no
    mips for that reason; what is checked here is the half that happens in
    Python, the encode itself.
    """

    @classmethod
    def setUpClass(cls):
        cls.studio = Studio(LIVE_CLIENT, Path(_tf.mkdtemp()), server_data=LIVE_CLIENT/'(none)',
                            exclude=('zz_custom_skins_x64_0.pack2',))

    def maker(self):
        made = skinmaker.SkinMaker(hub.STATE, str(Path(_tf.mkdtemp())/'hub'))
        made.source_studio = self.studio
        return made

    def region_of(self, value):
        """The part number the shader reads back: floor(v*255 + 0.5) on a 0..1 sample."""
        return value

    def check(self, actor, regions, worst_allowed):
        from asset_studio.textures import decode_dds
        made = self.maker()
        mask = made.paint_mask_for(actor, 'client', 512, regions)
        self.assertIsNotNone(mask.get('index'), 'a derived mask must publish an index map')
        source = made._region_masks[mask['index']]['rgba']
        _, _, decoded = decode_dds(made.mask_dds(mask['index']))
        right = wrong = 0
        for at in range(0, len(source), 4):
            if not source[at]:
                continue
            if self.region_of(source[at]) == self.region_of(decoded[at]):
                right += 1
            else:
                wrong += 1
        share = right/max(1, right+wrong)
        self.assertGreaterEqual(share, worst_allowed, f'{actor} at {regions}: {wrong} texels land on the wrong part')
        return share

    def test_a_few_parts_come_back_exactly(self):
        self.assertEqual(self.check('Weapons_AK47Classic_3P.adr', 3, 1.0), 1.0)

    def test_every_part_comes_back_exactly(self):
        # Uncompressed, so there is no block interpolation to lose a part number
        # at a boundary - which is the whole reason the index map is not DXT5.
        self.assertEqual(self.check('Weapons_AK47Classic_3P.adr', 61, 1.0), 1.0)
        self.assertEqual(self.check('Weapons_M16A4_3P.adr', 206, 1.0), 1.0)

    def test_the_levels_are_the_part_numbers_themselves(self):
        made = self.maker()
        mask = made.paint_mask_for('Weapons_AK47Classic_3P.adr', 'client', 512, 61)
        source = made._region_masks[mask['index']]['rgba']
        levels = sorted({source[at] for at in range(0, len(source), 4)} - {0})
        self.assertEqual(levels, list(range(1, 62)), 'part N is stored as the number N')


@unittest.skipUnless(LIVE_CLIENT.is_dir(), 'Installed client unavailable')
class AShippedMaskHasNoIndexMap(unittest.TestCase):
    """Pins the case the viewer's fallback exists for.

    A model whose mask the game ships - the AR-15, the Magnum - is used as it is,
    so nothing generates an index map for it. The viewer must therefore never
    require one: treating its absence as "this model has no parts" removed all
    paint from every one of those weapons at once.
    """

    @classmethod
    def setUpClass(cls):
        cls.studio = Studio(LIVE_CLIENT, Path(_tf.mkdtemp()), server_data=LIVE_CLIENT/'(none)',
                            exclude=('zz_custom_skins_x64_0.pack2',))

    def test_the_ones_with_real_masks_derive_nothing(self):
        made = skinmaker.SkinMaker(hub.STATE, str(Path(_tf.mkdtemp())/'hub'))
        made.source_studio = self.studio
        for actor in ('Weapons_AR15_3P.adr', 'Weapons_Magnum_3P.adr', 'Weapons_RiotShotgun_3P.adr'):
            self.assertFalse(made.needs_derived_mask(actor, 'client'), actor)
            declared = paintmask.declared_mask(self.studio, actor)
            self.assertTrue(declared and declared.lower().endswith('.dds'), actor)
            self.assertNotIn('xpm_', declared.lower(), "this is the game's own mask, not a derived one")


@unittest.skipUnless(LIVE_CLIENT.is_dir(), 'Installed client unavailable')
class EightPartsThroughABuild(unittest.TestCase):
    """More parts than the mask has channels, all the way into the pack.

    Three was never a property of the models - the AK-47 Classic welds into 61
    separate pieces - only of how many colour channels one mask image has. Every
    region already gets its own material effect at build time, and an effect
    carries its own maskTexture, so handing each part an image of its own lifts
    the ceiling. Whether the client will stack eight effects on one model has not
    been confirmed in game; what is confirmed here is that the pack contains them.
    """

    @classmethod
    def setUpClass(cls):
        cls.root = Path(_tf.mkdtemp())
        cls.studio = Studio(LIVE_CLIENT, cls.root/'as1', server_data=LIVE_CLIENT/'(none)',
                            exclude=('zz_custom_skins_x64_0.pack2',))

    def build_with(self, parts):
        maker = skinmaker.SkinMaker(hub.STATE, str(self.root/f'hub{parts}'))
        maker.source_studio = self.studio
        maker.save_project({'skins': [{
            'id': f'eight{parts:02d}', 'name': f'Eight Part Test {parts}', 'base_item': '2229',
            'actor': 'Weapons_AK47Classic_3P.adr', 'part_count': parts,
            'template_effect': 'Skin_Showdown2017_AR15_GoldGlint', 'params': {},
            'region_colors': [{'on': True, 'color': '#%02x2030' % (0x20+index*0x18)}
                              for index in range(parts)]}]})
        return maker, maker.build(install=False)

    def finish(self, result):
        return (result['skins'][0].get('appearance') or {}).get('editorFinish') or {}

    def test_eight_painted_parts_reach_the_pack_as_paint_not_as_effects(self):
        # Paint used to ship as one emissive material effect per part, which is why
        # a many-part skin could not be carried: nothing the client ships stacks
        # more than three. It is now baked into the diffuse colour map by
        # skin_finish, so the part count costs nothing at runtime and there are,
        # by design, no region effects at all.
        maker, result = self.build_with(8)
        finish = self.finish(result)
        self.assertEqual(result['skins'][0]['region_effects'], [],
                         'paint must not come back as stacked material effects')
        self.assertEqual(finish.get('paintedParts'), list(range(8)))
        self.assertEqual(finish.get('regionCount'), 8, 'all eight parts must exist in the mask it painted from')
        textures = finish.get('paintTextures') or []
        self.assertTrue(textures, 'eight painted parts have to land in a texture')
        # and that texture has to be in the pack, or the paint points at nothing
        from asset_studio.packs import Packs
        packed = Packs(Path(result['pack']).parent)
        for row in textures:
            self.assertIsNotNone(packed.find(row['texture']),
                                 f"{row['texture']} (painted from {row['source']}) is referenced but not packed")

    def test_three_parts_are_painted_the_same_way(self):
        maker, result = self.build_with(3)
        finish = self.finish(result)
        self.assertEqual(result['skins'][0]['region_effects'], [])
        self.assertEqual(finish.get('paintedParts'), [0, 1, 2])
        self.assertTrue(finish.get('paintTextures'))


@unittest.skipUnless(LIVE_CLIENT.is_dir(), 'Installed client unavailable')
class ClientModelParts(unittest.TestCase):
    """Most installed weapons declare a blank mask, so they had one part, not three."""

    @classmethod
    def setUpClass(cls):
        cls.studio = Studio(LIVE_CLIENT, Path(_tf.mkdtemp()), server_data=LIVE_CLIENT/'(none)',
                            exclude=('zz_custom_skins_x64_0.pack2',))

    def maker(self):
        class State:
            archives = []
        made = skinmaker.SkinMaker(State(), str(Path(_tf.mkdtemp())/'hub'))
        made.source_studio = self.studio
        return made

    def test_a_blank_mask_counts_as_having_none(self):
        maker = self.maker()
        self.assertTrue(maker.needs_derived_mask('Weapons_PumpShotgun01_3P.adr'),
                        'its alias is white.dds, so every region covers the whole gun')
        self.assertFalse(maker.needs_derived_mask('Weapons_AR15_3P.adr'),
                         'this one has a real hand-authored mask')

    def test_the_derived_mask_splits_the_model_into_three(self):
        mask = self.maker().paint_mask_for('Weapons_PumpShotgun01_3P.adr', 'client')
        shares = [r['shareOfUvArea'] for r in mask['report']['regions']]
        self.assertEqual(len(shares), 3)
        self.assertTrue(all(0.15 < share < 0.55 for share in shares), shares)
        self.assertAlmostEqual(sum(shares), 1.0, places=2)

    def test_the_overlay_carries_the_mask_and_a_repointed_actor(self):
        maker = self.maker()
        files, note = maker.client_mask_assets('Weapons_PumpShotgun01_3P.adr')
        self.assertEqual(note['actorOverridden'], 'Weapons_PumpShotgun01_3P.adr')
        self.assertIn(note['texture'], files)
        adr = files['Weapons_PumpShotgun01_3P.adr'].decode('utf-8', 'replace')
        self.assertIn(note['texture'], adr)
        self.assertNotIn('white.dds', [line for line in adr.splitlines()
                                       if skinmaker.PAINT_MASK_SEMANTIC in line][0])


@unittest.skipUnless(JUST_SURVIVE.is_dir(), 'Just Survive install unavailable')
class JustSurvive(unittest.TestCase):
    def test_as3_reads_its_mixed_pack_and_pack2_folder(self):
        packs = Packs1(JUST_SURVIVE)
        self.assertEqual(packs.unreadable, [])
        self.assertIn('pack', set(packs.formats.values()))
        self.assertIn('pack2', set(packs.formats.values()), 'Just Survive ships one .pack2 beside its .pack files')
        for table in ('Models.txt', 'materials_3.xml', 'ClientItemDefinitions.txt'):
            self.assertTrue(packs.read(table), table)

    def test_as3_builds_a_catalogue(self):
        studio = Studio(JUST_SURVIVE, Path(_tf.mkdtemp()), server_data=JUST_SURVIVE/'(none)', reader=Packs1)
        self.assertGreater(len(studio.catalog), 1000)
        self.assertEqual(studio.packs.format, 'pack')
        row = next(r for r in studio.catalog if r['available'])
        self.assertTrue(studio.payload(row['id'])['sourcePack'].lower().endswith(('.pack', '.pack2')))


if __name__ == '__main__':
    unittest.main()
