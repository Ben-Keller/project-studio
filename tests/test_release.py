import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from app.registry import catalog, save_catalog, validate
from app.paths import state_root, inventory_root
from app.cli import main

class ReleaseContracts(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'PROJECT_STUDIO_DATA_DIR': self.directory.name})
        self.env.start()
    def tearDown(self):
        self.env.stop(); self.directory.cleanup()
    def project(self):
        return {'slug':'demo','name':'Demo','url':'http://127.0.0.1:5173/','processes':[{'name':'web','repo':'/tmp/demo','command':'npm run dev','ports':[5173]}]}
    def test_empty_workspace_has_no_personal_projects(self):
        self.assertEqual(catalog()['apps'], [])
        self.assertEqual(inventory_root(), state_root()/'credentials/inventory')

    def test_server_signature_tracks_python_changes_across_relaunches(self):
        import local_tools_launcher as launcher
        root = Path(self.directory.name)
        module = root / 'app' / 'deployments.py'
        module.parent.mkdir()
        module.write_text('value = 1')
        with patch.object(launcher, 'PROJECT_STUDIO_ROOT', root), patch.object(launcher, 'UI_STATE_DIR', root):
            launcher._write_server_meta('http://localhost')
            meta = launcher._read_server_meta()
            self.assertFalse(launcher._server_is_stale(meta))
            self.assertTrue(launcher._server_is_stale({'code_mtime': 1}))
            stamp = module.stat().st_mtime_ns
            module.write_text('value = 2')
            os.utime(module, ns=(stamp, stamp))
            self.assertTrue(launcher._server_is_stale(meta))
            module.write_text('value = 1')
            (module.parent / 'notes.md').touch()
            self.assertFalse(launcher._server_is_stale(meta))
            added = module.parent / 'nested' / 'new.py'
            added.parent.mkdir()
            added.touch()
            self.assertTrue(launcher._server_is_stale(meta))
            added.unlink()
            module.unlink()
            self.assertTrue(launcher._server_is_stale(meta))

    def test_categories_are_optional_validated_and_persisted(self):
        from app.registry import assign_categories
        value = catalog(); value['apps'].append(self.project())
        original = value['apps'][0]['processes']
        save_catalog(assign_categories(value, {'demo': ' Research '}))
        self.assertEqual(catalog()['apps'][0]['category'], 'Research')
        self.assertEqual(catalog()['apps'][0]['processes'], original)
        with self.assertRaises(ValueError): assign_categories(value, {'missing': 'Work'})
        with self.assertRaises(ValueError): assign_categories(value, {'demo': 'x' * 61})
        save_catalog(assign_categories(value, {'demo': ''}))
        self.assertEqual(catalog()['apps'][0]['category'], '')

    def test_category_tabs_follow_catalog_not_personal_defaults(self):
        import local_tools_launcher as launcher
        value = catalog(); item = self.project(); item['category'] = 'Research & Design'
        value['apps'].append(item)
        with patch.object(launcher, '_user_catalog', value):
            self.assertEqual(launcher._card_group('demo')['label'], 'Research & Design')
            self.assertEqual(launcher._card_group('unknown')['label'], 'Uncategorized')
    def test_tag_sliders_preserve_secondary_labels_and_escape_custom_names(self):
        import local_tools_launcher as launcher
        value=catalog()
        value['apps']=[{**self.project(),'category':'UNDP SGP'},
                       {**self.project(),'slug':'extra','category':'Research & <Design>'}]
        value['metadata'].update(CARD_TAGS={'demo':['sgp','chaski']},
                                 TAG_FILTERS=[dict(id='sgp',label='SGP'),dict(id='chaski',label='Chaski')])
        with patch.object(launcher,'_user_catalog',value):
            self.assertEqual(launcher._filter_tags('demo'),['Chaski','UNDP SGP'])
            sliders=launcher._tag_sliders(value['apps'])
            self.assertIn('id="tagGroups"',sliders)
            self.assertNotIn('<details',sliders)
            self.assertEqual(sliders.count('segmented--tags'),3)
            self.assertNotIn('>Own work</button>',sliders)
            for label in ('UN','Clients','Other','SGP','Chaski','Research &amp; &lt;Design&gt;'):
                self.assertEqual(sliders.count(f'>{label}</button>'),1)
            self.assertNotIn('<Design>',sliders)
            self.assertNotIn('>More</button>', sliders)

    def test_related_tags_share_a_parent_without_losing_specific_filters(self):
        import local_tools_launcher as launcher
        tags = ['UNDP', 'UNDP SEH', 'UNDP SGP', 'UNFCCC', 'Chaski', 'NP4SE',
                'Independent', 'MatchGrant', 'Research', 'Documentary', 'Personal', 'Other']
        cards = [dict(slug=str(i), category=tag) for i, tag in enumerate(tags)]
        with patch.object(launcher, '_user_catalog', dict(catalog(), apps=cards)):
            sliders = launcher._tag_sliders(cards)
        main, children = sliders.split('</div>', 1)
        self.assertEqual(re.findall(r'>([^<>]+)</button>', main),
                         ['All', 'UN', 'Clients', 'Documentary', 'Personal', 'Other'])
        self.assertEqual(children.count('segmented--tags'), 3)
        self.assertNotIn('>Other</button>', children)
        self.assertEqual([launcher._tag_folder(tag) for tag in tags],
                         ['UN']*4 + ['Clients']*2 + ['Other']*3 + tags[-3:])
        self.assertEqual(children.count('>All</button>'), 3)
        self.assertEqual(children.count('>Independent</button>'), 1)
        other = dict(launcher._tag_choices('Other', tags[6:9] + ['Other']))
        self.assertEqual(other['Independent'], ['Independent', 'MatchGrant', 'Research'])
        self.assertEqual(other['Research'], ['Research'])
        self.assertEqual(other['MatchGrant'], ['MatchGrant'])
        self.assertEqual(other['General'], ['Other'])
        choices = dict(launcher._tag_choices('UN', tags[:4]))
        self.assertEqual(choices['UNDP'], tags[:3])
        self.assertEqual(choices['UNDP General'], ['UNDP'])
        self.assertEqual(choices['SEH'], ['UNDP SEH'])
        self.assertEqual(choices['UNFCCC'], ['UNFCCC'])
        self.assertEqual([item['category'] for item in cards], tags)

    def test_only_present_groups_appear_and_existing_aliases_collapse(self):
        import local_tools_launcher as launcher
        cards = [dict(slug='demo', category='SGP'), dict(slug='extra', category='More')]
        with patch.object(launcher, '_user_catalog', dict(catalog(), apps=cards)), \
                patch.object(launcher, '_card_tag_labels', return_value=[]):
            self.assertEqual(launcher._filter_tags('demo'), ['UNDP SGP'])
            self.assertEqual(launcher._filter_tags('extra'), ['Other'])
            sliders = launcher._tag_sliders(cards)
            self.assertNotIn('>More</button>', sliders)
            self.assertNotIn('>Clients</button>', sliders)
            self.assertEqual(sliders.count('segmented--tags'), 1)
            cards.append(dict(slug='partner', category='GEF'))
            self.assertIn('>UN &amp; GEF</button>', launcher._tag_sliders(cards))

    def test_layout_and_studio_visibility_are_correct_on_first_render(self):
        import local_tools_launcher as launcher
        from app.workspace import save_preferences
        save_preferences(state_root(), {'projectStudioMode':'portfolio', 'studioCardLayout':'classic'})
        with patch.object(launcher, '_user_catalog', catalog()):
            portfolio = launcher._index_html('/')
            studio = launcher._index_html('/?mode=studio')
        self.assertRegex(portfolio, r'<section [^>]*id="studioMode"[^>]* hidden>')
        self.assertNotRegex(studio, r'<section [^>]*id="studioMode"[^>]* hidden>')
        self.assertIn('data-layout-mode="classic"', studio)
        self.assertRegex(studio, r'<input [^>]*id="cardZoom"[^>]*value="0"')
        self.assertIn('id="zoomAuto" aria-pressed="false"', studio)
        for saved, expected in [('visual','auto'), ('auto','auto'), ('0','0'), ('4','4'),
                                ('3.45','3.45'), ('6','6'), ('99','auto'), ('-1','auto')]:
            with self.subTest(saved=saved), patch.object(launcher, '_user_catalog', catalog()):
                save_preferences(state_root(), {'studioCardLayout':saved})
                page = launcher._index_html('/')
                mode = 'classic' if expected == '0' else 'visual'
                self.assertIn(f'data-layout-mode="{mode}" data-zoom="{expected}"', page)
                if expected != 'auto':
                    self.assertRegex(page, rf'<input [^>]*id="cardZoom"[^>]*value="{re.escape(expected)}"')

    def test_card_details_omit_private_paths_and_single_photo_repeats(self):
        import local_tools_launcher as launcher
        self.assertEqual(launcher._card_address('https://example.org/private?token=sample'), 'example.org')
        self.assertEqual(launcher._card_address('http://127.0.0.1:4187/demo'), 'localhost:4187')
        self.assertEqual(launcher._card_address('http://127.0.0.1:1/'), '')
        self.assertEqual(launcher._card_address('http://localhost:invalid/'), '')
        self.assertEqual(launcher._card_address('file:///tmp/example-workspace'), '')
        for photos in [[], ['one.jpg'], ['one.jpg', 'two.jpg']]:
            with patch.object(launcher, '_card_photo_assets', return_value=photos):
                markup = launcher._card_photos_html('demo', 'Demo')
                self.assertEqual(markup.count('class="tool-card__shot"'), 2 if len(photos) == 2 else 0)
                self.assertNotIn('Preview pending', markup)

    def test_private_visuals_are_limited_to_registered_cards(self):
        import local_tools_launcher as launcher
        root=state_root()/'Project Media'
        folder=root/'demo'
        folder.mkdir(parents=True)
        card=folder/'card.jpg'
        card.write_bytes(b'preview')
        (folder/'media.json').write_text('{}')
        (folder/'cover.jpg').symlink_to(card)
        (root/'other').mkdir()
        (root/'other/card.jpg').write_bytes(b'other')
        value=catalog()
        value['apps']=[self.project()]
        with patch.object(launcher,'_user_catalog',value):
            self.assertEqual(launcher._media_file('demo','card.jpg'),card)
            for slug,name in [('other','card.jpg'),('demo','cover.jpg'),('demo','media.json'),('../demo','card.jpg')]:
                self.assertIsNone(launcher._media_file(slug,name))
            self.assertEqual(launcher._media_stamp(),'0')
            (root/'index.html').touch()
            with patch.object(launcher, '_media_root', side_effect=AssertionError('background gallery read')):
                self.assertEqual(launcher._media_stamp(), '0')
                (state_root()/'private').mkdir(exist_ok=True)
                (state_root()/'private/media-revision.json').touch()
                self.assertNotEqual(launcher._media_stamp(), '0')

    def test_studio_html_never_reads_the_gallery_or_hidden_portfolio_manifests(self):
        import local_tools_launcher as launcher
        value = catalog()
        value['apps'] = [self.project()]
        save_catalog(value)
        with (patch.object(launcher, '_user_catalog', value),
              patch.object(launcher, '_runtime_state', return_value={}),
              patch.object(launcher, '_media_root', side_effect=AssertionError('gallery')),
              patch.object(launcher, 'portfolio_copy', side_effect=AssertionError('copy')),
              patch('app.checks._media_index', side_effect=AssertionError('manifests'))):
            self.assertIn('data-slug="demo"', launcher._index_html('/?mode=studio'))

    def test_gallery_exposes_only_registered_presentation_fields(self):
        import local_tools_launcher as launcher
        value = catalog()
        value['apps'] = [self.project()]
        root = state_root() / 'Project Media'
        (root / 'demo').mkdir(parents=True)
        (root / 'portfolio.json').write_text(json.dumps({
            'demo': {'headline':'Gallery', 'description':'Preview', 'path':'private'},
            'other': {'description':'Unregistered'}}))
        value['metadata']['PORTFOLIO_COPY'] = {'demo': {'headline':'Catalog'}}
        with patch.object(launcher, '_user_catalog', value):
            self.assertEqual(launcher._gallery_details(), {
                'demo': {'curated':True, 'headline':'Catalog', 'description':'Preview'}})

    def test_visual_and_portfolio_views_use_private_previews_without_documents(self):
        from release.gallery_cache import publish_previews
        import local_tools_launcher as launcher
        state = state_root()
        source = state / 'Documents' / 'Project Media'
        folder = source / 'demo'
        folder.mkdir(parents=True)
        (folder / 'card.jpg').write_bytes(b'card')
        (folder / 'cover.jpg').write_bytes(b'cover')
        (folder / 'media.json').write_text(json.dumps({'id':'demo', 'project':'PS', 'sources':['private']}))
        (folder / 'original.jpg').write_bytes(b'private')
        (source / 'portfolio.json').write_text(json.dumps({'demo':{'headline':'Demo headline'}}))
        value = catalog()
        value['apps'] = [self.project()]
        with (patch.object(launcher, '_user_catalog', value),
              patch('app.workspace.mac_root', return_value=state),
              patch('app.workspace.project_media_root', side_effect=AssertionError('Documents')),
              patch('app.checks.project_media_root', side_effect=AssertionError('Documents')),
              patch.object(launcher.project_directory, 'read_state', return_value={'projects':{'PS':{'path':'demo'}}})):
            self.assertFalse(launcher._gallery_details()['demo']['curated'])
            self.assertIsNone(launcher._media_file('demo', 'card.jpg'))
            self.assertEqual(launcher._project_covers(), {})
            publish_previews(source, state)
            source.rename(state / 'offline')
            self.assertEqual(launcher._gallery_details()['demo'], {'curated':True, 'headline':'Demo headline'})
            self.assertEqual(launcher._project_covers(), {'project:PS':'demo'})
            for name in ('card', 'cover'):
                self.assertEqual(launcher._media_file('demo', name+'.jpg').read_bytes(), name.encode())
            cached = launcher._media_root() / 'demo'
            self.assertFalse((cached / 'original.jpg').exists())
            self.assertNotIn('sources', json.loads((cached / 'media.json').read_text()))
            (state / 'offline' / 'demo' / 'card.jpg').unlink()
            (state / 'offline' / 'demo' / 'card.jpg').symlink_to(state / 'offline' / 'demo' / 'original.jpg')
            publish_previews(state / 'offline', state)
            self.assertIsNone(launcher._media_file('demo', 'card.jpg'))

    def test_visible_cards_do_not_send_requests_to_other_servers(self):
        import local_tools_launcher as launcher
        value = catalog()
        value['apps'] = [self.project()]
        save_catalog(value)
        app, = launcher.default_apps()
        with patch.object(launcher, '_probe_url', side_effect=AssertionError('HTTP request')), \
             patch.object(launcher, '_port_listening', side_effect=AssertionError('connection')), \
             patch.object(launcher, '_repo_access_error', side_effect=AssertionError('project read')), \
             patch.object(launcher, '_runtime_state', return_value={}), \
             patch.object(launcher, '_pid_file_running') as pid, patch.object(launcher, '_pids_for_port') as ports:
            for running, listeners in ((False, []), (True, []), (False, [42])):
                pid.return_value = running
                ports.return_value = listeners
                status = launcher._app_activity(app)
                self.assertEqual(status['running'], running)
                self.assertEqual(status['listening'], bool(listeners))
                self.assertFalse(status['ready'])
            with patch.object(launcher, '_runtime_url_from_state', return_value=app.url):
                self.assertEqual(launcher._effective_app_url(app), app.url)

    def test_server_startup_skips_project_inspection_before_binding(self):
        import local_tools_launcher as launcher
        value = catalog()
        value['apps'] = [self.project()]
        save_catalog(value)
        with (patch.object(launcher, '_user_catalog', value),
              patch.object(launcher, 'UI_STATE_DIR', state_root()),
              patch.object(launcher, '_process_setup_health', side_effect=AssertionError('folder probe')),
              patch.object(launcher, '_card_asset_summary', side_effect=AssertionError('media probe')),
              patch.object(launcher, '_static_ui_asset_validation', return_value={'errors': [], 'warnings': []}) as ui,
              patch.object(launcher, '_runtime_state', return_value={}),
              patch.object(launcher, '_port_ready', return_value=False),
              patch.object(launcher, 'ThreadingHTTPServer') as server,
              patch.object(launcher.studio_auth, 'initialize'),
              patch('sys.stdout'),
              patch('sys.argv', ['studio', '--no-open'])):
            launcher.main()
            server.return_value.serve_forever.assert_called_once()
            self.assertIn('data-slug="demo"', launcher._index_html('/'))
            ui.assert_called_once()
            ui.return_value = {'errors': ['missing UI'], 'warnings': []}
            with patch('sys.stderr'):
                self.assertEqual(launcher.main(), 1)
            with patch('sys.argv', ['studio', '--check']):
                with self.assertRaisesRegex(AssertionError, 'folder probe'):
                    launcher.main()

    def test_startup_status_never_opens_project_folders(self):
        import local_tools_launcher as launcher
        value = catalog()
        value['apps'] = [self.project()]
        save_catalog(value)
        app, = launcher.default_apps()
        with patch.object(launcher, '_repo_access_error', side_effect=AssertionError('project read')), \
             patch.object(launcher, '_card_asset_summary', side_effect=AssertionError('media read')), \
             patch.object(launcher, '_runtime_state', return_value={}), \
             patch.object(launcher, '_effective_app_url', return_value=app.url), \
             patch.object(launcher, '_pid_file_running', return_value=False), \
             patch.object(launcher, '_process_port_pids', return_value=[]), \
             patch.object(launcher, '_port_listening', return_value=False), \
             patch.object(launcher, '_probe_url') as healthy:
            for ready in (False, True):
                healthy.return_value = ready, ""
                self.assertEqual(launcher._app_status(app)['ready'], ready)

    def test_launch_checks_folder_once_and_waits_for_listener_before_requesting_page(self):
        import local_tools_launcher as launcher
        value = catalog()
        item = self.project()
        item['processes'][0]['repo'] = self.directory.name
        value['apps'] = [item]
        save_catalog(value)
        app, = launcher.default_apps()
        with (patch.object(launcher, 'STATE_ROOT', Path(self.directory.name)),
              patch.object(launcher, '_children', {}),
              patch.object(launcher, '_STATUS_CACHE', {}),
              patch.object(launcher, '_record_item_event'),
              patch.object(launcher, '_runtime_state', return_value={}),
              patch.object(launcher, '_effective_app_url', return_value=app.url),
              patch.object(launcher, '_pids_for_port', return_value=[]),
              patch.object(launcher, '_pid_file_running', side_effect=[False, False, True]),
              patch.object(launcher, '_repo_access_error', return_value=None) as access,
              patch.object(launcher.subprocess, 'Popen') as start,
              patch.object(launcher.time, 'sleep'),
              patch.object(launcher, '_port_listening', side_effect=[False, True, True]),
              patch.object(launcher, '_probe_url', side_effect=[(False, ''), (True, '')]) as probe):
            start.return_value.pid = 123
            self.assertTrue(launcher._launch_app(app)['ready'])
            access.assert_called_once_with(app.processes[0].repo)
            start.assert_called_once()
            self.assertEqual(probe.call_count, 2)  # Existing server, then first ready page.

    def test_permission_response_stops_launch_without_retrying_or_starting_another_server(self):
        import io
        import urllib.error
        import local_tools_launcher as launcher
        value = catalog()
        value['apps'] = [self.project()]
        save_catalog(value)
        app, = launcher.default_apps()
        denied = urllib.error.HTTPError(app.url, 500, 'error', {}, io.BytesIO(b'EPERM: operation not permitted'))
        with (patch.object(launcher, '_effective_app_url', return_value=app.url),
              patch.object(launcher, '_runtime_state', return_value={}),
              patch.object(launcher.urllib.request, 'urlopen', side_effect=denied) as request,
              patch.object(launcher, '_start_process') as start):
            result = launcher._launch_app(app)
            self.assertTrue(result['blocked'])
            self.assertIn('Files & Folders', result['diagnostic'])
            request.assert_called_once()
            start.assert_not_called()

    def test_explicit_access_probe_handles_denial_without_reading_project_files(self):
        import local_tools_launcher as launcher
        root = Path(self.directory.name)
        (root / 'README.md').touch()
        with patch.object(Path, 'open', side_effect=AssertionError('unexpected file read')):
            self.assertIsNone(launcher._repo_access_error(root))
            self.assertIn('Missing repo', launcher._repo_access_error(root/'absent'))
            with patch.object(os, 'scandir', side_effect=PermissionError):
                message = launcher._repo_access_error(root)
                self.assertIn('Files & Folders', message)
                self.assertNotIn('Full Disk Access', message)

    def test_catalog_round_trip_private_permissions(self):
        value=catalog();value['apps'].append(self.project());save_catalog(value)
        self.assertEqual(catalog(),value)
        self.assertEqual((state_root()/'private/catalog.json').stat().st_mode & 0o777, 0o600)
    def test_invalid_and_duplicate_projects_rejected(self):
        value=catalog();value['apps']=[self.project(), self.project()]
        with self.assertRaises(ValueError):validate(value)
        value['apps']=[{**self.project(),'url':'https://user:password@example.com/'}]
        with self.assertRaises(ValueError):validate(value)
    def test_registration_requires_explicit_command_trust(self):
        manifest=Path(self.directory.name)/'project.json';manifest.write_text(json.dumps(self.project()))
        with self.assertRaises(SystemExit):main(['projects','add',str(manifest)])
        self.assertEqual(catalog()['apps'], [])
        self.assertEqual(main(['projects','add',str(manifest),'--trust-commands']),0)
        self.assertEqual(len(catalog()['apps']),1)
    def test_corrupt_catalog_never_silently_resets(self):
        path=state_root()/'private/catalog.json';path.parent.mkdir();path.write_text('{invalid')
        with self.assertRaises(json.JSONDecodeError):catalog()
        self.assertEqual(path.read_text(),'{invalid')

