"""State consistency checks. All files, including recovery markers, are temporary."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from app import directory, registry, repair, storage, workspace


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / 'state'
        self.directory = self.state / 'directory.json'
        self.catalog = self.state / 'private/catalog.json'
        self.marker = repair.marker_path(self.directory)
        docs = self.root / 'Documents'
        self.old = docs / 'Original'
        self.old.mkdir(parents=True)
        self.new = docs / 'Moved'
        for ctx in (patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=str(self.state)),
                    patch.object(directory, 'STATE', self.directory),
                    patch.object(directory, 'ROOT', docs),
                    patch.object(directory, 'INDEX', {})):
            ctx.start()
            self.addCleanup(ctx.stop)
        value = registry.catalog()
        value['apps'].append(dict(slug='demo', name='Demo', url='http://localhost:8100',
                                  processes=[dict(name='web', repo=str(self.old), command='demo --local')]))
        registry.save_catalog(value)
        identity = directory.ident(self.old)
        directory.write_state(dict(
            paths={str(self.old): identity},
            projects={'DEMO': dict(path='Main', members=['Original'],
                                   member_titles={'Original': 'Web app'})},
        ))
        self.old.rename(self.new)
        directory.INDEX['moved'] = (self.old, None, False, (), self.new)
        self.before = (self.catalog.read_bytes(), self.directory.read_bytes())

    def move(self):
        return directory.handle(dict(action='repair', id='moved'))

    def assert_original(self):
        self.assertEqual((self.catalog.read_bytes(), self.directory.read_bytes()), self.before)
        self.assertFalse(self.marker.exists())

    def test_member_move_preserves_titles_and_commands(self):
        self.assertEqual(self.move(), {'ok': True})
        saved = directory.read_state()
        self.assertEqual(saved['projects']['DEMO']['members'], ['Moved'])
        self.assertEqual(saved['projects']['DEMO']['member_titles'], {'Moved': 'Web app'})
        self.assertEqual(list(saved['paths']), [str(self.new)])
        proc = registry.catalog()['apps'][0]['processes'][0]
        self.assertEqual(proc, dict(name='web', repo=str(self.new), command='demo --local'))
        self.assertFalse(self.marker.exists())

    def test_failed_replacements_restore_exact_originals(self):
        replace = os.replace
        for path in (self.marker, self.directory, self.catalog):
            def fail(source, destination):
                if destination == path:
                    raise OSError('simulated failure')
                replace(source, destination)
            with self.subTest(path=path), patch.object(storage.os, 'replace', fail):
                with self.assertRaisesRegex(OSError, 'simulated failure'):
                    self.move()
                self.assert_original()
                self.assertFalse(list(self.state.rglob('.writing-*')))

    def interrupt(self, committed=False):
        write = storage.atomic_bytes
        def interrupt(path, content):
            if path == self.catalog:
                if committed:
                    write(path, content)
                raise KeyboardInterrupt
            write(path, content)
        with patch.object(repair, 'atomic_bytes', interrupt), self.assertRaises(KeyboardInterrupt):
            self.move()
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)

    def test_interrupted_before_commit_reads_original_until_next_edit(self):
        self.interrupt()
        self.assertNotEqual(self.directory.read_bytes(), self.before[1])
        self.assertEqual(directory.read_state(), json.loads(self.before[1]))
        self.assertTrue(self.marker.exists())
        with self.assertRaisesRegex(ValueError, 'Pending folder repair'):
            workspace.copy_workspace(self.state, self.root / 'backup', apply=True)
        with self.assertRaisesRegex(ValueError, 'Interrupted folder repair'):
            registry.save_catalog(registry.catalog())
        with directory.editing():
            self.assert_original()

    def test_interrupted_after_commit_keeps_both_new_versions(self):
        self.interrupt(committed=True)
        with directory.editing():
            self.assertFalse(self.marker.exists())
        self.assertIn(str(self.new), directory.read_state()['paths'])
        self.assertEqual(registry.catalog()['apps'][0]['processes'][0]['repo'], str(self.new))

    def test_recovery_refuses_unrelated_edits(self):
        self.interrupt()
        self.directory.write_bytes(b'{"newer":true}')
        with self.assertRaisesRegex(ValueError, 'Interrupted folder repair'):
            with directory.editing():
                self.fail('An unrecognized file must stop recovery')
        self.assertEqual(self.directory.read_bytes(), b'{"newer":true}')
        self.assertTrue(self.marker.exists())

    def test_stale_directory_or_catalog_blocks_both_writes(self):
        value = registry.catalog()
        value['apps'][0]['processes'][0]['repo'] = str(self.new)
        with self.assertRaisesRegex(ValueError, 'Directory changed'):
            registry.save_repair(value, self.directory, b'{}', {})
        self.assert_original()
        other = registry.catalog()
        other['metadata']['label'] = 'newer'
        registry.save_catalog(other)
        with self.assertRaisesRegex(ValueError, 'Another writer'):
            registry.save_repair(value, self.directory, self.before[1], {})
        self.assertEqual(registry.catalog(), other)
        self.assertEqual(self.directory.read_bytes(), self.before[1])

    def test_concurrent_catalog_edits_have_one_winner(self):
        ready = Barrier(2, timeout=5)

        def edit(label):
            data = registry.catalog()
            data['metadata']['label'] = label
            ready.wait()
            try:
                registry.save_catalog(data)
            except ValueError as error:
                self.assertIn('Another writer', str(error))
                return None
            return label

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(edit, ['one', 'two']))
        self.assertEqual(results.count(None), 1)
        self.assertIn(registry.catalog()['metadata']['label'], results)

    def test_repair_rechecks_identity_and_rejects_an_assigned_target(self):
        with patch.object(directory, 'matches_ident', side_effect=[True, False]):
            with self.assertRaisesRegex(ValueError, 'Folder changed'):
                self.move()
        self.assert_original()
        data = directory.read_state()
        data['projects']['OTHER'] = dict(path='Moved')
        directory.write_state(data)
        with self.assertRaisesRegex(ValueError, 'already assigned'):
            self.move()
        self.assertEqual(directory.read_state(), data)
        self.assertEqual(self.catalog.read_bytes(), self.before[0])

    def test_backup_rejects_late_catalog_change(self):
        destination = self.root / 'backup'
        copy = workspace.shutil.copy2
        def copy_then_edit(source, target):
            copy(source, target)
            if source == self.directory:
                value = registry.catalog()
                value['metadata']['label'] = 'changed during backup'
                registry.save_catalog(value)
        with patch.object(workspace.shutil, 'copy2', copy_then_edit):
            with self.assertRaisesRegex(ValueError, 'Source changed'):
                workspace.copy_workspace(self.state, destination, apply=True)
        self.assertFalse(destination.exists())
        self.assertFalse(list(self.root.glob('.studio-import-*')))

    def test_atomic_storage_rejects_link_and_preserves_destination(self):
        link = self.state / 'preferences.json'
        link.symlink_to(self.directory)
        with self.assertRaises(ValueError):
            workspace.save_preferences(self.state, {'projectStudioMode': 'portfolio'})
        self.assertTrue(link.is_symlink())
        self.assert_original()
        self.assertFalse(list(self.state.rglob('.writing-*')))

    def test_reloading_does_not_mutate_an_earlier_catalog(self):
        import local_tools_launcher as launcher
        old = registry.catalog()
        updated = registry.catalog()
        updated['metadata']['CARD_TAGS'] = {'demo': ['new']}
        registry.save_catalog(updated)
        with (patch.object(launcher, '_user_catalog', old),
              patch.object(launcher, 'PORTFOLIO_COPY', {}),
              patch.object(launcher, '_STATUS_CACHE', {'demo': 'old'})):
            launcher._reload_catalog()
            self.assertEqual(launcher._card_tags('demo'), ('new',))
            self.assertEqual(launcher._STATUS_CACHE, {})
            self.assertEqual(old['metadata'], {})
            with patch.object(launcher, 'default_apps', side_effect=AssertionError('second catalog read')):
                self.assertIn('data-slug="demo"', launcher._index_html())
