"""Use disposable folder identities, local agent sessions and synthetic schedules."""
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app import cli, directory as d, project_hub as hub
from app.registry import catalog, save_catalog


class HubTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.state = base / 'State'
        self.private = self.state / 'private'
        self.private.mkdir(parents=True)
        self.sessions = self.private / 'work-sessions.json'
        for ctx in (
            patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=str(self.state)),
            patch.object(d, 'ROOT', base / 'Docs'),
            patch.object(d, 'STATE', self.state / 'directory.json'),
            patch.object(d, 'ADMIN', base / 'Admin'),
            patch.object(d, 'INDEX', {}),
            patch('socket.create_connection', side_effect=AssertionError('unexpected network request')),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)
        d.ROOT.mkdir()
        self.source = d.ROOT / 'Source'
        self.source.mkdir()
        d.register_folder('LAB', self.source, 'The Lab', 'Research')
        self.other = d.ROOT / 'Books'
        self.other.mkdir()
        d.register_folder('BOOK', self.other, 'Book project', 'Research')

    def read(self, code='LAB'):
        return d.handle(dict(action='workspace', project=code))

    def cli(self, *args, stdin=''):
        with patch('sys.stdin', io.StringIO(stdin)), patch('sys.stdout', io.StringIO()) as output:
            self.assertEqual(cli.main(['work', *args]), 0)
        return json.loads(output.getvalue())

    def test_browsing_never_touches_documents(self):
        from app import profiles
        original_stat, original_scan = os.stat, os.scandir
        def guard(fn):
            def checked(path, *args, **kwargs):
                if not isinstance(path, int) and Path(path).is_relative_to(d.ROOT):
                    self.fail(f'Browsing accessed {path}')
                return fn(path, *args, **kwargs)
            return checked
        with patch('os.stat', guard(original_stat)), patch('os.scandir', guard(original_scan)), \
             patch('app.workspace.project_media_root', side_effect=AssertionError('original gallery')), \
             patch.object(d, 'scan', side_effect=AssertionError('live scan')), \
             patch.object(hub, '_activity', side_effect=AssertionError('file history')):
            rows = d.handle(dict(action='saved'))['rows']
            view = d.handle(dict(action='workspace', project='LAB', op='saved'))
            self.assertEqual(view['folders'], [row for row in rows if row['code'] == 'LAB'])
            self.assertEqual(view['folders'][0]['path'], 'Source')
            self.assertEqual(view['recent'], [])
            self.assertTrue(list(profiles._entries()))
            for action in ('options', 'search', 'checks-last'):
                d.handle(dict(action=action))
        self.assertFalse(d.INDEX)
        key = view['folders'][0]['id']
        with patch.object(subprocess, 'run') as launch:
            d.handle(dict(action='folder', id=key))
            self.assertEqual(launch.call_args.args[0], ['/usr/bin/open', str(self.source)])
            self.source.rename(d.ROOT / 'Moved')
            with self.assertRaises(ValueError):
                d.handle(dict(action='folder', id=key))
            launch.assert_called_once()

    def test_private_start_inspect_finish(self):
        before = d.STATE.read_bytes()
        with patch.object(Path, 'cwd', return_value=self.source):
            first = self.cli('start', '--agent', 'codex')
            self.assertEqual((first['project_code'], first['tracking']), ('LAB', 'shared'))
            self.assertFalse(first['active'])
            second = self.cli('start', 'LAB', '--agent', 'claude')
            self.assertEqual(second['overlap'], ['codex'])
            self.assertEqual([r['agent'] for r in self.read()['active']], ['codex', 'claude'])
            self.assertFalse(self.read('BOOK')['active'])
            (self.source / 'work.md').write_text('do not index this text')
            mid = self.cli('inspect', 'LAB', '--session', first['session'])
            self.assertTrue(mid['changed'])
            self.assertEqual(mid['overlap'], ['claude'])
            self.assertEqual(mid['recent'][0]['name'], 'work.md')
            self.assertNotIn('do not index', str(mid))
            self.assertNotIn('work.md', self.sessions.read_text())
            done = self.cli('finish', '--session', second['session'])
            self.assertEqual(done['checks']['mode'], 'quick')
            self.assertTrue(done['active'])
            last = self.cli('finish', '--session', first['session'])
            self.assertEqual(last['overlap'], ['claude'])
            self.assertFalse(last['active'])
            self.assertEqual(self.read()['checks']['checked'], last['checks']['checked'])
        self.assertEqual(json.loads(self.sessions.read_bytes()), {})
        self.assertEqual(d.STATE.read_bytes(), before)
        self.assertFalse((self.private / 'handoffs').exists())

    def test_cross_folder_and_expired_sessions(self):
        session = hub.workflow('start', 'LAB')['session']
        with self.assertRaises(ValueError):
            hub.workflow('finish', 'BOOK', session=session)
        with self.assertRaises(ValueError):
            hub.workflow('finish', 'LAB')
        with patch('app.project_hub.time.time', return_value=10**11):
            self.assertFalse(self.read()['active'])
            with self.assertRaises(ValueError):
                hub.workflow('finish', 'LAB', session=session)
        self.assertFalse(hub.workflow('finish', 'LAB', session=session)['changed'])
        with self.assertRaises(ValueError):
            hub.workflow('finish', 'LAB', session=session)

    def test_read_only_fallback_compares_metadata(self):
        with patch.object(d, 'editing', side_effect=PermissionError):
            result = hub.workflow('start', 'LAB')
            self.assertEqual(result['tracking'], 'snapshot')
            (self.source / 'a.txt').touch()
            with self.assertRaises(ValueError):
                hub.workflow('finish', 'BOOK', session=result['session'])
            finished = hub.workflow('finish', 'LAB', session=result['session'])
            self.assertTrue(finished['changed'])
            self.assertEqual(finished['checks']['mode'], 'quick')
        self.assertFalse(self.sessions.exists())
        self.assertFalse((self.private / 'checks').exists())

    def test_handoff_is_one_atomic_note(self):
        current = self.read()
        self.assertIsNone(current['handoff'])
        note = 'Dec 24 · Reviewed the layout. Next, test the small screen.'
        saved = self.cli('handoff', 'LAB', '--revision', current['revision'], stdin=note)
        self.assertTrue(saved['saved'])
        self.assertEqual(d.context('LAB')['handoff'], note)
        self.assertEqual(hub.workflow('inspect', 'LAB')['handoff'], note)
        self.assertEqual(self.read()['revision'], saved['revision'])
        with self.assertRaises(ValueError):
            hub.handoff('LAB', 'Another edit', current['revision'])
        for rejected in ('', '💡'*1024, 'password=unwanted', 'A\0B'):
            with self.assertRaises(ValueError):
                hub.handoff('LAB', rejected, saved['revision'])
        self.assertEqual(d.context('LAB')['handoff'], note)
        updated = d.handle(dict(action='workspace', op='handoff', project='LAB', text='Next', revision=saved['revision']))
        self.assertEqual(self.read()['revision'], updated['revision'])
        self.assertEqual(self.read()['handoff'], 'Next')
        self.assertEqual(len(list((self.private / 'handoffs').iterdir())), 1)

    def test_linked_notes_and_session_state_are_rejected(self):
        notes = self.private / 'handoffs'
        notes.symlink_to(self.other, target_is_directory=True)
        self.assertIsNone(self.read()['revision'])
        with self.assertRaises(ValueError):
            hub.handoff('LAB', 'Text', 'invalid')
        notes.unlink()
        target = self.other / 'untouched'
        target.write_text('{}')
        self.sessions.symlink_to(target)
        with self.assertRaises(ValueError):
            hub.workflow('start', 'LAB')
        self.assertEqual(target.read_text(), '{}')

    def test_relationships_are_shared_and_versioned(self):
        a, b = self.read(), self.read('BOOK')
        edge = dict(action='workspace', op='relate', project='LAB', peer='BOOK', kind='needs',
                    relation_revision=a['relation_revision'])
        d.handle(edge)
        self.assertEqual(self.read()['related'][0]['kind'], 'needs')
        session = hub.workflow('start', 'LAB')
        done = hub.workflow('finish', 'LAB', session=session['session'])
        self.assertEqual(done['related'][0]['status'], 'review')
        self.assertIn('dependency BOOK', str(done['next_steps']))
        reverse = self.read('BOOK')
        self.assertEqual(reverse['related'][0]['kind'], 'required')
        self.assertFalse(reverse['projects'])
        with self.assertRaises(ValueError):
            d.handle(dict(edge, kind='remove', relation_revision=b['relation_revision']))
        d.handle(dict(edge, project='BOOK', peer='LAB', kind='remove', relation_revision=reverse['relation_revision']))
        self.assertFalse(self.read()['related'])
        for peer in ('LAB', 'unknown'):
            with self.assertRaises(ValueError):
                d.handle(dict(edge, peer=peer))

    def test_activity_is_metadata_only_and_bounded(self):
        for name in ('node_modules', 'Recovery', 'backup-v1', '.keys'):
            folder = self.source / name
            folder.mkdir()
            (folder / 'private.txt').touch()
        for name in ('.env', 'secrets.json', 'token.txt', 'test.pem', 'password.md'):
            (self.source / name).touch()
        (self.source / 'nested').symlink_to(self.other, target_is_directory=True)
        (self.other / 'test.txt').touch()
        entry = self.source / 'report.docx'
        entry.write_text('private text')
        with patch.object(Path, 'read_bytes', side_effect=AssertionError), patch.object(Path, 'read_text', side_effect=AssertionError):
            sample = hub._activity(self.source)
        self.assertEqual([r['name'] for r in sample['recent']], ['report.docx'])
        self.assertTrue(hub._activity(self.source, 1)['partial'])
        self.assertNotIn('private text', str(self.read()))
        old = self.source.rename(d.ROOT / 'Previous')
        self.source.mkdir()
        (self.source / 'wrong.txt').touch()
        missing = self.read()
        self.assertTrue(missing['folders'][0]['missing'])
        self.assertFalse(missing['recent'])
        with self.assertRaises(ValueError):
            hub.workflow('start', 'LAB')
        self.assertTrue(old.exists())

    def test_member_folder_apps_and_schedule(self):
        child = self.source / 'Web'
        child.mkdir()
        d.register_folder('LAB', child, 'Web project', '', member=True)
        (child / 'index.html').touch()
        db = catalog()
        db['apps'].append(dict(name='Site', slug='website', url='http://localhost:4555',
                              processes=[dict(repo=str(child), command='private-command', name='Local')]))
        db['links'].append(dict(name='Hosted', slug='hosted', url='https://example.org/'))
        save_catalog(db)
        gallery = self.state / 'Project Media' / 'hosted'
        gallery.mkdir(parents=True)
        (gallery / 'media.json').write_text(json.dumps({'project':'LAB'}))
        with patch.object(Path, 'cwd', return_value=child):
            self.assertEqual(hub.workflow('inspect')['working_path'],str(child))
        schedule = dict(id='C', project='LAB', name='Demo', start='', end='', items=[
            dict(id='D01',title='Visible item',reference='',due='2027-01-01',status='Open'),
            dict(id='D02',title='Closed item',reference='',due='',status='Accepted')])
        (self.private / 'deliverables.json').write_text(json.dumps(dict(schema=1, contracts=[schedule])))
        result = self.read()
        self.assertEqual([app['slug'] for app in result['apps']], ['website', 'hosted'])
        self.assertEqual(len(result['folders']), 2)
        self.assertEqual([f['name'] for f in result['recent']], ['index.html'])
        self.assertEqual([m['title'] for m in result['milestones']], ['Visible item'])
        self.assertFalse(self.read('BOOK')['milestones'])
        self.assertNotIn('private-command', str(result))
        self.assertFalse(Path(result['deliverables_folder']).exists())

    def test_local_git_commits_without_messages(self):
        def git(*args):
            subprocess.run(['/usr/bin/git','-C',self.source,'-c','user.name=Test','-c','user.email=test@example.org',
                            '-c','commit.gpgsign=false','-c','core.hooksPath=/dev/null',*args],
                           check=True, capture_output=True)
        git('init','-q')
        first = hub.workflow('inspect', 'LAB')
        git('commit', '--allow-empty', '-qm', 'private subject')
        result = hub.workflow('inspect', 'LAB')
        self.assertNotEqual(first['fingerprint'], result['fingerprint'])
        self.assertTrue(result['recent'][0]['name'].startswith('Commit '))
        self.assertNotIn('private subject',str(result))

    def test_comparison_copy_is_not_a_working_folder(self):
        data = d.read_state()
        data['projects']['LAB']['copies'] = {'Source/second':'demo'}
        d.write_state(data)
        copy = self.source / 'second'
        copy.mkdir()
        (copy / 'private.jpg').touch()
        self.assertFalse(self.read()['recent'])
        with patch.object(Path,'cwd',return_value=copy):
            self.assertEqual(hub.workflow('inspect')['role'], 'demo')
            with self.assertRaises(ValueError):
                hub.workflow('start')
