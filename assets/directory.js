(() => {
  const $ = id => document.getElementById(id)
  $('query').value = new URLSearchParams(location.search).get('project') || ''
  let saved=true, rows = [], choosing=false, undo=null, visibleProjects=new Set()
  const selected=new Set()
  const eligible=code=>editable.has(code) && !rows.some(r=>r.code===code && r.missing)
  function countSelection(){
    $('selectionCount').textContent=selected.size+(selected.size===1?' project':' projects')
    $('applyStage').disabled=!selected.size || $('nextStage').value==='-'
    $('undoStage').hidden=!undo
  }
  $('nextStage').onchange=countSelection
  $('selectProjects').onclick=()=>{
    choosing=!choosing
    $('bulk').hidden=!choosing
    $('selectProjects').textContent=choosing?'Done':'Select'
    $('selectProjects').setAttribute('aria-pressed',String(choosing))
    selected.clear()
    draw()
  }
  $('selectVisible').onclick=()=>{
    selected.clear()
    for(const code of visibleProjects)selected.add(code)
    draw()
  }
  async function applyStages(changes, reverse=false){
    if(!changes || !Object.keys(changes).length)return
    const controls=[...$('bulk').querySelectorAll('select,button')]
    controls.forEach(el=>el.disabled=true)
    try{
      const result=await request('stages',null,undefined,{changes})
      undo=reverse?null:result.undo
      selected.clear()
      for(const row of rows)if(Object.hasOwn(changes,row.code))row.lifecycle=changes[row.code][1]
      $('notice').textContent=(reverse?'Restored ':'Updated ')+Object.keys(changes).length+(Object.keys(changes).length===1?' project stage.':' project stages.')
      draw()
    }catch{
      $('notice').textContent='Stages changed or a folder is unavailable. Refresh before trying again.'
    }finally{controls.forEach(el=>el.disabled=false);countSelection()}
  }
  $('undoStage').onclick=()=>applyStages(undo,true)
  $('applyStage').onclick=()=>{
    const changes=Object.fromEntries([...selected].map(code=>[code,[rows.find(r=>r.code===code).lifecycle,$('nextStage').value]]))
    applyStages(changes)
  }
  const make = (el,label,cls='') => {
    const e = document.createElement(el)
    e.className = cls
    if(label != null) e.textContent = label
    return e
  }
  async function request(action, id, signal, extra={}) {
    const response = await fetch('/api/directory', {signal,method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,id,...extra})})
    const result = await response.json()
    if (!response.ok) throw Error(result.error || 'Reopen Studio and retry.')
    return result
  }
  const busy = new Map()
  let stages=[],editable=new Set()
  const life=$('life')
  function option(value,label){
    const o=make('option',label)
    o.value=value
    return o
  }
  if(life)life.onchange=draw
  if($('gaps'))$('gaps').onclick=()=>request('gaps').catch(()=>$('notice').textContent='Check access to the private gap register.')
  let painters=new WeakMap()
  let version=0, observer
  const visible=new Set()
  let checking=false, paused=false
  function stopChecks(){
    checking=false
    paused=true
    busy.forEach(c=>c.abort())
    count()
  }
  $('checkAll').onclick=async()=>{
    if(saved && !await refresh())return
    if(checking)return stopChecks()
    paused=false
    checking=true
    count()
    pump()
  }
  function pump(){
    if(document.hidden||paused)return
    for(const row of checking ? rows : visible){
      if(busy.size>=2)return
      if(!row.repo || row.working || busy.has(row.id))continue
      const controller=new AbortController(), epoch=version
      busy.set(row.id,controller)
      request(row.retry?'retry':'status',row.id,controller.signal).then(data=>{
        if(epoch===version)Object.assign(row,data)
      }).catch(err=>{
        if(err.name!=='AbortError')row.working=row.committed=row.remote='Unknown'
      }).finally(()=>{
        busy.delete(row.id)
        if(row.working)delete row.retry
        if(epoch===version && row.working){
          if(!checking && ['changed','unknown','unchecked','launcher'].includes($('filter').value))draw()
          else { painters.get(row)?.(); count() }
        }
        pump()
      })
    }
    if(checking && !busy.size){
      checking=false
      draw()
    }
  }
  async function refresh(action='list'){
    checking=paused=false
    const epoch=++version
    observer?.disconnect()
    observer=null
    visible.clear()
    busy.forEach(c=>c.abort())
    $('notice').textContent='Reading saved folders…'
    try {
      const result=await request(action)
      if(epoch!==version)return
      saved=action==='saved'
      rows=result.rows
      $('tags').disabled=saved
      for(const option of $('filter').options)option.disabled=saved && !['all','apps'].includes(option.value)
      selected.clear()
      if($('nextStage').children.length===2)$('nextStage').append(...result.lifecycles.map(s=>option(s,s)))
      stages=result.lifecycles||[]
      editable=new Set(result.editable)
      if($('gaps'))$('gaps').hidden=!result.gaps
      if(life&&life.children.length===1)life.append(option('-','Unassigned'),...stages.map(s=>option(s,s)))
      $('notice').textContent=saved?'Showing saved folders. Refresh to check Documents for changes and repository status.':'Remote counts use local references and may be stale.'
      draw()
      return true
    } catch(err){$('notice').textContent=err.message}
  }
  function count(){
    $('checkAll').textContent=checking?'Cancel check':paused?'Resume checks':'Check all listed repositories'
    if(saved){
      $('count').textContent=[new Set(rows.map(r=>r.code)).size+' projects',rows.length+' saved folders',new Set(rows.flatMap(r=>r.apps)).size+' local apps'].join('   ·   ')
      return
    }
    const unchecked=rows.filter(r=>r.repo&&!r.working).length
    const total=rows.filter(r=>r.repo).length
    $('count').textContent=[new Set(rows.map(r=>r.code).filter(Boolean)).size+' projects', rows.length+' folders', total+' repositories', new Set(rows.flatMap(r=>r.apps)).size+' local apps',rows.filter(r=>r.changes>0).length+' changed',(total-unchecked)+'/'+total+' checked',rows.filter(r=>r.working==='Unknown').length+' unknown',unchecked+' unchecked'+(unchecked && $('query').value?' (branch and remote results partial)':''),rows.filter(r=>r.missing).length+' missing or changed'].join('   ·   ')
  }
  function draw(){
    count()
    painters=new WeakMap()
    observer?.disconnect()
    visible.clear()
    const current=observer=new IntersectionObserver(entries=>{
      if(observer!==current)return
      for(const e of entries){
        const row=e.target.row
        if(e.isIntersecting)visible.add(row)
        else visible.delete(row)
      }
      if(!checking)for(const [id,c] of busy)if(![...visible].some(r=>r.id===id))c.abort()
      pump()
    },{rootMargin:'70px'})
    const query=$('query').value.toLowerCase().trim(), mode=$('filter').value
    const list=$('list')
    list.replaceChildren()
    visibleProjects=new Set()
    for (const r of rows){
      if(life?.value && life.value!==(r.lifecycle||'-'))continue
      if (!([r.code,r.organization,r.path,r.name,r.branch,r.remote,r.github,...r.apps].join(' ').toLowerCase().includes(query))) continue
      if (!({all:true,apps:r.apps.length,repos:r.repo,changed:r.changes>0,launcher:r.launchers>0&&r.changes===0,unknown:r.working==="Unknown",unchecked:r.repo&&!r.working,research:r.brief,missing:r.missing})[mode])continue
      const section=make('article',null,'item'),title=make('div'),state=make('div'),actions=make('div',null,'actions')
      const label=make('b',[r.code,r.name].filter(Boolean).join(' · '))
      if(r.code){
        if(choosing && eligible(r.code)){
          visibleProjects.add(r.code)
          const box=make('input')
          box.type='checkbox'
          box.setAttribute('aria-label','Select '+r.code)
          box.dataset.selectProject=r.code
          box.checked=selected.has(r.code)
          box.onchange=()=>{
            if(box.checked)selected.add(r.code);else selected.delete(r.code)
            for(const peer of list.querySelectorAll('[data-select-project]')){
              if(peer.dataset.selectProject===r.code)peer.checked=box.checked
            }
            countSelection()
          }
          title.append(box)
        }
        const link=make('a')
        link.href='/directory?view=project&project='+encodeURIComponent(r.code)
        link.title='Open workspace for '+r.code
        link.append(label)
        title.append(link)
      }else title.append(label)
      title.append(make('small',r.path))
      if(!choosing && !r.missing && editable.has(r.code)){
        const stage=make('select')
        stage.setAttribute('aria-label','Lifecycle for '+r.code)
        stage.append(option('','Unassigned'),...stages.map(s=>option(s,s)))
        stage.value=r.lifecycle
        stage.onchange=async()=>{
          const value=stage.value
          stage.disabled=true
          try{
            await request('lifecycle',r.code,undefined,{value,previous:r.lifecycle})
            for(const row of rows)if(row.code===r.code)row.lifecycle=value
            draw()
          }catch(err){stage.disabled=false;stage.value=r.lifecycle;$('notice').textContent='Refresh projects before changing this stage.'}
        }
        title.append(stage)
      }
      if(r.apps.length) title.append(make('small',r.apps.join(' · '),'app'))
      if (r.saved) state.append(make('p',r.organization || 'Saved folder'))
      else if (r.missing) state.append(make('p','Folder missing or changed','warn'),make('small',r.proposal||'No verified match'))
      else if (r.repo){
        const paint=()=>{
          state.replaceChildren()
          for(const [label,value] of [['Working',r.working],['Committed',r.committed],['Remote',r.remote]]){
            const cell=make('div')
            cell.append(make('strong',label),make('p',value||'Unchecked',value==='Clean'?'ok':value==='Unknown'||value?.includes('Hold sync.')||(label==='Working'&&r.changes)?'warn':''))
            if(label==='Working'&&value==='Unknown'){
              const retry=make('button','Retry · 20s')
              retry.onclick=()=>{
                r.retry=true
                r.working=r.committed=r.remote=''
                paused=false
                visible.add(r)
                paint()
                pump()
              }
              cell.append(retry)
            }
            state.append(cell)
          }
        }
        paint()
        painters.set(r,()=>{
          paint()
          if(r.github)add('GitHub','github',r.github)
        })
        state.className='git'
        section.row=r
        if(!r.working)observer.observe(section)
      } else state.append(make('p',r.apps.length?'Local app':r.brief?'Project brief':'Project folder'))
      function add(label,action,hint){
        const btn=make('button',label)
        btn.title=hint||label
        btn.onclick=async()=>{
          if(action==='repair'){
            const d=$('question')
            d.querySelector('h3').textContent='Update this launch folder?'
            d.querySelector('[value=yes]').textContent='Update path'
            d.querySelector('p').textContent=r.path+' → '+r.proposal+'. Only the registered working folder will change.'
            d.returnValue='cancel'
            const yes=new Promise(resolve=>d.onclose=()=>resolve(d.returnValue==='yes'))
            d.showModal()
            if(!(await yes))return
          }
          btn.disabled=true
          try {await request(action,action==='deliverables'?r.code:r.id);if(action==='repair')await refresh()}
          catch(err){$('notice').textContent=err.message}
          finally {btn.disabled=false}
        }
        actions.append(btn)
      }
      if(!r.missing){
        add('Finder','project','Open project · '+r.project)
        if(r.repo)add('Repo','repo','Open repository · '+r.path)
        else if(r.path!==r.project)add('Folder','folder','Open folder · '+r.path)
        if(r.code){
          add('Deliverables','deliverables')
        }
        add('Codex','codex','Open in Codex · '+r.path)
        if(r.github)add('GitHub','github',r.github)
      }else if(r.proposal)add('Review move','repair')
      section.append(title,state,actions)
      list.append(section)
    }
    for(const code of selected)if(!visibleProjects.has(code))selected.delete(code)
    countSelection()
    if(!list.childElementCount)list.append(make('p','No projects match this view.'))
  }
  $('refresh').onclick=()=>refresh()

  $('tags').onclick=async()=>{
    const dialog=$('question')
    dialog.querySelector('h3').textContent='Apply Finder tags?'
    dialog.querySelector('p').textContent='Update Studio and GitHub tags on the saved directory. Other tags are preserved.'
    dialog.querySelector('[value=yes]').textContent='Apply tags'
    dialog.returnValue='cancel'
    const accepted=new Promise(resolve=>dialog.onclose=()=>resolve(dialog.returnValue==='yes'))
    dialog.showModal()
    if(!await accepted)return
    try{const result=await request('tags');$('notice').textContent=result.issues+' tag errors.'}
    catch(err){$('notice').textContent=err.message}
  }
  document.addEventListener('visibilitychange',()=>document.hidden?busy.forEach(c=>c.abort()):pump())
  $('register').onclick=()=>request('register').catch(()=>$('notice').textContent='Check that Excel and the Work Register are installed.')
  $('query').oninput=draw
  $('filter').onchange=draw
  refresh('saved')
})()
