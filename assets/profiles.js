// Review exactly the fields that can leave the local project record.
(() => {
  const $=id=>document.getElementById(id);
  if(!$('profileExports'))return;
  const dialog=document.createElement('dialog');
  dialog.id='profiles';
  dialog.setAttribute('aria-labelledby','profileTitle');
  dialog.innerHTML=`
    <header><h2 id="profileTitle">Review &amp; export</h2><button id="exitProfiles">Close</button></header>
    <p>Review the text for each profile. Edits require a new review. Files stay on this Mac.</p>
    <div class="profileTools">
      <input type="search" id="profileQuery" placeholder="Find a profile" aria-label="Find a profile">
      <select id="profileFilter" aria-label="Profile status"><option value="">All profiles</option><option value="approved">Reviewed</option><option value="ready">Ready for review</option><option value="missing">Missing details</option></select>
      <button id="allProfiles">Select reviewed</button>
    </div>
    <div id="profilePane"><div id="profileRows"></div><div id="profileDetail"></div></div>
    <footer><select id="profileFormat" aria-label="Export format"><option value="cv">CV entries · TXT</option><option value="case">Case studies · Markdown</option><option value="json">Structured data · JSON</option></select>
      <button id="previewProfiles">Preview</button><button id="saveProfiles">Save file</button></footer>
    <div id="profileStatus" role="status"></div>`;
  document.body.append(dialog);
  let rows=[], focus, pending=false;
  const selected=new Map();
  function node(tag,text){
    const el=document.createElement(tag);
    el.textContent=text;
    return el;
  }
  function status(text){$('profileStatus').textContent=text}
  function state(row){return row.approved?'approved':row.missing.length?'missing':'ready'}
  function visible(){
    const q=$('profileQuery').value.trim().toLowerCase();
    return rows.filter(r=>(!$('profileFilter').value || $('profileFilter').value===state(r)) &&
      [r.slug,r.fields.name,r.fields.client,r.fields.role].join(' ').toLowerCase().includes(q));
  }
  async function request(op, values={}){
    const res=await fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'profiles',op,...values})});
    if(!res.ok)throw Error();
    return res.json();
  }
  function count(){
    $('saveProfiles').disabled=$('previewProfiles').disabled=!selected.size;
    status(selected.size+' selected · '+rows.filter(r=>r.approved).length+' reviewed · '+rows.length+' profiles');
  }
  async function perform(fn){
    if(pending)return;
    pending=true;dialog.setAttribute('aria-busy','true');dialog.inert=true;
    try{await fn()}
    catch{status('Unable to complete this action. Reopen the review to load the latest edits.')}
    finally{pending=false;dialog.inert=false;dialog.removeAttribute('aria-busy')}
  }
  function detail(row){
    const pane=$('profileDetail');
    pane.replaceChildren();
    if(!row){pane.append(node('p','No matching profiles.'));return}
    pane.append(node('h3',row.fields.name));
    for(const [key,value] of Object.entries(row.fields)){
      if(!value || key==='name')continue;
      pane.append(node('small',key==='publicUrl'?'Public link':key),node('div',value));
    }
    if(row.missing.length)pane.append(node('p','Check '+row.missing.join(', ')+'.'));
    const edit=node('a','Edit profile');
    edit.href='/?mode=portfolio&edit='+encodeURIComponent(row.slug);
    pane.append(edit);
    if(!row.missing.length){
      const button=node('button',row.approved?'Make private':'Approve text for export');
      button.id='reviewProfile';
      button.onclick=()=>perform(async()=>{
        const reply=await request('review',{slug:row.slug,revision:row.revision,approve:!row.approved});
        row.approved=reply.approved;
        if(row.approved)selected.set(row.slug,row.revision);else selected.delete(row.slug);
        draw();
      });
      pane.append(button);
    }
  }
  function draw(){
    const shown=visible(),list=$('profileRows');
    if(!shown.includes(focus))focus=shown[0];
    list.replaceChildren();
    for(const row of shown){
      const line=document.createElement('div'),box=document.createElement('input');
      box.type='checkbox';box.disabled=!row.approved;box.checked=selected.has(row.slug);
      box.setAttribute('aria-label','Include '+row.fields.name);
      box.onchange=()=>{
        if(box.checked)selected.set(row.slug,row.revision);else selected.delete(row.slug);
        if($('profileDetail').querySelector('textarea'))detail(focus);
        count();
      };
      const button=node('button',row.fields.name || row.slug);
      button.title=row.slug;
      button.onclick=()=>{focus=row;draw()};
      line.dataset.active=String(row===focus);
      line.dataset.slug=row.slug;
      const kind=row.slug.startsWith('project:')?row.slug.slice(8):'App';
      const label={approved:'Reviewed',ready:'Ready',missing:'Incomplete'}[state(row)];
      line.append(box,button,node('small',kind+' · '+label));
      list.append(line);
    }
    detail(focus);
    count();
  }
  $('profileExports').onclick=()=>perform(async()=>{
    if(!await window.studioPreferences.flush())return;
    dialog.showModal();
    selected.clear();rows=[];draw();status('Reading profiles…');
    rows=(await request('list')).rows;
    const slug=$('portfolioProjectSelect')?.value;
    focus=rows.find(r=>r.slug===slug);
    $('profileQuery').value=$('profileFilter').value='';
    draw();
    $('profileRows').querySelector('[data-active=true]')?.scrollIntoView({block:'nearest'});
  });
  $('profileFormat').onchange=()=>{detail(focus);count()};
  $('exitProfiles').onclick=()=>dialog.close();
  $('profileQuery').oninput=$('profileFilter').onchange=draw;
  $('allProfiles').onclick=()=>{
    const approved=visible().filter(r=>r.approved);
    const clear=approved.every(r=>selected.has(r.slug));
    for(const r of approved)if(clear)selected.delete(r.slug);else selected.set(r.slug,r.revision);
    draw();
  };
  for(const op of ['preview','save'])$(op+'Profiles').onclick=()=>perform(async()=>{
    const result=await request(op,{selected:Object.fromEntries(selected),format:$('profileFormat').value});
    if(op==='save'){status('Saved '+result.path);return}
    const text=node('textarea','');
    text.value=result.text;text.readOnly=true;text.setAttribute('aria-label','Export preview');
    $('profileDetail').replaceChildren(text);
    text.select();status('Preview · Copy the selected text or save a local file.');
  });
  if(new URLSearchParams(location.search).get('export')==='1')$('profileExports').click();
})();
