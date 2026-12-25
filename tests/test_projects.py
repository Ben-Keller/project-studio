import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import projects as ps
from app.cli import main
from app.migrate import migrate,identity
from app.registry import catalog,save_catalog

class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.folder=self.base/'Folder With Spaces'
        self.folder.mkdir()
        self.path=self.folder/'project-studio.json'
        self.value=dict(id='demo',name='Demo',url='http://localhost:8080',
                        processes=[dict(name='web',command=['echo','hello; world'],env={'TEST':'a b'})])
        self.write()
        env=patch.dict(os.environ,{'PROJECT_STUDIO_DATA_DIR':str(self.base/'app')})
        env.start()
        self.addCleanup(env.stop)
        c=catalog()
        c['watch_roots']=[str(self.base)]
        save_catalog(c)

    def write(self):
        self.path.write_text(json.dumps(self.value))

    def register(self):
        p=ps.plan(self.path)
        ps.commit(catalog(),p)
        return p['record']['approval']

    def test_deployment_is_independent_of_local_commands(self):
        self.register()
        before = catalog()
        action = dict(action='deployment', slug='demo', revision=ps.digest(before))
        for url in ['http://example.org', 'https://localhost/', 'https://127.0.0.1',
                    'https://user@example.org', 'https://example.org/?token=sample',
                    'file:///tmp/example', 'https://example.org/#secret']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                ps.change(dict(action, url=url))
        self.assertEqual(catalog(), before)
        url = 'https://example.org/demo/'
        revision = ps.change(dict(action, url=url))
        self.assertEqual(revision, ps.digest(catalog()))
        with self.assertRaises(ValueError):
            ps.change(dict(action, url=''))
        self.register()
        self.assertEqual(catalog()['apps'][0], dict(before['apps'][0], deployed_url=url))
        ps.change(dict(action, url='', revision=ps.digest(catalog())))
        self.assertEqual(catalog()['apps'], before['apps'])

    def test_deployed_and_stale_links_never_start_local_processes(self):
        import local_tools_launcher as launcher
        self.register()
        url = 'https://example.org/demo/'
        ps.set_deployment(catalog(), 'demo', url)
        handler = object.__new__(launcher.Handler)
        handler.path = '/apps/demo/open?version=deployed'
        handler.headers = {'X-Studio-Inline':'1'}
        with patch.object(launcher, '_user_catalog', catalog()), \
                patch.object(launcher, '_start_app') as start, \
                patch.object(launcher, '_json_response') as reply, \
                patch.object(launcher, '_record_item_event'), \
                patch.object(launcher, '_focus_existing_browser_tab', return_value={}) as focus:
            handler._dispatch_get()
            focus.assert_called_once_with(url)
            self.assertEqual(reply.call_args.args[1]['url'], url)
            launcher._user_catalog['apps'][0].pop('deployed_url')
            handler._dispatch_get()
            self.assertEqual(reply.call_args.kwargs['status'], 409)
            start.assert_not_called()

    def test_staging_does_not_launch_or_replace_deployed(self):
        import local_tools_launcher as launcher
        self.register()
        ps.set_deployment(catalog(), 'demo', 'https://example.org/')
        ps.change(dict(action='deployment', slug='demo', environment='staging',
                       url='https://stage.example.org/', revision=ps.digest(catalog())))
        self.register()
        handler = object.__new__(launcher.Handler)
        handler.path = '/apps/demo/open?version=staging'
        handler.headers = {'X-Studio-Inline':'1'}
        with patch.object(launcher, '_user_catalog', catalog()), \
                patch.object(launcher, '_start_app') as start, \
                patch.object(launcher, '_json_response') as reply, \
                patch.object(launcher, '_record_item_event'), \
                patch.object(launcher, '_focus_existing_browser_tab', return_value={}):
            options = launcher._app_version_options('demo')
            self.assertEqual([o['label'] for o in options], ['Local','Deployed','Staging'])
            handler._dispatch_get()
            self.assertEqual(reply.call_args.args[1]['url'], 'https://stage.example.org/')
            start.assert_not_called()

    def test_commands_and_relative_paths(self):
        item=ps.plan(self.path)['item']
        self.assertEqual(item['health_url'],item['url'])
        self.assertEqual(item['processes'][0]['repo'],str(self.folder))
        self.assertEqual(item['processes'][0]['command'],"export 'TEST=a b' && echo 'hello; world'")

    def test_edit_and_dependency_approval(self):
        self.register()
        self.value['description']='Updated'
        self.write()
        self.assertFalse(ps.report()['pending'])
        self.assertNotEqual(catalog()['apps'][0]['note'],'Updated')
        (self.folder/'package.json').write_text('{}')
        with self.assertRaises(ValueError):ps.verified('demo')
        self.assertEqual(ps.report()['pending'][0]['reason'],'Changed')
        self.register()
        self.value['processes'][0]['command']=['false']
        self.write()
        with self.assertRaises(ValueError):ps.verified('demo')

    def test_stale_confirmation(self):
        p=ps.plan(self.path)
        ps.stage(catalog(),p,explicit=True)
        self.value['setup']=[['false']]
        self.write()
        with self.assertRaises(ValueError):
            ps.change(dict(action='approve',slug='demo',path=str(self.path),approval=p['record']['approval'],revision=ps.digest(catalog())))
        self.assertFalse(catalog()['apps'])

    def test_no_implicit_registration_or_move(self):
        self.assertFalse(ps.report()['managed'])
        p=ps.plan(self.path)
        with self.assertRaises(ValueError):
            ps.change(dict(action='approve',slug='demo',revision=ps.digest(catalog()),path=str(self.path),approval=p['record']['approval']))
        self.register()
        self.folder.rename(self.base/'moved')
        self.assertEqual(ps.report()['missing'],['demo'])
        self.assertFalse(ps.report()['pending'])

    def test_hosted_and_static(self):
        self.value.update(kind='hosted',processes=[],category='Web')
        self.write()
        self.register()
        self.assertEqual(catalog()['links'][0]['category'],'Web')
        self.value.update(kind='static')
        self.write()
        self.register()
        self.assertFalse(catalog()['links'])
        self.assertTrue(catalog()['apps'][0]['processes'][0]['command'].startswith('@studio:spa'))

    def test_setup_only_runs_explicitly(self):
        self.value['setup']=[['touch','setup ran']]
        self.write()
        approval=self.register()
        self.assertFalse((self.folder/'setup ran').exists())
        ps.setup('demo',approval)
        self.assertTrue((self.folder/'setup ran').exists())

    def test_cli(self):
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            cmd=['projects','upsert',str(self.path)]
            main(cmd+['--dry-run'])
            self.assertFalse(catalog()['apps'])
            with self.assertRaises(SystemExit):main(cmd+['--trust-commands','--approval','invalid'])
            main(cmd+['--trust-commands','--approval',ps.plan(self.path)['record']['approval']])
            main(['projects','remove','demo','--dry-run'])
            self.assertTrue(catalog()['apps'])
            main(['projects','remove','demo'])
            self.assertFalse(catalog()['apps'])

    def test_migration_handles_shared_folders_and_preserves_ids(self):
        c=catalog()
        for i in range(3):
            c['apps'].append(dict(slug='example-'+str(i),name='Demo',url='http://localhost:8080',
                            processes=[dict(name='web',repo=str(self.folder),command='echo hello')]))
        save_catalog(c)
        with patch('app.migrate.audit',return_value=[]):
            self.assertEqual(len(migrate()['ready']),3)
            result=migrate(True)
            self.assertTrue(Path(result['backup']).exists())
            self.assertEqual(identity(c),identity(catalog()))
            self.assertFalse(migrate()['ready'])
            self.assertEqual(len(catalog()['sources']),3)

    def test_reject_invalid_names_and_secrets(self):
        self.value['processes'][0]['name']='../unsafe'
        self.write()
        with self.assertRaises(ValueError):ps.plan(self.path)
        self.value['processes'][0].update(name='ok',env={'API_KEY':'no'})
        self.write()
        with self.assertRaises(ValueError):ps.plan(self.path)

    def test_concurrent_edit_rejected(self):
        stale=catalog()
        self.register()
        with self.assertRaises(ValueError):
            save_catalog(stale)

    def test_review_http_handler(self):
        import local_tools_launcher as launcher
        import time
        from types import SimpleNamespace
        from app import auth
        def request(data,session):
            h=object.__new__(launcher.Handler)
            h.server=SimpleNamespace(server_port=12345)
            h.client_address=('127.0.0.1',1234)
            h.path='/api/projects/manage'
            h.command='POST'
            h.request_version='HTTP/1.1'
            h.requestline='POST '+h.path+' HTTP/1.1'
            raw=json.dumps(data).encode()
            h.rfile=io.BytesIO(raw)
            h.wfile=io.BytesIO()
            h.headers={'Host':'127.0.0.1:12345','Origin':'http://127.0.0.1:12345',
                       'Content-Length':str(len(raw)),'X-Studio-Session':session,'X-Studio-Action':'1'}
            with patch.object(h,'log_message'):
                h.do_POST()
            return int(h.wfile.getvalue().split()[1])
        proposal=ps.plan(self.path)
        ps.stage(catalog(),proposal,explicit=True)
        data=dict(action='approve',slug='demo',revision=ps.digest(catalog()),path=str(self.path),approval=proposal['record']['approval'])
        with patch.dict(auth.SESSIONS,{'owner':dict(host='127.0.0.1:12345',expires=time.time()+30)}):
            self.assertEqual(request(data,'wrong'),401)
            self.assertFalse(catalog()['apps'])
            self.assertEqual(request(data,'owner'),200)
            self.assertEqual(request(data,'owner'),400)
            self.assertEqual(ps.verified('demo')['path'],str(self.path))

    def test_upsert_registers_card_without_authorizing_commands(self):
        with patch('app.projects.subprocess.run') as run:
            ps.stage(catalog(),ps.plan(self.path),explicit=True)
            stamp=catalog()['added']['demo']
            self.assertEqual(catalog()['planned'][0]['slug'],'demo')
            self.assertFalse(catalog()['apps'])
            with self.assertRaises(ValueError):ps.verified('demo')
            p=ps.preview('demo')
            self.assertEqual(p['pending'][0]['reason'],'First launch')
            self.register()
            self.assertEqual(stamp,catalog()['added']['demo'])
            self.assertFalse(catalog()['planned'])
            self.assertTrue(ps.verified('demo'))
            run.assert_not_called()

    def test_removed_card_stays_removed(self):
        self.register()
        ps.remove(catalog(),'demo')
        self.assertNotIn('demo',catalog()['added'])
        self.assertFalse(ps.report()['managed'])

    def test_missing_modules_recovered_only_for_saved_npm_ci(self):
        self.value['setup']=[['npm','ci']]
        self.write()
        (self.folder/'package-lock.json').write_text('{}')
        token=self.register()
        with patch.object(ps,'setup') as setup:
            ps.prepare_launch('demo')
            setup.assert_called_once_with('demo',token)
            (self.folder/'node_modules').mkdir()
            ps.prepare_launch('demo')
            setup.assert_called_once()

    def test_restart_requires_owned_child(self):
        import local_tools_launcher as launcher
        from types import SimpleNamespace
        app=SimpleNamespace(slug='demo',processes=[SimpleNamespace(name='web')])
        with patch.object(launcher,'_children',{}), patch.object(launcher.os,'killpg') as kill, patch.object(launcher,'_launch_app') as launch:
            self.assertTrue(launcher._start_app(app,restart=True)['blocked'])
            kill.assert_not_called()
            launch.assert_not_called()
