"""Local Documents directory. No remote fetches, shell execution or file content indexing."""
from contextlib import contextmanager
import ctypes
import hashlib, json, os, plistlib, re, subprocess, threading, time
from pathlib import Path
import struct
import sys
from .paths import directory_path
from .registry import catalog, save_repair
from .repair import directory_bytes, recover_repair
from .storage import atomic_json, file_lock

ROOT=Path.home()/'Documents'
STATE = directory_path()
LOCK=threading.Lock()
TAG='com.apple.metadata:_kMDItemUserTags'
COLORS={'Studio':3,'GitHub':4,'Active':2,'Review':6,'Archive':1}
INDEX={}
def inside(p):
    return p!=ROOT and ROOT in p.parents and p.is_dir() and p.resolve()==p and p.stat().st_uid==os.getuid()

# Darwin's st_dev can change when a volume is remounted. Ask the filesystem for
# its persistent volume UUID, using ATTR_VOL_INFO | ATTR_VOL_UUID from sys/attr.h.
_GETATTRLIST = getattr(ctypes.CDLL(None), 'getattrlist', None) if sys.platform == 'darwin' else None
_VOLUME_ATTRS = struct.pack('=HHIIIII', 5, 0, 0, 0x80040000, 0, 0, 0)
_VOLUME_RESULT = struct.Struct('=I16s')

def _volume_uuid(p):
    if _GETATTRLIST is None:
        return None
    result = ctypes.create_string_buffer(_VOLUME_RESULT.size)
    if _GETATTRLIST(os.fsencode(p), _VOLUME_ATTRS, result, len(result), 0):
        return None
    length, uuid = _VOLUME_RESULT.unpack(result.raw)
    return uuid.hex() if length == len(result) and any(uuid) else None

def legacy_ident(p):
    st=p.stat()
    return f'{st.st_dev}-{st.st_ino}'

def ident(p):
    volume = _volume_uuid(p)
    return f'vol-{volume}-{p.stat().st_ino}' if volume else legacy_ident(p)

def matches_ident(p, saved):
    """Legacy identities still require both fields. Only rebind can accept a changed ID."""
    if not isinstance(saved, str):
        return False
    return saved == (ident(p) if saved.startswith('vol-') else legacy_ident(p))

SLOTS = threading.BoundedSemaphore(2)


def gitdir(p):
    g = p/'.git'
    if g.is_symlink():
        return False
    if g.is_file() and g.stat().st_size < 4096:
        value = g.read_text(errors='replace').strip()
        if not value.startswith('gitdir: '):
            return False
        g = (p/value[8:]).resolve()
        if ROOT not in g.parents or '.git' not in g.parts:
            return False
    return g.is_dir() and (g/'HEAD').is_file() and not (g/'HEAD').is_symlink() and not (g/'config').is_symlink()

def git(p,*args,timeout=3):
    try:
        result=subprocess.run(['/usr/bin/git','--no-optional-locks','-c','core.fsmonitor=false',
            '-c','core.hooksPath=/dev/null','-c','core.untrackedCache=false','-C',str(p),*args],
            env={'PATH':'/usr/bin:/bin','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null',
                 'GIT_TERMINAL_PROMPT':'0','GIT_ALLOW_PROTOCOL':'','GIT_NO_LAZY_FETCH':'1','LC_ALL':'C'},
            capture_output=True,timeout=timeout)
        if not result.returncode:
            return result.stdout.decode(errors='replace').rstrip()
    except (OSError,subprocess.TimeoutExpired):
        pass

def safe_url(origin):
    m=re.fullmatch(r'(?:https://(?:[^/@\s]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+)/?',origin,re.I|re.ASCII)
    if m and not any(k in {'.','..',''} for k in m[1].removesuffix('.git').split('/')):
        return 'https://github.com/'+m[1].removesuffix('.git')
    return ''

def github(p, name='origin'):
    if not re.fullmatch(r'[\w][\w.-]*',name):
        return ''
    return safe_url(git(p,'config','--local','--no-includes','--get',f'remote.{name}.url') or '')

