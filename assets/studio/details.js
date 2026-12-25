const { escapeInlineHtml, detailFocusableElements, closeDetailPhotoViewer, refreshDetailModal, openDetail, closeDetail, loadDetailReadme } = (() => {
  function setDetailControlVisible(element, visible) {
    if (!element) return;
    element.hidden = !visible;
  }

  function parseDetailList(value) {
    try {
      const parsed = JSON.parse(value || '[]');
      return Array.isArray(parsed) ? parsed.filter(Boolean) : [];
    } catch (error) {
      return [];
    }
  }

  function escapeInlineHtml(value) {
    return String(value ?? '').replace(/[&<>"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[char]));
  }

  function detailFocusableElements() {
    if (!detailModal || detailModal.hidden) return [];
    return [...detailModal.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])')]
      .filter(element => {
        if (element.hidden || element.getAttribute('aria-disabled') === 'true') return false;
        const style = window.getComputedStyle(element);
        return style.display !== 'none' && style.visibility !== 'hidden';
      });
  }

  function cardStatusLabel(card) {
    return card.querySelector('[data-role="status-label"]')?.textContent || (card.dataset.disabled === 'true' ? 'Planned' : 'Checking');
  }

  function cardUpdatedLabel(card) {
    return formatEpoch(card.dataset.modified || card.dataset.created);
  }

  function cardPreviewBackground(card) {
    if (card.dataset.cover?.startsWith('blob:')) return 'url("'+card.dataset.cover+'")';
    const [photo] = parseDetailList(card.dataset.detailPhotos);
    if (photo) return 'url(' + JSON.stringify(photo) + ')';
    const mark = card.querySelector('.app-mark');
    if (mark) {
      const style = window.getComputedStyle(mark);
      const photo = style.getPropertyValue('--card-photo');
      if (photo && photo.trim() && photo.trim() !== 'none') return photo.trim();
    }
    return 'none';
  }

  function initialsForName(name) {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return 'PS';
    return parts.slice(0, 2).map(part => part[0]).join('').toUpperCase();
  }

  function detailPhotosForCard(card) {
    if (card.dataset.cover?.startsWith('blob:')) return [card.dataset.cover,...parseDetailList(card.dataset.detailPhotos).slice(0,3)];
    let photos = parseDetailList(card.dataset.detailPhotos);
    if (!photos.length) {
      const fallback = cardPreviewBackground(card);
      const match = fallback.match(/^url\(["']?(.*?)["']?\)$/);
      if (match && match[1]) photos = [match[1]];
    }
    return photos;
  }

  function renderDetailLogo(card, name, previewBackground) {
    const iconUrl = card.dataset.detailIconUrl || '';
    detailLogo.style.setProperty('--detail-logo-image', previewBackground || 'none');
    if (iconUrl) {
      detailLogo.innerHTML = `<img src="${escapeInlineHtml(iconUrl)}" alt="" decoding="async">`;
    } else {
      detailLogo.innerHTML = `<span>${escapeInlineHtml(initialsForName(name))}</span>`;
    }
  }

  function closeDetailPhotoViewer() {
    detailPhotoViewer.hidden = true;
    detailPhotoViewerImage.removeAttribute('src');
    detailPhotoViewerLabel.textContent = 'Preview';
  }

  function openDetailPhotoViewer(photos, index, name) {
    const src = photos[index];
    if (!src) return;
    detailPhotoViewerImage.src = src;
    detailPhotoViewerImage.alt = `${name} preview ${index + 1}`;
    detailPhotoViewerLabel.textContent = `Preview ${index + 1} of ${photos.length}`;
    detailPhotoViewer.hidden = false;
    detailPhotoViewerClose.focus();
  }

  function renderDetailPhotos(card, name, sourcePhotos) {
    let photos = [...sourcePhotos];
    if (!photos.length) {
      detailPhotos.innerHTML = `<div class="detail-photo detail-photo--placeholder"><strong>${escapeInlineHtml(name)}</strong><span>Preview pending</span></div>`;
      closeDetailPhotoViewer();
      return;
    }
    const visiblePhotos = photos.slice(0, 4);
    detailPhotos.innerHTML = visiblePhotos.map((photo, index) => `
      <button class="detail-photo detail-photo--${index + 1}" type="button" data-detail-photo-index="${index}" aria-label="View ${escapeInlineHtml(name)} preview ${index + 1}">
        <img src="${escapeInlineHtml(photo)}" alt="" loading="lazy" decoding="async">
      </button>
    `).join('');
    detailPhotos.querySelectorAll('[data-detail-photo-index]').forEach(button => {
      button.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        openDetailPhotoViewer(visiblePhotos, Number(button.dataset.detailPhotoIndex || 0), name);
      });
    });
  }

  function renderDetailChips(card) {
    const tags = parseDetailList(card.dataset.detailTags);
    const tech = parseDetailList(card.dataset.detailTech);
    const chips = [
      ...tags.map(item => [item, 'Tag']),
      ...tech.map(item => [item, 'Tech']),
    ].slice(0, 10);
    detailChipCloud.innerHTML = chips.map(([label, kind]) => `<span title="${escapeInlineHtml(kind)}">${escapeInlineHtml(label)}</span>`).join('');
    detailChipCloud.hidden = chips.length === 0;
  }

  function refreshDetailModal(card) {
    if (!card) return;
    const slug = card.dataset.slug;
    const name = displayNameForCard(card);
    const launchUrl = card.dataset.detailLaunchUrl || '';
    const logsUrl = card.dataset.detailLogsUrl || '';
    const folderUrl = card.dataset.detailFolderUrl || '';
    const stopApi = card.dataset.detailStopApi || '';
    const docUrl = card.dataset.detailDocUrl || '';
    const pdfUrl = card.dataset.detailPdfUrl || '';
    const disabled = card.dataset.detailDisabled === 'true';
    const isStatic = card.dataset.detailStatic === 'true';
    const versionOptions = versionOptionsForCard(card);
    const selectedVersion = selectedVersionForCard(card);

    detailTitleText.textContent = name;
    detailKind.textContent = card.dataset.detailKind || 'Tool';
    detailStatus.textContent = cardStatusLabel(card);
    detailNote.textContent = card.dataset.detailNote || '';
    detailDescription.textContent = card.dataset.detailDescription || card.dataset.detailHeadline || '';
    const statusDiagnostic = card.dataset.statusDiagnostic || '';
    const statusSuggestions = parseDetailList(card.dataset.statusSuggestions);
    if (detailDiagnostic) {
      if (statusDiagnostic) {
        const items = statusSuggestions.length
          ? `<ul>${statusSuggestions.map(item => `<li>${escapeInlineHtml(item)}</li>`).join('')}</ul>`
          : '';
        detailDiagnostic.innerHTML = `<strong>Launch issue</strong><span>${escapeInlineHtml(statusDiagnostic)}</span>${items}`;
        detailDiagnostic.hidden = false;
      } else {
        detailDiagnostic.hidden = true;
        detailDiagnostic.innerHTML = '';
      }
    }
    detailGroup.textContent = card.dataset.detailGroup || card.dataset.groupLabel || '-';
    detailEndpoint.textContent = selectedVersion?.endpoint || card.dataset.detailEndpoint || '-';
    detailCompletion.textContent = `${completionForCard(card)} of 5`;
    detailUpdated.textContent = cardUpdatedLabel(card);
    detailRole.textContent = card.dataset.detailRole || '-';
    detailRename.value = name;
    const previewBackground = cardPreviewBackground(card);
    const photos = detailPhotosForCard(card);
    const nextMediaKey = JSON.stringify({
      slug,
      name,
      icon: card.dataset.detailIconUrl || '',
      previewBackground,
      photos,
    });
    if (nextMediaKey !== detailMediaKey) {
      detailVisual.style.setProperty('--detail-image', previewBackground);
      renderDetailLogo(card, name, previewBackground);
      renderDetailPhotos(card, name, photos);
      closeDetailPhotoViewer();
      detailMediaKey = nextMediaKey;
    }
    renderDetailChips(card);

    detailDeployment.hidden = !editable(card);
    detailDeployment.textContent = editLabel(card);
    detailLaunch.href = launchUrlForCard(card);
    detailLaunch.textContent = disabled ? 'Launch unavailable'
      : versionOptions.length > 1 ? 'Choose version…'
      : selectedVersion ? 'Open '+selectedVersion.label : isStatic ? 'Open website' : 'Launch local';
    detailLaunch.setAttribute('aria-disabled', String(disabled || !launchUrl));
    detailLaunch.removeAttribute('target');
    detailLaunch.removeAttribute('rel');
    detailStar.textContent = state.pins.has(slug) ? '★ Starred' : '☆ Star';
    detailActivity.textContent = activityForCard(card) === 'active' ? '↧ Move to inactive' : '↥ Move to active';
    setDetailControlVisible(detailLogs, Boolean(logsUrl));
    setDetailControlVisible(detailPreview, grid.dataset.layoutMode === 'classic' &&
      card.dataset.curated !== 'no' && !card.dataset.cover?.startsWith('blob:'));
    detailLogs.href = logsUrl || '#';
    setDetailControlVisible(detailFolder, Boolean(folderUrl));
    detailFolder.href = folderUrl || '#';
    setDetailControlVisible(document.getElementById("detailRestart"), Boolean(stopApi));
    setDetailControlVisible(detailStop, Boolean(stopApi));
    detailStop.dataset.stopApi = stopApi;
    setDetailControlVisible(detailDocs, Boolean(docUrl));
    detailDocs.dataset.docUrl = docUrl;
    setDetailControlVisible(detailDocDownload, Boolean(docUrl));
    detailDocDownload.href = docUrl || '#';
    detailDocDownload.download = `${slug}-readme.md`;
    setDetailControlVisible(detailPdf, Boolean(pdfUrl));
    detailPdf.href = pdfUrl || '#';
  }

  function openDetail(card) {
    if (!card) return;
    detailReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    selectedDetailCard = card;
    if (grid.dataset.layoutMode === 'visual') loadPreview(card,true);
    detailMediaKey = '';
    refreshDetailModal(card);
    detailRenameRow.hidden = true;
    docViewer.classList.remove('visible');
    docContent.textContent = '';
    detailModal.hidden = false;
    document.body.classList.add('detail-open');
    window.setTimeout(() => {
      const controls = detailFocusableElements();
      (controls[0] || detailModal).focus();
    }, 0);
  }

  function closeDetail() {
    selectedDetailCard = null;
    detailMediaKey = '';
    detailModal.hidden = true;
    document.body.classList.remove('detail-open');
    docViewer.classList.remove('visible');
    closeDetailPhotoViewer();
    docContent.textContent = '';
    if (detailReturnFocus && typeof detailReturnFocus.focus === 'function') detailReturnFocus.focus();
    detailReturnFocus = null;
  }

  async function loadDetailReadme() {
    const docUrl = detailDocs.dataset.docUrl || '';
    if (!docUrl) return;
    docViewer.classList.add('visible');
    if (/^https?:/i.test(docUrl)) {
      docContent.textContent = 'This documentation is hosted externally. Use the download/open readme action to view it.';
      return;
    }
    docContent.textContent = 'Loading readme...';
    try {
      const response = await fetch(docUrl, { cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      docContent.textContent = await response.text();
    } catch (error) {
      docContent.textContent = `Could not load readme: ${error && error.message ? error.message : error}`;
    }
  }

  return { escapeInlineHtml, detailFocusableElements, closeDetailPhotoViewer, refreshDetailModal, openDetail, closeDetail, loadDetailReadme };
})();
