"""Reviewed text exports. Local paths, evidence notes, media and runtime URLs stay private."""
import hashlib
import json
import re
import tempfile
from datetime import datetime
from urllib.parse import urlsplit

from . import directory as d
from .paths import state_root
from .registry import catalog
from .workspace import atomic_json, preferences, portfolio_copy, preview_root

FIELDS = ('name', 'client', 'year', 'role', 'summary', 'description', 'outcome', 'publicUrl')
FORMATS = {'cv': '.txt', 'case': '.md', 'json': '.json'}
REQUIRED = ('name', 'year', 'role', 'summary')
UNSAFE = re.compile(r'(?i)(?:file://|/Users/|/home/|~/|\b(?:localhost|127\.0\.0\.1)\b|'
                    r'\b(?:bearer\s+|(?:api[_-]?key|password|token|secret)\s*[=:])|'
                    r'\bsk-[a-z0-9_-]{16,}|https?://[^\s/]*@)')


def project_entries(data, apps, *, media=None):
    """Folder profiles have their own namespace and never generate launcher cards."""
    projects = []
    for code, record in d.identities(data, apps).items():
        ids = record.get('apps', [])
        entry = dict(slug='project:' + code, name=record.get('title') or code, category=record.get('organization', ''),
                     kind='Project', projectCode=code, appIds=ids, status=record.get('lifecycle', ''), groupProfile=True)
        if media:
            matches = [slug for slug, meta in media.items() if meta.get('project') == code and meta.get('id') == slug]
            if len(matches) == 1:
                entry.update(curated=True, coverId=matches[0])
        projects.append(entry)
    return projects


def _years(slug):
    # Show evidence for review on demand. Git activity is not a contract period.
    data, cat = d.read_state(), catalog()
    records = d.identities(data, cat['apps'])
    if slug.startswith('project:'):
        codes = [slug[8:]]
    else:
        codes = [code for code, record in records.items() if slug in record.get('apps', [])]
    if len(codes) != 1 or codes[0] not in records:
        return dict(years=[])
    folders = [r for r in d.scan()['rows'] if r['code'] == codes[0] and r['repo'] and not r.get('missing')]
    years = set()
    for row in folders[:4]:
        if not slug.startswith('project:') and not any(
                item['slug'] == slug and item['name'] in row['apps'] for item in cat['apps']):
            continue
        dates = d.git(d.ROOT / row['path'], 'log', '-2000', '--format=%cs', '--no-show-signature',
                      '--no-notes', timeout=.6)
        years.update(date[:4] for date in (dates or '').splitlines() if re.fullmatch(r'\d{4}-\d{2}-\d{2}',date))
    return dict(years=sorted(years))


def _entries():
    cat = catalog()
    copy = portfolio_copy(cat['metadata'], root=preview_root())
    for kind in ('apps', 'links', 'planned'):
        for item in cat[kind]:
            slug = item['slug']
            yield dict({'name': item['name'], 'summary': item.get('note', '')},
                       **copy.get(slug, {})), slug
    for entry in project_entries(d.read_state(), cat['apps']):
        yield entry, entry['slug']


def _profile(base, slug, override, reviews):
    row = {**base, **override}
    text = {key: str(row.get(key) or '').strip() for key in FIELDS}
    missing = [k for k in REQUIRED if not text[k]]
    if text['year'] and not re.fullmatch(r'(?:19|20)\d{2}(?:\s*[-–—]\s*(?:(?:19|20)\d{2}|present))?', text['year'], re.I):
        missing.append('year format')
    elif len(text['year']) >= 9 and text['year'][-4:].isdigit() and text['year'][:4] > text['year'][-4:]:
        missing.append('year order')
    if text['publicUrl']:
        try:
            url = urlsplit(text['publicUrl'])
            valid = (url.scheme == 'https' and url.hostname and '.' in url.hostname and
                     not (url.username or url.password or url.query or url.fragment or url.port)
                     and not re.search(r'[\s\\@]', text['publicUrl']))
        except ValueError:
            valid = False
        if not valid:
            missing.append('public HTTPS link')
    if any(UNSAFE.search(value) for value in text.values()):
        missing.append('remove private details')
    # An edit to a private verification note also invalidates the review.
    evidence = str(row.get('evidence') or '').strip()
    if text['outcome'] and not evidence:
        missing.append('outcome evidence')
    digest = hashlib.sha256(json.dumps([slug, text, evidence], sort_keys=True).encode()).hexdigest()
    return dict(slug=slug, fields=text, missing=missing, revision=digest,
                approved=not missing and reviews.get(slug) == digest)


