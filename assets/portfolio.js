(() => {
  const dataNode = document.getElementById('portfolioData');
  const portfolioMode = document.getElementById('portfolioMode');
  const studioMode = document.getElementById('studioMode');
  const settingsRoot = document.getElementById('portfolioSettings');
  const previewRoot = document.getElementById('portfolioPreview');
  const templateRail = document.getElementById('portfolioTemplateRail');
  const stageTitle = document.getElementById('portfolioStageTitle');
  const stageMeta = document.getElementById('portfolioStageMeta');
  const resetButton = document.getElementById('portfolioReset');
  if (!dataNode || !portfolioMode || !studioMode || !settingsRoot || !previewRoot || !templateRail) return;

  const payload = JSON.parse(dataNode.textContent || '{}');
  const projects = Array.isArray(payload.projects) ? payload.projects : [];
  // Reuse Directory ownership without another lookup or automatic app launch.
  for(const project of projects.filter(p=>p.groupProfile)){
    for(const id of project.appIds){
      const menu=document.querySelector('.tool-card[data-slug="'+CSS.escape(id)+'"] .card-menu__panel');
      if(!menu || menu.querySelector('[data-workspace]'))continue;
      const link=document.createElement('a');
      link.dataset.workspace=project.projectCode;
      link.href='/directory?view=project&project='+encodeURIComponent(project.projectCode);
      link.textContent='Project workspace';
      menu.prepend(link);
    }
  }
  const templates = Array.isArray(payload.templates) ? payload.templates : [];
  const defaults = payload.defaults || {};
  const storageKey = 'projectStudioPortfolioSettings';
  const modeStorageKey = 'projectStudioMode';
  const editRequested = new URLSearchParams(location.search).get('edit');
  let editorSlug = projects.find(p=>p.slug===editRequested)?.slug || defaults.featuredSlug || projects[0]?.slug || '';

  const paletteMap = {
    'cyan-emerald': ['#9ddcf0', '#72efc5'],
    'saffron-blue': ['#ffd36e', '#78b7ff'],
    'rose-graphite': ['#ff9bb6', '#b8c1d9'],
    'lime-ink': ['#c5ff73', '#78d8ff'],
    'violet-gold': ['#b79cff', '#ffd36e'],
    'mono': ['#f2f2f2', '#9a9a9a'],
  };

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function safeJsonParse(value, fallback) {
    try {
      const parsed = JSON.parse(value || '');
      return parsed && typeof parsed === 'object' ? parsed : fallback;
    } catch (error) {
      return fallback;
    }
  }

  function loadSettings() {
    const saved = safeJsonParse(window.studioPreferences.getItem(storageKey), {});
    return {
      ...clone(defaults),
      ...saved,
      projectTemplates: { ...(defaults.projectTemplates || {}), ...(saved.projectTemplates || {}) },
      projectOverrides: { ...(defaults.projectOverrides || {}), ...(saved.projectOverrides || {}) },
    };
  }

  let settings = loadSettings();

  function saveSettings() {
    window.studioPreferences.setItem(storageKey, JSON.stringify(settings));
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[char]));
  }

  function escapeAttr(value) {
    return escapeHtml(value).replace(/'/g, '&#39;');
  }

  function slugProject(slug) {
    return projects.find(project => project.slug === slug) || projects[0];
  }

  function parseList(value, fallback = []) {
    if (Array.isArray(value)) return value.filter(Boolean);
    return value == null ? fallback : String(value).split(',').map(item=>item.trim()).filter(Boolean);
  }

  function parseMetrics(value, fallback = []) {
    if (Array.isArray(value)) return value;
    const rows = String(value || '').split('\n').map(row => row.trim()).filter(Boolean).map(row => {
      const parts = row.split('|').map(part => part.trim());
      return {value:parts[0],label:parts[1]};
    }).filter(pair=>pair.label && pair.value);
    return value == null ? fallback : rows;
  }

  function metricText(project) {
    return (project.impactMetrics || []).map(metric => `${metric.value} | ${metric.label}`).join('\n');
  }

  function mergedProject(project) {
    const override = settings.projectOverrides?.[project.slug] || {};
    const screenshots = { ...(project.screenshots || {}), ...(override.screenshots || {}) };
    return {
      headline:'', summary:'', description:'', role:'', tags:[], techStack:[], keyFeatures:[], impactMetrics:[],
      ...project,
      ...override,
      screenshots,
      tags: parseList(override.tags, project.tags || []),
      techStack: parseList(override.techStack, project.techStack || []),
      keyFeatures: parseList(override.keyFeatures, project.keyFeatures || []),
      impactMetrics: parseMetrics(override.impactMetrics, project.impactMetrics || []),
    };
  }

  function visibleProjects() {
    const hidden = new Set(settings.hiddenProjects || []);
    const merged = projects.map(mergedProject).filter(project =>
      !hidden.has(project.slug) && (!project.groupProfile || project.includeProfile));
    const sorted = [...merged];
    const order = settings.ordering || 'priority';
    sorted.sort((a, b) => {
      if (order === 'name') return a.name.localeCompare(b.name);
      if (order === 'category') return `${a.category}-${a.name}`.localeCompare(`${b.category}-${b.name}`);
      if (order === 'year') return String(b.year || '').localeCompare(String(a.year || '')) || a.name.localeCompare(b.name);
      if (order === 'featured') {
        const aFeatured = a.slug === settings.featuredSlug ? 0 : 1;
        const bFeatured = b.slug === settings.featuredSlug ? 0 : 1;
        return aFeatured - bFeatured || Number(a.displayPriority || 999) - Number(b.displayPriority || 999);
      }
      return Number(a.displayPriority || 999) - Number(b.displayPriority || 999) || a.name.localeCompare(b.name);
    });
    return sorted;
  }

  function optionHtml(items, selected) {
    return items.map(item => `<option value="${escapeAttr(item.value)}" ${item.value === selected ? 'selected' : ''}>${escapeHtml(item.label)}</option>`).join('');
  }

  function boolControl(key, label) {
    return `<label class="portfolio-toggle"><span>${escapeHtml(label)}</span><input type="checkbox" data-setting="${escapeAttr(key)}" ${settings[key] ? 'checked' : ''}></label>`;
  }

  function textControl(key, label, multiline = false) {
    const value = settings[key] ?? '';
    return `<div class="portfolio-control"><label for="portfolio-${escapeAttr(key)}">${escapeHtml(label)}</label>${multiline ? `<textarea id="portfolio-${escapeAttr(key)}" data-setting="${escapeAttr(key)}">${escapeHtml(value)}</textarea>` : `<input id="portfolio-${escapeAttr(key)}" type="text" data-setting="${escapeAttr(key)}" value="${escapeAttr(value)}">`}</div>`;
  }

  function choiceButtons(key, choices) {
    return `<div class="portfolio-switch-grid">${choices.map(choice => `<button type="button" class="portfolio-choice ${settings[key] === choice.value ? 'is-selected' : ''}" data-setting-choice="${escapeAttr(key)}" data-value="${escapeAttr(choice.value)}">${escapeHtml(choice.label)}</button>`).join('')}</div>`;
  }

  function selectedEditorProject() {
    return mergedProject(slugProject(editorSlug));
  }

  function renderSettings() {
    if (!projects.length) {
      settingsRoot.innerHTML = "<p>Add a project in Studio to customize its portfolio presentation.</p>";
      return;
    }
    const project = selectedEditorProject();
    const override = settings.projectOverrides?.[project.slug] || {};
    const hidden = new Set(settings.hiddenProjects || []);
    const privateOnly = hidden.has(project.slug) || (project.groupProfile && !project.includeProfile);
    settingsRoot.innerHTML = `
      <fieldset class="portfolio-fieldset">
        <legend>Page</legend>
        ${textControl('title', 'Portfolio title')}
        ${textControl('subtitle', 'Deck line')}
        ${textControl('studioName', 'Studio name')}
        ${textControl('intro', 'Intro paragraph', true)}
        ${textControl('footerText', 'Footer / contact text')}
        <div class="portfolio-control"><label for="portfolio-featuredSlug">Featured project</label><select id="portfolio-featuredSlug" data-setting="featuredSlug">${optionHtml(projects.map(item => ({ value: item.slug, label: item.name })), settings.featuredSlug)}</select></div>
        <div class="portfolio-control"><label for="portfolio-ordering">Project ordering</label><select id="portfolio-ordering" data-setting="ordering">${optionHtml([{value:'priority',label:'Curated priority'},{value:'featured',label:'Featured first'},{value:'name',label:'A to Z'},{value:'category',label:'Category'},{value:'year',label:'Newest year'}], settings.ordering)}</select></div>
        <div class="portfolio-control"><label>Density</label>${choiceButtons('density', [{value:'compact',label:'Compact'},{value:'standard',label:'Standard'},{value:'spacious',label:'Spacious'}])}</div>
      </fieldset>
      <fieldset class="portfolio-fieldset">
        <legend>Visibility</legend>
        ${boolControl('showMetadata', 'Show metadata')}
        ${boolControl('showMetrics', 'Show metrics')}
        ${boolControl('showTechStack', 'Show tech stack')}
        ${boolControl('showDescriptions', 'Show long descriptions')}
        ${boolControl('showTags', 'Show tags')}
      </fieldset>
      <fieldset class="portfolio-fieldset">
        <legend>Visual system</legend>
        <div class="portfolio-control"><label>Theme</label>${choiceButtons('themeMode', [{value:'dark',label:'Dark'},{value:'light',label:'Light'},{value:'system',label:'System'}])}</div>
        <div class="portfolio-control"><label>Accent palette</label>${choiceButtons('accentPalette', [{value:'cyan-emerald',label:'Cyan'},{value:'saffron-blue',label:'Saffron'},{value:'rose-graphite',label:'Rose'},{value:'lime-ink',label:'Lime'},{value:'violet-gold',label:'Violet'},{value:'mono',label:'Mono'}])}</div>
        <div class="portfolio-control"><label for="portfolio-backgroundStyle">Background</label><select id="portfolio-backgroundStyle" data-setting="backgroundStyle">${optionHtml([{value:'cinematic-dark',label:'Cinematic dark'},{value:'gradient',label:'Gradient'},{value:'radial-glow',label:'Radial glow'},{value:'editorial-paper',label:'Editorial paper'},{value:'grid',label:'Grid'},{value:'solid',label:'Solid'}], settings.backgroundStyle)}</select></div>
        <div class="portfolio-control"><label>Typography scale</label>${choiceButtons('typographyScale', [{value:'compact',label:'Small'},{value:'standard',label:'Standard'},{value:'large',label:'Large'}])}</div>
        <div class="portfolio-control"><label>Corner radius</label>${choiceButtons('radiusScale', [{value:'sharp',label:'Sharp'},{value:'soft',label:'Soft'},{value:'round',label:'Round'}])}</div>
        <div class="portfolio-control"><label>Screenshot frame</label>${choiceButtons('screenshotFrameStyle', [{value:'browser',label:'Browser'},{value:'device',label:'Device'},{value:'glass',label:'Glass'},{value:'raw',label:'Raw'},{value:'monitor',label:'Monitor'},{value:'phone',label:'Phone'}])}</div>
        <div class="portfolio-control"><label>Animation</label>${choiceButtons('animationLevel', [{value:'none',label:'None'},{value:'subtle',label:'Subtle'},{value:'cinematic',label:'Cinematic'}])}</div>
        <div class="portfolio-control"><label>Image shadow</label>${choiceButtons('imageShadowIntensity', [{value:'none',label:'None'},{value:'soft',label:'Soft'},{value:'strong',label:'Strong'},{value:'cinematic',label:'Cinematic'}])}</div>
        <div class="portfolio-control"><label>Page width</label>${choiceButtons('pageWidth', [{value:'compact',label:'Compact'},{value:'editorial',label:'Editorial'},{value:'wide',label:'Wide'},{value:'full',label:'Full'}])}</div>
      </fieldset>
      <fieldset class="portfolio-fieldset project-editor">
        <legend>Project editor</legend>
        <div class="portfolio-control"><label for="portfolioProjectSelect">Project</label><select id="portfolioProjectSelect" data-project-select>${optionHtml(projects.map(item => ({ value: item.slug, label: item.groupProfile ? item.name+' · '+item.projectCode : item.name })), project.slug)}</select></div>
        <div class="project-editor__actions">
          <button type="button" data-project-toggle="visible">${privateOnly ? 'Show project' : 'Hide project'}</button>
          <button type="button" data-project-toggle="featured">Make featured</button>
        </div>
        <div class="portfolio-control"><label>Display title</label><input type="text" data-project-field="name" value="${escapeAttr(override.name ?? project.name)}"></div>
        <div class="portfolio-control"><label>Cinematic headline</label><input type="text" data-project-field="headline" value="${escapeAttr(override.headline ?? project.headline)}"></div>
        <div class="portfolio-control"><label>One-sentence summary</label><textarea data-project-field="summary">${escapeHtml(override.summary ?? project.summary)}</textarea></div>
        <div class="portfolio-control"><label>Long description</label><textarea data-project-field="description">${escapeHtml(override.description ?? project.description)}</textarea></div>
        <div class="portfolio-control"><label>Role</label><input type="text" data-project-field="role" value="${escapeAttr(override.role ?? project.role)}"></div>
        <div class="portfolio-control"><label>Year or period</label><input type="text" data-project-field="year" placeholder="YYYY or YYYY–present" value="${escapeAttr(project.year)}"></div>
        <div class="portfolio-control"><button type="button" id="profileDates">Check local commit years</button><small role="status" id="profileYears"></small></div>
        <div class="portfolio-control"><label>Client or organization</label><input type="text" data-project-field="client" value="${escapeAttr(project.client)}"></div>
        <div class="portfolio-control"><label>Outcome</label><textarea data-project-field="outcome">${escapeHtml(project.outcome)}</textarea></div>
        <div class="portfolio-control"><label>Evidence for outcome · private</label><input type="text" data-project-field="evidence" value="${escapeAttr(project.evidence)}"></div>
        <div class="portfolio-control"><label>Public link · optional</label><input type="url" data-project-field="publicUrl" placeholder="https://" value="${escapeAttr(project.publicUrl)}"></div>
        <div class="portfolio-control"><label>Category</label><input type="text" data-project-field="category" value="${escapeAttr(override.category ?? project.category)}"></div>
        <div class="portfolio-control"><label>Status</label><input type="text" data-project-field="status" value="${escapeAttr(override.status ?? project.status)}"></div>
        <div class="portfolio-control"><label>Tags (comma-separated)</label><input type="text" data-project-field="tags" value="${escapeAttr(project.tags.join(', '))}"></div>
        <div class="portfolio-control"><label>Tech stack (comma-separated)</label><input type="text" data-project-field="techStack" value="${escapeAttr(project.techStack.join(', '))}"></div>
        <div class="portfolio-control"><label>Features (comma-separated)</label><textarea data-project-field="keyFeatures">${escapeHtml(project.keyFeatures.join(', '))}</textarea></div>
        <div class="portfolio-control"><label>Metrics (one per line: value | label)</label><textarea data-project-field="impactMetrics">${escapeHtml(override.impactMetrics || metricText(project))}</textarea></div>
        <div class="portfolio-control"><label>Desktop screenshot path</label><input type="text" data-project-screenshot="desktop" value="${escapeAttr((override.screenshots || {}).desktop ?? project.screenshots?.desktop ?? '')}" placeholder="/project-studio-assets/portfolio-screenshots/${escapeAttr(project.slug)}/desktop.png"></div>
        <div class="portfolio-control"><label>Mobile screenshot path</label><input type="text" data-project-screenshot="mobile" value="${escapeAttr((override.screenshots || {}).mobile ?? project.screenshots?.mobile ?? '')}" placeholder="/project-studio-assets/portfolio-screenshots/${escapeAttr(project.slug)}/mobile.png"></div>
        <div class="portfolio-control"><label>Tablet screenshot path</label><input type="text" data-project-screenshot="tablet" value="${escapeAttr((override.screenshots || {}).tablet ?? project.screenshots?.tablet ?? '')}" placeholder="/project-studio-assets/portfolio-screenshots/${escapeAttr(project.slug)}/tablet.png"></div>
      </fieldset>
    `;
  }

  function renderTemplateRail() {
    templateRail.hidden = true;
    templateRail.innerHTML = '';
  }

  function metadataHtml(project) {
    if (!settings.showMetadata) return '';
    return `<div class="portfolio-tags">
      ${[...new Set([project.category,project.status,project.year,project.client].filter(Boolean))].map(v=>`<span class="portfolio-tag">${escapeHtml(v)}</span>`).join('')}
    </div>`;
  }

  function tagsHtml(project) {
    if (!settings.showTags || !project.tags?.length) return '';
    return `<div class="portfolio-tags">${project.tags.map(tag => `<span class="portfolio-tag">${escapeHtml(tag)}</span>`).join('')}</div>`;
  }

  function stackHtml(project) {
    if (!settings.showTechStack || !project.techStack?.length) return '';
    return `<div class="portfolio-stack">${project.techStack.map(item => `<span>${escapeHtml(item)}</span>`).join('')}</div>`;
  }

  function metricsHtml(project, limit = 3) {
    if (!settings.showMetrics || !project.impactMetrics?.length) return '';
    return `<div class="portfolio-metrics">${project.impactMetrics.slice(0, limit).map(metric => `<div class="portfolio-metric"><strong>${escapeHtml(metric.value)}</strong><span>${escapeHtml(metric.label)}</span></div>`).join('')}</div>`;
  }

  function featuresHtml(project, limit = 4) {
    if (!project.keyFeatures?.length) return '';
    return `<div class="portfolio-features">${project.keyFeatures.slice(0, limit).map(item => `<span class="portfolio-feature">${escapeHtml(item)}</span>`).join('')}</div>`;
  }

  function descriptionHtml(project) {
    if (!settings.showDescriptions) return '';
    return `<p class="project-description">${escapeHtml(project.description)}</p>`;
  }

  function screenshotPath(project, kind) {
    const src = project.screenshots?.[kind] || '';
    if (src) return src;
    if (kind === 'desktop' && project.previewImages?.[0]) return project.previewImages[0];
    return '';
  }

  const covers=new Map();
  const artwork=new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries){
      if(!isIntersecting)continue;
      artwork.unobserve(target);
      const slug=target.dataset.cover;
      if(!covers.has(slug)){
        covers.set(slug,fetch('/api/visuals/'+encodeURIComponent(slug)+'/cover.jpg').then(async res=>{
          if(!res.ok)throw Error();
          return URL.createObjectURL(await res.blob());
        }).catch(()=>{covers.delete(slug);return ''}));
      }
      covers.get(slug).then(url=>{
        if(!url || !target.isConnected)return;
        target.src=url;
        target.hidden=false;
        target.nextElementSibling.hidden=true;
      });
    }
  },{rootMargin:'240px'});
  function screenshotFrame(project, kind = 'desktop', options = {}) {
    const frameStyle = options.frameStyle || (kind === 'mobile' ? 'phone' : settings.screenshotFrameStyle || 'browser');
    const src = screenshotPath(project, kind);
    const chrome = frameStyle === 'raw' || frameStyle === 'phone' ? '' : '<div class="frame-chrome"><span></span><span></span><span></span></div>';
    const hidden = src ? 'hidden' : '';
    const cover=!src && project.curated && kind==='desktop';
    const img = cover ? `<img hidden data-screenshot-image data-cover="${escapeAttr(project.coverId || project.slug)}" alt="${escapeAttr(project.name)} project artwork">` : src ? `<img data-screenshot-image src="${escapeAttr(src)}" alt="${escapeAttr(project.name)} ${escapeAttr(kind)} screenshot" loading="lazy" decoding="async">` : '';
    return `<figure class="screenshot-frame screenshot-frame--${escapeAttr(frameStyle)} screenshot-frame--${escapeAttr(kind)}" style="--project-accent:${escapeAttr(project.accentColor || '#72efc5')}" data-shadow="${escapeAttr(settings.imageShadowIntensity || 'strong')}">
      ${chrome}
      <div class="frame-image-wrap">
        ${img}
        <div class="screenshot-placeholder" ${hidden}><div><strong>${escapeHtml(project.name)}</strong><span>${escapeHtml(project.category)} preview pending</span></div></div>
      </div>
    </figure>`;
  }

  const renderProjectPanel = createPortfolioPanelRenderer({
    templates, getSettings: () => settings, escapeHtml, escapeAttr, metadataHtml, tagsHtml,
    stackHtml, metricsHtml, featuresHtml, descriptionHtml, screenshotFrame,
  });

  function renderPortfolioDeck(list) {
    return `<article class="portfolio-page portfolio-page--cinematic-spa" ${pageAttrs('cinematic-dark')}>
      <header class="portfolio-cover">
        <p class="portfolio-hero-kicker">${escapeHtml(settings.studioName)}</p>
        <h1 class="portfolio-title">${escapeHtml(settings.title)}</h1>
        <p class="portfolio-subtitle">${escapeHtml(settings.subtitle)}</p>
        <p class="portfolio-description">${escapeHtml(settings.intro)}</p>
      </header>
      <div class="portfolio-panel-sequence">
        ${list.map((project, index) => renderProjectPanel(project, index)).join('')}
      </div>
      <footer class="portfolio-closing">
        <strong>${escapeHtml(settings.studioName)}</strong>
        <span>${escapeHtml(settings.footerText)}</span>
      </footer>
    </article>`;
  }

  function pageAttrs(forcedBg) {
    const palette = paletteMap[settings.accentPalette] || paletteMap['cyan-emerald'];
    const radius = settings.radiusScale === 'sharp' ? '10px' : settings.radiusScale === 'round' ? '42px' : '28px';
    const bg = forcedBg || settings.backgroundStyle || 'cinematic-dark';
    const theme = settings.themeMode === 'system' ? (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') : settings.themeMode;
    return `style="--portfolio-accent:${escapeAttr(palette[1])};--portfolio-accent-2:${escapeAttr(palette[0])};--portfolio-radius:${escapeAttr(radius)}" data-theme="${escapeAttr(theme)}" data-bg="${escapeAttr(bg)}" data-density="${escapeAttr(settings.density)}" data-width="${escapeAttr(settings.pageWidth)}" data-type="${escapeAttr(settings.typographyScale)}" data-motion="${escapeAttr(settings.animationLevel)}"`;
  }

  function renderPortfolio() {
    const list = visibleProjects();
    stageTitle.textContent = settings.title || 'Project Studio Portfolio';
    stageMeta.textContent=list.length+' panels';
    let html = '';
    if (!list.length) {
      html = `<article class="portfolio-page" ${pageAttrs()}><div class="portfolio-inner"><p class="portfolio-hero-kicker">Portfolio</p><h1 class="portfolio-title">No visible projects</h1><p class="portfolio-subtitle">Add a project in Studio, or use the project editor to show a hidden project.</p></div></article>`;
    } else {
      html = renderPortfolioDeck(list);
    }
    artwork.disconnect();
    previewRoot.innerHTML = html;
    previewRoot.querySelectorAll('[data-cover]').forEach(image=>artwork.observe(image));
  }

  function renderAll() {
    renderTemplateRail();
    renderSettings();
    renderPortfolio();
  }

  let gallery;
  function loadGallery() {
    return gallery ??= Promise.all([
      window.studioGallery(),
      projects.some(p=>p.groupProfile)
        ? fetch('/api/gallery/project-covers').then(r=>r.ok ? r.json() : {}).catch(()=>({}))
        : {}
    ]).then(([details, covers]) => {
      for (const project of projects) {
        if (project.groupProfile) {
          const coverId = covers[project.slug];
          if (coverId) Object.assign(project,{coverId, curated:true});
        } else if (Object.hasOwn(details,project.slug)) {
          Object.assign(project,details[project.slug]);
        }
      }
    });
  }

  function setMode(mode) {
    const next = mode === 'portfolio' ? 'portfolio' : 'studio';
    window.studioPreferences.setItem(modeStorageKey, next);
    document.querySelectorAll('[data-app-mode]').forEach(button => {
      const active = button.dataset.appMode === next;
      if (active) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
    studioMode.hidden = next !== 'studio';
    portfolioMode.hidden = next !== 'portfolio';
    requestAnimationFrame(() => {
      studioMode.classList.toggle('mode-view--active', next === 'studio');
      portfolioMode.classList.toggle('mode-view--active', next === 'portfolio');
    });
    if (next === 'portfolio') loadGallery().then(() => {
      if (portfolioMode.hidden) return;
      renderAll();
      if (editRequested && editRequested===editorSlug) {
        settingsRoot.closest('details').open=true;
        settingsRoot.querySelector('[data-project-field="description"]')?.focus();
      }
    });
  }

  function ensureOverride(slug) {
    settings.projectOverrides ||= {};
    settings.projectOverrides[slug] ||= {};
    return settings.projectOverrides[slug];
  }

  settingsRoot.addEventListener('input', event => {
    const target = event.target;
    if (!(target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement)) return;
    if (target.dataset.setting) {
      settings[target.dataset.setting] = target.type === 'checkbox' ? target.checked : target.value;
      saveSettings();
      renderPortfolio();
      return;
    }
    if (target.dataset.projectField) {
      const override = ensureOverride(editorSlug);
      override[target.dataset.projectField] = target.value;
      saveSettings();
      renderPortfolio();
      return;
    }
    if (target.dataset.projectScreenshot) {
      const override = ensureOverride(editorSlug);
      override.screenshots ||= {};
      override.screenshots[target.dataset.projectScreenshot] = target.value.trim();
      saveSettings();
      renderPortfolio();
    }
  });

  settingsRoot.addEventListener('change', event => {
    const target = event.target;
    if (target instanceof HTMLSelectElement && target.hasAttribute('data-project-select')) {
      editorSlug = target.value;
      renderSettings();
      return;
    }
    if (target instanceof HTMLSelectElement && target.dataset.setting) {
      settings[target.dataset.setting] = target.value;
      saveSettings();
      renderSettings();
      renderTemplateRail();
      renderPortfolio();
    }
  });

  settingsRoot.addEventListener('click', event => {
    if(event.target.id==='profileDates'){
      const target=document.getElementById('profileYears');
      const button=event.target;
      button.disabled=true;
      target.textContent='Reading local history…';
      fetch('/api/directory',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action:'profiles',op:'years',slug:editorSlug})})
        .then(res=>res.json()).then(({years})=>{
          target.textContent=years.length?'Recent commits · '+years.join(', ')+'. Verify your actual work dates.':'No local commit dates found.';
        }).catch(()=>target.textContent='Could not read local history.').finally(()=>button.disabled=false);
      return;
    }
    const choice = event.target.closest('[data-setting-choice]');
    if (choice) {
      settings[choice.dataset.settingChoice] = choice.dataset.value;
      saveSettings();
      renderSettings();
      renderPortfolio();
      return;
    }
    const toggle = event.target.closest('[data-project-toggle]');
    if (!toggle) return;
    if (toggle.dataset.projectToggle === 'featured') {
      settings.featuredSlug = editorSlug;
    } else {
      const hidden = new Set(settings.hiddenProjects || []);
      if (slugProject(editorSlug).groupProfile) {
        const entry=ensureOverride(editorSlug);
        entry.includeProfile=hidden.has(editorSlug) || !entry.includeProfile;
        hidden.delete(editorSlug);
      } else if (hidden.has(editorSlug)) hidden.delete(editorSlug); else hidden.add(editorSlug);
      settings.hiddenProjects = [...hidden];
    }
    saveSettings();
    renderSettings();
    renderPortfolio();
  });

  templateRail.addEventListener('click', event => {
    const button = event.target.closest('[data-template]');
    if (!button) return;
    settings.template = button.dataset.template;
    saveSettings();
    renderTemplateRail();
    renderSettings();
    renderPortfolio();
  });

  previewRoot.addEventListener('change', event => {
    const target = event.target;
    if (!(target instanceof HTMLSelectElement) || !target.dataset.projectTemplate) return;
    settings.projectTemplates ||= {};
    settings.projectTemplates[target.dataset.projectTemplate] = target.value;
    saveSettings();
    renderPortfolio();
  });

  document.addEventListener('click', event => {
    const modeButton = event.target.closest('[data-app-mode]');
    if (!modeButton || event.defaultPrevented || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (location.href !== modeButton.href) history.pushState(null, '', modeButton.href);
    setMode(modeButton.dataset.appMode);
  });

  // A direct link always wins over the last mode saved in this workspace.
  const initialMode = window.studioPreferences.getItem(modeStorageKey) === 'portfolio' ? 'portfolio' : 'studio';
  function showRoute() {
    const mode = new URLSearchParams(location.search).get('mode');
    setMode(mode === 'portfolio' || mode === 'studio' ? mode : initialMode);
  }
  window.addEventListener('popstate', showRoute);

  resetButton?.addEventListener('click', () => {
    settings = clone(defaults);
    editorSlug = settings.featuredSlug || projects[0]?.slug || '';
    saveSettings();
    renderAll();
  });

  previewRoot.addEventListener('error', event => {
    const image = event.target;
    if (!(image instanceof HTMLImageElement) || !image.matches('[data-screenshot-image]')) return;
    image.hidden = true;
    const placeholder = image.parentElement?.querySelector('.screenshot-placeholder');
    if (placeholder) placeholder.hidden = false;
  }, true);

  showRoute();
})();
