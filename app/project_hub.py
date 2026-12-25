"""Private project workspaces and short-lived development concurrency signals."""
from collections import deque
from contextlib import nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time

from . import directory as d
from .workspace import atomic_json

# Bound work even in a project holding a large corpus or dependency tree.
_SKIP = set('node_modules __pycache__ venv vendor target dist build coverage cache outputs deriveddata'.split())
_PRIVATE = re.compile(r'(^|[_. -])(backup|archive|copy|recovery|comparison|credentials?|secrets?|tokens?|keys?|passwords?)([_. -]|$)', re.I)
_FILTER = re.compile(r'(?:^|\s)(?:bearer\s+\S+|(?:password|token|api[_ -]?key|secret)\s*[=:]\s*\S+|(?:sk-|ghp_|github_pat_)\S{16,})', re.I)
_TTL = 24 * 60 * 60


def _hash(value):
    return sha256(value.encode()).hexdigest()


def _iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec='seconds')


def _activity(folder, budget=12000, exclude=()):
    """A bounded metadata sample. Never open user documents or cross into copies."""
    queue = deque([(folder, 0)])
    samples, recent = [], []
    partial = False
    if d.gitdir(folder):
        raw = d.git(folder, 'log', '-3', '--format=%H %ct', '--no-show-signature', '--no-notes', timeout=1)
        for line in (raw or '').splitlines():
            if re.fullmatch(r'[a-f0-9]{40,64} [0-9]{1,11}', line):
                commit, stamp = line.split()
                samples.append((commit, 0, 0))
                recent.append((int(stamp), 'Commit ' + commit[:9]))
    while queue and budget > 0:
        path, depth = queue.popleft()
        try:
            if path.resolve() != path:
                partial = True
                continue
            with os.scandir(path) as entries:
                for entry in entries:
                    budget -= 1
                    if budget < 0:
                        partial = True
                        break
                    name = entry.name
                    if (name.startswith(('.', '~$', '~')) or name.lower() in _SKIP or _PRIVATE.search(name)
                            or name.lower().endswith(('.app', '.pem', '.p12', '.key', '.pyc', '.log'))
                            or entry.is_symlink()):
                        continue
                    child = path / name
                    if child in exclude:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < 9:
                            queue.append((child, depth+1))
                        else:
                            partial = True
                    elif entry.is_file(follow_symlinks=False):
                        info = entry.stat(follow_symlinks=False)
                        rel = str(child.relative_to(folder))
                        samples.append((rel, info.st_size, info.st_mtime_ns))
                        recent.append((info.st_mtime, rel))
        except (OSError, RuntimeError):
            partial = True
    digest = _hash(repr(sorted(samples)))
    return dict(fingerprint=digest, partial=partial or bool(queue),
                recent=[dict(at=_iso(stamp), name=name) for stamp, name in sorted(recent, reverse=True)[:6]])


def _private(relative):
    path = d.STATE.parent / 'private' / relative
    if path.resolve() != path or path.is_symlink():
        raise ValueError('Review linked private files.')
    if path.exists() and (not path.is_file() or path.stat().st_uid != os.getuid()):
        raise ValueError('Review ownership of the private file.')
    return path


def _note(code):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', code):
        raise ValueError('Choose a project code.')
    path = _private('handoffs/' + code + '.md')
    text = None
    if path.exists():
        if path.stat().st_size > 4096:
            raise ValueError('Review the existing handoff before replacing it.')
        text = path.read_bytes().decode('utf-8')
    return path, text, _hash(code + ('/missing' if text is None else '/saved:' + text))


