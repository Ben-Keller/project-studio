function displayNameForCard(card) {
  return state.names[card.dataset.slug] || card.dataset.detailName || card.dataset.slug;
}

function updateCardDisplayName(card) {
  const name = displayNameForCard(card);
  const title = card.querySelector('h2');
  if (title) {
    title.textContent = name;
    if (newSince(card)) {
      const star = document.createElement('span');
      star.className='new-app'; star.textContent='*'; star.title='New app';
      star.setAttribute('aria-label','New app');
      title.append(star);
    }
  }
  card.dataset.name = name.toLowerCase();
  const action = card.querySelector('[data-open-detail]');
  if (action) action.setAttribute('aria-label', `View ${name}`);
}

function completionForCard(card) {
  const value = Number(state.completion[card.dataset.slug] || 0);
  return Number.isFinite(value) ? Math.max(0, Math.min(5, Math.round(value))) : 0;
}

function updateCompletionMeter(card) {
  const meter = card.querySelector('[data-completion-meter]');
  if (!meter) return;
  const score = completionForCard(card);
  meter.dataset.score = String(score);
  meter.setAttribute('aria-label', `${card.dataset.detailName || card.dataset.slug} completion: ${score} of 5`);
  meter.querySelectorAll('[data-completion-value]').forEach(button => {
    const value = Number(button.dataset.completionValue || 0);
    const complete = value <= score;
    button.classList.toggle('is-complete', complete);
    button.setAttribute('aria-pressed', String(complete));
  });
}

function setCompletionForCard(card, value) {
  const score = Math.max(1, Math.min(5, Math.round(Number(value) || 1)));
  state.completion[card.dataset.slug] = score;
  saveCompletionScores();
  updateCompletionMeter(card);
  if (selectedDetailCard === card) refreshDetailModal(card);
}

function defaultActivityForCard(card) {
  return card.dataset.disabled === 'true' ? 'inactive' : 'active';
}

function newSince(card) {
  const added=Number(card.dataset.added);
  return added > 1000*Number(state.lastOpened[card.dataset.slug] || 0) ? added : 0;
}

function activityForCard(card) {
  if (newSince(card)) return 'active';
  const activity = state.activity[card.dataset.slug];
  return activity === 'inactive' || activity === 'active' ? activity : defaultActivityForCard(card);
}

function setActivityForCard(card, activity) {
  const normalized = activity === 'inactive' ? 'inactive' : 'active';
  if (normalized === defaultActivityForCard(card)) {
    delete state.activity[card.dataset.slug];
  } else {
    state.activity[card.dataset.slug] = normalized;
  }
  saveActivityGroups();
}

function pinLaneForCard(card) {
  return state.pins.has(card.dataset.slug) ? 'pinned' : 'unpinned';
}

function groupForCard(card) {
  return `${activityForCard(card)}:${pinLaneForCard(card)}`;
}

function groupFor(activity, pinned) {
  return `${activity}:${pinned ? 'pinned' : 'unpinned'}`;
}

function normalizeManualOrder(group) {
  const slugs = cardList
    .filter(card => groupForCard(card) === group)
    .sort((a, b) => Number(a.dataset.order || 0) - Number(b.dataset.order || 0))
    .map(card => card.dataset.slug);
  const known = new Set(slugs);
  const current = (state.manualOrder[group] || []).filter(slug => known.has(slug));
  const currentSet = new Set(current);
  const missing = slugs.filter(slug => !currentSet.has(slug));
  state.manualOrder[group] = [...current, ...missing];
  return state.manualOrder[group];
}

function manualRank(card) {
  const order = normalizeManualOrder(groupForCard(card));
  const index = order.indexOf(card.dataset.slug);
  return index === -1 ? Number(card.dataset.order || 0) : index;
}

function groupRank(card) {
  const index = manualGroups.indexOf(groupForCard(card));
  return index === -1 ? manualGroups.length : index;
}

function defaultSortDirection(sort) {
  return sort === 'name' ? 1 : -1;
}

function updateSortButtons() {
  document.querySelectorAll('[data-sort]').forEach(item => {
    const active = item.dataset.sort === state.sort;
    item.classList.toggle('active', active);
    item.setAttribute('aria-pressed', String(active));
  });
  const nameButton = document.querySelector('[data-sort="name"]');
  const modifiedButton = document.querySelector('[data-sort="modified"]');
  const createdButton = document.querySelector('[data-sort="created"]');
  if (nameButton) nameButton.textContent = state.sort === 'name' && state.sortDirection < 0 ? 'Z→A' : 'A→Z';
  if (modifiedButton) modifiedButton.textContent = state.sort === 'modified' && state.sortDirection > 0 ? 'Oldest' : 'Recent';
  if (createdButton) createdButton.textContent = state.sort === 'created' && state.sortDirection > 0 ? 'Oldest' : 'Newest';
}

function setSortMode(nextSort) {
  if (nextSort === state.sort && nextSort !== 'manual') {
    state.sortDirection *= -1;
  } else {
    state.sort = nextSort;
    state.sortDirection = nextSort === 'manual' ? 1 : defaultSortDirection(nextSort);
  }
  updateSortButtons();
}

