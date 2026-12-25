"""Portable catalog, migration and integration commands. Never runs imported commands."""
import argparse
import hashlib
import tempfile
import os
import json
from pathlib import Path
import shutil
import sys
from .paths import ROOT, state_root, catalog_path
from .registry import catalog, validate, save_catalog

COMMANDS = {'work', 'discover', 'check', 'context', 'projects', 'integrations', 'doctor', 'import-workspace', 'backup', 'restore', 'launch', 'stop', 'status', 'setup'}

def main(argv):
    parser = argparse.ArgumentParser(prog='studio')
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('check', help='Check every project, app and card without launching anything')
    check.add_argument('--mode', choices=['quick', 'functional', 'full'], default='functional')
    check.add_argument('--no-history', action='store_true', help='Do not save this scan')
    sub.add_parser('discover', help='Find unregistered projects without linking them').add_argument('--json', action='store_true')
    work = sub.add_parser('work', help='Resume or finish work with Codex and Claude')
    work.add_argument('op', choices=['start','inspect','finish','handoff'])
    work.add_argument('project', nargs='?', help='Project code or app ID, defaults to current folder')
    work.add_argument('--agent', choices=['codex','claude'], default='codex')
    work.add_argument('--session', help='Session returned by work start')
    work.add_argument('--revision', help='Current handoff revision from inspect. Read replacement from stdin.')
    check.add_argument('--json', action='store_true', help='Return the full results as JSON')
    check.add_argument('--html', type=Path, help='Write a new interactive local report')
    check.add_argument('--strict', action='store_true', help='Exit 1 if a project is blocked or needs review')
    network = check.add_mutually_exclusive_group()
    network.add_argument('--web', action='store_true', help='Also request headers from registered web links')
    network.add_argument('--offline', action='store_true', help='Skip all response checks')
    sub.add_parser('context').add_argument('project',nargs='?')
    projects = sub.add_parser('projects').add_subparsers(dest='operation', required=True)
    projects.add_parser('list')

    restore=projects.add_parser('rebind',help='Review new disk identity at the same verified path')
    restore.add_argument('code')
    restore.add_argument('path',type=Path)
    restore.add_argument('--revision')
    link=projects.add_parser('link',help='Preview app folder membership, then confirm with --revision')
    link.add_argument('slug')
    link.add_argument('code',help='Project code or - to detach')
    link.add_argument('--revision')
    folder=projects.add_parser('folder',help='Register an existing Documents folder without a launcher')
    folder.add_argument('code')
    folder.add_argument('path',type=Path)
    folder.add_argument('--organization',default='')
    folder.add_argument('--title')
    folder.add_argument('--member', action='store_true', help='Add a folder to an existing project code')
    projects.add_parser('migrate').add_argument('--apply',action='store_true')
    remove = projects.add_parser('remove')
    remove.add_argument('slug')
    remove.add_argument('--dry-run',action='store_true')
    for action in ('validate', 'add','upsert'):
        p = projects.add_parser(action)
        p.add_argument('--dry-run',action='store_true')
        p.add_argument('--approval')
        p.add_argument('manifest', type=Path)
        p.add_argument('--trust-commands', action='store_true', help='Approve the displayed local launch commands')
    integrations = sub.add_parser('integrations')
    integrations.add_argument('operation', choices=['install', 'status','update'])
    integrations.add_argument('--expected',help='Reviewed installed SHA-256 from status')
    integrations.add_argument('--agent', choices=['codex', 'claude'], required=True)
    sub.add_parser('doctor').add_argument('--json',action='store_true')
    migrate = sub.add_parser('import-workspace')
    migrate.add_argument('source', type=Path)
    migrate.add_argument('--apply', action='store_true', help='Copy into an empty workspace; source is never modified')
    backup = sub.add_parser('backup'); backup.add_argument('destination', type=Path)
    restore = sub.add_parser('restore'); restore.add_argument('source', type=Path); restore.add_argument('--apply', action='store_true')
    for action in ('launch', 'stop', 'status', 'setup'):
        sub.add_parser(action).add_argument('slug')
    args = parser.parse_args(argv)
    if args.command == 'discover':
        from . import discovery
        try:
            result = discovery.scan()
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                discovery.print_report(result)
            return 0
        except (OSError, ValueError, RuntimeError):
            parser.error('Check access to the project folders and Directory.')
    if args.command == 'work':
        from . import project_hub
        try:
            if args.op == 'handoff':
                if not args.revision:
                    parser.error('Run work inspect first and supply --revision.')
                result = project_hub.handoff(args.project, sys.stdin.read(4097), args.revision)
            else:
                result = project_hub.workflow(args.op, args.project, agent=args.agent, session=args.session)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            parser.error(str(exc))
    if args.command == 'check':
        from . import checks
        try:
            if args.web and args.mode == 'quick':
                parser.error('Use functional or full for web link checks.')
            result = checks.scan(external=args.web, offline=args.offline, mode=args.mode, record=not args.no_history)
            if args.html:
                page = checks.html_report(result)
                with os.fdopen(os.open(args.html, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
                    stream.write(page)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                checks.print_report(result)
            return int(args.strict and any(row['status'] != 'pass' for row in result['rows']))
        except FileExistsError:
            parser.error('Choose a new report filename. Existing files are preserved.')
        except (ValueError, OSError, RuntimeError, KeyError, TypeError):
            parser.error('Could not finish the checks. Check workspace access and registration files.')
    if args.command=='context':
        from .directory import context
        try:
            print(json.dumps(context(args.project),indent=2))
        except (OSError,ValueError) as exc:
            parser.error(str(exc))
        return 0
    if args.command in ('launch', 'stop', 'status', 'setup'):
        print(json.dumps(runtime_action(args.command, args.slug), indent=2)); return 0
    if args.command in ('backup', 'restore'):
        from .workspace import copy_workspace
        if args.command == 'backup':
            source_checkout=state_root()==ROOT/'outputs'
            result = copy_workspace(ROOT if source_checkout else state_root(), args.destination, checkout=source_checkout, apply=True)
            from .workspace import record_backup
            try:
                record_backup(args.destination)
            except (OSError, ValueError):
                print('Backup complete. Could not record the backup date in Studio.', file=sys.stderr)
        else: result = copy_workspace(args.source, state_root(), apply=args.apply)
        print(json.dumps(result,indent=2)); return 0
    if args.command == 'projects':
        if args.operation == 'list':
            print(json.dumps(catalog(), indent=2)); return 0
        from . import projects as registry
        try:
            if args.operation=='rebind':
                from .directory import rebind
                print(json.dumps(rebind(args.code,args.path.absolute(),args.revision),indent=2))
                return 0
            if args.operation=='link':
                from .directory import associate
                print(json.dumps(associate(args.slug,'' if args.code=='-' else args.code,args.revision),indent=2))
                return 0
            if args.operation=='folder':
                from .directory import register_folder
                register_folder(args.code if args.member else args.code.upper(), args.path.absolute(), args.title,
                                args.organization, member=args.member)
                print('Project folder registered.')
                return 0
            current=catalog()
            if args.operation=='migrate':
                from .migrate import migrate
                print(json.dumps(migrate(args.apply),indent=2))
                return 0
            if args.operation=='remove':
                if not registry.lookup(current,args.slug):
                    parser.error('Unknown project')
                if not args.dry_run:
                    registry.remove(current,args.slug)
                print(json.dumps(dict(remove=args.slug,dry_run=args.dry_run)))
                return 0
            proposal=registry.plan(args.manifest)
            slug=proposal['item']['slug']
            old=registry.lookup(current,slug)
            if old and args.operation=='add':
                parser.error('Project already exists. Use upsert to review changes.')
            print(json.dumps(dict(action='update' if old else 'add',**proposal),indent=2))
            if args.operation=='validate' or args.dry_run:
                return 0
            approval=proposal['record']['approval']
            if args.approval and args.approval!=approval:
                parser.error('Configuration changed since review')
            if args.operation=='upsert' and not args.trust_commands and (not old or slug in current.get('discovered',{})):
                registry.stage(current,proposal,explicit=True)
                print('Card registered. No commands executed.')
                return 0
            if proposal['item']['processes'] and current.get('sources',{}).get(slug,{}).get('approval')!=approval:
                if not args.trust_commands or (args.operation=='upsert' and not args.approval):
                    parser.error('Review commands and use --trust-commands --approval HASH or approve in Studio')
            registry.commit(current,proposal)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError) as exc:
            parser.error(str(exc))
    elif args.command == 'doctor':
        from .projects import doctor
        from .navigation import VIEWS
        print(json.dumps(dict(platform=sys.platform,views=[name for name, _ in VIEWS],**doctor()),indent=2))
    elif args.command == 'integrations':
        target = Path.home() / ('.codex' if args.agent == 'codex' else '.claude') / 'skills/project-studio'
        source = ROOT / 'integrations/skills/project-studio'
        current=target/'SKILL.md'
        incoming=(source/'SKILL.md').read_bytes()
        if target.resolve()!=target or current.is_symlink():
            parser.error('Review linked installation first')
        old=current.read_bytes() if current.is_file() else None
        digest=hashlib.sha256(old).hexdigest() if old is not None else None
        if args.operation == 'status':
            print(json.dumps(dict(agent=args.agent,installed=old is not None,path=str(target),
                                  current=incoming==old,sha256=digest,source_sha256=hashlib.sha256(incoming).hexdigest()),
                             indent=2))
            return 0
        if args.operation=='update':
            if old==incoming:
                print('Already current')
                return 0
            if old is None or args.expected!=digest:
                parser.error('Review local differences first. Use update --expected with the installed SHA-256.')
            with tempfile.TemporaryDirectory(dir=target) as tmp:
                out=Path(tmp)/current.name
                out.write_bytes(incoming)
                backup=target.parent/('project-studio-'+digest+'.bak')
                if not os.path.lexists(backup):
                    os.link(current,backup)
                if backup.is_symlink() or backup.read_bytes()!=old or current.read_bytes()!=old or current.is_symlink():
                    parser.error('Installation changed during update')
                os.replace(out,current)
                if current.read_bytes()!=incoming:
                    parser.error(f'Unexpected edit. Previous instructions retained at {backup}')
            print(f'Updated {args.agent}. Previous instructions retained at {backup}')
            return 0
        if target.exists():
            parser.error('Skill already exists. Review/back up your changes before replacing it; nothing overwritten.')
        shutil.copytree(source, target)
        print(f'Installed {args.agent} skill: {target}')
    elif args.command == 'import-workspace':
        from .workspace import copy_workspace
        print(json.dumps(copy_workspace(args.source, state_root(), checkout=True, apply=args.apply), indent=2))
    return 0


def runtime_action(action, slug):
    """Use the same authenticated service as the UI; never create a second worker."""
    import urllib.request
    from urllib.parse import urlparse, quote
    from .paths import auth_root
    url = (state_root()/'launcher-ui/server.url').read_text().strip().rstrip('/')
    parsed=urlparse(url)
    if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or not parsed.port:
        raise ValueError('Expected the local Project Studio service')
    bootstrap=json.loads((auth_root()/f'{parsed.port}.json').read_text())['bootstrap']
    def request(path, body=None, session=None):
        headers={'Origin':url,'Content-Type':'application/json','X-Studio-Action':'1'}
        if session: headers['X-Studio-Session']=session
        req=urllib.request.Request(url+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        with urllib.request.urlopen(req,timeout=920 if action=="setup" else 120) as response:return json.load(response)
    session=request('/api/studio/session',{'bootstrap':bootstrap})['session']
    if action=='setup':
        from .projects import verified
        record=verified(slug)
        if not record.get('setup'):
            raise ValueError('No setup declared for this project')
        return request('/api/projects/manage',dict(action='setup',slug=slug,approval=record['approval']),session)
    return request(f'/api/apps/{quote(slug,safe="")}/{action}',None if action=='status' else {},session)