def handoff(project, text, revision):
    """Explicit, version-checked replacement of the same note used by studio context."""
    if (not isinstance(text, str) or not text.strip() or '\0' in text or len(text.encode()) >= 4096
            or _FILTER.search(text)):
        raise ValueError('Use a short private note under 4 KiB without credentials.')
    with d.editing():
        code = d.context(project, note=False)['project_code']
        path, _, current = _note(code)
        if current != revision:
            raise ValueError('The handoff changed. Read the current note before saving.')
        path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
            try:
                tmp.write(text.encode())
                tmp.flush()
                os.fsync(tmp.fileno())
                if _note(code)[2] != current:
                    raise ValueError('The handoff changed. Read the current note before saving.')
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        _, saved, revision = _note(code)
        if saved != text:
            raise ValueError('The handoff changed after saving. Review the latest note.')
        return dict(project_code=code, saved=True, revision=revision)


def _sessions():
    path = _private('work-sessions.json')
    rows = {}
    if path.exists():
        if path.stat().st_size > 512000:
            raise ValueError('Review the work session file.')
        rows = json.loads(path.read_bytes())
        if not isinstance(rows, dict) or not all(isinstance(r, dict) for r in rows.values()):
            raise ValueError('Review the work session file.')
    return path, {k:r for k,r in rows.items() if time.time() - _TTL < r.get('started', 0)}


def _active(rows, code, session=None):
    return [dict(agent=r['agent'], started=_iso(r['started']))
            for key,r in rows.items() if r['code'] == code and key != session]


def _track(op, code, folder, sample, agent, session):
    """Track active windows only. Expire abandoned ones and retain no work log."""
    scope = _hash(code + '/' + d.ident(folder))[:20]
    fallback = 'snapshot-' + scope + '-'
    readonly = bool(session and session.startswith('snapshot-'))
    digest = sample['fingerprint']
    changed, overlaps = None, []
    if readonly:
        if not session.startswith(fallback) or not re.fullmatch('[0-9a-f]{64}', session[len(fallback):]):
            raise ValueError('Return to the working folder where this session started.')
        changed = session != fallback + digest
    try:
        write = not readonly and op != 'inspect'
        with d.editing() if write else nullcontext():
            path, rows = _sessions()
            active = _active(rows, code, session)
            if op == 'start':
                if len(rows) >= 256:
                    raise ValueError('Too many active sessions.')
                session = secrets.token_hex(16)
                for other in rows.values():
                    if other['code'] == code:
                        other['overlap'] = sorted(set(other['overlap']) | {agent})
                overlaps = sorted({row['agent'] for row in active})
                rows[session] = dict(code=code, agent=agent, scope=scope, started=int(time.time()),
                                     digest=digest, partial=sample['partial'], overlap=overlaps)
            elif session and not readonly:
                row = rows.get(session)
                if not row or row['scope'] != scope or row['code'] != code:
                    raise ValueError('Session expired or belongs to a different working folder.')
                changed = row['digest'] != digest
                sample['partial'] |= row['partial']
                overlaps = row['overlap']
                if op == 'finish':
                    del rows[session]
            if write:
                atomic_json(path, rows)
    except PermissionError:
        if op == 'finish' and not readonly:
            raise
        active = []
        if op == 'start':
            readonly = True
            session = fallback + digest
    return dict(session=session, tracking='snapshot' if readonly else ('shared' if session else 'read-only'),
                active=active, overlap=overlaps, changed=changed)


def _checks(code, related, run=False, record=False):
    from . import check_history, checks
    report = checks.scan(mode='quick', record=record) if run else check_history.latest()
    by_code = {r['code']:r for r in report.get('rows', []) if r['code']}
    for link in related:
        peer = by_code.get(link['code'])
        if peer:
            link.update(status=peer['status'], change=peer.get('change', ''))
    row = by_code.get(code)
    if not row:
        return {}
    issues = [n['text'] for cell in row['cells'].values() for n in cell['notes'] if n['state'] in ('fail', 'review')]
    return dict(checked=report['checked'], mode=report.get('mode', ''), status=row['status'],
                history_error=report.get('history_error', ''),
                change=row.get('change', ''), changes=row.get('changes', []), issues=issues, cards=row['cards'])


