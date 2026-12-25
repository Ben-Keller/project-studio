"""Browser destinations are separate from command approvals and never probed here."""
from collections import Counter
from functools import lru_cache
import ipaddress
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .paths import ROOT, mac_root, packaged, state_root
from .storage import atomic_json

ENVIRONMENTS = ('deployed', 'staging')


def folder():
    # Source-only private data stays outside the release and the installed catalog.
    if not packaged() and state_root() == mac_root():
        return ROOT / 'outputs' / 'deployment-review'
    return state_root() / 'private'


def valid(url):
    if not isinstance(url, str) or len(url) > 2048 or re.search(r'[\s\x00-\x1f\\?#@]', url):
        return False
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').rstrip('.')
        if parts.scheme != 'https' or parts.port == 0 or not re.fullmatch(r'[a-z0-9.-]+', host):
            return False
        if '.' not in host or host.endswith(('.localhost', '.local', '.internal')):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return bool(re.fullmatch(r'[a-z]{2,}', host.split('.')[-1]))
    except ValueError:
        return False


def text(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 262144:
            return ''
        return path.read_text(encoding='utf8')
    except (OSError, ValueError):
        return ''


def read(path):
    try:
        data = json.loads(text(path))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def stamp():
    try:
        return (folder() / 'launch-discovered.json').stat().st_mtime_ns
    except OSError:
        return 0


@lru_cache(maxsize=8)
def _load(path, modified):
    return read(path)


def saved(name):
    path = folder() / name
    try:
        return _load(path, path.stat().st_mtime_ns)
    except OSError:
        return {}


def presentation(metadata):
    extra = {slug: link['copy'] for slug, link in saved('launch-targets.json').get('links', {}).items()
             if isinstance(link, dict) and isinstance(link.get('copy'), dict)}
    return {**extra, **metadata.get('PORTFOLIO_COPY', {})}


def extra_links(c):
    seen = {item['slug'] for kind in ('apps','links','planned') for item in c.get(kind, [])}
    used = {item['url'] for item in c['links']}
    for slug, link in saved('launch-targets.json').get('links', {}).items():
        if (slug not in seen and re.fullmatch('[a-z0-9-]+', slug)
                and valid(link.get('url')) and link['url'] not in used):
            yield dict(slug=slug, name=link['name'], url=link['url'], note=link.get('copy', {}).get('summary', link['name']),
                       category=link.get('category',''), icon_glyph='↗', icon_motif='network',
                       icon_primary='#1275cb', icon_secondary='#10243a', icon_accent='#72e4dc')


def roots(c, item):
    source = c.get('sources', {}).get(item['slug'], {})
    return list(dict.fromkeys(str(Path(p).expanduser()) for p in
                [source.get('root'), *(proc.get('repo') for proc in item.get('processes', []))]
                if p and Path(p).expanduser().is_absolute()))[:6]


def declarations(base, slug, shared):
    manifest = read(base / 'project-studio.json')
    if manifest.get('id', manifest.get('slug')) == slug:
        for env in ENVIRONMENTS:
            yield env, manifest.get(env + '_url'), 'project-studio.json'
    if shared:
        return
    # Ignore links to other projects in documentation. Only use a Pages root
    # if it appears verbatim and corresponds to this repo's GitHub origin.
    git = base / '.git'
    config = '' if git.is_symlink() else text(git / 'config')
    origin = re.search(r'(?im)^\[remote "origin"\]\s+url\s*=\s*(?:https://github\.com/|git@github\.com:)([\w-]+)/([\w.-]+)', config)
    for name in ('DEPLOYMENT.md', 'README.md'):
        doc = text(base / name)
        for match in re.finditer(
                r'(?im)^[ \t]*(?:[-*] )?\**(staging|production|deployed|live site|public demo)'
                r'(?: (?:url|site))?\**:\**[ \t]+[`<]?(https://[^\s`<>]+)', doc):
            yield ('staging' if match[1].lower() == 'staging' else 'deployed'), match[2], name
        if origin:
            pages = f'https://{origin[1]}.github.io/{origin[2].removesuffix(".git")}'
            match = re.search(re.escape(pages) + r'/?(?=[\s`>)\]]|$)', doc, re.I)
            if match:
                yield 'deployed', match[0], name
    workflows = base / '.github' / 'workflows'
    if not workflows.parent.is_symlink() and not workflows.is_symlink():
        for name in ('staging.yml', 'staging_azure.yml', 'production.yml', 'prod.yml', 'deploy.yml'):
            env = 'staging' if name.startswith('staging') else 'deployed'
            match = re.search(r"""(?m)^[ \t]*(?:NEXT_PUBLIC_BASE_URL|PUBLIC_SITE_URL|SITE_URL):[ \t]*['"]?(https://[^\s'"]+)['"]?[ \t]*$""",
                              text(workflows / name))
            if match:
                yield env, match[1], name
    domain = text(base / 'CNAME').strip()
    if re.fullmatch(r'[a-zA-Z0-9.-]+', domain):
        yield 'deployed', 'https://' + domain + '/', 'CNAME'
    url = read(base / 'package.json').get('homepage')
    if valid(url) and urlsplit(url).hostname not in ('github.com','www.github.com','gitlab.com','www.npmjs.com'):
        env = 'staging' if re.search(r'\b(staging|preview|stage)\b', url.lower()) else 'deployed'
        yield env, url, 'package.json'


def discover(c):
    """Inspect bounded, explicit deployment declarations. Never crawl or execute a repo."""
    result = {}
    paths_by_slug = {item['slug']: roots(c,item) for item in c['apps']}
    counts = Counter(path for paths in paths_by_slug.values() for path in paths)
    for slug, paths in paths_by_slug.items():
        found = {}
        source_path = c.get('sources', {}).get(slug, {}).get('path')
        if source_path:
            manifest = read(Path(source_path))
            if manifest.get('id', manifest.get('slug')) == slug:
                for env in ENVIRONMENTS:
                    url = manifest.get(env + '_url')
                    if valid(url):
                        found[env] = dict(url=url, source='Registered manifest')
        for root in paths:
            base = Path(root)
            if base.is_symlink():
                continue
            for env, url, source in declarations(base, slug, counts[root] > 1):
                if valid(url) and env not in found:
                    found[env] = dict(url=url, source=source)
        if found:
            result[slug] = dict(roots=paths, targets=found)
    return result


def refresh(found):
    path = folder() / 'launch-discovered.json'
    if found != saved(path.name):
        atomic_json(path, found, newline=True)


def options(c, slug):
    existing = tuple(c['metadata'].get('APP_VERSION_OPTIONS', {}).get(slug, ()))
    item = next((a for kind in ('apps','links') for a in c[kind] if a['slug']==slug), None)
    if not item or any(v.get('mode') == 'external' for v in existing):
        return existing
    known = saved('launch-targets.json').get('apps', {}).get(slug, {})
    scan = saved('launch-discovered.json').get(slug, {})
    auto = scan.get('targets', {}) if scan and scan.get('roots') == roots(c,item) else {}
    remote = []
    for env in ENVIRONMENTS:
        key = env + '_url'
        hint = known.get(env) or auto.get(env, {})
        url = item.get(key, hint.get('url'))
        if not valid(url) or url == item['url'] or any(v['endpoint']==url for v in remote):
            continue
        remote.append(dict(id=env, label=env.title(), mode='external', managed=True,
                           endpoint=url, note='' if key in item else hint.get('note') or hint.get('source','')))
    for i, (label, url) in enumerate(known.get('related', {}).items()):
        if valid(url) and all(v['endpoint'] != url for v in remote):
            remote.append(dict(id=f'related-{i}', label=label, endpoint=url, mode='external', related=True))
    if not remote:
        return existing
    local = existing or (dict(id='local', label='Local', mode='local', endpoint=item['url']),)
    return (*local, *remote)
