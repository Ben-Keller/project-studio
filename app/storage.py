"""Private, same-directory file replacement shared by Studio and its CLI."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import tempfile


@contextmanager
def file_lock(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def read_bytes(path):
    """Treat only a missing file as absent. Never follow a linked state file."""
    if path.is_symlink():
        raise ValueError(f'Unexpected linked state file: {path.name}')
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def atomic_bytes(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.writing-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise ValueError(f'Unexpected linked state file: {path.name}')
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def json_bytes(value, *, indent=2, newline=False, sort_keys=False):
    text = json.dumps(value, indent=indent, sort_keys=sort_keys)
    return (text + ('\n' if newline else '')).encode('utf-8')


def atomic_json(path, value, **options):
    atomic_bytes(path, json_bytes(value, **options))
