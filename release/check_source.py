#!/usr/bin/env python3
"""Publication hygiene check; reports paths/rule names, never candidate secret values."""
import argparse, hashlib
from pathlib import Path
import re

IMAGES = {
    'docs/images/keys.png':'88a0ce96d2bb3a05311f5f287fe9813f751506d3d2637f23a0476fa7cf0cee8f',
    'docs/images/portfolio.png':'6e4c3b086be40ff1b6a175375aef5e36b819c324962110641d161480c44ed392',
    'docs/images/studio.png':'0b195b4ec86e720f616133eb954b8ee351cb79f6dc947e65a1dce5a452fa98ec',
}
RULES = {
    'home-path': r'/(?:Users|home)/[\w.-]+/',
    'cloud-key': r'AKIA[A-Z0-9]{16}|AIza[\w-]{35}',
    'private-record': r'"(?:access_token|refresh_token|client_secret|private_key)"\s*:\s*"[^"]{10,}"',

    'private-key': r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    'github-token': r'\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}',
    'service-key': r'\bsk-(?:proj-|svcacct-)[A-Za-z0-9_-]{30,}',
    'credential-url': r'(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s/:]+:[^\s@]{4,}@',
    'azure-storage-key': r'AccountKey=[A-Za-z0-9+/=]{40,}',
}

def check(root):
    problems=[]
    for file in root.rglob('*'):
        relative=file.relative_to(root)
        if relative.parts[0]=='.git':continue
        if file.is_symlink():
            problems.append((str(relative),'symlink'));continue
        if not file.is_file():continue
        if any(part in ('private','.git','outputs','node_modules','.venv','data','profiles') for part in relative.parts) or file.name.startswith('.env'):
            problems.append((str(relative),'private/generated path'));continue
        if file.name in ('catalog.json','directory.json','deliverables.json','credential-register.json','credential-review.json','credential-report.html') or file.suffix.lower() not in ('', '.py','.c','.cjs','.css','.js','.html','.md','.json','.xml','.swift','.yml','.txt'):
            if IMAGES.get(str(relative))!=hashlib.sha256(file.read_bytes()).hexdigest():
                problems.append((str(relative),'unexpected file'))
            continue
        text=file.read_text(errors='replace')
        for name,pattern in RULES.items():
            if re.search(pattern,text):problems.append((str(relative),name))
    return problems

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);args=parser.parse_args()
    problems=check(args.directory)
    for path,rule in problems:print(f'{path}: {rule}')
    if problems:raise SystemExit(1)
    print('Publication hygiene checks passed. This is not an exhaustive security or licensing audit.')
