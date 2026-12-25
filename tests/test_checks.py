"""Use only disposable registrations. No real project commands or network traffic."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import checks, directory as d, projects
from app.registry import catalog, save_catalog


class ProjectChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.state = self.base / 'State'
        self.state.mkdir()
        for change in (
            patch.dict(os.environ, PROJECT_STUDIO_DATA_DIR=str(self.state), STUDIO_TOOLS=str(self.base / 'Tools')),
            patch.object(d, 'ROOT', self.base / 'Projects'),
            patch.object(d, 'ADMIN', self.base / 'Admin'),
            patch.object(d, 'INDEX', {}),
            patch.object(d, 'STATE', self.state / 'directory.json'),
            patch('socket.create_connection', side_effect=AssertionError('unexpected network request')),
        ):
            change.start()
            self.addCleanup(change.stop)
        d.ROOT.mkdir()

    def project(self, code):
        folder = d.ROOT / code
        folder.mkdir()
        d.register_folder(code, folder, code.title(), 'Research')
        return folder

    def app(self, folder, slug, port=4700, command=None, pending=False, **options):
        manifest = folder / (slug + '.json')
        data = dict(id=slug, name=slug.title(), category='Research', description='Demo app',
                    url=f'http://localhost:{port}/', processes=[dict(name='web', ports=[port],
                    command=command or ['echo', 'private-command-value'])])
        manifest.write_text(json.dumps({**data, **options}))
        proposal = projects.plan(manifest)
        if pending:
            projects.stage(catalog(), proposal, explicit=True)
        else:
            projects.commit(catalog(), proposal)
        return manifest

    def test_discover_launch_links_offline(self):
        from app import deployments
        folder = self.project('DEMO')
        self.app(folder, 'demo', staging_url='https://stage.example.org/')
        package = folder / 'package.json'
        package.write_text(json.dumps(dict(homepage='https://demo.example.org/')))
        before = catalog()
        checks.scan(mode='quick')
        self.assertEqual(deployments.options(before, 'demo'), ())
        result = checks.scan(mode='quick', record=True)
        self.assertEqual(result['deployments']['discovered'], 1)
        self.assertEqual(before, catalog())
        def targets():
            return {v['id']:v['endpoint'] for v in deployments.options(catalog(), 'demo')}
        self.assertEqual(targets(), dict(local='http://localhost:4700/',
            deployed='https://demo.example.org/', staging='https://stage.example.org/'))
        projects.set_deployment(catalog(), 'demo', '', 'staging')
        projects.set_deployment(catalog(), 'demo', 'https://override.example.org/')
        checks.scan(offline=True, record=True)
        self.assertNotIn('staging', targets())
        self.assertEqual(targets()['deployed'], 'https://override.example.org/')
        with self.assertRaises(ValueError):
            projects.set_deployment(catalog(), 'demo', 'https://example.org/', 'local')

    def test_documented_pages_and_staging_workflow(self):
        from app import deployments
        folder = self.project('DEMO')
        self.app(folder, 'demo')
        (folder / '.git').mkdir()
        (folder / '.git/config').write_text('[remote "origin"]\n url = git@github.com:Example/demo.git\n')
        (folder / 'README.md').write_text('https://other.github.io/demo/ https://example.github.io/demo/')
        workflows = folder / '.github/workflows'
        workflows.mkdir(parents=True)
        (workflows / 'staging.yml').write_text('  NEXT_PUBLIC_BASE_URL: https://stage.example.org/')
        found = deployments.discover(catalog())['demo']['targets']
        self.assertEqual(found['deployed']['url'], 'https://example.github.io/demo/')
        self.assertEqual(found['staging']['url'], 'https://stage.example.org/')

    def test_scan_ignores_unsafe_or_shared_homepages(self):
        from app import deployments
        folder = self.project('DEMO')
        self.app(folder, 'first')
        package = folder / 'package.json'
        for url in ('https://example.org/?key=x','https://192.168.1.2/', 'https://github.com/demo/test'):
            package.write_text(json.dumps(dict(homepage=url)))
            self.assertFalse(deployments.discover(catalog()))
        package.write_text(json.dumps(dict(homepage='https://example.org/')))
        self.app(folder, 'second', port=4701)
        self.assertFalse(deployments.discover(catalog()))

    def media(self, slug, code):
        folder = self.state / 'Project Media' / slug
        folder.mkdir(parents=True)
        (folder / 'media.json').write_text(json.dumps(dict(id=slug, project=code, title='Demo', caption='Example')))
        for name in ('cover.jpg', 'card.jpg'):
            (folder / name).write_bytes(b'\xff\xd8\xff\xe0demo\xff\xd9')
        return folder

    def test_one_row_per_project_and_unattached_cards(self):
        folder = self.project('LAB')
        self.project('BOOK')
        self.app(folder, 'alpha')
        self.app(folder, 'beta', 4701)
        data = catalog()
        data['links'].append(dict(name='Site', slug='site', url='https://example.org/', category='Web'))
        data['planned'].append(dict(name='Idea', slug='idea', category='Research'))
        data['metadata']['PORTFOLIO_COPY'] = {
            slug: dict(headline='Headline', description='Description', role='Editor', summary='Summary')
            for slug in ('alpha', 'beta', 'site', 'idea')}
        save_catalog(data)
        for slug, code in [('alpha', 'LAB'), ('beta', 'LAB'), ('site', 'LAB'), ('book', 'BOOK'), ('idea', None)]:
            self.media(slug, code)
        result = checks.scan(offline=True)
        self.assertEqual(len(result['rows']), 3)
        for key, n in dict(projects=2, apps=2, links=1, planned=1, standalone=1).items():
            self.assertEqual(result['totals'][key], n)
        rows = {r['code']: r for r in result['rows']}
        self.assertEqual({c['slug'] for c in rows['LAB']['cards']}, {'alpha', 'beta', 'site'})
        for code in ['BOOK', '']:
            self.assertEqual(rows[code]['cells']['launch']['state'], 'skip')
        for key in ['info', 'media', 'launch', 'folders']:
            self.assertEqual(rows['LAB']['cells'][key]['state'], 'pass')

    def test_changed_approval_isolated_and_read_only(self):
        broken = self.project('BROKEN')
        self.app(broken, 'app-one', setup=[['touch', 'setup-ran']])
        self.app(self.project('OK'), 'app-two', 4701)
        (broken / 'package.json').write_text('{}')
        (broken / 'package-lock.json').write_text('{}')
        token = catalog()['sources']['app-one']['approval']

        def snapshot():
            return {p: p.read_bytes() if p.is_file() else None for p in self.base.rglob('*')}

        before = snapshot()
        with patch('subprocess.Popen', side_effect=AssertionError('unexpected process')):
            result = checks.scan(offline=True)
        self.assertEqual(before, snapshot())
        failed, other = result['rows']
        self.assertEqual((failed['code'], failed['status']), ('BROKEN', 'fail'))
        self.assertEqual(other['cells']['launch']['state'], 'pass')
        self.assertIn('package.json', failed['first'])
        self.assertIn('package-lock.json', failed['first'])
        for private in ('private-command-value', 'setup-ran', token, str(self.base)):
            self.assertNotIn(private, json.dumps(result))

    def test_missing_and_replaced_folders(self):
        original = self.project('MOVED')
        original.rename(d.ROOT / 'Original')
        original.mkdir()
        self.project('GONE').rmdir()
        self.project('OK')
        state = d.read_state()
        state['projects']['OK']['copies'] = {'Old copy': 'comparison'}
        d.write_state(state)
        statuses = {r['code']: r['cells']['folders']['state'] for r in checks.scan(offline=True)['rows']}
        self.assertEqual(statuses, {'MOVED': 'fail', 'GONE': 'fail', 'OK': 'review'})

    def test_media_and_unreadable_git_head(self):
        meta = self.project('CODE') / '.git'
        meta.mkdir()
        (meta / 'HEAD').write_text('ref: refs/heads/main\n')
        cover = self.media('code', 'CODE') / 'cover.jpg'
        cover.unlink()
        cover.symlink_to(cover.with_name('card.jpg'))
        with patch.object(d, 'git', return_value=None):
            cells = checks.scan(offline=True)['rows'][0]['cells']
        self.assertEqual(cells['git']['state'], 'review')
        self.assertEqual(cells['media']['state'], 'review')
        self.assertIn('cover.jpg', cells['media']['notes'][0]['text'])

    def test_pending_manifest_and_missing_executable(self):
        manifest = self.app(self.project('TEST'), 'new-app', pending=True)
        pending = catalog()['planned'][0]
        self.assertEqual(checks.launch_checks(pending, catalog())[0][0], 'review')
        manifest.unlink()
        self.assertEqual(checks.launch_checks(pending, catalog())[0][0], 'fail')
        self.app(self.project('TOOL'), 'tool-app', command=['./missing-tool'])
        issue = checks.launch_checks(catalog()['apps'][0], catalog())[0]
        self.assertEqual(issue[0], 'fail')
        self.assertNotIn('missing-tool', issue[1])

    def test_shared_port_and_missing_media(self):
        for code in ['ONE', 'TWO']:
            self.app(self.project(code), 'app-' + code.lower())
        for row in checks.scan(offline=True)['rows']:
            self.assertEqual(row['cells']['launch']['state'], 'review')
            self.assertIn('4700', json.dumps(row['cells']['launch']))
            self.assertEqual(row['cells']['media']['state'], 'review')

    def test_runtime_and_desktop_destination(self):
        folder = self.project('TOOLS')
        self.app(folder, 'client', runtimes={'node': '22'})
        self.app(folder, 'native', kind='desktop', url='',
                 processes=[dict(name='native', command=['open', './Example.app'])])
        current = catalog()
        client, native = current['apps']
        with patch('shutil.which', return_value=None):
            self.assertEqual(checks.launch_checks(client, current)[0][0], 'fail')
        self.assertEqual(checks.launch_checks(native, current)[0][0], 'fail')
        (folder / 'Example.app').mkdir()
        self.assertEqual(checks.launch_checks(native, current)[0][0], 'pass')

    def test_incomplete_information_and_legacy_portfolio_fallback(self):
        item = dict(slug='web', name='Example', note='')
        self.assertEqual(checks._card_info(item, {}, {})[0], 'review')
        meta = dict(CARD_GROUPS={'web': {'label': 'Personal'}},
                    PORTFOLIO_COPY={'web': dict(headline='Headline', role='Editor', summary='Demo')})
        self.assertEqual(checks._card_info(item, meta, {'web': {'description': 'Details'}})[0], 'pass')

    def test_local_probes_only_use_matching_port_and_configured_host(self):
        item = dict(slug='web', url='http://localhost:4700/', health_url='http://localhost:4700/health')
        folder = self.state / 'launcher-ui/items/web'
        folder.mkdir(parents=True)
        (folder / 'state.json').write_text(json.dumps(dict(runtime_url='https://example.org/',
            dynamic_ports=[{'from': 1234, 'to': 5678}, {'from': 4700, 'to': 4702}])))
        with patch('http.client.HTTPConnection') as make:
            client = make.return_value
            client.getresponse.return_value.status = 204
            self.assertEqual(checks._response(item, 'apps', 'dev-server', False)[0], 'pass')
            self.assertEqual(make.call_args.args, ('127.0.0.1', 4702))
            self.assertEqual(client.request.call_args.args[:2], ('GET', '/health'))
            client.request.side_effect = ConnectionRefusedError
            self.assertEqual(checks._response(item, 'apps', 'dev-server', False)[0], 'idle')
            client.request.side_effect = PermissionError
            self.assertEqual(checks._response(item, 'apps', 'dev-server', False)[0], 'unknown')

    def test_external_checks_opt_in_no_credentials_or_redirects(self):
        link = dict(slug='web', url='https://example.org/')
        with patch('http.client.HTTPSConnection') as make:
            checks._response(link, 'links', None, False)
            checks._response(link, 'apps', 'dev-server', True)
            checks._response(link, 'apps', 'desktop', False)
            for url in ['https://example.org/?secret=private', 'https://name:private@example.org/']:
                result = checks._response(dict(link, url=url), 'links', None, True)
                self.assertNotIn('private', result[1])
            make.assert_not_called()
            client = make.return_value
            client.getresponse.return_value.status = 302
            state, _ = checks._response(link, 'links', None, True)
            self.assertEqual(state, 'unknown')
            self.assertEqual(client.request.call_count, 1)
            self.assertEqual(client.request.call_args.args[:2], ('HEAD', '/'))
            client.close.assert_called_once()

    def test_cli_and_interactive_snapshot(self):
        import contextlib
        import io
        from app import cli
        folder = self.project('DRAFT')
        data = d.read_state()
        data['projects']['DRAFT']['title'] = '</script><script>untrusted</script>'
        d.write_state(data)
        output = self.base / 'checks.html'
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = cli.main(['check', '--offline', '--json', '--strict', '--html', str(output)])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(buf.getvalue())['totals']['projects'], 1)
        page = output.read_text()
        self.assertNotIn('<script>untrusted', page)
        self.assertNotIn('<script src=', page)
        self.assertIn('id="savedChecks"', page)
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.main(['check', '--offline', '--html', str(output)])
        self.assertEqual(output.read_text(), page)

    def test_catalog_and_editor_take_precedence_over_private_defaults(self):
        folder = self.project('TEXT')
        self.app(folder, 'text')
        self.media('text', 'TEXT')
        data = catalog()
        data['metadata']['PORTFOLIO_COPY'] = {'text': {'headline': 'Current heading'}}
        save_catalog(data)
        (self.state/'Project Media'/'portfolio.json').write_text(json.dumps({
            'text': {'description':'Short description', 'headline':'Older heading', 'role':'Editor'}}))
        self.assertEqual(checks.portfolio_copy(data['metadata'])['text']['headline'], 'Current heading')
        self.assertEqual(checks.scan(offline=True)['rows'][0]['status'], 'pass')
        (self.state/'preferences.json').write_text(json.dumps({'projectStudioPortfolioSettings':
            json.dumps({'projectOverrides':{'text':{'role':''}}})}))
        self.assertEqual(checks.scan(offline=True)['rows'][0]['cells']['info']['state'], 'review')

    def live(self, body, *, content_type='text/html', **options):
        """Parse the same HTTP bytes a loopback request would read, without a socket."""
        import http.client
        import io
        from unittest.mock import Mock
        raw = body.encode()
        header = f'HTTP/1.1 200 OK\r\nContent-Type: {content_type}\r\nContent-Length: {len(raw)}\r\n\r\n'
        def receive():
            connection = Mock()
            connection.makefile.return_value = io.BytesIO(header.encode() + raw)
            response = http.client.HTTPResponse(connection)
            response.begin()
            return response
        with patch('http.client.HTTPConnection') as client:
            client.return_value.getresponse.side_effect = receive
            return checks.scan(record=True, **options)

    def test_quick_and_full_have_separate_histories_and_backup_scope(self):
        from app import check_history
        folder = self.project('TEST')
        self.app(folder, 'client')
        media = self.media('client', 'TEST')
        with self.assertRaises(ValueError):
            checks.scan(mode='quick', external=True)
        with self.assertRaises(ValueError):
            checks.scan(mode='invalid')
        first = checks.scan(mode='quick', record=True)
        self.assertTrue(first['offline'])
        self.assertEqual(first['rows'][0]['change'], '')
        self.assertEqual(first['rows'][0]['cells']['media']['state'], 'pass')
        receipt = self.state / 'private' / 'last-backup.json'
        receipt.write_text(json.dumps(dict(checked='2026-01-01T01:02:03+00:00', files=12,
                                            destination='some private location')))
        found = dict(roots=['Documents'], visited=5, skipped=2, truncated=False,
                     rows=[dict(dismissed=True), dict(dismissed=False, name='private candidate')])
        with patch.object(checks.discovery, 'scan', return_value=found) as discover:
            checks.scan(mode='functional', offline=True)
            checks.scan(mode='quick')
            discover.assert_not_called()
            full = checks.scan(mode='full', offline=True, record=True)
            discover.assert_called_once()
        self.assertEqual(full['discovery']['pending'], 1)
        self.assertEqual(full['discovery']['skipped'], 2)
        self.assertNotIn('private candidate', json.dumps(full))
        self.assertEqual(full['backup']['files'], 12)
        self.assertNotIn('some private location', json.dumps(full))
        self.assertEqual(full['rows'][0]['cells']['media']['state'], 'review')
        self.assertEqual(full['compared'], '')
        self.assertEqual(check_history.latest('quick'), first)
        self.assertEqual(check_history.latest(), full)
        (media / 'cover.jpg').unlink()
        self.assertEqual(checks.scan(mode='quick', record=True)['rows'][0]['change'], 'regressed')
        (media / 'cover.jpg').write_bytes((media / 'card.jpg').read_bytes())
        repaired = checks.scan(mode='quick', record=True)
        self.assertEqual(repaired['rows'][0]['change'], 'fixed')
        self.assertIn('Resolved', repaired['rows'][0]['changes'][0])
        self.assertEqual(len(repaired['history']), 3)
        self.assertEqual(checks.scan(mode='quick')['totals']['changed'], 0)
        self.assertEqual(check_history.latest(), repaired)
        self.assertEqual(check_history.latest('full'), full)
        for file in (self.state / 'private' / 'checks').glob('*.json'):
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_full_checks_extra_files_and_unlinked_media(self):
        self.project('LAB')
        media = self.media('lab', 'LAB')
        raw = (media / 'card.jpg').read_bytes()
        for file in ('board.jpg', 'feature.jpg', 'lab-01.jpg'):
            (media / file).write_bytes(raw)
        meta = media / 'media.json'
        meta.write_text(json.dumps(dict(json.loads(meta.read_text()), sources=[{'file':'lab-01.jpg'}])))
        (media / 'SHOTS.md').write_text('Capture the complete table.')
        self.media('unused', 'OLD')
        report = checks.scan(mode='full', offline=True)
        self.assertEqual(report['unlinked'], ['unused'])
        self.assertEqual(report['rows'][0]['cells']['media']['state'], 'pass')
        (media / 'lab-01.jpg').write_bytes(raw[:-2])
        status = checks.scan(mode='full', offline=True)['rows'][0]['cells']['media']
        self.assertEqual(status['state'], 'review')
        self.assertIn('lab-01.jpg', str(status))

    def test_title_mismatch_http_200_idle_recovery_and_last_success(self):
        self.app(self.project('DESK'), 'reader')
        media = self.media('reader', 'DESK')
        rule = media.parent / 'checks.json'
        rule.write_text(json.dumps({'reader': {'title':'Results & tables'}}))
        ok = self.live('<title>Results &amp; Tables · Overview</title>')
        card = ok['rows'][0]['cards'][0]
        self.assertEqual(card['runtime']['state'], 'pass')
        self.assertEqual(card['last_ok'], ok['checked'])
        wrong = self.live('<title>Other service</title><p>Private record</p>')
        row = wrong['rows'][0]
        self.assertEqual(row['change'], 'regressed')
        self.assertEqual(row['cards'][0]['runtime']['state'], 'review')
        self.assertNotIn('Private record', str(wrong))
        self.assertNotIn('Other service', str(wrong))
        quick = checks.scan(mode='quick', record=True)
        self.assertEqual(quick['rows'][0]['cards'][0]['last_ok'], ok['checked'])
        with patch('http.client.HTTPConnection', side_effect=ConnectionRefusedError):
            idle = checks.scan(record=True)['rows'][0]
        self.assertEqual(idle['change'], 'changed')
        self.assertEqual(idle['cards'][0]['runtime']['state'], 'idle')
        self.assertEqual(idle['cards'][0]['last_ok'], ok['checked'])
        self.live('<title>Other service</title>')
        repaired = self.live('<title>Results &amp; Tables</title>')['rows'][0]
        self.assertEqual(repaired['change'], 'fixed')
        rule.write_text(json.dumps({'reader': {'title':'Different application'}}))
        self.assertEqual(checks.scan(mode='quick')['rows'][0]['cards'][0]['last_ok'], '')

    def test_json_rule_checks_types_and_never_saves_values(self):
        self.app(self.project('API'), 'api-server')
        folder = self.media('api-server', 'API').parent
        (folder / 'checks.json').write_text(json.dumps({'api-server': {
            'keys':['version'], 'equals':{'service':'test-service','ready':True}}}))
        for payload, expected in [
            ('{"version":1,"service":"test-service","ready":true}', 'pass'),
            ('{"version":1,"service":"test-service","ready":1}', 'review'),
            ('{"version":1,"service":"test-service","ready":true,"status":"unhealthy"}', 'review'),
            ('{"service":"test-service","ready":true}', 'review'),
            ('<title>Different service</title>', 'review'),
        ]:
            report = self.live(payload, content_type='application/json')
            self.assertEqual(report['rows'][0]['cells']['response']['state'], expected)
            self.assertNotIn('test-service', str(report))
        for file in (self.state / 'private' / 'checks').glob('*.json'):
            self.assertNotIn('test-service', file.read_text())

    def test_untrusted_rules_do_not_change_requests_or_execute_commands(self):
        folder = self.project('LAB')
        self.app(folder, 'client')
        file = self.media('client', 'LAB').parent / 'checks.json'
        for payload in ['invalid', '{"client":{"url":"https://example.org"}}',
                        '{"client":{"title":"hello","command":"echo secret"}}']:
            file.write_text(payload)
            with patch('subprocess.Popen', side_effect=AssertionError('unexpected process')):
                result = checks.scan()
            self.assertEqual(result['rows'][0]['cells']['launch']['state'], 'review')
            self.assertEqual(result['rows'][0]['cells']['response']['state'], 'unknown')
            self.assertNotIn('echo secret', str(result))

    def test_removed_projects_bounded_history_and_shared_api(self):
        self.project('BOOK')
        d.handle({'action':'checks', 'mode':'quick'})
        self.project('LAB')
        report = d.handle({'action':'checks', 'mode':'quick'})
        self.assertEqual(report, d.handle({'action':'checks-last'}))
        self.assertEqual([r['code'] for r in report['rows'] if r['change']=='new'], ['LAB'])
        data = d.read_state()
        data['projects'].pop('LAB')
        d.write_state(data)
        self.assertEqual(checks.scan(mode='quick', record=True)['removed'], ['Lab'])
        for _ in range(12):
            last = checks.scan(mode='quick', record=True)
        self.assertEqual(len(last['history']), 12)
        self.assertEqual(last['totals']['changed'], 0)
        self.assertEqual(last['removed'], [])

    def test_symlinked_history_cannot_redirect_writes(self):
        self.project('BOOK')
        path = self.state / 'private'
        path.mkdir(exist_ok=True)
        dest = self.base / 'unexpected'
        dest.mkdir()
        (path / 'checks').symlink_to(dest)
        result = checks.scan(mode='quick', record=True)
        self.assertTrue(result['history_error'])
        self.assertFalse(list(dest.iterdir()))
