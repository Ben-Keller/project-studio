// Shared, authenticated search. Build the index only when the palette opens.
(() => {
  const trigger=document.getElementById('studioFind');
  if(!trigger || document.body.hasAttribute('data-studio-load'))return;
  const palette=document.createElement('dialog');
  palette.id='studioPalette';
  palette.setAttribute('aria-label','Search Studio');
  palette.innerHTML='<input type="search" aria-label="Find a project, app or action" placeholder="Find a project, app or action" autocomplete="off" role="combobox" aria-controls="studioMatches" aria-expanded="true"><div role="listbox" aria-label="Results" id="studioMatches"></div><div class="findHint" role="status"></div>';
  document.body.append(palette);
  const input=palette.querySelector('input'), list=palette.querySelector('[role=listbox]'), hint=palette.querySelector('.findHint');
  const actions=[
    ['Project checks','/directory?view=checks','Health'],
    ['What changed','/directory?view=checks&changed=1','Health'],
    ['Discover projects','/directory?view=discover','Find folders'],
    ['Folders','/directory','Directory'],
    ['Review & export','/?mode=portfolio&export=1','Portfolio'],
    ['Deliverables','/deliverables','Timeline · time'],
    ['Keys','/credentials','Connections'],
    ['Studio','/?mode=studio','Apps'],
    ['Portfolio','/?mode=portfolio','Profiles'],
  ];
  let index=actions, cursor=0, generation=0, loading=false, failed=false;
  const normalize=s=>s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  function draw(){
    const q=normalize(input.value.trim()), words=q.split(/\s+/);
    const matches=index.filter(([name,,detail,more])=>{
      const text=normalize([name,detail,more].join(' '));
      return words.every(word=>text.includes(word));
    });
    if(q){
      const score=([name,,detail])=>normalize(name)===q || normalize(detail).split(' · ')[0]===q?0:normalize(name).startsWith(q)?1:2;
      matches.sort((a,b)=>score(a)-score(b));
    }
    cursor=0;
    list.replaceChildren();
    matches.forEach(([name,url,detail],i)=>{
      const link=document.createElement('a'), label=document.createElement('span'), sub=document.createElement('small');
      link.id='studioChoice-'+i;
      link.href=url;
      link.tabIndex=-1;
      link.role='option';
      link.setAttribute('aria-selected',String(i===0));
      label.textContent=name;
      sub.textContent=detail;
      link.append(label,sub);
      link.onclick=async event=>{
        event.preventDefault();
        if(window.studioPreferences && !await window.studioPreferences.flush()){
          hint.textContent='Could not save your edits. Retry before leaving.';return;
        }
        palette.close();
        location.assign(link.href);
      };
      list.append(link);
    });
    if(list.firstChild)input.setAttribute('aria-activedescendant',list.firstChild.id);
    else input.removeAttribute('aria-activedescendant');
    list.scrollTop=0;
    hint.textContent=failed?'Projects unavailable. Reopen search to retry.':loading?'Reading Directory…':
      matches.length?matches.length+' matches    ·    ↑ ↓ to select    ·    Return to open    ·    Esc to close':'No matches';
  }
  async function open(){
    if(palette.open){palette.close();return}
    const turn=++generation;
    loading=true;failed=false;input.value='';index=actions;
    palette.showModal();input.focus();draw();
    try{
      const res=await fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'search'})});
      if(!res.ok)throw Error();
      const data=await res.json();
      if(turn!==generation)return;
      index=[...actions,
        ...data.projects.map(p=>[p.name,'/directory?view=project&project='+encodeURIComponent(p.code),
          [p.code,p.organization,p.stage].filter(Boolean).join(' · '),[...p.paths,...p.apps].join(' ')]),
        ...data.cards.map(c=>[c.name,'/?mode=studio&focus='+encodeURIComponent(c.slug),['App',c.tag].filter(Boolean).join(' · '),c.slug])];
    }catch{failed=true}
    finally{if(turn===generation){loading=false;draw()}}
  }
  trigger.onclick=open;
  input.oninput=draw;
  input.onkeydown=e=>{
    if(!list.children.length)return;
    if(e.key==='Enter'){e.preventDefault();list.children[cursor].click();return}
    if(!['ArrowDown','ArrowUp'].includes(e.key))return;
    e.preventDefault();
    list.children[cursor].setAttribute('aria-selected','false');
    cursor=(cursor+(e.key==='ArrowDown'?1:-1)+list.children.length)%list.children.length;
    const option=list.children[cursor];
    input.setAttribute('aria-activedescendant',option.id);
    option.setAttribute('aria-selected','true');
    option.scrollIntoView({block:'nearest'});
  };
  palette.onclick=e=>{if(e.target===palette)palette.close()};
  document.addEventListener('keydown',e=>{
    if((e.metaKey||e.ctrlKey) && !e.altKey && e.key.toLowerCase()==='k'){
      if(document.querySelector('dialog[open]:not(#studioPalette)'))return;
      e.preventDefault();e.stopPropagation();open();
    }else if(palette.open && e.key==='Escape'){
      e.preventDefault();e.stopPropagation();palette.close();
    }
  },true);
})();
