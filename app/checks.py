"""Project-wide, non-launching checks used by both Studio and the CLI."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import http.client
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit

from . import directory as d, deployments, check_history, check_response, discovery
from .check_launch import launch_checks
from .visual_activity import status as visual_status
from .paths import state_root, ROOT
from .registry import catalog
from .workspace import preferences, portfolio_copy, project_media_root

COLUMNS = ('folders', 'launch', 'response', 'info', 'media', 'git')
RANK = {'skip': 0, 'pass': 1, 'idle': 2, 'unknown': 3, 'review': 4, 'fail': 5}
LOOPBACK = {'127.0.0.1', '::1', 'localhost'}
SCAN_LOCK = threading.Lock()


def _row(code, name, organization, kind):
    return dict(code=code, name=name, organization=organization, kind=kind,
                cards=[], cells={key: [] for key in COLUMNS})


def _add(row, key, state, text, slug=''):
    row['cells'][key].append(dict(state=state, text=text, slug=slug))


def _finish(row):
    for key, notes in row['cells'].items():
        state = max((note['state'] for note in notes), key=RANK.get, default='skip')
        row['cells'][key] = dict(state=state, notes=notes)
    problems = [note for cell in row['cells'].values() for note in cell['notes']
                if note['state'] in ('review', 'fail')]
    problems.sort(key=lambda note: -RANK[note['state']])
    row['status'] = problems[0]['state'] if problems else 'pass'
    row['issues'] = len(problems)
    row['first'] = problems[0]['text'] if problems else ''
    return row


def _project(code, record, saved, cards):
    row = _row(code, record.get('title') or code, record.get('organization') or '', 'project')
    def add(key, state, text):
        _add(row, key, state, text)
    missing = [k for k in ('title', 'organization') if not str(record.get(k) or '').strip()]
    if missing:
        add('info', 'review', 'Add the project ' + ' and '.join(missing) + '.')
    else:
        add('info', 'pass', 'Title and organization are recorded.')
    try:
        resolved = d.context(code, d.ROOT, note=False)
        if resolved['project_code'] != code:
            raise ValueError()
    except (ValueError, OSError, RuntimeError, KeyError):
        add('folders', 'fail', 'Studio cannot resolve the project code. Check its primary folder and identity.')
    for slug in record.get('apps', []):
        if slug not in cards:
            add('launch', 'fail', 'The project refers to an app missing from the catalog.')
    for rel in (record['path'], *record.get('members', [])):
        folder = d.ROOT / rel
        expected = [saved.get(str(folder))]
        if rel == record['path']:
            expected.append(record.get('id'))
        try:
            if not d.inside(folder):
                add('folders', 'fail', rel + ' · Missing or outside the working directory.')
            elif any(k and not d.matches_ident(folder, k) for k in expected):
                add('folders', 'fail', rel + ' · Different folder at this path. Review its identity.')
            elif not any(expected):
                add('folders', 'review', rel + ' · Linked by path only. Save a folder identity in Directory.')
            else:
                add('folders', 'pass', rel)
        except (OSError, RuntimeError):
            add('folders', 'fail', rel + ' · Cannot read this folder.')
    for rel in record.get('copies', {}):
        try:
            ok = d.inside(d.ROOT / rel)
        except (OSError, RuntimeError):
            ok = False
        if not ok:
            add('folders', 'review', rel + ' · Saved comparison copy is unavailable.')
    return row


def _repo(entry, full):
    rel = entry['path']
    folder = d.ROOT / rel
    if not d.gitdir(folder):
        return ('review', rel + ' · Check Git metadata.')
    commit = d.git(folder, 'rev-parse', '--verify', 'HEAD')
    if not commit or not re.fullmatch('[a-f0-9]{40,64}', commit):
        return ('review', rel + ' · No readable commit. Check for an empty repository or missing HEAD.')
    if full and d.git(folder, 'cat-file', '-e', commit + '^{commit}') is None:
        return ('review', rel + ' · The Git commit object is missing or unreadable.')
    return ('pass', rel + ' · ' + commit[:9])


def _read_json(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 2_000_000:
        raise ValueError()
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError()
    return data


def _media_index(root=None):
    root = root or project_media_root()
    sets = {}
    for file in root.glob('*/media.json'):
        slug = file.parent.name
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,99}', slug):
            continue
        try:
            sets[slug] = _read_json(file)
        except (OSError, RuntimeError, ValueError):
            sets[slug] = {}
    return root, sets


def _check_media(root, slug, data, code, full=False):
    if not data or data.get('id') != slug:
        return 'review', slug + ' · Add or repair media.json.'
    if data.get('project') and data.get('project') != code:
        return 'review', slug + ' · Media points to a different or unknown project code.'
    names = ['card.jpg', 'cover.jpg']
    if full:
        names.extend(['board.jpg', 'feature.jpg'])
        guide = root / slug / 'SHOTS.md'
        try:
            if guide.resolve() != guide or not guide.is_file() or not 0 < guide.stat().st_size <= 256_000:
                raise ValueError()
            if not guide.read_text().strip():
                raise ValueError()
        except (OSError, RuntimeError, ValueError):
            return 'review', slug + ' · Check the SHOTS.md capture brief.'
        sources = data.get('sources')
        if (not isinstance(sources, list) or len(sources) > 3
                or (not sources and data.get('kind') != 'art')):
            return 'review', slug + ' · Check the included image list.'
        for i, source in enumerate(sources, 1):
            name = f'{slug}-{i:02}.jpg'
            if not isinstance(source, dict) or source.get('file') != name:
                return 'review', slug + ' · Check the included image names.'
            names.append(name)
        screens = data.get('screens', {})
        if not isinstance(screens, dict) or len(screens) > 100:
            return 'review', slug + ' · Check the device image list.'
        for key, screen in screens.items():
            if (not re.fullmatch(r'(?:desktop|tablet|phone)(?:-[a-z0-9]+){0,6}', key)
                    or not isinstance(screen, dict) or screen.get('file') != f'view-{key}.jpg'):
                return 'review', slug + ' · Check the device image references.'
            names.append(screen['file'])
        if data.get('cover_layout') == 'devices':
            names.append('devices.jpg')
    missing = []
    for name in names:
        file = root / slug / name
        try:
            if file.resolve() == file and file.is_file() and 0 < file.stat().st_size <= (5_000_000 if name in ('card.jpg', 'cover.jpg') else 32_000_000):
                with file.open('rb') as image:
                    if image.read(3) == b'\xff\xd8\xff':
                        if not full:
                            continue
                        image.seek(-2, 2)
                        if image.read() == b'\xff\xd9':
                            continue
        except (OSError, RuntimeError):
            pass
        missing.append(name)
    if missing:
        return 'review', slug + ' · Replace missing or invalid ' + ' and '.join(missing) + '.'
    if not data.get('title') or not data.get('caption'):
        return 'review', slug + ' · Complete the media title and caption.'
    if full:
        return 'pass', slug + ' · Brief, image headers and JPEG end markers verified.'
    return 'pass', slug + ' · Card and cover available.'


def _card_info(item, metadata, overrides):
    slug = item['slug']
    override = overrides.get(slug)
    copy = {**metadata.get('PORTFOLIO_COPY', {}).get(slug, {}), **(override if isinstance(override, dict) else {})}
    group = item.get('category', metadata.get('CARD_GROUPS', {}).get(slug, {}).get('label'))
    missing = []
    if not str(group or '').strip() or group == 'Uncategorized':
        missing.append('tag')
    if not str(copy.get('summary', item.get('note')) or '').strip():
        missing.append('summary')
    for key in ('headline', 'description', 'role'):
        if not str(copy.get(key) or '').strip():
            missing.append(key)
    if missing:
        return 'review', 'Complete ' + ', '.join(missing) + ' in Studio or Portfolio.'
    return 'pass', 'Tag, summary and portfolio details present.'


def _valid_url(value):
    try:
        u = urlsplit(value)
        return (u.scheme in ('http', 'https') and bool(u.hostname) and u.port != 0
                and u.username is None and u.password is None and not any(c.isspace() for c in value))
    except (ValueError, TypeError):
        return False


def _active_port(item, endpoint):
    # Only honor a saved mapping of this exact port. Never import a new host or URL.
    file = state_root() / 'launcher-ui' / 'items' / item['slug'] / 'state.json'
    try:
        for mapping in _read_json(file).get('dynamic_ports', []):
            new = mapping.get('to')
            if mapping.get('from') == endpoint.port and type(new) is int and 0 < new < 65536:
                return new
    except (OSError, ValueError, AttributeError, TypeError, RuntimeError):
        pass
    return endpoint.port


def _response(item, kind, mode, external, rule=None):
    if mode in ('desktop', 'script'):
        return 'skip', 'No web endpoint expected.'
    if kind == 'links' and not external:
        return 'unknown', 'URL checked locally. Enable web links to request a response.'
    url = (item.get('health_url') or item['url']) if kind == 'apps' else item['url']
    if not _valid_url(url):
        return 'fail', 'Invalid web address.'
    u = urlsplit(url)
    if kind == 'apps' and (u.hostname not in LOOPBACK or not u.port):
        return 'unknown', 'No loopback health endpoint configured.'
    if u.query:
        return 'unknown', 'Skipped URL containing query parameters.'
    host = '127.0.0.1' if u.hostname == 'localhost' else u.hostname
    conn = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    port = _active_port(item, u) if kind == 'apps' else u.port
    try:
        # Only contact existing registered endpoints. No credentials, proxies or redirects.
        client = conn(host, port, timeout=.85 if kind == 'apps' else 3)
        try:
            client.request('GET' if kind == 'apps' else 'HEAD', u.path or '/', headers={'Connection': 'close'})
            response = client.getresponse()
            status = response.status
            if kind == 'apps' and 200 <= status < 300:
                state, message = check_response.verify(response, rule, item.get('name', ''))
                return state, f'HTTP {status} · ' + message
        finally:
            client.close()
    except ConnectionRefusedError:
        if kind == 'apps':
            return 'idle', 'Stopped. No listener at the configured health address.'
        return 'review', 'Connection refused. Check that the site is available.'
    except PermissionError:
        return 'unknown', 'Network access unavailable in this session.'
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        return 'unknown', 'No response verified. Check connectivity and try again.'
    if 200 <= status < 300:
        return 'pass', f'HTTP {status} at the registered endpoint.'
    if status in (401, 403, 405) or 300 <= status < 400:
        return 'unknown', f'HTTP {status} · Authentication, method or redirect needs a browser check.'
    return 'review', f'HTTP {status} · Check the address or service logs.'


def scan(*, external=False, offline=False, mode='functional', record=False):
    """Build one result per project plus each standalone card. Never run project commands."""
    if mode not in ('quick', 'functional', 'full'):
        raise ValueError('Choose Quick, Functional or Full checks.')
    if external and (mode == 'quick' or offline):
        raise ValueError('Web links require Functional or Full checks with network access.')
    with SCAN_LOCK:
        return _scan(external, offline or mode == 'quick', mode, record)


def _backup():
    try:
        receipt = _read_json(state_root() / 'private' / 'last-backup.json')
        checked = datetime.fromisoformat(receipt['checked'].replace('Z', '+00:00'))
        if checked.tzinfo and type(receipt['files']) == int and receipt['files'] > 0:
            return dict(checked=checked.isoformat(), files=receipt['files'])
    except (OSError, ValueError, AttributeError, TypeError, KeyError, RuntimeError):
        pass
    return {}


def _discovery_summary():
    """Store counts only. Candidate names and paths stay in Discover."""
    try:
        result = discovery.scan()
    except (OSError, RuntimeError, ValueError):
        return dict(available=False)
    return dict(available=bool(result['roots']), pending=sum(not r['dismissed'] for r in result['rows']),
                visited=result['visited'], skipped=result['skipped'], truncated=result['truncated'])


def _scan(external, offline, mode, record_history):
    full = mode == 'full'
    data = d.read_state()
    cat = catalog()
    found = deployments.discover(cat)
    extra = list(deployments.extra_links(cat))
    records = d.identities(data, cat['apps'])
    entries = d.scan()['rows']
    media_root, media = _media_index()
    rules = check_response.profiles(media_root)
    signals = {}
    metadata = dict(cat['metadata'], PORTFOLIO_COPY=portfolio_copy(cat['metadata']))
    try:
        prefs = json.loads(preferences(state_root()).get('projectStudioPortfolioSettings', '{}'))
        overrides = prefs.get('projectOverrides', {})
        if not isinstance(overrides, dict):
            overrides = {}
    except (ValueError, TypeError, AttributeError):
        overrides = {}
    cards = {item['slug']: (kind, item) for kind in ('apps', 'links', 'planned') for item in cat[kind]}
    cards.update({a["slug"]: ("links", a) for a in extra})
    projects = {code: _project(code, record, data.get('paths', {}), cards) for code, record in records.items()}
    owners = defaultdict(list)
    for code, record in records.items():
        for slug in record.get('apps', []):
            owners[slug].append(code)
    ports = defaultdict(set)
    for item in cat['apps']:
        for proc in item.get('processes', []):
            for port in proc.get('ports', []):
                ports[port].add(item['slug'])
    standalone, jobs = [], []
    for slug, (kind, item) in cards.items():
        code = owners[slug][0] if len(owners[slug]) == 1 else None
        if kind != 'apps':
            # A media association groups a web/planned card for display only.
            # It never selects an app working directory.
            ref = media.get(slug, {}).get('project')
            code = ref if isinstance(ref, str) and ref in projects else None
        title = item['name']
        if code:
            row = projects[code]
        else:
            row = _row('', title, item.get('category', ''), kind)
            standalone.append(row)
        card = dict(slug=slug, name=title, kind=kind)
        row['cards'].append(card)
        def note(key, state, text):
            if state in ('fail', 'review'):
                card[key] = state
            _add(row, key, state, title + ' · ' + text, slug)
        note('info', *_card_info(item, metadata, overrides))
        for env, match in found.get(slug, {}).get('targets', {}).items():
            note('info', 'pass', f"{env.title()} address found in {match['source']}")
        if kind == 'planned':
            if slug in cat.get('discovered', {}):
                for state, text in launch_checks(item, cat):
                    note('launch', state, text)
            else:
                note('launch', 'skip', 'Planned card. No launcher required.')
            continue
        if kind == 'apps':
            try:
                ctx = d.context(slug, d.ROOT, note=False)
                paths = {proc['repo'] for proc in item.get('processes', [])}
                if ctx['project_code'] != code or ctx['working_path'] not in paths:
                    raise ValueError()
            except (ValueError, KeyError, OSError, RuntimeError):
                note('folders', 'fail', 'Link a unique project and working folder in Studio.')
            for state, text in launch_checks(item, cat):
                note('launch', state, text)
            for port in sorted(p for p, slugs in ports.items() if slug in slugs and len(slugs) > 1):
                note('launch', 'review', f'Port {port} is shared with another app.')
        elif _valid_url(item['url']):
            note('launch', 'pass', 'Valid web address.')
        else:
            note('launch', 'fail', 'Correct the web address.')
        app_kind = cat.get('sources', {}).get(slug, {}).get('kind')
        rule = None
        if kind == 'apps' and app_kind not in ('desktop', 'script'):
            if rules is None or (slug in rules and not check_response.valid(rules[slug])):
                note('launch', 'review', 'Check the assertion in Project Media/checks.json.')
                rule = False
            elif slug in rules:
                rule = rules[slug]
                card['assertion'] = 'title' if 'title' in rule else 'json'
        endpoint = item.get('health_url') or item['url']
        signals[slug] = hashlib.sha256(json.dumps([kind, endpoint, rule], sort_keys=True).encode()).hexdigest()
        jobs.append((row, card, item, kind, app_kind, rule))

    for row in [*projects.values(), *standalone]:
        expected = {card['slug'] for card in row['cards']}
        if row['code']:
            expected.update(slug for slug, meta in media.items()
                            if slug not in cards and meta.get('project') == row['code'])
        if not expected:
            _add(row, 'media', 'review', 'No media set linked to this project code.')
        for slug in sorted(expected):
            meta = media.get(slug)
            state, text = _check_media(media_root, slug, meta, row['code'], full)
            if state == 'pass' and slug in cards and (meta.get('activity') or (media_root/slug/'SHOTS.md').is_file()):
                activity, reason = visual_status(media_root/slug, cards[slug][1], meta)
                if activity == 'review' or (activity == 'manual' and cards[slug][0] == 'apps'):
                    state = 'review'
                text += ' ' + reason + '.'
            _add(row, 'media', state, text, slug)

    repos = [entry for entry in entries if entry['repo'] and entry['code'] in projects]
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {}
        for row, card, item, kind, app_kind, rule in jobs:
            if not offline and rule is not False:
                futures[card['slug']] = pool.submit(_response, item, kind, app_kind, external, rule)
        for entry, result in zip(repos, pool.map(lambda entry: _repo(entry, full), repos)):
            _add(projects[entry['code']], 'git', *result)
        for row, card, item, kind, app_kind, rule in jobs:
            if app_kind in ('desktop', 'script'):
                state, text = 'skip', 'No web endpoint expected.'
            elif offline:
                state, text = 'unknown', 'Response check disabled.'
            elif rule is False:
                state, text = 'unknown', 'Invalid response assertion.'
            else:
                state, text = futures[card['slug']].result()
            card['runtime'] = dict(state=state, text=text)
            _add(row, 'response', state, item['name'] + ' · ' + text, card['slug'])

    discovery_counts = _discovery_summary() if full else None
    if data != d.read_state() or cat != catalog() or rules != check_response.profiles(media_root):
        raise ValueError('Project registrations changed during the check. Run it again.')
    rows = [_finish(row) for row in [*projects.values(), *standalone]]
    rows.sort(key=lambda r: (-RANK[r['status']], r['name'].casefold()))
    counts = Counter(row['status'] for row in rows)
    endpoints = Counter(n['state'] for row in rows for n in row['cells']['response']['notes'])
    report = dict(schema=2, mode=mode, checked=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                external=external, offline=offline, rows=rows, responses=dict(endpoints),
                totals=dict(projects=len(projects), folders=len(entries), repos=len(repos),
                            apps=len(cat['apps']), links=len(cat['links'])+len(extra), planned=len(cat['planned']),
                            standalone=len(standalone), passed=counts['pass'], failed=counts['fail'],
                            review=counts['review'], assertions=sum(bool(c.get('assertion')) for _, c, *_ in jobs)))
    if full:
        from .profiles import summary
        try:
            report['profiles'] = summary()
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError):
            report['profiles'] = {}
        report['backup'] = _backup()
        report['discovery'] = discovery_counts
        report['unlinked'] = sorted(slug for slug, meta in media.items()
                                    if slug not in cards and str(meta.get('project')) not in projects)
    report['deployments'] = dict(discovered=len(found))
    try:
        if record_history:
            deployments.refresh(found)
    except OSError:
        report['deployments']['warning'] = 'Cannot save discovered destinations in this workspace.'
    return check_history.finish(report, signals, record_history)


def html_report(report):
    """Use the same thin rows offline without Studio auth, network calls or app actions."""
    assets = ROOT / 'assets'
    page = (assets / 'project-checks.html').read_text()
    page = re.sub(r'<link rel="stylesheet" href="/project-studio-assets/[^"]+">', '', page)
    page = page.replace('</head>', '<style>' + (assets / 'project-checks.css').read_text() + '</style></head>')
    page = page.replace('<script src="/project-studio-assets/project-checks.js"></script>',
                        '<script>' + (assets / 'project-checks.js').read_text() + '</script>')
    safe = json.dumps(report, ensure_ascii=True).replace('<', r'\u003c')
    return page.replace('<!-- saved-results -->', '<script type="application/json" id="savedChecks">' + safe + '</script>')


def print_report(report):
    t = report['totals']
    print(f"{t['projects']} projects · {t['folders']} folders · {t['repos']} repositories · "
          f"{t['apps']} apps · {t['links']} web links · {t['planned']} planned")
    print(f"{t['failed']} blocked · {t['review']} to review · {t['passed']} clear")
    if report.get('deployments'):
        print(f"Deployment declarations · {report['deployments']['discovered']} apps")
        if report['deployments'].get('warning'):
            print(report['deployments']['warning'])
    if report.get('compared'):
        print(f"{t['changed']} rows changed since {report['compared']} · {len(report['removed'])} removed")
    if report.get('history_error'):
        print(report['history_error'])
    if 'backup' in report:
        print('Last Studio workspace backup · ' + report['backup'].get('checked', 'No receipt found'))
        profiles = report.get('profiles')
        if profiles:
            print(f"Export profiles · {profiles['approved']} reviewed · {profiles['ready']} ready for review · "
                  f"{profiles['missing']} incomplete")
        found = report['discovery']
        if found['available']:
            print(f"Discover · {found['pending']} suggestions · {found['visited']} folders scanned · "
                  f"{found['skipped']} inaccessible" + (' · partial scan' if found['truncated'] else ''))
        else:
            print('Discovery unavailable in this profile.')
        if report['unlinked']:
            print('Unlinked media · ' + ', '.join(report['unlinked']))
    for row in report['rows']:
        for cell in row['cells'].values():
            for note in cell['notes']:
                if note['state'] in ('fail', 'review'):
                    print(f"{note['state'].upper():6}  {row['code'] or row['name']}  {note['text']}")
    r = report['responses']
    print(f"Responses · {r.get('pass',0)} verified · {r.get('idle',0)} stopped · "
          f"{r.get('unknown',0)} unverified · {r.get('fail',0)+r.get('review',0)} issues")
