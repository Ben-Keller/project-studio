(() => {
  const $ = id => document.getElementById(id);
  const filters = {
    pending: row => !row.dismissed,
    matches: row => !row.dismissed && row.match,
    outside: row => !row.dismissed && !row.linkable,
    dismissed: row => row.dismissed
  };
  const tabs = document.querySelectorAll('.discovery [data-filter]');
  const dialog = $('reviewFolder');
  let report, selected, filter='pending', busy=false;

  async function request(op, args={}) {
    const response = await fetch('/api/directory', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'discover',op,...args})
    });
    if (!response.ok) throw Error();
    return response.json();
  }
  function status(message, error=false) {
    $('discoverStatus').textContent=message;
    $('discoverStatus').toggleAttribute('data-error',error);
  }
  function working(value) {
    busy=value;
    $('rescan').disabled=$('saveFolder').disabled=$('cancelReview').disabled=value;
    $('discoverGrid').setAttribute('aria-busy',String(value));
    $('discoverGrid').inert=value;
  }
  function button(text, action) {
    const btn=document.createElement('button');
    btn.type='button';
    btn.textContent=text;
    btn.onclick=action;
    return btn;
  }
  function draw() {
    if (!report) return;
    for (const tab of tabs) {
      tab.querySelector('b').textContent=report.rows.filter(filters[tab.dataset.filter]).length;
      tab.setAttribute('aria-pressed',String(tab.dataset.filter===filter));
    }
    const query=$('findFolder').value.trim().toLowerCase();
    const rows=report.rows.filter(row=>filters[filter](row) &&
      [row.path,row.match,...row.evidence].join(' ').toLowerCase().includes(query));
    $('discoverRows').replaceChildren();
    for (const row of rows) {
      const tr=$('discoverRows').insertRow();
      const name=tr.insertCell(), evidence=tr.insertCell(), match=tr.insertCell(), actions=tr.insertCell();
      const parent=document.createElement('span');
      parent.textContent=row.path.split('/').slice(0,-1).join('/') || '~';
      name.title='~/'+row.path;
      name.append(button(row.name,()=>review(row)),parent);
      evidence.title=evidence.textContent=row.evidence.join(' · ');
      match.textContent=row.match || '—';
      match.title=row.reason;
      if (!row.dismissed) actions.append(button(row.linkable?'Review':'Details',()=>review(row)));
      actions.append(button(row.dismissed?'Restore':'Dismiss',()=>dismiss(row)));
    }
    $('nothingFound').hidden=!!rows.length;
    $('nothingFound').textContent=query?'No folders match this search.':
      !report.roots.length?'No work folders available.':'No suggestions in this view.';
  }
  async function refresh(linked='') {
    if (busy) return;
    working(true);
    status('Scanning local folders…');
    try {
      report=await request('scan');
      $('coverage').textContent=[
        report.visited.toLocaleString()+' folders scanned', report.roots.length+' locations',
        report.skipped?report.skipped+' inaccessible':'', report.truncated?'Partial scan · search limit reached':''
      ].filter(Boolean).join(' · ');
      $('scanRoots').textContent=report.roots.map(root=>'~/'+root).join(' · ');
      draw();
      if (linked) {
        status('Linked to '+linked+'.');
        const a=document.createElement('a');
        a.href='/directory?project='+encodeURIComponent(linked);
        a.textContent='View folders →';
        $('discoverStatus').append(a);
      } else status(report.roots.length?'Review a folder to link it. Files stay where they are.':'Discovery is off for this profile.');
    } catch {
      if (!report) $('coverage').textContent='Scan unavailable';
      status((linked?'Linked to '+linked+'. ':'')+'Could not refresh suggestions. Check access and scan again.',true);
    } finally { working(false); }
  }
  async function dismiss(row) {
    if (busy) return;
    working(true);
    try {
      await request(row.dismissed?'restore':'dismiss',{id:row.id});
      row.dismissed=!row.dismissed;
      draw();
      status(row.name+(row.dismissed?' hidden. Restore it under Dismissed.':' restored.'));
    } catch { status('Suggestions changed or could not be saved. Scan again.',true); }
    finally { working(false); }
  }
  function updateForm() {
    const member=!!$('destination').value;
    $('newDetails').hidden=$('folderCode').disabled=$('folderOrg').disabled=member;
    $('saveFolder').textContent=member?'Link to '+$('destination').value:'Create project';
    $('folderEffect').textContent='Studio saves a folder link. Files stay in place and no apps are started.';
    $('linkError').textContent='';
  }
  function review(row) {
    if (busy) return;
    selected=row;
    const editable=row.linkable && !row.dismissed;
    $('folderPath').textContent='~/'+row.path;
    $('folderEvidence').textContent=[...row.evidence,row.match && row.reason+' · '+row.match].filter(Boolean).join(' · ');
    $('linkError').textContent='';
    $('projectFields').hidden=$('projectFields').disabled=$('saveFolder').hidden=!editable;
    $('cancelReview').textContent=editable?'Cancel':'Close';
    if (editable) {
      const target=$('destination');
      target.replaceChildren(new Option('Create a new project',''));
      for (const project of report.projects) target.add(new Option(project.code+' · '+project.title,project.code));
      if (report.projects.some(p=>p.code===row.match)) target.value=row.match;
      $('folderTitle').value=row.name.slice(0,100);
      $('folderCode').value=row.name.toUpperCase().replace(/[^A-Z0-9]+/g,'-').slice(0,40).replace(/^-|-$/g,'');
      $('folderOrg').value='';
      updateForm();
    } else $('folderEffect').textContent=row.dismissed?'Restore this suggestion before reviewing it.':
      'This folder is outside Documents. Studio can only register folders in Documents.';
    dialog.showModal();
  }
  $('linkFolder').onsubmit=async event=>{
    event.preventDefault();
    if (busy || $('saveFolder').hidden) return;
    const member=!!$('destination').value;
    const code=$('destination').value || $('folderCode').value.toUpperCase();
    if (!member && report.projects.some(p=>p.code.toUpperCase()===code)) {
      $('linkError').textContent='That code is in use. Select its project above or choose a different code.';
      return;
    }
    working(true);
    $('projectFields').disabled=true;
    try {
      await request('link',{id:selected.id,member,code,title:$('folderTitle').value,organization:$('folderOrg').value});
      dialog.close();
    } catch {
      $('linkError').textContent='Could not link this folder. Check the details and scan again if the folder changed.';
      return;
    } finally {
      $('projectFields').disabled=false;
      working(false);
    }
    await refresh(code);
  };
  dialog.oncancel=event=>{if (busy) event.preventDefault();};
  $('cancelReview').onclick=()=>dialog.close();
  $('destination').onchange=updateForm;
  for (const tab of tabs) tab.onclick=()=>{filter=tab.dataset.filter;draw();};
  $('findFolder').oninput=draw;
  $('rescan').onclick=()=>refresh();
})();
