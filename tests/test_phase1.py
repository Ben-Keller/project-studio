"""Offline directory and publication regressions."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from app import directory as d, projects
from release.check_source import check

class DirectoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.p=self.root/'Source'
        self.p.mkdir()
        self.run_git('init','-q','-b','main')
        for ctx in [patch.object(d,'ROOT',self.root),patch.object(d,'STATE',self.root/'state.json'),
                    patch.object(d,'INDEX',{}),patch.object(d,'catalog',return_value={'apps':[
                        dict(name='Demo',slug='demo',processes=[dict(repo=str(self.p))])]})]:
            ctx.start()
            self.addCleanup(ctx.stop)

    def run_git(self,*args):
        return subprocess.check_output(['git','-C',self.p,'-c','user.name=Test','-c','user.email=test@example.org',
            '-c','commit.gpgsign=false','-c','core.hooksPath=/dev/null',*args],text=True).strip()

    def test_directory_lists_only_registered_folders(self):
        other=self.root/'Other'
        other.mkdir()
        (other/'Brief.md').touch()
        with patch.object(d,'git',side_effect=AssertionError),patch.object(d,'tag',side_effect=AssertionError):
            self.assertEqual(len(d.handle(dict(action='list'))['rows']),1)
            self.assertFalse(d.STATE.exists())
            with self.assertRaises(ValueError):d.handle(dict(action='discover'))

    def test_copy_does_not_take_over(self):
        d.write_state(dict(paths={str(self.p):d.ident(self.p)}))
        original=self.p.rename(self.root/'Moved')
        shutil.copytree(original,self.p)
        row=d.scan()['rows'][0]
        self.assertTrue(row['missing'])
        self.assertFalse(row['proposal'])
        with self.assertRaises(ValueError):d.handle(dict(action='repair',id=row['id']))

    def test_register_folder_without_git_or_manifest(self):
        folder=self.root/'Drafts'
        folder.mkdir()
        d.register_folder('DOC',folder,None,'Research')
        self.assertEqual(d.context(here=folder)['project_code'],'DOC')
        original=d.STATE.read_bytes()
        for code,path in [('DOC',self.p),('OTHER',folder),('DEMO',folder),('../BAD',folder)]:
            with self.assertRaises(ValueError):d.register_folder(code,path,None,'')
        self.assertEqual(original,d.STATE.read_bytes())
        self.assertFalse(list(folder.iterdir()))

    def test_member_without_launcher_is_a_visible_folder(self):
        folder = self.root / 'Analysis'
        folder.mkdir()
        d.register_folder('REPORT', folder, None, 'Research')
        member = folder / 'Notes'
        member.mkdir()
        d.register_folder('REPORT', member, 'Draft notes', '', member=True)
        self.assertEqual(d.context(here=member)['working_path'], str(member))
        rows = [r for r in d.scan()['rows'] if r['code'] == 'REPORT']
        self.assertEqual(len(rows), 2)
        row = next(r for r in rows if r['name'] == 'Draft notes')
        self.assertEqual((row['project'], row['path']), ('Analysis', 'Analysis/Notes'))
        with patch.object(d.subprocess, 'run') as call:
            d.handle(dict(action='folder', id=row['id']))
            self.assertEqual(call.call_args.args[0][-1], str(member))
        with self.assertRaises(ValueError):
            d.register_folder('SECOND', member, None, '')
        member.rename(folder / 'Other')
        member.mkdir()
        with self.assertRaises(ValueError):
            d.handle(dict(action='folder', id=row['id']))
        self.assertEqual([r['name'] for r in d.scan()['rows'] if r.get('missing')], ['Draft notes'])
        with self.assertRaises(ValueError):
            d.context(here=member)

    def test_missing_folder_without_apps_is_visible(self):
        folder = self.root / 'Research'
        folder.mkdir()
        d.register_folder('RESEARCH', folder, None, '')
        folder.rmdir()
        missing = [r for r in d.scan()['rows'] if r.get('missing')]
        self.assertEqual([r['code'] for r in missing], ['RESEARCH'])
        with self.assertRaises(ValueError):
            d.handle(dict(action='project', id=missing[0]['id']))

    def test_plain_folder_private_mapping(self):
        folder=self.root/'Report'
        folder.mkdir()
        d.write_state(dict(projects={'R':dict(id=d.ident(folder),path='Report',organization='Demo',title='Report')}))
        row=next(r for r in d.scan()['rows'] if r.get('code')=='R')
        self.assertFalse(row['repo'])
        self.assertEqual(row['path'],'Report')

    def test_cached_divergence_and_redaction(self):
        self.run_git('commit','--allow-empty','-qm','base')
        self.run_git('remote','add','origin','https://hidden@example.invalid/owner/name')
        self.assertEqual(d.status(self.p)['remote'],'Other remote · no upstream')
        self.run_git('remote','set-url','origin','https://hidden@github.com/demo/test.git')
        self.run_git('commit','--allow-empty','-qm','remote')
        self.run_git('update-ref','refs/remotes/origin/main','HEAD')
        self.run_git('branch','--set-upstream-to=origin/main')
        self.run_git('checkout','-q','-b','topic','HEAD^')
        self.run_git('commit','--allow-empty','-qm','local')
        self.run_git('branch','--set-upstream-to=origin/main')
        result=d.status(self.p)
        self.assertIn('1 ahead, 1 behind (cached)',result['remote'])
        self.assertNotIn('hidden',str(result))
        self.run_git('update-ref','-d','refs/remotes/origin/main')
        self.assertIn('unavailable',d.status(self.p)['remote'])
        self.run_git('checkout','--detach','-q')
        self.assertIn('detached',d.status(self.p)['committed'])

    def test_unknown_untracked_and_staged(self):
        (self.p/'x').touch()
        r=d.status(self.p)
        self.assertEqual(r['working'],'1 untracked')
        self.assertEqual(r['remote'],'Local only')
        self.assertIn('No commits',r['committed'])
        self.run_git('add','x')
        (self.p/'x').write_text('new')
        self.assertEqual(d.status(self.p)['working'],'1 staged, 1 modified')
        with patch.object(d,'git',return_value=None):
            self.assertIsNone(d.status(self.p)['changes'])

    def test_registered_launcher_only_and_slow_retry(self):
        launcher=self.p/'project-studio.json'
        launcher.write_text('{}')
        self.assertEqual(d.status(self.p)['changes'],1)
        with patch.object(d,'git',wraps=d.git) as commands:
            row=d.status(self.p,{str(launcher)},True)
            self.assertEqual((row['changes'],row['launchers']),(0,1))
            self.assertEqual(next(q.kwargs['timeout'] for q in commands.call_args_list if q.args[1]=='status'),20)
        self.run_git('add',launcher.name)
        self.assertEqual(d.status(self.p,{str(launcher)})['changes'],1)

    def test_stage_for_registered_repo_without_launcher(self):
        with patch.object(d,'catalog',return_value={'apps':[]}):
            d.register_folder('X',self.p,'One','Team')
            self.assertTrue(d.handle({'action':'list'})['rows'][0]['repo'])
            change=dict(action='lifecycle',id='X',previous='',value='Paused')
            d.handle(change)
            self.assertEqual(d.scan()['rows'][0]['lifecycle'],'Paused')
            with self.assertRaises(ValueError):d.handle(change)
            with self.assertRaises(ValueError):d.handle(dict(change,value='invalid'))
            d.handle(dict(change,value='',previous='Paused'))
            self.assertNotIn('lifecycle',d.read_state()['projects']['X'])

    def test_gap_index_is_fixed_and_local(self):
        index=d.STATE.parent/'private'/'Project-Gaps.md'
        index.parent.mkdir(exist_ok=True)
        index.write_text('Open items')
        with patch.object(d.subprocess,'run') as call:
            d.handle(dict(action='gaps',id='anything'))
            self.assertEqual(call.call_args.args[0][-1],str(index))
            index.unlink()
            index.symlink_to(self.p)
            with self.assertRaises(ValueError):d.handle(dict(action='gaps'))

    def test_export_gate(self):
        dest=self.root/'public'
        source=Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable,'-B',source/'release/export_source.py','--output',dest],check=True,capture_output=True)
        self.assertFalse(check(dest))
        self.assertFalse((dest/'.git').exists())
        self.assertTrue((dest/'desktop/macos/main.swift').exists())
        from app.server.rendering import SCRIPTS, STYLESHEETS
        for asset in (*STYLESHEETS, *SCRIPTS):
            with self.subTest(asset=asset):
                self.assertTrue((dest / 'assets' / asset).is_file())
        # Isolate imports so the checkout cannot supply a missing export.
        subprocess.run(
            [sys.executable, '-I', '-B', '-c',
             "import sys; sys.path.insert(0, '.'); import app.checks, local_tools_launcher, studio_cli"],
            cwd=dest, check=True,
            env={**os.environ, 'PROJECT_STUDIO_DATA_DIR': str(self.root/'export-state')},
        )
        extra=['app/private/artifacts/X.md','integrations/.git/config','assets/extra.js']
        for name in extra:
            (dest/name).parent.mkdir(parents=True,exist_ok=True)
            (dest/name).write_text('local only')
        clean=self.root/'clean'
        subprocess.run([sys.executable,'-B',dest/'release/export_source.py','--output',clean],check=True,capture_output=True)
        for name in extra:
            self.assertFalse((clean/name).exists())
            (dest/name).unlink()
        for name,content in [('note.js','/Users'+'/sample/private'),('secret.txt','ghp_'+'a'*40),
                             ('catalog.json','{}'),('example.log','hidden'),('image.jpg','hidden')]:
            (dest/name).write_text(content)
        self.assertEqual(len(check(dest)),5)

    def test_context_is_private_app_aware_and_read_only(self):
        member=self.p/'Web'
        member.mkdir()
        copy=self.root/'Recovery'
        copy.mkdir()
        d.write_state(dict(projects={'X':dict(path='Source',id=d.ident(self.p),members=['Source/Web'],copies={'Recovery':'recovery'})}))
        note=self.root/'private/handoffs/X.md'
        note.parent.mkdir(parents=True)
        note.write_text('Proofread next.')
        apps=[dict(slug='web',processes=[dict(repo=str(member))]),dict(slug='other',processes=[dict(repo=str(self.p))])]
        original=d.STATE.read_bytes()
        with patch.object(d,'catalog',return_value={'apps':apps}),patch.object(d,'git',side_effect=AssertionError),patch.object(d,'write_state',side_effect=AssertionError):
            result=d.context(here=copy)
            self.assertEqual(set(result),{'working_path','role','project_code','app_ids','project_folder','deliverables_folder','handoff'})
            self.assertEqual(result['role'],'recovery')
            self.assertEqual(result['working_path'],str(self.p))
            self.assertEqual(result['app_ids'],['other','web'])
            self.assertEqual(result['handoff'],note.read_text())
            self.assertEqual(d.context('WEB',copy)['working_path'],str(member))
            self.assertEqual(d.context('web',copy)['working_path'],str(member))
            self.assertEqual(d.context(here=member)['project_code'],'X')
            self.assertEqual(d.STATE.read_bytes(),original)
            self.assertFalse(Path(result['deliverables_folder']).exists())

    def test_register_is_opened_without_content_access(self):
        book=self.root/'Work Register.xlsx'
        book.write_bytes(b'opaque')
        with patch.object(d,'REGISTER',book),patch.object(Path,'read_bytes',side_effect=AssertionError),patch.object(Path,'read_text',side_effect=AssertionError),patch.object(d.subprocess,'run') as run:
            d.handle(dict(action='register'))
            self.assertEqual(run.call_args.args[0],['/usr/bin/open','-a','Microsoft Excel',str(book)])

    def test_deliverables_outside_git_and_symlinks_blocked(self):
        with patch.object(d,'ADMIN',self.root/'Private'),patch.object(d.subprocess,'run') as run:
            d.handle(dict(action='deliverables',id='demo'))
            dest=Path(run.call_args.args[0][-1])
            self.assertTrue(dest.is_dir())
            self.assertNotIn(self.p,dest.parents)
            dest.rmdir()
            dest.symlink_to(self.p)
            with self.assertRaises(ValueError):d.handle(dict(action='deliverables',id='demo'))

    def test_stale_catalog_is_preserved(self):
        from app.registry import catalog,save_catalog
        import os
        with patch.dict(os.environ,PROJECT_STUDIO_DATA_DIR=str(self.root/'private')):
            first,second=catalog(),catalog()
            save_catalog(first)
            second['metadata']['new']=1
            with self.assertRaises(ValueError):save_catalog(second)
            self.assertNotIn('new',catalog()['metadata'])

    def test_register_only_mode(self):
        from app.cli import main
        with self.assertRaises((ValueError,KeyError)):
            d.handle(dict(action='artifacts',id='demo'))
        self.assertFalse((self.root/'private/artifacts').exists())
        with patch('sys.stderr'),self.assertRaises(SystemExit) as e:
            main(['time','log','--automatic'])
        self.assertEqual(e.exception.code,2)
        self.assertFalse((self.root/'private/deliverables.json').exists())

    def test_output_roundtrip_and_uncertain_nested_copy(self):
        with patch.object(d,'ADMIN',self.root/'Admin'):
            dest=Path(d.context('demo')['deliverables_folder'])
            self.assertEqual(d.context(here=dest/'v1')['role'],'deliverables')
            self.assertFalse(dest.exists())
            other=self.p/'Recovery'
            other.mkdir()
            self.assertEqual(d.context(here=other)['role'],'unverified')
            self.assertEqual(d.context(here=self.p)['role'],'working')

    def test_link_and_detach_preserve_catalog(self):
        notes=self.root/'Notes'
        notes.mkdir()
        d.register_folder('DELTA',notes,None,'Example')
        apps=d.catalog()['apps']
        second=notes/'Site'
        second.mkdir()
        apps.append(dict(name='Site',slug='site',processes=[dict(repo=str(second))]))
        original=json.dumps(apps)
        for slug in ('demo','site'):
            preview=d.associate(slug,'DELTA')
            self.assertNotIn(slug,d.context('DELTA')['app_ids'])
            d.associate(slug,'DELTA',preview['revision'])
        self.assertEqual(d.context('DELTA')['app_ids'],['demo','site'])
        self.assertEqual(d.context('demo')['working_path'],str(self.p))
        self.assertEqual(d.context(here=second)['project_code'],'DELTA')
        self.assertEqual(d.context(here=notes/'Deliverables')['role'],'deliverables')
        with self.assertRaises(ValueError):d.associate('site','',preview['revision'])
        d.associate('site','',d.associate('site','')['revision'])
        self.assertEqual(d.context('DELTA')['app_ids'],['demo'])
        self.assertEqual(json.dumps(apps),original)

    def test_restored_folder_requires_fresh_review(self):
        folder=self.root/'Report'
        folder.mkdir()
        d.register_folder('R',folder,None,'')
        folder.rename(self.root/'Old')
        folder.mkdir()
        with self.assertRaises(ValueError):d.context('R')
        preview=d.rebind('R',folder)
        folder.rename(self.root/'Other')
        folder.mkdir()
        with self.assertRaises(ValueError):d.rebind('R',folder,preview['revision'])
        d.rebind('R',folder,d.rebind('R',folder)['revision'])
        self.assertEqual(d.context('R')['working_path'],str(folder))

    def test_tor_schedule_requires_review(self):
        from app import deliverables as schedule
        data=schedule.proposals(['Deliverable 1: Report (version one)\t28 December 2026\t20%',
                                 'Output 2: Technical review due in 30 days'])
        self.assertEqual([(x['id'],x['title'],x['due'],x['status']) for x in data],
                         [('D01','Report','2026-12-28','Verify'),('D02','Technical review','','Verify')])
        self.assertNotIn('20%',str(data))
        with self.assertRaises(ValueError):
            schedule.contract(dict(id='A',name='Demo',project='D',start='',end='',items=[data[0],data[0]]))

    def test_private_time_review_and_export(self):
        import io,zipfile
        from app import deliverables as schedule,timesheets
        from app.workspace import atomic_json
        record=dict(id='A',project='DEMO',name='Test',start='',end='',items=[])
        with patch.object(schedule,'state_root',return_value=self.root):
            atomic_json(self.root/'private/deliverables.json',dict(schema=1,contracts=[record],time=[]))
            current=schedule.handle(dict(action='read'))
            item=dict(date='2026-12-14',contract='A',quantity='',unit='day',status='Draft',work='Research',source='Claude')
            change=dict(action='time',revision=current['revision'],entry=item)
            first=schedule.handle(change)
            self.assertTrue(schedule.handle(change)['conflict'])
            change['revision']=first['revision']
            self.assertTrue(schedule.handle(change)['duplicate'])
            with self.assertRaises(ValueError):timesheets.excel(first['time'],dict(A=record))
            change['entry']=dict(first['time'][0],quantity='0.5',status='Confirmed')
            result=schedule.handle(change)
            self.assertFalse(timesheets.month_rows(result['time'],'2026-11','A'))
            with zipfile.ZipFile(io.BytesIO(timesheets.excel(result['time']+[dict(item,work='Skip me')],dict(A=record)))) as z:
                body=z.read('xl/worksheets/sheet1.xml')
                self.assertIn(b'Research',body)
                self.assertNotIn(b'Skip me',body)