def status(p,launchers=(),slow=False):
    unknown=dict(working='Unknown',committed='Unknown',remote='Unknown',changes=None,github='')
    if not SLOTS.acquire(timeout=.25):
        return unknown
    try:
        # Never run repository-provided clean filters or follow external configuration.
        cfg=git(p,'config','--local','--no-includes','--name-only','--list')
        if cfg is None or re.search(r'^(filter\.|include(?:if)?\.)',cfg,re.M|re.I):
            return unknown
        raw=git(p,'status','--porcelain=v2','--branch','-z','--untracked-files=normal','--ignore-submodules=none',timeout=20 if slow else 3)
        if not raw:
            return unknown
        launcher_count=0
        meta={}
        counts=dict(conflicts=0,staged=0,modified=0,untracked=0)
        items=iter(raw.split('\0'))
        for row in items:
            if row.startswith('# branch.'):
                key,_,val=row[9:].partition(' ')
                meta[key]=val
            elif row.startswith(('1 ','2 ')):
                counts['staged']+=row[2]!='.'
                counts['modified']+=row[3]!='.'
                if row[0]=='2':next(items,None)
            elif row.startswith('u '):counts['conflicts']+=1
            elif row.startswith('? '):
                if str(p/row[2:]) in launchers:
                    launcher_count+=1
                else:
                    counts['untracked']+=1
        branch=meta.get('head','Unknown')
        oid=meta.get('oid','')
        committed=branch+' · '+('No commits' if oid=='(initial)' else oid[:9])
        up=meta.get('upstream')
        names=git(p,'remote')
        remote='Unknown'
        url=''
        if names is not None:
            names=names.splitlines()
            name=next((n for n in names if (up or '').startswith(n+'/')), 'origin' if 'origin' in names else next(iter(names),''))
            url=github(p,name)
            if not names:
                remote='Local only'
            else:
                remote=(url.removeprefix('https://github.com/') or 'Other remote')+' · '
                if up:
                    ab=meta.get('ab','').split()
                    remote+=up+' · '+(f'{ab[0][1:]} ahead, {ab[1][1:]} behind (cached)' if len(ab)==2 else 'upstream unavailable')
                    if len(ab)==2 and ab[0]!='+0' and ab[1]!='-0' and re.fullmatch(r'[a-zA-Z0-9_./-]+',up) and not up.startswith('-'):
                        if not git(p,'merge-base','HEAD',up):
                            remote+=' · No verified common ancestor. Hold sync.'
                else:remote+='no upstream'
        working=', '.join(f'{n} {k}' for k,n in counts.items() if n) or 'Clean'
        if launcher_count:
            detail=f'{launcher_count} untracked Studio launcher'+('s' if launcher_count!=1 else '')
            working=(working+', '+detail) if any(counts.values()) else detail+' only'
        return dict(branch=branch,working=working,launchers=launcher_count,changes=sum(counts.values()),committed=committed,remote=remote,github=url)
    finally:
        SLOTS.release()

def gettags(p):
    result=subprocess.run(['/usr/bin/xattr','-px',TAG,str(p)],capture_output=True)
    if not result.returncode:
        tags=plistlib.loads(bytes.fromhex(result.stdout.decode()))
        if not isinstance(tags,list) or not all(isinstance(x,str) for x in tags):raise ValueError('Invalid tags')
        return tags
    if b'No such xattr' not in result.stderr:raise OSError('Cannot read tags')
    return []
def tag(p,add,remove=()):
    if not inside(p):raise ValueError('Invalid tag destination')
    original=gettags(p)
    updated=[x for x in original if x.split('\n')[0] not in remove]
    added=[]
    for name in sorted(add):
        if name not in {x.split('\n')[0] for x in updated}:
            updated.append(name+'\n'+str(COLORS[name]));added.append(name)
    if updated!=original:
        data=plistlib.dumps(updated,fmt=plistlib.FMT_BINARY).hex()
        subprocess.run(['/usr/bin/xattr','-wx',TAG,data,str(p)],capture_output=True,check=True)
        if gettags(p)!=updated:raise OSError('Cannot verify tags')
    return added
