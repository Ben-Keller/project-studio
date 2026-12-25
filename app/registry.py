"""Local project definitions are data, never executable Python imports."""
import hashlib
import json
import re
from urllib.parse import urlparse
from .paths import catalog_path, directory_path
from .repair import commit_repair, marker_path
from .storage import atomic_bytes, file_lock, json_bytes, read_bytes


def validate(value):
    if not isinstance(value, dict) or value.get('schema_version') != 1:
        raise ValueError('Unsupported catalog schema_version; expected 1')
    seen = set()
    for kind in ('apps', 'links', 'planned'):
        items = value.get(kind, [])
        if not isinstance(items, list):
            raise ValueError(f'{kind} must be a list')
        for item in items:
            slug = item.get('slug', '')
            if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,99}', slug) or slug in seen:
                raise ValueError('Project IDs must be unique lowercase slugs')
            seen.add(slug)
            if not isinstance(item.get('name'), str) or not item['name'].strip():
                raise ValueError(f'{slug}: name is required')
            if 'category' in item and (not isinstance(item['category'], str) or len(item['category']) > 60):
                raise ValueError(f'{slug}: category must be text of at most 60 characters')
            if kind != 'planned':
                url = urlparse(item.get('url', ''))
                if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
                    raise ValueError(f'{slug}: expected an HTTP URL without credentials')
            for process in item.get('processes', []):
                if not isinstance(process.get('command'), str) or not process['command'].strip() or not process.get('repo') or not process.get('name'):
                    raise ValueError(f'{slug}: each process requires name, repo and command')
                if any(type(port) is not int or not 1 <= port <= 65535 for port in process.get('ports', [])):
                    raise ValueError(f'{slug}: invalid port')
    if not isinstance(value.get('metadata', {}), dict):
        raise ValueError('Catalog metadata must be an object')
    return {'schema_version': 1, 'apps': [], 'links': [], 'planned': [], 'metadata': {}, **value}


class Catalog(dict):
    """A mutable working copy carrying the revision captured when it was read."""
    revision = None


def catalog():
    raw = read_bytes(catalog_path())
    if raw is None:
        return Catalog(validate({'schema_version': 1}))
    value = Catalog(validate(json.loads(raw)))
    value.revision = hashlib.sha256(raw).digest()
    return value


def _save(value, repair=None):
    target = catalog_path()
    encoded = json_bytes(validate(value), newline=True)
    with file_lock(target.with_suffix('.lock')):
        if marker_path(directory_path(target.parent.parent)).exists():
            raise ValueError('Interrupted folder repair. Complete a Directory edit before saving the catalog.')
        previous = read_bytes(target)
        revision = hashlib.sha256(previous).digest() if previous is not None else None
        if getattr(value, 'revision', None) != revision:
            raise ValueError('Another writer changed the catalog. Review the latest version.')
        if repair is None:
            atomic_bytes(target, encoded)
        else:
            commit_repair(*repair, target, previous, encoded)
        if isinstance(value, Catalog):
            value.revision = hashlib.sha256(encoded).digest()


def save_catalog(value):
    _save(value)


def save_repair(value, directory, original, data):
    _save(value, (directory, original, json_bytes(data, indent=None)))


def assign_categories(current, assignments):
    """Update only category fields; preserve launch definitions and legacy metadata."""
    if not isinstance(assignments, dict):
        raise ValueError('Expected project category assignments')
    projects = {item['slug']: item for kind in ('apps', 'links', 'planned') for item in current[kind]}
    for slug, label in assignments.items():
        if slug not in projects or not isinstance(label, str) or len(label) > 60:
            raise ValueError('Unknown project or invalid category (maximum 60 characters)')
    for slug, label in assignments.items():
        projects[slug]['category'] = label.strip()
    return current
