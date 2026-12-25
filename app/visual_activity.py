"""On-demand local UI change detection. No Git processes or background service."""
import hashlib
import os
from pathlib import Path
import re

UI = set('src app apps frontend web webapp client renderer ui assets public static templates css js img images fonts pages components styles content messages dashboard-app packages shared v2'.split())
SKIP = set('node_modules __pycache__ vendor tests test e2e fixtures coverage build dist target out outputs output screenshots test-results docs backend server api'.split())
EXT = set('html htm css scss sass less svg js jsx ts tsx mjs vue svelte astro swift xib storyboard png jpg jpeg webp avif gif woff woff2 ttf mdx jinja jinja2 hbs'.split())


def snapshot(folder, item):
    """Hash names, sizes and modification times by scope, never app file contents."""
    roots = sorted({Path(p['repo']).expanduser() for p in item.get('processes', [])})
    if not roots:
        raise ValueError('No local app folder')
    guide = folder/'SHOTS.md'
    if guide.is_symlink() or folder.is_symlink():
        raise ValueError('Linked guide')
    text = guide.read_text()
    scopes = re.findall(r'^Watch: (.+)$', text, re.M)
    if any(Path(s).is_absolute() or '..' in Path(s).parts or not s.strip() for s in scopes):
        raise ValueError('Use relative Watch paths')
    groups = {}
    budget = 30000
    for i, root in enumerate(roots):
        if not root.is_absolute() or root.is_symlink() or not root.is_dir():
            raise ValueError('App folder unavailable')
        start = budget

        def visit(path, scope, depth):
            nonlocal budget
            if depth > 24:
                raise ValueError('Narrow Watch paths')
            with os.scandir(path) as entries:
                for entry in entries:
                    budget -= 1
                    if budget < 0:
                        raise ValueError('Narrow Watch paths')
                    name = entry.name
                    if name.startswith('.') or name in SKIP or entry.is_symlink():
                        continue
                    if entry.is_dir():
                        if depth or scopes or name in UI:
                            visit(entry.path, scope or name, depth+1)
                        continue
                    ext = name.rsplit('.', 1)[-1].lower()
                    if (ext not in EXT and not (ext=='py' and (scopes or re.search(r'ui|view|dashboard|app\.py', name)))
                        and not (ext in ('json','md') and scope in ('content','messages','locales','i18n'))):
                        continue
                    if name.endswith(('.d.ts','.test.ts','.spec.ts','.test.tsx','.spec.tsx')) or '.config.' in name:
                        continue
                    stat = entry.stat(follow_symlinks=False)
                    key = (str(i+1)+'/' if len(roots)>1 else '') + (scope or 'root files')
                    groups.setdefault(key, []).append((os.path.relpath(entry.path,root),stat.st_size,stat.st_mtime_ns))
        for scope in scopes or ['']:
            path = root/scope
            if path.resolve() != root.resolve()/scope:
                raise ValueError('Linked Watch path')
            visit(path, scope, 0)
        if start == budget:
            raise ValueError('Empty app folder')
    if not groups:
        raise ValueError('No UI files found. Check Watch paths')
    return {k:hashlib.sha256(repr(sorted(v)).encode()).hexdigest() for k,v in sorted(groups.items())}


def status(folder, item, meta):
    if not item.get('processes'):
        return 'manual', 'No local launch folder'
    if not meta:
        return 'review', 'Missing media set'
    try:
        current = snapshot(folder,item)
    except (OSError,RuntimeError,KeyError,TypeError,ValueError) as exc:
        return 'manual', str(exc) if type(exc) is ValueError else 'Cannot inspect local UI files'
    prior = meta.get('activity')
    if not isinstance(prior,dict) or not prior:
        return 'review', 'No visual baseline'
    changed = sorted(k for k in current.keys() | prior.keys() if current.get(k)!=prior.get(k))
    if changed:
        return 'review', 'UI activity in '+', '.join(changed[:5])
    return 'unchanged', 'No UI activity since baseline'
