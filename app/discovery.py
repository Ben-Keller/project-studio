"""Find unregistered work from local directory entries. Never import project code."""
from collections import defaultdict, deque
import hashlib
import os
from pathlib import Path
import re
import threading
import time

from . import directory as d
from .paths import mac_root, state_root

# One breadth-first pass gives each work area a turn before deep folders.
MAX_DEPTH = 24
MAX_FOLDERS = 20_000
MAX_ENTRIES = 400_000
MAX_SECONDS = 8
SCAN_LOCK = threading.Lock()
IGNORED = {
    'node_modules', 'bower_components', 'vendor', 'venv', 'env', 'site-packages',
    'dist', 'build', 'target', 'out', 'outputs', 'coverage', 'deriveddata', 'pods',
    '__pycache__', '__macosx', 'cache', 'caches', 'tmp', 'temp', 'release', 'releases',
    'fixtures', 'snapshots', 'examples', 'samples', 'third_party', 'third-party',
    'wp-includes', 'wp-admin', 'wp-content', 'deliverables', 'project media',
    'previous', 'old', 'old documents', 'migration', 'earlier work', 'other handoffs',
    'adobe premiere pro auto-save', 'adobe after effects auto-save',
}
GENERATED = {'artifacts', 'evidence', 'logs', 'datasets', 'records', 'data', '00_inputs'}
CONTAINERS = {'documents', 'desktop', 'downloads', 'movies', 'music', 'pictures',
              'personal', 'projects', 'developer', 'code', 'repos', 'github'}
EXCLUDED = re.compile(r'(?:^|[^a-z0-9])(?:archives?|backups?|recovery|copies|copy|comparison|'
                      r'autosave|auto-save|time machine|trash|credentials?|secrets?|passwords?)'
                      r'(?:$|[^a-z0-9])')
BUNDLES = ('.app', '.bundle', '.framework', '.kext', '.photoslibrary', '.pkg',
           '.musiclibrary', '.imovielibrary', '.pages', '.numbers', '.key', '.download')
MANIFESTS = {'package.json', 'pyproject.toml', 'cargo.toml', 'go.mod', 'pom.xml',
             'package.swift', 'build.gradle', 'build.gradle.kts', 'project.godot',
             'pubspec.yaml', 'composer.json', 'cmakelists.txt'}
CREATIVE = ('.prproj', '.aep', '.fcpxml', '.fcpbundle', '.qgz', '.qgs', '.aprx', '.drp', '.blend',
            '.logicx', '.als', '.band', '.xcodeproj', '.rproj', '.sln')


def _home():
    # Temporary and test profiles must never enumerate the real home directory.
    if os.environ.get('PROJECT_STUDIO_DATA_DIR') and state_root() != mac_root():
        return None
    return Path.home()


def _ignore(name):
    key = name.casefold()
    return (name.startswith('.') or not name.isprintable() or key in IGNORED
            or key.endswith((*BUNDLES, ' (old)')) or EXCLUDED.search(key)
            or re.fullmatch(r'\d+[ _-](outputs?|private)', key))


def _roots(home):
    excluded = {'library', 'public', 'applications'}
    with os.scandir(home) as entries:
        paths = [home / e.name for e in entries if e.is_dir(follow_symlinks=False)
                 and e.name.casefold() not in excluded and not _ignore(e.name)]
    return sorted(paths, key=lambda p: (p != d.ROOT, p.name.casefold()))


def _evidence(files, folders, nested):
    signals = []
    if '.git' in files or '.git' in folders:
        signals.append('Git')
    if 'brief.md' in files:
        signals.append('Brief.md')
    if 'project-studio.json' in files:
        signals.append('project-studio.json')
    # Source packages and design assets inside known projects are usually parts
    # of that project. Keep independently versioned and explicitly briefed work.
    if nested and not signals:
        return []
    signals.extend(sorted(files & MANIFESTS))
    if {'00_inputs', '01_code'} <= folders:
        signals.append('Project pipeline')
    if 'requirements.txt' in files and ('src' in folders or any(x.endswith('.py') for x in files)):
        signals.append('Python project')
    if 'index.html' in files and ('assets' in folders or any(x.endswith(('.css', '.js')) for x in files)):
        signals.append('Website')
    if 'readme.md' in files and ('src' in folders or any(x.endswith(('.ipynb', '.r', '.py')) for x in files)):
        signals.append('Source + README')
    signals.extend(sorted({x.rsplit('.', 1)[1].upper() + ' project' for x in files | folders
                           if x.endswith(CREATIVE)}))
    return signals


def _name(value):
    return re.sub(r'[\W_]+', '', value.casefold())


def _bindings(records, apps):
    linked = {Path(proc['repo']) for item in apps for proc in item.get('processes', [])}
    reserved, owners, names = set(), {}, defaultdict(set)
    for code, record in records.items():
        reserved.update(d.ROOT / path for path in record.get('copies', {}))
        for rel in (record['path'], record.get('folder', record['path']), *record.get('members', [])):
            path = d.ROOT / rel
            linked.add(path)
            owners[path] = code
            names[_name(path.name)].add(code)
        for term in (code, record.get('title') or ''):
            names[_name(term)].add(code)
    return linked, reserved, owners, names


def _key(folder, identity):
    return hashlib.sha256(os.fsencode(folder) + b'\0' + identity.encode()).hexdigest()