class LauncherWithoutRecorder(unittest.TestCase):
    def test_launch_page_only_waits_for_target_app(self):
        import local_tools_launcher as launcher
        from install_related_desktop_apps import AppLauncher
        app = AppLauncher(name='Example', slug='example', url='http://127.0.0.1:5199/', note='', processes=())
        page = launcher._app_loading_html(app, {'ready': True})
        self.assertIn('location.replace(app.url)', page)
        self.assertNotIn('recording-studio', page)
        self.assertNotIn('3015', page)
        self.assertNotIn('capture', page)

    def test_stop_all_only_stops_registered_apps(self):
        import local_tools_launcher as launcher
        apps = [object(), object()]
        with patch.object(launcher, '_catalog', return_value=apps), patch.object(launcher, '_stop_app', return_value={}) as stop:
            self.assertEqual(len(launcher._stop_all_local_apps()['stopped']), 2)
            self.assertEqual([call.args[0] for call in stop.call_args_list], apps)

    def test_release_does_not_include_recorder(self):
        root = Path(__file__).resolve().parents[1]
        from app.server.rendering import SCRIPTS, STYLESHEETS
        assets = [f'assets/{name}' for name in (*STYLESHEETS, *SCRIPTS)]
        for relative in ('release/export_source.py', 'release/build_macos.py', '.github/workflows/check.yml', *assets):
            text = (root / relative).read_text()
            self.assertNotIn('recording-studio', text, relative)
            self.assertNotIn('detailCapture', text, relative)


