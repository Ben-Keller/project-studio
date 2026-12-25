"""Local directory identity behavior across mount changes and explicit rebinds."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from app import directory as d


class FolderIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.project = root / 'Report'
        self.project.mkdir()
        self.apps = []
        for change in (patch.object(d, 'ROOT', root),
                       patch.object(d, 'STATE', root / 'directory.json'),
                       patch.object(d, 'INDEX', {}),
                       patch.object(d, 'catalog', return_value={'apps': self.apps}),
                       patch.object(d, '_volume_uuid', return_value='ab' * 16)):
            change.start()
            self.addCleanup(change.stop)

    def test_device_can_change_but_volume_and_inode_must_match(self):
        path = Mock()
        stat = path.stat.return_value
        stat.st_dev, stat.st_ino = 7, 42
        stable = d.ident(path)
        old = d.legacy_ident(path)
        self.assertEqual(stable, 'vol-' + 'ab' * 16 + '-42')
        self.assertTrue(d.matches_ident(path, old))
        stat.st_dev = 8
        self.assertTrue(d.matches_ident(path, stable))
        self.assertFalse(d.matches_ident(path, old))
        with patch.object(d, '_volume_uuid', return_value='cd' * 16):
            self.assertFalse(d.matches_ident(path, stable))
        with patch.object(d, '_volume_uuid', return_value=None):
            self.assertEqual(d.ident(path), '8-42')
            self.assertFalse(d.matches_ident(path, stable))
        stat.st_dev, stat.st_ino = 7, 43
        self.assertFalse(d.matches_ident(path, stable))
        self.assertFalse(d.matches_ident(path, old))

    def test_legacy_context_and_scan_do_not_migrate_until_rebind(self):
        path = self.project
        old = d.legacy_ident(path)
        self.apps.append(dict(name='Report', slug='viewer', processes=[dict(repo=str(path))]))
        d.write_state(dict(projects={'R': dict(path=path.name, id=old)}, paths={str(path): old}))
        before = d.STATE.read_bytes()
        self.assertEqual(d.context('viewer')['working_path'], str(path))
        self.assertEqual([r.get('code') for r in d.scan()['rows']], ['R'])
        preview = d.rebind('R', path)
        self.assertEqual(preview['previous'], old)
        self.assertEqual(preview['observed'], d.ident(path))
        self.assertEqual(d.STATE.read_bytes(), before)
        d.rebind('R', path, preview['revision'])
        saved = d.read_state()
        self.assertEqual(saved['projects']['R']['id'], d.ident(path))
        self.assertEqual(saved['paths'][str(path)], d.ident(path))
        self.assertEqual(d.context('R')['working_path'], str(path))

    def test_stale_primary_blocks_app_even_if_no_separate_path_id(self):
        path = self.project
        stat = path.stat()
        stale = f'{stat.st_dev + 1}-{stat.st_ino}'
        self.apps.append(dict(name='Report', slug='viewer', processes=[dict(repo=str(path))]))
        d.write_state(dict(projects={'R': dict(path=path.name, id=stale)}))
        with self.assertRaises(ValueError):
            d.context('viewer')
        self.assertFalse([r for r in d.scan()['rows'] if not r.get('missing')])
        preview = d.rebind('R', path)
        with patch.object(d, '_volume_uuid', return_value='cd' * 16):
            with self.assertRaises(ValueError):
                d.rebind('R', path, preview['revision'])
        self.assertEqual(d.read_state()['projects']['R']['id'], stale)
        d.rebind('R', path, preview['revision'])
        self.assertEqual(d.context('viewer')['project_code'], 'R')

    def test_legacy_member_needs_independent_verification(self):
        member = self.project / 'Viewer'
        member.mkdir()
        self.apps.append(dict(name='Viewer', slug='viewer', processes=[dict(repo=str(member))]))
        stat = member.stat()
        stale = f'{stat.st_dev + 1}-{stat.st_ino}'
        record = dict(path='Report', id=d.ident(self.project), members=['Report/Viewer'])
        d.write_state(dict(projects={'R': record}, paths={str(member): stale}))
        self.assertEqual(d.context('R')['project_code'], 'R')
        with self.assertRaises(ValueError):
            d.context('viewer')
        with self.assertRaises(ValueError):
            d.context(here=member)
        self.assertTrue(any(r.get('missing') for r in d.scan()['rows']))
        d.rebind('R', member, d.rebind('R', member)['revision'])
        self.assertEqual(d.context('viewer')['working_path'], str(member))
        self.assertFalse(any(r.get('missing') for r in d.scan()['rows']))


class VolumeUUIDTests(unittest.TestCase):
    def test_volume_buffer_requires_full_nonzero_uuid(self):
        uuid = bytes(range(16))
        for length, value, expected in ((20, uuid, uuid.hex()), (4, uuid, None), (20, bytes(16), None)):
            def read_attribute(path, attrs, result, size, flags):
                self.assertEqual(size, 20)
                result.raw = struct.pack('=I16s', length, value)
                return 0
            with patch.object(d, '_GETATTRLIST', read_attribute):
                self.assertEqual(d._volume_uuid(Path('.')), expected)
        with patch.object(d, '_GETATTRLIST', return_value=-1):
            self.assertIsNone(d._volume_uuid(Path('.')))
        with patch.object(d, '_GETATTRLIST', None):
            self.assertIsNone(d._volume_uuid(Path('.')))
