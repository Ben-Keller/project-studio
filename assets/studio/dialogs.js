// Native dialog supplies focus containment, Escape close and focus restoration.
(() => {
  const byId=id=>document.getElementById(id);
  async function directory(action,fields={}){
    const response=await fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...fields})});
    const result=await response.json();
    if(!response.ok)throw Error('Check the app folder and association. Primary folders stay with their project.');
    return result;
  }
  async function options(select,first){
    select.replaceChildren(new Option(first,''));
    const result=await directory('options');
    for(const {code,title} of result.projects) select.add(new Option(code+' · '+title,code));
  }
  const membership=byId('membership'), select=byId('membershipCode'), apply=byId('membershipApply'), note=byId('membershipMessage');
  let appId,revision;
  function resetLink(){revision=null;apply.textContent='Review';note.textContent='All apps in the selected folder share one project. Launch settings stay unchanged.';}
  select.onchange=resetLink;
  byId('membershipCancel').onclick=()=>membership.close();
  async function link(id,code){
    appId=id;
    resetLink();
    membership.showModal();
    apply.disabled=true;
    try{
      await options(select,'Detach a linked member folder');
      if(code)select.value=code;
      apply.disabled=false;
      if(code && select.value)apply.click();
    }catch(e){note.textContent=e.message;}
  }
  apply.onclick=async()=>{
    const code=select.value;
    select.disabled=apply.disabled=true;
    try{
      const data=await directory('associate',{id:appId,code,revision});
      if(revision){location.reload();return;}
      revision=data.revision;
      note.textContent=data.apps.join(', ')+' · '+data.path+' · '+(data.previous||'Independent')+' → '+(data.project||'Independent')+'. Existing files stay in place.';
      apply.textContent='Confirm change';
    }catch(e){resetLink();note.textContent=e.message;}
    finally{select.disabled=apply.disabled=false;}
  };
  document.addEventListener('click',event=>{
    const btn=event.target.closest('[data-link-project]');
    if(btn){event.stopPropagation();link(btn.closest('[data-slug]').dataset.slug);}
  },true);
})();

(() => {
  const dialog = document.getElementById('categoriesDialog');
  const form = document.getElementById('categoriesForm');
  document.getElementById('editCategoriesButton')?.addEventListener('click', () => dialog.showModal());
  document.getElementById('cancelCategories')?.addEventListener('click', () => dialog.close());
  form?.addEventListener('submit', async event => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    const assignments = Object.fromEntries([...form.querySelectorAll('[data-category-project]')]
      .filter(input => input.value.trim() !== input.defaultValue.trim())
      .map(input => [input.dataset.categoryProject, input.value.trim()]));
    try {
      const response = await fetch('/api/projects/categories', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(assignments)});
      const result = await response.json();
      if (!response.ok) throw Error(result.error || 'Unable to save categories');
      location.reload();
    } catch (error) { document.getElementById('categoriesMessage').textContent = error.message; }
    finally { button.disabled = false; }
  });
})();

document.addEventListener('click',async event=>{
  const control=event.target.closest('[data-work-action]');
  if(!control)return;
  event.stopPropagation();
  const action=control.dataset.workAction,id=control.closest('[data-slug]').dataset.slug;
  try {
    const res=await fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,id})});
    if(!res.ok)throw Error();
  } catch {
    control.textContent=action==='register'?'Check Excel and register path':'Check project folder';
  }
},true);
