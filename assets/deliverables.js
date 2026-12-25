'use strict';
(()=>{
const $=id=>document.getElementById(id), content=$('content'), modal=$('editor'), fields=$('fields');
const el=(tag,text,cls='')=>{const e=document.createElement(tag);e.className=cls;if(text!=null)e.textContent=text;return e};
const btn=(text,fn,cls)=>{const b=el('button',text,cls);b.type='button';b.onclick=fn;return b};
const line=(...children)=>{const l=el('div',null,'line');l.append(...children);return l};
const group=(...items)=>{const g=line(...items);g.classList.add('group');return g};
const grid=(...items)=>{const g=el('div',null,'formgrid');g.append(...items);return g};
const iso=d=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
const today=()=>iso(new Date()), date=x=>new Date(x+'T12:00:00');
const monthNo=x=>Number(x.slice(0,4))*12+Number(x.slice(5,7))-1;
const startOf=n=>new Date(Math.floor(n/12),n%12,1,12);
const fmt=x=>x?date(x).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'}):'Undated';
const label=c=>c.project+' · '+c.name;
const states=['Verify','Open','In progress','Submitted','Accepted','Cancelled'];
const tones={'Verify':'#f4c780','Open':'#90caf9','In progress':'#83dbff','Submitted':'#c4adff','Accepted':'#75e1bd','Cancelled':'#91a1ab','Overdue':'#ff9699','Draft':'#f4c780','Confirmed':'#75e1bd','Excluded':'#91a1ab'};
const tag=(text,cls='tag')=>{const s=el('span',text,cls);s.style.setProperty('--tone',tones[text]);return s};
const status=i=>i.due&&i.due<today()&&['Open','In progress'].includes(i.status)?'Overdue':i.status;
let db={contracts:[],time:[]},projects=[],page='Timeline',month=today().slice(0,7),mode='',span=9,base=monthNo(today())-2,viewStart=base;
let submit;
const selected=()=>$('contract').value;
const contracts=()=>db.contracts.filter(c=>!selected()||c.id===selected());
const items=()=>contracts().flatMap(c=>c.items.map(i=>({c,i}))).sort((a,b)=>(a.i.due||'9999').localeCompare(b.i.due||'9999'));
function optionSelect(options,value){
 const e=el('select');
 for(const item of options){const [v,name]=Array.isArray(item)?item:[item,item];e.add(new Option(name,v))}
 e.value=value;return e;
}
function input(type,value='',max=180){
 const e=el(type==='textarea'?'textarea':'input');if(type!=='textarea')e.type=type;
 e.maxLength=max;e.value=value;return e;
}
function field(text,control){const l=el('label',text);l.append(control);return l}
const note=text=>$('notice').textContent=text;
async function api(data,path='/api/deliverables'){
 const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
 const result=await response.json();
 if(!response.ok)throw Error(result.error||'Reopen Studio to restore access.');
 if(result.conflict)throw Error('Another session saved changes. Keep your edits separately, then close and refresh before retrying.');
 if(result.duplicate)throw Error('This work is already logged for that contract and day. Edit the existing entry.');
 return result;
}
function update(data){
 const key=selected();
 db=data;
 $('contract').replaceChildren(new Option('All contracts',''),...db.contracts.map(c=>new Option(label(c)+' · '+c.id,c.id)));
 if(db.contracts.some(c=>c.id===key))$('contract').value=key;
 render();
}
async function load(){
 try{
  note('');
  const [snapshot,options]=await Promise.all([api({action:'read'}),api({action:'options'},'/api/directory')]);
  projects=options.projects;update(snapshot);
 }catch(e){note(e.message)}
}
const needsReview=i=>i.status==='Verify'||status(i)==='Overdue'||(!i.due&&['Open','In progress'].includes(i.status));
function render(){
 const all=items();
 $('summary').textContent=contracts().length+' contracts   ·   '+all.length+' deliverables   ·   '+all.filter(x=>status(x.i)==='Overdue').length+' overdue   ·   '+all.filter(x=>needsReview(x.i)).length+' to review';
 for(const b of $('modes').children)b.setAttribute('aria-pressed',String(b.dataset.page===page));
 content.replaceChildren();
 if(!db.contracts.length){content.append(el('p','Add a contract to import the first schedule or enter milestones by hand.','empty'));return}
 if(page==='Timeline')timeline(all);
 if(page==='Agenda')agenda(all);
 if(page==='Timesheets')timesheet();
}
function record(first,second,third,detail,badge,fn){
 const b=btn('',fn,'record'),info=el('span',third);
 info.append(el('small',detail));
 b.append(el('span',first),el('span',second),info,tag(badge));return b;
}
function list(all){
 const box=el('div',null,'scroll');
 for(const {c,i} of all)box.append(record(fmt(i.due),c.project+' · '+i.id,i.title,c.name+(i.reference?' · '+i.reference:''),status(i),()=>edit(c,i.id)));
 if(!all.length)box.append(el('p','No matching deliverables.','empty'));
 content.append(box);
}
function agenda(all){
 const pick=optionSelect([['','All statuses'],'Needs review','Overdue','Undated',...states],mode);
 pick.onchange=()=>{mode=pick.value;render()};
 content.append(line(el('h3','By due date'),pick));
 list(all.filter(({i})=>!mode||(mode==='Needs review'?needsReview(i):mode==='Undated'?!i.due:status(i)===mode)));
}
function timeline(all){
 const move=n=>{viewStart=n;render()};
 const zoom=optionSelect([['3','Quarter'],['6','6 months'],['9','9 months'],['12','Year']],String(span));
 zoom.onchange=()=>{span=Number(zoom.value);move(monthNo(today())-1)};
 const monthName=n=>startOf(n).toLocaleDateString('en-GB',{month:'short',year:'numeric'});
 content.append(line(el('h3',monthName(viewStart)+' – '+monthName(viewStart+span-1)),
   group(btn('‹',()=>move(viewStart-span)),btn('Today',()=>move(monthNo(today())-1)),btn('›',()=>move(viewStart+span)),zoom)));
 const legend=el('div',null,'legend');
 for(const s of ['Overdue','Verify','Open','In progress','Submitted','Accepted','Cancelled'])legend.append(tag(s,'key'));
 content.append(legend);
 const scroller=el('div',null,'scroll'),board=el('div');
 board.style.minWidth=(228+span*83)+'px';scroller.append(board);content.append(scroller);
 function pos(x){
   const m=monthNo(x);
   return 100*(m-viewStart+(date(x)-startOf(m))/(startOf(m+1)-startOf(m)))/span;
 }
 function track(label,axis=false){
   const row=el('div',null,'gridrow'),rail=el('div',null,'track');row.append(label,rail);board.append(row);
   for(let k=0;k<span;k++)rail.append(el('div',axis?monthName(viewStart+k):'','month'));
   const current=pos(today());
   if(current>=0&&current<100){const mark=el('div',null,'today');mark.style.left=current+'%';mark.title='Today';rail.append(mark)}
   return rail;
 }
 track(el('div','Contract  /  project','axis'),true);
 for(const c of contracts()){
   const b=btn(c.name,()=>edit(c),'label');
   b.append(el('small',c.project+' · '+c.id),el('small',c.items.length+' deliverables'));
   const rail=track(b);
   if(c.start&&c.end&&pos(c.end)>=0&&pos(c.start)<100){
     const bar=el('div',null,'duration'),left=Math.max(0,pos(c.start));
     bar.style.left=left+'%';bar.style.width=Math.max(.3,Math.min(100,pos(c.end))-left)+'%';
     bar.title=fmt(c.start)+' – '+fmt(c.end);rail.append(bar);
   }
   const lanes=[],dots=[];
   for(const {i} of all.filter(x=>x.c===c&&x.i.due)){
     const x=pos(i.due);if(x<0||x>=100)continue;
     let lane=lanes.findIndex(last=>(x-last)*span*.83>=32);
     if(lane===-1)lane=lanes.length;
     lanes[lane]=x;
     const dot=btn(String(c.items.indexOf(i)+1),()=>edit(c,i.id),'dot');
     dot.title=i.id+' · '+i.title+' · '+fmt(i.due)+' · '+status(i);
     dot.setAttribute('aria-label',dot.title);
     dot.style.setProperty('--tone',tones[status(i)]);
     dot.style.left='clamp(15px, '+x+'%, calc(100% - 15px))';
     dots.push({dot,lane});rail.append(dot);
   }
   rail.style.minHeight=Math.max(84,lanes.length*32+22)+'px';
   for(const {dot,lane} of dots)dot.style.top='calc(50% + '+((lane-(lanes.length-1)/2)*32)+'px)';
 }
 const shown=all.filter(({i})=>i.due&&pos(i.due)>=0&&pos(i.due)<100);
 content.append(el('p',shown.length+' dated milestones in view. Select a contract to edit its schedule or import an amendment.','muted'));
 const undated=all.filter(x=>!x.i.due);
 if(undated.length){content.append(el('h4','Dates to confirm'));list(undated)}
 content.append(el('h4','Milestones in view'));list(shown);
}
function timesheet(){
 const rows=db.time.filter(r=>(!selected()||r.contract===selected())&&r.date.startsWith(month)).sort((a,b)=>b.date.localeCompare(a.date));
 const period=input('month',month);
 period.setAttribute('aria-label','Reporting month');
 period.onchange=()=>{if(period.value){month=period.value;render()}};
 const move=k=>{month=iso(startOf(monthNo(month)+k)).slice(0,7);render()};
 const total=unit=>Number(rows.reduce((s,r)=>s+(r.status==='Confirmed'&&r.unit===unit?Number(r.quantity):0),0).toFixed(4));
 const exportBtn=btn('Export confirmed .xlsx',async()=>{
   try{
     const r=await api({action:'export',revision:db.revision,month,contract:selected()});
     note('Saved in Work administration / Timesheets / '+r.filename);
   }catch(e){note(e.message)}
 });
 exportBtn.disabled=!rows.some(r=>r.status==='Confirmed');
 content.append(line(group(btn('‹',()=>move(-1)),period,btn('›',()=>move(1))),exportBtn));
 content.append(el('h4',rows.filter(r=>r.status==='Draft').length+' drafts to review   ·   '+total('hour')+' hours   ·   '+total('day')+' days confirmed'));
 content.append(el('p','Review each draft before confirming it. Register entries are read-only. Hours and days stay separate.'));
 const box=el('div',null,'scroll');
 for(const r of rows){
   const desc=[r.source,r.milestone,r.order,r.quantity?r.quantity+' '+r.unit+(Number(r.quantity)===1?'':'s'):'Quantity pending'].filter(Boolean);
   box.append(record(fmt(r.date),r.contract,r.work,desc.join(' · '),r.status,()=>log(r)));
 }
 if(!rows.length)box.append(el('p','No work logged for this month.','empty'));
 content.append(box);
}
function open(title,narrow=false){
 fields.replaceChildren();$('heading').textContent=title;$('error').textContent='';
 $('save').hidden=false;$('save').textContent='Save changes';
 modal.classList.toggle('narrow',narrow);modal.showModal();modal.scrollTop=0;
}
function log(r){
 if(!db.contracts.length){note('Add a contract first.');return}
 open(r?'Review work':'Log work',true);
 const contract=optionSelect(db.contracts.map(c=>[c.id,label(c)+' · '+c.id]),r?.contract||selected()||db.contracts[0].id);
 const day=input('date',r?.date||today()),quantity=input('number',r?.quantity||''),unit=optionSelect(['hour','day'],r?.unit||'hour');
 quantity.step='0.0001';quantity.min='0.0001';quantity.placeholder='Optional for drafts';
 const work=input('textarea',r?.work||'',1400),order=input('text',r?.order||'',80),stage=optionSelect(['Draft','Confirmed','Excluded'],r?.status||'Draft');
 const milestone=el('select');
 function populate(){
   const c=db.contracts.find(x=>x.id===contract.value);
   milestone.replaceChildren(new Option('General contract work',''),...c.items.map(i=>new Option(i.id+' · '+i.title,i.id)));
 }
 contract.onchange=populate;populate();milestone.value=r?.milestone||'';
 fields.append(grid(field('Contract',contract),field('Work date',day)),field('Deliverable',milestone),grid(field('Quantity',quantity),field('Unit',unit),field('Review',stage)),field('Work performed',work),field('Work order reference (optional)',order),el('p','Confirm only verified effort. Check overlap before combining work from several sources.'));
 if(r?.source==='Register'){
   for(const e of fields.querySelectorAll('select,input,textarea'))e.disabled=true;
   $('save').hidden=true;submit=null;return;
 }
 submit=async()=>{
   const entry={id:r?.id,contract:contract.value,date:day.value,quantity:quantity.value,unit:unit.value,status:stage.value,work:work.value,source:r?.source||'Manual',milestone:milestone.value,order:order.value};
   if(!entry.work.trim()||!entry.date||stage.value==='Confirmed'&&!entry.quantity)throw Error('Enter a date and work description. Confirmed work needs a quantity.');
   const result=await api({action:'time',entry,revision:db.revision});
   month=entry.date.slice(0,7);page='Timesheets';$('contract').value=entry.contract;return result;
 };
}
function edit(c,focus){
 open(c?'Edit contract':'New contract');
 const project=optionSelect([['','Choose project'],...projects.map(p=>[p.code,p.code+' · '+p.title])],c?.project||'');
 if(c&&!project.value)project.add(new Option(c.project,c.project,true,true));
 const id=input('text',c?.id||'',64),name=input('text',c?.name||'',100);
 id.disabled=project.disabled=Boolean(c);
 const start=input('date',c?.start||''),end=input('date',c?.end||'');
 fields.append(grid(field('Project',project),field('Contract ID',id),field('Short name',name),field('Start',start),field('End',end)));
 const details=el('details'),file=input('file'),paste=input('textarea'),ref=input('text','',80),message=el('p');
 file.accept='.docx,.pdf,.txt,.md';paste.placeholder='Deliverable 1: Inception report — 28 December 2026';
 ref.placeholder='e.g. Amendment 1';
 details.open=!c;
 const candidates=el('div');
 details.append(el('summary','Import a ToR or amendment'),el('p','Text PDFs, DOCX or pasted schedules. Local extraction only. Check dates and missing outputs against the signed document. Omit financial terms.'),grid(field('Source document · 12 MB maximum',file),field('Source reference',ref)),field('Or paste the schedule',paste));
 const lines=el('div'),editors=[];
 function addRow(i={},saved=false){
   const key=input('text',i.id||'',64),title=input('text',i.title||''),due=input('date',i.due||''),stage=optionSelect(states,i.status||'Verify'),reference=input('text',i.reference||'',80);
   key.disabled=saved;
   const wrap=el('div',null,'editrow');
   const obj={key,title,due,stage,reference,wrap};
   editors.push(obj);
   wrap.append(field('ID',key),field('Deliverable',title),field('Due',due),field('Status',stage),field('Source / change',reference));
   if(!saved)wrap.append(btn('Remove',()=>{wrap.remove();editors.splice(editors.indexOf(obj),1)}));
   lines.append(wrap);
   if(focus&&i.id===focus)requestAnimationFrame(()=>{title.focus();wrap.scrollIntoView({block:'center'})});
   return obj;
 }
 const parse=btn('Extract for review',async()=>{
   parse.disabled=true;message.textContent='Reading schedule…';candidates.replaceChildren();
   try{
     const f=file.files[0];
     if(!f&&!paste.value.trim())throw Error('Choose a ToR or paste its schedule.');
     if(f&&paste.value.trim())throw Error('Choose one source at a time.');
     if(f&&f.size>12*1024*1024)throw Error('Choose a file under 12 MB.');
     const bytes=f?new Uint8Array(await f.arrayBuffer()):new TextEncoder().encode(paste.value);
     let raw='';for(let n=0;n<bytes.length;n+=16384)raw+=String.fromCharCode(...bytes.subarray(n,n+16384));
     const {items}=await api({action:'parse',format:f?f.name.split('.').pop().toLowerCase():'txt',data:btoa(raw)});
     message.textContent=items.length?items.length+' suggestions. Add only verified rows. Revisions keep existing status and require explicit selection.':'No clear milestones. Try pasting numbered deliverables or enter them below.';
     for(const item of items){
       const row=el('div',null,'proposal');
       const targets=optionSelect([['','New milestone'],...editors.map(e=>[e.key.value,e.key.value+' · '+e.title.value])],'');
       const match=item.id&&editors.find(e=>e.key.value.toUpperCase().split('-').pop()===item.id);
       if(match)targets.value=match.key.value;
       else if(!item.id){
         const same=editors.find(e=>e.title.value.toLowerCase().trim()===item.title.toLowerCase().trim());
         if(same)targets.value=same.key.value;
       }
       const previous=el('small');
       const use=btn('Add',()=>{
         const existing=editors.find(e=>e.key.value&&e.key.value===targets.value);
         if(existing){
           existing.title.value=item.title;
           if(item.due)existing.due.value=item.due;
           if(ref.value)existing.reference.value=ref.value;
         }else {
           let n=1;
           while(editors.some(e=>e.key.value.split('-').pop()==='D'+String(n).padStart(2,'0')))n++;
           addRow({...item,id:item.id||'D'+String(n).padStart(2,'0'),reference:ref.value});
         }
         row.remove();message.textContent='Review staged rows below, then save the contract.';
       });
       targets.onchange=()=>{
         const old=editors.find(e=>e.key.value&&e.key.value===targets.value);
         use.textContent=old?'Apply revision':'Add';
         previous.textContent=old?'Current · '+old.title.value+' · '+fmt(old.due.value):'';
       };
       targets.onchange();
       row.append(el('strong',[item.id,item.title,fmt(item.due)].filter(Boolean).join(' · ')),previous,group(targets,use,btn('Skip',()=>row.remove())));
       candidates.append(row);
     }
   }catch(e){message.textContent=e.message}finally{parse.disabled=false}
 });
 details.append(parse,message,candidates);
 fields.append(details,line(el('h4','Milestones'),btn('+ Add milestone',()=>addRow().key.focus())),lines,el('p','Use stable IDs such as D01. Leave uncertain dates blank. Mark retired obligations Cancelled.'));
 if(c){
   for(const i of c.items)addRow(i,true);
   fields.append(group(btn('Open Deliverables ↗',async()=>{
     try{await api({action:'deliverables',id:c.project},'/api/directory')}catch(e){$('error').textContent=e.message}
   })));
 }
 submit=async()=>{
   const items=editors.map(e=>({id:e.key.value.trim(),title:e.title.value.trim(),due:e.due.value,status:e.stage.value,reference:e.reference.value.trim()}));
   if(!id.value.trim()||!project.value||!name.value.trim())throw Error('Select a project and enter contract ID and name.');
   if(start.value&&end.value&&start.value>end.value)throw Error('Check contract dates.');
   if(items.some(i=>!i.id||!i.title)||new Set(items.map(i=>i.id.toLowerCase())).size!==items.length)throw Error('Each milestone needs a unique ID and a title.');
   if(parse.disabled)throw Error('Wait for extraction to finish.');
   if(candidates.childElementCount)throw Error('Add, apply or skip the remaining suggestions.');
   const contract={id:id.value.trim(),project:project.value,name:name.value,start:start.value,end:end.value,items,capture:Boolean(c?.capture)};
   const result=await api({action:'save',contract,existing:c?.id||'',revision:db.revision});
   if(!c){$('contract').value='';page='Timeline';if(start.value)viewStart=monthNo(start.value)}
   return result;
 };
}
$('details').onsubmit=async e=>{
 e.preventDefault();if(!submit)return;
 $('save').disabled=true;
 try{const data=await submit();modal.close();note('');update(data)}
 catch(e){$('error').textContent=e.message}
 finally{$('save').disabled=false}
};
modal.querySelector('.close').onclick=()=>modal.close();
modal.onclose=()=>{fields.replaceChildren();submit=null};
$('contract').onchange=()=>{note('');render()};
$('refresh').onclick=load;
$('register').onclick=async()=>{try{await api({action:'register'},'/api/directory')}catch(e){note(e.message)}};
$('add').onclick=()=>edit();
$('log').onclick=()=>log();
for(const b of $('modes').children)b.onclick=()=>{page=b.dataset.page;note('');render()};
load();
})();
