(() => {
  const dialog = document.querySelector('#projectQueue');
  const body = document.querySelector('#queueBody');
  const status = document.querySelector('#queueStatus');
  const endpoint = '/api/projects/manage';
  let snapshot, writing = false, reading = false;
  function element(parent, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  }
  function button(parent, text, handler) {
    const b = element(parent,'button',text);
    b.type = 'button';
    b.onclick = () => handler(b);
    return b;
  }
  async function submit(data, launch) {
    if (writing) return;
    writing = true;
    status.textContent = data.action === 'setup' ? 'Running setup…' : 'Saving…';
    try {
      const res = await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...data,revision:snapshot.revision})});
      const value = await res.json();
      if (!res.ok) throw Error(value.error);
      if (launch) {
        const {item,record} = launch;
        if (record.setup.length) {
          status.textContent = 'Running setup…';
          const setup = await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({action:'setup',slug:item.slug,approval:record.approval})});
          if (!setup.ok) throw Error((await setup.json()).error || 'Setup failed. Check setup.log.');
        }
        status.textContent = 'Opening '+item.name+'…';
        const kind = record.kind === 'hosted' ? 'links' : 'apps';
        dialog.close();
        await window.studioLaunch(item.slug,'/'+kind+'/'+item.slug+'/open');
        return;
      }
      if (data.action === 'setup') status.textContent = 'Setup finished. Review any dependency changes before launch.';
      else location.reload();
    } catch (error) {
      status.textContent = error.message;
      dialog.scrollTop = 0;
    } finally { writing = false; }
  }
  window.studioFirstRun = async slug => {
    if (writing || dialog.open) return;
    body.replaceChildren();
    status.textContent='Loading project…';
    dialog.showModal();
    try {
      const response=await fetch('/api/projects/preview?slug='+encodeURIComponent(slug));
      const data=await response.json();
      if (!response.ok) throw Error(data.error);
      show(data,true);
    } catch (error) { status.textContent=error.message; }
  };
  function show(data, single=false) {
    snapshot = data;
    body.replaceChildren();
    status.textContent = single ? 'Only run projects you trust.' : data.pending.length ? 'Launch settings have changed.' : '';
    for (const {item,record,reason,previous} of data.pending) {
      const box = element(body,'section','');
      element(box,'small',reason+' · '+item.slug+' · '+record.kind);
      element(box,'h3',item.name);
      element(box,'p',record.path);
      if (previous && previous !== record.path) element(box,'p','Replaces '+previous);
      const lines = ['Folder  '+record.root,'Tools   '+record.toolchain+' '+JSON.stringify(record.runtimes),'URL     '+item.url,'Health  '+item.health_url];
      for (const cmd of record.setup) lines.push('Setup   '+cmd);
      for (const p of item.processes) lines.push('',p.name+'  ·  '+p.repo,p.command,
        'Ports  '+(p.ports.join(', ') || 'none')+'   Delay  '+p.delay_seconds+'s');
      element(box,'pre',lines.join('\n'));
      if (Object.keys(record.dependencies).length) {
        const details = element(box,'details','');
        element(details,'summary','Tracked dependency and credential files');
        element(details,'pre',Object.entries(record.dependencies).map(([path,hash])=>path+'  '+hash).join('\n'));
      }
      const decision = {slug:item.slug,path:record.path,approval:record.approval};
      const label=record.kind==='hosted' ? 'Open website' : record.setup.length ? 'Set up & launch' : 'Launch';
      button(box,label,()=>submit({...decision,action:'approve'},{item,record})).className='primary';
      if (!single) {
        button(box,'Save without launching',()=>submit({...decision,action:'approve'}));

      }
    }
    if (single) return;
    for (const error of data.errors) element(body,'p',error);

    for (const {slug,name,source} of data.managed) {
      const row = element(body,'details','');
      row.open=true;
      element(row,'summary',name+(data.missing.includes(slug)?' · Unavailable':''));
      element(row,'p',source?.path || 'Local catalog · '+slug);
      if (source?.setup.length) {
        element(row,'pre',source.setup.join('\n'));
        button(row,'Run setup',()=>submit({action:'setup',slug,approval:source.approval}));
      }
      button(row,'Remove from Studio',b=>{
        b.textContent = 'Confirm removal · keep project files';
        b.onclick = ()=>submit({action:'remove',slug});
      });
    }
  }
  async function manage(slug) {
    if (writing) return;
    if (reading) return;
    reading = true;
    try {
      const res = await fetch(endpoint+'?slug='+encodeURIComponent(slug));
      if (!res.ok) throw Error('Unable to read the registry.');
      const data = await res.json();
      show(data); if (!dialog.open) dialog.showModal();
    } catch (error) {
      status.textContent=error.message; if(!dialog.open)dialog.showModal();
    } finally { reading=false; }
  }
  document.querySelectorAll('[data-manage-app]').forEach(button=>{
    button.onclick=()=>manage(button.closest('.tool-card').dataset.slug);
  });
  document.querySelector('#queueClose').onclick=()=>dialog.close();
  const requested=new URLSearchParams(location.search).get('manage');
  if (requested && [...document.querySelectorAll('.tool-card')].some(el=>el.dataset.slug===requested)) {
    history.replaceState(null,'','/?mode=studio');
    manage(requested);
  }

})();