def group(p):
    parts=p.relative_to(ROOT).parts
    if parts[0]=='Recordi':return ROOT/'Recordi'/'Source'
    if parts[0] in {'UNDP','Chaski','Documentary','Personal','Research'} and len(parts)>1:return ROOT/parts[0]/parts[1]
    return ROOT/parts[0]


def read_state():
    raw = directory_bytes(STATE)
    return json.loads(raw) if raw is not None else {}


def write_state(data):
    atomic_json(STATE, data, indent=None)


ADMIN=Path.home()/'Personal'/'Work administration'
REGISTER=ADMIN/'Work Register.xlsx'

def identities(data,apps):
    """Only private records and registered process paths can select working copies."""
    records=dict(data.get('projects',{}))
    for app in apps:
        for proc in app.get('processes',[]):
            p=Path(proc['repo'])
            if ROOT not in p.parents:continue
            rel=str(p.relative_to(ROOT))
            code=next((key for key,r in records.items() if rel in [r['path'],*r.get('members',[])]),None)
            if code is None:
                code=app['slug'].upper()
                if code in records:continue
                records[code]=dict(path=rel,title=app['name'],
                                   id=data.get('paths',{}).get(str(p)))
            r=records[code]
            records[code]=dict(r,apps=sorted(set(r.get('apps',[]))|{app['slug']}))
    return records

def locations(code,record):
    if not re.fullmatch('[a-zA-Z0-9_-]+',code):raise ValueError('Invalid project code')
    working=ROOT/record['path']
    folder=ROOT/record.get('folder',record['path'])
    if not inside(folder) or not inside(working) or (working!=folder and folder not in working.parents):
        raise ValueError('Working folder unavailable')
    if record.get('id') and not matches_ident(working,record['id']):
        raise ValueError('Working copy changed. Review its location.')
    base=ADMIN/code if any((q/'.git').exists() for q in (folder,*folder.parents)) else folder
    return working,folder,base/'Deliverables'

def register_folder(code, path, title, organization, *, member=False, expected_id=None):
    """Register a folder without creating an app, adopting a copy or running code."""
    if not inside(path) or not re.fullmatch('[A-Z0-9][A-Z0-9_-]{0,39}', code, re.ASCII | (re.I if member else 0)):
        raise ValueError('Choose a short project code and an existing folder in Documents')
    relative = str(path.relative_to(ROOT))
    with editing():
        before = read_state()
        apps = catalog()['apps']
        records = identities(before, apps)
        for key, record in records.items():
            copies = record.get('copies', {})
            if (relative in (record['path'], record.get('folder'), *record.get('members', []))
                    or any(ROOT / copy in (path, *path.parents) for copy in copies)):
                raise ValueError('Folder already assigned or reserved as a copy')
        projects = dict(before.get('projects', {}))
        saved = dict(before.get('paths', {}))
        if str(path) in saved and not matches_ident(path, saved[str(path)]):
            raise ValueError('Review changed folder')
        current = ident(path)
        if expected_id is not None and current != expected_id:
            raise ValueError('Folder changed. Scan again.')
        if member:
            if code not in projects:
                raise ValueError('Choose an existing saved project')
            record = projects[code]
            locations(code, record)
            projects[code] = dict(record, members=[*record.get('members', []), relative])
            if title:
                projects[code]['member_titles'] = {**record.get('member_titles', {}), relative: title}
            saved[str(path)] = current
        else:
            if any(key.upper() == code for key in records) or any(a['slug'].upper() == code for a in apps):
                raise ValueError('Project code already assigned')
            projects[code] = dict(path=relative, id=current, title=title or path.name, organization=organization)
        if read_state() != before or catalog()['apps'] != apps or not inside(path) or ident(path) != current:
            raise ValueError('Directory changed. Retry registration.')
        write_state(dict(before, projects=projects, paths=saved))

