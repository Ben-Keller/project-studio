"""Curate app visuals independently of registration. See docs/App-Visuals.md."""
import argparse, datetime, hashlib, html, json, math, os, re, tempfile
from pathlib import Path
import sys
if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import visual_activity
from app.paths import catalog_path
if __name__ != '__main__' or not {'--check','--reviewed','--brief'} & set(sys.argv):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1] / 'Project Media'
SIZE = 1920,1080
PALETTE = ('2b75a1','166866','a44b37','574590','9a5630','305a9d','226354','694577')
def gradient(accent):
    # Small procedural backdrop, upscaled before compositing the source.
    rgb=bytes.fromhex(accent)
    base=Image.new('RGB',(160,90))
    base.putdata([tuple(int(10+8*k+c*(.13+.95*math.exp(-((x-122)**2+(y+3)**2)/5100)
                        +.42*math.exp(-((x-8)**2+(y-85)**2)/2200))) for k,c in enumerate(rgb))
                  for y in range(90) for x in range(160)])
    return base.resize(SIZE,Image.Resampling.BICUBIC)

def artwork(canvas,slug,title):
    draw=ImageDraw.Draw(canvas)
    ink='#d7fff3'
    font='/System/Library/Fonts/Avenir Next.ttc'
    face=lambda size:ImageFont.truetype(font,size,index=2)
    while draw.textlength(title,font=face(106))>2600 and ' · ' in title:
        title=title.split(' · ')[0]
    words=title.split()
    lines=[words[0]]
    for word in words[1:]:
        if draw.textlength(lines[-1]+' '+word,font=face(106))>950:lines.append(word)
        else:lines[-1]+=' '+word
    draw.multiline_text((140,486-75*(len(lines)-1)),'\n'.join(lines),fill='#ffffff',font=face(106),spacing=0)
    draw.line((145,400-75*(len(lines)-1),248,400-75*(len(lines)-1)),fill=ink,width=7)
    if slug=='wordz':
        for n,c in enumerate('WORDZ'):
            x=1120+n*126;y=440+int(96*math.sin(n*1.75))
            draw.rounded_rectangle((x,y,x+114,y+134),16,fill=ink)
            draw.text((x+57,y+66),c,fill='#21304a',font=face(75),anchor='mm')
    elif slug=='autopremiere':
        for i in range(7):
            x=1110+i%2*55;y=310+i*68
            for j,w in enumerate([120+i*19,220-i*15,136]):
                draw.rounded_rectangle((x,y,x+w,y+53),8,fill=[ink,'#85b2df','#fbad78'][(i+j)%3]);x+=w+9
        draw.line((1422,245,1422,830),fill='white',width=5)
        draw.polygon([(1400,245),(1444,245),(1422,279)],fill='white')
    elif slug=='energy-socials-analytics':
        for i in range(19):
            x=1120+i*34;h=170+i*9+int(115*math.cos(i*.52))
            draw.rounded_rectangle((x,750-h,x+19,750),9,fill=ink)
    elif slug not in ('energy-ai','gnod'):
        seed=int(hashlib.sha256(slug.encode()).hexdigest()[:8],16)
        for i in range(27):
            a=i*math.pi/13.5
            if seed%3==0:
                r=260-i*6
                x=1420+78*math.cos(a);y=540+78*math.sin(a)
                draw.ellipse((x-r,y-r,x+r,y+r),outline=ink,width=3)
            elif seed%3==1:
                draw.line([(1130+t,350+i*16+87*math.sin(t/(50+seed%30)+i*.11)+30*math.cos(i*.18+t/41)) for t in range(630)],ink,4)
            else:
                r=295-i*6
                draw.regular_polygon((1440,540,r),3+seed%5,rotation=i*(1+seed%4),outline=ink,width=3)
    else:
        for i in range(36):
            a=i*math.pi/18
            if slug=='gnod':
                x,y=1440+300*math.cos(a),540+300*math.sin(a)
                draw.line((x,y,1440+300*math.cos(3*a),540+300*math.sin(3*a)),ink,2)
                draw.ellipse((x-8,y-8,x+8,y+8),fill=ink)
            else:
                r=1+i*8
                draw.line([(1440+r*math.cos(t/50)+42*math.cos(t/25+a),540+r*math.sin(t/50)+55*math.sin(t/17+a)) for t in range(316)],ink,3)

