"""Explicit registration and review of launcher commands."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse

from .paths import state_root, catalog_path, mac_root, ROOT, resolved_command
from .registry import catalog, save_catalog, validate

DEPENDENCIES = ('package.json','package-lock.json','pnpm-lock.yaml','yarn.lock','pyproject.toml',
                'requirements.txt','uv.lock','poetry.lock','bun.lock','bun.lockb','Pipfile.lock')
LIMIT = 65536
LOCK = threading.RLock()

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

def tools():
    return Path(os.environ.get('STUDIO_TOOLS') or mac_root()/'Tools').expanduser()

def environment(mode='studio'):
    from studio_cli import child_environment
    env = child_environment({})
    paths = ['/opt/homebrew/bin','/usr/local/bin',env.get('PATH',os.defpath)]
    if mode == 'studio':
        paths.insert(0,str(tools()/'bin'))
        env['STUDIO_TOOLS'] = str(tools())
    env['PATH'] = os.pathsep.join(paths)
    return env

def doctor():
    c = catalog()
    server = state_root()/'launcher-ui/server.url'
    url = server.read_text().strip() if server.exists() else None
    live = False
    if url and re.fullmatch(r'http://127\.0\.0\.1:\d+/?',url):
        import urllib.request
        try:
            with urllib.request.urlopen(url.rstrip('/')+'/healthz',timeout=.4) as r:
                live = json.load(r).get('application')=='project-studio'
        except (OSError,ValueError):
            pass
    return dict(state=str(state_root()),catalog=str(catalog_path()),projects=len(c['apps']),
                service=url if live else None,
                tools={n:shutil.which(n,path=environment()['PATH']) for n in
                       ('node','npm','pnpm','python3.13','python3.11','python3','uv')})

def command(value, env):
    if isinstance(value,list) and value and all(isinstance(x,str) and '\0' not in x for x in value) and value[0]:
        args = value[:]
        if args[0].startswith('~/'):
            args[0] = os.path.expanduser(args[0])
        line = shlex.join(args)
    elif isinstance(value,str) and value.strip() and '\0' not in value:
        line = value
    else:
        raise ValueError('Expected an argument array or explicit shell command')
    if not isinstance(env,dict) or any(not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',k)
        or not isinstance(v,str) or '\0' in v or re.search('PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE_KEY',k,re.I) for k,v in env.items()):
        raise ValueError('Use plain environment values and keep secrets in the Studio vault')
    if env:
        return 'export '+' '.join(shlex.quote(k+'='+v) for k,v in sorted(env.items()))+' && '+line
    return line

def fingerprint(folders):
    result = {}
    for folder in set(folders):
        for p in [folder/n for n in DEPENDENCIES]+[a/'.studio-secrets.json' for a in (folder,*folder.parents)]:
            if p.is_file():
                if p.stat().st_size > 32*1024*1024:
                    raise ValueError('Dependency metadata exceeds 32 MB')
                result[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result

def plan(path):
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise ValueError('Expected a manifest file')
    with path.open('rb') as stream:
        raw = stream.read(LIMIT+1)
    if len(raw)>LIMIT:
        raise ValueError('Manifest exceeds 64 KB')
    m = json.loads(raw)
    if not isinstance(m,dict) or m.get('schema_version',1)!=1:
        raise ValueError('Expected manifest schema version 1')
    slug = m.get('id',m.get('slug'))
    kind = m.get('kind','dev-server' if m.get('processes') or 'id' in m else 'hosted')
    mode = m.get('toolchain','studio')
    if kind not in ('dev-server','static','hosted','desktop','script') or mode not in ('studio','system'):
        raise ValueError('Invalid kind or toolchain')
    versions=m.get('runtimes',{})
    if not isinstance(versions,dict) or not all(k in ('python','node') and isinstance(v,str) and re.fullmatch(r'[0-9]+(?:[.][0-9]+){0,2}',v) for k,v in versions.items()):
        raise ValueError('Use numeric node or python version prefixes')
    base = (path.parent/Path(m.get('root','.')).expanduser()).resolve()
    url = m.get('url','')
    if kind in ('desktop','script') and not url:
        url = 'http://127.0.0.1:1/'
    item = dict(slug=slug,name=m['name'],url=url,note=m.get('description',m.get('note','')),
                health_url=m.get('health_url') or url,processes=[])
    if not isinstance(item['note'],str):
        raise ValueError('Description must be text')
    for key in ('url','health_url'):
        u = urlparse(item[key])
        if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.port==0:
            raise ValueError('Expected HTTP URL without credentials')
    if 'category' in m:
        item['category']=m['category']
    if 'icon' in m:
        icon=m['icon']
        if set(icon)!={'glyph','primary','secondary','accent','motif'} or not all(isinstance(v,str) for v in icon.values()):
            raise ValueError('Expected a Studio icon theme')
        item['icon']=icon
    processes = m.get('processes',[])
    if not isinstance(processes,list):
        raise ValueError('Processes must be an array')
    if not processes and kind=='static':
        port = urlparse(url).port
        if not port or urlparse(url).hostname not in ('127.0.0.1','localhost'):
            raise ValueError('Static sites require a local URL with a port')
        processes=[dict(name='web',ports=[port],command=['@studio:spa','--port',str(port),'--directory',m.get('directory','.')])]
    names=set()
    folders=[base]
    def formatted(value,env):
        if isinstance(value,list) and value and value[0] in ('python','python3'):
            version=versions.get('python','3.13')
            binary='python'+'.'.join(version.split('.')[:2])
            if 'python' in versions or (mode=='studio' and (tools()/'bin'/binary).is_file()):
                value=[binary,*value[1:]]
        return command(value,env)
    for p in processes:
        name=p['name']
        if not isinstance(p.get('ports',[]),list):
            raise ValueError('Ports must be an array')
        if not re.fullmatch(r'[\w -]{1,80}',name) or name.casefold() in names:
            raise ValueError('Use distinct, filename-safe process names')
        names.add(name.casefold())
        cwd=(base/Path(p.get('cwd',p.get('repo','.'))).expanduser()).resolve()
        folders.append(cwd)
        delay=p.get('delay_seconds',0)
        if not isinstance(delay,(int,float)) or not 0<=delay<=3600:
            raise ValueError('Invalid delay')
        line=formatted(p['command'],{**m.get('env',{}),**p.get('env',{})})
        item['processes'].append(dict(name=name,repo=str(cwd),command=line,ports=p.get('ports',[]),delay_seconds=delay))
    if not isinstance(m.get('setup',[]),list) or any(not isinstance(x,list) for x in m.get('setup',[])):
        raise ValueError('Setup must be a list of argument arrays')
    setup=[formatted(x,m.get('env',{})) for x in m.get('setup',[])]
    if kind=='hosted' and (setup or processes):
        raise ValueError('Hosted links cannot execute commands')
    if kind!='hosted' and not processes:
        raise ValueError('A local project requires a process')
    validate({'schema_version':1,'apps':[item]})
    record=dict(runtimes=versions,path=str(path),root=str(base),kind=kind,toolchain=mode,setup=setup,
                dependencies=fingerprint(folders) if processes else {})
    record['approval']=digest([record,item['slug'],item['url'],item['health_url'],item['processes']])
    return dict(item=item,record=record)

def lookup(c,slug):
    return next((x for k in ('apps','links','planned') for x in c[k] if x['slug']==slug),None)

def busy(slug):
    for p in (state_root()/'launchers'/slug).glob('*.pid'):
        try:
            pid=int(p.read_text().strip())
            if pid>0:
                os.kill(pid,0)
                return True
        except (ValueError,OSError):
            pass
    return False

def stage(c, proposal, *, explicit=False):
    """Show an inert card. Registration never grants permission to run code."""
    item, record = proposal['item'], proposal['record']
    slug = item['slug']
    old = lookup(c, slug)
    staged = c.setdefault('discovered', {})
    if old and slug not in staged:
        raise ValueError('Existing project ID. Review the existing registration first.')
    if not explicit and slug in c.get('ignored', {}):
        return
    if any(r['path']==record['path'] and k!=slug for k,r in c.get('sources',{}).items()):
        raise ValueError('Project ID changed. Remove the old registration first.')
    card = dict(slug=slug, name=item['name'], note=item['note'],
                category=(old or {}).get('category',item.get('category','')),
                icon_glyph=item['name'][:2].upper(),icon_primary='#1275cb',
                icon_secondary='#10243a',icon_accent='#72e4dc',icon_motif='network')
    if old==card and staged.get(slug)==record['path']:
        return
    if old:
        c['planned'].remove(old)
    if not old: c.setdefault('added',{})[slug]=time.time_ns()//1_000_000
    c['planned'].append(card)
    staged[slug]=record['path']
    c.get('ignored',{}).pop(slug,None)
    save_catalog(c)

def preview(slug):
    c=catalog()
    path=c.get('discovered',{}).get(slug) or c.get('sources',{}).get(slug,{}).get('path')
    if not path:
        raise ValueError('No manifest for this project.')
    proposal=plan(path)
    if proposal['item']['slug']!=slug:
        raise ValueError('Project ID changed. Check the manifest.')
    return dict(revision=digest(c), pending=[dict(**proposal,reason='First launch' if slug in c.get('discovered',{}) else 'Changed')])

def commit(c,proposal):
    item,record=proposal['item'].copy(),proposal['record']
    slug=item['slug']
    old=lookup(c,slug)
    for key,source in c.get('sources',{}).items():
        if source['path']==record['path'] and key!=slug:
            raise ValueError('Project ID changed. Remove the old registration first.')
    if not old: c.setdefault('added',{})[slug]=time.time_ns()//1_000_000
    prior=c.get('sources',{}).get(slug,{})
    if old and prior.get('approval')!=record['approval'] and busy(slug):
        raise ValueError('Stop this project before replacing its launch settings')
    if old:
        for k in ('category','icon','deployed_url','staging_url'):
            if k in old:
                item[k]=old[k]
    group='apps'
    if record['kind']=='hosted':
        group='links'
        theme=item.get('icon',dict(glyph='↗',primary='#1275cb',secondary='#10243a',accent='#72e4dc',motif='network'))
        item={k:item[k] for k in ('name','slug','url','note','category') if k in item}
        item.update({'icon_'+k:v for k,v in theme.items()})
    for key in ('apps','links','planned'):
        if old in c[key]:
            if key==group:
                c[key][c[key].index(old)]=item
            else:
                c[key].remove(old)
    if item not in c[group]:
        c[group].append(item)
    c.get('discovered',{}).pop(slug,None)
    c.setdefault('sources',{})[slug]=record
    c.get('dismissed',{}).pop(record['path'],None)
    c.get('ignored',{}).pop(slug,None)
    save_catalog(c)

def remove(c,slug):
    c.get('added',{}).pop(slug,None)
    old=lookup(c,slug)
    if not old:
        raise ValueError('Unknown project')
    if busy(slug):
        raise ValueError('Stop this project before removing it')
    for k in ('apps','links','planned'):
        if old in c[k]:
            c[k].remove(old)
    c.get('discovered',{}).pop(slug,None)
    c.get('sources',{}).pop(slug,None)
    c.setdefault('ignored',{})[slug]=True
    save_catalog(c)

def verified(slug):
    c=catalog()
    if slug in c.get('discovered',{}):
        raise ValueError('Use the card to start this project for the first time.')
    record=c.get('sources',{}).get(slug)
    if record:
        try:
            fresh=plan(record['path'])
            saved=lookup(c,slug)
            if fresh['record']!=record or fresh['item']['processes']!=saved.get('processes',[]) or fresh['item']['url']!=saved['url'] or fresh['item']['health_url']!=saved.get('health_url',saved['url']):
                raise ValueError('Launch configuration changed')
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError) as exc:
            raise ValueError('Review this project in Studio before running it') from exc
        for tool,version in record.get('runtimes',{}).items():
            name='python'+'.'.join(version.split('.')[:2]) if tool=='python' else 'node'
            env=environment(record['toolchain'])
            binary=shutil.which(name,path=env['PATH'])
            if not binary:
                raise ValueError(f'Missing {tool} {version}')
            try:
                found=subprocess.check_output([binary,'--version'],env=env,timeout=5,text=True,stderr=subprocess.STDOUT).strip().split()[-1].lstrip('v')
            except (OSError,subprocess.SubprocessError,IndexError) as exc:
                raise ValueError(f'Cannot verify {tool}') from exc
            if found!=version and not found.startswith(version+'.'):
                raise ValueError(f'Expected {tool} {version}, found {found}')
    return record or {}

_setup_active=set()

def setup(slug,approval):
    with LOCK:
        if slug in _setup_active:
            raise ValueError('Setup is already running.')
        _setup_active.add(slug)
    try:
        _run_setup(slug,approval)
    finally:
        with LOCK:
            _setup_active.discard(slug)

def prepare_launch(slug):
    record=verified(slug)
    if slug in _setup_active:
        raise ValueError('Setup is still running.')
    if record.get('setup'):
        root=Path(record['root'])
        # Only recover a previously authorized, clean npm install in an empty checkout.
        if (not (root/'node_modules').exists() and (root/'package-lock.json').is_file()
                and len(record['setup'])==1 and record['setup'][0].split(' && ')[-1]=='npm ci'):
            setup(slug,record['approval'])
            record=verified(slug)
    return record

def _run_setup(slug,approval):
    record=verified(slug)
    if busy(slug):
        raise ValueError('Stop this project before running setup')
    if not record.get('setup') or record['approval']!=approval:
        raise ValueError('Review setup again')
    log=state_root()/'launchers'/slug/'setup.log'
    log.parent.mkdir(parents=True,exist_ok=True)
    with log.open('a') as stream:
        for cmd in record['setup']:
            subprocess.run(['/bin/bash','-c',resolved_command(cmd)],cwd=record['root'],
                           env=environment(record['toolchain']),stdout=stream,stderr=subprocess.STDOUT,
                           timeout=900,check=True)

def report(selected=None):
    c=catalog()
    pending,missing,errors,managed=[],[],[],[]
    for kind in ('apps','links','planned'):
        for item in c[kind]:
            slug=item['slug']
            if selected and slug!=selected: continue
            source=c.get('sources',{}).get(slug)
            managed.append(dict(slug=slug,name=item['name'],source=source))
            if not source: continue
            try:
                proposal=plan(source['path'])
                if proposal['item']['slug']!=slug: raise ValueError('Project ID changed')
                if proposal['record']['approval']!=source['approval']:
                    pending.append(dict(**proposal,reason='Changed',previous=source['path']))
            except (OSError,ValueError,KeyError) as exc:
                missing.append(slug)
                errors.append(f'{slug} · {exc}')
    return dict(revision=digest(c),managed=managed,pending=pending,missing=missing,errors=errors)

def set_deployment(c, slug, url, environment='deployed'):
    """An explicit removal also hides a saved or discovered suggestion."""
    from . import deployments
    item = next((app for app in c['apps'] if app['slug'] == slug), None)
    if not item or not isinstance(url, str) or environment not in deployments.ENVIRONMENTS:
        raise ValueError('Choose a registered local app and environment.')
    url = url.strip()
    key = environment + '_url'
    if url:
        if not deployments.valid(url):
            raise ValueError('Use a public HTTPS address without credentials, query parameters or fragments.')
        if any(v['endpoint'] == url and v['id'] != environment for v in deployments.options(c, slug)):
            raise ValueError('That address is already linked to another destination.')
        item[key] = url
    else:
        item.pop(key, None)
        if any(v['id'] == environment for v in deployments.options(c, slug)):
            item[key] = ''
    save_catalog(c)


def change(data):
    with LOCK:
        c=catalog()
        if data['revision']!=digest(c):
            raise ValueError('Registry changed. Refresh to review the current version.')
        action=data['action']
        if action=='deployment':
            set_deployment(c, data['slug'], data['url'], data.get('environment','deployed'))
            return digest(c)
        elif action=='remove':
            remove(c,data['slug'])
        elif action=='approve':
            slug=data['slug']
            path=c.get('discovered',{}).get(slug) or c.get('sources',{}).get(slug,{}).get('path')
            if not lookup(c,slug) or not path or path!=data['path']:
                raise ValueError('Review a registered app first.')
            proposal=plan(path)
            if proposal['item']['slug']!=slug or proposal['record']['approval']!=data['approval']:
                raise ValueError('Manifest changed. Review the new commands.')
            commit(c,proposal)
        else:
            raise ValueError('Unknown action')
