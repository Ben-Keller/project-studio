"""Local schedules. Only reviewed milestones persist. No Excel or network access."""
import base64
import datetime as dt
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import os
from contextlib import nullcontext
from . import timesheets
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .paths import state_root
from .workspace import atomic_json

STATES = ('Verify', 'Open', 'In progress', 'Submitted', 'Accepted', 'Cancelled')
LIMIT = 12 * 1024 * 1024
MONEY = re.compile(r'[$€£¥%]|\b(?:USD|EUR|GBP|CAD|CHF|fee|payment|invoice|bank|salary|remuneration|IBAN|rate)\b',re.I)
LABEL = re.compile(r'^\s*(?:(?:deliverable|output|milestone)\s*(?:no\.?|#)?\s*|D[- ]?)(\d{1,3})\b[\s.:)\-–—|]*',re.I)
DATE = re.compile(r'\b(?:\d{4}-\d\d-\d\d|\d{1,2}[- ](?:[A-Za-z]{3,9})[- ,]+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b')

def date_in(text):
    found=DATE.findall(text)
    if len(found)!=1:return ''
    if re.fullmatch(r'\d{4}-\d\d-\d\d',found[0]):
        try:return dt.date.fromisoformat(found[0]).isoformat()
        except ValueError:return ''
    value=' '.join(found[0].replace(',',' ').replace('-',' ').split())
    for fmt in ('%d %B %Y','%d %b %Y','%B %d %Y','%b %d %Y'):
        try:return dt.datetime.strptime(value,fmt).date().isoformat()
        except ValueError:pass
    return ''

