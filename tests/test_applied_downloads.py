import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from farmsim_hub.core import HubError
from tests.test_core import make_mod
from tests.test_workflows import TemporaryHub


class AppliedDownloadTests(TemporaryHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.hub.apply(self.loadout)
        self.folder = self.hub.applied_download_directory()

    def download(self, name, version='2.0.0.0'):
        source = self.folder / name
        source.unlink(missing_ok=True)
        make_mod(source, title='Downloaded mod', version=version)
        return source

    def test_new_download_moves_to_main_and_keeps_working_loadout_link(self):
        source = self.download('FS25_Download.zip')
        contents = source.read_bytes()
        result = self.hub.move_applied_downloads()
        self.assertEqual(result, {'moved': [source.name], 'skipped': []})
        self.assertTrue(source.is_symlink())
        self.assertEqual(source.read_bytes(), contents)
        self.assertEqual((self.hub.main_mod_directory() / source.name).read_bytes(), contents)
        self.assertEqual(self.hub.move_applied_downloads(), {'moved': [], 'skipped': []})

    def test_identical_existing_main_copy_is_reused_without_repeated_warning(self):
        source = self.folder / 'FS25_Existing.zip'
        original = (self.library / source.name).read_bytes()
        source.unlink()
        source.write_bytes(original)
        result = self.hub.move_applied_downloads()
        self.assertFalse(result['skipped'])
        self.assertTrue(source.is_symlink())
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(self.hub.move_applied_downloads()['skipped'])

    def test_different_versions_are_preserved_and_saved_source_still_resolves(self):
        name = 'FS25_Existing.zip'
        original = (self.library / name).read_bytes()
        self.hub.set_mod_pinned(self.loadout, name, True)
        source = self.download(name)
        downloaded = source.read_bytes()
        self.hub.scan()
        # A second loadout intentionally selects the newly downloaded copy.
        downloaded_loadout = self.hub.new_loadout('Downloaded version', [name])
        self.hub.set_mod_source(downloaded_loadout, name, str(source))
        result = self.hub.move_applied_downloads()
        self.assertFalse(result['skipped'])
        self.assertEqual((self.library / name).read_bytes(), original)
        self.assertTrue(source.is_symlink())
        self.assertTrue(source.resolve().is_relative_to(self.hub.data / 'downloaded-mods'))
        self.assertEqual(source.read_bytes(), downloaded)
        self.hub.scan()
        self.assertEqual(self.hub.mod_for_loadout(name, downloaded_loadout)['version'], '2.0.0.0')
        self.assertEqual(self.hub.mod_for_loadout(name, self.loadout)['version'], '1.0.0.0')
        self.assertIsNotNone(self.hub.pinned_mod_for_loadout(self.loadout, name))
        self.hub.validate_loadout(downloaded_loadout)
        self.assertFalse(self.hub.move_applied_downloads()['moved'])

    def test_invalid_download_is_kept_and_reported(self):
        source = self.folder / 'FS25_Broken.zip'
        source.write_bytes(b'Incomplete download')
        result = self.hub.move_applied_downloads()
        self.assertTrue(result['skipped'])
        self.assertFalse(source.is_symlink())
        self.assertEqual(source.read_bytes(), b'Incomplete download')
        self.assertFalse((self.hub.main_mod_directory() / source.name).exists())

    def test_game_start_during_move_keeps_original_and_removes_staged_destination(self):
        source = self.download('FS25_Download.zip')
        contents = source.read_bytes()
        with patch('farmsim_hub.core.require_game_closed', side_effect=[None, None, HubError('Game running')]):
            result = self.hub.move_applied_downloads()
        self.assertTrue(result['skipped'])
        self.assertFalse(source.is_symlink())
        self.assertEqual(source.read_bytes(), contents)
        self.assertFalse((self.hub.main_mod_directory() / source.name).exists())

    def test_validation_refreshes_disappeared_source_instead_of_reusing_cache(self):
        name = 'FS25_Existing.zip'
        extra = self.home / 'Other mods'
        extra.mkdir()
        shutil.copy2(self.library / name, extra / name)
        self.hub.add_mod_source(extra)
        self.hub.scan()
        self.hub.set_mod_source(self.loadout, name, str(self.library / name))
        (self.library / name).unlink()
        self.hub.validate_loadout(self.loadout)
        self.assertEqual(self.hub.mod_for_loadout(name, self.loadout)['path'], str(extra / name))


if __name__ == '__main__':
    unittest.main()