function sortValue(card) {
  if (state.sort === 'name') return card.dataset.name || '';
  if (state.sort === 'created') return Number(card.dataset.created || 0);
  if (state.sort === 'modified') return lastOpenedForCard(card);
  return manualRank(card);
}

function compareCards(a, b) {
  const newest = newSince(b)-newSince(a);
  if (newest) return newest;
  if (state.sort === 'manual') {
    const groupDiff = groupRank(a) - groupRank(b);
    if (groupDiff) return groupDiff;
    return manualRank(a) - manualRank(b);
  }
  const aValue = sortValue(a);
  const bValue = sortValue(b);
  if (typeof aValue === 'string' || typeof bValue === 'string') {
    return String(aValue).localeCompare(String(bValue)) * state.sortDirection;
  }
  return (Number(aValue) - Number(bValue)) * state.sortDirection;
}

function normalizedSearchText(value) {
  return String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}

function cardSearchText(card) {
  if (!card.dataset.searchText) {
    const values = [
      card.dataset.slug,
      card.dataset.category,
      card.dataset.agency,
      card.dataset.groupLabel,
      card.dataset.tags,
      card.dataset.detailName,
      card.dataset.detailNote,
      card.dataset.detailDescription,
      card.dataset.detailHeadline,
      card.dataset.detailRole,
      card.dataset.detailTags,
      card.dataset.detailTech,
      card.dataset.detailKind,
      card.dataset.detailGroup,
      card.dataset.detailEndpoint,
      card.dataset.detailLaunchUrl,
      card.textContent,
    ];
    card.dataset.searchText = normalizedSearchText(values.filter(Boolean).join(' '));
  }
  return card.dataset.searchText;
}

function cardMatchesQuery(card) {
  const query = normalizedSearchText(state.query);
  if (!query) return true;
  const searchText = cardSearchText(card);
  return query.split(/\s+/).every(term => searchText.includes(term));
}

function cardVisible(card) {
  if (!cardMatchesQuery(card)) return false;
  return !state.filterTags.length || JSON.parse(card.dataset.filterTags).some(label=>state.filterTags.includes(label));
}

function formatEpoch(value) {
  const numeric = Number(value || 0);
  if (!numeric) return '-';
  return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(new Date(numeric * 1000));
}

function lastOpenedForCard(card) {
  const value = Number(state.lastOpened[card.dataset.slug] || 0);
  return Number.isFinite(value) ? value : 0;
}

function formatLastOpened(value) {
  const opened = Number(value || 0);
  if (!opened) return '';
  const elapsed = Math.max(1, Math.floor(Date.now() / 1000) - opened);
  if (elapsed < 60) return `${elapsed}s`;
  if (elapsed < 3600) return `${Math.floor(elapsed / 60)}m`;
  if (elapsed < 86400) return `${Math.floor(elapsed / 3600)}h`;
  if (elapsed < 604800) return `${Math.floor(elapsed / 86400)}d`;
  if (elapsed < 2629800) return `${Math.floor(elapsed / 604800)}w`;
  if (elapsed < 31557600) return `${Math.floor(elapsed / 2629800)}m`;
  return `${Math.floor(elapsed / 31557600)}y`;
}

function updateRecentLabel(card) {
  const label = card.querySelector('[data-role="recent-label"]');
  if (!label) return;
  const opened = lastOpenedForCard(card);
  const date = card.querySelector('[data-role="opened-label"]');
  if (date) date.textContent = opened ? formatEpoch(opened) : 'Never';
  const text = formatLastOpened(opened);
  const showRecent = state.sort === 'modified' && Boolean(text);
  label.hidden = !showRecent;
  card.classList.toggle('show-recent', showRecent);
  label.textContent = showRecent ? text : '';
}

function recentReorderDeferred() {
  return state.sort === 'modified' && Date.now() < Number(state.deferRecentReorderUntil || 0);
}

function updateRecentLabelsOnly() {
  cardList.forEach(updateRecentLabel);
}

function freezeRecentOrder() {
  if (state.sort !== 'modified') return;
  const ordered = [...cardList]
    .filter(card => !card.classList.contains('hidden'))
    .sort((a, b) => Number(getComputedStyle(a).order || 0) - Number(getComputedStyle(b).order || 0));
  state.frozenRecentOrders = Object.fromEntries(
    ordered.map((card, index) => [card.dataset.slug, card.style.order || String(index)]),
  );
}

function restoreFrozenRecentOrder() {
  if (!state.frozenRecentOrders) return;
  cardList.forEach(card => {
    const frozenOrder = state.frozenRecentOrders[card.dataset.slug];
    if (frozenOrder !== undefined) card.style.order = frozenOrder;
  });
}

function markCardOpened(card) {
  if (!card || card.dataset.detailDisabled === 'true') return;
  freezeRecentOrder();
  state.lastOpened[card.dataset.slug] = Math.max(Date.now(),Number(card.dataset.added)||0) / 1000;
  updateCardDisplayName(card);
  state.deferRecentReorderUntil = Math.max(
    Number(state.deferRecentReorderUntil || 0),
    Date.now() + RECENT_REORDER_DELAY_MS,
  );
  saveLastOpened();
  updateRecentLabel(card);
  restoreFrozenRecentOrder();
}
