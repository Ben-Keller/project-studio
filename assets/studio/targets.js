const { picker, editable, editLabel, openLaunchUrlForCard, syncCardLaunchLink } = (() => {
  const picker = document.getElementById('launchTarget');
  const choices = document.getElementById('targetChoices');
  const editor = document.getElementById('targetForm');
  const address = document.getElementById('targetUrl');
  const editLink = document.getElementById('targetEdit');
  const removeLink = document.getElementById('targetRemove');
  const targetError = document.getElementById('targetError');
  let targetCard;
  const environment = document.getElementById('targetEnvironment');
  const editLabel = card => versionOptionsForCard(card).some(item=>item.managed)
    ? 'Edit launch links' : 'Add launch links';
  const editable = card => Boolean(card.dataset.detailStopApi) &&
    !versionOptionsForCard(card).some(item=>item.mode==='external' && !item.managed && !item.related);

  function loadAddress() {
    const current = versionOptionsForCard(targetCard).find(item=>item.id===environment.value);
    address.value = current?.endpoint || '';
    removeLink.hidden = !current;
    targetError.textContent = '';
  }
  environment.onchange = loadAddress;

  function showTargets(card, editing=false) {
    targetCard = card;
    card.querySelector('.card-menu[open]')?.removeAttribute('open');
    environment.value = versionOptionsForCard(card).find(item=>item.managed)?.id || 'deployed';
    document.getElementById('targetApp').textContent = displayNameForCard(card);
    document.getElementById('targetTitle').textContent = editing ? editLabel(card) : 'Where to open';
    choices.hidden = editing;
    editor.hidden = !editing;
    editLink.hidden = editing || !editable(card);
    editLink.textContent = editLabel(card);
    loadAddress();
    choices.replaceChildren();
    if (!editing) {
      const selected = selectedVersionForCard(card);
      for (const option of versionOptionsForCard(card)) {
        const button = document.createElement('button');
        button.type = 'button';
        const label = document.createElement('strong');
        label.textContent = option.label;
        const host = document.createElement('span');
        host.textContent = option.endpoint || card.dataset.detailEndpoint;
        if (option.mode !== 'external' && host.textContent.endsWith(':1/')) host.textContent='This Mac';
        button.append(label,host);
        if (option.note && option.note !== option.label) {
          const note = document.createElement('small');
          note.textContent = option.note;
          button.append(note);
        }
        button.classList.toggle('preferred',option.id===selected?.id);
        button.onclick = () => {
          state.versions[card.dataset.slug] = option.id;
          saveSelectedVersions();
          picker.close();
          openLaunchUrlForCard(card,true);
        };
        choices.append(button);
      }
    }
    if (!picker.open) picker.showModal();
    (editing ? address : choices.querySelector('.preferred'))?.focus();
  }

  async function saveDeployment(url) {
    const card = targetCard;
    const studio = document.getElementById('studioMode');
    const buttons = picker.querySelectorAll('button,select,input');
    buttons.forEach(button=>button.disabled=true);
    picker.oncancel = event=>event.preventDefault();
    try {
      const response = await fetch('/api/projects/manage', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({
          action:'deployment',slug:card.dataset.slug,url,environment:environment.value,revision:studio.dataset.revision
        })});
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      studio.dataset.revision = result.revision;
      card.dataset.detailVersions = JSON.stringify(result.versions);
      syncCardLaunchLink(card);
      if (selectedDetailCard===card) refreshDetailModal(card);
      if (!url) {
        delete state.versions[card.dataset.slug];
        saveSelectedVersions();
        picker.close();
        notify('Launch link removed',2200);
      }
    } catch (error) {
      targetError.textContent = error.message;
      return;
    } finally {
      buttons.forEach(button=>button.disabled=false);
      picker.oncancel = null;
    }
    if (url) showTargets(card);
  }
  document.getElementById('targetClose').onclick = () => picker.close();
  editLink.onclick = () => showTargets(targetCard,true);
  detailDeployment.onclick = () => showTargets(selectedDetailCard,true);
  editor.onsubmit = event => { event.preventDefault(); saveDeployment(address.value.trim()); };
  removeLink.onclick = () => saveDeployment('');
  document.querySelectorAll('[data-deployment]').forEach(button=>{
    button.onclick = () => showTargets(button.closest('.tool-card'),true);
  });

  function openLaunchUrlForCard(card, confirmed=false) {
    if (selectedDetailCard) closeDetail();
    card?.querySelector('.card-menu[open]')?.removeAttribute('open');
    if (card?.dataset.discovered === 'true' || card?.dataset.changed === 'true') {
      window.studioFirstRun(card.dataset.slug);
      return true;
    }
    if (!confirmed && versionOptionsForCard(card).length > 1) {
      showTargets(card);
      return true;
    }
    const url = launchUrlForCard(card);
    if (!card || !url || url === '#') return false;
    window.studioLaunch(card.dataset.slug,url);
    return true;
  }

  function syncCardLaunchLink(card) {
    const edit = card.querySelector('[data-deployment]');
    if (edit) {
      edit.hidden = !editable(card);
      edit.textContent = editLabel(card);
    }
    const controls = [...card.querySelectorAll('[data-launch-control]')];
    if (!controls.length) return;
    const isStatic = card.dataset.detailStatic === 'true';
    const version = selectedVersionForCard(card);
    controls.forEach(link => {
      link.href = launchUrlForCard(card);
      link.textContent = versionOptionsForCard(card).length > 1 ? 'Choose version…'
        : version ? 'Open '+version.label : isStatic ? 'Open website' : 'Launch local';
      link.removeAttribute('target');
      link.removeAttribute('rel');
    });
  }

  return { picker, editable, editLabel, openLaunchUrlForCard, syncCardLaunchLink };
})();
