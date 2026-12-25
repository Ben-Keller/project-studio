const { isIconLaunchTarget, launchCardFromIcon, isInteractiveDragTarget, shouldSuppressCardSelection, clearBrowserSelection, lockCardTextSelection, cardSelectionLocked, toggleActivityCard, togglePinCard, startPointerDrag } = (() => {
  function isIconLaunchTarget(target) {
    target = target instanceof Element ? target : target?.parentElement;
    if (!target) return false;
    return Boolean(target.closest('.tool-card .app-mark'));
  }

  function launchCardFromIcon(card) {
    return openLaunchUrlForCard(card);
  }

  function isInteractiveDragTarget(target) {
    target = target instanceof Element ? target : target?.parentElement;
    if (!target) return false;
    if (target.closest('[data-completion-value], [data-pin], .card-menu, .section-divider__button')) return true;
    if (isIconLaunchTarget(target)) return true;
    if (target.closest('[data-open-detail]')) return false;
    return Boolean(target.closest('a, button, input, textarea, select, summary, details, [data-no-card-drag]'));
  }

  function shouldSuppressCardSelection(target) {
    target = target instanceof Element ? target : target?.parentElement;
    if (!target) return false;
    return Boolean(target.closest('.tool-card')) && !isInteractiveDragTarget(target);
  }

  function clearBrowserSelection() {
    const selection = window.getSelection ? window.getSelection() : null;
    if (selection && selection.rangeCount) selection.removeAllRanges();
  }

  function lockCardTextSelection() {
    document.documentElement.classList.add('drag-select-lock');
    document.body.classList.add('drag-select-lock');
    document.documentElement.style.webkitUserSelect = 'none';
    document.body.style.webkitUserSelect = 'none';
    document.documentElement.style.userSelect = 'none';
    document.body.style.userSelect = 'none';
    clearBrowserSelection();
  }

  function unlockCardTextSelection() {
    document.documentElement.classList.remove('drag-select-lock');
    document.body.classList.remove('drag-select-lock');
    document.documentElement.style.webkitUserSelect = '';
    document.body.style.webkitUserSelect = '';
    document.documentElement.style.userSelect = '';
    document.body.style.userSelect = '';
    clearBrowserSelection();
  }

  function cardSelectionLocked() {
    return document.body.classList.contains('drag-select-lock');
  }

  function ensureDropLine() {
    if (dragState.dropLine) return dragState.dropLine;
    const line = document.createElement('div');
    line.className = 'drag-drop-line';
    document.body.appendChild(line);
    dragState.dropLine = line;
    return line;
  }

  function hideDropLine() {
    if (dragState.dropLine) dragState.dropLine.classList.remove('visible');
  }

  function captureDragLayoutRects() {
    dragState.layoutRects = cardList
      .filter(card => card !== dragState.card && !card.classList.contains('hidden') && !card.classList.contains('drag-preview'))
      .map(card => {
        const rect = card.getBoundingClientRect();
        return {
          card,
          activity: activityForCard(card),
          left: rect.left,
          right: rect.right,
          top: rect.top,
          bottom: rect.bottom,
          width: rect.width,
          height: rect.height,
          midX: rect.left + rect.width / 2,
          midY: rect.top + rect.height / 2,
          order: Number(card.style.order || card.dataset.order || 0),
        };
      })
      .sort((a, b) => a.activity.localeCompare(b.activity) || a.order - b.order);
  }

  function dragActivityFromPoint(x, y) {
    const inactiveVisible = !inactiveDivider.classList.contains('hidden');
    if (!inactiveVisible) return activityForCard(dragState.card);
    const inactiveTop = inactiveDivider.getBoundingClientRect().top;
    return y >= inactiveTop ? 'inactive' : 'active';
  }

  function snapshotsInVisualOrder(activity) {
    return dragState.layoutRects
      .filter(item => item.activity === activity)
      .sort((a, b) => {
        const rowThreshold = Math.min(a.height, b.height) * 0.48;
        if (Math.abs(a.midY - b.midY) > rowThreshold) return a.midY - b.midY;
        return a.midX - b.midX;
      });
  }

  function sameVisualRow(a, b) {
    return Math.abs(a.midY - b.midY) <= Math.min(a.height, b.height) * 0.58;
  }

  function arraysEqual(left, right) {
    return left.length === right.length && left.every((item, index) => item === right[index]);
  }

  function targetDropWouldChange(targetCard, afterTarget) {
    if (!dragState.card || !targetCard || targetCard === dragState.card) return false;
    const dragSlug = dragState.card.dataset.slug;
    const targetSlug = targetCard.dataset.slug;
    const targetActivity = activityForCard(targetCard);
    const targetPinned = state.pins.has(targetSlug);
    const dragPinned = state.pins.has(dragSlug);
    if (targetPinned !== dragPinned) return true;
    const currentGroup = groupForCard(dragState.card);
    const targetGroup = groupFor(targetActivity, dragPinned);
    if (currentGroup !== targetGroup) return true;
    const before = [...normalizeManualOrder(targetGroup)];
    const after = before.filter(slug => slug !== dragSlug);
    const targetIndex = after.indexOf(targetSlug);
    if (targetIndex === -1) return false;
    after.splice(targetIndex + (afterTarget ? 1 : 0), 0, dragSlug);
    return !arraysEqual(before, after);
  }

  function projectedDragRect() {
    const fallback = dragState.card?.getBoundingClientRect();
    const width = dragState.preview ? dragState.preview.offsetWidth : (fallback?.width || 0);
    const height = dragState.preview ? dragState.preview.offsetHeight : (fallback?.height || 0);
    const left = dragState.pointerX - dragState.offsetX;
    const top = dragState.pointerY - dragState.offsetY;
    return {
      left,
      top,
      right: left + width,
      bottom: top + height,
      width,
      height,
      midX: left + width / 2,
      midY: top + height / 2,
    };
  }

  function positionDropLineForSnapshot(snapshot) {
    const line = ensureDropLine();
    line.style.width = `${Math.max(80, snapshot.width)}px`;
    line.style.height = `${Math.max(80, snapshot.height)}px`;
    line.style.transform = `translate3d(${snapshot.left}px, ${snapshot.top}px, 0)`;
    line.classList.add('visible');
  }

  function positionDropLineForZone(activity) {
    const line = ensureDropLine();
    const divider = activity === 'inactive' ? inactiveDivider : activeDivider;
    const rect = divider.getBoundingClientRect();
    const cardRect = dragState.card?.getBoundingClientRect();
    const width = Math.max(120, cardRect?.width || 220);
    const height = Math.max(90, cardRect?.height || 160);
    line.style.width = `${width}px`;
    line.style.height = `${height}px`;
    line.style.transform = `translate3d(${rect.left}px, ${rect.top + rect.height + 12}px, 0)`;
    line.classList.add('visible');
  }

  function clearDragIndicators() {
    document.querySelectorAll('[data-activity-drop]').forEach(zone => zone.classList.remove('is-drop-target'));
    hideDropLine();
  }

  function clearDragTargets() {
    clearDragIndicators();
    cardList.forEach(card => card.classList.remove('is-dragging'));
    document.body.classList.remove('drag-active');
    dragState.noopDrop = false;
    unlockCardTextSelection();
    if (dragState.frame) {
      cancelAnimationFrame(dragState.frame);
      dragState.frame = null;
    }
  }

  function removeFromManualOrders(slug) {
    manualGroups.forEach(group => {
      state.manualOrder[group] = (state.manualOrder[group] || []).filter(item => item !== slug);
    });
  }

  function insertInManualGroup(slug, group, placement, targetSlug, afterTarget) {
    const order = normalizeManualOrder(group).filter(item => item !== slug);
    if (targetSlug) {
      const targetIndex = order.indexOf(targetSlug);
      if (targetIndex !== -1) {
        order.splice(targetIndex + (afterTarget ? 1 : 0), 0, slug);
      } else if (placement === 'start') {
        order.unshift(slug);
      } else {
        order.push(slug);
      }
    } else if (placement === 'start') {
      order.unshift(slug);
    } else {
      order.push(slug);
    }
    state.manualOrder[group] = order;
  }

  function moveCardToActivity(card, activity, placement = 'end') {
    if (!card) return;
    setSortMode('manual');
    const slug = card.dataset.slug;
    const nextActivity = activity === 'inactive' ? 'inactive' : 'active';
    removeFromManualOrders(slug);
    setActivityForCard(card, nextActivity);
    insertInManualGroup(slug, groupFor(nextActivity, state.pins.has(slug)), placement);
    saveManualOrder();
  }

  function toggleActivityCard(card) {
    moveCardToActivity(card, activityForCard(card) === 'active' ? 'inactive' : 'active', 'end');
    applyLayout();
  }

  function togglePinCard(card) {
    if (!card) return;
    const slug = card.dataset.slug;
    const wasPinned = state.pins.has(slug);
    if (wasPinned) {
      state.pins.delete(slug);
    } else {
      state.pins.add(slug);
    }
    const newGroup = groupForCard(card);
    removeFromManualOrders(slug);
    insertInManualGroup(slug, newGroup, wasPinned ? 'start' : 'end');
    savePins();
    saveManualOrder();
    applyLayout();
  }

  function reorderDraggedCard(targetCard, afterTarget) {
    if (!dragState.card || !targetCard || targetCard === dragState.card) return;
    setSortMode('manual');
    const dragSlug = dragState.card.dataset.slug;
    const targetSlug = targetCard.dataset.slug;
    const targetActivity = activityForCard(targetCard);
    const targetPinned = state.pins.has(targetSlug);
    const dragPinned = state.pins.has(dragSlug);
    removeFromManualOrders(dragSlug);
    setActivityForCard(dragState.card, targetActivity);
    if (targetPinned === dragPinned) {
      insertInManualGroup(dragSlug, groupFor(targetActivity, dragPinned), 'end', targetSlug, afterTarget);
    } else {
      insertInManualGroup(dragSlug, groupFor(targetActivity, dragPinned), targetPinned ? 'end' : 'start');
    }
    saveManualOrder();
  }

  function updateDragPreview() {
    dragState.frame = null;
    if (!dragState.preview) return;
    const x = dragState.pointerX - dragState.offsetX;
    const y = dragState.pointerY - dragState.offsetY;
    dragState.preview.style.transform = `translate3d(${x}px, ${y}px, 0) rotate(.35deg)`;
  }

  function scheduleDragPreview() {
    if (!dragState.preview || dragState.frame) return;
    dragState.frame = requestAnimationFrame(updateDragPreview);
  }

  function createDragPreview(card, event) {
    const rect = card.getBoundingClientRect();
    const preview = card.cloneNode(true);
    preview.classList.add('drag-preview');
    preview.dataset.layoutMode = grid.dataset.layoutMode;
    preview.classList.remove('is-dragging', 'hidden');
    preview.style.width = `${rect.width}px`;
    preview.style.height = `${rect.height}px`;
    preview.style.transform = `translate3d(${rect.left}px, ${rect.top}px, 0)`;
    document.body.appendChild(preview);
    dragState.preview = preview;
    dragState.pointerX = event.clientX;
    dragState.pointerY = event.clientY;
    dragState.offsetX = event.clientX - rect.left;
    dragState.offsetY = event.clientY - rect.top;
    captureDragLayoutRects();
    scheduleDragPreview();
  }

  function nearestDropTargetFromDraggedCard() {
    const projected = projectedDragRect();
    const x = projected.midX;
    const y = projected.midY;
    const activity = dragActivityFromPoint(x, y);
    const candidates = dragState.layoutRects.filter(item => item.activity === activity);
    if (!candidates.length) return { card: null, afterTarget: false, activity };
    let best = null;
    let bestScore = Number.POSITIVE_INFINITY;
    candidates.forEach(item => {
      const outsideX = x < item.left ? item.left - x : x > item.right ? x - item.right : 0;
      const outsideY = y < item.top ? item.top - y : y > item.bottom ? y - item.bottom : 0;
      const centerX = Math.abs(x - item.midX) / Math.max(item.width, 1);
      const centerY = Math.abs(y - item.midY) / Math.max(item.height, 1);
      const score = outsideX * outsideX + outsideY * outsideY + centerX * 80 + centerY * 120;
      if (score < bestScore) {
        best = item;
        bestScore = score;
      }
    });
    if (!best) return { card: null, afterTarget: false, activity };
    const nearCenter = Math.abs(x - best.midX) < best.width * 0.16;
    const afterTarget = x > best.midX || (nearCenter && y > best.midY);
    return { card: best.card, snapshot: best, afterTarget, activity };
  }

  function updateDragIndicators(target) {
    clearDragIndicators();
    dragState.target = target.card || null;
    dragState.afterTarget = Boolean(target.afterTarget);
    dragState.dropActivity = target.activity || null;
    dragState.noopDrop = false;
    if (target.card && target.snapshot) {
      const wouldChange = targetDropWouldChange(target.card, Boolean(target.afterTarget));
      dragState.noopDrop = !wouldChange;
      if (wouldChange) {
        positionDropLineForSnapshot(target.snapshot);
      } else {
        hideDropLine();
      }
    } else if (target.activity) {
      positionDropLineForZone(target.activity);
    } else {
      hideDropLine();
    }
  }

  function snapPreviewToCard(preview, card) {
    if (!preview || !card) return;
    const rect = card.getBoundingClientRect();
    preview.classList.add('is-snapping');
    preview.style.width = `${rect.width}px`;
    preview.style.height = `${rect.height}px`;
    preview.style.transform = `translate3d(${rect.left}px, ${rect.top}px, 0) rotate(0deg)`;
    window.setTimeout(() => {
      preview.remove();
      card.classList.remove('is-dragging');
      document.body.classList.remove('drag-active');
      unlockCardTextSelection();
    }, 230);
  }

  function startPointerDrag(event, source) {
    if (event.button !== undefined && event.button !== 0) return;
    if (isInteractiveDragTarget(event.target)) return;
    const card = source.closest('.tool-card');
    if (!card) return;
    event.preventDefault();
    lockCardTextSelection();
    dragState.card = card;
    dragState.preview = null;
    dragState.target = null;
    dragState.afterTarget = false;
    dragState.dropActivity = null;
    dragState.noopDrop = false;
    dragState.startX = event.clientX;
    dragState.startY = event.clientY;
    dragState.pointerX = event.clientX;
    dragState.pointerY = event.clientY;
    dragState.moved = false;
    if (source.setPointerCapture && event.pointerId !== undefined) {
      dragState.pointerId = event.pointerId;
      source.setPointerCapture(event.pointerId);
    }
    clearBrowserSelection();
    document.addEventListener('pointermove', handlePointerDragMove);
    document.addEventListener('pointerup', finishPointerDrag);
    document.addEventListener('pointercancel', cancelPointerDrag);
  }

  function handlePointerDragMove(event) {
    if (!dragState.card) return;
    const distance = Math.hypot(event.clientX - dragState.startX, event.clientY - dragState.startY);
    if (distance > 5 && !dragState.moved) {
      dragState.moved = true;
      setSortMode('manual');
      dragState.card.classList.add('is-dragging');
      document.body.classList.add('drag-active');
      createDragPreview(dragState.card, { clientX: dragState.startX, clientY: dragState.startY });
    }
    if (!dragState.moved) return;
    event.preventDefault();
    dragState.pointerX = event.clientX;
    dragState.pointerY = event.clientY;
    scheduleDragPreview();
    updateDragIndicators(nearestDropTargetFromDraggedCard());
  }

  function detachPointerDragListeners() {
    document.removeEventListener('pointermove', handlePointerDragMove);
    document.removeEventListener('pointerup', finishPointerDrag);
    document.removeEventListener('pointercancel', cancelPointerDrag);
  }

  function cancelPointerDrag() {
    const preview = dragState.preview;
    detachPointerDragListeners();
    if (preview) preview.remove();
    dragState.card = null;
    dragState.preview = null;
    dragState.target = null;
    dragState.dropActivity = null;
    dragState.noopDrop = false;
    dragState.layoutRects = [];
    clearDragTargets();
  }

  function finishPointerDrag(event) {
    if (!dragState.card) return;
    if (!dragState.moved) {
      cancelPointerDrag();
      return;
    }
    event.preventDefault();
    detachPointerDragListeners();
    unlockCardTextSelection();
    const card = dragState.card;
    const preview = dragState.preview;
    const target = dragState.target;
    const afterTarget = dragState.afterTarget;
    const dropActivity = dragState.dropActivity;
    const noopDrop = dragState.noopDrop;
    const projected = projectedDragRect();
    clearDragIndicators();
    card.dataset.suppressClick = 'true';
    window.setTimeout(() => delete card.dataset.suppressClick, 0);
    if (noopDrop) {
      // Same-slot drops should snap back without mutating order or showing a destination.
    } else if (target) {
      reorderDraggedCard(target, afterTarget);
    } else if (dropActivity) {
      moveCardToActivity(card, dropActivity, 'start');
    } else {
      const inactiveVisible = !inactiveDivider.classList.contains('hidden');
      const inactiveTop = inactiveVisible ? inactiveDivider.getBoundingClientRect().top : Number.POSITIVE_INFINITY;
      moveCardToActivity(card, projected.midY >= inactiveTop ? 'inactive' : 'active', 'end');
    }
    dragState.card = null;
    dragState.preview = null;
    dragState.target = null;
    dragState.dropActivity = null;
    dragState.noopDrop = false;
    dragState.layoutRects = [];
    if (dragState.frame) {
      cancelAnimationFrame(dragState.frame);
      dragState.frame = null;
    }
    applyLayout();
    snapPreviewToCard(preview, card);
  }

  return { isIconLaunchTarget, launchCardFromIcon, isInteractiveDragTarget, shouldSuppressCardSelection, clearBrowserSelection, lockCardTextSelection, cardSelectionLocked, toggleActivityCard, togglePinCard, startPointerDrag };
})();
