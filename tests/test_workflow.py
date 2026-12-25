"""End-to-end local workflows using disposable data and no running services."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import cli, directory as d, profiles
from app.registry import catalog, save_catalog
from app.workspace import save_preferences


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.state = self.home / 'state'
        for change in (patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=str(self.state)),
                       patch.object(d, 'STATE', self.state / 'directory.json'),
                       patch.object(d, 'ROOT', self.home / 'Documents'), patch.object(d, 'INDEX', {})):
            change.start()
            self.addCleanup(change.stop)
        d.ROOT.mkdir()
        for code in ('LAB', 'BOOK'):
            folder = d.ROOT / code
            folder.mkdir()
            d.register_folder(code, folder, code.title(), 'Study')
        data = catalog()
        data['apps'].append(dict(slug='tool', name='Example', note='Check local data', url='http://localhost:9000/',
                                 processes=[dict(repo=str(d.ROOT/'LAB'),name='server',command='private-command')]))
        save_catalog(data)

    def run_cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(cli.main(args), 0)
        return json.loads(output.getvalue())

    def test_automatic_checks_and_shared_handoff(self):
        start = self.run_cli('work','start','LAB','--agent','claude')
        other = self.run_cli('work','start','tool','--agent','codex')
        self.assertTrue(other['active'])
        with patch('sys.stdin',StringIO('Review Tuesday updates.')):
            self.run_cli('work','handoff','LAB','--revision',start['revision'])
        self.assertEqual(self.run_cli('work','inspect','tool')['handoff'], 'Review Tuesday updates.')
        self.run_cli('work','finish','tool','--session',other['session'])
        result = self.run_cli('work','finish','LAB','--session',start['session'])
        self.assertEqual(result['checks']['mode'], 'quick')
        self.assertIn('codex', result['overlap'])
        self.assertEqual(d.handle(dict(action='checks-last'))['totals']['projects'],2)
        self.assertEqual(self.run_cli('discover','--json')['rows'],[])

    def test_year_hints_are_read_only_and_code_specific(self):
        folder = d.ROOT / 'LAB'
        (folder/'.git').mkdir()
        (folder/'.git/HEAD').touch()
        with patch.object(d, 'git', return_value='2025-05-31\n2024-02-12') as git:
            self.assertEqual(profiles.action(dict(op='years',slug='tool'))['years'], ['2024','2025'])
            self.assertEqual(git.call_args.args[0],folder)
            self.assertEqual(profiles.action(dict(op='years',slug='project:BOOK'))['years'], [])
        self.assertFalse((self.state/'preferences.json').exists())

    def test_folder_cover_requires_exact_project_membership(self):
        import local_tools_launcher as launcher
        folder = self.state / 'Project Media' / 'book'
        folder.mkdir(parents=True)
        cover = folder / 'cover.jpg'
        cover.touch()
        manifest = folder / 'media.json'
        with patch.object(launcher, '_user_catalog', catalog()):
            for pair in [('book','UNKNOWN'), ('other','BOOK')]:
                manifest.write_text(json.dumps(dict(id=pair[0],project=pair[1])))
                self.assertIsNone(launcher._media_file('book','cover.jpg'))
            manifest.write_text(json.dumps(dict(id='book',project='BOOK')))
            self.assertEqual(launcher._media_file('book','cover.jpg'),cover)
            self.assertIsNone(launcher._media_file('book','media.json'))

    def test_search_index_never_returns_private_notes_or_commands(self):
        with patch.object(d, 'scan', side_effect=AssertionError):
            result = d.handle(dict(action='search'))
        self.assertEqual(len(result['projects']), 2)
        self.assertEqual(result['cards'][0]['slug'], 'tool')
        for private in ('private-command', 'localhost', str(self.home), 'Check local data'):
            self.assertNotIn(private, json.dumps(result))

    def test_atomic_bulk_stages_and_stale_undo(self):
        changes={'LAB':['','Active'], 'BOOK':['','Paused']}
        undo = d.handle(dict(action='stages',changes=changes))['undo']
        self.assertEqual(d.read_state()['projects']['BOOK']['lifecycle'],'Paused')
        d.update_stages(undo)
        self.assertNotIn('lifecycle',d.read_state()['projects']['LAB'])
        d.update_stages(changes)
        d.update_stages({'BOOK':['Paused','Active']})
        saved = d.STATE.read_bytes()
        with self.assertRaises(ValueError):
            d.update_stages(undo)
        self.assertEqual(saved, d.STATE.read_bytes())

    def edit(self, **fields):
        override = dict(year='2023–present',role='Developer',summary='Compare survey responses',
                        description='Find trends',outcome='Used in a workshop',evidence='Internal review notes')
        override.update(fields)
        save_preferences(self.state,dict(projectStudioPortfolioSettings=json.dumps(
            dict(projectOverrides={'project:BOOK':override}))))
        return next(row for row in d.handle(dict(action='profiles'))['rows'] if row['slug']=='project:BOOK')

    def test_export_review_tied_to_content_and_no_evidence_leak(self):
        row = self.edit()
        self.assertEqual(row['missing'],[])
        self.assertFalse(row['approved'])
        request = dict(op='preview',selected={row['slug']:row['revision']},format='case')
        with self.assertRaises(ValueError):
            profiles.action(request)
        profiles.action(dict(op='review', slug=row['slug'], revision=row['revision'], approve=True))
        for fmt in profiles.FORMATS:
            rendered=profiles.action(dict(request,format=fmt))['text']
            self.assertIn('Used in a workshop',rendered)
            self.assertNotIn('Internal review',rendered)
            self.assertNotIn('localhost',rendered)
            self.assertNotIn('project:BOOK',rendered)
            saved=Path(profiles.action(dict(request,op='save',format=fmt))['path'])
            self.assertEqual(saved.read_text(),rendered)
            self.assertEqual(saved.stat().st_mode & 0o777,0o600)
        self.assertFalse(self.edit(evidence='Updated notes')['approved'])
        with self.assertRaises(ValueError):
            profiles.action(request)

    def test_full_scan_separates_export_readiness_from_local_information(self):
        self.edit()
        report=self.run_cli('check','--mode','full','--offline','--json')
        self.assertEqual(report['profiles'],dict(approved=0,missing=2,ready=1))
        self.assertNotIn('Internal review notes',json.dumps(report))

    def test_missing_fields_and_private_urls(self):
        for edit in (dict(year='sometimes'),dict(year='2025-2023'),dict(role=' '),dict(evidence=''),
                     dict(publicUrl='https://localhost:1200'),dict(publicUrl='https://example.org/?key=value'),
                     dict(summary='Use the file ~/private/test')):
            row = self.edit(**edit)
            self.assertTrue(row['missing'])
            with self.assertRaises(ValueError):
                profiles.action(dict(op='review',slug=row['slug'],revision=row['revision'],approve=True))

    def test_backup_receipt_excludes_sessions_and_exports(self):
        with redirect_stdout(StringIO()):
            cli.main(['work','start','LAB'])
        destination = self.home / 'saved'
        self.run_cli('backup',str(destination))
        receipt = json.loads((self.state/'private/last-backup.json').read_bytes())
        self.assertGreater(receipt['files'],0)
        self.assertNotIn(str(destination), json.dumps(receipt))
        self.assertFalse((destination/'private/work-sessions.json').exists())
        self.assertEqual(self.run_cli('check','--mode','full','--offline','--json')['backup'],receipt)

    def test_portfolio_never_invents_details_or_makes_folder_apps(self):
        import local_tools_launcher as launcher
        with patch.object(launcher,'PORTFOLIO_COPY',{}), patch.object(launcher,'_user_catalog',catalog()):
            item = launcher._portfolio_project(slug='tool',name='Tool',note='',kind='Local app',order=1)
            for key in ('year','role','summary','description','impactMetrics','techStack','client'):
                self.assertFalse(item[key])
            entries = profiles.project_entries(d.read_state(),catalog()['apps'])
            self.assertEqual(len(entries),2)
            self.assertTrue(all(p['groupProfile'] and not p.get('includeProfile') for p in entries))
            self.assertEqual(len(catalog()['apps']),1)
