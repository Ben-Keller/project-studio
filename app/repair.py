"""Coordinate directory.json and private/catalog.json for a verified folder move.

Directory editors take the directory lock before the catalog lock. The catalog
replacement is the commit point. The marker holds the old Directory bytes and
file fingerprints. Recovery destinations come from the workspace paths.
"""
import hashlib
import json

from .paths import catalog_path, directory_path
from .storage import atomic_bytes, atomic_json, file_lock, read_bytes


def marker_path(directory):
    return catalog_path(directory.parent).with_name('directory-repair.json')


def _digest(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _pending_view(directory, target, *, recover):
    """Called under the catalog lock. Reject changes outside the recorded pair."""
    marker = marker_path(directory)
    raw = read_bytes(marker)
    current = read_bytes(directory)
    if raw is None:
        return current
    error = 'Interrupted folder repair. Review the catalog, Directory and private/directory-repair.json.'
    try:
        record = json.loads(raw)
        original = record['original'].encode('utf-8')
        if _digest(original) != record['before']:
            raise ValueError(error)
        pair = (_digest(read_bytes(target)), _digest(current))
        if pair == (record['catalog_before'], record['after']):
            # Directory was replaced but the catalog was never committed.
            current = original
            if recover:
                atomic_bytes(directory, original)
        elif pair not in ((record['catalog_before'], record['before']),
                          (record['catalog_after'], record['after'])):
            raise ValueError(error)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError(error) from exc
    if recover:
        marker.unlink()
    return current


def directory_bytes(directory):
    raw = read_bytes(directory)
    if not marker_path(directory).exists():
        return raw
    target = catalog_path(directory.parent)
    with file_lock(target.with_suffix('.lock')):
        return _pending_view(directory, target, recover=False)


def recover_repair(directory):
    """Finish recovery at the next edit. Ordinary reads leave recovery data intact."""
    if marker_path(directory).exists():
        target = catalog_path(directory.parent)
        with file_lock(target.with_suffix('.lock')):
            _pending_view(directory, target, recover=True)


def commit_repair(directory, original, updated, target, old_catalog, new_catalog):
    """Caller holds both locks and has verified the catalog revision."""
    if directory != directory_path(target.parent.parent) or original is None:
        raise ValueError('Folder repair requires the same workspace.')
    if original != read_bytes(directory):
        raise ValueError('Directory changed. Review the latest version.')
    marker = marker_path(directory)
    if marker.exists() or marker.is_symlink():
        raise ValueError('An earlier folder repair needs review.')
    if old_catalog == new_catalog:
        raise ValueError('Folder repair requires a changed registration.')
    atomic_json(marker, dict(original=original.decode('utf-8'), before=_digest(original),
                             after=_digest(updated), catalog_before=_digest(old_catalog),
                             catalog_after=_digest(new_catalog)))
    try:
        atomic_bytes(directory, updated)
        atomic_bytes(target, new_catalog)
    except Exception:
        # If rollback itself fails, keep the marker for the next edit.
        _pending_view(directory, target, recover=True)
        raise
    marker.unlink()
