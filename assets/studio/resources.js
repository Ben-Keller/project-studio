function installResourceMonitor(refresh, escapeInlineHtml) {
  const state = { resourceSort: 'cpu', resourceSortDirection: -1 };
  const resourceAdvisor = document.getElementById('resourceAdvisor');
  const resourceAdvisorToggle = document.getElementById('resourceAdvisorToggle');
  const resourceAdvisorSummary = document.getElementById('resourceAdvisorSummary');
  const resourceAdvisorPanel = document.getElementById('resourceAdvisorPanel');
  const resourceAdvisorList = document.getElementById('resourceAdvisorList');

  function formatResourceMemory(value) {
    const mb = Number(value || 0);
    if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`;
    return `${Math.round(mb)} MB`;
  }

  function resourceValue(item, sort) {
    if (sort === 'memory') return Number(item.memory_mb || 0);
    if (sort === 'runtime') return Number(item.runtime_seconds || 0);
    if (sort === 'name') return String(item.name || '').toLowerCase();
    return Number(item.cpu_percent || 0);
  }

  function sortedResourceItems(items) {
    const sort = state.resourceSort || 'cpu';
    const direction = Number(state.resourceSortDirection || -1);
    return [...items].sort((a, b) => {
      const av = resourceValue(a, sort);
      const bv = resourceValue(b, sort);
      if (typeof av === 'string' || typeof bv === 'string') {
        return String(av).localeCompare(String(bv)) * direction;
      }
      return (Number(av) - Number(bv)) * direction;
    });
  }

  function updateResourceSortButtons() {
    document.querySelectorAll('[data-resource-sort]').forEach(button => {
      const active = button.dataset.resourceSort === state.resourceSort;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
      const base = button.dataset.resourceSort === 'memory' ? 'RAM'
        : button.dataset.resourceSort === 'runtime' ? 'Run'
        : button.dataset.resourceSort === 'name' ? 'Name'
        : 'CPU';
      button.textContent = active && state.resourceSortDirection > 0 ? `${base} ↑` : active ? `${base} ↓` : base;
    });
  }

  let resourceCloseTimer = null;
  function clearResourceCloseTimer() {
    if (!resourceCloseTimer) return;
    window.clearTimeout(resourceCloseTimer);
    resourceCloseTimer = null;
  }

  function setResourcePanelOpen(open) {
    if (open) { clearResourceCloseTimer(); refreshResources().catch(()=>{}); }
    if (resourceAdvisorPanel) resourceAdvisorPanel.hidden = !open;
    if (resourceAdvisorToggle) resourceAdvisorToggle.setAttribute('aria-expanded', String(open));
    if (resourceAdvisor) resourceAdvisor.classList.toggle('resource-advisor--open', Boolean(open));
  }

  function scheduleResourcePanelClose() {
    clearResourceCloseTimer();
    resourceCloseTimer = window.setTimeout(() => setResourcePanelOpen(false), 160);
  }

  function resourceStatusText(item) {
    const parts = [`${Number(item.process_count || 0)} proc`];
    if (item.protected) parts.push(item.policy?.label || 'protected');
    parts.push(item.pressure_level || 'low');
    return parts.join(' · ');
  }

  function renderResources(payload) {
    if (!resourceAdvisor || !resourceAdvisorSummary || !resourceAdvisorList) return;
    const summary = payload?.summary || {};
    const items = Array.isArray(payload?.items) ? payload.items : [];
    const running = Number(summary.running || 0);
    resourceAdvisor.hidden = false;
    resourceAdvisorSummary.textContent = `${running} active · ${Number(summary.cpu_percent || 0).toFixed(1)}% CPU · ${formatResourceMemory(summary.memory_mb)}`;
    updateResourceSortButtons();
    const visible = sortedResourceItems(items.filter(item => item.running));
    resourceAdvisorList.innerHTML = visible.map(item => {
      const level = ['low', 'medium', 'high'].includes(item.pressure_level) ? item.pressure_level : 'low';
      const classes = [`resource-item--${level}`];
      if (item.protected) classes.push('resource-item--protected');
      return `
        <tr class="${classes.join(' ')}">
          <td><span class="resource-app-name">${escapeInlineHtml(item.name)}</span><span class="resource-app-meta">${escapeInlineHtml(resourceStatusText(item))}</span></td>
          <td>${Number(item.cpu_percent || 0).toFixed(1)}%</td>
          <td>${formatResourceMemory(item.memory_mb)}</td>
          <td>${escapeInlineHtml(item.runtime_label || '-')}</td>
          <td><button class="resource-stop" type="button" data-resource-stop="${item.stop_api}">Stop</button></td>
        </tr>
      `;
    }).join('') || '<tr><td colspan="5"><p class="resource-advisor__empty">No local app processes are running.</p></td></tr>';
  }


  let resourceRefreshInFlight = null;
  async function refreshResources() {
    if (resourceRefreshInFlight) return resourceRefreshInFlight;
    resourceRefreshInFlight = (async () => {
      if (resourceAdvisorSummary && !resourceAdvisorSummary.textContent.trim()) {
        resourceAdvisorSummary.textContent = 'Loading...';
      }
      const response = await fetch('/api/resources', { cache: 'no-store' });
      if (!response.ok) {
        if (resourceAdvisorSummary) resourceAdvisorSummary.textContent = 'Resource check unavailable';
        return;
      }
      renderResources(await response.json());
    })();
    try {
      return await resourceRefreshInFlight;
    } finally {
      resourceRefreshInFlight = null;
    }
  }

  resourceAdvisorToggle?.addEventListener('click', event => {
    event.stopPropagation();
    setResourcePanelOpen(true);
  });
  resourceAdvisor?.addEventListener('pointerenter', () => setResourcePanelOpen(true));
  resourceAdvisor?.addEventListener('pointerleave', scheduleResourcePanelClose);
  resourceAdvisor?.addEventListener('focusin', () => setResourcePanelOpen(true));
  resourceAdvisor?.addEventListener('keydown', event => {
    if (event.key === 'Escape') setResourcePanelOpen(false);
  });
  document.addEventListener('click', event => {
    if (!resourceAdvisor || !resourceAdvisorPanel || resourceAdvisorPanel.hidden) return;
    if (resourceAdvisor.contains(event.target)) return;
    setResourcePanelOpen(false);
  });
  document.addEventListener('click', event => {
    const button = event.target.closest('[data-resource-sort]');
    if (!button) return;
    event.preventDefault();
    const nextSort = button.dataset.resourceSort || 'cpu';
    if (state.resourceSort === nextSort) {
      state.resourceSortDirection *= -1;
    } else {
      state.resourceSort = nextSort;
      state.resourceSortDirection = nextSort === 'name' ? 1 : -1;
    }
    updateResourceSortButtons();
    refreshResources().catch(() => {});
  });
  resourceAdvisorList?.addEventListener('click', async event => {
    const button = event.target.closest('[data-resource-stop]');
    if (!button) return;
    event.preventDefault();
    button.disabled = true;
    button.textContent = 'Stopping';
    try {
      await fetch(button.dataset.resourceStop, { method: 'POST', cache: 'no-store' });
      await Promise.all([refresh(), refreshResources()]);
    } catch (error) {
      button.disabled = false;
      button.textContent = 'Stop';
    }
  });
}
