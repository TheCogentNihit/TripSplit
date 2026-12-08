/**
 * Landing page choreography: animated tile board, hover/keyboard menu,
 * modal auth transitions, custom pointer cursor, and session cleanup on sign-out.
 */

const board = document.querySelector('.landing-board');
const tiles = document.querySelector('.landing-tiles');
const menu = document.querySelector('.landing-menu');
const logo = menu.querySelector('summary');
const motionButton = menu.querySelector('.landing-motion');
const login = document.querySelector('.landing-login');
const curtain = document.querySelector('.landing-transition');
const cursor = document.querySelector('.landing-cursor');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const finePointer = matchMedia('(hover: hover) and (pointer: fine)');
const easing = 'cubic-bezier(.22, 1, .36, 1)';
const fullScreen = 'inset(0px 0px 0px 0px round 0px)';
const frameInterval = Number(tiles.dataset.frameInterval);

let frame = 0;
let timer;
let paused = tiles.dataset.autoplay === 'false';
let logoRotation = 0;
let activeTile = null;
let moving = false;
let sourceLink;
let loginOpen = Boolean(login?.open);

/**
 * Advance the landing tile frame loop while the board is idle and visible.
 */
function runLoop() {
  clearTimeout(timer);
  // Keep moving tiles still while a visitor targets them or opens the sign-in form.
  if (paused || reducedMotion.matches || board.matches(':hover, :focus-within') ||
      loginOpen || moving || document.hidden) return;

  function nextFrame() {
    frame = (frame + 1) % 4;
    tiles.dataset.frame = frame;
    timer = setTimeout(nextFrame, frameInterval);
  }
  timer = setTimeout(nextFrame, 200);
}

['pointerenter', 'pointerleave', 'focusin', 'focusout'].forEach((event) => {
  board.addEventListener(event, () => requestAnimationFrame(runLoop));
});
reducedMotion.addEventListener('change', runLoop);
document.addEventListener('visibilitychange', runLoop);

motionButton.hidden = false;
motionButton.setAttribute('aria-pressed', String(paused));
motionButton.addEventListener('click', () => {
  paused = !paused;
  motionButton.textContent = paused ? 'Play animation' : 'Pause animation';
  motionButton.setAttribute('aria-pressed', String(paused));
  runLoop();
});

menu.addEventListener('pointerenter', () => {
  if (finePointer.matches) menu.open = true;
});
menu.addEventListener('pointerleave', () => {
  if (finePointer.matches && !menu.matches(':focus-within')) menu.open = false;
});
menu.addEventListener('focusout', (event) => {
  if (!menu.contains(event.relatedTarget) && !menu.matches(':hover')) menu.open = false;
});
logo.addEventListener('click', (event) => {
  // On hover-capable pointers, pointerenter already opened the menu; ignore pointer clicks (event.detail > 0)
  // so <details> doesn't immediately toggle shut, while preserving keyboard Enter/Space (event.detail === 0).
  if (finePointer.matches && event.detail && menu.open) event.preventDefault();
  if (!reducedMotion.matches) {
    logo.animate(
      [{ transform: `rotate(${logoRotation}deg)` }, { transform: `rotate(${logoRotation + 360}deg)` }],
      { duration: 800, easing },
    );
    logoRotation += 360;
  }
});
document.addEventListener('click', (event) => {
  if (!menu.contains(event.target)) menu.open = false;
});
menu.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    menu.open = false;
    logo.focus();
  }
});

/**
 * Compute an inset() clip-path matching a tile's current viewport rect.
 * @param {Element} tile
 * @returns {string}
 */
function tileShape(tile) {
  const rect = tile.getBoundingClientRect();
  return `inset(${rect.top}px ${innerWidth - rect.right}px ${innerHeight - rect.bottom}px ${rect.left}px round 20px)`;
}

/**
 * Copy a tile's CSS accent color variable onto an overlay element.
 * @param {HTMLElement} node
 * @param {Element} tile
 */
function cover(node, tile) {
  node.style.setProperty('--tile', getComputedStyle(tile).getPropertyValue('--tile'));
}

/**
 * Open the login dialog, animating from the clicked tile when motion is enabled.
 * @param {HTMLAnchorElement} link
 */
function openLogin(link) {
  const form = login.querySelector('form');
  const tile = link.classList.contains('landing-tile') ? link : null;
  form.elements.section.value = link.dataset.section || '';
  // Remember the opener so keyboard focus can return there when the dialog closes.
  sourceLink = link;
  activeTile = tile;
  if (tile) cover(login, tile);
  else login.style.removeProperty('--tile');
  menu.open = false;
  login.showModal();
  loginOpen = true;
  clearCursor();
  runLoop();

  if (reducedMotion.matches) return;
  if (tile) {
    login.animate([{ clipPath: tileShape(tile) }, { clipPath: fullScreen }], { duration: 850, easing });
  } else {
    login.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 600, easing });
  }
  login.querySelector('.login-card').animate(
    [{ opacity: 0, transform: 'translateY(20px)' }, { opacity: 1, transform: 'none' }],
    { duration: 600, delay: tile ? 500 : 200, easing, fill: 'backwards' },
  );
}

