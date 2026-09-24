"""An overlay pack the hub installs must not get the player kicked.

ZoneServer2016 kicks a client for any pack file the server does not recognise,
which is every overlay the hub has ever built. The server's own answer is the
fairplay allowedPacks list, so these cases pin what writing into it must do -
above all, leave the rest of a hand-edited config alone.
"""
import shutil
import tempfile
import unittest
import zlib
from pathlib import Path

import server_allowlist

CONFIG = '''# Local server
fairplay:
  useFairplay: true
  maxPing: 350

  useAssetValidation: true
  # how long the client has to send it's hashes before it's kicked (3 min default)
  hashSubmissionTimeout: 180000

  # clients with these packs are allowed to join, but they are optional (must be in numerical order)
  allowedPacks:
%s
  # clients without these packs will be kicked (must be in numerical order)
  requiredPacks:
  #- file_name: ""

weather:
  defaultTemplate: "h1emubaseweather"
'''
EMPTY = '  #- file_name: ""\n  #  crc32_hash: ""\n'


class AllowingAPackTheHubBuilt(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='devhub-allowlist-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.config = self.root/'config.yaml'
        self.config.write_text(CONFIG % EMPTY, encoding='utf-8')
        self.pack = self.root/'zz_custom_skins_x64_0.pack2'
        self.pack.write_bytes(b'PACK' + b'\x00'*64)

    def test_the_checksum_is_the_one_the_server_compares(self):
        # fairplaymanager compares the strings, and AllowedFileHashes.json
        # spells them as eight lowercase hex digits.
        digest = server_allowlist.crc32_hash(self.pack)
        self.assertEqual(digest, f'{zlib.crc32(self.pack.read_bytes()) & 0xffffffff:08x}')
        self.assertRegex(digest, r'^[0-9a-f]{8}$')

    def test_the_pack_is_added_with_its_name_and_checksum(self):
        result = server_allowlist.register(self.pack, self.config)
        self.assertTrue(result['changed'])
        text = self.config.read_text(encoding='utf-8')
        self.assertIn('- file_name: "zz_custom_skins_x64_0.pack2"', text)
        self.assertIn('crc32_hash: "%s"' % server_allowlist.crc32_hash(self.pack), text)

    def test_the_rest_of_the_config_is_untouched(self):
        before = self.config.read_text(encoding='utf-8')
        server_allowlist.register(self.pack, self.config)
        after = self.config.read_text(encoding='utf-8')
        for line in ('useAssetValidation: true', 'hashSubmissionTimeout: 180000',
                     'defaultTemplate: "h1emubaseweather"', 'requiredPacks:',
                     "  # clients without these packs will be kicked (must be in numerical order)"):
            self.assertIn(line, after, 'rewriting the list must not disturb the rest of a hand-edited file')
        self.assertEqual(before.count('fairplay:'), after.count('fairplay:'))

    def test_rebuilding_the_pack_replaces_its_entry_rather_than_adding_a_second(self):
        server_allowlist.register(self.pack, self.config)
        self.pack.write_bytes(b'PACK' + b'\x01'*64)     # rebuilt, new checksum
        server_allowlist.register(self.pack, self.config)
        text = self.config.read_text(encoding='utf-8')
        self.assertEqual(text.count('zz_custom_skins_x64_0.pack2'), 1, 'a stale checksum would kick the player')
        self.assertIn(server_allowlist.crc32_hash(self.pack), text)

    def test_an_unchanged_pack_rewrites_nothing(self):
        server_allowlist.register(self.pack, self.config)
        text = self.config.read_text(encoding='utf-8')
        again = server_allowlist.register(self.pack, self.config)
        self.assertFalse(again['changed'])
        self.assertEqual(self.config.read_text(encoding='utf-8'), text)

    def test_other_allowed_packs_are_kept(self):
        self.config.write_text(CONFIG % '  - file_name: "someone_elses.pack2"\n    crc32_hash: "aabbccdd"\n', encoding='utf-8')
        server_allowlist.register(self.pack, self.config)
        text = self.config.read_text(encoding='utf-8')
        self.assertIn('someone_elses.pack2', text)
        self.assertIn('zz_custom_skins_x64_0.pack2', text)

    def test_a_pack_can_be_withdrawn_again(self):
        server_allowlist.register(self.pack, self.config)
        result = server_allowlist.register(self.pack, self.config, remove=True)
        self.assertTrue(result['changed'])
        self.assertNotIn('zz_custom_skins_x64_0.pack2', self.config.read_text(encoding='utf-8'))

    def test_the_first_write_keeps_a_copy_of_the_original(self):
        original = self.config.read_text(encoding='utf-8')
        server_allowlist.register(self.pack, self.config)
        self.assertEqual((self.root/'config.yaml.before-allowlist').read_text(encoding='utf-8'), original)

    def test_a_config_without_the_list_says_so_instead_of_guessing(self):
        self.config.write_text('fairplay:\n  useFairplay: true\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            server_allowlist.register(self.pack, self.config)

    def test_a_missing_config_says_where_to_put_the_entry(self):
        with self.assertRaises(ValueError) as refused:
            server_allowlist.register(self.pack, self.root/'nowhere.yaml')
        self.assertIn('allowedPacks', str(refused.exception))


if __name__ == '__main__':
    unittest.main()
