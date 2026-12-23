import copy
import shutil
import unittest
from unittest.mock import patch

from farmsim_hub.core import HubError, read_xml
from tests.test_core import make_mod
from tests.test_workflows import TemporaryHub


class LoadoutFolderTests(TemporaryHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.home / 'Server mods'
        self.folder.mkdir()
        for name in ['FS25_Map.zip', 'FS25_Existing.zip']:
            shutil.copy2(self.library / name, self.folder / name)
        self.hub.add_mod_source(self.folder)
        self.hub.scan()
        self.hub.set_loadout_mod_folder(self.loadout, self.folder)

    def test_uses_source_folder_directly_and_only_links_missing_selected_mods(self):
        original = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        self.hub.set_selection(self.loadout, ['FS25_Existing.zip', 'FS25_New.zip'])
        backup = self.hub.apply(self.loadout)
        override = read_xml(self.settings.read_bytes()).find('modsDirectoryOverride')
        self.assertEqual(override.get('directory'), self.hub.windows_path(self.folder))
        self.assertEqual(self.hub.active_mod_directory(), self.folder)
        self.assertIsNone(self.hub.applied_download_directory())
        self.assertEqual(self.hub.config['last_applied']['mode'], 'source-folder')
        self.assertTrue(backup.is_file())
        self.assertFalse((self.hub.data / 'applied').exists())
        for name, contents in original.items():
            self.assertFalse((self.folder / name).is_symlink())
            self.assertEqual((self.folder / name).read_bytes(), contents)
        for name in ['FS25_New.zip', 'FS25_Dep.zip']:
            self.assertTrue((self.folder / name).is_symlink())
            self.assertEqual((self.folder / name).resolve(), self.library / name)
        self.assertEqual(self.hub.move_applied_downloads(), {'moved': [], 'skipped': []})
        self.hub.apply(self.loadout)
        self.assertFalse((self.hub.data / 'applied').exists())
        self.hub.scan()
        copies = self.hub.mod_variants['FS25_New.zip']
        self.assertEqual(len(copies), len({mod['path'] for mod in copies}))

    def test_switching_loadouts_that_share_a_folder_removes_only_obsolete_owned_links(self):
        self.hub.set_selection(self.loadout, ['FS25_New.zip'])
        self.hub.apply(self.loadout)
        second = self.hub.new_loadout('Same folder, other selection', ['FS25_Existing.zip'])
        self.hub.set_loadout_mod_folder(second, self.folder)
        self.hub.set_selection(second, ['FS25_Existing.zip'])
        original = (self.folder / 'FS25_Existing.zip').read_bytes()
        self.hub.apply(second)
        self.assertFalse((self.folder / 'FS25_New.zip').is_symlink())
        self.assertFalse((self.folder / 'FS25_Dep.zip').is_symlink())
        self.assertEqual((self.folder / 'FS25_Existing.zip').read_bytes(), original)

    def test_only_owned_symlinks_are_removed_when_a_mod_is_deselected(self):
        self.hub.set_selection(self.loadout, ['FS25_New.zip'])
        self.hub.apply(self.loadout)
        manual = self.folder / 'FS25_Manual.zip'
        manual.symlink_to(self.library / 'FS25_Existing.zip')
        original = (self.folder / 'FS25_Existing.zip').read_bytes()
        self.hub.set_selection(self.loadout, ['FS25_Map.zip'])
        self.hub.apply(self.loadout)
        self.assertFalse((self.folder / 'FS25_New.zip').is_symlink())
        self.assertFalse((self.folder / 'FS25_Dep.zip').is_symlink())
        self.assertTrue(manual.is_symlink())
        self.assertEqual((self.folder / 'FS25_Existing.zip').read_bytes(), original)

    def test_download_that_replaces_a_managed_link_is_not_deleted(self):
        self.hub.set_selection(self.loadout, ['FS25_New.zip'])
        self.hub.apply(self.loadout)
        downloaded = self.folder / 'FS25_New.zip'
        downloaded.unlink()
        make_mod(downloaded, version='9.0.0.0')
        contents = downloaded.read_bytes()
        self.hub.set_selection(self.loadout, ['FS25_Map.zip'])
        self.hub.apply(self.loadout)
        self.assertFalse(downloaded.is_symlink())
        self.assertEqual(downloaded.read_bytes(), contents)

    def test_different_selected_version_updates_owned_link_without_touching_sources(self):
        self.hub.set_selection(self.loadout, ['FS25_New.zip'])
        self.hub.apply(self.loadout)
        alternate = self.home / 'Different version'
        alternate.mkdir()
        make_mod(alternate / 'FS25_New.zip', version='0.5.0.0', deps=['FS25_Dep'])
        self.hub.add_mod_source(alternate)
        self.hub.scan()
        original = (self.library / 'FS25_New.zip').read_bytes()
        self.hub.set_mod_source(self.loadout, 'FS25_New.zip', str(alternate / 'FS25_New.zip'))
        self.hub.apply(self.loadout)
        self.assertEqual((self.folder / 'FS25_New.zip').resolve(), alternate / 'FS25_New.zip')
        self.assertEqual((self.library / 'FS25_New.zip').read_bytes(), original)

    def test_conflicting_real_file_is_never_replaced(self):
        name = 'FS25_Existing.zip'
        make_mod(self.library / name, version='2.0.0.0')
        self.hub.scan()
        self.hub.set_mod_source(self.loadout, name, str(self.library / name))
        before = (self.folder / name).read_bytes()
        settings, career = self.settings.read_bytes(), self.career.read_bytes()
        with self.assertRaisesRegex(HubError, 'already contains a different source copy'):
            self.hub.apply(self.loadout)
        self.assertEqual((self.folder / name).read_bytes(), before)
        self.assertEqual(self.settings.read_bytes(), settings)
        self.assertEqual(self.career.read_bytes(), career)

    def test_launch_normally_restores_original_override_after_switching_folders(self):
        settings, career = self.settings.read_bytes(), self.career.read_bytes()
        self.hub.apply(self.loadout)
        second = self.hub.new_loadout('Other server', ['FS25_Existing.zip'])
        self.hub.add_mod_source(self.library)
        self.hub.set_loadout_mod_folder(second, self.library)
        self.hub.apply(second)
        self.hub.apply(second)
        career_before_disable = self.career.read_bytes()
        self.hub.disable_active_loadout()
        original = read_xml(settings).find('modsDirectoryOverride')
        restored = read_xml(self.settings.read_bytes()).find('modsDirectoryOverride')
        self.assertEqual(restored.attrib, original.attrib)
        self.assertEqual(self.career.read_bytes(), career_before_disable)
        self.assertTrue(self.hub.config['last_applied']['disabled'])

    def test_launch_normally_preserves_override_changed_manually(self):
        self.hub.apply(self.loadout)
        self.settings.write_text('<gameSettings><modsDirectoryOverride active="true" directory="Z:/OtherMods"/></gameSettings>')
        before = self.settings.read_bytes()
        self.assertIsNone(self.hub.disable_active_loadout())
        self.assertEqual(self.settings.read_bytes(), before)

    def test_loadout_without_source_folder_reuses_one_permanent_folder(self):
        self.hub.set_loadout_mod_folder(self.loadout, None)
        self.hub.apply(self.loadout)
        directory = self.hub.active_mod_directory()
        self.hub.apply(self.loadout)
        self.assertEqual(self.hub.active_mod_directory(), directory)
        self.assertEqual(len(list((self.hub.data / 'applied').iterdir())), 1)

    def test_config_save_failure_rolls_back_game_files_and_symlinks(self):
        self.hub.set_selection(self.loadout, ['FS25_New.zip'])
        self.hub.apply(self.loadout)
        old_settings, old_career = self.settings.read_bytes(), self.career.read_bytes()
        old_links = copy.deepcopy(self.hub.config['loadout_folder_links'])
        old_last = copy.deepcopy(self.hub.config['last_applied'])
        self.hub.set_selection(self.loadout, ['FS25_Map.zip'])
        original_save = self.hub.save_config
        calls = 0
        def save():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('Disk full')
            original_save()
        with patch.object(self.hub, 'save_config', side_effect=save):
            with self.assertRaisesRegex(OSError, 'Disk full'):
                self.hub.apply(self.loadout)
        self.assertEqual(self.settings.read_bytes(), old_settings)
        self.assertEqual(self.career.read_bytes(), old_career)
        self.assertEqual(self.hub.config['loadout_folder_links'], old_links)
        self.assertEqual(self.hub.config['last_applied'], old_last)
        self.assertTrue((self.folder / 'FS25_New.zip').is_symlink())
        self.assertTrue((self.folder / 'FS25_Dep.zip').is_symlink())


if __name__ == '__main__':
    unittest.main()
