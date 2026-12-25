(() => {
  const $ = id => document.getElementById('hub'+id);
  const code = new URLSearchParams(location.search).get('project');
  const encode = encodeURIComponent;
  const status = {pass:'Clear', review:'Review', fail:'Blocked', idle:'Stopped', unknown:'Unverified', skip:'No endpoint'};
  const kinds = {related:'Related to', needs:'Depends on', required:'Used by'};
  let view;
  const element = (tag, text, cls='') => {
    const node=document.createElement(tag);
    if (text != null) node.textContent=text;
    node.className=cls;
    return node;
  };
  function block(cls,...children) {
    const node=element('div', null, cls);
    node.append(...children.filter(Boolean));
    return node;
  }
  const row=(...nodes)=>block('hub-row', ...nodes);
  const detail=(title, hint)=>block('detail',title,hint && element('span',hint));
  const tools=(...nodes)=>block('hub-tools', ...nodes);
  function link(name, href) {
    const node=element('a',name,'button');
    node.href=href;
    return node;
  }
  function date(iso) {
    const value=new Date(iso);
    return value.toLocaleString(undefined,{month:'short',day:'numeric',year:'numeric',hour:'numeric',minute:'2-digit'});
  }
  function time(iso) {
    const node=element('time',date(iso));
    node.dateTime=iso;
    return node;
  }
  async function request(payload) {
    const response=await fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'workspace',project:code,...payload})});
    if (!response.ok) throw Error('Refresh and check folder access.');
    return response.json();
  }
  function button(name, task, hint) {
    const node=element('button',name);
    node.type='button';
    if (hint) node.title=hint;
    node.onclick=async()=>{
      node.disabled=true;
      try {await task();}
      catch (err) {$('Notice').textContent=err.message;}
      finally {node.disabled=false;}
    };
    return node;
  }
  const open=(name,action,id,hint)=>button(name,()=>request({action,id}),hint);
  function drawChecks(data) {
    const check=data.checks;
    const box=$('Checks');
    box.replaceChildren();
    if (!check.checked) box.append(element('p','Open Project checks to run the first scan.'));
    else {
      box.append(row(element('strong',status[check.status],check.status==='pass'?'ok':'warn'),
        element('span',check.mode),time(check.checked)));
      for (const issue of check.issues) box.append(element('p',issue,'warn'));
      if (check.changes.length) {
        const more=element('details');
        more.append(element('summary','Changes since the previous scan'),...check.changes.map(s=>element('p',s)));
        box.append(more);
      }
    }
    $('AppSection').hidden=!data.apps.length;
    $('AppCount').textContent=String(data.apps.length);
    $('Apps').replaceChildren(...data.apps.map(app=>{
      const card=check.cards?.find(c=>c.slug===app.slug);
      const hint=[{apps:'Local',links:'Web',planned:'Planned'}[app.kind],
        card?.runtime && status[card.runtime.state], card?.last_ok && 'Responded '+date(card.last_ok)].filter(Boolean).join(' · ');
      let title=app.name;
      if (app.kind!=='planned' && !card?.launch && !card?.folders && data.working_path) {
        title=element('a',app.name+' ↗');
        title.href='/'+app.kind+'/'+encode(app.slug)+'/open';
        title.target='_blank';
        title.title=app.kind==='apps'?'Launch app':'Open website';
      }
      const destinations = [];
      if (app.destinations?.length > 1 && title instanceof HTMLAnchorElement) {
        for (const version of app.destinations) {
          const action=link(version.label,title.href+'?version='+encode(version.id));
          action.title=version.note;
          action.target='_blank';
          destinations.push(action);
        }
        title=app.name;
      }
      const name=detail(title,hint);
      if (card?.runtime) name.title=card.runtime.text;
      return row(name, tools(...destinations, app.kind==='apps' && link('Manage','/?mode=studio&manage='+encode(app.slug)),
        link('Portfolio','/?mode=portfolio&edit='+encode(app.slug))));
    }));
  }
  function drawFolders(data) {
    $('Folders').replaceChildren(...data.folders.map(folder=>{
      const name=detail(folder.name,folder.path);
      const line=row(name,folder.missing ? element('span','Review folder','warn') :
        tools(open('Finder','folder',folder.id),open('Codex','codex',folder.id),
          folder.repo && button('Git',async()=>{
            const git=await request({action:'status',id:folder.id});
            name.replaceChildren(folder.name,element('span',folder.path),element('span',[git.working,git.committed,git.remote].join(' · ')));
          })));
      line.dataset.hubFolder=folder.id;
      return line;
    }));
    $('Recent').replaceChildren(...data.recent.map(item=>row(detail(item.name,item.folder),time(item.at))));
    $('Scope').textContent=data.folders.some(f=>f.saved)?'Refresh to see recent files.':(data.folders.some(f=>f.partial)?'Partial sample. ':'')+
      'Local file dates and Git commits. Generated and private files may be omitted.';
    const outputs=$('Deliverables');
    outputs.replaceChildren(...data.milestones.map(m=>row(detail(m.title,[m.id,m.status].join(' · ')),element('span',m.due || 'No date'))));
    if (data.latest.length) outputs.append(element('p','Recently saved files'),...data.latest.map(f=>row(detail(f.name),time(f.at))));
    outputs.append(tools(data.deliverables_folder && open('Deliverables folder','deliverables',code,data.deliverables_folder),
      open('Work Register','register')));
  }
  function drawNote(data) {
    $('Active').replaceChildren(...data.active.map(r=>row(element('strong',r.agent+' session','warn'),time(r.started))));
    $('Handoff').replaceChildren(data.handoff || element('p','Leave one private note for the next session in Codex or Claude.'));
    $('Edit').disabled=!data.revision || !data.working_path;
    $('Edit').textContent=data.handoff?'Edit':'Write handoff';
  }
  function drawLinks(data) {
    $('Relations').replaceChildren(...data.related.map(r=>row(detail(link(r.title,'/directory?view=project&project='+encode(r.code)),
      [kinds[r.kind],status[r.status],r.change].filter(Boolean).join(' · ')),
      button('Unlink',()=>relate(r.code,'remove'),'Unlink '+r.title))));
    $('Peer').replaceChildren(...data.projects.map(p=>new Option(p.title+' · '+p.code,p.code)));
    $('Add').disabled=!data.projects.length;
  }
  async function relate(peer,kind) {
    $('RelationStatus').textContent='';
    try {
      await request({op:'relate',peer,kind,relation_revision:view.relation_revision});
      const fresh=await request({op:'saved'});
      view.relation_revision=fresh.relation_revision;
      drawLinks(fresh);
      $('Linker').hidden=true;
    } catch {
      $('RelationStatus').textContent='Could not confirm the link. Refresh to review current relationships.';
    }
  }
  function edit(on) {
    $('Editor').hidden=!on;
    $('Refresh').disabled=on;
    $('Handoff').hidden=$('Edit').hidden=on;
    $('NoteStatus').textContent='';
    if (on) {
      $('Note').value=view.handoff || '';
      $('Note').oninput();
      $('Note').focus();
    }
  }
  $('Note').oninput=()=>{
    const bytes=new TextEncoder().encode($('Note').value).length;
    $('Bytes').textContent=bytes+' / 4095 bytes';
    $('Note').setCustomValidity(bytes>=4096?'Shorten the note before saving.':'');
  };
  $('Editor').onsubmit=async event=>{
    event.preventDefault();
    const text=$('Note').value;
    const save=$('Editor').querySelector('button');
    save.disabled=$('Note').disabled=$('Cancel').disabled=true;
    try {
      const result=await request({op:'handoff',text,revision:view.revision});
      view.revision=result.revision;
      view.handoff=text;
      drawNote(view);
      edit(false);
    } catch {
      $('NoteStatus').textContent='Save failed. Keep your draft, check for credentials and refresh to review other edits.';
    } finally {save.disabled=$('Note').disabled=$('Cancel').disabled=false;}
  };
  $('Linker').onsubmit=event=>{event.preventDefault();relate($('Peer').value,$('Kind').value);};
  $('Close').onclick=()=>{$('Linker').hidden=true;};
  $('Add').onclick=()=>{$('Linker').hidden=false;$('Peer').focus();};
  $('Edit').onclick=()=>edit(true);
  $('Cancel').onclick=()=>edit(false);
  window.addEventListener('beforeunload',event=>{
    if ($('Editor').hidden || $('Note').value===(view.handoff || '')) return;
    event.preventDefault();
    event.returnValue='';
  });
  async function load(op) {
    $('Refresh').disabled=true;
    $('Content').hidden=true;
    $('Notice').textContent='Loading project…';
    try {
      view=await request({op});
      document.title=view.title+' · Project Studio';
      $('Title').textContent=view.title;
      $('Meta').textContent=[code,view.organization,view.lifecycle].filter(Boolean).join(' · ');
      $('CheckLink').href='/directory?view=checks&project='+encode(code);
      $('FoldersLink').href='/directory?project='+encode(code);
      const primary=view.folders.find(f=>!f.missing);
      $('Actions').replaceChildren(link('Edit profile','/?mode=portfolio&edit='+encode('project:'+code)));
      if (primary) $('Actions').append(open('Open project','project',primary.id,primary.project));
      drawChecks(view);
      drawFolders(view);
      drawNote(view);
      drawLinks(view);
      $('Notice').textContent=view.warnings.join(' ');
      $('Content').hidden=false;
    } catch {
      $('Notice').textContent='Could not load this project. Open Directory and select a registered folder.';
    } finally {$('Refresh').disabled=false;}
  }
  $('Refresh').onclick=()=>load('read');
  load('saved');
})();
