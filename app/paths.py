"""Code is immutable; installed application state never lives inside the bundle."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def packaged():
    return bool(getattr(sys, 'frozen', False)) or os.environ.get('PROJECT_STUDIO_PACKAGED') == '1'

def mac_root():
    return Path.home() / 'Library/Application Support/Project Studio'

def state_root():
    override = os.environ.get('PROJECT_STUDIO_DATA_DIR')
    if override:
        path = Path(override).expanduser().resolve()
        if path in (mac_root()/'Tools/profile', mac_root()/'Migration Profile'):
            return mac_root()
        return path
    if packaged() or sys.platform=='darwin':
        return mac_root()
    return ROOT / 'outputs'

def catalog_path(root=None):
    return (root if root is not None else state_root()) / 'private' / 'catalog.json'

def directory_path(root=None):
    return (root if root is not None else state_root()) / 'directory.json'

def inventory_root():
    return state_root() / 'credentials' / 'inventory' if state_root() != ROOT/'outputs' else ROOT / 'data'

def auth_root():
    return state_root() / 'auth' if state_root() != ROOT/'outputs' else Path.home() / '.local/state/project-studio/auth'


def cli_command():
    return [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, str(ROOT/'studio_cli.py')]


def service_command():
    return [sys.executable, 'serve'] if getattr(sys, 'frozen', False) else [sys.executable, str(ROOT/'local_tools_launcher.py')]


def default_port():
    return int(os.environ.get('PROJECT_STUDIO_PORT', '18765' if state_root() == mac_root() else '8765'))


def resolved_command(command):
    import shlex
    if command.startswith('export ') and ' && @studio:' in command:
        prefix, _, tail = command.rpartition(' && @studio:')
        if shlex.split(prefix)[0:1] == ["export"]:
            return prefix+' && '+resolved_command('@studio:'+tail)
    for name in ('spa', 'static'):
        prefix='@studio:'+name+' '
        if command.startswith(prefix):
            return shlex.join(cli_command()+['helper',name])+' '+command[len(prefix):]
    return command