def scan():
    """Return candidates, including hidden suggestions. No settings are written."""
    with SCAN_LOCK:
        return _scan(_home())


def _scan(home):
    if not home:
        return dict(roots=[], visited=0, skipped=0, truncated=False, rows=[], projects=[])
    data = d.read_state()
    apps = d.catalog()['apps']
    records = d.identities(data, apps)
    linked, reserved, owners, names = _bindings(records, apps)
    # A parent above a registered app can itself be a package or Git checkout.
    # Avoid suggesting the same app a second time at its repository root.
    parents = {p for folder in linked for p in folder.parents}
    dismissed = set(data.get('dismissed_discovery', []))
    roots = _roots(home)
    report = dict(roots=[p.name for p in roots], visited=0, skipped=0, truncated=False, rows=[],
                  projects=[dict(code=code, title=r.get('title') or code)
                            for code, r in sorted(data.get('projects', {}).items())])
    queue = deque((path, 1, False) for path in roots)
    remaining = MAX_ENTRIES
    deadline = time.monotonic() + MAX_SECONDS
    uid = os.getuid()
    while queue:
        if remaining <= 0 or report['visited'] >= MAX_FOLDERS or time.monotonic() >= deadline:
            report['truncated'] = True
            break
        folder, depth, nested = queue.popleft()
        if folder in reserved:
            continue
        files, folders, children = set(), set(), []
        try:
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if os.fstat(fd).st_uid != uid:
                    continue
                report['visited'] += 1
                with os.scandir(fd) as entries:
                    for entry in entries:
                        remaining -= 1
                        if remaining <= 0:
                            report['truncated'] = True
                            break
                        name = entry.name.casefold()
                        if name != '.git' and (entry.name.startswith('.') or not entry.name.isprintable()):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            folders.add(name)
                            if not _ignore(entry.name) and not name.endswith(CREATIVE):
                                if depth < MAX_DEPTH and report['visited'] + len(queue) + len(children) < MAX_FOLDERS:
                                    children.append(folder / entry.name)
                                else:
                                    report['truncated'] = True
                        elif entry.is_file(follow_symlinks=False):
                            files.add(name)
            finally:
                os.close(fd)
            container = depth == 1 and folder.name.casefold() in CONTAINERS
            evidence = [] if container else _evidence(files, folders, nested)
            if evidence and folder not in linked and folder not in parents and folder.resolve() == folder:
                label = _name(folder.name)
                matches = names.get(label, ()) if len(label) >= 3 else ()
                owner = next((owners[p] for p in folder.parents if p in owners), '')
                match = owner or (next(iter(matches)) if len(matches) == 1 else '')
                key = _key(folder, d.ident(folder))
                report['rows'].append(dict(id=key, name=folder.name, path=str(folder.relative_to(home)),
                    evidence=evidence, match=match, reason='Inside project' if owner else 'Name match' if match else '',
                    linkable=d.inside(folder), dismissed=key in dismissed))
            covered = nested or folder in linked or bool(evidence)
            queue.extend((child, depth+1, covered) for child in sorted(children)
                         if not covered or child.name.casefold() not in GENERATED)
        except (OSError, RuntimeError):
            report['skipped'] += 1
    report['rows'].sort(key=lambda row: (not row['linkable'], 'Git' not in row['evidence'], row['path'].casefold()))
    return report


def print_report(report):
    rows = [row for row in report['rows'] if not row['dismissed']]
    print(f"{len(rows)} suggestions · {report['visited']} folders checked · {report['skipped']} inaccessible")
    if not report['roots']:
        print('No work folders available in this profile.')
    if report['truncated']:
        print('Partial scan. A search limit was reached.')
    for row in rows:
        state = 'Review' if row['linkable'] else 'Outside Documents'
        print(' · '.join(filter(None, [state, row['path'], ', '.join(row['evidence']), row['match']])))


def _text(payload, field, limit):
    value = payload.get(field)
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError('Check project details.')
    return value.strip()


def action(payload):
    op = payload.get('op', 'scan')
    if op == 'scan':
        return scan()
    if op not in ('link', 'dismiss', 'restore'):
        raise ValueError('Unknown discovery action.')
    # Resolve from fresh evidence, never from an arbitrary client-supplied path.
    key = payload.get('id')
    report = scan()
    row = next((r for r in report['rows'] if r['id'] == key), None)
    if not row or row['dismissed'] != (op == 'restore'):
        raise ValueError('Suggestions changed. Scan again.')
    if op != 'link':
        with d.editing():
            data = d.read_state()
            dismissed = set(data.get('dismissed_discovery', []))
            if op == 'restore':
                dismissed.discard(key)
            else:
                dismissed.add(key)
            data['dismissed_discovery'] = sorted(dismissed)
            d.write_state(data)
        return dict(ok=True)
    if not row['linkable'] or type(payload.get('member')) is not bool:
        raise ValueError('Only Documents folders can be linked.')
    folder = _home() / row['path']
    expected = d.ident(folder)
    if key != _key(folder, expected):
        raise ValueError('Folder changed. Scan again.')
    member = payload['member']
    code = _text(payload, 'code', 40)
    title = _text(payload, 'title', 100)
    org = '' if member else _text(payload, 'organization', 80)
    d.register_folder(code, folder, title, org, member=member, expected_id=expected)
    return dict(ok=True, code=code)