def word_lines(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entry=z.getinfo('word/document.xml')
        if entry.file_size>16_000_000:raise ValueError('Document too large')
        xml=z.read(entry)
    if b'<!DOCTYPE' in xml or b'<!ENTITY' in xml:raise ValueError('Unsupported document')
    root=ET.fromstring(xml)
    def cell(e):
        return ' '.join(''.join(t.text or '' for t in p.iterfind('.//{*}t')) for p in e.iterfind('.//{*}p')).strip()
    for block in root.find('{*}body'):
        if block.tag.endswith('}p'):
            yield ''.join(t.text or '' for t in block.iterfind('.//{*}t'))
        elif block.tag.endswith('}tbl'):
            columns=None
            for row in block.iterfind('{*}tr'):
                cells=[cell(c) for c in row.iterfind('{*}tc')]
                if not cells:continue
                if columns is None and len(cells)>1:
                    title=next((j for j,c in enumerate(cells) if re.search(r'deliverable|output|milestone',c,re.I)),None)
                    due=next((j for j,c in enumerate(cells) if re.search(r'date|deadline|due',c,re.I)),None)
                    if title is not None and due is not None and title!=due:
                        columns=(title,due)
                        continue
                if columns and max(columns)<len(cells):
                    a,b=columns
                    if cells[a] and not re.match('total',cells[a],re.I):
                        yield cells[a]+'\t'+cells[b]
                else:
                    yield '\t'.join(cells[:2])

def extract(kind,data):
    if len(data)>LIMIT:raise ValueError('File exceeds limit')
    if kind=='docx':return list(word_lines(data))
    if kind=='pdf':
        if not getattr(sys,'frozen',False):raise ValueError('Use the Mac app for PDFs')
        helper=Path(sys.executable).resolve().parents[2]/'Helpers'/'studio-pdf'
        data=subprocess.run([helper],input=data,capture_output=True,timeout=20,check=True).stdout
    elif kind not in ('txt','md'):raise ValueError('Unsupported file')
    if len(data)>2_000_000:raise ValueError('Text too large')
    return data.decode('utf-8-sig').splitlines()

def proposals(lines):
    items=[]
    # PDFKit commonly emits an unnumbered schedule as wrapped text followed by a date.
    schedule=False
    buffer=[]
    for raw in lines:
        line=raw.strip(' |\r\n')
        if not line or re.match(r'^(Docusign Envelope ID|Page \d+ of \d+)',line,re.I):continue
        if re.fullmatch(r'Deliverable (Expected|Date)',line,re.I):
            schedule=True
            continue
        if schedule and not LABEL.match(line) and '\t' not in line:
            if re.match(r'^(?:Total|Payment to|Section |[0-9]+\. )',line,re.I):schedule=False
            elif line.lower() in ('percentage of','payment','percentage','date'):continue
            else:
                buffer.append(line)
                if len(buffer)>10:buffer.pop(0)
                due=date_in(line)
                if due:
                    title=DATE.split(' '.join(buffer))[0].split('(')[0].strip(' :.-')
                    if title and not MONEY.search(title):
                        items.append(dict(id='',title=title[:180],due=due,status='Verify',reference=''))
                    buffer=[]
                continue
        if LABEL.match(line):schedule=False
        parts=re.split(r'\t|\s*\|\s*',line)
        match=LABEL.match(parts[0])
        if not match and date_in(line):
            match=re.match(r'^\s*(\d{1,3})[.)]\s+',parts[0])
        if not match and len(parts)==1:
            if items and not items[-1]['due'] and DATE.fullmatch(line):
                items[-1]['due']=date_in(line)
            continue
        if match:
            key=f'D{int(match[1]):02d}'
            title=parts[0][match.end():].strip()
            if not title and len(parts)>1 and not date_in(parts[1]):title=parts[1]
        else:
            key=''
            title=parts[0]
            if not date_in(parts[1]) and not re.search(r'\b(TBD|TBC|weeks?|days?|months?)\b',parts[1],re.I):continue
        title=re.split(r'\s+(?:due|deadline|by)\b|[($€£%]|\b(?:payment|fee|USD|EUR|GBP|CAD|CHF)\b',title,flags=re.I)[0]
        title=DATE.sub('',title).strip(' :.–—-')
        if MONEY.search(title):continue
        items.append(dict(id=key,title=' '.join(title.split())[:180],due=date_in(' '.join(parts[:3])),status='Verify',reference=''))
        if len(items)>200:raise ValueError('Too many rows')
    if len(items)>200:raise ValueError("Too many milestones")
    return items

def field(value,limit=180,optional=False):
    if not isinstance(value,str) or len(value)>limit or (not optional and not value.strip()):
        raise ValueError('Invalid field')
    if any(ord(c)<32 for c in value) or MONEY.search(value) or value.strip().startswith(('=','+','-','@')):
        raise ValueError('Review text before saving')
    return value.strip()

def day(value):
    if value=='':return ''
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d\d-\d\d',value):raise ValueError('Invalid date')
    return dt.date.fromisoformat(value).isoformat()

def contract(obj):
    start,end=day(obj['start']),day(obj['end'])
    if start and end and start>end:raise ValueError('Invalid range')
    project=field(obj['project'],100)
    if not re.fullmatch('[A-Za-z0-9_-]+',project):raise ValueError('Invalid code')
    items={}
    if not isinstance(obj['items'],list) or len(obj['items'])>300:raise ValueError('Invalid rows')
    for row in obj['items']:
        key=field(row['id'],64)
        if key.casefold() in items or row['status'] not in STATES:raise ValueError('Invalid milestone')
        items[key.casefold()]=dict(id=key,title=field(row['title']),due=day(row['due']),
                                   status=row['status'],reference=field(row['reference'],80,True))
    return dict(id=field(obj['id'],64),project=project,name=field(obj['name'],100),
                start=start,end=end,capture=obj.get('capture') is True,items=list(items.values()))

def snapshot():
    file=state_root()/'private'/'deliverables.json'
    if file.resolve()!=file:raise ValueError('Unsafe destination')
    raw=file.read_bytes() if file.exists() else b''
    saved=json.loads(raw) if raw else dict(schema=1,contracts=[])
    if saved['schema']!=1:raise ValueError('Unknown schema')
    records=[contract(c) for c in saved['contracts']]
    by_id={c['id']:c for c in records}
    if len(by_id)!=len(records):raise ValueError('Duplicate contract')
    rows=[timesheets.entry(row,by_id) for row in saved.get('time',[])]
    return file,hashlib.sha256(raw).hexdigest(),records,rows

def export(rows,by_id,payload):
    from .directory import ADMIN
    month=payload['month']
    key=payload.get('contract','')
    if key and key not in by_id:raise ValueError('Select contract')
    data=timesheets.excel(timesheets.month_rows(rows,month,key),by_id)
    folder=ADMIN/'Timesheets'
    if folder.resolve()!=folder:raise ValueError('Unsafe folder')
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    label=re.sub(r'[^a-zA-Z0-9_-]','_',key or 'All')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path=Path(tmp)/'sheet.xlsx'
        path.write_bytes(data)
        for n in range(1,10000):
            dest=folder/f'{label} - Timesheet - {month} - v{n}.xlsx'
            try:os.link(path,dest)
            except FileExistsError:continue
            break
        else:raise ValueError('Too many exports')
    subprocess.run(['/usr/bin/open','-R',str(dest)],capture_output=True,timeout=10)
    return dict(filename=dest.name)

def handle(payload):
    action=payload['action']
    if action=='parse':
        data=base64.b64decode(payload['data'],validate=True)
        return dict(items=proposals(extract(payload['format'],data)))
    if action not in ('read','save','time','export'):raise ValueError('Unknown action')
    from .directory import editing
    with editing() if action!='read' else nullcontext():
        file,version,records,rows=snapshot()
        by_id={c['id']:c for c in records}
        if action!='read':
            if payload['revision']!=version:return dict(conflict=True)
            if action=='export':return export(rows,by_id,payload)
            if action=='time':
                duplicate=timesheets.upsert(rows,payload['entry'],by_id)
                if duplicate:return dict(duplicate=duplicate)
            else:
                new=contract(payload['contract'])
                index=next((i for i,c in enumerate(records) if c['id'].casefold()==new['id'].casefold()),None)
                if index is None:
                    if payload['existing']:raise ValueError('Missing contract')
                    from .directory import identities,read_state,catalog
                    if new['project'] not in identities(read_state(),catalog()['apps']):raise ValueError('Unknown project')
                    records.append(new)
                else:
                    old=records[index]
                    if payload['existing']!=old['id'] or new['project']!=old['project'] or new['id']!=old['id']:
                        raise ValueError('Duplicate contract')
                    if not {i['id'] for i in old['items']}<={i['id'] for i in new['items']}:
                        raise ValueError('Missing milestone')
                    records[index]=new
            if hashlib.sha256(file.read_bytes() if file.exists() else b'').hexdigest()!=version:
                return dict(conflict=True)
            atomic_json(file,dict(schema=1,contracts=records,time=rows))
            version=hashlib.sha256(file.read_bytes()).hexdigest()
        return dict(contracts=records,time=rows,revision=version)
