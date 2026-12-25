function createPortfolioPanelRenderer({
  templates, getSettings, escapeHtml, escapeAttr, metadataHtml, tagsHtml,
  stackHtml, metricsHtml, featuresHtml, descriptionHtml, screenshotFrame,
}) {
  function templateName(templateId) {
    return templates.find(template => template.id === templateId)?.name || templateId || 'Cinematic Hero Wall';
  }

  function projectTemplate(project, index) {
    const settings = getSettings();
    settings.projectTemplates ||= {};
    const selected = settings.projectTemplates[project.slug];
    if (selected && templates.some(template => template.id === selected)) return selected;
    if (settings.template && templates.some(template => template.id === settings.template)) return settings.template;
    return templates[index % Math.max(templates.length, 1)]?.id || 'cinematic';
  }

  function projectTemplateSelector(project, selectedTemplate) {
    return `<label class="panel-look-selector">
      <span>Look</span>
      <select data-project-template="${escapeAttr(project.slug)}" aria-label="Template for ${escapeAttr(project.name)}">
        ${templates.map(template => `<option value="${escapeAttr(template.id)}" ${template.id === selectedTemplate ? 'selected' : ''}>${escapeHtml(template.name)}</option>`).join('')}
      </select>
    </label>`;
  }

  function panelShell(project, index, templateId, bodyHtml, options = {}) {
    const number = String(index + 1).padStart(2, '0');
    const label = options.label || templateName(templateId);
    return `<section class="portfolio-project-panel panel-${escapeAttr(templateId)}" style="--project-accent:${escapeAttr(project.accentColor || '#72efc5')}" data-panel-template="${escapeAttr(templateId)}" data-project="${escapeAttr(project.slug)}">
      <div class="panel-topline">
        <span>${number}</span>
        <span>${escapeHtml(project.category || 'Project')}</span>
        <span>${escapeHtml(label)}</span>
      </div>
      ${projectTemplateSelector(project, templateId)}
      ${bodyHtml}
    </section>`;
  }

  function panelIntroBlock(project, headingTag = 'h2') {
    return `<div class="panel-copy">
      ${metadataHtml(project)}
      <${headingTag} class="project-title">${escapeHtml(project.name)}</${headingTag}>
      <p class="project-headline">${escapeHtml(project.headline)}</p>
      <p class="project-summary">${escapeHtml(project.summary)}</p>
      ${descriptionHtml(project)}
      ${featuresHtml(project, 4)}
      ${tagsHtml(project)}
    </div>`;
  }

  function renderPanelCinematic(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--hero">
        ${panelIntroBlock(project)}
        <div class="panel-screen-stack">
          ${screenshotFrame(project, 'desktop', { frameStyle: 'raw' })}
          ${screenshotFrame(project, 'mobile', { frameStyle: 'phone' })}
        </div>
      </div>
      ${metricsHtml(project, 3)}
    `);
  }

  function renderPanelEditorial(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--editorial">
        <div>
          <p class="portfolio-hero-kicker">${escapeHtml(project.role || getSettings().studioName)}</p>
          <h2 class="project-title">${escapeHtml(project.headline)}</h2>
          ${project.outcome ? `<p class="panel-quote">${escapeHtml(project.outcome)}</p>` : ''}
          ${descriptionHtml(project)}
        </div>
        <div>
          ${screenshotFrame(project, 'desktop', { frameStyle: 'raw' })}
          ${featuresHtml(project, 5)}
        </div>
      </div>
    `);
  }

  function renderPanelDevice(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--device">
        <div class="panel-device-copy">${panelIntroBlock(project)}${metricsHtml(project, 2)}</div>
        <div class="panel-device-wall">
          ${screenshotFrame(project, 'desktop', { frameStyle: 'browser' })}
          ${screenshotFrame(project, 'tablet', { frameStyle: 'device' })}
          ${screenshotFrame(project, 'mobile', { frameStyle: 'phone' })}
        </div>
      </div>
    `);
  }

  function renderPanelGlass(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--glass">
        ${screenshotFrame(project, 'desktop', { frameStyle: 'glass' })}
        <div class="panel-glass-note">${panelIntroBlock(project)}${stackHtml(project)}${metricsHtml(project, 2)}</div>
      </div>
    `);
  }

  function renderPanelBrutalist(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--index">
        <div class="panel-index-number">${String(index + 1).padStart(2, '0')}</div>
        <div>
          <h2 class="project-title">${escapeHtml(project.name)}</h2>
          <p class="project-headline">${escapeHtml(project.summary)}</p>
        </div>
        <div>${metadataHtml(project)}${featuresHtml(project, 4)}${stackHtml(project)}</div>
        <div>${metricsHtml(project, 2)}</div>
      </div>
    `);
  }

  function renderPanelInvestor(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--deck">
        <div>
          <h2 class="project-title">${escapeHtml(project.name)}</h2>
          <p class="project-headline">${escapeHtml(project.headline)}</p>
          <div class="panel-deck-columns">
            <div><span class="portfolio-meta-label">Product surface</span><p>${escapeHtml(project.summary)}</p></div>
            <div><span class="portfolio-meta-label">Operating value</span><p>${escapeHtml(project.description)}</p></div>
          </div>
          ${metricsHtml(project, 3)}
        </div>
        ${screenshotFrame(project, 'desktop', { frameStyle: 'monitor' })}
      </div>
    `);
  }

  function renderPanelMobile(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--mobile">
        <div class="panel-phone-focus">${screenshotFrame(project, 'mobile', { frameStyle: 'phone' })}</div>
        <div>${panelIntroBlock(project)}${metricsHtml(project, 2)}${stackHtml(project)}</div>
      </div>
    `);
  }

  function renderPanelCommand(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--command">
        ${screenshotFrame(project, 'desktop', { frameStyle: 'monitor' })}
        <aside>
          ${panelIntroBlock(project)}
          ${metricsHtml(project, 3)}
          ${stackHtml(project)}
        </aside>
      </div>
    `);
  }

  function renderPanelGallery(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--gallery">
        ${screenshotFrame(project, 'desktop', { frameStyle: 'raw' })}
        <aside class="panel-plaque">
          ${metadataHtml(project)}
          <h2 class="project-title">${escapeHtml(project.name)}</h2>
          <p class="project-headline">${escapeHtml(project.headline)}</p>
          ${descriptionHtml(project)}
          ${tagsHtml(project)}
        </aside>
      </div>
    `);
  }

  function renderPanelAgency(project, index, templateId) {
    return panelShell(project, index, templateId, `
      <div class="panel-layout panel-layout--agency">
        <div>
          <p class="portfolio-hero-kicker">${escapeHtml(getSettings().studioName)}</p>
          ${panelIntroBlock(project)}
          ${featuresHtml(project, 5)}
        </div>
        <div class="panel-agency-media">${screenshotFrame(project, 'desktop', { frameStyle: 'browser' })}</div>
      </div>
    `);
  }

  function renderProjectPanel(project, index) {
    const templateId = projectTemplate(project, index);
    if (templateId === 'editorial') return renderPanelEditorial(project, index, templateId);
    if (templateId === 'device-grid') return renderPanelDevice(project, index, templateId);
    if (templateId === 'glass-system') return renderPanelGlass(project, index, templateId);
    if (templateId === 'brutalist') return renderPanelBrutalist(project, index, templateId);
    if (templateId === 'investor') return renderPanelInvestor(project, index, templateId);
    if (templateId === 'mobile-first') return renderPanelMobile(project, index, templateId);
    if (templateId === 'command-center') return renderPanelCommand(project, index, templateId);
    if (templateId === 'gallery') return renderPanelGallery(project, index, templateId);
    if (templateId === 'agency') return renderPanelAgency(project, index, templateId);
    return renderPanelCinematic(project, index, templateId);
  }

  return renderProjectPanel;
}
