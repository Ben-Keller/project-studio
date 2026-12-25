"""Portable workspace copies: no sessions, live processes, secrets or executable UI."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
import tempfile
from .registry import validate
from .storage import atomic_json, read_bytes
from .repair import marker_path
from .paths import catalog_path, directory_path, state_root, mac_root

MEDIA = ('icons', 'photos', 'screenshots', 'portfolio-screenshots', 'docs', 'videos')
PREFERENCE_KEYS = frozenset(('projectStudioPinnedTools', 'projectStudioActivityGroups',
    'projectStudioManualOrder', 'projectStudioCompletionScores', 'projectStudioRenamedTools',
    'projectStudioSelectedVersions', 'projectStudioLastOpened', 'projectStudioPortfolioSettings', 'projectStudioMode',
    'studioCardLayout'))


def project_media_root():
    if state_root() != mac_root():
        return state_root() / 'Project Media'
    return Path.home() / 'Documents' / 'Project Studio' / 'Project Media'


def preview_root():
    # An isolated workspace already owns its gallery. Never fall back to Documents.
    root = state_root()
    return root / 'private' / 'gallery-cache' if root == mac_root() else root / 'Project Media'


def portfolio_copy(metadata, *, root=None):
    """Private, reusable copy supplies missing fields. Existing catalog text wins."""
    from .deployments import presentation
    result = presentation(metadata)
    source = (root or project_media_root()) / 'portfolio.json'
    try:
        if source.resolve() != source or not source.is_file() or source.stat().st_size > 2_000_000:
            return result
        defaults = json.loads(source.read_bytes())
        if isinstance(defaults, dict):
            for slug, fields in defaults.items():
                if not isinstance(fields, dict):
                    continue
                entry = dict(result.get(slug, {}))
                for key in ('headline', 'description', 'role', 'summary'):
                    value = fields.get(key)
                    if not entry.get(key) and isinstance(value, str) and value.strip():
                        entry[key] = value.strip()
                if entry:
                    result[slug] = entry
    except (OSError, RuntimeError, ValueError):
        pass
    return result


def preferences(root):
    path = root / 'preferences.json'
    raw = read_bytes(path)
    return json.loads(raw) if raw is not None else {}


def save_preferences(root, values):
    if not isinstance(values, dict) or any(k not in PREFERENCE_KEYS or not isinstance(v, str) for k, v in values.items()):
        raise ValueError('Expected supported preference keys with string values')
    if len(json.dumps(values).encode()) > 2_000_000:
        raise ValueError('Preferences exceed 2 MB')
    atomic_json(root / 'preferences.json', values)


def workspace_sources(source, checkout=False):
    state = source / 'outputs' if checkout else source
    pairs = [(state/'private/catalog.json', Path('private/catalog.json')),
             (state/'preferences.json', Path('preferences.json')),
             (state/'credentials', Path('credentials'))]
    for name in ('directory.json','private/deliverables.json','private/artifacts','private/handoffs','private/profile-reviews.json'):
        pairs.append((state/name,Path(name)))
    targets = state / ('deployment-review' if checkout else 'private') / 'launch-targets.json'
    pairs.append((targets, Path('private/launch-targets.json')))
    for origin,_ in pairs:
        if origin.resolve()!=origin:
            raise ValueError(f'Symbolic links are not portable: {origin}')
    if checkout:
        pairs.append((source/'data', Path('credentials/inventory')))
        pairs.extend((source/'assets'/name, Path('media')/name) for name in MEDIA)
    else:
        pairs.append((state/'media', Path('media')))
    return [(a,b) for a,b in pairs if a.exists()]


def fingerprint(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file() and p.name != 'workspace-receipt.json'}


def _workspace_versions(state):
    """Catch a repair or other edit spanning the copy of related files."""
    directory = directory_path(state)
    versions = []
    for path in (catalog_path(state), directory, state / 'preferences.json'):
        try:
            info = path.lstat()
        except FileNotFoundError:
            versions.append(None)
        else:
            versions.append((info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size))
    if marker_path(directory).exists():
        raise ValueError('Pending folder repair. Resolve the Directory edit before copying.')
    return versions


def copy_workspace(source, destination, *, checkout=False, apply=False):
    source, destination = source.resolve(), destination.resolve()
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError('Source and destination must be separate, non-nested folders')
    state = source / "outputs" if checkout else source
    versions = _workspace_versions(state)
    pairs = workspace_sources(source, checkout)
    catalog_file = next((a for a,b in pairs if str(b)=='private/catalog.json'), None)
    if catalog_file is None:
        raise ValueError('No portable project catalog found')
    validate(json.loads(catalog_file.read_text()))
    plan = [{'from':str(a),'to':str(destination/b)} for a,b in pairs]
    if not apply: return plan
    if destination.exists():
        raise ValueError('Destination must not exist; choose a new folder to preserve existing work')
    receipt = source/'workspace-receipt.json'
    if receipt.exists() and json.loads(receipt.read_text())['sha256'] != fingerprint(source):
        raise ValueError('Backup checksum verification failed; nothing imported')
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.studio-import-', dir=destination.parent))
    try:
        for origin, relative in pairs:
            paths = [origin] + (list(origin.rglob('*')) if origin.is_dir() else [])
            if any(p.is_symlink() for p in paths):
                raise ValueError(f'Symbolic links are not portable: {origin}')
            target = stage/relative; target.parent.mkdir(parents=True, exist_ok=True)
            if origin.is_dir(): shutil.copytree(origin,target,dirs_exist_ok=True)
            else: shutil.copy2(origin,target)
            for p in paths:
                if p.is_file():
                    copied = target/p.relative_to(origin) if origin.is_dir() else target
                    if hashlib.sha256(p.read_bytes()).digest()!=hashlib.sha256(copied.read_bytes()).digest():
                        raise ValueError('Source changed during migration; retry with Studio closed')
        value=json.loads((stage/'private/catalog.json').read_text());value.pop('recording_profiles',None)
        if checkout:
            for item in value.get('apps',[]):
                for process in item.get('processes',[]):
                    command=shlex.split(process['command'])
                    if len(command)>1 and Path(command[1]).parent.resolve()==source and not any(token in command for token in ('&&','||','|',';','>','>>')):
                        helper={'spa_static_server.py':'spa','static_site_server.py':'static'}.get(Path(command[1]).name)
                        if helper:process['command']='@studio:'+helper+' '+shlex.join(command[2:])
        atomic_json(stage/'private/catalog.json',value)
        atomic_json(stage/'workspace-receipt.json', {'sha256':fingerprint(stage), 'source':str(source),
            'excluded':['authentication sessions','running processes','Keychain secrets','browser profiles']})
        if _workspace_versions(state) != versions:
            raise ValueError('Source changed during migration; retry with Studio closed')
        os.rename(stage,destination)
    finally:
        if stage.exists():shutil.rmtree(stage)
    return plan


def record_backup(destination):
    """Record only a timestamp and file count after the verified copy succeeds."""
    from datetime import datetime, timezone
    receipt = json.loads((destination / 'workspace-receipt.json').read_bytes())
    file = state_root() / 'private' / 'last-backup.json'
    if file.resolve() != file:
        raise ValueError('Unexpected receipt location')
    atomic_json(file, dict(checked=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                           files=len(receipt['sha256'])))