def render(slug,title,kind,picture):
    pal=PALETTE[int(hashlib.sha256(slug.encode()).hexdigest()[:4],16)%len(PALETTE)]
    canvas=gradient(pal)
    if kind=='art':
        artwork(canvas,slug,title)
    elif kind=='photo':
        canvas=ImageOps.fit(picture,SIZE,method=Image.Resampling.LANCZOS)
    else:
        layer=ImageOps.contain(picture,(1640,885),method=Image.Resampling.LANCZOS)
        w,h=layer.size
        x,y=(1920-w)//2,(1080-h)//2
        mask=Image.new('L',SIZE)
        ImageDraw.Draw(mask).rounded_rectangle((x-6,y-6,x+w+6,y+h+6),24,fill=177)
        shadow=Image.new('L',SIZE);shadow.paste(mask,(0,24))
        canvas.paste((0,5,19),(0,0,*SIZE),shadow.filter(ImageFilter.GaussianBlur(36)))
        canvas.paste((228,242,250),(0,0,*SIZE),mask)
        clip=Image.new('L',layer.size);ImageDraw.Draw(clip).rounded_rectangle((0,0,w-1,h-1),19,fill=255)
        canvas.paste(layer,(x,y),clip)
    return canvas

# Frameglass Multi-Device Studio stills. Screen corners refer to the original
# 1280 × 720 frames. Refuse a changed plate until its screen masks are reviewed.
PLATES={
    'laptop':(4,'798489df3bf5095f75c0dba2aa9976e4bd605c1b3c51ab7510f3d57993e36a8b',
              (208,6,1104,510),[(455,101,906,115,883,409,453,381)]),
    'duo':(8,'a7f3a10c93ce0938e65557db8e2cfb00632244a94a1644cd36e91d17bdb08b1c',
           (0,30,1120,660),[(248,99,735,99,718,449,226,417),(627,258,813,263,800,636,629,618)]),
    'trio':(21,'f17b4a5ce8c753c5090278d13b3c412488894dae54736c44f3655e71be186d44',
            (95,69,1183,681),[(305,214,712,214,711,482,291,478),(822,179,1081,178,1063,533,815,527),
                              (673,328,809,328,804,607,673,604)])
}


def frameglass(layout,images):
    n,digest,crop,screens=PLATES[layout]
    path=Path.home()/f'Documents/Frameglass/native-reference/devices-3d/native-{n}.png'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        raise ValueError('Frameglass plate changed. Review screen placement before export.')
    with Image.open(path) as raw:
        plate=raw.convert('RGB')
    # Keep the original bezel and hinge where devices overlap.
    if layout=='trio':
        # Remove reflections of the demo footage from the studio floor.
        plate.paste(plate.crop((815,545,1070,553)).resize((255,155)),(815,553))
        plate.paste(plate.crop((110,618,810,622)).resize((700,78)),(110,622))
    canvas=plate.copy()
    for i,(im,quad) in enumerate(zip(images,screens)):
        x0,y0,x1,y1,x2,y2,x3,y3=quad
        if i==0 and layout!='laptop':
            box=(621,248,820,642) if layout=='duo' else (668,320,814,610)
            mask=Image.new('L',plate.size)
            ImageDraw.Draw(mask).rounded_rectangle(box,18,fill=255)
            occlusion=mask
        # Fit the real screenshot before projecting it onto the screen plane.
        w,h=x1-x0,max(y2-y1,y3-y0)
        surface=ImageOps.fit(im,(w,h),method=Image.Resampling.LANCZOS,centering=(.5,0))
        mask=Image.new('L',(w,h))
        ImageDraw.Draw(mask).rounded_rectangle((0,0,w-1,h-1),17 if im.width<im.height*.6 else 4,fill=255)
        # Solve the inverse perspective transform from frame to texture coordinates.
        rows=[]
        for x,y,u,v in [(x0,y0,0,0),(x1,y1,w,0),(x2,y2,w,h),(x3,y3,0,h)]:
            rows.extend([[x,y,1,0,0,0,-u*x,-u*y,u],[0,0,0,x,y,1,-v*x,-v*y,v]])
        for j in range(8):
            pivot=max(range(j,8),key=lambda k:abs(rows[k][j]))
            rows[j],rows[pivot]=rows[pivot],rows[j]
            rows[j]=[v/rows[j][j] for v in rows[j]]
            for k in range(8):
                if k!=j:rows[k]=[a-rows[k][j]*b for a,b in zip(rows[k],rows[j])]
        args=(plate.size,Image.Transform.PERSPECTIVE,[row[-1] for row in rows],Image.Resampling.BICUBIC)
        canvas.paste(surface.transform(*args),(0,0),mask.transform(*args))
        if i==0 and layout!='laptop':canvas.paste(plate,(0,0),occlusion)
    if layout=='duo':
        edge=Image.new('L',plate.size)
        ImageDraw.Draw(edge).polygon([(619,605),(667,611),(662,631),(620,629)],fill=255)
        canvas.paste(plate,(0,0),edge)
    return canvas.crop(crop).resize(SIZE,Image.Resampling.LANCZOS)