class UpdateCleanup(unittest.TestCase):
    def test_build_keeps_only_outputs_and_leaves_other_runs_alone(self):
        from release import build_macos as builder
        import sys

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            output = root / 'release/build'
            output.mkdir(parents=True)
            other = output / 'previous-build-other'
            other.mkdir()
            (output / 'source.bundle').write_bytes(b'receipt')
            archive = f'Project-Studio-{builder.VERSION}-macOS-arm64-preview.dmg'

            def preview(scratch, make_dmg):
                for name in ('work', 'frozen', 'resources', 'sparkle', 'dmg',
                             'swift-cache', 'clang-cache', 'pyinstaller-cache'):
                    (scratch / name).mkdir()
                (scratch / 'studio.spec').touch()
                (scratch / 'dmg/Applications').symlink_to(other)
                if not make_dmg:
                    raise RuntimeError('simulated failed build')
                (scratch / 'Project Studio.app').mkdir()
                (scratch / archive).touch()

            with patch.object(builder, 'ROOT', root), patch.object(builder, 'build_preview', preview), \
                    patch.object(sys, 'platform', 'darwin'), patch.object(builder.platform, 'machine', return_value='arm64'):
                with patch.object(sys, 'argv', ['build_macos.py', '--dmg']):
                    builder.main()
                with patch.object(sys, 'argv', ['build_macos.py']), self.assertRaisesRegex(RuntimeError, 'failed build'):
                    builder.main()
            self.assertEqual({p.name for p in output.iterdir()},
                             {other.name, 'source.bundle', 'Project Studio.app', archive})
            self.assertEqual((output / 'source.bundle').read_bytes(), b'receipt')

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / 'release/install_local.py').is_file(),
                         'Local installer is excluded from the public source export')
    def test_packaged_test_workspace_and_mock_backup_are_disposable(self):
        from release import install_local
        import subprocess

        for error in (None, subprocess.CalledProcessError(1, 'browser'), subprocess.TimeoutExpired('browser', 220)):
            paths = []

            def simulate(*args, env, **kwargs):
                if args[1] != 'tests/release_browser.cjs':
                    return
                scratch = Path(env['STUDIO_TEST_SCRATCH'])
                paths.append(scratch)
                (scratch / 'studio-packaged-example').mkdir()
                (scratch / 'studio-packaged-example/studio.png').touch()
                (scratch / 'studio-packaged-example-backup').mkdir()
                if error:
                    raise error

            with self.subTest(error=error), patch.object(install_local, 'run', simulate):
                if error:
                    with self.assertRaises(type(error)):
                        install_local.tests()
                else:
                    install_local.tests()
                self.assertEqual(len(paths), 1)
                self.assertFalse(paths[0].exists())