@contextmanager
def editing():
    """Serialize short state changes across Studio and the CLI."""
    with LOCK, file_lock(STATE.with_suffix('.lock')):
        recover_repair(STATE)
        yield


def rebind(code,path,revision=None):
    """After verified recovery, accept a new identity at the same saved path only."""
    with editing():
        data=read_state()
        record=data['projects'][code]
        if not inside(path) or str(path.relative_to(ROOT)) not in (record['path'],*record.get('members',[])):
            raise ValueError('Choose an existing saved project path')
        paths=data.setdefault('paths',{})
        primary=path==ROOT/record['path']
        prior=record.get('id') if primary else paths.get(str(path))
        current=ident(path)
        if not prior or prior==current:
            raise ValueError('No changed identity to review')
        result=dict(project=code,path=str(path),previous=prior,observed=current)
        digest=hashlib.sha256(json.dumps([data,result],sort_keys=True).encode()).hexdigest()
        if revision is None:
            return dict(result,revision=digest)
        if revision!=digest or ident(path)!=current:
            raise ValueError('Folder changed. Review again.')
        if primary:record['id']=current
        paths[str(path)]=current
        if str(path.relative_to(ROOT)) in data.get('folders',{}):
            data['folders'][str(path.relative_to(ROOT))]=current
        write_state(data)
        return result

def association_options():
    records=identities(read_state(),catalog()['apps'])
    return dict(projects=[dict(code=k,title=r.get('title',k)) for k,r in sorted(records.items())])

def associate(slug,code,revision=None):
    """Preview or confirm membership for one verified launch directory."""
    if not isinstance(slug,str) or not isinstance(code,str):
        raise ValueError('Select an app and project')
    with editing():
        data=read_state()
        apps=catalog()['apps']
        records=identities(data,apps)
        paths={Path(proc['repo']) for app in apps if app['slug']==slug for proc in app['processes']}
        if len(paths)!=1:
            raise ValueError('Linking requires one unambiguous local app folder')
        path=paths.pop()
        if not inside(path):
            raise ValueError('Choose a verified Documents folder')
        rel=str(path.relative_to(ROOT))
        saved=data.setdefault('paths',{})
        if str(path) in saved and not matches_ident(path,saved[str(path)]):
            raise ValueError('Review changed working folder')
        projects=data.setdefault('projects',{})
        owner=next((k for k,r in projects.items() if rel in r.get('members',[])),None)
        if any(rel==r['path'] or rel in r.get('copies',{}) for r in projects.values()):
            raise ValueError('Primary and comparison folders cannot be reassigned')
        if code:
            if code not in records or code==owner:
                raise ValueError('Choose a different project')
            target=records[code]
            locations(code,target)
            if target['path']==rel:
                raise ValueError('Already the primary folder')
            if any((ROOT/copy) in path.parents for r in records.values() for copy in r.get('copies',{})):
                raise ValueError('Cannot link a comparison copy')
        elif not owner:
            raise ValueError('No separate membership to detach')
        affected=sorted(a['slug'] for a in apps if any(p['repo']==str(path) for p in a['processes']))
        if not code and any(k.casefold()==s.casefold() for k in projects for s in affected):
            raise ValueError('Detached app ID conflicts with a project code')
        result=dict(path=rel,apps=affected,previous=owner,project=code or None)
        digest=hashlib.sha256(json.dumps([data,apps,result,ident(path)],sort_keys=True).encode()).hexdigest()
        if revision is None:
            return dict(result,revision=digest)
        if digest!=revision or not inside(path) or catalog()['apps']!=apps:
            raise ValueError('Directory changed. Review again.')
        if owner:
            projects[owner]['members'].remove(rel)
            projects[owner].get('member_titles', {}).pop(rel, None)
        if code:
            if code not in projects:
                projects[code]={k:v for k,v in target.items() if k!='apps'}
                projects[code]['id']=ident(ROOT/target['path'])
            projects[code].setdefault('members',[]).append(rel)
        saved[str(path)]=ident(path)
        write_state(data)
        return result

