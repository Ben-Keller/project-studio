function applyLayout() {
  const visible = [];
  cardList.forEach(card => {
    updateCardDisplayName(card);
    const pinned = state.pins.has(card.dataset.slug);
    const activity = activityForCard(card);
    card.classList.toggle('pinned', pinned && state.sort === 'manual');
    card.classList.toggle('inactive', activity === 'inactive' && state.sort === 'manual');
    const pin = card.querySelector('[data-pin]');
    if (pin) {
      pin.textContent = pinned ? '★' : '☆';
      pin.setAttribute('aria-pressed', String(pinned));
      pin.title = pinned ? 'Pinned in default layout' : 'Pin in default layout';
    }
    const activityButton = card.querySelector('[data-activity-toggle]');
    if (activityButton) {
      activityButton.textContent = activity === 'active' ? 'Move to inactive' : 'Move to active';
    }
    syncCardLaunchLink(card);
    updateCompletionMeter(card);
    updateRecentLabel(card);
    const show = cardVisible(card);
    card.classList.toggle('hidden', !show);
    if (show) visible.push(card);
  });
  const manual = state.sort === 'manual';
  updateVisibleCount(visible.length);
  inactiveDivider.classList.toggle('hidden', true);
  activeDivider.style.order = '0';
  inactiveDivider.style.order = '10000';
  let activeCount = 0;
  let inactiveCount = 0;
  visible.sort(compareCards).forEach((card, index) => {
    if (!manual) {
      card.style.order = String(index);
      return;
    }
    if (activityForCard(card) === 'active') {
      card.style.order = String(10 + activeCount);
      activeCount += 1;
    } else {
      card.style.order = String(10010 + inactiveCount);
      inactiveCount += 1;
    }
  });
  activeDivider.classList.toggle('hidden', !manual || activeCount === 0);
  inactiveDivider.classList.toggle('hidden', !manual || inactiveCount === 0);
  if (recentReorderDeferred()) restoreFrozenRecentOrder();
}

function render(payload) {
  let ready = 0;
  let running = 0;
  let blocked = 0;
  let external = 0;
  let activeLocalServers = 0;
  let historyChanged = false;
  payload.apps.forEach(app => {
    const card = cards.get(app.slug);
    if (!card) return;
    const serverOpened = Number(app.history?.last_opened_at || 0);
    if (!newSince(card) && serverOpened && serverOpened > Number(state.lastOpened[app.slug] || 0)) {
      state.lastOpened[app.slug] = serverOpened;
      historyChanged = true;
    }
    card.dataset.statusDiagnostic = app.diagnostic || '';
    card.dataset.statusSuggestions = JSON.stringify(Array.isArray(app.suggestions) ? app.suggestions : []);
    card.dataset.runtimeUrl = app.runtime_url || app.url || '';
    const dot = card.querySelector('[data-role="dot"]');
    const statusLabel = card.querySelector('[data-role="status-label"]');
    dot.classList.remove('ready', 'running', 'offline', 'blocked', 'external');
    if (!app.static && (app.ready || app.running || (!app.passive && app.listening))) {
      activeLocalServers += 1;
    }
    if (app.static) {
      dot.classList.add('external');
      dot.title = 'External link';
      if (statusLabel) statusLabel.textContent = 'External';
      external += 1;
    } else if (app.unchecked) {
      dot.title = 'Unchecked';
      if (statusLabel) statusLabel.textContent = 'Unchecked';
    } else if (app.ready) {
      dot.classList.add('ready');
      dot.title = 'Ready';
      if (statusLabel) statusLabel.textContent = 'Ready';
      ready += 1;
    } else if (app.diagnostic) {
      dot.classList.add('blocked');
      dot.title = app.diagnostic;
      if (statusLabel) statusLabel.textContent = 'Blocked';
      blocked += 1;
    } else if (app.passive && app.listening && !app.running) {
      dot.title = 'Port in use. Run Functional checks to verify the app.';
      if (statusLabel) statusLabel.textContent = 'Port in use';
    } else if (app.running) {
      dot.classList.add('running');
      dot.title = app.passive ? 'Running' : 'Starting';
      if (statusLabel) statusLabel.textContent = dot.title;
      running += 1;
    } else {
      dot.classList.add('offline');
      dot.title = 'Stopped';
      if (statusLabel) statusLabel.textContent = 'Stopped';
    }
  });
  if (historyChanged) saveLastOpened();
  if (summary) summary.innerHTML = `<span>${activeLocalServers} active</span>`;
  if (recentReorderDeferred()) {
    updateRecentLabelsOnly();
    restoreFrozenRecentOrder();
  } else {
    state.frozenRecentOrders = null;
    applyLayout();
  }
  if (selectedDetailCard) refreshDetailModal(selectedDetailCard);
}

