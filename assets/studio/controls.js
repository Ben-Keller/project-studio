const { displayCards, updateVisibleCount } = (() => {
  const tagGroups = document.getElementById('tagGroups');
  const subgroups = document.querySelectorAll('.segmented--tags');
  const cardZoom = document.getElementById('cardZoom');
  const zoomAuto = document.getElementById('zoomAuto');
  const zoomOut = document.getElementById('zoomOut');
  const zoomIn = document.getElementById('zoomIn');

  // Measure in the slider's own scroll coordinates, even after a view switch.
  function positionThumb(row, button = row.querySelector('.active')) {
    if (!button?.offsetWidth) return;
    row.style.setProperty('--thumb-top',button.offsetTop+'px');
    row.style.setProperty('--thumb-height',button.offsetHeight+'px');
    row.style.setProperty('--thumb-left',button.offsetLeft+'px');
    row.style.setProperty('--thumb-width',button.offsetWidth+'px');
    row.classList.add('measured');
    const left = button.offsetLeft - 4;
    const right = button.offsetLeft + button.offsetWidth + 4;
    if (left < row.scrollLeft) row.scrollLeft = left;
    else if (right > row.scrollLeft + row.clientWidth) row.scrollLeft = right - row.clientWidth;
  }

  function selectSegment(button) {
    const row = button.parentElement;
    for (const item of row.children) {
      const active = item === button;
      item.classList.toggle('active',active);
      item.setAttribute('aria-pressed',String(active));
      if (item.hasAttribute('aria-controls')) item.setAttribute('aria-expanded',String(active));
    }
    positionThumb(row,button);
  }

  function filterApps(button) {
    selectSegment(button);
    if (button.parentElement === tagGroups) {
      for (const row of subgroups) {
        row.hidden = row.id !== button.getAttribute('aria-controls');
        if (!row.hidden) selectSegment(row.firstElementChild);
      }
    }
    state.filterTags = JSON.parse(button.dataset.filter);
    applyLayout();
  }

  const sliderObserver = new ResizeObserver(entries => {
    for (const {target} of entries) positionThumb(target);
  });
  for (const row of [tagGroups, ...subgroups]) {
    sliderObserver.observe(row);
    row.addEventListener('click', event => {
      const button = event.target.closest('[data-filter]');
      if (button) filterApps(button);
    });
    row.addEventListener('keydown', event => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const buttons = [...row.children];
      const i = buttons.indexOf(event.target);
      const n = buttons.length;
      const next = {ArrowLeft:(i+n-1)%n, ArrowRight:(i+1)%n, Home:0, End:n-1}[event.key];
      if (i < 0 || !Number.isInteger(next)) return;
      event.preventDefault();
      buttons[next].focus({preventScroll:true});
      buttons[next].click();
    });
    // Preserve ordinary clicks and native touch scrolling. A mouse
    // dragged across segments previews the new choice until release.
    row.addEventListener('pointerdown', event => {
      if (event.pointerType !== 'mouse' || event.button !== 0 || !event.target.matches('button')) return;
      event.target.setPointerCapture(event.pointerId);
    });
    row.addEventListener('pointermove', event => {
      if (event.pointerType !== 'mouse' || event.buttons !== 1) return;
      const target = document.elementFromPoint(event.clientX,event.clientY);
      if (target?.parentElement !== row || !target.matches('button')) return;
      if (event.target !== target && event.target.hasPointerCapture(event.pointerId)) {
        row.setPointerCapture(event.pointerId);
        positionThumb(row,target);
      }
    });
    row.addEventListener('pointerup', event => {
      if (!row.hasPointerCapture(event.pointerId)) return;
      const target = document.elementFromPoint(event.clientX,event.clientY);
      if (target?.parentElement === row && target.matches('button')) {
        target.click();
        target.focus({preventScroll:true});
      }
    });
    row.addEventListener('lostpointercapture', () => positionThumb(row));
  }

  // Legacy preferences are positions on the same continuous scale.
  const originalWidths = JSON.parse(cardZoom.dataset.widths);
  const maxZoom = originalWidths.length - 1;
  let visibleCount = 0;
  let observedMode;
  let gridWidth = grid.clientWidth;
  let widths = fitWidths(gridWidth);

  // Use the whole slider even when the window is narrower than the largest card.
  function fitWidths(available) {
    const min = originalWidths[0], max = originalWidths[maxZoom];
    if (available <= min || available >= max) return originalWidths;
    const scale = (available - min) / (max - min);
    return originalWidths.map(w => min + (w - min) * scale);
  }

  function automaticWidth() {
    const minimum = originalWidths[visibleCount && visibleCount <= 4 ? 3 : 2];
    if (!gridWidth || !visibleCount) return Math.min(minimum, widths[maxZoom]);
    const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
    const columns = Math.max(1, Math.min(visibleCount, Math.floor((gridWidth + gap) / (minimum + gap))));
    if (columns === 1) return Math.min(gridWidth, widths[maxZoom]);
    return Math.floor((gridWidth + gap) / columns - gap);
  }

  function syncZoom() {
    const auto = grid.dataset.zoom === 'auto';
    let position = Number(grid.dataset.zoom);
    let width;
    if (auto) {
      width = automaticWidth();
      const i = Math.max(1, widths.findIndex(value => value >= width));
      position = Math.max(.01, i - (widths[i] - width) / (widths[i] - widths[i-1]));
    } else {
      const i = Math.min(Math.floor(position), maxZoom - 1);
      width = widths[i] + (widths[i+1] - widths[i]) * (position - i);
    }
    grid.style.setProperty('--tile', width + 'px');
    // Pinning the Auto size must not round up and drop a column.
    if (auto) cardZoom.value = Math.floor(position * 100) / 100;
    cardZoom.style.setProperty('--fill', 100 * position / maxZoom + '%');
    const label = position === 0 ? 'Classic icons' : Math.round(Math.min(gridWidth || width, width)) + ' px';
    cardZoom.title = (auto ? 'Auto · ' : '') + label;
    cardZoom.setAttribute('aria-valuetext', cardZoom.title);
    zoomAuto.setAttribute('aria-pressed', String(auto));
    zoomOut.disabled = position === 0;
    zoomIn.disabled = position === maxZoom;
  }

  function displayCards(value, save=true) {
    const zoom = value === 'classic' ? '0' :
      /^(?:[0-5](?:\.\d{1,2})?|6(?:\.0{1,2})?)$/.test(value) ? String(Number(value)) : 'auto';
    const mode = zoom === '0' ? 'classic' : 'visual';
    if (observedMode !== mode) {
      mediaCards.disconnect();
      if (mode === 'visual') cardList.forEach(card=>mediaCards.observe(card));
      observedMode = mode;
    }
    grid.dataset.layoutMode = mode;
    grid.dataset.zoom = zoom;
    if (zoom !== 'auto' && cardZoom.value !== zoom) cardZoom.value = zoom;
    syncZoom();
    if (save) window.studioPreferences.setItem('studioCardLayout', zoom);
  }

  new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    if (!width || width === gridWidth) return;
    gridWidth = width;
    widths = fitWidths(width);
    syncZoom();
  }).observe(grid);
  // During a drag only update sizing. Persist once on release or keyboard change.
  cardZoom.oninput = () => displayCards(cardZoom.value, false);
  cardZoom.onchange = () => displayCards(cardZoom.value);
  cardZoom.onclick = () => {
    if (grid.dataset.zoom === 'auto') displayCards(cardZoom.value);
  };
  zoomOut.onclick = () => displayCards(Math.ceil(cardZoom.value)-1);
  zoomIn.onclick = () => displayCards(Math.floor(cardZoom.value)+1);
  zoomAuto.onclick = () => displayCards('auto');

  function updateVisibleCount(count) {
    if (visibleCount === count) return;
    visibleCount = count;
    if (grid.dataset.zoom === 'auto') syncZoom();
  }

  return { displayCards, updateVisibleCount };
})();