def context(selector=None,here=None,*,note=True):
    data=read_state()
    apps=catalog()['apps']
    records=identities(data,apps)
    here=Path(here or Path.cwd()).resolve()
    matches=[]
    for code,r in records.items():
        if selector and selector.casefold() not in {code.casefold(),*map(str.casefold,r.get('apps',[]))}:continue
        roots={ROOT/r.get('folder',r['path']):'project',ROOT/r['path']:'working'}
        roots.update({ROOT/p:'working' for p in r.get('members',[])})
        roots.update({ROOT/p:role for p,role in r.get('copies',{}).items()})
        # Derive only potential matches. Never traverse Documents on lookup.
        if not re.fullmatch('[a-zA-Z0-9_-]+',code):continue
        for dest in (ROOT/r.get('folder',r['path'])/'Deliverables',ADMIN/code/'Deliverables'):
            if (here==dest or dest in here.parents) and locations(code,r)[2]==dest:
                roots[dest]='deliverables'
        depth,role=max([(len(p.parts),kind) for p,kind in roots.items() if p==here or p in here.parents],default=(0,'outside'))
        if role=='working':
            for part in (here,*here.parents):
                if len(part.parts)<=depth:break
                if (part/'.git').exists() or re.fullmatch(r'(?:backup|recovery|comparison|archive|copy)(?:[ _-].*)?',part.name,re.I):
                    role='unverified'
                    break
        if depth or selector:matches.append((depth,code,r,role))
    if not matches:raise ValueError('No matching private project')
    depth,code,r,role=max(matches,key=lambda t:t[0])
    if (selector and len(matches)>1) or sum(t[0]==depth for t in matches)!=1:raise ValueError('Specify a unique project code')
    working,folder,dest=locations(code,r)
    chosen=next((a for a in apps if selector and a['slug'].casefold()==selector.casefold() and selector!=code),None)
    if chosen:
        candidates={Path(proc['repo']) for proc in chosen['processes']}
        if len(candidates)>1 and working not in candidates:
            raise ValueError('Select a primary app folder')
        if len(candidates)==1:
            target=candidates.pop()
            if target!=working:
                if not inside(target) or str(target.relative_to(ROOT)) not in r.get('members',[]):
                    raise ValueError('Review registered working folder')
                working=target
            if role=='working' and here!=working and working not in here.parents:role='project'
    elif role=='working':
        for member in sorted(r.get('members',[]),key=lambda m:len(Path(m).parts)):
            candidate=ROOT/member
            if (candidate==here or candidate in here.parents) and inside(candidate):
                expected=data.get('paths',{}).get(str(candidate))
                if expected and not matches_ident(candidate,expected):raise ValueError('Working copy changed')
                working=candidate
    saved_id=data.get('paths',{}).get(str(working))
    if saved_id and not matches_ident(working,saved_id):raise ValueError('Working copy changed')
    if dest.resolve()!=dest:raise ValueError('Deliverables folder changed')
    handoff=None
    if note:
        file=STATE.parent/'private'/'handoffs'/(code+'.md')
        if file.is_file() and file.resolve()==file and file.stat().st_size<=4096:
            handoff=file.read_text()
    return dict(project_code=code,working_path=str(working),role=role,project_folder=str(folder),
                deliverables_folder=str(dest),app_ids=r.get('apps',[]),handoff=handoff)

def open_work(action,selector=None):
    if action=='gaps':
        path=STATE.parent/'private'/'Project-Gaps.md'
        if path.resolve()!=path or not path.is_file() or path.stat().st_uid!=os.getuid():
            raise ValueError('Gap register unavailable')
        cmd=['/usr/bin/open','-a','TextEdit',str(path)]
    elif action=='register':
        if not REGISTER.is_file() or REGISTER.resolve()!=REGISTER:raise ValueError('Work Register unavailable')
        cmd=['/usr/bin/open','-a','Microsoft Excel',str(REGISTER)]
    else:
        if not selector:raise ValueError('Select a project')
        dest=Path(context(selector,ROOT,note=False)['deliverables_folder'])
        if dest.resolve()!=dest or any((p/'.git').exists() for p in (dest,*dest.parents)):
            raise ValueError('Choose a private folder outside repositories')
        dest.mkdir(mode=0o700,parents=True,exist_ok=True)
        cmd=['/usr/bin/open',str(dest)]
    subprocess.run(cmd,check=True,timeout=10,capture_output=True)
    return {'ok':True}

