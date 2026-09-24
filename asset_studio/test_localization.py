from pathlib import Path
import tempfile
import unittest
from .localization import Labels, lookup2


class LocalizationTests(unittest.TestCase):
    def test_installed_label_hash_pairs(self):
        # Independent observed keys from the installed English locale file.
        self.assertEqual(lookup2('Global.Text.12556'), 3810635890)
        self.assertEqual(lookup2('Global.Text.1486'), 2889423008)
        self.assertEqual(lookup2('Global.Text.24014'), 59255608)

    def test_reader_skips_comments_and_keeps_missing_ids_unresolved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'Locale').mkdir()
            (root/'Locale/en_us_data.dat').write_text('\ufeff## Header\n3810635890\tucdt\tDaybreak Eyepatch\n', encoding='utf-8')
            labels = Labels(root/'Resources/Assets')
            self.assertEqual(labels.get(12556), 'Daybreak Eyepatch')
            self.assertIsNone(labels.get(99999999))