def workflow(op, project=None, *, agent='codex', session=None):
    """Inspect the selected working folder. Finish runs the normal local quick check."""
    if (op not in ('start', 'inspect', 'finish') or agent not in ('codex', 'claude')
            or (op == 'start' and session) or (op == 'finish' and not session)):
        raise ValueError('Choose a work operation, agent and matching session.')
    context = d.context(project, note=False)
    if op != 'inspect' and context['role'] not in ('working', 'outside', 'project'):
        raise ValueError('Start and finish work in the registered working folder.')
    code = context['project_code']
    folder = Path(context['working_path'])
    _, note, revision = _note(code)
    data = d.read_state()
    related = _related(code, data, d.identities(data, d.catalog()['apps']))
    copies = data.get('projects', {}).get(code, {}).get('copies', {})
    sample = _activity(folder, exclude={d.ROOT / name for name in copies})
    if d.context(project, note=False) != context:
        raise ValueError('Project registration changed. Inspect this folder again.')
    result = _track(op, code, folder, sample, agent, session)
    next_steps = []
    if result['tracking'] == 'snapshot':
        next_steps.append('Private state is read-only. Other sessions may be invisible.')
    if result['overlap'] or result['active']:
        next_steps.append('Work overlaps on this project. Recheck the affected files before writing.')
    if sample['partial']:
        next_steps.append('Only part of the folder was sampled. Review edits outside that scope.')
    if result['changed']:
        next_steps.append('Folder metadata changed. Review the diff and test the affected features.')
    try:
        check = _checks(code, related, run=op == 'finish', record=result['tracking'] == 'shared')
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        check = {}
        next_steps.append('Check unavailable. Run studio check again.')
    if check.get('history_error'):
        next_steps.append(check['history_error'])
    if check:
        next_steps.extend(check['issues'][:4])
    for link in related:
        if link['kind'] == 'needs' and (link.get('status') in ('review', 'fail') or link.get('change')):
            next_steps.append('Review the latest checks for dependency ' + link['code'] + '.')
    context['handoff'] = note
    return dict(**context, **sample, **result, revision=revision, checks=check, related=related, next_steps=next_steps)


def _relations(data):
    edges = data.get('relationships', [])
    return edges, _hash(json.dumps(edges, sort_keys=True))


def _related(code, data, records):
    links = []
    for edge in data.get('relationships', []):
        if code not in (edge['source'], edge['target']):
            continue
        reverse = edge['target'] == code
        peer = edge['source'] if reverse else edge['target']
        kind = 'required' if reverse and edge['kind'] == 'needs' else edge['kind']
        if peer in records:
            links.append(dict(code=peer, title=records[peer].get('title') or peer, kind=kind))
    return links


def _relate(payload):
    """One link, visible from either end. Direction matters for dependencies."""
    code, peer = payload['project'], payload['peer']
    kind = payload['kind']
    with d.editing():
        data = d.read_state()
        records = d.identities(data, d.catalog()['apps'])
        if code not in records or peer not in records or code == peer or kind not in ('related', 'needs', 'remove'):
            raise ValueError('Choose two distinct projects and a relationship.')
        edges, revision = _relations(data)
        if payload['relation_revision'] != revision:
            raise ValueError('Refresh relationships before saving.')
        remaining = [edge for edge in edges if {edge['source'], edge['target']} != {code, peer}]
        if kind == 'remove':
            if len(remaining) == len(edges):
                raise ValueError('This link no longer exists.')
        else:
            if len(remaining) != len(edges):
                raise ValueError('Projects already linked.')
            remaining.append(dict(source=code, target=peer, kind=kind))
        d.write_state(dict(data, relationships=remaining))
    return dict(ok=True)


def _milestones(code):
    from .deliverables import snapshot
    return sorted([dict(id=item['id'], title=item['title'], due=item['due'], status=item['status'])
                   for record in snapshot()[2] if record['project'] == code for item in record['items']
                   if item['status'] not in ('Accepted', 'Cancelled')],
                  key=lambda row: row['due'] or '9999-12-31')