def compose(slug,title,kind,images,guide,focus):
    choice=re.findall(r'^Cover: (.+)$',guide,re.M)
    if len(choice)>1:raise ValueError('Choose one cover composition')
    layout=choice[0] if choice else {3:'mosaic',2:'stack' if kind=='screen' else 'split'}.get(len(images),'solo')
    if layout=='solo':
        return layout,render(slug,title,kind,images[0] if images else None)
    if layout in PLATES:
        expected={'laptop':['wide'],'duo':['wide','phone'],'trio':['wide','tablet','phone']}[layout]
        shapes={'wide':(1.3,1.85),'phone':(.4,.55),'tablet':(.62,.83)}
        if kind!='screen' or len(images)<len(expected) or any(
                not shapes[key][0]<=im.width/im.height<=shapes[key][1] for key,im in zip(expected,images)):
            raise ValueError('Use real desktop, tablet and phone screenshots in the order required by the cover')
        return layout,frameglass(layout,images)
    if layout not in ('split','mosaic','stack','pair','inset') or len(images)<(3 if layout=='mosaic' else 2):
        raise ValueError('Check Cover layout and number of images in SHOTS.md')
    accent=PALETTE[int(hashlib.sha256(slug.encode()).hexdigest()[:4],16)%len(PALETTE)]
    canvas=gradient(accent)
    def tile(im,box,center=(.5,.5),floating=False):
        x,y,w,h=box
        if floating:
            layer=ImageOps.contain(im,(w,h),Image.Resampling.LANCZOS)
            x+=(w-layer.width)//2;y+=(h-layer.height)//2
            w,h=layer.size
            shadow=Image.new('L',SIZE)
            ImageDraw.Draw(shadow).rounded_rectangle((x-5,y+12,x+w+5,y+h+29),28,fill=92 if layout=='pair' else 170)
            canvas.paste((0,4,14),(0,0,*SIZE),shadow.filter(ImageFilter.GaussianBlur(32)))
            ImageDraw.Draw(canvas).rounded_rectangle((x-4,y-4,x+w+3,y+h+3),27,fill='#c5d4df')
        else:
            layer=ImageOps.fit(im,(w,h),method=Image.Resampling.LANCZOS,centering=center)
        mask=Image.new('L',(w,h))
        ImageDraw.Draw(mask).rounded_rectangle((0,0,w-1,h-1),24,fill=255)
        canvas.paste(layer,(x,y),mask)
    if layout=='pair':
        canvas=Image.blend(canvas,Image.new('RGB',SIZE,'#e9eef1'),.91)
        tile(images[0],(52,38,892,810),floating=True)
        tile(images[1],(976,180,892,810),floating=True)
    elif layout=='inset':
        canvas=ImageOps.fit(images[0],SIZE,method=Image.Resampling.LANCZOS,centering=focus)
        tile(images[1],(1080,460,765,550),floating=True)
    elif layout=='stack':
        tile(images[0],(78,62,1380,860),floating=True)
        tile(images[1],(900,416,946,585),floating=True)
    elif layout=='mosaic':
        tile(images[0],(46,46,1132,988),focus)
        tile(images[1],(1202,46,672,482))
        tile(images[2],(1202,552,672,482))
    else:
        tile(images[0],(42,42,1176,996),focus)
        tile(images[1],(1242,42,636,996))
    return layout,canvas


def clean(path):
    with Image.open(path) as raw:
        if raw.width*raw.height>50000000 or min(raw.size)<260:raise ValueError('Check source dimensions')
        image=ImageOps.exif_transpose(raw)
        image.thumbnail((3000,2400),Image.Resampling.LANCZOS)
        out=Image.new('RGB',image.size,'white')
        if 'A' in image.getbands() or 'transparency' in image.info:
            rgba=image.convert('RGBA');out.paste(rgba,mask=rgba.getchannel('A'))
        else:out.paste(image.convert('RGB'))
        return out

KINDS={'screen':'Interface','photo':'Photography / artwork','graphic':'Graphic','art':'Concept artwork'}

