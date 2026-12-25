(() => {
  const $ = id => document.getElementById(id);
  const saved = $('savedChecks');
  const labels = {name:'Project', status:'Result', folders:'Folders', launch:'Launch', response:'Response', info:'Info', media:'Media', git:'Git'};
  const status = {fail:'Blocked', review:'Review', pass:'Clear', skip:'—', unknown:'Unverified', idle:'Stopped'};
  const rank = {fail:0, review:1, unknown:2, idle:3, pass:4, skip:5};
  const expanded = new Set();
  const params = new URLSearchParams(location.search);
  const changes = {changed:'Changed', fixed:'Fixed', regressed:'New issue', new:'Added'};
  const modes = {quick:'Quick', functional:'Functional', full:'Full'};
  const date = value => new Date(value).toLocaleString();
  let report, filter=params.get('changed')==='1'?'changed':'all', sort='status', direction=1, busy=false;
  let mode='functional', project=params.get('project')||'';
  $('checkSearch').value=project;
  const make = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const columnClass = key => ['folders','media','git'].includes(key) ? 'secondary' : ['launch','info'].includes(key) ? 'compact-hide' : '';
  const isIssue = state => state==='fail' || state==='review';
  const rowId = row => row.code || '@'+row.cards[0].slug;
  const stateOf = (row,key) => key==='status' ? row.status : row.cells[key].state;
  const caption = (row,key) => {
    const state = stateOf(row,key);
    if (key==='status') return status[state];
    const notes = row.cells[key].notes;
    if (state==='pass') {
      if (key==='response') return 'Responded';
      if (key==='launch' && row.cards.every(c=>c.kind!=='apps')) return 'URL valid';
      if (key==='info') return 'Recorded';
      return notes.length>1 ? notes.length+' OK' : 'OK';
    }
    if (state==='fail' && key==='folders') return 'Check';
    return status[state];
  };

  function details(row, id) {
    const tr=make('tr'), td=make('td',null,'check-detail'), heading=make('header');
    tr.id=id;
    td.colSpan=Object.keys(labels).length;
    const type={links:'Web link',planned:'Planned card',apps:'Local app'};
    heading.append(make('strong',[row.name,row.code || type[row.kind],row.organization].filter(Boolean).join(' · ')));
    if (row.code && !saved) {
      const link=make('a','View folders →');
      link.href='/directory?project='+encodeURIComponent(row.code);
      const open=make('a','Open project');
      open.href='/directory?view=project&project='+encodeURIComponent(row.code);
      heading.append(open,link);
    }
    td.append(heading);
    if (row.changes?.length) {
      const diff=make('div',null,'check-diff');
      for (const text of row.changes) diff.append(make('div',text));
      td.append(diff);
    }
    const issues=make('dl'), other=make('dl');
    for (const [key,cell] of Object.entries(row.cells)) {
      for (const group of [true,false]) {
        const notes=cell.notes.filter(note=>isIssue(note.state)===group);
        if (!notes.length) continue;
        const list=group ? issues : other;
        const dd=make('dd');
        for (const note of notes) {
          const line=make('div',note.text);
          const card=key==='response' && row.cards.find(c=>c.slug===note.slug);
          if (card && note.state!=='skip') {
            const ok=card.last_ok?'Last verified '+date(card.last_ok):'No success recorded';
            const rule={title:'Title check',json:'JSON check'}[card.assertion];
            line.append(make('span',' · '+[rule,ok].filter(Boolean).join(' · '),'check-trace'));
          }
          if (group) line.dataset.state=note.state;
          dd.append(line);
        }
        list.append(make('dt',labels[key]),dd);
      }
    }
    if (issues.childElementCount) {
      td.append(issues);
      const more=make('details');
      more.append(make('summary','Other checks'),other);
      td.append(more);
    } else td.append(other);
    if (!saved) {
      const links=make('div',null,'check-links');
      for (const card of row.cards) {
        if (card.launch) {
          const a=make('a','Review '+card.name);
          a.href='/?mode=studio&manage='+encodeURIComponent(card.slug);
          links.append(a);
        }
        if (card.info) {
          const a=make('a','Edit '+card.name+' in Portfolio');
          a.href='/?mode=portfolio&edit='+encodeURIComponent(card.slug);
          links.append(a);
        }
      }
      if (links.childElementCount) td.append(links);
    }
    tr.append(td);
    return tr;
  }

  for (const [key,label] of Object.entries(labels)) {
    const th=make('th',null,columnClass(key)), button=make('button',label);
    th.scope='col';
    th.dataset.column=key;
    button.onclick=()=>{
      resetPreset();
      direction=sort===key ? -direction : 1;
      sort=key;
      draw();
    };
    th.append(button);
    $('checkColumns').append(th);
  }

  function matches(row) {
    if (filter==='changed' ? !row.change : filter!=='all' && row.status!==filter) return false;
    const test=criterion;
    if (['fixed','regressed'].includes(test) && row.change!==test) return false;
    if (test==='standalone' && row.code) return false;
    if ((test==='idle'||test==='unknown') && !row.cells.response.notes.some(n=>n.state===test)) return false;
    if (row.cells[test] && !isIssue(row.cells[test].state)) return false;
    if (project) return row.code.toLowerCase()===project.toLowerCase();
    const q=$('checkSearch').value.trim().toLowerCase();
    return !q || [row.code,row.organization,row.name,...row.cards.flatMap(c=>[c.slug,c.name]),
      ...Object.values(row.cells).flatMap(c=>c.notes.map(n=>n.text))].join(' ').toLowerCase().includes(q);
  }

  function draw() {
    if (!report) return;
    const t=report.totals;
    const counts={all:report.rows.length,changed:t.changed||0,fail:t.failed,review:t.review,pass:t.passed};
    for (const button of document.querySelectorAll('[data-result]')) {
      button.querySelector('b').textContent=counts[button.dataset.result];
      button.setAttribute('aria-pressed',String(button.dataset.result===filter));
    }
    for (const th of $('checkColumns').children) {
      if (th.dataset.column===sort) th.setAttribute('aria-sort',direction===1?'ascending':'descending');
      else th.removeAttribute('aria-sort');
    }
    const rows=report.rows.filter(matches).sort((a,b)=>{
      const diff=sort==='name' ? a.name.localeCompare(b.name) : rank[stateOf(a,sort)]-rank[stateOf(b,sort)];
      return direction*diff || a.name.localeCompare(b.name);
    });
    const body=$('checkRows');
    body.replaceChildren();
    for (const [index,row] of rows.entries()) {
      const id='result-'+index, key=rowId(row);
      const tr=make('tr',null,'check-line'), first=make('td'), button=make('button',null,'check-name');
      button.append(make('span',row.name));
      button.title=[row.name,row.code || 'Standalone card'].join(' · ');
      if (row.change) {
        const badge=make('small',changes[row.change]);
        badge.dataset.change=row.change;
        button.append(badge);
        button.title+=' · '+row.changes.join(' · ');
      }
      first.append(button);
      tr.append(first);
      for (const col of Object.keys(labels).slice(1)) {
        const td=make('td',caption(row,col),col==='status'?'result':columnClass(col));
        td.dataset.state=stateOf(row,col);
        td.title=col==='status'?row.first:row.cells[col].notes.map(n=>n.text).join('\n');
        tr.append(td);
      }
      function reveal(open) {
        tr.classList.toggle('open',open);
        button.setAttribute('aria-expanded',String(open));
        if (open) {
          tr.after(details(row,id));
          button.setAttribute('aria-controls',id);
        } else {
          $(id)?.remove();
          button.removeAttribute('aria-controls');
        }
      }
      tr.onclick=()=>{
        if (expanded.has(key)) expanded.delete(key); else expanded.add(key);
        reveal(expanded.has(key));
      };
      body.append(tr);
      reveal(expanded.has(key));
    }
    $('checkEmpty').hidden=rows.length>0;
    if (!busy && !$('checkStatus').hasAttribute('data-error')) {
      const comparison=report.compared?'Compared with '+date(report.compared):'First run for these settings';
      $('checkStatus').textContent=rows.length+' of '+report.rows.length+' rows · '+comparison;
    }
  }
  function render(data) {
    report=data;
    const t=report.totals;
    $('coverage').textContent=[t.projects+' projects',t.folders+' folders',t.repos+' repositories',t.apps+' local apps',
      t.links+' web links',t.planned+' planned cards'].join('   ·   ');
    $('checkedAt').dateTime=data.checked;
    const scope=data.external?' · Web links':data.offline && data.mode!=='quick'?' · Offline':'';
    $('checkedAt').textContent=(modes[data.mode]||'Checked')+scope+' · '+date(data.checked);
    const notice=[data.history_error, data.deployments?.warning];
    if (data.deployments?.discovered) notice.push('Deployment declarations found for '+data.deployments.discovered+' apps');
    if (data.removed?.length) notice.push('Removed from results · '+data.removed.join(', '));
    if (data.unlinked?.length) notice.push('Unlinked media · '+data.unlinked.join(', '));
    if (data.backup) notice.push(data.backup.checked
      ? 'Studio workspace backup · '+date(data.backup.checked)+' · '+data.backup.files+' files'
      : 'No Studio workspace backup receipt found.');
    $('scanNote').textContent=notice.filter(Boolean).join('   ·   ');
    const found=data.discovery;
    if (found) {
      const summary=found.available ? [found.pending+' suggestions',found.visited+' folders scanned',
        found.skipped && found.skipped+' inaccessible',found.truncated && 'Partial scan'].filter(Boolean).join(' · ')
        : 'Discovery unavailable in this profile';
      const link=make(saved?'span':'a',summary);
      if (!saved) link.href='/directory?view=discover';
      $('scanNote').append('   ·   ',link);
    }
    const profiles=data.profiles;
    if(profiles?.missing!=null){
      const summary='Profiles · '+profiles.approved+' reviewed · '+profiles.ready+' ready for review · '+profiles.missing+' incomplete';
      const link=make(saved?'span':'a',summary);
      if(!saved)link.href='/?mode=portfolio&export=1';
      $('scanNote').append('   ·   ',link);
    }
    $('scanNote').hidden=!$('scanNote').textContent;
    $('historyRows').replaceChildren();
    for (const run of [...(data.history||[])].reverse()) {
      $('historyRows').append(make('div',[date(run.checked),run.failed+' blocked',run.review+' review',
        run.passed+' clear',run.changed+' changed',run.verified+' verified responses'].join(' · ')));
    }
    const r=data.responses;
    $('responses').textContent=['Responses', (r.pass||0)+' verified', (r.idle||0)+' stopped',
      ((r.fail||0)+(r.review||0))+' issues', (r.unknown||0)+' unverified',
      (t.assertions||0)+' app rules'].join(' · ');
    draw();
  }
  function selectMode(value) {
    mode=value;
    for (const button of document.querySelectorAll('[data-check-mode]')) {
      button.setAttribute('aria-pressed',String(mode===button.dataset.checkMode));
      button.disabled=busy;
    }
    $('includeWeb').disabled=busy || mode==='quick';
    if (mode==='quick') $('includeWeb').checked=false;
  }

  async function request(payload) {
    const response=await fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload)});
    if (!response.ok) throw Error();
    return response.json();
  }
  async function scan(initial=false) {
    if (busy || saved) return;
    busy=true;
    const run=$('runChecks');
    run.disabled=true;
    selectMode(mode);
    run.textContent='Checking…';
    $('checkGrid').setAttribute('aria-busy','true');
    $('checkStatus').removeAttribute('data-error');
    $('checkStatus').textContent=initial?'Reading saved results…':'Checking all projects…';
    try {
      let data=initial ? await request({action:'checks-last'}) : null;
      if (initial && !data?.rows) {
        $('checkStatus').textContent='No saved results. Run checks to inspect project folders in Documents.'
        return;
      }
      if (!initial) {
        $('checkStatus').textContent='Checking all projects…';
        data=await request({action:'checks',mode,external:$('includeWeb').checked});
      }
      busy=false;
      render(data);
      if (initial && data.mode) selectMode(data.mode);
    } catch {
      $('checkStatus').dataset.error='true';
      $('checkStatus').textContent='Could not finish the scan. '+(report?'Previous results are still shown. ':'')+'Reopen Studio and retry.';
    } finally {
      busy=false;
      selectMode(mode);
      run.disabled=false;
      run.textContent='Run checks';
      $('checkGrid').setAttribute('aria-busy','false');
    }
  }
  const menu=$('checkFilter'), presetKey='studio.check.views';
  let presets=[], criterion='';
  function resetPreset() {
    menu.value=criterion;
    $('savePreset').hidden=true;
  }
  function presetOptions() {
    const group=$('savedFilters');
    group.replaceChildren();
    presets.forEach((p,i)=>group.append(new Option(p.name,'view-'+i)));
    group.append(new Option('Save this view…','save'));
    if (presets.length) group.append(new Option('Remove a view…','remove'));
  }
  function storePresets(next) {
    try {
      localStorage.setItem(presetKey,JSON.stringify(next));
      presets=next;
      presetOptions();
      resetPreset();
    } catch {
      $('checkStatus').textContent='Could not save this view in this browser.';
    }
  }
  function showPreset(i) {
    const p=presets[i];
    filter=p.filter;
    sort=p.sort;
    direction=p.direction;
    criterion=p.criterion;
    project=p.project;
    $('checkSearch').value=p.search;
    menu.value='view-'+i;
    draw();
  }
  if (!saved) {
    try {
      const stored=JSON.parse(localStorage.getItem(presetKey)||'[]');
      presets=stored.filter(p=>p && typeof p.name==='string' && typeof p.search==='string'
        && typeof p.project==='string' && Object.hasOwn(labels,p.sort) && [1,-1].includes(p.direction)
        && [...menu.options].some(o=>o.value===p.criterion)
        && [...document.querySelectorAll('[data-result]')].some(el=>el.dataset.result===p.filter));
    } catch { presets=[]; }
    presetOptions();
  }
  menu.onchange=()=>{
    const value=menu.value;
    $('savePreset').hidden=true;
    if (value.startsWith('view-')) return showPreset(Number(value.slice(5)));
    if (value==='save' || value==='remove') {
      menu.value=criterion;
      $('savePreset').hidden=false;
      $('presetName').value='';
      $('presetSave').textContent=value==='remove'?'Remove view':'Save view';
      $('presetName').hidden=value==='remove';
      $('presetName').required=value==='save';
      $('presetList').hidden=value==='save';
      $('presetList').replaceChildren(...presets.map((p,i)=>new Option(p.name,i)));
      (value==='remove'?$('presetList'):$('presetName')).focus();
      return;
    }
    criterion=value;
    draw();
  };
  $('presetCancel').onclick=resetPreset;
  $('savePreset').onsubmit=event=>{
    event.preventDefault();
    if (!$('presetList').hidden) {
      storePresets(presets.filter((p,i)=>i!==Number($('presetList').value)));
      return;
    }
    const name=$('presetName').value.trim();
    if (!name) return;
    const view={name,search:$('checkSearch').value,filter,criterion,sort,direction,project};
    storePresets([...presets.filter(p=>p.name!==name),view]);
    if (presets.includes(view)) showPreset(presets.length-1);
  };
  for (const btn of document.querySelectorAll('[data-result]')) btn.onclick=()=>{
    resetPreset();filter=btn.dataset.result;draw();
  };
  for (const btn of document.querySelectorAll('[data-check-mode]')) btn.onclick=()=>selectMode(btn.dataset.checkMode);
  $('checkSearch').oninput=()=>{project='';resetPreset();draw();};
  $('clearChecks').onclick=()=>{
    filter='all';project=criterion=$('checkSearch').value='';resetPreset();draw();
  };
  $('runChecks').onclick=()=>scan();
  if (saved) {
    $('checks').classList.add('saved');
    document.querySelector('h2').textContent='Project checks';
    $('savedFilters').remove();
    render(JSON.parse(saved.textContent));
  } else scan(true);
})();
