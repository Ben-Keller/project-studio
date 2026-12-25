"""Inspect Studio launch definitions without executing commands or contacting endpoints."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
from urllib.parse import urlsplit

from . import projects


def _approval(item, record):
    # Match the launcher's approval boundary. projects.verified would also execute
    # runtime binaries, so compare the freshly compiled plan directly instead.
    fresh = projects.plan(record['path'])
    proposed = fresh['item']
    if (fresh['record'] == record and proposed['slug'] == item['slug']
            and proposed['processes'] == item.get('processes', [])
            and proposed['url'] == item['url']
            and proposed['health_url'] == item.get('health_url', item['url'])):
        return None
    before = record.get('dependencies', {})
    after = fresh['record']['dependencies']
    # Only disclose standard dependency filenames. Paths, credentials, hashes,
    # approval tokens and raw command strings must never appear in the report.
    changed = {Path(k).name for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    names = [name for name in projects.DEPENDENCIES if name in changed]
    detail = 'Launch settings changed.'
    if names:
        detail = (', '.join(names[:-1]) + ' and ' if len(names) > 1 else '') + names[-1] + ' changed.'
    return 'fail', 'Review launch approval. ' + detail


def _endpoint(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    try:
        u = urlsplit(value)
        if (u.scheme in ('http', 'https') and u.hostname and u.username is None
                and u.password is None and u.port != 0):
            return u
    except ValueError:
        pass
    return None


def _command(root, command, search):
    """Check literal entry points only. Shell expressions and generated files are opaque."""
    try:
        args = shlex.split(command)
    except ValueError:
        return 'review', 'Check shell quoting in the launch command.'
    if not args:
        return 'fail', 'Missing launch command.'
    if args[0] == 'export' and '&&' in args:
        args = args[args.index('&&') + 1:]
    if '&&' in args:
        args = args[:args.index('&&')]
    while args and (args[0] == 'exec' or re.match(r'^[a-zA-Z_]\w*=', args[0])):
        args.pop(0)
    if not args or any(c in args[0] for c in '$`*?;|{}()'):
        return
    exe = args[0]
    if exe == '@studio:spa':
        directory = args[args.index('--directory') + 1] if '--directory' in args else '.'
        if '$' not in directory and not (root / directory / 'index.html').is_file():
            return 'fail', 'Static site entry page is missing.'
        return
    if exe.startswith('@studio:') or exe in ('set', 'cd', 'source', '.', 'if', 'for', 'while', 'export'):
        return
    if '/' in exe:
        target = root / Path(exe).expanduser()
        if not target.is_file() or not os.access(target, os.X_OK):
            return 'fail', 'Launch executable is missing or lacks execute permission.'
    elif exe in ('node', 'npm', 'pnpm', 'yarn', 'bun', 'uv', 'npx') or re.fullmatch(r'python[0-9.]*', exe):
        if not shutil.which(exe, path=search):
            return 'fail', f'{exe} is unavailable in the launch environment.'
    name = Path(exe).name
    if name == 'open':
        for arg in args[1:]:
            if arg.endswith('.app') and '/' in arg and '$' not in arg and not (root / arg).is_dir():
                return 'fail', 'Desktop application bundle is missing.'
    if name in ('npm', 'pnpm') and len(args) >= 3 and args[1] == 'run':
        package = root / 'package.json'
        if package.is_file() and package.stat().st_size <= 2_000_000:
            scripts = json.loads(package.read_bytes()).get('scripts', {})
            if args[2] not in scripts and '$' not in args[2] and not args[2].startswith('-'):
                return 'fail', 'Configured run script is missing from package.json.'
    if len(args) > 1 and (name in ('node', 'bash', 'sh') or name.startswith('python')):
        script = args[1]
        if (not script.startswith('-') and '$' not in script
                and script.endswith(('.py', '.js', '.mjs', '.cjs', '.ts', '.sh'))
                and not (root / script).is_file()):
            return 'fail', 'Launch script is missing.'


def launch_checks(item, catalog):
    """Return (state, message) findings for one local app or pending registration."""
    slug = item['slug']
    pending = catalog.get('discovered', {}).get(slug)
    record = catalog.get('sources', {}).get(slug) or {}
    findings = []
    try:
        if pending:
            if projects.plan(pending)['item']['slug'] != slug:
                return [('fail', 'The project ID changed in the pending manifest.')]
            return [('review', 'Review the first launch in Studio.')]
        if record:
            mismatch = _approval(item, record)
            if mismatch:
                findings.append(mismatch)
        else:
            findings.append(('review', 'No saved manifest to verify against this launcher.'))
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RuntimeError, IndexError):
        return [('fail', 'Cannot verify the manifest. Check its location, format and dependencies.')]

    processes = item.get('processes', [])
    if not processes:
        return [('fail', 'No launch process configured.')]
    # Only inspect toolchain requirements from a matching, validated record.
    settings = record if not findings else {}
    search = projects.environment(settings.get('toolchain', 'studio'))['PATH']
    for tool, version in settings.get('runtimes', {}).items():
        binary = 'python' + '.'.join(version.split('.')[:2]) if tool == 'python' else 'node'
        if not shutil.which(binary, path=search):
            findings.append(('fail', 'Required runtime is unavailable in the launch environment.'))
    ports = set()
    for process in processes:
        for port in process.get('ports', []):
            if type(port) is not int or not 1 <= port <= 65535:
                findings.append(('fail', 'Invalid process port.'))
            elif port in ports:
                findings.append(('review', 'Multiple processes declare the same port.'))
            else:
                ports.add(port)
        try:
            root = Path(process['repo']).expanduser()
            if not root.is_dir() or not os.access(root, os.R_OK | os.X_OK):
                findings.append(('fail', 'Process working folder is missing or inaccessible.'))
                continue
            issue = _command(root, process.get('command', ''), search)
            if issue:
                findings.append(issue)
        except (OSError, TypeError, ValueError, KeyError, AttributeError, RuntimeError, IndexError):
            findings.append(('fail', 'Cannot read the process configuration or its entry point.'))
    url = _endpoint(item.get('url'))
    if not url or not _endpoint(item.get('health_url') or item.get('url')):
        findings.append(('fail', 'Invalid launch or health URL.'))
    elif (record.get('kind') not in ('desktop', 'script') and url.hostname in ('localhost', '127.0.0.1', '::1')
          and (url.port or (443 if url.scheme == 'https' else 80)) not in ports):
        findings.append(('review', 'The local launch URL uses a port absent from the process list.'))
    return list(dict.fromkeys(findings)) or [('pass', 'Launch configuration verified.')]