def _load():
    private = state_root() / 'private'
    file = private / 'profile-reviews.json'
    if file.resolve() != file:
        raise ValueError('Invalid profile storage')
    reviews = json.loads(file.read_bytes()) if file.is_file() else {}
    settings = json.loads(preferences(state_root()).get('projectStudioPortfolioSettings', '{}'))
    edits = settings.get('projectOverrides', {})
    rows = {slug: _profile(entry, slug, edits.get(slug, {}), reviews) for entry, slug in _entries()}
    return file, reviews, rows


def summary():
    rows = _load()[2].values()
    approved = sum(bool(row['approved']) for row in rows)
    missing = sum(bool(row['missing']) for row in rows)
    return dict(approved=approved, missing=missing, ready=len(rows)-missing-approved)


def _render(entries, fmt):
    if fmt == 'json':
        return json.dumps(entries, ensure_ascii=False, indent=2) + '\n'
    parts = []
    for item in entries:
        title = ' · '.join(s for s in (item['name'], item['client'], item['role'], item['year']) if s)
        if fmt == 'cv':
            parts.append(title + '\n' + ' '.join(filter(None, (item['summary'], item['outcome']))))
        else:
            # Treat project prose as text, even in Markdown readers with HTML enabled.
            sections = dict.fromkeys(['## ' + title, item['summary'], item['description'], item['outcome'], item['publicUrl']])
            parts.append('\n\n'.join(s.replace('<', '&lt;').replace('[', r'\[') for s in sections if s))
    return '\n\n'.join(parts) + '\n'


def action(payload):
    op = payload.get('op', 'list')
    if op == 'years':
        return _years(payload['slug'])
    if op == 'list':
        return dict(rows=list(_load()[2].values()))
    with d.editing():
        file, reviews, rows = _load()
        if op == 'review':
            slug = payload['slug']
            row = rows[slug]
            accept = payload['approve']
            if type(accept) is not bool or row['revision'] != payload['revision'] or (accept and row['missing']):
                raise ValueError('Review the latest profile')
            if accept:
                reviews[slug] = row['revision']
            else:
                reviews.pop(slug, None)
            atomic_json(file, reviews)
            return dict(approved=accept)
        if op not in ('preview', 'save'):
            raise ValueError('Unknown export action')
        picks, fmt = payload['selected'], payload['format']
        if not isinstance(picks, dict) or not picks or fmt not in FORMATS:
            raise ValueError('Select a profile and format')
        entries = []
        for slug, revision in picks.items():
            row = rows[slug]
            if not row['approved'] or revision != row['revision']:
                raise ValueError('Profile changed. Review again.')
            fields = row['fields']
            entries.append({k: v for k, v in fields.items() if v} if fmt == 'json' else fields)
        content = _render(entries, fmt)
        if op == 'preview':
            return dict(text=content)
        directory = file.parent / 'exports'
        if directory.resolve() != directory:
            raise ValueError('Invalid export location')
        directory.mkdir(mode=0o700, exist_ok=True)
        prefix = 'Portfolio-' + datetime.now().strftime('%Y-%m-%d-')
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=directory, prefix=prefix,
                                         suffix=FORMATS[fmt], delete=False) as output:
            output.write(content)
        return dict(path=output.name, count=len(entries))
