function versionOptionsForCard(card) {
  try {
    const parsed = JSON.parse(card.dataset.detailVersions || '[]');
    return Array.isArray(parsed) ? parsed.filter(item => item && item.id && item.label) : [];
  } catch (error) {
    return [];
  }
}

function selectedVersionForCard(card) {
  const options = versionOptionsForCard(card);
  if (!options.length) return null;
  const valid = new Set(options.map(item => item.id));
  const fallback = card.dataset.detailDefaultVersion || options[0].id;
  const saved = state.versions[card.dataset.slug];
  const selected = valid.has(saved) ? saved : (valid.has(fallback) ? fallback : options[0].id);
  return options.find(item => item.id === selected) || options[0];
}




function launchUrlForCard(card) {
  const launchUrl = card.dataset.detailLaunchUrl || '';
  if (!launchUrl || card.dataset.detailDisabled === 'true') return '#';
  const slug = card.dataset.slug;
  const params = new URLSearchParams();
  const version = selectedVersionForCard(card);
  if (version) params.set('version', version.id);
  const query = params.toString();
  const target = card.dataset.detailStatic === 'true'
    ? `/links/${encodeURIComponent(slug)}/open`
    : launchUrl;
  return query ? `${target}${target.includes('?') ? '&' : '?'}${query}` : target;
}

const busy = new Set();
const notice = document.createElement('div');
notice.className = 'launch-notice';
notice.setAttribute('role','status');
notice.hidden = true;
document.body.append(notice);
let noticeTimer;
function notify(text, delay=0) {
  clearTimeout(noticeTimer);
  notice.textContent = text;
  notice.hidden = false;
  if (delay) noticeTimer = setTimeout(()=>notice.hidden=true,delay);
}

window.studioLaunch = async (slug, url, action='open') => {
  const card = cards.get(slug);
  if (!card || busy.has(slug)) return;
  busy.add(slug);
  const name = displayNameForCard(card);
  const native = navigator.userAgent.includes('ProjectStudioNative');
  const tab = !native && action==='open' ? window.open('about:blank','_blank') : null;
  if (tab) tab.opener=null;
  notify(({open:'Opening ',restart:'Restarting ',stop:'Stopping '})[action]+name+'…');
  try {
    const response = await fetch(url,{method:'POST',headers:{'X-Studio-Inline':'1'}});
    if (!response.ok) throw Error('Check the launcher settings and try again.');
    let result = await response.json();
    if (result.blocked || (result.standalone && !result.started.length)) throw Error(result.diagnostic);
    if (action==='stop') {
      notify(result.running ? 'Still running. Check logs.' : name+' stopped',3500);
      return;
    }
    const deadline = Date.now()+45000;
    let delay = 1000;
    while (!result.ready && !result.standalone) {
      if (Date.now()>=deadline || result.blocked || (!result.running && result.diagnostic))
        throw Error(result.diagnostic || 'Still waiting for the app. Check logs.');
      await new Promise(resolve=>setTimeout(resolve,delay));
      delay = Math.min(delay * 2, 5000);
      if (Date.now()>=deadline) throw Error(result.diagnostic || 'Still waiting for the app. Check logs.');
      const check = await fetch('/api/apps/'+slug+'/status');
      if (!check.ok) throw Error('Could not check app status.');
      result = await check.json();
    }
    if (action==='open' && !result.standalone && !result.focused_existing_tab) {
      const target = new URL(result.runtime_url || result.url);
      if (!['http:','https:'].includes(target.protocol) || target.origin===location.origin)
        throw Error('Invalid app address.');
      if (native) location.assign(target.href);
      else if (tab && !tab.closed) tab.location.replace(target.href);
      else {
        notify('Ready · ',15000);
        const link = document.createElement('a');
        link.href=target.href; link.target='_blank'; link.rel='noopener'; link.textContent='Open '+name;
        notice.append(link);
        link.onclick=()=>markCardOpened(card);
        return;
      }
    } else tab?.close();
    markCardOpened(card);
    notify(name+(action==='restart'?' restarted':' opened'),2200);
  } catch (error) {
    tab?.close();
    notify(error.message,8000);
  } finally {
    busy.delete(slug);
    refreshCard(slug).catch(()=>{});
  }
};