// Check visible local cards once. Resume unfinished work on return without rescanning the grid.
const latest = new Map(window.__INITIAL_APPS__.apps.map(app=>[app.slug,app]));
const visibleApps = new Set();
const checked = new Set();
let refreshInFlight = null;
function refreshCard(slug) {
  checked.delete(slug);
  return refresh(false);
}
async function refresh(reset=true) {
  if (reset) checked.clear();
  if (refreshInFlight) return refreshInFlight;
  async function worker() {
    while (!document.hidden) {
      const slug = [...visibleApps].find(id => !checked.has(id));
      if (!slug) return;
      checked.add(slug);
      const app = latest.get(slug);
      if (!app || app.static) continue;
      try {
        const local = url => ['localhost','127.0.0.1','[::1]'].includes(new URL(url).hostname);
        if (!local(app.url) || !local(app.health_url || app.url)) continue;
        const response = await fetch('/api/apps/'+encodeURIComponent(slug)+'/activity',{cache:'no-store'});
        if (response.ok) latest.set(slug,await response.json());
      } catch { /* Keep the last observation when the service is unavailable. */ }
    }
  }
  refreshInFlight = Promise.all([worker(),worker()]).then(()=>{
    if (visibleApps.size) render({apps:[...latest.values()]});
  });
  try {await refreshInFlight;} finally {refreshInFlight=null;}
}

document.getElementById('refresh')?.addEventListener('click', () => refresh().catch(() => {}));
studioSearch?.addEventListener('input', event => {
  state.query = event.target.value || '';
  applyLayout();
});
studioSearch?.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  state.query = '';
  studioSearch.value = '';
  applyLayout();
});
document.addEventListener('click', event => {
  const sortButton = event.target.closest('[data-sort]');
  if (sortButton) {
    event.preventDefault();
    setSortMode(sortButton.dataset.sort || 'manual');
    applyLayout();
  }
});
function closeCardMenus(exceptMenu = null) {
  document.querySelectorAll('.card-menu[open]').forEach(menu => {
    if (menu !== exceptMenu) {
      menu.removeAttribute('open');
      menu.querySelector('summary')?.setAttribute('aria-expanded', 'false');
    }
  });
}

function setCardMenuOpen(menu, open) {
  if (!menu) return;
  const summary = menu.querySelector('summary');
  if (open) {
    closeCardMenus(menu);
    menu.setAttribute('open', '');
  } else {
    menu.removeAttribute('open');
  }
  summary?.setAttribute('aria-expanded', String(Boolean(open)));
}

document.querySelectorAll('.card-menu > summary').forEach(summary => {
  summary.setAttribute('aria-haspopup', 'menu');
  summary.setAttribute('aria-expanded', 'false');
  summary.addEventListener('pointerdown', event => {
    event.stopPropagation();
  });
  summary.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    const menu = summary.closest('.card-menu');
    setCardMenuOpen(menu, !menu?.hasAttribute('open'));
  });
  summary.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    event.stopPropagation();
    const menu = summary.closest('.card-menu');
    setCardMenuOpen(menu, !menu?.hasAttribute('open'));
  });
});

