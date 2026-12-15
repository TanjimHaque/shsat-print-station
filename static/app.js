/* ==========================================================================
   Tanjim's Khan's Print Station — front-end application
   Vanilla ES2020. No dependencies, no build step, no external assets.
   Talks to the same-origin JSON API served by the Python backend.
   ========================================================================== */
(function () {
  'use strict';

  /* ------------------------------------------------------------------------
     1. Tiny helpers
     ------------------------------------------------------------------------ */
  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  function esc(value) {
    if (value === null || value === undefined) return '';
    return String(value).replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
  }

  function clampCopies(value) {
    let n = parseInt(value, 10);
    if (!Number.isFinite(n)) n = 1;
    return Math.min(99, Math.max(1, n));
  }

  function fmtCount(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n.toLocaleString('en-US') : '0';
  }

  function fmtBytes(bytes) {
    const n = Number(bytes);
    if (!Number.isFinite(n) || n <= 0) return '—';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + ' KB';
    return (n / (1024 * 1024)).toFixed(n < 10 * 1024 * 1024 ? 1 : 0) + ' MB';
  }

  function pageText(file) {
    const pages = Number(file && file.pages);
    return Number.isFinite(pages) && pages > 0 ? fmtCount(pages) + ' pages' : '— pages';
  }

  function fmtClock(ts) {
    const n = Number(ts);
    if (!n) return '';
    try {
      return new Date(n * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    } catch (err) {
      return '';
    }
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
    if (diff < 604800) return Math.floor(diff / 86400) + 'd ago';
    try {
      return new Date(seconds * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' });
    } catch (err) {
      return '—';
    }
  }

  function debounce(fn, wait) {
    let timer = null;
    return function debounced() {
      const args = arguments;
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(null, args), wait);
    };
  }

  function truncate(text, max) {
    const value = String(text || '');
    return value.length > max ? value.slice(0, max - 1) + '…' : value;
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
    const lifetime = type === 'error' ? 7000 : 4200;
    setTimeout(() => {
      el.classList.add('toast--out');
      setTimeout(() => el.remove(), 220);
    }, lifetime);
  }

  const IDLE_LABELS = new WeakMap();
  function setIdleLabel(button, text) {
    if (!button) return;
    const label = button.querySelector('.btn-label');
    if (!label) return;
    label.textContent = text;
    IDLE_LABELS.set(button, text);
  }
  function setLoading(button, busy, busyText) {
    if (!button) return;
    const label = button.querySelector('.btn-label');
    if (!label) return;
    if (!IDLE_LABELS.has(button)) IDLE_LABELS.set(button, label.textContent);
    button.disabled = busy;
    button.classList.toggle('is-busy', busy);
    if (busy) button.setAttribute('aria-busy', 'true');
    else button.removeAttribute('aria-busy');
    label.textContent = busy ? (busyText || 'Working…') : IDLE_LABELS.get(button);
  }

  class ApiError extends Error {
    constructor(status, code, detail) {
      super(detail || code || 'Request failed');
      this.name = 'ApiError';
      this.status = status;
      this.code = code;
      this.detail = detail || code || 'Request failed';
    }
  }

  function apiJSON(url, options) {
    const opts = Object.assign({ cache: 'no-store' }, options || {});
    opts.headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    if (opts.body && typeof opts.body !== 'string') {
      opts.body = JSON.stringify(opts.body);
      opts.headers['Content-Type'] = 'application/json';
    }
    return fetch(url, opts).catch(() => {
      throw new ApiError(0, 'network_error', 'Could not reach the Print Station service. Check the wifi and try again.');
    }).then((response) => {
      const contentType = (response.headers.get('content-type') || '').toLowerCase();
      const parse = contentType.indexOf('json') !== -1
        ? response.json().catch(() => null)
        : Promise.resolve(null);
      return parse.then((data) => {
        if (!response.ok) {
          const detail = data && data.detail ? data.detail : 'Request failed (' + response.status + ').';
          const code = data && data.error ? data.error : 'request_failed';
          throw new ApiError(response.status, code, detail);
        }
        return data;
      });
    });
  }

  /* ------------------------------------------------------------------------
     2. Persistence
     ------------------------------------------------------------------------ */
  const PREF = {
    copies: 'ps.copies',
    options: 'ps.options',
    name: 'ps.name',
    sort: 'ps.sort',
    view: 'ps.view'
  };

  function readPref(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null) return fallback;
      return JSON.parse(raw);
    } catch (err) {
      return fallback;
    }
  }

  function writePref(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (err) { /* private mode */ }
  }

  /* ------------------------------------------------------------------------
     3. Inline icons
     ------------------------------------------------------------------------ */
  const ICON = {
    pdf: '<svg viewBox="0 0 48 60" fill="none" aria-hidden="true"><path d="M8 2h22l10 10v46H8z" fill="rgba(255,255,255,.65)" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/><path d="M30 2v10h10" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/><path d="M15 30h18M15 37h18M15 44h12" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>',
    chevron: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 12 5 5L20 6"/></svg>',
    eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
    printer: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9V3h12v6"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="7" rx="1"/></svg>',
    gear: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6h.09A1.65 1.65 0 0 0 10 3.09V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9v.09a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
    alert: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 2.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 2.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>',
    refresh: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>',
    info: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>'
  };

  /* ------------------------------------------------------------------------
     4. Central state
     ------------------------------------------------------------------------ */
  const CAP_KEYS = ['duplex', 'staple', 'output', 'paper', 'tray', 'media', 'quality'];
  const CAP_LABELS = {
    duplex: 'Sides',
    staple: 'Stapling',
    output: 'Output tray',
    paper: 'Paper size',
    tray: 'Paper tray',
    media: 'Media type',
    quality: 'Quality'
  };
  const TAG_ORDER = ['classwork', 'homework', 'answers', 'workshop', 'past'];
  const ACTIVE_JOB_STATES = ['submitted', 'queued', 'processing'];
  const KNOWN_JOB_STATES = ['submitted', 'queued', 'processing', 'completed', 'canceled', 'failed'];

  const savedSort = readPref(PREF.sort, 'recent');
  const savedView = readPref(PREF.view, 'grid');
  const savedName = readPref(PREF.name, '');
  const savedOptions = readPref(PREF.options, {});

  const state = {
    health: null,
    printers: null,
    sync: null,
    library: { files: [], folders: [], counts: {}, total: 0 },
    fileIndex: new Map(),
    tagUniverse: [],
    filters: {
      source: 'all',
      folder: '',
      q: '',
      sort: ['recent', 'name', 'pages'].indexOf(savedSort) !== -1 ? savedSort : 'recent',
      tags: new Set()
    },
    view: savedView === 'list' ? 'list' : 'grid',
    selection: new Map(),
    tileCopies: Object.create(null),
    defaults: {
      copies: clampCopies(readPref(PREF.copies, 1)),
      options: savedOptions && typeof savedOptions === 'object' ? savedOptions : {}
    },
    name: typeof savedName === 'string' ? savedName : '',
    jobs: [],
    jobsOpen: false,
    jobsTimer: null,
    loading: true,
    libraryFailed: false,
    healthFailed: false,
    errorDetail: '',
    expanded: new Set(),
    foldersInitialized: false,
    libToken: 0,
    optionsMode: 'selection',
    optionsKey: null,
    optionsDraft: null,
    optionsCopies: 1,
    previewKey: null,
    printBusy: false,
    mergeBusy: false,
    lastFocus: null
  };

  /* ------------------------------------------------------------------------
     5. Printer capabilities & finishing options
     ------------------------------------------------------------------------ */
  function activePrinter() {
    const list = state.printers && Array.isArray(state.printers.printers) ? state.printers.printers : [];
    if (!list.length) return null;
    const preferred = state.printers.preferred;
    return list.find((p) => p && p.name === preferred)
      || list.find((p) => p && p.is_default)
      || list[0];
  }

  function printerName() {
    const printer = activePrinter();
    if (printer && printer.name) return printer.name;
    if (state.health && state.health.printer && state.health.printer.name) return state.health.printer.name;
    return '';
  }

  function printerDisplay() {
    const printer = activePrinter();
    if (printer && (printer.display || printer.name)) return printer.display || printer.name;
    if (state.health && state.health.printer) {
      return state.health.printer.display || state.health.printer.name || '';
    }
    return '';
  }

  function caps() {
    const printer = activePrinter();
    return (printer && printer.capabilities) || {};
  }

  function capOptions(key) {
    const list = caps()[key];
    if (!Array.isArray(list)) return [];
    return list.filter((item) => item && item.value !== undefined && item.value !== null);
  }

  function optionDefault(key) {
    const list = capOptions(key);
    const def = list.find((item) => item.default);
    return def ? def.value : (list[0] ? list[0].value : '');
  }

  function optionLabel(key, value) {
    const found = capOptions(key).find((item) => String(item.value) === String(value));
    return found ? (found.label || String(found.value)) : String(value || '');
  }

  function ensureOptions() {
    const next = { fit: state.defaults.options.fit !== false };
    CAP_KEYS.forEach((key) => {
      const list = capOptions(key);
      if (!list.length) return;
      const current = state.defaults.options[key];
      const valid = list.some((item) => String(item.value) === String(current));
      next[key] = valid ? current : optionDefault(key);
    });
    state.defaults.options = next;
  }

  function printableOptions() {
    const source = state.defaults.options || {};
    const out = { fit: source.fit !== false };
    CAP_KEYS.forEach((key) => {
      if (source[key] === undefined || source[key] === '') return;
      const list = capOptions(key);
      if (!state.printers) { out[key] = source[key]; return; }
      if (!list.length) return;
      if (list.some((item) => String(item.value) === String(source[key]))) out[key] = source[key];
    });
    return out;
  }

  function optionsSummary(options) {
    const opts = options || {};
    const parts = [];
    if (capOptions('duplex').length && opts.duplex) {
      parts.push(optionLabel('duplex', opts.duplex).toLowerCase());
    }
    if (capOptions('staple').length && opts.staple && String(opts.staple) !== 'None') {
      parts.push(optionLabel('staple', opts.staple).toLowerCase());
    }
    if (capOptions('paper').length && opts.paper && String(opts.paper) !== 'auto') {
      parts.push(optionLabel('paper', opts.paper));
    }
    if (capOptions('output').length && opts.output) {
      parts.push(optionLabel('output', opts.output).toLowerCase());
    }
    if (capOptions('media').length && opts.media && String(opts.media) !== 'auto') {
      parts.push(optionLabel('media', opts.media).toLowerCase());
    }
    if (capOptions('tray').length && opts.tray && String(opts.tray) !== 'auto') {
      parts.push(optionLabel('tray', opts.tray).toLowerCase());
    }
    if (capOptions('quality').length && opts.quality && String(opts.quality) !== 'Normal') {
      parts.push(optionLabel('quality', opts.quality).toLowerCase());
    }
    if (opts.fit !== false) parts.push('scale to fit');
    return parts.join(' · ');
  }

  /* ------------------------------------------------------------------------
     6. Tag + folder helpers
     ------------------------------------------------------------------------ */
  function tagClass(tag) {
    const t = String(tag || '').trim().toLowerCase();
    if (t === 'classwork') return 'tag--classwork';
    if (t === 'homework') return 'tag--homework';
    if (t === 'answers' || t === 'answer key') return 'tag--answers';
    if (t === 'workshop') return 'tag--workshop';
    if (t.indexOf('past') === 0) return 'tag--past';
    if (/^grade\s*\d+/.test(t)) return 'tag--grade';
    if (/^week\s*\d+/.test(t)) return 'tag--week';
    return 'tag--muted';
  }

  function tagRank(tag) {
    const t = String(tag).toLowerCase();
    const idx = TAG_ORDER.indexOf(t);
    if (idx !== -1) return idx;
    if (/^grade\b/.test(t)) return 10;
    if (/^week\b/.test(t)) return 11;
    return 20;
  }

  function sortTags(tags) {
    const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
    return tags.slice().sort((a, b) => {
      const rankA = tagRank(a);
      const rankB = tagRank(b);
      if (rankA !== rankB) return rankA - rankB;
      return collator.compare(a, b);
    });
  }

  function deriveTags(files) {
    const set = new Set();
    (files || []).forEach((file) => {
      if (!file || !Array.isArray(file.tags)) return;
      file.tags.forEach((tag) => { if (tag) set.add(String(tag)); });
    });
    state.filters.tags.forEach((tag) => set.add(tag));
    state.tagUniverse = sortTags(Array.from(set));
  }

  function buildFolderTree(folders) {
    const map = new Map();
    (folders || []).forEach((folder) => {
      if (!folder || typeof folder.path !== 'string' || !folder.path) return;
      const existing = map.get(folder.path);
      if (existing) {
        existing.file_count += Number(folder.file_count) || 0;
        return;
      }
      map.set(folder.path, {
        path: folder.path,
        name: folder.name || folder.path.split(' / ').pop() || folder.path,
        parent_path: folder.parent_path || '',
        depth: Number.isFinite(folder.depth) ? folder.depth : String(folder.path).split(' / ').length - 1,
        file_count: Number(folder.file_count) || 0,
        source: folder.source || '',
        children: []
      });
    });
    const roots = [];
    map.forEach((node) => {
      const parent = node.parent_path ? map.get(node.parent_path) : null;
      if (parent && parent !== node) parent.children.push(node);
      else roots.push(node);
    });
    const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
    const weekNumber = (name) => {
      const matches = String(name || '').match(/week\s*(\d+)/gi);
      if (!matches) return null;
      return Math.max.apply(null, matches.map((part) => parseInt(part.replace(/\D+/g, ''), 10)));
    };
    const sortNodes = (nodes) => {
      nodes.sort((a, b) => {
        const weekA = weekNumber(a.name);
        const weekB = weekNumber(b.name);
        if (weekA !== null && weekB !== null) {
          if (weekA !== weekB) return weekB - weekA; // latest week first
        } else if (weekA !== null) {
          return -1;
        } else if (weekB !== null) {
          return 1;
        }
        return collator.compare(a.name, b.name);
      });
      nodes.forEach((node) => sortNodes(node.children));
    };
    sortNodes(roots);
    return roots;
  }

  function ensureFoldersExpanded() {
    const folders = state.library.folders || [];
    // Reveal only the top-level folders on first load. Expanding a node must
    // not cascade open its whole subtree.
    if (!state.foldersInitialized && folders.length) {
      state.foldersInitialized = true;
      folders.forEach((folder) => {
        const depth = Number.isFinite(folder.depth) ? folder.depth : 0;
        if (depth === 0) state.expanded.add(folder.path);
      });
    }
    // Choosing a source tab reveals that source's top-level folder.
    if (state.filters.source && state.filters.source !== 'all') {
      folders.forEach((folder) => {
        const depth = Number.isFinite(folder.depth) ? folder.depth : 0;
        if (depth === 0 && folder.source === state.filters.source) {
          state.expanded.add(folder.path);
        }
      });
    }
    // If a folder is selected, reveal the path to it.
    if (state.filters.folder) {
      let accumulated = '';
      state.filters.folder.split(' / ').forEach((part) => {
        accumulated = accumulated ? accumulated + ' / ' + part : part;
        state.expanded.add(accumulated);
      });
    }
  }

  /* ------------------------------------------------------------------------
     7. Selection model
     ------------------------------------------------------------------------ */
  function fileKey(file) {
    if (!file) return '';
    return String(file.source || '') + ':' + String(file.remote_id || file.id || '');
  }

  function findFile(key) {
    return state.fileIndex.get(key) || null;
  }

  function tileCopiesFor(key) {
    const stored = state.tileCopies[key];
    return clampCopies(stored === undefined ? state.defaults.copies : stored);
  }

  function visibleFiles() {
    const files = Array.isArray(state.library.files) ? state.library.files : [];
    const active = Array.from(state.filters.tags);
    if (!active.length) return files;
    return files.filter((file) => {
      const tags = Array.isArray(file.tags) ? file.tags : [];
      return active.every((tag) => tags.indexOf(tag) !== -1);
    });
  }

  function commonSelectionCopies() {
    if (!state.selection.size) return state.defaults.copies;
    const values = Array.from(state.selection.values()).map((entry) => clampCopies(entry.copies));
    return values.every((value) => value === values[0]) ? values[0] : state.defaults.copies;
  }

  function updateHeaderHeight() {
    const topbar = $('#topbar');
    if (!topbar) return;
    const height = Math.ceil(topbar.getBoundingClientRect().height);
    if (height > 0) document.documentElement.style.setProperty('--header-h', height + 'px');
  }

  function updateSelectionHeight() {
    const bar = $('#selectionBar');
    const height = bar && !bar.hidden ? Math.ceil(bar.getBoundingClientRect().height) : 0;
    document.documentElement.style.setProperty('--selection-h', height + 'px');
  }

  function refreshSelectionVisuals() {
    $$('#grid .tile[data-key]').forEach((tile) => {
      const key = tile.dataset.key;
      const selected = state.selection.has(key);
      tile.classList.toggle('is-selected', selected);
      const main = tile.querySelector('.tile-main');
      if (main && main.tagName === 'BUTTON') main.setAttribute('aria-pressed', String(selected));
      const check = tile.querySelector('.tile-check');
      if (check) check.classList.toggle('is-on', selected);
    });
    renderSelectionBar();
  }

  function toggleSelection(key) {
    const file = findFile(key);
    if (!file || file.printable === false) return;
    if (state.selection.has(key)) {
      state.selection.delete(key);
      announce('Removed ' + (file.name || 'file') + ' from selection.');
    } else {
      state.selection.set(key, { file: file, copies: tileCopiesFor(key) });
      announce('Selected ' + (file.name || 'file') + '.');
    }
    refreshSelectionVisuals();
  }

  function addSelection(key, copies, quiet) {
    const file = findFile(key);
    if (!file || file.printable === false) return;
    const amount = clampCopies(copies);
    state.selection.set(key, { file: file, copies: amount });
    state.tileCopies[key] = amount;
    const tile = $('#grid .tile[data-key="' + cssEscapeAttr(key) + '"]');
    if (tile) updateTileCopyControls(tile, key);
    refreshSelectionVisuals();
    if (!quiet) announce('Added ' + (file.name || 'file') + ' ×' + amount + ' to selection.');
  }

  function selectAllVisible() {
    const files = visibleFiles().filter((file) => file.printable !== false);
    let added = 0;
    files.forEach((file) => {
      const key = fileKey(file);
      if (!state.selection.has(key)) {
        state.selection.set(key, { file: file, copies: state.defaults.copies });
        added += 1;
      }
    });
    refreshSelectionVisuals();
    announce('Selected ' + files.length + ' files.');
    if (added === 0 && files.length > 0) toast('All visible files are already selected.', 'success');
  }

  function clearSelection(silent) {
    const had = state.selection.size;
    state.selection.clear();
    refreshSelectionVisuals();
    if (!silent && had) announce('Selection cleared.');
  }

  function setCopiesAll(value) {
    const amount = clampCopies(value);
    state.defaults.copies = amount;
    writePref(PREF.copies, amount);
    state.selection.forEach((entry) => { entry.copies = amount; });
    $$('#grid .tile[data-key]').forEach((tile) => {
      const key = tile.dataset.key;
      if (state.tileCopies[key] === undefined) updateTileCopyControls(tile, key);
    });
    renderSelectionBar();
  }

  // Small helper so data-attribute selectors survive ids with quotes/backslashes.
  function cssEscapeAttr(value) {
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(String(value));
    return String(value).replace(/["\\]/g, '\\$&');
  }

  function updateTileCopyControls(tile, key) {
    if (!tile) return;
    const amount = tileCopiesFor(key);
    const input = tile.querySelector('[data-act="copies"]');
    if (input && document.activeElement !== input) input.value = String(amount);
    const add = tile.querySelector('[data-act="add"]');
    if (add) add.textContent = 'Add ×' + amount;
    const dec = tile.querySelector('[data-act="dec"]');
    if (dec) dec.disabled = amount <= 1;
    const inc = tile.querySelector('[data-act="inc"]');
    if (inc) inc.disabled = amount >= 99;
  }

  /* ------------------------------------------------------------------------
     8. Selection bar & option controls
     ------------------------------------------------------------------------ */
  function fillSelect(select, items) {
    if (!select) return;
    select.innerHTML = items.map((item) =>
      '<option value="' + esc(item.value) + '">' + esc(item.label || item.value) + '</option>'
    ).join('');
    select.disabled = items.length === 0;
  }

  function refreshBarOptions() {
    ensureOptions();
    const duplexSelect = $('#selDuplex');
    const stapleSelect = $('#selStaple');
    fillSelect(duplexSelect, capOptions('duplex'));
    fillSelect(stapleSelect, capOptions('staple'));
    const duplexField = $('#duplexField');
    const stapleField = $('#stapleField');
    if (duplexField) duplexField.hidden = capOptions('duplex').length === 0;
    if (stapleField) stapleField.hidden = capOptions('staple').length === 0;
    if (duplexSelect) duplexSelect.value = state.defaults.options.duplex || '';
    if (stapleSelect) stapleSelect.value = state.defaults.options.staple || '';
  }

  function renderSelectionBar() {
    const bar = $('#selectionBar');
    if (!bar) return;
    const count = state.selection.size;
    document.body.classList.toggle('has-selection', count > 0);
    if (!count) {
      bar.hidden = true;
      updateSelectionHeight();
      return;
    }
    bar.hidden = false;

    const countEl = $('#selCount');
    if (countEl) countEl.textContent = String(count);
    let pages = 0;
    state.selection.forEach((entry) => {
      pages += (Number(entry.file && entry.file.pages) || 0) * clampCopies(entry.copies);
    });
    const pagesEl = $('#selPages');
    if (pagesEl) pagesEl.textContent = pages ? fmtCount(pages) + ' pages' : '— pages';

    const values = Array.from(state.selection.values()).map((entry) => clampCopies(entry.copies));
    const common = values.every((value) => value === values[0]) ? values[0] : null;
    $$('#copyPresets .preset').forEach((button) => {
      button.setAttribute('aria-pressed', String(common !== null && Number(button.dataset.copies) === common));
    });
    const custom = $('#selCopies');
    if (custom) {
      if (document.activeElement !== custom) custom.value = common !== null ? String(common) : '';
      custom.placeholder = common !== null ? String(common) : 'Mix';
    }
    refreshBarOptions();
    updateSelectionHeight();
  }

  function buildLine(file, copies) {
    return {
      source: file.source,
      remote_id: file.remote_id,
      copies: clampCopies(copies),
      options: printableOptions()
    };
  }

  function updateDefaultOption(key, value) {
    if (!capOptions(key).length) return;
    state.defaults.options[key] = value;
    writePref(PREF.options, state.defaults.options);
    announce((CAP_LABELS[key] || key) + ' set to ' + optionLabel(key, value) + '.');
  }


  /* ------------------------------------------------------------------------
     9. Rendering — header & banners
     ------------------------------------------------------------------------ */
  function statusDotClass(status) {
    const value = String(status || '').toLowerCase();
    if (value === 'ok' || value === 'idle' || value === 'ready' || value === 'up') return 'ok';
    if (value === 'syncing' || value === 'processing' || value === 'running' || value === 'printing') return 'warn';
    if (value === 'error' || value === 'failed' || value === 'offline' || value === 'stopped') return 'err';
    return 'muted';
  }

  function renderStatusChips() {
    const printerChip = $('#printerChip');
    if (printerChip) {
      const healthPrinter = state.health && state.health.printer ? state.health.printer : null;
      const printer = activePrinter();
      const display = (healthPrinter && (healthPrinter.display || healthPrinter.name))
        || (printer && (printer.display || printer.name))
        || 'No printer';
      const rawState = String(
        (healthPrinter && healthPrinter.state) || (printer && printer.state) || 'unknown'
      ).toLowerCase();
      printerChip.innerHTML = '<span class="dot dot--' + statusDotClass(rawState) + '" aria-hidden="true"></span>'
        + '<span class="chip-text">' + esc(display) + '</span>';
      printerChip.title = display + ' · ' + rawState;
      printerChip.setAttribute('aria-label', 'Printer: ' + display + ', ' + rawState);
    }

    const syncChip = $('#syncChip');
    if (syncChip) {
      const sync = state.sync || (state.health && state.health.sync) || null;
      const entries = sync && typeof sync === 'object'
        ? Object.keys(sync).map((key) => [key, sync[key]]).filter((pair) => pair[1] && typeof pair[1] === 'object')
        : [];
      const failed = entries.filter((pair) => /^(error|failed)$/i.test(String(pair[1].status || '')));
      const syncing = entries.some((pair) => /^(syncing|running|started)$/i.test(String(pair[1].status || '')));
      const lastOk = entries
        .map((pair) => Number(pair[1].last_ok) || 0)
        .filter((value) => value > 0)
        .reduce((max, value) => Math.max(max, value), 0);
      let dot = 'muted';
      let label = 'Sync unknown';
      let sub = '';
      if (failed.length) {
        dot = 'err';
        label = 'Sync failed';
        sub = lastOk ? fmtClock(lastOk) : '';
      } else if (syncing) {
        dot = 'warn';
        label = 'Syncing…';
        sub = lastOk ? fmtClock(lastOk) : '';
      } else if (entries.length) {
        dot = 'ok';
        label = 'Up to date';
        sub = lastOk ? fmtClock(lastOk) : '';
      }
      syncChip.innerHTML = '<span class="dot dot--' + dot + '" aria-hidden="true"></span>'
        + '<span class="chip-text">' + label + '</span>'
        + (sub ? '<span class="chip-sub">' + esc(sub) + '</span>' : '');
      syncChip.title = 'Library sync' + (lastOk ? ' · last success ' + fmtDateTime(lastOk) : '');
      syncChip.setAttribute('aria-label', label + (lastOk ? ', last successful sync ' + fmtDateTime(lastOk) : ''));
    }
  }

  function renderAdminLink() {
    const link = $('#adminLink');
    if (!link) return;
    const url = state.health && state.health.admin_url;
    if (url && typeof url === 'string') {
      link.href = url;
      link.hidden = false;
    } else {
      link.hidden = true;
    }
  }

  function renderBanners() {
    const host = $('#banners');
    if (!host) return;
    const items = [];

    if (state.healthFailed && state.libraryFailed) {
      items.push({
        level: 'error',
        html: '<strong>Can’t reach the Print Station service.</strong> Check that the branch computer is running and on the same wifi, then retry.',
        actions: [{ action: 'retry', label: 'Retry' }]
      });
    } else if (state.libraryFailed) {
      items.push({
        level: 'error',
        html: '<strong>Could not load the file library.</strong> ' + esc(state.errorDetail || 'The server returned an error.'),
        actions: [{ action: 'retry', label: 'Retry' }]
      });
    } else if (state.healthFailed) {
      items.push({
        level: 'warn',
        html: '<strong>Printer status is unavailable.</strong> You can still browse files, but printing may fail.',
        actions: [{ action: 'retry', label: 'Retry' }]
      });
    }

    const healthPrinter = (state.health && state.health.printer) || {};
    const printer = activePrinter();
    const displayName = healthPrinter.display || healthPrinter.name || (printer && (printer.display || printer.name)) || 'The printer';
    const printerState = String(healthPrinter.state || (printer && printer.state) || '').toLowerCase();
    if (printerState === 'missing' || printerState === 'disabled') {
      items.push({
        level: 'warn',
        html: '<strong>No printer is available from the server.</strong> Ask the branch coordinator to add the Kyocera in System Settings, then reload this page.',
        actions: []
      });
    } else if (printerState === 'offline' || printerState === 'stopped') {
      items.push({
        level: 'warn',
        html: '<strong>' + esc(displayName) + ' is offline.</strong> Print jobs may fail until it is back online.',
        actions: []
      });
    }

    const sync = state.sync || (state.health && state.health.sync) || {};
    const knownSources = (state.health && Array.isArray(state.health.sources)) ? state.health.sources : [];
    const sourceName = (id) => {
      const found = knownSources.find((source) => source && source.id === id);
      if (found && found.label) return found.label;
      if (id === 'drive') return 'Google Drive';
      if (id === 'dropbox') return 'Dropbox';
      return id;
    };
    Object.keys(sync || {}).forEach((source) => {
      const info = sync[source];
      if (!info) return;
      const status = String(info.status || '').toLowerCase();
      if (status !== 'error' && status !== 'failed') return;
      const last = info.last_ok
        ? 'Last successful sync ' + fmtDateTime(info.last_ok) + '.'
        : 'No successful sync yet.';
      items.push({
        level: 'warn',
        html: '<strong>' + esc(sourceName(source)) + ' sync failed.</strong> '
          + esc(last) + (info.error ? ' ' + esc(info.error) : ''),
        actions: [{ action: 'sync', label: 'Sync now' }]
      });
    });

    host.hidden = items.length === 0;
    host.innerHTML = items.map((item) =>
      '<div class="banner banner--' + item.level + '" role="status">'
      + '<span class="banner-icon">' + (item.level === 'error' ? ICON.alert : ICON.info) + '</span>'
      + '<p class="banner-text">' + item.html + '</p>'
      + (item.actions.length
        ? '<div class="banner-actions">' + item.actions.map((action) =>
          '<button type="button" class="btn btn-ghost" data-banner-action="' + action.action + '">'
          + esc(action.label) + '</button>'
        ).join('') + '</div>'
        : '')
      + '</div>'
    ).join('');
  }

  /* ------------------------------------------------------------------------
     10. Rendering — sidebar, breadcrumb, filters
     ------------------------------------------------------------------------ */
  function renderSourceTabs() {
    const host = $('#sourceTabs');
    if (!host) return;
    const sync = state.sync || (state.health && state.health.sync) || {};
    let sources = (state.health && Array.isArray(state.health.sources)) ? state.health.sources : [];
    if (!sources.length) {
      sources = Object.keys(sync || {}).map((id) => ({
        id: id,
        label: id === 'drive' ? 'Drive' : id === 'dropbox' ? 'Dropbox' : id,
        type: id
      }));
    }
    const defs = [{ value: 'all', label: 'All', title: 'All files', count: null }];
    sources.forEach((source) => {
      if (!source || !source.id) return;
      const short = source.id === 'drive' ? 'Drive'
        : source.id === 'dropbox' ? 'Dropbox'
          : (source.label || source.id);
      defs.push({
        value: source.id,
        label: short,
        title: source.label || source.id,
        count: sync[source.id] && sync[source.id].count
      });
    });
    host.innerHTML = defs.map((def) => {
      const pressed = state.filters.source === def.value;
      const info = sync[def.value];
      const dot = def.value !== 'all' && info && info.status
        ? '<span class="dot dot--' + statusDotClass(info.status) + '" aria-hidden="true"></span>'
        : '';
      return '<button type="button" class="source-tab" data-source="' + esc(def.value) + '" aria-pressed="' + pressed + '" title="' + esc(def.title) + '">'
        + dot
        + '<span class="source-label">' + esc(def.label) + '</span>'
        + (def.count !== null && def.count !== undefined ? '<span class="source-count">' + esc(fmtCount(def.count)) + '</span>' : '')
        + '</button>';
    }).join('');
  }

  function folderNodeHTML(node) {
    const hasChildren = node.children.length > 0;
    const isOpen = state.expanded.has(node.path);
    const active = state.filters.folder === node.path;
    const toggle = hasChildren
      ? '<button type="button" class="tree-toggle" data-toggle-folder="' + esc(node.path) + '" aria-expanded="' + isOpen + '" aria-label="'
        + esc((isOpen ? 'Collapse ' : 'Expand ') + (node.name || node.path)) + '">' + ICON.chevron + '</button>'
      : '<span class="tree-toggle tree-toggle--leaf" aria-hidden="true"></span>';
    return '<li class="tree-node">'
      + '<div class="tree-row' + (active ? ' is-active' : '') + '">'
      + toggle
      + '<button type="button" class="tree-label" data-folder="' + esc(node.path) + '" aria-pressed="' + active + '" title="' + esc(node.path) + '">'
      + '<span class="tree-name">' + esc(node.name || node.path) + '</span>'
      + '<span class="tree-count">' + esc(fmtCount(node.file_count)) + '</span>'
      + '</button></div>'
      + (hasChildren && isOpen
        ? '<ul class="tree-children">' + node.children.map(folderNodeHTML).join('') + '</ul>'
        : '')
      + '</li>';
  }

  function renderFolders() {
    const host = $('#folderTree');
    if (!host) return;
    const sidebar = $('#sidebar');
    const sidebarScroll = sidebar ? sidebar.scrollTop : 0;
    const pageX = window.scrollX;
    const pageY = window.scrollY;
    const counts = state.library.counts || {};
    const total = counts.files !== undefined && counts.files !== null
      ? counts.files
      : (state.library.total || state.library.files.length);
    const allActive = !state.filters.folder;
    const roots = buildFolderTree(state.library.folders);
    host.innerHTML = '<ul class="tree-root">'
      + '<li class="tree-node"><div class="tree-row' + (allActive ? ' is-active' : '') + '">'
      + '<span class="tree-toggle tree-toggle--leaf" aria-hidden="true"></span>'
      + '<button type="button" class="tree-label" data-folder="" aria-pressed="' + allActive + '">'
      + '<span class="tree-name">All files</span>'
      + '<span class="tree-count">' + esc(fmtCount(total)) + '</span>'
      + '</button></div></li>'
      + roots.map(folderNodeHTML).join('')
      + '</ul>';
    if (sidebar) sidebar.scrollTop = sidebarScroll;
    if (window.scrollX !== pageX || window.scrollY !== pageY) {
      window.scrollTo(pageX, pageY);
    }
  }

  function renderBreadcrumb() {
    const host = $('#breadcrumb');
    if (!host) return;
    const crumbs = [{ label: 'All files', path: '' }];
    if (state.filters.folder) {
      let accumulated = '';
      state.filters.folder.split(' / ').filter(Boolean).forEach((part) => {
        accumulated = accumulated ? accumulated + ' / ' + part : part;
        crumbs.push({ label: part, path: accumulated });
      });
    }
    host.innerHTML = crumbs.map((crumb, index) => {
      const isLast = index === crumbs.length - 1;
      return '<button type="button" class="crumb" data-crumb="' + esc(crumb.path) + '"'
        + (isLast ? ' aria-current="page"' : '') + ' title="' + esc(crumb.path || 'All files') + '">'
        + esc(crumb.label) + '</button>';
    }).join('<span class="crumb-sep" aria-hidden="true">/</span>');
  }

  function renderTagFilters() {
    const host = $('#tagFilters');
    if (!host) return;
    const tags = state.tagUniverse;
    host.hidden = tags.length === 0;
    if (!tags.length) {
      host.innerHTML = '';
      return;
    }
    let html = tags.map((tag) =>
      '<button type="button" class="tag-filter ' + tagClass(tag) + '" data-tag="' + esc(tag) + '" aria-pressed="'
      + state.filters.tags.has(tag) + '">' + esc(tag) + '</button>'
    ).join('');
    if (state.filters.tags.size) {
      html += '<button type="button" class="tag-filter tag-filter--clear" data-clear-tags="1">Clear tags</button>';
    }
    host.innerHTML = html;
  }

  function renderResultCount() {
    const el = $('#resultCount');
    if (!el) return;
    if (state.loading) {
      el.textContent = 'Loading files…';
      return;
    }
    if (state.libraryFailed) {
      el.textContent = 'Files unavailable';
      return;
    }
    const files = visibleFiles();
    const pages = files.reduce((sum, file) => sum + (Number(file.pages) || 0), 0);
    el.textContent = fmtCount(files.length) + (files.length === 1 ? ' file' : ' files')
      + ' · ' + (pages ? fmtCount(pages) + ' pages' : '— pages');
  }

  /* ------------------------------------------------------------------------
     11. Rendering — grid & tiles
     ------------------------------------------------------------------------ */
  function colorIndex(key) {
    let hash = 0;
    for (let index = 0; index < key.length; index += 1) {
      hash = (hash * 31 + key.charCodeAt(index)) >>> 0;
    }
    return hash % 6;
  }

  function tileHTML(file) {
    const key = fileKey(file);
    const selected = state.selection.has(key);
    const printable = file.printable !== false;
    const copies = tileCopiesFor(key);
    const name = file.name || 'Untitled.pdf';
    const tags = Array.isArray(file.tags) ? file.tags : [];
    const thumb = file.thumb || '';
    const meta = pageText(file) + ' · ' + fmtBytes(file.size);
    const placeholder = '<span class="thumb-ph ph-c' + colorIndex(key) + '">' + ICON.pdf + '<span class="thumb-ext">PDF</span></span>';
    const image = thumb
      ? '<img src="' + esc(thumb) + '" alt="" loading="lazy" decoding="async">'
      : '';
    const thumbBlock = '<span class="thumb">' + placeholder + image + '</span>';
    const infoBlock = '<span class="tile-info">'
      + '<span class="tile-name" title="' + esc(name) + '">' + esc(name) + '</span>'
      + '<span class="tile-meta">' + esc(meta) + '</span>'
      + (tags.length
        ? '<span class="tile-tags">' + tags.slice(0, 4).map((tag) =>
          '<span class="tag ' + tagClass(tag) + '">' + esc(tag) + '</span>'
        ).join('') + '</span>'
        : '')
      + '</span>';

    const main = printable
      ? '<button type="button" class="tile-main" data-act="toggle" aria-pressed="' + selected + '" aria-label="'
        + esc((selected ? 'Deselect ' : 'Select ') + name) + '">' + thumbBlock + infoBlock + '</button>'
      : '<div class="tile-main" title="' + esc(file.why || 'This file cannot be printed.') + '">'
        + thumbBlock + infoBlock + '</div>';

    const quick = printable
      ? '<div class="tile-quick">'
        + '<button type="button" class="quick-btn" data-act="preview" title="Preview ' + esc(name) + '">'
        + ICON.eye + '<span>Preview</span></button>'
        + '<button type="button" class="quick-btn" data-act="print1" title="Print 1 copy of ' + esc(name) + '">'
        + ICON.printer + '<span>Print 1</span></button>'
        + '<button type="button" class="quick-btn" data-act="tile-options" aria-label="More options for ' + esc(name) + '" title="More options">'
        + ICON.gear + '</button>'
        + '</div>'
      : '';

    const check = printable
      ? '<span class="tile-check' + (selected ? ' is-on' : '') + '" aria-hidden="true">' + ICON.check + '</span>'
      : '';

    const footer = printable
      ? '<div class="tile-foot">'
        + '<div class="stepper" role="group" aria-label="Copies for ' + esc(name) + '">'
        + '<button type="button" data-act="dec" aria-label="Fewer copies"' + (copies <= 1 ? ' disabled' : '') + '>−</button>'
        + '<input type="number" data-act="copies" inputmode="numeric" min="1" max="99" step="1" value="' + copies + '" aria-label="Copies for ' + esc(name) + '">'
        + '<button type="button" data-act="inc" aria-label="More copies"' + (copies >= 99 ? ' disabled' : '') + '>+</button>'
        + '</div>'
        + '<button type="button" class="add-btn" data-act="add" aria-label="Add ' + esc(name) + ' to selection">Add ×' + copies + '</button>'
        + '</div>'
      : '<div class="tile-foot tile-foot--unprintable"><span>' + ICON.alert + ' Not printable</span></div>';

    return '<article class="tile' + (selected ? ' is-selected' : '') + (printable ? '' : ' is-unprintable')
      + '" data-key="' + esc(key) + '"' + (!printable ? ' title="' + esc(file.why || 'This file cannot be printed.') + '"' : '')
      + '>' + '<div class="tile-thumb-wrap">' + main + check + quick + '</div>' + footer + '</article>';
  }

  function skeletonHTML() {
    let html = '';
    for (let index = 0; index < 8; index += 1) {
      html += '<div class="tile skeleton" aria-hidden="true"><div class="sk-thumb"></div>'
        + '<div class="sk-body"><div class="sk-line"></div><div class="sk-line sk-line--short"></div></div></div>';
    }
    return html;
  }

  function renderGrid() {
    const grid = $('#grid');
    const empty = $('#emptyState');
    if (!grid) return;
    grid.className = 'grid' + (state.view === 'list' ? ' is-list' : '');
    if (state.loading) {
      grid.setAttribute('aria-busy', 'true');
      grid.innerHTML = skeletonHTML();
      if (empty) empty.hidden = true;
      renderResultCount();
      return;
    }
    grid.removeAttribute('aria-busy');
    if (state.libraryFailed) {
      grid.innerHTML = '';
      if (empty) empty.hidden = true;
      renderResultCount();
      return;
    }
    const files = visibleFiles();
    if (!files.length) {
      grid.innerHTML = '';
      if (empty) empty.hidden = false;
    } else {
      if (empty) empty.hidden = true;
      grid.innerHTML = files.map(tileHTML).join('');
    }
    renderResultCount();
  }

  function renderChrome() {
    renderSourceTabs();
    renderFolders();
    renderBreadcrumb();
    renderTagFilters();
    const sortSelect = $('#sortSelect');
    if (sortSelect) sortSelect.value = state.filters.sort;
    $$('#viewToggle .view-btn').forEach((button) => {
      button.setAttribute('aria-pressed', String(button.dataset.view === state.view));
    });
    renderResultCount();
  }

  /* ------------------------------------------------------------------------
     12. Loading data
     ------------------------------------------------------------------------ */
  function applyBrand(data) {
    if (!data) return;
    const brand = String(data.brand || '').trim();
    const subtitle = String(data.subtitle || '').trim();
    if (brand) {
      document.title = brand;
      const heading = $('#brandName');
      if (heading) {
        const parts = brand.match(/^(.*?)\s+(Print Station)$/i);
        if (parts) {
          heading.innerHTML = '<span class="brand-top">' + esc(parts[1]) + '</span><span class="brand-main">' + esc(parts[2]) + '</span>';
        } else {
          heading.textContent = brand;
        }
      }
    }
    if (subtitle) {
      const sub = $('#brandSubtitle');
      if (sub) sub.textContent = subtitle;
    }
  }

  async function loadHealth() {
    try {
      const data = await apiJSON('/api/health');
      state.health = data || null;
      state.healthFailed = false;
      applyBrand(data);
      if (data && data.sync) state.sync = data.sync;
      if (data && Array.isArray(data.sources) && state.filters.source !== 'all') {
        const stillThere = data.sources.some((source) => source && source.id === state.filters.source);
        if (!stillThere) {
          state.filters.source = 'all';
          state.filters.folder = '';
          loadLibrary();
        }
      }
      renderStatusChips();
      renderSourceTabs();
      renderBanners();
      renderAdminLink();
      return true;
    } catch (err) {
      state.healthFailed = true;
      renderStatusChips();
      renderBanners();
      return false;
    }
  }

  async function loadPrinters() {
    try {
      const data = await apiJSON('/api/printers');
      state.printers = data && Array.isArray(data.printers) ? data : null;
      ensureOptions();
      refreshBarOptions();
      renderStatusChips();
      renderSelectionBar();
      renderBanners();
      return true;
    } catch (err) {
      state.printers = null;
      return false;
    }
  }

  async function loadLibrary() {
    const token = state.libToken + 1;
    state.libToken = token;
    state.loading = true;
    state.libraryFailed = false;
    state.errorDetail = '';
    renderGrid();
    renderChrome();

    const params = new URLSearchParams();
    params.set('source', state.filters.source);
    if (state.filters.folder) params.set('folder', state.filters.folder);
    if (state.filters.q) params.set('q', state.filters.q);
    params.set('sort', state.filters.sort);

    try {
      const data = await apiJSON('/api/library?' + params.toString());
      if (token !== state.libToken) return;
      state.loading = false;
      state.libraryFailed = false;
      state.library = {
        files: data && Array.isArray(data.files) ? data.files : [],
        folders: data && Array.isArray(data.folders) ? data.folders : [],
        counts: (data && data.counts) || {},
        total: data && Number(data.total) ? Number(data.total) : 0
      };
      state.fileIndex = new Map();
      state.library.files.forEach((file) => {
        if (file) state.fileIndex.set(fileKey(file), file);
      });
      if (data && data.sync) {
        state.sync = data.sync;
        if (state.health) state.health.sync = data.sync;
      }
      ensureFoldersExpanded();
      deriveTags(state.library.files);
      renderStatusChips();
      renderChrome();
      renderGrid();
      renderSelectionBar();
      renderBanners();
    } catch (err) {
      if (token !== state.libToken) return;
      state.loading = false;
      state.libraryFailed = true;
      state.errorDetail = err && err.detail ? err.detail : 'Network error.';
      renderChrome();
      renderGrid();
      renderBanners();
      if (state.selection.size) renderSelectionBar();
    }
  }

  function bootstrap() {
    return Promise.all([loadHealth(), loadPrinters()])
      .then(() => loadLibrary())
      .then(() => loadJobs())
      .catch(() => { /* individual loaders surface their own state */ });
  }

  /* ------------------------------------------------------------------------
     13. Printing
     ------------------------------------------------------------------------ */
  async function submitPrint(lines, triggerButton, options) {
    const keepSelection = Boolean(options && options.keepSelection);
    if (!lines || !lines.length) {
      toast('Select at least one file to print.', 'error');
      return false;
    }
    if (state.printBusy) return false;
    const printer = printerName();
    if (!printer) {
      toast('No printer is available from the server.', 'error');
      return false;
    }

    state.printBusy = true;
    const barButton = $('#printBtn');
    setLoading(barButton, true, 'Sending…');
    if (triggerButton && triggerButton !== barButton) setLoading(triggerButton, true, 'Sending…');

    try {
      const data = await apiJSON('/api/print', {
        method: 'POST',
        body: { printer: printer, name: state.name.trim(), lines: lines }
      });
      const failedJobs = data && Array.isArray(data.jobs)
        ? data.jobs.filter((job) => job && job.error)
        : [];
      const count = lines.length;
      const copies = lines.map((line) => clampCopies(line.copies));
      const uniform = copies.every((value) => value === copies[0]);
      let message = 'Sent ' + count + (count === 1 ? ' file' : ' files');
      if (uniform) {
        message += ' · ' + copies[0] + (copies[0] === 1 ? ' copy' : ' copies') + (count > 1 ? ' each' : '');
      } else {
        message += ' · ' + copies.reduce((sum, value) => sum + value, 0) + ' copies total';
      }
      toast(message, 'success');
      if (failedJobs.length) {
        toast('Some files failed: ' + failedJobs.map((job) => job.error || 'unknown error').join(', '), 'error');
      }

      if (!keepSelection) state.selection.clear();
      state.printBusy = false;
      setLoading(barButton, false);
      if (triggerButton && triggerButton !== barButton) setLoading(triggerButton, false);
      refreshSelectionVisuals();
      closeOverlay($('#optionsOverlay'));
      closeOverlay($('#previewOverlay'));
      openJobs();
      return true;
    } catch (err) {
      state.printBusy = false;
      setLoading(barButton, false);
      if (triggerButton && triggerButton !== barButton) setLoading(triggerButton, false);
      toast(err && err.detail ? err.detail : 'Could not send the print job.', 'error');
      return false;
    }
  }

  function printSelection() {
    if (!state.selection.size) return;
    const lines = Array.from(state.selection.values()).map((entry) => buildLine(entry.file, entry.copies));
    submitPrint(lines, null);
  }

  function printOne(key) {
    const file = findFile(key);
    if (!file || file.printable === false || state.printBusy) return;
    submitPrint([buildLine(file, 1)], null, { keepSelection: true });
  }

  /* ------------------------------------------------------------------------
     14. Merge / download
     ------------------------------------------------------------------------ */
  async function downloadMerged() {
    if (state.mergeBusy || !state.selection.size) return;
    state.mergeBusy = true;
    const button = $('#downloadBtn');
    setLoading(button, true, 'Merging…');
    try {
      const lines = Array.from(state.selection.values()).map((entry) => ({
        source: entry.file.source,
        remote_id: entry.file.remote_id
      }));
      let response;
      try {
        response = await fetch('/api/merge', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/pdf' },
          body: JSON.stringify({ lines: lines })
        });
      } catch (networkError) {
        throw new ApiError(0, 'network_error', 'Could not reach the Print Station service.');
      }
      if (!response.ok) {
        let detail = 'Could not merge the selected files.';
        try {
          const payload = await response.json();
          if (payload && payload.detail) detail = payload.detail;
        } catch (parseError) { /* keep fallback */ }
        throw new ApiError(response.status, 'merge_failed', detail);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'print-packet.pdf';
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      toast('Merged PDF downloaded.', 'success');
    } catch (err) {
      toast(err && err.detail ? err.detail : 'Could not merge the selected files.', 'error');
    } finally {
      state.mergeBusy = false;
      setLoading(button, false);
    }
  }

  /* ------------------------------------------------------------------------
     15. Options drawer
     ------------------------------------------------------------------------ */
  function openOptions(mode, key) {
    ensureOptions();
    state.optionsMode = mode === 'tile' && key ? 'tile' : 'selection';
    state.optionsKey = state.optionsMode === 'tile' ? key : null;
    state.optionsDraft = Object.assign({}, state.defaults.options);
    state.optionsCopies = state.optionsMode === 'tile' ? tileCopiesFor(key) : commonSelectionCopies();
    renderOptionsDrawer();
    openOverlay($('#optionsOverlay'));
  }

  function renderOptionsDrawer() {
    const fields = $('#optionsFields');
    if (!fields) return;
    const draft = state.optionsDraft || {};
    const available = CAP_KEYS.filter((key) => capOptions(key).length);
    const file = state.optionsMode === 'tile' ? findFile(state.optionsKey) : null;

    const title = $('#optionsTitle');
    if (title) title.textContent = file ? 'Options · ' + truncate(file.name || 'File', 42) : 'Print options';
    const subtitle = $('#optionsSub');
    if (subtitle) {
      if (file) subtitle.textContent = 'Applies to this file.';
      else if (state.selection.size) {
        subtitle.textContent = 'Applies to ' + state.selection.size + ' selected file'
          + (state.selection.size === 1 ? '' : 's') + '.';
      } else {
        subtitle.textContent = 'Finishing options for the selected printer.';
      }
    }

    let html = '<div class="option-grid">';
    html += '<label class="field"><span class="field-label">Copies</span>'
      + '<input type="number" id="optCopies" min="1" max="99" step="1" inputmode="numeric" value="'
      + clampCopies(state.optionsCopies) + '"></label>';
    available.forEach((key) => {
      html += '<label class="field"><span class="field-label">' + esc(CAP_LABELS[key] || key) + '</span>'
        + '<select data-opt="' + key + '">'
        + capOptions(key).map((item) =>
          '<option value="' + esc(item.value) + '"'
          + (String(item.value) === String(draft[key]) ? ' selected' : '') + '>'
          + esc(item.label || item.value) + '</option>'
        ).join('')
        + '</select></label>';
    });
    html += '</div>';
    if (!available.length) {
      html += '<p class="option-note">This printer does not expose extra finishing options. '
        + 'Copies and scale-to-fit are still available.</p>';
    }
    if (caps().collate === true) {
      html += '<p class="option-note">This printer collates multiple copies automatically.</p>';
    }
    html += '<label class="switch">'
      + '<input type="checkbox" id="optFit"' + (draft.fit !== false ? ' checked' : '') + '>'
      + '<span class="switch-track" aria-hidden="true"></span>'
      + '<span class="switch-text"><strong>Scale to fit</strong>'
      + '<small>Shrink pages larger than the chosen paper size.</small></span></label>';
    fields.innerHTML = html;

    const applyButton = $('#optionsApply');
    const printButton = $('#optionsPrint');
    if (applyButton) applyButton.textContent = state.optionsMode === 'tile' ? 'Add to selection' : 'Apply to selection';
    if (printButton) setIdleLabel(printButton, state.optionsMode === 'tile' ? 'Print this file' : 'Print now');
    renderOptionsSummary();
  }

  function renderOptionsSummary() {
    const el = $('#optionsSummary');
    if (!el) return;
    const parts = [clampCopies(state.optionsCopies) + ' copies'];
    const summary = optionsSummary(state.optionsDraft || {});
    if (summary) parts.push(summary);
    if (state.optionsMode === 'tile') {
      parts.push('1 file');
    } else if (state.selection.size) {
      parts.push(state.selection.size + ' file' + (state.selection.size === 1 ? '' : 's'));
    }
    el.textContent = parts.join(' · ');
  }

  function commitOptions() {
    const draft = state.optionsDraft || {};
    const next = { fit: draft.fit !== false };
    CAP_KEYS.forEach((key) => {
      if (capOptions(key).length) next[key] = draft[key];
    });
    state.defaults.options = next;
    state.defaults.copies = clampCopies(state.optionsCopies);
    writePref(PREF.options, next);
    writePref(PREF.copies, state.defaults.copies);

    if (state.optionsMode === 'tile' && state.optionsKey) {
      state.tileCopies[state.optionsKey] = state.defaults.copies;
    } else {
      state.selection.forEach((entry) => { entry.copies = state.defaults.copies; });
    }
    refreshBarOptions();
    refreshSelectionVisuals();
    $$('#grid .tile[data-key]').forEach((tile) => updateTileCopyControls(tile, tile.dataset.key));
  }

  function applyOptions() {
    const wasTile = state.optionsMode === 'tile';
    const key = state.optionsKey;
    commitOptions();
    if (wasTile && key) addSelection(key, state.defaults.copies, true);
    closeOverlay($('#optionsOverlay'));
    toast(wasTile ? 'Added to selection.' : 'Options applied to selection.', 'success');
  }

  function previewFromOptions() {
    let key = null;
    if (state.optionsMode === 'tile' && state.optionsKey) {
      key = state.optionsKey;
    } else if (state.selection.size) {
      key = state.selection.keys().next().value;
    }
    if (!key) {
      toast('Select a file to preview.', 'error');
      return;
    }
    openPreview(key);
  }

  function printFromOptions() {
    if (state.printBusy) return;
    commitOptions();
    if (state.optionsMode === 'tile' && state.optionsKey) {
      const file = findFile(state.optionsKey);
      if (!file) {
        toast('That file is no longer available.', 'error');
        return;
      }
      submitPrint([buildLine(file, state.defaults.copies)], $('#optionsPrint'), { keepSelection: true });
      return;
    }
    if (!state.selection.size) {
      toast('Select at least one file to print.', 'error');
      return;
    }
    const lines = Array.from(state.selection.values()).map((entry) =>
      buildLine(entry.file, state.defaults.copies)
    );
    submitPrint(lines, $('#optionsPrint'));
  }

  /* ------------------------------------------------------------------------
     16. Jobs drawer
     ------------------------------------------------------------------------ */
  function jobState(status) {
    const value = String(status || '').toLowerCase();
    return KNOWN_JOB_STATES.indexOf(value) !== -1 ? value : 'unknown';
  }

  function jobHTML(job) {
    const status = jobState(job.status);
    const lines = Array.isArray(job.lines) ? job.lines : [];
    const shown = lines.slice(0, 2);
    const more = lines.length - shown.length;
    const canCancel = ACTIVE_JOB_STATES.indexOf(status) !== -1;
    const copies = lines.reduce((sum, line) => sum + (Number(line.copies) || 0), 0);
    const parts = [];

    parts.push('<div class="job-head">'
      + '<span class="status-pill pill--' + status + '">' + esc(String(job.status || 'unknown').toLowerCase()) + '</span>'
      + '<span class="job-title">' + esc(job.name || 'Anonymous') + '</span>'
      + (job.id ? '<span class="job-id">#' + esc(job.id) + '</span>' : '')
      + '<span class="job-time" title="' + esc(fmtDateTime(job.created_at)) + '">' + esc(timeAgo(job.created_at)) + '</span>'
      + '</div>');

    if (lines.length) {
      parts.push('<div class="job-files">'
        + shown.map((line) =>
          '<div class="job-file"><span class="job-file-name">' + esc(line.name || 'File')
          + '</span><span class="job-file-copies">×' + esc(line.copies || 1) + '</span></div>'
        ).join('')
        + (more > 0 ? '<span class="job-more">+' + more + ' more file' + (more === 1 ? '' : 's') + '</span>' : '')
        + '</div>');
    }

    parts.push('<div class="job-meta">'
      + '<span>' + (job.pages ? esc(fmtCount(job.pages)) + ' pages' : '— pages') + '</span>'
      + (copies ? '<span>' + esc(copies) + ' copies</span>' : '')
      + (canCancel
        ? '<span class="job-actions"><button type="button" class="btn btn-danger" data-cancel-job="'
          + esc(job.id) + '">Cancel</button></span>'
        : '')
      + '</div>');

    if (job.error) parts.push('<div class="job-error">' + esc(job.error) + '</div>');
    return '<article class="job">' + parts.join('') + '</article>';
  }

  function renderJobs() {
    const host = $('#jobsList');
    if (!host) return;
    if (!state.jobs.length) {
      host.innerHTML = '<div class="drawer-empty"><p>No print jobs yet.</p>'
        + '<p class="drawer-sub">Jobs you send from this station appear here.</p></div>';
      return;
    }
    host.innerHTML = '<div class="jobs-list">' + state.jobs.map(jobHTML).join('') + '</div>';
  }

  function updateJobsBadge() {
    const active = state.jobs.filter((job) => ACTIVE_JOB_STATES.indexOf(jobState(job.status)) !== -1).length;
    const badge = $('#jobsBadge');
    const button = $('#jobsBtn');
    if (badge) {
      badge.textContent = String(active);
      badge.hidden = active === 0;
    }
    if (button) button.setAttribute('aria-label', active ? 'Jobs, ' + active + ' active' : 'Jobs');
  }

  async function loadJobs() {
    try {
      const data = await apiJSON('/api/jobs?limit=20');
      state.jobs = data && Array.isArray(data.jobs) ? data.jobs : [];
      updateJobsBadge();
      if (state.jobsOpen) renderJobs();
      return true;
    } catch (err) {
      updateJobsBadge();
      if (state.jobsOpen) {
        const host = $('#jobsList');
        if (host) {
          host.innerHTML = '<div class="jobs-error">Could not load jobs. '
            + esc(err && err.detail ? err.detail : 'Try again in a moment.') + '</div>';
        }
      }
      return false;
    }
  }

  function startJobsPolling() {
    stopJobsPolling();
    state.jobsTimer = setInterval(() => {
      if (!document.hidden) loadJobs();
    }, 4000);
  }

  function stopJobsPolling() {
    if (state.jobsTimer) {
      clearInterval(state.jobsTimer);
      state.jobsTimer = null;
    }
  }

  function openJobs() {
    const overlay = $('#jobsOverlay');
    if (!state.jobsOpen) {
      state.jobsOpen = true;
      renderJobs();
      openOverlay(overlay);
      startJobsPolling();
    }
    loadJobs();
  }

  async function cancelJob(id) {
    if (!id) return;
    try {
      await apiJSON('/api/jobs/' + encodeURIComponent(id) + '/cancel', { method: 'POST' });
      toast('Job canceled.', 'success');
      loadJobs();
    } catch (err) {
      toast(err && err.detail ? err.detail : 'Could not cancel the job.', 'error');
    }
  }

  /* ------------------------------------------------------------------------
     17. Share & preview
     ------------------------------------------------------------------------ */
  function renderShare() {
    const host = $('#shareBody');
    if (!host) return;
    const urls = (state.health && state.health.urls) || {};
    const lan = typeof urls.lan === 'string' && urls.lan ? urls.lan : location.origin;
    const bonjour = typeof urls.bonjour === 'string' && urls.bonjour ? urls.bonjour : '';
    const qrSrc = '/api/qr.png?url=' + encodeURIComponent(lan);
    const rows = [{ label: 'LAN address', url: lan }];
    if (bonjour) rows.push({ label: 'Bonjour address', url: bonjour });

    host.innerHTML = '<div class="share-note"><span aria-hidden="true">' + ICON.info + '</span>'
      + '<span>Anyone on the branch wifi can open this and print. No app or account needed.</span></div>'
      + '<div class="share-grid"><div class="share-rows">'
      + rows.map((row) =>
        '<div class="share-row"><label>' + esc(row.label) + '</label>'
        + '<div class="share-url"><code>' + esc(row.url) + '</code>'
        + '<button type="button" class="copy-btn" data-copy="' + esc(row.url) + '">Copy link</button></div></div>'
      ).join('')
      + '</div><div class="qr"><img src="' + esc(qrSrc) + '" alt="QR code for ' + esc(lan)
      + '" width="156" height="156" loading="lazy"><span>Scan to open</span></div></div>';
  }

  async function openShare() {
    openOverlay($('#shareOverlay'));
    const host = $('#shareBody');
    if (!state.health && host) {
      host.innerHTML = '<p class="drawer-empty">Loading share links…</p>';
    }
    if (!state.health) await loadHealth();
    renderShare();
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (err) { /* fall through to legacy path */ }
    try {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand('copy');
      area.remove();
      return ok;
    } catch (err) {
      return false;
    }
  }

  function openPreview(key) {
    const file = findFile(key);
    if (!file) return;
    state.previewKey = key;
    const title = $('#previewTitle');
    if (title) title.textContent = file.name || 'Preview';
    const meta = $('#previewMeta');
    if (meta) {
      const pieces = [];
      if (file.folder_path) pieces.push(file.folder_path);
      pieces.push(pageText(file));
      pieces.push(fmtBytes(file.size));
      meta.textContent = pieces.join(' · ');
      meta.title = pieces.join(' · ');
    }
    const frame = $('#previewFrame');
    const openLink = $('#previewOpen');
    if (file.download) {
      if (frame) frame.src = file.download;
      if (openLink) {
        openLink.href = file.download;
        openLink.hidden = false;
      }
    } else {
      if (frame) frame.removeAttribute('src');
      if (openLink) {
        openLink.href = '#';
        openLink.hidden = true;
      }
    }
    const printButton = $('#previewPrint');
    if (printButton) printButton.dataset.key = key;
    openOverlay($('#previewOverlay'));
  }

  /* ------------------------------------------------------------------------
     18. Overlays, sidebar, focus management
     ------------------------------------------------------------------------ */
  function syncOverlayBodyClass() {
    const anyOpen = $$('.overlay').some((overlay) => !overlay.hidden);
    document.body.classList.toggle('has-overlay', anyOpen);
  }

  function openOverlay(overlay) {
    if (!overlay || !overlay.hidden) return;
    state.lastFocus = document.activeElement;
    overlay.hidden = false;
    document.body.classList.add('has-overlay');
    const focusTarget = overlay.querySelector('[data-close]')
      || overlay.querySelector('button, input, select, a[href]');
    if (focusTarget) {
      setTimeout(() => { try { focusTarget.focus(); } catch (err) { /* noop */ } }, 30);
    }
  }

  function closeOverlay(overlay) {
    if (!overlay || overlay.hidden) return;
    overlay.hidden = true;
    if (overlay.id === 'jobsOverlay') {
      state.jobsOpen = false;
      stopJobsPolling();
    }
    if (overlay.id === 'previewOverlay') {
      const frame = $('#previewFrame');
      if (frame) frame.removeAttribute('src');
      state.previewKey = null;
    }
    syncOverlayBodyClass();
    const last = state.lastFocus;
    state.lastFocus = null;
    if (last && document.contains(last) && typeof last.focus === 'function') {
      try { last.focus(); } catch (err) { /* noop */ }
    }
  }

  function openSidebar() {
    const sidebar = $('#sidebar');
    if (!sidebar) return;
    sidebar.classList.add('is-open');
    const backdrop = $('#sidebarBackdrop');
    if (backdrop) {
      backdrop.hidden = false;
      requestAnimationFrame(() => backdrop.classList.add('is-open'));
    }
    const button = $('#foldersBtn');
    if (button) button.setAttribute('aria-expanded', 'true');
    document.body.classList.add('sidebar-open');
  }

  function closeSidebar() {
    const sidebar = $('#sidebar');
    if (!sidebar || !sidebar.classList.contains('is-open')) return;
    sidebar.classList.remove('is-open');
    const backdrop = $('#sidebarBackdrop');
    if (backdrop) {
      backdrop.classList.remove('is-open');
      setTimeout(() => {
        if (!backdrop.classList.contains('is-open')) backdrop.hidden = true;
      }, 220);
    }
    const button = $('#foldersBtn');
    if (button) button.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('sidebar-open');
  }

  function topOverlay() {
    const open = $$('.overlay').filter((overlay) => !overlay.hidden);
    return open.length ? open[open.length - 1] : null;
  }

  /* ------------------------------------------------------------------------
     19. Event wiring
     ------------------------------------------------------------------------ */
  function bindEvents() {
    const search = $('#searchInput');
    if (search) {
      search.value = state.filters.q;
      const runSearch = debounce(() => {
        const value = search.value.trim();
        if (value === state.filters.q) return;
        state.filters.q = value;
        loadLibrary();
      }, 250);
      search.addEventListener('input', runSearch);
      search.addEventListener('search', runSearch);
    }

    const nameInput = $('#nameInput');
    if (nameInput) {
      nameInput.value = state.name;
      nameInput.addEventListener('input', () => {
        state.name = nameInput.value.slice(0, 60);
        writePref(PREF.name, state.name);
      });
    }

    const shareButton = $('#shareBtn');
    if (shareButton) shareButton.addEventListener('click', openShare);

    const jobsButton = $('#jobsBtn');
    if (jobsButton) jobsButton.addEventListener('click', openJobs);

    const sourceTabs = $('#sourceTabs');
    if (sourceTabs) {
      sourceTabs.addEventListener('click', (event) => {
        const button = event.target.closest('[data-source]');
        if (!button) return;
        const source = button.dataset.source;
        if (source === state.filters.source) return;
        state.filters.source = source;
        state.filters.folder = '';
        closeSidebar();
        loadLibrary();
      });
    }

    const folderTree = $('#folderTree');
    if (folderTree) {
      folderTree.addEventListener('click', (event) => {
        const toggle = event.target.closest('[data-toggle-folder]');
        if (toggle) {
          const path = toggle.dataset.toggleFolder;
          if (state.expanded.has(path)) {
            state.expanded.delete(path);
            const prefix = path + ' / ';
            Array.from(state.expanded).forEach((item) => {
              if (item.indexOf(prefix) === 0) state.expanded.delete(item);
            });
          } else {
            state.expanded.add(path);
          }
          renderFolders();
          const fresh = Array.from(folderTree.querySelectorAll('[data-toggle-folder]'))
            .find((el) => el.dataset.toggleFolder === path);
          if (fresh) {
            try { fresh.focus({ preventScroll: true }); } catch (err) { fresh.focus(); }
          }
          return;
        }
        const label = event.target.closest('[data-folder]');
        if (!label) return;
        const folder = label.dataset.folder || '';
        if (folder === state.filters.folder) return;
        state.filters.folder = folder;
        closeSidebar();
        loadLibrary();
      });
    }

    const breadcrumb = $('#breadcrumb');
    if (breadcrumb) {
      breadcrumb.addEventListener('click', (event) => {
        const button = event.target.closest('[data-crumb]');
        if (!button) return;
        const path = button.dataset.crumb || '';
        if (path === state.filters.folder) return;
        state.filters.folder = path;
        loadLibrary();
      });
    }

    const tagFilters = $('#tagFilters');
    if (tagFilters) {
      tagFilters.addEventListener('click', (event) => {
        if (event.target.closest('[data-clear-tags]')) {
          state.filters.tags.clear();
          deriveTags(state.library.files);
          renderTagFilters();
          renderGrid();
          return;
        }
        const button = event.target.closest('[data-tag]');
        if (!button) return;
        const tag = button.dataset.tag;
        if (state.filters.tags.has(tag)) state.filters.tags.delete(tag);
        else state.filters.tags.add(tag);
        if (!state.filters.tags.size) deriveTags(state.library.files);
        renderTagFilters();
        renderGrid();
      });
    }

    const viewToggle = $('#viewToggle');
    if (viewToggle) {
      viewToggle.addEventListener('click', (event) => {
        const button = event.target.closest('[data-view]');
        if (!button) return;
        state.view = button.dataset.view === 'list' ? 'list' : 'grid';
        writePref(PREF.view, state.view);
        renderGrid();
        $$('#viewToggle .view-btn').forEach((item) => {
          item.setAttribute('aria-pressed', String(item.dataset.view === state.view));
        });
      });
    }

    const sortSelect = $('#sortSelect');
    if (sortSelect) {
      sortSelect.addEventListener('change', () => {
        state.filters.sort = sortSelect.value;
        writePref(PREF.sort, state.filters.sort);
        loadLibrary();
      });
    }

    const selectAllButton = $('#selectAllBtn');
    if (selectAllButton) selectAllButton.addEventListener('click', selectAllVisible);
    const clearButton = $('#clearSelBtn');
    if (clearButton) clearButton.addEventListener('click', () => clearSelection());

    const foldersButton = $('#foldersBtn');
    if (foldersButton) foldersButton.addEventListener('click', openSidebar);
    const sidebarClose = $('#sidebarClose');
    if (sidebarClose) sidebarClose.addEventListener('click', closeSidebar);
    const sidebarBackdrop = $('#sidebarBackdrop');
    if (sidebarBackdrop) sidebarBackdrop.addEventListener('click', closeSidebar);

    const grid = $('#grid');
    if (grid) {
      grid.addEventListener('click', (event) => {
        const tile = event.target.closest('.tile[data-key]');
        if (!tile) return;
        const key = tile.dataset.key;
        const actionTarget = event.target.closest('[data-act]');
        const action = actionTarget ? actionTarget.dataset.act : '';
        if (action === 'toggle') { toggleSelection(key); return; }
        if (action === 'add') { addSelection(key, tileCopiesFor(key)); return; }
        if (action === 'preview') { openPreview(key); return; }
        if (action === 'print1') { printOne(key); return; }
        if (action === 'tile-options') { openOptions('tile', key); return; }
        if (action === 'dec') {
          state.tileCopies[key] = clampCopies(tileCopiesFor(key) - 1);
          updateTileCopyControls(tile, key);
          return;
        }
        if (action === 'inc') {
          state.tileCopies[key] = clampCopies(tileCopiesFor(key) + 1);
          updateTileCopyControls(tile, key);
        }
      });

      grid.addEventListener('input', (event) => {
        const input = event.target.closest('[data-act="copies"]');
        if (!input) return;
        const tile = input.closest('.tile[data-key]');
        if (!tile) return;
        const value = parseInt(input.value, 10);
        if (Number.isFinite(value)) {
          state.tileCopies[tile.dataset.key] = clampCopies(value);
          updateTileCopyControls(tile, tile.dataset.key);
        }
      });

      grid.addEventListener('change', (event) => {
        const input = event.target.closest('[data-act="copies"]');
        if (!input) return;
        const tile = input.closest('.tile[data-key]');
        if (!tile) return;
        state.tileCopies[tile.dataset.key] = clampCopies(input.value);
        updateTileCopyControls(tile, tile.dataset.key);
      });

      grid.addEventListener('focusout', (event) => {
        const input = event.target.closest('[data-act="copies"]');
        if (!input) return;
        const tile = input.closest('.tile[data-key]');
        if (!tile) return;
        state.tileCopies[tile.dataset.key] = clampCopies(input.value);
        updateTileCopyControls(tile, tile.dataset.key);
      });

      // Hide broken thumbnail images so the colored PDF placeholder shows.
      document.addEventListener('error', (event) => {
        const target = event.target;
        if (!(target instanceof HTMLImageElement)) return;
        if (target.matches('.thumb img')) {
          target.classList.add('is-broken');
          return;
        }
        const qr = target.closest('.qr');
        if (qr) qr.classList.add('qr--broken');
      }, true);
    }

    const presets = $('#copyPresets');
    if (presets) {
      presets.addEventListener('click', (event) => {
        const button = event.target.closest('[data-copies]');
        if (button) setCopiesAll(button.dataset.copies);
      });
    }

    const customCopies = $('#selCopies');
    if (customCopies) {
      customCopies.addEventListener('change', () => setCopiesAll(customCopies.value));
    }

    const duplex = $('#selDuplex');
    if (duplex) duplex.addEventListener('change', () => updateDefaultOption('duplex', duplex.value));
    const staple = $('#selStaple');
    if (staple) staple.addEventListener('change', () => updateDefaultOption('staple', staple.value));

    const moreOptions = $('#moreOptionsBtn');
    if (moreOptions) moreOptions.addEventListener('click', () => openOptions('selection', null));

    const downloadButton = $('#downloadBtn');
    if (downloadButton) downloadButton.addEventListener('click', downloadMerged);

    const barClear = $('#barClearBtn');
    if (barClear) barClear.addEventListener('click', () => clearSelection());

    const printButton = $('#printBtn');
    if (printButton) printButton.addEventListener('click', printSelection);

    const optionsFields = $('#optionsFields');
    if (optionsFields) {
      optionsFields.addEventListener('change', (event) => {
        const select = event.target.closest('[data-opt]');
        if (select) {
          state.optionsDraft[select.dataset.opt] = select.value;
          renderOptionsSummary();
          return;
        }
        if (event.target.id === 'optFit') {
          state.optionsDraft.fit = event.target.checked;
          renderOptionsSummary();
        }
        if (event.target.id === 'optCopies') {
          state.optionsCopies = clampCopies(event.target.value);
          event.target.value = String(state.optionsCopies);
          renderOptionsSummary();
        }
      });
      optionsFields.addEventListener('input', (event) => {
        if (event.target.id !== 'optCopies') return;
        const value = parseInt(event.target.value, 10);
        if (Number.isFinite(value)) {
          state.optionsCopies = clampCopies(value);
          renderOptionsSummary();
        }
      });
    }

    const optionsPreview = $('#optionsPreview');
    if (optionsPreview) optionsPreview.addEventListener('click', previewFromOptions);
    const optionsApply = $('#optionsApply');
    if (optionsApply) optionsApply.addEventListener('click', applyOptions);
    const optionsPrint = $('#optionsPrint');
    if (optionsPrint) optionsPrint.addEventListener('click', printFromOptions);

    const previewPrint = $('#previewPrint');
    if (previewPrint) {
      previewPrint.addEventListener('click', () => {
        const key = previewPrint.dataset.key || state.previewKey;
        const file = key ? findFile(key) : null;
        if (file) submitPrint([buildLine(file, 1)], previewPrint, { keepSelection: true });
      });
    }

    const jobsRefresh = $('#jobsRefresh');
    if (jobsRefresh) jobsRefresh.addEventListener('click', () => loadJobs());

    const jobsList = $('#jobsList');
    if (jobsList) {
      jobsList.addEventListener('click', (event) => {
        const button = event.target.closest('[data-cancel-job]');
        if (button) cancelJob(button.dataset.cancelJob);
      });
    }

    const shareBody = $('#shareBody');
    if (shareBody) {
      shareBody.addEventListener('click', async (event) => {
        const button = event.target.closest('[data-copy]');
        if (!button) return;
        const ok = await copyText(button.dataset.copy || '');
        toast(ok ? 'Link copied.' : 'Could not copy — select the link manually.', ok ? 'success' : 'error');
      });
    }

    const banners = $('#banners');
    if (banners) {
      banners.addEventListener('click', async (event) => {
        const button = event.target.closest('[data-banner-action]');
        if (!button) return;
        const action = button.dataset.bannerAction;
        if (action === 'retry') {
          button.disabled = true;
          await bootstrap();
          button.disabled = false;
        } else if (action === 'sync') {
          button.disabled = true;
          try {
            await apiJSON('/api/sync', { method: 'POST' });
            toast('Sync started.', 'success');
            setTimeout(() => { loadHealth(); loadLibrary(); }, 1200);
          } catch (err) {
            toast(err && err.detail ? err.detail : 'Could not start a sync.', 'error');
          } finally {
            button.disabled = false;
          }
        }
      });
    }

    document.addEventListener('click', (event) => {
      const closeTrigger = event.target.closest('[data-close]');
      if (closeTrigger) {
        const overlay = closeTrigger.closest('.overlay');
        if (overlay) closeOverlay(overlay);
        return;
      }
      if (event.target.classList && event.target.classList.contains('overlay')) {
        closeOverlay(event.target);
      }
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        const overlay = topOverlay();
        if (overlay) {
          event.preventDefault();
          closeOverlay(overlay);
          return;
        }
        const sidebar = $('#sidebar');
        if (sidebar && sidebar.classList.contains('is-open')) {
          event.preventDefault();
          closeSidebar();
        }
      }
    });

    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Tab') return;
      const overlay = topOverlay();
      if (!overlay) return;
      const focusable = $$('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])', overlay)
        .filter((element) => element.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });

    const onResize = debounce(() => {
      if (window.innerWidth >= 1100) closeSidebar();
      updateHeaderHeight();
      updateSelectionHeight();
    }, 120);
    window.addEventListener('resize', onResize);
    if (typeof ResizeObserver !== 'undefined') {
      const topbar = $('#topbar');
      if (topbar) {
        const observer = new ResizeObserver(updateHeaderHeight);
        observer.observe(topbar);
      }
    }
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && state.jobsOpen) loadJobs();
    });

    setInterval(() => {
      if (!document.hidden) loadHealth();
    }, 30000);
  }

  /* ------------------------------------------------------------------------
     20. Boot
     ------------------------------------------------------------------------ */
  function init() {
    bindEvents();
    renderSourceTabs();
    renderBreadcrumb();
    renderFolders();
    renderTagFilters();
    renderGrid();
    renderSelectionBar();
    updateJobsBadge();
    updateHeaderHeight();
    updateSelectionHeight();
    bootstrap();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