document.querySelectorAll('[data-control]').forEach(button=>{
  button.onclick=()=>{
    const card=button.closest('.tool-card') || selectedDetailCard;
    if (!card) return;
    const action=button.dataset.control;
    button.closest('.card-menu')?.removeAttribute('open');
    if (selectedDetailCard) closeDetail();
    window.studioLaunch(card.dataset.slug,'/api/apps/'+card.dataset.slug+'/'+action,action);
  };
});

// Classic cards and background activity need no access to the gallery in Documents.
let galleryRequest;
window.studioGallery = () => galleryRequest ??= fetch('/api/gallery/details')
  .then(response => response.ok ? response.json() : {})
  .then(entries => {
    for (const [slug, fields] of Object.entries(entries)) {
      const card = cards.get(slug);
      if (!card) continue;
      card.dataset.curated = fields.curated ? 'yes' : 'no';
      if (fields.description) card.dataset.detailDescription = fields.description;
      if (fields.headline) card.dataset.detailHeadline = fields.headline;
      const note = card.querySelector('.tool-card__note');
      const summary = [fields.summary, fields.headline, note.textContent, fields.description]
        .find(text => text && text !== card.dataset.detailName);
      note.textContent = summary || '';
      if (fields.role) card.dataset.detailRole = fields.role;
    }
    if (selectedDetailCard) refreshDetailModal(selectedDetailCard);
    return entries;
  }).catch(() => ({}));
// Opening a menu or reading Classic details should not touch Documents.
const detailPreview = document.getElementById('detailPreview');
detailPreview.onclick = async () => {
  const card = selectedDetailCard;
  if (!card) return;
  detailPreview.disabled = true;
  try {
    await loadPreview(card, true);
    if (selectedDetailCard === card && !card.dataset.cover?.startsWith('blob:')) {
      notify('No gallery preview available.', 3500);
    }
  } finally { detailPreview.disabled = false; }
};

const mediaCards = new IntersectionObserver(entries=>{
  for (const {target:card,isIntersecting} of entries) {
    if (isIntersecting) loadPreview(card);
  }
},{rootMargin:'240px'});

async function loadPreview(card, full=false) {
  if (!full && grid.dataset.layoutMode!=='visual') return;
  await window.studioGallery();
  if (full && card!==selectedDetailCard) return;
  const key=full?'cover':'thumbnail';
  if (card.dataset.curated!=='yes' || card.dataset[key] || (!full && grid.dataset.layoutMode!=='visual')) return;
  card.dataset[key]='loading';
  try {
    const reply=await fetch('/api/visuals/'+card.dataset.slug+'/'+(full?'cover':'card')+'.jpg');
    if (!reply.ok) throw Error('Preview unavailable');
    const src=URL.createObjectURL(await reply.blob());
    card.dataset[key]=src;
    if (full) {
      if (card===selectedDetailCard) refreshDetailModal(card);
    } else {
      card.style.setProperty('--artwork','url("'+src+'")');
      card.classList.add('has-artwork');
    }
  } catch { card.dataset[key]='unavailable'; }
}

document.querySelectorAll('[data-open-media]').forEach(button=>{
  const card=button.closest('.tool-card');
  button.onclick=async()=>{
    button.closest('details').open=false;
    try {
      const response=await fetch('/api/open-media/'+card.dataset.slug,{method:'POST'});
      if (!response.ok) throw Error();
    } catch { notify('Could not open the project media folder.',4500); }
  };
});

let checkingCatalog=false;
const canReload=()=>!document.hidden && !busy.size && !dragState.card && detailModal.hidden &&
  (notice.hidden || !notice.querySelector('a')) && !document.querySelector('dialog[open],.card-menu[open],input:focus,textarea:focus,[contenteditable]:focus');
async function checkCatalog() {
  if (checkingCatalog || !canReload()) return;
  checkingCatalog=true;
  try {
    const response=await fetch('/api/projects/revision');
    if (!response.ok) return;
    const {revision,media}=await response.json();
    if ((revision!==document.getElementById('studioMode').dataset.revision || media!==grid.dataset.media)
        && canReload() && await window.studioPreferences.flush() && canReload()) location.reload();
  } catch { /* Retry when the user returns. */ }
  finally { checkingCatalog=false; }
}
// Only check private receipts when returning to Studio. No idle timer.
window.addEventListener('focus',checkCatalog);
document.addEventListener('visibilitychange',checkCatalog);
