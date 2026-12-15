/* Light / dark theme toggle, shared by the print station and admin pages. */
(function () {
  'use strict';
  const KEY = 'ps.theme';
  const root = document.documentElement;
  const media = window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: dark)')
    : null;
  let stored = null;
  try {
    stored = localStorage.getItem(KEY);
  } catch (err) {
    stored = null;
  }
  if (stored !== 'light' && stored !== 'dark') stored = null;

  function currentTheme() {
    return stored || (media && media.matches ? 'dark' : 'light');
  }

  function apply() {
    const theme = currentTheme();
    root.setAttribute('data-theme', theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#09111e' : '#0c2d6b');
    const button = document.getElementById('themeToggle');
    if (button) {
      const dark = theme === 'dark';
      const label = dark ? 'Switch to light mode' : 'Switch to dark mode';
      button.setAttribute('aria-label', label);
      button.setAttribute('title', label);
      button.setAttribute('aria-pressed', String(dark));
    }
  }

  function toggle() {
    stored = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    try {
      localStorage.setItem(KEY, stored);
    } catch (err) { /* private mode */ }
    apply();
  }

  function wire() {
    apply();
    const button = document.getElementById('themeToggle');
    if (button) button.addEventListener('click', toggle);
  }

  apply();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
  if (media) {
    const onChange = function () {
      if (!stored) apply();
    };
    if (media.addEventListener) media.addEventListener('change', onChange);
    else if (media.addListener) media.addListener(onChange);
  }
})();