def _read(code, *, saved=False):
    from .workspace import preview_root
    from .checks import _media_index
    data, catalog = d.read_state(), d.catalog()
    records = d.identities(data, catalog['apps'])
    if code not in records:
        raise ValueError('Choose a registered project.')
    record = records[code]
    directory = d.saved_rows(data, catalog['apps']) if saved else d.scan()['rows']
    rows = [row for row in directory if row['code'] == code]
    warnings, changes, files = [], [], []
    if saved:
        context = {}
        warnings.append('Showing saved details. Refresh to check folders and recent files in Documents.')
    else:
        verified = [row for row in rows if not row.get('missing')]
        # Never sample a registered member twice, or enter a recovery copy.
        exclude = {d.ROOT / name for item in records.values() for name in item.get('copies', {})}
        exclude.update(d.ROOT / row['path'] for row in directory)
        for row in verified:
            folder = d.ROOT / row['path']
            activity = _activity(folder, max(300, 18000 // len(verified)), exclude)
            row['partial'] = activity['partial']
            changes.extend(dict(item, folder=row['path']) for item in activity['recent'])
        try:
            context = d.context(code, d.ROOT, note=False)
            dest = Path(context['deliverables_folder'])
            if dest.is_dir() and dest.resolve() == dest and not any((p/'.git').exists() for p in (dest, *dest.parents)):
                files = _activity(dest, 1000)['recent']
        except (ValueError, OSError, RuntimeError):
            warnings.append('Check the project location and access to Deliverables.')
            context = {}
    def optional(label, fn, default):
        try:
            return fn()
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            warnings.append(label + ' unavailable.')
            return default
    related = _related(code, data, records)
    check = optional('Check results', lambda: _checks(code, related), {})
    _, note, revision = optional('Handoff', lambda: _note(code), (None, None, None))
    active = optional('Active work', lambda: _active(_sessions()[1], code), [])
    milestones = optional('Schedule', lambda: _milestones(code), [])
    media = optional('Media links', lambda: _media_index(preview_root())[1], {})
    from .deployments import options
    cards = [dict(slug=item['slug'], name=item['name'], kind=kind,
                  destinations=[dict(id=v['id'], label=v['label'], note=v.get('note',''))
                                for v in options(catalog, item['slug']) if not v.get('related')])
             for kind in ('apps', 'links', 'planned') for item in catalog.get(kind, [])
             if (item['slug'] in record.get('apps', []) if kind == 'apps'
                 else media.get(item['slug'], {}).get('project') == code)]
    _, relation_revision = _relations(data)
    linked = {link['code'] for link in related}
    projects = [dict(code=peer, title=other.get('title') or peer) for peer, other in records.items()
                if peer != code and peer not in linked]
    return dict(project_code=code, title=record.get('title') or code, organization=record.get('organization', ''),
                lifecycle=record.get('lifecycle', ''), folders=rows, apps=cards, active=active,
                working_path=context.get('working_path'), deliverables_folder=context.get('deliverables_folder'),
                latest=files, milestones=milestones, checks=check, warnings=warnings,
                recent=sorted(changes, key=lambda item:item['at'], reverse=True)[:8],
                handoff=note, revision=revision, related=related, relation_revision=relation_revision,
                projects=sorted(projects, key=lambda p:p['title'].casefold()))


def action(payload):
    op = payload.get('op', 'read')
    code = payload.get('project')
    if not isinstance(code, str) or not re.fullmatch('[a-zA-Z0-9_-]+', code):
        raise ValueError('Choose a project.')
    if op in ('saved', 'read'):
        return _read(code, saved=op == 'saved')
    if op == 'handoff':
        return handoff(code, payload['text'], payload['revision'])
    if op == 'relate':
        return _relate(payload)
    raise ValueError('Unknown workspace operation.')
