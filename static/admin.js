/* ==========================================================================
   Tanjim's Khan's Print Station — admin page
   Reads the admin key from location.search, loads /api/admin/status, and
   renders sync, printers, jobs, and configuration. Vanilla ES2020.
   ========================================================================== */
(function () {
  'use strict';

  /* ------------------------------------------------------------------------
     1. Helpers
     ------------------------------------------------------------------------ */
  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  function esc(value) {
    if (value === null || value === undefined) return '';
    return String(value).replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
  }

  function applyBrand(config) {
    if (!config || !config.brand) return;
    const brand = String(config.brand);
    document.title = brand + ' — Admin';
    const heading = $('#adminBrandName');
    if (heading) {
      const parts = brand.match(/^(.*?)\s+(Print Station)$/i);
      if (parts) {
        heading.innerHTML = '<span class="brand-top">' + esc(parts[1]) + '</span><span class="brand-main">' + esc(parts[2]) + '</span>';
      } else {
        heading.textContent = brand;
      }
    }
  }

  function fmtNumber(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n.toLocaleString('en-US') : '—';
  }

  function fmtDateTime(ts) {
    const n = Number(ts);
    if (!n) return '—';
    try {
      return new Date(n * 1000).toLocaleString([], {
        month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'
      });
    } catch (err) {
      return '—';
    }
  }

  function timeAgo(ts) {
    const seconds = Number(ts);
    if (!seconds) return '—';
    const diff = Math.max(0, Math.floor(Date.now() / 1000) - seconds);
    if (diff < 45) return 'just now';
    if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
    if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
    return Math.floor(diff / 86400) + 'd ago';
  }

  function timeClock() {
    try {
      return new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' });
    } catch (err) {
      return '';
    }
  }

  function announce(message) {
    const live = $('#live');
    if (!live) return;
    live.textContent = '';
    setTimeout(() => { live.textContent = message; }, 30);
  }

  function toast(message, type) {
    const host = $('#toasts');
    if (!host) return;
    const el = document.createElement('div');
    el.className = 'toast toast--' + (type || 'info');
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    el.textContent = String(message);
    host.appendChild(el);
    announce(message);
    setTimeout(() => {
      el.classList.add('toast--out');
      setTimeout(() => el.remove(), 220);
    }, type === 'error' ? 7500 : 4200);
  }

  const ORIGINAL_HTML = new WeakMap();
  function setBusy(button, busy, label) {
    if (!button) return;
    if (!ORIGINAL_HTML.has(button)) ORIGINAL_HTML.set(button, button.innerHTML);
    button.disabled = busy;
    if (busy) {
      button.textContent = label || 'Working…';
    } else {
      button.innerHTML = ORIGINAL_HTML.get(button);
    }
  }

  class AdminError extends Error {
    constructor(status, code, detail) {
      super(detail || code || 'Request failed');
      this.name = 'AdminError';
      this.status = status;
      this.code = code;
      this.detail = detail || code || 'Request failed';
    }
  }

  function api(path, options) {
    const opts = Object.assign({ cache: 'no-store' }, options || {});
    opts.headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    if (opts.body && typeof opts.body !== 'string') {
      opts.body = JSON.stringify(opts.body);
      opts.headers['Content-Type'] = 'application/json';
    }
    return fetch(path, opts).catch(() => {
      throw new AdminError(0, 'network_error', 'Could not reach the Print Station service. Check that the branch computer is running.');
    }).then((response) => {
      const contentType = (response.headers.get('content-type') || '').toLowerCase();
      const parse = contentType.indexOf('json') !== -1
        ? response.json().catch(() => null)
        : Promise.resolve(null);
      return parse.then((data) => {
        if (!response.ok) {
          throw new AdminError(
            response.status,
            data && data.error ? data.error : 'request_failed',
            data && data.detail ? data.detail : 'Request failed (' + response.status + ').'
          );
        }
        return data;
      });
    });
  }

  const CAP_LABELS = {
    duplex: 'Sides',
    staple: 'Stapling',
    output: 'Output tray',
    paper: 'Paper size',
    tray: 'Paper tray',
    media: 'Media type',
    quality: 'Quality'
  };
  const SOURCE_LABELS = { drive: 'Google Drive', dropbox: 'Dropbox' };
  const ACTIVE_JOB_STATES = ['submitted', 'queued', 'processing'];

  /* ------------------------------------------------------------------------
     2. State
     ------------------------------------------------------------------------ */
  const params = new URLSearchParams(location.search);
  const state = {
    key: (params.get('key') || '').trim(),
    data: null,
    revealKey: false,
    syncTimer: null
  };

  function pillClass(status) {
    const value = String(status || '').toLowerCase();
    if (value === 'ok' || value === 'idle' || value === 'ready' || value === 'completed') return 'pill--ok';
    if (value === 'syncing' || value === 'processing' || value === 'queued' || value === 'submitted') {
      return 'pill--' + value;
    }
    if (value === 'error' || value === 'failed' || value === 'offline') {
      return value === 'error' ? 'pill--error' : 'pill--failed';
    }
    if (value === 'canceled') return 'pill--canceled';
    return 'pill--unknown';
  }

  function printerData() {
    const raw = state.data && state.data.printers;
    const config = (state.data && state.data.config) || {};
    if (Array.isArray(raw)) {
      return { printers: raw, preferred: config.printer || '' };
    }
    if (raw && Array.isArray(raw.printers)) {
      return { printers: raw.printers, preferred: raw.preferred || config.printer || '' };
    }
    return { printers: [], preferred: config.printer || '' };
  }

  function jobStatus(job) {
    return String((job && job.status) || 'unknown').toLowerCase();
  }

  function jobLineFiles(job) {
    const lines = job && Array.isArray(job.lines) ? job.lines : [];
    return lines.map((line) => ({
      name: line && line.name ? line.name : 'File',
      copies: Number(line && line.copies) || 1
    }));
  }

  /* ------------------------------------------------------------------------
     3. Screens
     ------------------------------------------------------------------------ */
  function showLoading() {
    const loading = $('#loadingScreen');
    const content = $('#adminContent');
    const invalid = $('#invalidScreen');
    const error = $('#errorScreen');
    if (loading) loading.hidden = false;
    if (content) content.hidden = true;
    if (invalid) invalid.hidden = true;
    if (error) error.hidden = true;
  }

  function showInvalid(title, detail) {
    const loading = $('#loadingScreen');
    const content = $('#adminContent');
    const invalid = $('#invalidScreen');
    const error = $('#errorScreen');
    if (loading) loading.hidden = true;
    if (content) content.hidden = true;
    if (error) error.hidden = true;
    if (invalid) invalid.hidden = false;
    const titleEl = $('#invalidTitle');
    const detailEl = $('#invalidDetail');
    if (titleEl) titleEl.textContent = title || 'Invalid or missing admin key';
    if (detailEl) {
      detailEl.textContent = detail
        || 'Open this page with the secret admin key from the print station, then try again.';
    }
    const input = $('#keyInput');
    if (input) {
      input.value = '';
      setTimeout(() => { try { input.focus(); } catch (err) { /* noop */ } }, 40);
    }
  }

  function showError(detail) {
    const loading = $('#loadingScreen');
    const content = $('#adminContent');
    const invalid = $('#invalidScreen');
    const error = $('#errorScreen');
    if (loading) loading.hidden = true;
    if (content) content.hidden = true;
    if (invalid) invalid.hidden = true;
    if (error) error.hidden = false;
    const detailEl = $('#errorDetail');
    if (detailEl) detailEl.textContent = detail || 'Check that the branch computer is running and try again.';
  }

  function showContent() {
    const loading = $('#loadingScreen');
    const content = $('#adminContent');
    const invalid = $('#invalidScreen');
    const error = $('#errorScreen');
    if (loading) loading.hidden = true;
    if (invalid) invalid.hidden = true;
    if (error) error.hidden = true;
    if (content) content.hidden = false;
  }

  function looksLikeKeyError(err) {
    if (!err) return false;
    if (err.status === 401 || err.status === 403) return true;
    const text = ((err.code || '') + ' ' + (err.detail || '')).toLowerCase();
    return /unauthor|forbidden|invalid[\s\S]{0,20}key|missing[\s\S]{0,20}key|secret|admin key/.test(text);
  }

  function sourceList() {
    const config = (state.data && state.data.config) || {};
    return Array.isArray(config.sources) ? config.sources : [];
  }

  function sourceLabel(sourceId) {
    const found = sourceList().find((source) => source && source.id === sourceId);
    if (found && found.label) return found.label;
    return SOURCE_LABELS[sourceId] || sourceId;
  }

  /* ------------------------------------------------------------------------
     4. Rendering
     ------------------------------------------------------------------------ */
  function renderSources() {
    const host = $('#sourceList');
    if (!host) return;
    const sources = sourceList();
    const sync = (state.data && state.data.sync) || {};
    if (!sources.length) {
      host.innerHTML = '<p class="cell-muted">No folder sources yet. Paste a Google Drive or Dropbox folder link below to add one.</p>';
      return;
    }
    host.innerHTML = sources.map((source) => {
      const kind = source.type === 'drive' ? 'Google Drive' : 'Dropbox';
      const info = sync[source.id] || {};
      const status = String(info.status || 'idle');
      const syncing = /^(syncing|running|started)$/i.test(status);
      const link = source.type === 'drive'
        ? 'https://drive.google.com/drive/folders/' + (source.folder_id || '')
        : (source.url || '');
      return '<article class="source-card">'
        + '<div class="source-main">'
        + '<div class="source-title"><h4>' + esc(source.label || kind) + '</h4>'
        + '<span class="source-kind">' + esc(kind) + '</span></div>'
        + '<a class="source-link" href="' + esc(link) + '" target="_blank" rel="noopener noreferrer" title="' + esc(link) + '">'
        + esc(link || 'No link configured') + '</a>'
        + '</div>'
        + '<div class="source-side">'
        + '<span class="status-pill ' + pillClass(status) + '">' + esc(status) + '</span>'
        + '<span class="source-count">' + esc(fmtNumber(info.count || 0)) + ' files</span>'
        + '<button type="button" class="btn btn-ghost btn-sm" data-remove-source="' + esc(source.id) + '" data-source-label="' + esc(source.label || kind) + '"'
        + (syncing ? ' disabled title="Wait for this folder to finish syncing"' : '')
        + '>Remove</button>'
        + '</div>'
        + '</article>';
    }).join('');
  }

  function renderSync() {
    const host = $('#syncPanels');
    if (!host) return;
    const sync = (state.data && state.data.sync) || {};
    const sources = Object.keys(sync);
    if (!sources.length) {
      host.innerHTML = '<p class="cell-muted">No sync sources reported by the server.</p>';
      return;
    }
    host.innerHTML = sources.map((source) => {
      const info = sync[source] || {};
      const status = String(info.status || 'unknown');
      return '<article class="sync-card">'
        + '<h4>' + esc(sourceLabel(source))
        + ' <span class="status-pill ' + pillClass(status) + '">' + esc(status) + '</span></h4>'
        + '<div class="row"><span>Files indexed</span><strong>'
        + (info.count !== null && info.count !== undefined ? esc(fmtNumber(info.count)) : '—') + '</strong></div>'
        + '<div class="row"><span>Last successful sync</span><strong>'
        + esc(info.last_ok ? fmtDateTime(info.last_ok) : 'Never') + '</strong></div>'
        + '<div class="row"><span>Error</span><strong>'
        + esc(info.error || 'None') + '</strong></div>'
        + (info.error ? '<div class="sync-error">' + esc(info.error) + '</div>' : '')
        + '</article>';
    }).join('');
  }

  function renderPrinters() {
    const host = $('#printerPanels');
    if (!host) return;
    const payload = printerData();
    if (!payload.printers.length) {
      host.innerHTML = '<p class="cell-muted">No printers are visible to the server right now.</p>';
      return;
    }
    host.innerHTML = payload.printers.map((printer) => {
      const capabilities = (printer && printer.capabilities) || {};
      const preferred = payload.preferred === printer.name || printer.is_default;
      const capRows = [];
      Object.keys(capabilities).forEach((key) => {
        if (key === 'collate') return;
        const list = capabilities[key];
        if (!Array.isArray(list) || !list.length) return;
        capRows.push('<div class="cap-row">'
          + '<span class="cap-name">' + esc(CAP_LABELS[key] || key) + '</span>'
          + '<span class="cap-values">' + list.map((option) =>
            '<span class="cap-chip' + (option && option.default ? ' is-default' : '') + '" title="'
            + esc(option && option.value !== undefined ? option.value : '') + '">'
            + esc(option && (option.label || option.value) ? (option.label || option.value) : '') + '</span>'
          ).join('') + '</span></div>');
      });
      if (capabilities.collate === true) {
        capRows.push('<div class="cap-row"><span class="cap-name">Collate</span>'
          + '<span class="cap-values"><span class="cap-chip is-default">Supported</span></span></div>');
      }
      const printerState = String((printer && printer.state) || 'unknown');
      return '<article class="printer-card' + (preferred ? ' is-preferred' : '') + '">'
        + '<h4>' + esc((printer && (printer.display || printer.name)) || 'Printer')
        + ' <span class="status-pill ' + pillClass(printerState) + '">' + esc(printerState) + '</span></h4>'
        + '<div class="row"><span>Queue name</span><strong class="mono">' + esc((printer && printer.name) || '—') + '</strong></div>'
        + '<div class="row"><span>Preferred</span><strong>' + (preferred ? 'Yes' : 'No') + '</strong></div>'
        + '<div class="cap-list">'
        + (capRows.length ? capRows.join('') : '<p class="cell-muted">No finishing capabilities reported.</p>')
        + '</div></article>';
    }).join('');
  }

  function renderJobs() {
    const body = $('#jobsBody');
    if (!body) return;
    const jobs = state.data && Array.isArray(state.data.jobs) ? state.data.jobs : [];
    if (!jobs.length) {
      body.innerHTML = '<tr><td colspan="8" class="cell-muted">No print jobs yet.</td></tr>';
      return;
    }
    body.innerHTML = jobs.map((job) => {
      const status = jobStatus(job);
      const files = jobLineFiles(job);
      const copies = files.reduce((sum, file) => sum + file.copies, 0);
      const canCancel = ACTIVE_JOB_STATES.indexOf(status) !== -1;
      const fileMarkup = files.length
        ? files.slice(0, 2).map((file) =>
          '<span>' + esc(file.name) + ' ×' + esc(file.copies) + '</span>'
        ).join('') + (files.length > 2 ? '<span class="cell-muted">+' + (files.length - 2) + ' more</span>' : '')
        : '<span class="cell-muted">—</span>';
      return '<tr>'
        + '<td class="mono">' + esc(job.id || '—') + '</td>'
        + '<td><span class="status-pill ' + pillClass(status) + '">' + esc(status) + '</span></td>'
        + '<td>' + esc(job.name || 'Anonymous') + '</td>'
        + '<td class="job-files-cell">' + fileMarkup
        + (job.error ? '<span class="cell-error" title="' + esc(job.error) + '">' + esc(job.error) + '</span>' : '')
        + '</td>'
        + '<td class="num">' + (job.pages ? esc(fmtNumber(job.pages)) : '—') + '</td>'
        + '<td class="num">' + (copies ? esc(copies) : '—') + '</td>'
        + '<td class="cell-muted" title="' + esc(fmtDateTime(job.created_at)) + '">' + esc(timeAgo(job.created_at)) + '</td>'
        + '<td>' + (canCancel
          ? '<button type="button" class="btn btn-danger btn-sm" data-cancel-job="' + esc(job.id) + '">Cancel</button>'
          : '')
        + '</td></tr>';
    }).join('');
  }

  function maskKey(key) {
    const value = String(key);
    if (value.length <= 6) return '••••••';
    return value.slice(0, 3) + '••••••' + value.slice(-3);
  }

  function renderConfig() {
    const host = $('#configList');
    if (!host) return;
    const config = (state.data && state.data.config) || {};
    const key = config.admin_key || '';
    const printer = (state.data && state.data.config && state.data.config.printer) || printerData().preferred || '';
    const keyMarkup = key
      ? '<span class="key-row">'
        + '<span class="key-value' + (state.revealKey ? '' : ' is-hidden') + '">'
        + esc(state.revealKey ? key : maskKey(key)) + '</span>'
        + '<button type="button" class="btn btn-ghost btn-sm" data-reveal-key aria-pressed="'
        + state.revealKey + '">' + (state.revealKey ? 'Hide' : 'Reveal') + '</button></span>'
      : '<span class="cell-muted">Not configured</span>';

    host.innerHTML = '<div class="config-row"><dt>Listening port</dt><dd class="mono">'
      + esc(config.port !== undefined && config.port !== null ? config.port : '—') + '</dd></div>'
      + '<div class="config-row"><dt>CUPS queue</dt><dd class="mono">' + esc(printer || '—') + '</dd></div>'
      + '<div class="config-row"><dt>Page address</dt><dd class="mono">' + esc(location.origin) + '</dd></div>'
      + '<div class="config-row"><dt>Admin key</dt><dd>' + keyMarkup + '</dd></div>';
  }

  function renderAdminBanners() {
    const host = $('#adminBanners');
    if (!host) return;
    const items = [];
    const sync = (state.data && state.data.sync) || {};
    Object.keys(sync).forEach((source) => {
      const info = sync[source] || {};
      const status = String(info.status || '').toLowerCase();
      if (status !== 'error' && status !== 'failed') return;
      items.push({
        level: 'warn',
        html: '<strong>' + esc(sourceLabel(source)) + ' sync failed.</strong> '
          + (info.last_ok ? 'Last success ' + esc(fmtDateTime(info.last_ok)) + '. ' : 'No successful sync yet. ')
          + (info.error ? esc(info.error) : '')
      });
    });
    printerData().printers.forEach((printer) => {
      const printerState = String((printer && printer.state) || '').toLowerCase();
      if (printerState !== 'offline' && printerState !== 'stopped') return;
      items.push({
        level: 'error',
        html: '<strong>' + esc((printer && (printer.display || printer.name)) || 'Printer') + ' is offline.</strong> '
          + 'Start the queue in CUPS before sending test pages.'
      });
    });
    host.hidden = items.length === 0;
    host.innerHTML = items.map((item) =>
      '<div class="banner banner--' + item.level + '" role="status">'
      + '<span class="banner-icon">'
      + '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 2.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 2.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>'
      + '</span><p class="banner-text">' + item.html + '</p></div>'
    ).join('');
  }

  function renderAll() {
    renderSources();
    renderSync();
    renderPrinters();
    renderJobs();
    renderConfig();
    renderAdminBanners();
    const updated = $('#lastUpdated');
    if (updated) updated.textContent = 'Updated ' + timeClock() + ' · live status from the print station service.';
  }

  /* ------------------------------------------------------------------------
     5. Data loading & actions
     ------------------------------------------------------------------------ */
  function watchSync() {
    if (state.syncTimer) {
      clearTimeout(state.syncTimer);
      state.syncTimer = null;
    }
    const sync = (state.data && state.data.sync) || {};
    const syncing = Object.keys(sync).some((key) =>
      /^(syncing|running|started)$/i.test(String((sync[key] || {}).status || ''))
    );
    if (!syncing) return;
    state.syncTimer = setTimeout(async () => {
      state.syncTimer = null;
      await loadStatus({ quiet: true, auto: true });
      watchSync();
    }, 2500);
  }

  async function loadStatus(options) {
    const opts = options || {};
    if (!state.key) {
      showInvalid('Invalid or missing admin key',
        'Open this page with the secret admin key from the print station.');
      return false;
    }
    if (!opts.quiet) showLoading();
    try {
      const data = await api('/api/admin/status?key=' + encodeURIComponent(state.key));
      if (!data || typeof data !== 'object') {
        throw new AdminError(500, 'bad_response', 'The server returned an unexpected response.');
      }
      state.data = data;
      applyBrand(data.config);
      renderAll();
      showContent();
      watchSync();
      if (opts.quiet && !opts.auto) announce('Admin status refreshed.');
      return true;
    } catch (err) {
      if (looksLikeKeyError(err)) {
        showInvalid('Invalid or missing admin key', err.detail);
        return false;
      }
      if (opts.quiet && state.data) {
        toast('Could not refresh: ' + (err.detail || 'unknown error'), 'error');
        return false;
      }
      showError(err.detail || 'Could not load admin status.');
      return false;
    }
  }

  async function startSync(button) {
    setBusy(button, true, 'Starting…');
    try {
      await api('/api/admin/sync', { method: 'POST', body: { key: state.key } });
      toast('Library sync started.', 'success');
      setTimeout(() => loadStatus({ quiet: true }), 1200);
    } catch (err) {
      if (looksLikeKeyError(err)) showInvalid('Invalid or missing admin key', err.detail);
      else toast(err.detail || 'Could not start a sync.', 'error');
    } finally {
      setBusy(button, false);
    }
  }

  async function addSource(button) {
    const urlInput = $('#sourceUrl');
    const labelInput = $('#sourceLabel');
    const link = urlInput ? urlInput.value.trim() : '';
    if (!link) {
      if (urlInput) urlInput.focus();
      toast('Paste a folder link first.', 'error');
      return;
    }
    setBusy(button, true, 'Adding…');
    try {
      const data = await api('/api/admin/sources', {
        method: 'POST',
        body: {
          key: state.key,
          url: link,
          label: labelInput ? labelInput.value.trim() : ''
        }
      });
      const name = data && data.source && data.source.label ? ' — ' + data.source.label : '';
      toast('Folder added' + name + '. Indexing now…', 'success');
      if (urlInput) urlInput.value = '';
      if (labelInput) labelInput.value = '';
      await loadStatus({ quiet: true, auto: true });
      setTimeout(() => loadStatus({ quiet: true, auto: true }), 1500);
    } catch (err) {
      if (looksLikeKeyError(err)) showInvalid('Invalid or missing admin key', err.detail);
      else toast(err.detail || 'Could not add that folder.', 'error');
    } finally {
      setBusy(button, false);
    }
  }

  async function removeSource(button) {
    const sourceId = button && button.dataset ? button.dataset.removeSource : '';
    const label = button && button.dataset ? (button.dataset.sourceLabel || sourceId) : sourceId;
    if (!sourceId) return;
    if (!window.confirm('Remove "' + label + '" from Print Station?\n\nIts indexed files and cached copies will be removed from the library. The cloud folder itself is not changed.')) {
      return;
    }
    setBusy(button, true, 'Removing…');
    try {
      await api('/api/admin/sources/' + encodeURIComponent(sourceId) + '/remove', {
        method: 'POST',
        body: { key: state.key }
      });
      toast('Folder removed.', 'success');
      await loadStatus({ quiet: true, auto: true });
    } catch (err) {
      if (looksLikeKeyError(err)) showInvalid('Invalid or missing admin key', err.detail);
      else toast(err.detail || 'Could not remove that folder.', 'error');
    } finally {
      setBusy(button, false);
    }
  }

  async function sendTestPage(button) {
    const printer = printerData().preferred
      || (state.data && state.data.config && state.data.config.printer)
      || (printerData().printers[0] && printerData().printers[0].name)
      || '';
    const body = { key: state.key };
    if (printer) body.printer = printer;
    setBusy(button, true, 'Sending…');
    try {
      const result = await api('/api/admin/print-test', { method: 'POST', body: body });
      toast((result && result.detail) || 'Test page sent to the printer.', 'success');
      setTimeout(() => loadStatus({ quiet: true }), 1200);
    } catch (err) {
      if (looksLikeKeyError(err)) showInvalid('Invalid or missing admin key', err.detail);
      else toast(err.detail || 'Could not send a test page.', 'error');
    } finally {
      setBusy(button, false);
    }
  }

  async function cancelJob(id) {
    if (!id) return;
    try {
      await api('/api/admin/cancel', { method: 'POST', body: { key: state.key, id: id } });
      toast('Job canceled.', 'success');
      loadStatus({ quiet: true });
    } catch (err) {
      if (looksLikeKeyError(err)) showInvalid('Invalid or missing admin key', err.detail);
      else toast(err.detail || 'Could not cancel the job.', 'error');
    }
  }

  function csvCell(value) {
    let text = value === null || value === undefined ? '' : String(value);
    if (/^[=+\-@\t\r]/.test(text)) text = "'" + text;
    return '"' + text.replace(/"/g, '""') + '"';
  }

  function exportJobsCSV() {
    const jobs = state.data && Array.isArray(state.data.jobs) ? state.data.jobs : [];
    if (!jobs.length) {
      toast('There are no jobs to export yet.', 'error');
      return;
    }
    const header = ['id', 'status', 'printer', 'name', 'files', 'pages', 'copies', 'created_at', 'updated_at', 'error'];
    const rows = jobs.map((job) => {
      const files = jobLineFiles(job);
      const copies = files.reduce((sum, file) => sum + file.copies, 0);
      let created = '';
      let updated = '';
      try {
        if (job.created_at) created = new Date(Number(job.created_at) * 1000).toISOString();
        if (job.updated_at) updated = new Date(Number(job.updated_at) * 1000).toISOString();
      } catch (err) { /* leave blanks */ }
      return [
        job.id || '',
        job.status || '',
        job.printer || '',
        job.name || '',
        files.map((file) => file.name + ' x' + file.copies).join('; '),
        job.pages !== null && job.pages !== undefined ? job.pages : '',
        copies,
        created,
        updated,
        job.error || ''
      ];
    });
    const csv = [header].concat(rows).map((row) => row.map(csvCell).join(',')).join('\r\n');
    const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'print-jobs-' + new Date().toISOString().slice(0, 10) + '.csv';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    toast('Exported ' + jobs.length + ' jobs to CSV.', 'success');
  }

  /* ------------------------------------------------------------------------
     6. Event wiring
     ------------------------------------------------------------------------ */
  function bindEvents() {
    const refreshButton = $('#refreshBtn');
    if (refreshButton) {
      refreshButton.addEventListener('click', async () => {
        setBusy(refreshButton, true, 'Refreshing…');
        await loadStatus({ quiet: true });
        setBusy(refreshButton, false);
      });
    }

    const syncButton = $('#syncBtn');
    if (syncButton) syncButton.addEventListener('click', () => startSync(syncButton));

    const testButton = $('#testBtn');
    if (testButton) testButton.addEventListener('click', () => sendTestPage(testButton));

    const sourceForm = $('#sourceForm');
    if (sourceForm) {
      sourceForm.addEventListener('submit', (event) => {
        event.preventDefault();
        addSource($('#sourceAddBtn'));
      });
    }

    const sourceListHost = $('#sourceList');
    if (sourceListHost) {
      sourceListHost.addEventListener('click', (event) => {
        const removeButton = event.target.closest('[data-remove-source]');
        if (removeButton) removeSource(removeButton);
      });
    }

    const exportButton = $('#exportBtn');
    if (exportButton) exportButton.addEventListener('click', exportJobsCSV);

    const jobsBody = $('#jobsBody');
    if (jobsBody) {
      jobsBody.addEventListener('click', (event) => {
        const button = event.target.closest('[data-cancel-job]');
        if (button) cancelJob(button.dataset.cancelJob);
      });
    }

    const configList = $('#configList');
    if (configList) {
      configList.addEventListener('click', (event) => {
        const button = event.target.closest('[data-reveal-key]');
        if (!button) return;
        state.revealKey = !state.revealKey;
        renderConfig();
        announce(state.revealKey ? 'Admin key revealed.' : 'Admin key hidden.');
      });
    }

    const keyForm = $('#keyForm');
    if (keyForm) {
      keyForm.addEventListener('submit', (event) => {
        event.preventDefault();
        const input = $('#keyInput');
        const value = input ? input.value.trim() : '';
        if (!value) {
          if (input) input.focus();
          return;
        }
        const next = new URL(location.href);
        next.searchParams.set('key', value);
        location.assign(next.toString());
      });
    }

    const errorRetry = $('#errorRetry');
    if (errorRetry) {
      errorRetry.addEventListener('click', () => {
        showLoading();
        loadStatus();
      });
    }
  }

  /* ------------------------------------------------------------------------
     7. Boot
     ------------------------------------------------------------------------ */
  function init() {
    bindEvents();
    if (!state.key) {
      showInvalid('Invalid or missing admin key',
        'Open this page with the secret admin key from the print station.');
      return;
    }
    loadStatus();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
