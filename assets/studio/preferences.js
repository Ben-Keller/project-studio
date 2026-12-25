// Portable preferences live in the workspace; browser storage is an offline cache.
window.studioPreferences = (() => {
  const allowed = new Set(['projectStudioPinnedTools','projectStudioActivityGroups','projectStudioManualOrder',
    'projectStudioCompletionScores','projectStudioRenamedTools','projectStudioSelectedVersions',
    'projectStudioLastOpened','projectStudioPortfolioSettings','projectStudioMode','studioCardLayout']);
  const values = JSON.parse(document.getElementById('studioPreferences')?.textContent || '{}');
  let timer;
  for (const key of allowed) {
    if (!(key in values)) { try { const value=localStorage.getItem(key); if(value!==null)values[key]=value; } catch {} }
  }
  let pending = Promise.resolve();
  function save() {
    // Send writes in order so a slower request can't undo a newer profile edit.
    pending = pending.then(write);
    return pending;
  }
  async function write() {
    try {
      const body=JSON.stringify(values);
      // Large portfolios can exceed the browser's limit on keepalive requests.
      const response=await fetch('/api/preferences',{method:'POST',headers:{'Content-Type':'application/json'},body,keepalive:new Blob([body]).size<60000});
      if(!response.ok)throw new Error('Workspace preferences could not be saved');
      document.getElementById('preferenceSaveError')?.remove();
    } catch {
      if(!document.getElementById('preferenceSaveError')) {
        const notice=document.createElement('p');notice.id='preferenceSaveError';notice.role='status';
        notice.textContent='Preferences are not saved to the workspace. Keep this window open and reload when the service is available.';
        document.body.prepend(notice);
      }
    }
  }
  function schedule() { clearTimeout(timer);timer=setTimeout(save,300); }
  schedule();
  return {flush:async()=>{clearTimeout(timer);await save();return !document.getElementById("preferenceSaveError");},getItem:key=>values[key]??null,setItem(key,value) {
    if(!allowed.has(key))throw new Error('Unsupported preference');
    values[key]=String(value);try {localStorage.setItem(key,String(value));} catch {} schedule();
  }, removeItem(key) { delete values[key];try {localStorage.removeItem(key);} catch {} schedule(); }};
})();
