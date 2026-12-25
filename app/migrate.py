"""Convert existing trusted cards without executing them or replacing project files."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import shlex
from .projects import plan, digest
from .registry import catalog, save_catalog, validate
from .paths import ROOT, catalog_path, mac_root

def identity(c):
    validate(c)
    return {p['slug']:tuple((x['name'],x.get('ports',[])) for x in p.get('processes',[]))
            for group in ('apps','links','planned') for p in c[group]}

def audit(c):
    reference=identity(c)
    results=[]
    for base in (mac_root()/'Tools/profile',mac_root()/'Migration Profile',ROOT/'outputs'):
        path=base/'private/catalog.json'
        if path.is_file() and path!=catalog_path():
            other=json.loads(path.read_text())
            ids=identity(other)
            results.append(dict(path=str(path),extra=sorted(ids.keys()-reference.keys()),
                                missing=sorted(reference.keys()-ids.keys()),
                                changed=sorted(k for k in ids.keys() & reference.keys() if ids[k]!=reference[k])))
    return results

def definitions(c):
    counts=Counter(x['processes'][0]['repo'] for x in c['apps'] if x.get('processes'))
    prefix=('export STUDIO_TOOLS="$HOME/Library/Application Support/Project Studio/Tools" '
            'NEXT_TELEMETRY_DISABLED=1 ASTRO_TELEMETRY_DISABLED=1 PYTHONDONTWRITEBYTECODE=1; '
            'export PATH="$STUDIO_TOOLS/bin:$PATH"; ')
    for old in c['apps']:
        if old['slug'] in c.get('sources',{}) or not old.get('processes'):
            continue
        repo=old['processes'][0]['repo']
        root=Path(repo).expanduser().resolve()
        filename='project-studio.json' if counts[repo]==1 else 'project-studio.'+old['slug']+'.json'
        manifest=deepcopy(old)
        manifest.update(schema_version=1,id=manifest.pop('slug'),kind='dev-server',toolchain='studio')
        for process in manifest['processes']:
            process['cwd']=os.path.relpath(Path(process.pop('repo')).expanduser(),root)
            cmd=process['command']
            if cmd.startswith(prefix):
                cmd=cmd[len(prefix):]
                process['env']=dict(NEXT_TELEMETRY_DISABLED='1',ASTRO_TELEMETRY_DISABLED='1',PYTHONDONTWRITEBYTECODE='1')
                for name,file in [('spa','spa_static_server.py'),('static','static_site_server.py')]:
                    helper='python3 '+shlex.quote(str(ROOT/file))+' '
                    if cmd.startswith(helper):
                        cmd='@studio:'+name+' '+cmd[len(helper):]
                process['command']=cmd
        yield root/filename,manifest

def migrate(apply=False):
    c=catalog()
    before=identity(c)
    result=dict(ready=[],skipped=[],catalogs=audit(c))
    created=[]
    try:
        for path,m in definitions(c):
            if not path.parent.is_dir() or path.exists() or path.is_symlink():
                result['skipped'].append(str(path))
                continue
            result['ready'].append(str(path))
            if not apply:
                continue
            data=json.dumps(m,indent=2)+'\n'
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as stream:
                stream.write(data)
            created.append((path,data))
            proposal=plan(path)
            if json.loads(path.read_text())!=m:
                raise ValueError('Manifest changed during migration')
            slug=m['id']
            index=next(i for i,x in enumerate(c['apps']) if x['slug']==slug)
            c['apps'][index]=proposal['item']
            c.setdefault('sources',{})[slug]=proposal['record']
        if created:
            if before!=identity(c):
                raise ValueError('Migration changed project IDs, processes or ports')
            target=catalog_path()
            raw=target.read_bytes()
            backup=target.with_name('before-manifests-'+digest(json.loads(raw))[:16]+'.json')
            if not backup.exists():
                with os.fdopen(os.open(backup,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as stream:
                    stream.write(raw)
            if backup.read_bytes()!=raw:
                raise ValueError('Backup verification failed')
            result['backup']=str(backup)
            save_catalog(c)
    except BaseException:
        for path,data in created:
            if path.is_file() and path.read_text()==data:
                path.unlink()
        raise
    return result
