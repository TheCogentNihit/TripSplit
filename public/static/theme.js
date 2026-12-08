/**
 * Early theme initialization (runs before first paint) and theme toggle wiring.
 */

const themeMeta = document.querySelector('meta[name="theme-color"]');

/**
 * Apply the selected display theme and update the browser theme-color meta tag.
 * @param {'light' | 'dark'} theme
 */
function applyTheme(theme) {
  document.documentElement.dataset.displayTheme = theme;
  themeMeta?.setAttribute('content', theme === 'dark' ? '#171920' : '#faf9f5');
}

try {
  applyTheme(localStorage.getItem('tripsplit.theme') === 'dark' ? 'dark' : 'light');
} catch {
  applyTheme('light');
}

document.addEventListener('DOMContentLoaded', () => {
  for (const button of document.querySelectorAll('[data-theme]')) {
    const updateLabel = () => {
      button.textContent = document.documentElement.dataset.displayTheme === 'dark' ? 'Switch to light' : 'Switch to dark';
    };
    updateLabel();
    button.hidden = false;
    button.addEventListener('click', () => {
      const theme = document.documentElement.dataset.displayTheme === 'dark' ? 'light' : 'dark';
      applyTheme(theme);
      updateLabel();
      const status = document.querySelector('[data-live-status]') || document.querySelector('[data-profile-status]');
      if (status) {
        status.textContent = theme === 'dark' ? 'Dark theme enabled' : 'Light theme enabled';
      }
      try {
        localStorage.setItem('tripsplit.theme', theme);
      } catch {
        // Keep the selection for the current page if storage is unavailable.
      }
    });
  }
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
});
