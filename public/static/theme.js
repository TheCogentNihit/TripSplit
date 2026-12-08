const themeMeta = document.querySelector('meta[name="theme-color"]');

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
      try {
        localStorage.setItem('tripsplit.theme', theme);
      } catch {
        // Keep the selection for the current page if storage is unavailable.
      }
    });
  }
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
});
