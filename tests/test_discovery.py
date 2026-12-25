"""Discovery only writes Studio metadata after a review of a current suggestion."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import cli, directory as d, discovery


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'User'
        self.apps = []
        for change in (patch.object(d, 'ROOT', self.home / 'Documents'),
                       patch.object(d, 'STATE', self.root / 'State' / 'directory.json'),
                       patch.object(d, 'catalog', return_value={'apps': self.apps}),
                       patch.object(discovery, '_home', return_value=self.home)):
            change.start()
            self.addCleanup(change.stop)
        self.base = self.folder('Documents/Atlas', 'README.md')
        d.write_state(dict(projects={'Atlas': dict(path='Atlas', title='The Atlas',
                                                   id=d.ident(self.base), copies={'Previous release': 'demo'})}))

    def folder(self, path, *files):
        folder = self.home / path
        folder.mkdir(parents=True, exist_ok=True)
        for name in files:
            (folder / name).write_bytes(b'invalid data that must never be parsed')
        return folder

    def request(self, op='scan', **fields):
        return d.handle(dict(action='discover', op=op, **fields))

    def test_skips_dependencies_archives_registered_apps_and_symlinks(self):
        for rel in ('Archive/Private', 'Previous release/Deep', 'Atlas/Dependencies/node_modules/lib',
                    'Atlas/03_Outputs/Build', 'Project (old)', 'Recovery folder', '.hidden',
                    'Report - backup', 'Study (Backup)', 'Credentials', 'Project.app/Contents', 'venv', 'Library'):
            self.folder('Documents/'+rel if rel != 'Library' else rel, 'Brief.md')
        self.folder('Documents/Atlas/subpackage', 'package.json')
        self.folder('Documents/Website', '.git')
        website = self.folder('Documents/Website/App', 'package.json')
        self.apps.append(dict(name='Website', slug='website', processes=[dict(repo=str(website))]))
        (d.ROOT / 'link').symlink_to(d.ROOT / 'Archive/Private')
        self.folder('Documents/Fake').joinpath('Brief.md').symlink_to(self.base / 'README.md')
        before = d.STATE.read_bytes()
        result = self.request()
        self.assertEqual(result['rows'], [])
        self.assertEqual(result['roots'], ['Documents'])
        self.assertFalse(result['truncated'])
        self.assertEqual(d.STATE.read_bytes(), before)

    def test_read_only_matching_including_creative_work_and_external_folders(self):
        self.folder('Documents/Atlas/Tool', 'project-studio.json')
        self.folder('Documents/Atlas/Studio/.git')
        self.folder('Documents/New pipeline/00_Inputs')
        self.folder('Documents/New pipeline/01_Code')
        self.folder('Documents/Research/QGIS', 'private-title.qgz')
        self.folder('Desktop/The-Atlas', 'package.json')
        self.folder('Developer/Lab', 'README.md', 'example.py')
        self.folder('Downloads', 'Movie.prproj')
        before = d.STATE.read_bytes()
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(['discover', '--json']), 0)
        result = json.loads(out.getvalue())
        rows = {r['name']: r for r in result['rows']}
        self.assertEqual(set(rows), {'Studio', 'Tool', 'New pipeline', 'QGIS', 'The-Atlas', 'Lab'})
        self.assertNotIn('private-title', out.getvalue())
        self.assertEqual(rows['Tool']['match'], 'Atlas')
        self.assertEqual(rows['Studio']['evidence'], ['Git'])
        self.assertEqual(rows['The-Atlas']['match'], 'Atlas')
        self.assertFalse(rows['The-Atlas']['linkable'])
        self.assertTrue(rows['New pipeline']['linkable'])
        with self.assertRaises(ValueError):
            self.request('link', id=rows['Lab']['id'], code='LAB', member=False,
                         organization='Studio', title='Lab', path=str(d.ROOT/'Other'))
        self.assertEqual(d.STATE.read_bytes(), before)

    def test_dismiss_restore_and_explicit_member_link(self):
        child = self.folder('Documents/Atlas/Canvas', 'Brief.md')
        key = self.request()['rows'][0]['id']
        self.request('dismiss', id=key)
        self.assertTrue(self.request()['rows'][0]['dismissed'])
        self.assertNotIn('Canvas', d.STATE.read_text())
        with self.assertRaises(ValueError):
            self.request('link', id=key, member=True, code='Atlas', title='Canvas')
        self.request('restore', id=key)
        self.assertFalse(self.request()['rows'][0]['dismissed'])
        self.request('link', id=key, member=True, code='Atlas', title='Canvas')
        self.assertEqual(d.read_state()['paths'][str(child)], d.ident(child))
        self.assertEqual(d.context(here=child)['working_path'], str(child))
        self.assertEqual(self.request()['rows'], [])
        self.assertEqual(self.apps, [])

    def test_create_folder_project_leaves_files_and_launchers_untouched(self):
        path = self.folder('Documents/Studio Notes', 'project-studio.json')
        key = self.request()['rows'][0]['id']
        params = dict(id=key, member=False, code='NOTES', title='Studio notes', organization='Team')
        for invalid in (dict(id='unknown'), dict(code='ATLAS'), dict(title=' '),
                        dict(organization=''), dict(member='false'), dict(code='../escape')):
            with self.assertRaises(ValueError):
                self.request('link', **{**params, **invalid})
        self.request('link', **params)
        record = d.read_state()['projects']['NOTES']
        self.assertEqual(record['id'], d.ident(path))
        self.assertEqual(record['organization'], 'Team')
        self.assertEqual(d.context('NOTES')['working_path'], str(path))
        self.assertEqual(list(path.iterdir()), [path / 'project-studio.json'])
        self.assertEqual(self.apps, [])
        self.assertEqual(self.request()['rows'], [])

    def test_folder_replacement_after_review_and_during_link_is_rejected(self):
        current = self.folder('Documents/Research', 'Brief.md')
        params = dict(member=False, code='LAB', title='Research', organization='Studio')
        key = self.request()['rows'][0]['id']
        current.rename(self.root / 'Old')
        self.folder('Documents/Research', 'Brief.md')
        with self.assertRaises(ValueError):
            self.request('link', id=key, **params)
        new_key = self.request()['rows'][0]['id']
        register = d.register_folder
        def replaced(*args, **kwargs):
            current.rename(self.root / 'Also old')
            self.folder('Documents/Research', 'Brief.md')
            register(*args, **kwargs)
        with patch.object(d, 'register_folder', side_effect=replaced), self.assertRaises(ValueError):
            self.request('link', id=new_key, **params)
        self.assertNotIn('LAB', d.read_state()['projects'])

    def test_reports_search_limits(self):
        self.folder('Documents/Research/Map', 'Brief.md')
        for limit in ('MAX_FOLDERS', 'MAX_DEPTH', 'MAX_ENTRIES'):
            with self.subTest(limit=limit), patch.object(discovery, limit, 1):
                self.assertTrue(self.request()['truncated'])


class IsolatedProfileTests(unittest.TestCase):
    def test_temporary_profile_never_walks_home(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=temp), \
             patch.object(d, 'STATE', Path(temp)/'directory.json'), \
             patch.object(discovery.os, 'scandir', side_effect=AssertionError('Unexpected scan')):
            self.assertEqual(discovery.scan()['roots'], [])
