"""One local result per comparable scope, plus bounded run summaries."""
from datetime import datetime, timezone
import fcntl
import json
import os

from .paths import state_root
from .workspace import atomic_json


def _load(mode=''):
    folder = state_root() / 'private' / 'checks'
    if folder.resolve() != folder:
        return {}
    paths = [p for p in folder.glob('*.json') if not mode or p.stem == mode or p.stem.startswith(mode + '-')]
    for path in sorted(paths, key=lambda p: p.lstat().st_mtime_ns, reverse=True):
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 8_000_000:
            continue
        try:
            saved = json.loads(path.read_bytes())
            report = saved['report']
            if (report['schema'] == 2 and isinstance(report['rows'], list)
                    and isinstance(saved['signals'], dict)):
                return saved
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            continue
    return {}


def latest(mode=''):
    """The last complete run, optionally filtered by mode. Empty before the first run."""
    try:
        return _load(mode).get('report', {})
    except (OSError, RuntimeError):
        return {}


def _index(report):
    return {r['code'] or '@'+r['cards'][0]['slug']: r for r in report.get('rows', [])}


def _compare(row, previous):
    notes = []
    if not previous:
        return 'new', ['Added to project checks.']
    if (row['name'], row['organization']) != (previous['name'], previous['organization']):
        notes.append('Project details changed.')
    before = {c['slug']: c['name'] for c in previous['cards']}
    after = {c['slug']: c['name'] for c in row['cards']}
    for slug in sorted(after.keys() - before.keys()):
        notes.append('Added ' + after[slug] + '.')
    for slug in sorted(before.keys() - after.keys()):
        notes.append('Removed ' + before[slug] + '.')
    issues = {'fail', 'review'}
    regressed = fixed = False
    for key, cell in row['cells'].items():
        old = previous['cells'][key]
        if cell == old:
            continue
        label = key.capitalize()
        if key == 'git' and old['state'] == cell['state'] == 'pass':
            notes.append('Git commit or repository changed.')
            continue
        changed = False
        def failures(c):
            return {(n.get('slug', ''), n['text']) for n in c['notes'] if n['state'] in issues}
        old_issues, new_issues = failures(old), failures(cell)
        for slug, text in sorted(new_issues - old_issues):
            notes.append(label + ' · New issue · ' + text)
            changed = regressed = True
        for slug, text in sorted(old_issues - new_issues):
            # A stopped, omitted or unreachable endpoint cannot prove recovery.
            group = [n for n in cell['notes'] if n.get('slug', '') == slug]
            if group and all(n['state'] == 'pass' for n in group):
                notes.append(label + ' · Resolved · ' + text)
                changed = fixed = True
        if not changed:
            change = old['state'] + ' → ' + cell['state'] if cell['state'] != old['state'] else 'details changed'
            notes.append(label + ' · ' + change)
    return ('regressed' if regressed else 'fixed' if fixed else 'changed' if notes else ''), notes


def _merge(report, previous, recent, signals):
    prior = _index(previous)
    ok = {c['slug']: c.get('last_ok', '') for r in recent.get('report', {}).get('rows', [])
          for c in r['cards'] if signals.get(c['slug']) == recent['signals'].get(c['slug'])}
    for key, row in _index(report).items():
        for card in row['cards']:
            passed = card.get('runtime', {}).get('state') == 'pass'
            card['last_ok'] = report['checked'] if passed else ok.get(card['slug'], '')
        old = prior.pop(key, None)
        row['change'], row['changes'] = _compare(row, old) if previous else ('', [])
    report['compared'] = previous.get('checked', '')
    report['removed'] = [r['name'] for r in prior.values()]
    report['totals']['changed'] = sum(bool(r['change']) for r in report['rows'])
    report['history'] = previous.get('history', [])[-11:] + [
        dict(checked=report['checked'], verified=report['responses'].get('pass', 0),
             **{key: report['totals'][key] for key in ('failed', 'review', 'passed', 'changed')})]


def finish(report, signals, record):
    """No writes on bare scan(). Keep CLI and Studio histories in sync on recorded scans."""
    scope = 'offline' if report['offline'] else 'web' if report['external'] else 'local'
    folder = state_root() / 'private' / 'checks'
    target = folder / (report['mode'] + '-' + scope + '.json')
    _merge(report, {}, {}, signals)
    try:
        if folder.resolve() != folder:
            raise ValueError()
        if record:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not folder.exists():
            return report
        fd = os.open(folder / '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600) if record else None
        try:
            if record:
                fcntl.flock(fd, fcntl.LOCK_EX)
            recent = _load()
            previous = _load(target.stem) if target.exists() else {}
            if record:
                report['checked'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
            _merge(report, previous.get('report', {}), recent, signals)
            if record:
                atomic_json(target, dict(report=report, signals=signals))
        finally:
            if fd is not None:
                os.close(fd)
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError, IndexError):
        report['history_error'] = 'Check history unavailable. These results are temporary.'
    return report