/**
 * Close the login dialog and return focus to its triggering link or menu summary.
 */
function closeLogin() {
  if (!sourceLink) {
    location.assign(login.querySelector('.login-close').href);
    return;
  }
  if (moving) return;
  const finish = () => {
    login.close();
    const focusTarget = menu.contains(sourceLink) ? logo : sourceLink;
    focusTarget.focus({ preventScroll: true });
    sourceLink = null;
    activeTile = null;
    loginOpen = false;
    moving = false;
    runLoop();
  };
  if (reducedMotion.matches) {
    finish();
    return;
  }
  moving = true;
  const frames = activeTile
    ? [{ clipPath: fullScreen }, { clipPath: tileShape(activeTile) }]
    : [{ opacity: 1 }, { opacity: 0 }];
  login.animate(frames, { duration: activeTile ? 700 : 600, easing }).finished.then(finish, finish);
}

if (login) {
  if (login.open) {
    login.removeAttribute('open');
    login.showModal();
  }
  login.querySelector('.login-close').addEventListener('click', (event) => {
    if (!sourceLink) return;
    event.preventDefault();
    closeLogin();
  });
  login.addEventListener('cancel', (event) => {
    event.preventDefault();
    closeLogin();
  });
  for (const button of login.querySelectorAll('[data-username]')) {
    button.hidden = false;
    button.addEventListener('click', () => {
      const form = login.querySelector('form');
      form.elements.username.value = button.dataset.username;
      form.elements.password.value = button.dataset.password;
      form.querySelector('[type="submit"]').focus();
    });
  }
}

document.addEventListener('click', (event) => {
  const link = event.target.closest('a[data-login], .landing-tile[href]');
  if (!link || event.defaultPrevented || event.button || event.ctrlKey ||
      event.altKey || event.metaKey || event.shiftKey) return;
  if (link.hasAttribute('data-login') && login?.showModal) {
    event.preventDefault();
    if (!loginOpen) openLogin(link);
  } else if (!reducedMotion.matches && link.classList.contains('landing-tile')) {
    event.preventDefault();
    if (moving) return;
    moving = true;
    runLoop();
    clearCursor();
    cover(curtain, link);
    curtain.hidden = false;
    const navigate = () => location.assign(link.href);
    curtain.animate(
      [{ clipPath: tileShape(link) }, { clipPath: fullScreen }], { duration: 850, easing },
    ).finished.then(navigate, navigate);
  }
});
window.addEventListener('pageshow', () => {
  // Browsers can restore the page without rerunning this script when navigating Back.
  curtain.hidden = true;
  moving = false;
  runLoop();
});

let cursorX = 0;
let cursorY = 0;
let cursorFrame;
const cursorLabel = cursor.firstElementChild;

/**
 * Hide the floating custom cursor label.
 */
function clearCursor() {
  cursor.classList.remove('is-visible');
}

document.addEventListener('submit', (event) => {
  const action = event.target?.getAttribute?.('action') || '';
  if (!action.endsWith('/auth/logout') && !action.endsWith('/switch-guest')) return;
  try {
    // Clear tab-scoped discovery caches so a signed-out or switched session cannot read prior trip data.
    for (let i = sessionStorage.length - 1; i >= 0; i--) {
      const key = sessionStorage.key(i);
      if (key?.startsWith('tripsplit.recommendations:')) sessionStorage.removeItem(key);
    }
  } catch {
    // Ignore storage errors when sessionStorage is unavailable.
  }
});

document.addEventListener('pointermove', (event) => {
  if (event.pointerType !== 'mouse' || !finePointer.matches || reducedMotion.matches) return;
  document.body.classList.add('cursor-ready');
  const label = loginOpen || moving ? '' : event.target.closest('[data-cursor]')?.dataset.cursor;
  if (!label) {
    clearCursor();
    return;
  }
  if (!cursor.classList.contains('is-visible')) {
    cursorX = event.clientX;
    cursorY = event.clientY;
  }
  cursorLabel.textContent = label;
  cursor.classList.toggle('is-solid', label !== 'View');
  cursor.classList.add('is-visible');
  cancelAnimationFrame(cursorFrame);
  const { clientX, clientY } = event;
  function follow() {
    cursorX += (clientX - cursorX) * .28;
    cursorY += (clientY - cursorY) * .28;
    cursor.style.transform = `translate(${cursorX}px, ${cursorY}px)`;
    if (Math.abs(clientX - cursorX) + Math.abs(clientY - cursorY) > .5) {
      cursorFrame = requestAnimationFrame(follow);
    }
  }
  follow();
});
document.documentElement.addEventListener('pointerleave', clearCursor);
runLoop();