document.querySelectorAll('[data-launch-control]').forEach(link => {
  link.addEventListener('click', event => {
    const card = link.closest('.tool-card');
    if (!card) return;
    event.preventDefault();
    openLaunchUrlForCard(card);
  });
});
detailLaunch.setAttribute('data-launch-control','');
detailLaunch.addEventListener('click', event => {
  if (!selectedDetailCard) return;
  event.preventDefault();
  openLaunchUrlForCard(selectedDetailCard);
});
document.querySelectorAll('[data-completion-value]').forEach(button => {
  button.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    const card = button.closest('.tool-card');
    if (!card) return;
    setCompletionForCard(card, button.dataset.completionValue);
  });
});
document.querySelectorAll('[data-open-detail]').forEach(surface => {
  surface.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    const card = surface.closest('.tool-card');
    if (!card || card.dataset.suppressClick === 'true') return;
    openDetail(card);
  });
  surface.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    const card = surface.closest('.tool-card');
    if (card) openDetail(card);
  });
});
document.querySelectorAll('[data-open-detail-menu]').forEach(button => {
  button.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    const card = button.closest('.tool-card');
    closeCardMenus();
    if (card) openDetail(card);
  });
});
document.querySelectorAll('[data-close-detail]').forEach(control => {
  control.addEventListener('click', closeDetail);
});
document.addEventListener('keydown', event => {
  if (detailModal.hidden || picker.open) return;
  if (event.key === 'Escape') {
    if (!detailPhotoViewer.hidden) {
      closeDetailPhotoViewer();
      return;
    }
    closeDetail();
    return;
  }
  if (event.key !== 'Tab') return;
  const controls = detailFocusableElements();
  if (!controls.length) return;
  const first = controls[0];
  const last = controls[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});
detailStar.addEventListener('click', () => {
  if (!selectedDetailCard) return;
  togglePinCard(selectedDetailCard);
  refreshDetailModal(selectedDetailCard);
});
detailActivity.addEventListener('click', () => {
  if (!selectedDetailCard) return;
  toggleActivityCard(selectedDetailCard);
  refreshDetailModal(selectedDetailCard);
});
detailDocs.addEventListener('click', () => loadDetailReadme());
docClose.addEventListener('click', () => docViewer.classList.remove('visible'));
detailPhotoViewerClose.addEventListener('click', closeDetailPhotoViewer);
detailRenameToggle.addEventListener('click', () => {
  if (!selectedDetailCard) return;
  detailRenameRow.hidden = false;
  detailRename.value = displayNameForCard(selectedDetailCard);
  detailRename.focus();
  detailRename.select();
});
detailRenameCancel.addEventListener('click', () => {
  detailRenameRow.hidden = true;
  if (selectedDetailCard) detailRename.value = displayNameForCard(selectedDetailCard);
});
detailRenameSave.addEventListener('click', () => {
  if (!selectedDetailCard) return;
  const name = detailRename.value.trim();
  if (name) {
    state.names[selectedDetailCard.dataset.slug] = name;
  } else {
    delete state.names[selectedDetailCard.dataset.slug];
  }
  saveRenames();
  applyLayout();
  detailRenameRow.hidden = true;
  refreshDetailModal(selectedDetailCard);
});
detailStop.addEventListener('click', async () => {
  const stopApi = detailStop.dataset.stopApi || '';
  const slug = selectedDetailCard?.dataset.slug;
  if (!stopApi) return;
  detailStop.textContent = 'Stopping...';
  try {
    await fetch(stopApi, { method: 'POST', cache: 'no-store' });
    await refreshCard(slug);
  } catch (error) {
    console.warn('Stop failed', error);
  } finally {
    detailStop.textContent = '■ Stop';
    if (selectedDetailCard) refreshDetailModal(selectedDetailCard);
  }
});
function suppressCardTextSelectionEvent(event) {
  if (!cardSelectionLocked() && !shouldSuppressCardSelection(event.target)) return;
  event.preventDefault();
  clearBrowserSelection();
}

document.addEventListener('pointerdown', event => {
  if (!shouldSuppressCardSelection(event.target)) return;
  lockCardTextSelection();
  event.preventDefault();
}, { capture: true });
document.addEventListener('mousedown', suppressCardTextSelectionEvent, true);
document.addEventListener('selectstart', suppressCardTextSelectionEvent, true);
document.addEventListener('dragstart', suppressCardTextSelectionEvent, true);
document.addEventListener('pointermove', event => {
  if (!cardSelectionLocked()) return;
  event.preventDefault();
  clearBrowserSelection();
}, { capture: true, passive: false });
document.addEventListener('mousemove', event => {
  if (!cardSelectionLocked()) return;
  event.preventDefault();
  clearBrowserSelection();
}, { capture: true, passive: false });
document.addEventListener('selectionchange', () => {
  if (cardSelectionLocked()) clearBrowserSelection();
});

cardList.forEach(card => {
  card.addEventListener('pointerdown', event => startPointerDrag(event, card));
  const mark = card.querySelector('.app-mark');
  if (mark && card.dataset.detailDisabled !== 'true') {
    mark.setAttribute('role', 'button');
    mark.setAttribute('tabindex', '0');
    mark.setAttribute('aria-label', `Launch ${displayNameForCard(card)}`);
    mark.addEventListener('keydown', event => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      event.stopPropagation();
      launchCardFromIcon(card);
    });
  }
  card.addEventListener('click', event => {
    if (card.dataset.suppressClick === 'true') {
      event.preventDefault();
      event.stopPropagation();
      delete card.dataset.suppressClick;
      return;
    }
    if (event.defaultPrevented) {
      return;
    }
    if (isIconLaunchTarget(event.target)) {
      event.preventDefault();
      event.stopPropagation();
      if (!launchCardFromIcon(card)) openDetail(card);
      return;
    }
    if (isInteractiveDragTarget(event.target)) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    openDetail(card);
  }, true);
});
document.querySelectorAll('[data-pin]').forEach(button => {
  button.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    const card = button.closest('.tool-card');
    if (!card) return;
    togglePinCard(card);
  });
});
document.querySelectorAll('[data-activity-toggle]').forEach(button => {
  button.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    const card = button.closest('.tool-card');
    if (!card) return;
    toggleActivityCard(card);
    closeCardMenus();
  });
});
document.addEventListener('click', event => {
  document.querySelectorAll('.card-menu[open]').forEach(menu => {
    if (!menu.contains(event.target)) setCardMenuOpen(menu, false);
  });
});

installResourceMonitor(refresh, escapeInlineHtml);
const appObserver = new IntersectionObserver(entries=>{
  for (const {target,isIntersecting} of entries) {
    const id=target.dataset.slug;
    if (isIntersecting) visibleApps.add(id);
    else visibleApps.delete(id);
  }
  if ([...visibleApps].some(id=>!checked.has(id))) refresh(false).catch(()=>{});
});
displayCards(window.studioPreferences.getItem('studioCardLayout'),false);
render(window.__INITIAL_APPS__);
const requestedCard = cards.get(new URLSearchParams(location.search).get('focus'));
if(requestedCard && !document.getElementById('studioMode').hidden)openDetail(requestedCard);
cards.forEach(card=>appObserver.observe(card));
document.addEventListener('visibilitychange',()=>{if(!document.hidden) refresh(false).catch(()=>{});});