def read_guide(path):
    if path.is_symlink() or not path.is_file():raise ValueError('Supply a local shot guide with --guide')
    text=path.read_text()
    title=re.findall(r'^Feature: (.+)$',text,re.M)
    focus=re.findall(r'^Focus: (\d{1,3}) (\d{1,3})$',text,re.M)
    if len(title)!=1 or not title[0].strip() or len(title[0])>55 or len(focus)!=1 or max(map(int,focus[0]))>100:
        raise ValueError('Expected Feature: short title and Focus: X Y in percentages')
    portrait=re.findall(r'^Portrait:(.*)$',text,re.M) or [' 1 crop']
    if len(portrait)!=1 or not re.fullmatch(r' [123] (crop|fit)',portrait[0]):
        raise ValueError('Expected Portrait: 1 crop or Portrait: 2 fit, etc.')
    number,mode=portrait[0].split()
    return text,title[0],tuple(int(v)/100 for v in focus[0]),int(number),mode

def variations(stage,hero,images,kind,title,focus,number,mode):
    def label(canvas,at,text,size,color,limit):
        draw=ImageDraw.Draw(canvas)
        while True:
            font=ImageFont.truetype('/System/Library/Fonts/Avenir Next.ttc',size,index=2)
            if draw.textlength(text,font=font)<=limit:break
            size-=1
        draw.text(at,text,font=font,fill=color,anchor='lm')

    if number>max(len(images),1):raise ValueError('Portrait source missing. Update SHOTS.md')
    source=images[number-1] if images else hero.crop((1040,100,1860,980))
    def detail(size,zoom):
        x,y=focus if images else (.5,.5)
        scale=min(source.width/size[0],source.height/size[1])/zoom
        w,h=[round(v*scale) for v in size]
        left=max(0,min(source.width-w,round(source.width*x-w/2)))
        top=max(0,min(source.height-h,round(source.height*y-h/2)))
        return source.resize(size,Image.Resampling.LANCZOS,box=(left,top,left+w,top+h))

    paper='#f7f5ee'
    ink='#162938'
    portrait=Image.new('RGB',(1080,1350),paper)
    label(portrait,(60,77),KINDS[kind].upper()+('   /   DETAIL' if mode=='crop' else '   /   FEATURE'),26,ink,950)
    label(portrait,(55,186),title,91,ink,964)
    if mode=='fit':
        layer=ImageOps.contain(source,(960,1000),Image.Resampling.LANCZOS)
        portrait.paste(layer,((1080-layer.width)//2,790-layer.height//2))
    else:
        portrait.paste(detail((960,1000),1.08),(60,290))
    portrait.save(stage/'feature.jpg',quality=92,subsampling=0)
    board=Image.new('RGB',SIZE,ink)
    label(board,(72,88),title,54,paper,1060)
    label(board,(1230,88),KINDS[kind].upper()+('   /   VIEWS' if len(images)>1 else '   /   FULL + DETAIL'),24,paper,616)
    ImageDraw.Draw(board).line((72,160,1848,160),fill='#58717d',width=2)
    slots=[(72,212,1110,796)]
    slots+=([(1220,212,628,382),(1220,626,628,382)] if len(images)==3 else [(1220,212,628,796)])
    for im,(x,y,w,h) in zip(images or [hero],slots):
        layer=ImageOps.contain(im,(w,h),Image.Resampling.LANCZOS)
        board.paste(layer,(x+(w-layer.width)//2,y+(h-layer.height)//2))
    if len(images)<=1:board.paste(detail((628,796),1.32),(1220,212))
    board.save(stage/'board.jpg',quality=92,subsampling=0)


SCREEN_KEY=r'(?:desktop|phone|tablet)(?:-[a-z0-9]+){0,6}'


def device_set(target,stage,previous,updates,text):
    """Keep reviewed device shots independent of the editorial image selection."""
    records=dict(previous.get('screens',{}))
    for key in sorted(records.keys() | updates.keys()):
        if not re.fullmatch(SCREEN_KEY,key) or len(key)>64:
            raise ValueError('Use desktop, tablet, phone or a named variant such as phone-menu')
        name='view-'+key+'.jpg'
        out=stage/name
        if key in updates:
            path=Path(updates[key]).expanduser().resolve(strict=True)
            if target.parent in path.parents:raise ValueError('Keep capture originals outside the gallery')
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            im=clean(path)
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Capture changed during import')
            im.save(out,quality=94,subsampling=0,optimize=True)
            records[key]=dict(source=str(path).replace(str(Path.home())+'/','~/'),sha256=digest,
                              size=list(im.size),file=name,export_sha256=hashlib.sha256(out.read_bytes()).hexdigest())
        else:
            old=target/name
            if old.is_symlink() or not old.is_file():raise ValueError('Missing device shot: '+name)
            data=old.read_bytes()
            if hashlib.sha256(data).hexdigest()!=records[key]['export_sha256']:
                raise ValueError('Device shot edited externally. Re-import '+key)
            out.write_bytes(data)
    layout=re.findall(r'^Device render: (.+)$',text,re.M)
    if not layout:return records,None
    if len(layout)!=1 or layout[0] not in ('duo','trio'):raise ValueError('Choose duo or trio')
    order=['desktop','tablet','phone'] if layout[0]=='trio' else ['desktop','phone']
    if not all(key in records for key in order):raise ValueError('Missing required shots for '+layout[0])
    images=[]
    for key in order:
        im=clean(stage/('view-'+key+'.jpg'))
        # A long page can supply the first viewport only at its original width.
        crop=re.search(r'^Viewport '+key+r': (\d+)x(\d+)$',text,re.M)
        if crop:
            width,height=map(int,crop.groups())
            if width<300 or height<260 or height*im.width>width*im.height+width:
                raise ValueError('Invalid viewport for '+key)
            im=im.crop((0,0,im.width,round(height*im.width/width)))
        if key=='desktop' and 1.2<=im.width/im.height<1.3:
            im=ImageOps.pad(im,(round(1.5*im.height),im.height),color='#0e1724')
        images.append(im)
    _,device=compose('','','screen',images,'Cover: '+layout[0],(.5,.5))
    device.save(stage/'devices.jpg',quality=93,subsampling=0,optimize=True)
    return records,device


def curate(root,slug,title,code,kind,note,files,guide=None,expected=None,screens=None):
    if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,99}',slug):raise ValueError('Invalid app ID')
    if not title or not note or kind not in ('art','photo','screen','graphic'):raise ValueError('Missing label or description')
    if len(files)>3 or bool(files)==(kind=='art'):raise ValueError('Provide 1–3 reviewed images or none for artwork')
    if root.is_symlink():raise ValueError('Expected a local folder')
    root.mkdir(exist_ok=True)
    target=root/slug
    if target.is_symlink():raise ValueError('Refusing linked folder')
    text,feature,focus,number,mode=read_guide(guide or target/"SHOTS.md")
    previous={}
    if target.exists():
        old=target/'media.json'
        if old.is_symlink() or not old.is_file():raise ValueError('Existing folder is not a media set')
        previous=json.loads(old.read_text())
        if previous.get('id')!=slug:raise ValueError('Media ID mismatch')
    stamp=datetime.datetime.now(datetime.timezone.utc)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage=Path(temp)/slug;stage.mkdir()
        sources=[];images=[]
        (stage/'SHOTS.md').write_text(text)
        for i,path in enumerate(files,1):
            path=Path(path).resolve(strict=True)
            if root in path.parents:raise ValueError('Use original inputs outside the gallery')
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            if expected is not None and expected[i-1]['sha256']!=before:
                raise ValueError('Source changed. Review and explicitly supply all selected images.')
            if any(item['sha256']==before for item in sources):raise ValueError('Choose distinct images')
            im=clean(path)
            if hashlib.sha256(path.read_bytes()).hexdigest()!=before:raise ValueError('Source changed during export')
            images.append(im)
            name=f'{slug}-{i:02}.jpg'
            im.save(stage/name,quality=94,subsampling=0,optimize=True)
            sources.append(dict(file=name,source=str(path).replace(str(Path.home())+'/','~/'),sha256=before))
        views,device=device_set(target,stage,previous,screens or {},text)
        if re.search(r'^Cover: devices$',text,re.M):
            if device is None:raise ValueError('Choose a Device render first')
            layout,hero='devices',device
        else:
            layout,hero=compose(slug,title,kind,images,text,focus)
        variations(stage,hero,images,kind,feature,focus,number,mode)
        hero.save(stage/'cover.jpg',quality=93,subsampling=0,optimize=True)
        hero.resize((768,432),Image.Resampling.LANCZOS).save(stage/'card.jpg',quality=86,optimize=True)
        meta=dict(id=slug,title=title,cover_layout=layout,render_guide_sha256=hashlib.sha256(text.encode()).hexdigest(),project=code,kind=kind,caption=note,updated=stamp.astimezone().date().isoformat(),sources=sources,renders=["cover","feature","board"])
        if views:meta['screens']=views
        for path in stage.glob('*.jpg'):
            with Image.open(path) as test:test.verify()
        if target.exists():
            if old.is_symlink() or json.loads(old.read_text())!=previous:raise ValueError('Media set changed during export')
            for field in ('activity','brief_sha256'):
                if field in previous:meta[field]=previous[field]
            if {p.name for p in target.iterdir()}=={p.name for p in stage.iterdir()}|{'media.json'} and all((target/p.name).read_bytes()==p.read_bytes() for p in stage.iterdir()) and dict(json.loads(old.read_text()),updated=meta['updated'])==meta:return
        (stage/'media.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False)+'\n')
        archive=None
        if target.exists():
            history=root/'History'
            if history.is_symlink():raise ValueError('Refusing linked history')
            history.mkdir(exist_ok=True)
            archive=history/(slug+'-'+stamp.strftime('%Y%m%dT%H%M%S%fZ'))
            target.rename(archive)
        try:stage.rename(target)
        except BaseException:
            if archive:archive.rename(target)
            raise

def index(root):
    rows=[]
    for file in root.glob('*/media.json'):
        if file.is_symlink() or file.parent.is_symlink():continue
        row=json.loads(file.read_text())
        if row['id']!=file.parent.name or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,99}',row['id']):continue
        rows.append(row)
    rows.sort(key=lambda row:row['title'].casefold())
    esc=html.escape
    cards=[]
    for row in rows:
        slug=row['id'];name=esc(row['title']);label=esc(row['project'] or slug)
        kind=KINDS[row['kind']]
        extras=''.join(f'<a href="{slug}/{key}.jpg">{title}</a>' for key,title in
                       [('feature','Portrait'),('board','Board')] if (root/slug/(key+'.jpg')).is_file())
        brief=''
        folder=root/slug
        guide=folder/'SHOTS.md'
        if guide.is_file() and not guide.is_symlink():
            brief=f'<details><summary>Shot guide</summary><pre>{esc(guide.read_text())}</pre><a href="{slug}/SHOTS.md">Open SHOTS.md</a></details>'
        previews=''
        if row.get('renders')==['cover','feature','board']:
            previews=f'<section><a href="{slug}/feature.jpg"><img loading="lazy" alt="{name} portrait" width="1080" height="1350" src="{slug}/feature.jpg"></a><a href="{slug}/board.jpg"><img loading="lazy" alt="{name} board" width="1920" height="1080" src="{slug}/board.jpg"></a></section>'
        links=''.join(f'<a href="{slug}/{slug}-{i:02}.jpg">Image {i}</a>' for i in range(1,len(row['sources'])+1))
        screens=[key for key in sorted(row.get('screens',{})) if re.fullmatch(SCREEN_KEY,key)]
        if screens:
            if (folder/'devices.jpg').is_file():extras+=f'<a href="{slug}/devices.jpg">Devices</a>'
            thumbs=''.join(f'<a href="{slug}/view-{key}.jpg"><img loading="lazy" src="{slug}/view-{key}.jpg" alt="{name} {key}">{key.replace("-"," ").title()}</a>' for key in screens)
            brief=f'<details><summary>Device views ({len(screens)})</summary><div class="views">{thumbs}</div></details>'+brief
        devices=' '.join(sorted({key.split('-')[0] for key in screens}))
        if (folder/'devices.jpg').is_file():devices+=' render'
        cards.append(f"""<article data-id="{slug}" data-devices="{devices}"><a href="{slug}/cover.jpg"><img loading="lazy" width="768" height="432" alt="{name}" src="{slug}/card.jpg"></a>
        <div><small>{label} &nbsp; / &nbsp; {kind}</small><h2>{name}</h2><p>{esc(row['caption'])}</p>{previews}{brief}
        <footer><a href="{slug}/cover.jpg">Cover</a>{extras}{links}<time>{esc(row['updated'])}</time></footer></div></article>""")
    page="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Project Media</title><style>
*{box-sizing:border-box}body{margin:0;background:#edf0f1;color:#16282f;font:15px/1.45 -apple-system,system-ui,sans-serif;padding:4vw}
header,footer{display:flex;align-items:center;gap:16px;flex-wrap:wrap}header{justify-content:space-between}
h1{font-size:clamp(32px,4vw,70px);letter-spacing:-.055em;margin:0}input,select{font:inherit;border:1px solid #cbced0;background:white;border-radius:24px;padding:12px 20px;max-width:100%;width:320px}
main{display:grid;gap:24px;grid-template-columns:repeat(auto-fill,minmax(min(100%,350px),1fr));margin-top:32px}
article{background:white;border-radius:16px;overflow:hidden;display:flex;flex-direction:column}article[hidden]{display:none}img{display:block;width:100%;height:auto}
div{padding:22px;display:flex;flex-direction:column;flex:1}small{color:#386563;font-weight:600;letter-spacing:.04em}h2{font-size:23px;letter-spacing:-.035em;margin:6px 0 0}
.views{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;padding:12px 0;font-size:12px}.views img{height:134px;object-fit:contain;background:#edf0f1;margin-bottom:5px}section{display:grid;grid-template-columns:9fr 20fr;gap:8px}details{margin:16px 0}summary{cursor:pointer;color:#116067;font-weight:600}pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}article{min-width:0}p{color:#4a616b;margin:8px 0 24px}footer{margin-top:auto;font-size:13px;border-top:1px solid #eee;padding-top:14px}a{color:#116067}time{margin-left:auto;color:#65757b}
</style><header><h1>Project Media</h1><input type="search" aria-label="Filter projects" placeholder="Search by name, code or app ID"><select aria-label="Device filter"><option value="">All media</option><option value="render">Device renders</option><option value="phone">Phone views</option><option value="tablet">Tablet views</option></select></header>
<p>Open a cover or image to reuse it. Check permissions and visible details before sharing outside your workspace.</p><main>"""+''.join(cards)+"""</main>
<script>
const search=document.querySelector('input'),device=document.querySelector('select');
function filter(){
  for(const card of document.querySelectorAll('article')){
    const text=card.dataset.id+' '+card.querySelector('small').textContent+' '+card.querySelector('h2').textContent;
    card.hidden=!text.toLowerCase().includes(search.value.trim().toLowerCase())||!card.dataset.devices.includes(device.value);
  }
}
search.oninput=device.onchange=filter;
</script></html>"""
    with tempfile.NamedTemporaryFile(mode='w',dir=root,delete=False) as out:out.write(page)
    Path(out.name).replace(root/'index.html')
    # The gallery can be on a protected volume. Notify Studio through its own state.
    from app.workspace import atomic_json, project_media_root, preview_root
    from app.paths import state_root
    from release.gallery_cache import publish_previews
    if root == project_media_root():
        try:
            if root != preview_root():
                publish_previews(root, state_root())
            atomic_json(catalog_path().with_name('media-revision.json'), {'version': 1})
        except (OSError, ValueError) as error:
            print(f'Visuals saved. Studio preview refresh failed. {error}', file=sys.stderr)

def activity(slug=None,reviewed=False):
    catalog=json.loads(catalog_path().read_text())
    cards={a['slug']:a for group in ('apps','links','planned') for a in catalog[group]}
    if slug and slug not in cards:raise ValueError('No registered app with that ID')
    counts={}
    for key in sorted([slug] if slug else cards):
        if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,99}',key):raise ValueError('Invalid ID')
        folder=ROOT/key
        file=folder/'media.json'
        try:
            if ROOT.is_symlink() or folder.is_symlink() or file.is_symlink():raise ValueError('Linked pack')
            before=file.read_bytes() if file.exists() else b'{}'
            meta=json.loads(before)
            if not isinstance(meta,dict) or meta.get('id')!=key:raise ValueError('Missing or invalid media pack')
            if reviewed:
                meta['activity']=visual_activity.snapshot(folder,cards[key])
                meta['brief_sha256']=hashlib.sha256((folder/'SHOTS.md').read_bytes()).hexdigest()
                with tempfile.NamedTemporaryFile(mode='w',dir=folder,delete=False) as tmp:
                    json.dump(meta,tmp,indent=2,ensure_ascii=False)
                    tmp.write('\n')
                if file.read_bytes()!=before:
                    Path(tmp.name).unlink()
                    raise ValueError('Media changed during review')
                Path(tmp.name).replace(file)
                print('Visual baseline saved for',key)
                return
            state,reason=visual_activity.status(folder,cards[key],meta)
            required=['card.jpg','cover.jpg','board.jpg','feature.jpg','SHOTS.md']
            required.extend('view-'+key+'.jpg' for key in meta.get('screens',{}) if re.fullmatch(SCREEN_KEY,key))
            if meta.get('screens') and (folder/'SHOTS.md').is_file() and not (folder/'SHOTS.md').is_symlink() and 'Device render:' in (folder/'SHOTS.md').read_text():
                required.append('devices.jpg')
            if any(not (folder/name).is_file() for name in required):
                state,reason='review','Incomplete visual pack'
        except (OSError,ValueError,RuntimeError):
            if reviewed:raise
            state,reason='review','Missing or unreadable media pack'
        counts[state]=counts.get(state,0)+1
        if state!='unchanged' or slug:print(state,key,'·',reason)
    print(' · '.join(f'{count} {state}' for state,count in sorted(counts.items())))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('slug',nargs='?')
    modes=cli.add_mutually_exclusive_group()
    modes.add_argument('--check',action='store_true',help='Check UI activity across all apps or one ID')
    modes.add_argument('--reviewed',action='store_true',help='Save the current UI baseline after visual review')
    cli.add_argument('files',type=Path,nargs='*')
    cli.add_argument('--guide',type=Path,help='Import a local SHOTS.md for the first export or replace a brief')
    modes.add_argument('--brief',action='store_true',help='Print the current capture instructions without exporting')
    cli.add_argument('--screen',action='append',default=[],metavar='ROLE=PATH',help='Add a reviewed device image, e.g. phone-menu=/path/menu.png')
    cli.add_argument('--title')
    cli.add_argument('--code')
    cli.add_argument('--kind',choices=('screen','photo','graphic','art'))
    cli.add_argument('--caption')
    args=cli.parse_args()
    if args.check or args.reviewed:
        if args.reviewed and not args.slug:cli.error('Review one app at a time')
        if args.files or args.screen or args.guide or args.kind or args.title or args.caption or args.code:cli.error('Check and review separately from exporting')
        try:activity(args.slug,args.reviewed)
        except (OSError,ValueError,RuntimeError) as error:cli.error(str(error))
        cli.exit()
    if not args.slug or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,99}',args.slug):cli.error('Use one app ID')
    folder=ROOT/args.slug
    if ROOT.is_symlink() or folder.is_symlink() or (folder/'media.json').is_symlink():cli.error('Use local folders')
    if args.brief:
        guide=folder/'SHOTS.md'
        if guide.is_symlink() or not guide.is_file():cli.error('No brief yet. See docs/App-Visuals.md')
        print(guide.read_text())
        cli.exit()
    previous=json.loads((folder/'media.json').read_text()) if folder.exists() else {}
    if not previous and not args.guide:cli.error('Create a shot guide first. See docs/App-Visuals.md and supply --guide PATH')
    files=args.files or ([] if args.kind=='art' else [Path(x['source']).expanduser() for x in previous.get('sources',[])])
    if previous.get('activity') and not any((args.files,args.screen,args.title,args.code,args.kind,args.caption,args.guide)):
        cards=json.loads(catalog_path().read_text())['apps']
        item=next((card for card in cards if card['slug']==args.slug),{})
        state,reason=visual_activity.status(folder,item,previous)
        print(reason)
        if state!='unchanged':
            cli.error('Inspect the current UI first. Supply reviewed captures, or use --reviewed if the images still match.')
        if (previous.get('render_guide_sha256',previous.get('brief_sha256'))==hashlib.sha256((folder/'SHOTS.md').read_bytes()).hexdigest()
            and all((folder/name).is_file() for name in ('card.jpg','cover.jpg','feature.jpg','board.jpg'))
            and all((folder/('view-'+key+'.jpg')).is_file() for key in previous.get('screens',{}) if re.fullmatch(SCREEN_KEY,key))
            and ('Device render:' not in (folder/'SHOTS.md').read_text() or (folder/'devices.jpg').is_file())
            and all(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==src['sha256']
                    for path,src in zip(files,previous.get('sources',[])))):
            print('Skipping unchanged visuals.')
            cli.exit()
    kind=args.kind or previous.get('kind')
    if (args.files or args.kind=='art') and not (args.kind and args.caption):cli.error('Specify --kind and --caption for new sources')
    try:
        screens=dict(entry.split('=',1) for entry in args.screen)
        if len(screens)!=len(args.screen):raise ValueError('Duplicate device role')
        curate(ROOT,args.slug,args.title or previous.get('title'),args.code or previous.get('project'),
               kind,args.caption or previous.get('caption'),files,args.guide,None if args.files else previous.get('sources'),screens)
    except (ValueError,OSError) as error:
        cli.error(str(error))
    index(ROOT)
    for name in ('cover.jpg','feature.jpg','board.jpg'):print(folder/name)