def saved_id(code, relative):
    return 'saved-' + hashlib.sha256(f'{code}\0{relative}'.encode()).hexdigest()


def saved_rows(data, apps):
    """Build browsing rows from private records without resolving any project path."""
    titles = {}
    for app in apps:
        for proc in app.get('processes', []):
            path = Path(proc['repo'])
            if ROOT in path.parents:
                titles.setdefault(str(path.relative_to(ROOT)), set()).add(app['name'])
    rows = []
    for code, record in identities(data, apps).items():
        primary = record['path']
        project = record.get('folder', primary)
        for relative in dict.fromkeys([primary, *record.get('members', [])]):
            name = (record.get('title') if relative in (primary, project)
                    else record.get('member_titles', {}).get(relative))
            rows.append(dict(id=saved_id(code, relative), code=code, path=relative,
                             project=project, name=name or Path(relative).name,
                             lifecycle=record.get('lifecycle', ''), saved=True,
                             organization=record.get('organization', ''),
                             apps=sorted(titles.get(relative, ()))))
    return sorted(rows, key=lambda row: (row['name'].casefold(), row['path']))


def scan():
    """List saved folders and registered app locations, including unavailable entries."""
    if not ROOT.is_dir() or ROOT.resolve() != ROOT:
        raise ValueError('Documents is unavailable')
    before = read_state()
    saved = before.get('paths', {})
    registry = catalog()
    records = identities(before, registry['apps'])
    launchers = frozenset(s.get('path') for s in registry.get('sources', {}).values())
    assigned = {}
    unavailable = set()
    for code, record in records.items():
        primary = ROOT / record['path']
        for relative in (record['path'], *record.get('members', [])):
            path = ROOT / relative
            assigned[path] = (code, record)
            expected = [saved.get(str(path))]
            if path == primary:
                expected.append(record.get('id'))
            if not inside(path) or any(key and not matches_ident(path, key) for key in expected):
                unavailable.add(path)

    targets = {path: set() for path in assigned}
    for app in registry['apps']:
        for proc in app['processes']:
            folder = Path(proc['repo'])
            if ROOT not in folder.parents:
                continue
            if (not inside(folder) or
                    (str(folder) in saved and not matches_ident(folder, saved[str(folder)]))):
                unavailable.add(folder)
            target = folder
            if folder not in unavailable:
                # Roll an app up to its repository, without swallowing another project.
                repo = next((p for p in (folder, *folder.parents) if ROOT in p.parents and gitdir(p)), folder)
                if (repo != folder and repo not in unavailable and
                        (repo not in assigned or assigned[repo] == assigned.get(folder))):
                    target = repo
                    if folder in assigned:
                        assigned[repo] = assigned[folder]
                    if not (folder / 'Brief.md').exists():
                        targets.pop(folder, None)
            targets.setdefault(target, set()).add(app['name'])

    rows, newindex = [], {}
    for path, titles in targets.items():
        code, record = assigned.get(path, ('', {}))
        relative = str(path.relative_to(ROOT))
        project = ROOT / record.get('folder', record['path']) if record else group(path)
        primary = record and (ROOT / record['path'] == path or path == project)
        name = record.get('title', path.name) if primary else record.get('member_titles', {}).get(relative, path.name)
        missing = path in unavailable or bool(record and ROOT / record['path'] in unavailable)
        key = 'm' + hashlib.sha256(relative.encode()).hexdigest()[:16] if missing else ident(path)
        repo = not missing and gitdir(path)
        newindex[key] = (path, None if missing else project, repo, launchers, None)
        row = dict(id=key, name=name, code=code, lifecycle=record.get('lifecycle', ''),
                   organization=record.get('organization', ''), path=relative,
                   project=str(project.relative_to(ROOT)), repo=repo, apps=sorted(titles),
                   brief=not missing and (path / 'Brief.md').is_file())
        if missing:
            row.update(missing=True, proposal='')
        rows.append(row)
    with LOCK:
        INDEX.clear()
        INDEX.update(newindex)
    return {'rows': sorted(rows, key=lambda x: (not x.get('missing'), x['name'].casefold(), x['path'])), 'issues': 0}


