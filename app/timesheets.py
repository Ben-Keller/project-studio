"""Private work entries and explicit, confirmed-only Excel exports."""
import datetime as dt
from decimal import Decimal
import io
import re
import uuid
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

STATES=('Draft','Confirmed','Excluded')
SOURCES=('Codex','Claude','Manual','Register')

def entry(row,contracts):
    from .deliverables import day, field
    values={k:row[k] for k in ('contract','unit','status','source')}
    if values['contract'] not in contracts or values['unit'] not in ('hour','day'):
        raise ValueError('Check contract and unit')
    if values['status'] not in STATES or values['source'] not in SOURCES:
        raise ValueError('Check status or source')
    qty=str(row['quantity'])
    if qty:
        if not re.fullmatch(r'\d{1,2}(\.\d{1,4})?',qty) or not 0<Decimal(qty)<=(24 if values['unit']=='hour' else 1):
            raise ValueError('Invalid quantity')
        qty=format(Decimal(qty).normalize(),'f')
    elif values['status']=='Confirmed':raise ValueError('Enter a quantity before confirming')
    date=day(row['date'])
    if not date:raise ValueError('Work date required')
    return dict(values,id=field(row.get('id') or uuid.uuid4().hex,72),
                date=date,quantity=qty,work=field(row['work'],1400),
                milestone=field(row.get('milestone',''),64,True),
                order=field(row.get('order',''),80,True))

def upsert(rows,change,contracts):
    data=entry(change,contracts)
    existing=next((r for r in rows if r['id']==data['id']),None)
    if existing:
        if existing['source']=='Register':raise ValueError('Edit filed work in Excel')
        data['source']=existing['source']
    elif data['source']=='Register':raise ValueError('Invalid source')
    if data['milestone'] and data['milestone'] not in {m['id'] for m in contracts[data['contract']]['items']}:
        raise ValueError('Unknown deliverable')
    def key(r):
        return r['contract'],r['date'],' '.join(r['work'].casefold().split())
    for other in rows:
        if other is not existing and 'Excluded' not in (other['status'],data['status']) and key(other)==key(data):
            return other['id']
    if data['status']=='Confirmed':
        total=sum(Decimal(r['quantity']) for r in rows if r is not existing and r['date']==data['date']
                  and r['unit']==data['unit'] and r['status']=='Confirmed')
        if total+Decimal(data['quantity'])>(24 if data['unit']=='hour' else 1):
            raise ValueError('Check total for date')
    if existing:existing.update(data)
    else:rows.append(data)
    return None

def month_rows(rows,month,contract):
    if not re.fullmatch(r'\d{4}-\d{2}',month):raise ValueError('Invalid month')
    dt.date.fromisoformat(month+'-01')
    return sorted((r for r in rows if r['date'].startswith(month) and
                   (not contract or r['contract']==contract)),key=lambda r:(r['date'],r['contract']))

def excel(rows,contracts):
    """Minimal OOXML with typed date/quantity cells. All external text stays literal."""
    rows=[r for r in rows if r['status']=='Confirmed']
    if not rows:raise ValueError('No confirmed entries')
    main='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    def links(pairs):
        return '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(
            f'<Relationship Id="rId{i}" Type="{rel}/{kind}" Target="{path}"/>' for i,(kind,path) in enumerate(pairs,1))+'</Relationships>'
    def cell(value,style=0):
        if isinstance(value,(int,Decimal)):return f'<c s="{style}"><v>{value}</v></c>'
        return f'<c t="inlineStr" s="{style}"><is><t>{escape(value)}</t></is></c>'
    headers=('Date','Project','Contract','Work performed','Quantity','Unit','Deliverable','Work order','Source','Entry ID')
    body=['<row ht="24" customHeight="1">'+''.join(cell(v,1) for v in headers)+'</row>']
    for row in rows:
        date=(dt.date.fromisoformat(row['date'])-dt.date(1899,12,30)).days
        values=(date,contracts[row['contract']]['project'],row['contract'],row['work'],Decimal(row['quantity']),
                row['unit'],row['milestone'],row['order'],row['source'],row['id'])
        height=min(405,16*(2+len(row['work'])//58))
        body.append(f'<row ht="{height}" customHeight="1">'+''.join(cell(v,2 if j==0 else 3) for j,v in enumerate(values))+'</row>')
    widths=(16,16,21,68,13,11,20,24,13,38)
    columns=''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i,w in enumerate(widths,1))
    data=io.BytesIO()
    with ZipFile(data,'w',ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'+''.join(
            f'<Override PartName="/xl/{name}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml"/>' for name,kind in [('workbook','sheet.main'),('worksheets/sheet1','worksheet'),('styles','styles')])+'</Types>')
        z.writestr('_rels/.rels',links([('officeDocument','xl/workbook.xml')]))
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet name="Confirmed time" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',links([('worksheet','worksheets/sheet1.xml'),('styles','styles.xml')]))
        z.writestr('xl/styles.xml',f'''<styleSheet xmlns="{main}"><fonts count="2"><font><sz val="11"/><name val="Aptos"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Aptos"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF164656"/></patternFill></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="4"><xf xfId="0"/><xf xfId="0" fontId="1" fillId="2" applyFill="1" applyFont="1"/><xf xfId="0" numFmtId="14" applyNumberFormat="1"/><xf xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>''')
        z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{columns}</cols><sheetData>{"".join(body)}</sheetData><autoFilter ref="A1:J{len(body)}"/></worksheet>')
    return data.getvalue()