def repair(old, new):
    """Caller holds editing() throughout identity checks and the two-file save."""
    original = directory_bytes(STATE)
    data = json.loads(original) if original is not None else {}
    expected = data.get('paths', {}).get(str(old))
    if not new or not inside(new) or os.path.lexists(old) or not matches_ident(new, expected):
        raise ValueError('Rescan before repairing this path')
    current = catalog()
    found = False
    for app in current['apps']:
        for process in app['processes']:
            if str(old) in process['command']:
                raise ValueError('Review this custom launch command manually')
            if process['repo'] != str(old):
                continue
            if app['slug'] in current.get('sources', {}) or app['slug'] in current.get('discovered', {}):
                raise ValueError('Review changed manifest in Projects')
            process['repo'] = str(new)
            found = True
    if not found:
        raise ValueError('Project changed. Refresh the list.')
    prior = str(old.relative_to(ROOT))
    replacement = str(new.relative_to(ROOT))
    if str(new) in data['paths']:
        raise ValueError('Destination already registered. Review Directory.')
    data['paths'][str(new)] = data['paths'].pop(str(old))
    for record in data.get('projects', {}).values():
        if replacement in (record.get('path'), record.get('folder'), *record.get('members', ()),
                            *record.get('copies', {}), *record.get('member_titles', {})):
            raise ValueError('Destination already assigned. Review Directory.')
        for field in ('path', 'folder'):
            if record.get(field) == prior:
                record[field] = replacement
        members = record.get('members', [])
        if prior in members:
            members[members.index(prior)] = replacement
            titles = record.get('member_titles', {})
            if prior in titles:
                titles[replacement] = titles.pop(prior)
    if os.path.lexists(old) or not inside(new) or not matches_ident(new, expected):
        raise ValueError('Folder changed during repair. Rescan before retrying.')
    save_repair(current, STATE, original, data)
    return {'ok':True}
LIFECYCLES=('Active','Maintenance','Paused','Complete','Archived')

def handle(payload):
    action=payload.get('action')
    if action=='deliverables' and not isinstance(payload.get('id'),str):raise ValueError('Select project')
    if action=='workspace':
        from .project_hub import action as workspace
        return workspace(payload)
    if action=='discover':
        from .discovery import action as discover
        if not payload.get('op'):
            raise ValueError('Choose a discovery operation')
        return discover(payload)
    if action=='profiles':
        from .profiles import action as profiles
        return profiles(payload)
    if action=='search':
        return search_index()
    if action=='lifecycle':
        value=payload['value']
        if value not in ('',*LIFECYCLES):raise ValueError('Unknown lifecycle')
        return update_stages({payload['id']: [payload['previous'], value]})
    if action=='stages':
        return update_stages(payload['changes'])
    if action in ('register','gaps','deliverables'):return open_work(action,payload.get('id'))
    if action=='options':return association_options()
    if action=='associate':return associate(payload['id'],payload['code'],payload.get('revision'))
    if action=='checks':
        from .checks import scan as run_checks
        external = payload.get('external', False)
        if type(external) is not bool:
            raise ValueError('Invalid web links option')
        return run_checks(external=external, mode=payload.get('mode','functional'), record=True)
    if action=='checks-last':
        from .check_history import latest
        return latest()
    if action in ('saved', 'list'):
        result = (dict(rows=saved_rows(read_state(), catalog()['apps']))
                  if action == 'saved' else scan())
        result['lifecycles']=LIFECYCLES
        result['editable']=list(read_state().get('projects',{}))
        result['gaps']=(STATE.parent/'private'/'Project-Gaps.md').is_file()
        return result
    if action=='tags':
        with editing():
            data=read_state()
            managed=data.setdefault('tags',{})
            issues=0
            registered={Path(proc['repo']) for a in catalog()['apps'] for proc in a['processes']}
            for key,(p,project,repo,_,_) in INDEX.items():
                if not project or not inside(p) or ident(p)!=key:continue
                desired={'Studio'} if any(p==q or p in q.parents for q in registered) else set()
                if repo and github(p):desired.add('GitHub')
                previous=set(managed.get(key,[]))
                if not desired and not previous:continue
                try:
                    new=tag(p,desired,previous-desired)
                    managed[key]=sorted((previous & desired)|set(new))
                except (OSError,ValueError,subprocess.SubprocessError,plistlib.InvalidFileException):issues+=1
            write_state(data)
            return dict(issues=issues)
    key=payload.get('id')
    if action in ('project', 'folder', 'codex') and isinstance(key, str) and key.startswith('saved-'):
        # Saved IDs are labels only. Require a fresh, verified entry before opening.
        key = next((row['id'] for row in scan()['rows'] if not row.get('missing')
                    and saved_id(row['code'], row['path']) == key), None)
    with editing() if action=="repair" else LOCK:
        if key not in INDEX: raise ValueError('Unknown directory entry')
        p,project,repo,launchers,proposal=INDEX[key]
        if action=='repair':return repair(p,proposal)
    if not project or not inside(p) or ident(p)!=key:raise ValueError('Folder changed')
    if action in ('status','retry') and repo and gitdir(p):return status(p,launchers or (),action=='retry')
    url = status(p)['github'] if action == 'github' and repo and gitdir(p) else ''
    if inside(project):
        if action=='project':cmd=['/usr/bin/open',str(project)]
        elif action=='folder' or (action=='repo' and repo):cmd=['/usr/bin/open',str(p)]
        elif action=='github' and url:cmd=['/usr/bin/open',url]
        elif action=='codex':
            cli=Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex')
            if not cli.is_file():raise ValueError('Codex is unavailable')
            cmd=[str(cli),'app',str(p)]
        else:raise ValueError('Unavailable action')
        subprocess.run(cmd,cwd=str(Path.home()),check=True,timeout=15,capture_output=True)
        return {'ok':True}
    raise ValueError('Project unavailable')


def search_index():
    """No traversal, status calls or reads from Keys, handoffs and workbooks."""
    data, cat = read_state(), catalog()
    records = identities(data, cat['apps'])
    return dict(projects=[dict(code=code, name=r.get('title') or code, organization=r.get('organization',''),
                               stage=r.get('lifecycle',''), apps=r.get('apps',[]),
                               paths=[r['path'], *r.get('members', [])]) for code, r in records.items()],
                cards=[dict(slug=item['slug'], name=item['name'], tag=item.get('category', ''))
                       for kind in ('apps','links','planned') for item in cat[kind]])


def update_stages(changes):
    """Validate the entire selection under the same lock, including undo."""
    if not isinstance(changes, dict) or not 0 < len(changes) <= 500:
        raise ValueError('Select projects')
    with editing():
        data = read_state()
        undo = {}
        for code, pair in changes.items():
            record = data['projects'][code]
            if not isinstance(pair, list) or len(pair) != 2 or any(v not in ('', *LIFECYCLES) for v in pair):
                raise ValueError('Invalid stage')
            before, after = pair
            if record.get('lifecycle','') != before:
                raise ValueError('Refresh lifecycle')
            locations(code, record)
            if after:
                record['lifecycle'] = after
            else:
                record.pop('lifecycle', None)
            undo[code] = [after, before]
        write_state(data)
        return dict(ok=True, undo=undo)
