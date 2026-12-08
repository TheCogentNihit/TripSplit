/**
 * Shared workspace interactions: menu keyboard/click dismissal, clipboard copy,
 * discovery submission state, trip builder presets, live split previews,
 * background version polling, and category donut chart rendering.
 */

// ── Navigation menu & session cleanup ───────────────────────────────────────

const workspaceMenu = document.querySelector('.menu');
if (workspaceMenu) {
  const summary = workspaceMenu.querySelector('summary');
  document.addEventListener('click', (event) => {
    if (workspaceMenu.open && !workspaceMenu.contains(event.target)) {
      workspaceMenu.open = false;
    }
  });
  workspaceMenu.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && workspaceMenu.open) {
      workspaceMenu.open = false;
      summary?.focus();
    }
  });
}

document.addEventListener('submit', (event) => {
  const action = event.target?.getAttribute?.('action') || '';
  if (!action.endsWith('/auth/logout') && !action.endsWith('/switch-guest')) return;
  try {
    // Clear tab-scoped discovery caches so a signed-out or switched guest session cannot read prior trip data.
    for (let i = sessionStorage.length - 1; i >= 0; i--) {
      const key = sessionStorage.key(i);
      if (key?.startsWith('tripsplit.recommendations:')) sessionStorage.removeItem(key);
    }
  } catch {
    // Ignore storage errors when sessionStorage is unavailable.
  }
});

// ── Expense drawer & clipboard copy buttons ─────────────────────────────────

const expense = document.querySelector('#expense-form');
if (expense && location.hash === '#entry') expense.closest('details').open = true;
document.querySelector('.mobile-expense-action')?.addEventListener('click', () => {
  expense.closest('details').open = true;
});

const liveStatus = document.querySelector('[data-live-status]');
for (const button of document.querySelectorAll('[data-copy]')) {
  let resetTimer;
  button.addEventListener('click', async () => {
    const source = document.querySelector(button.dataset.copy);
    const value = source.value ?? source.textContent;
    const original = button.dataset.copyLabel || button.textContent;
    button.dataset.copyLabel = original;
    let feedback;
    try {
      await navigator.clipboard.writeText(value);
      feedback = 'Copied';
    } catch {
      if (source.matches('input, textarea')) {
        source.focus();
        source.select();
      } else {
        const range = document.createRange();
        range.selectNodeContents(source);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
      }
      feedback = 'Copy the selected text';
    }
    button.textContent = feedback;
    if (liveStatus) liveStatus.textContent = feedback;
    clearTimeout(resetTimer);
    resetTimer = setTimeout(() => {
      button.textContent = original;
      if (liveStatus) liveStatus.textContent = '';
    }, 1800);
  });
}

// ── Discover search submission ──────────────────────────────────────────────

document.querySelector('[data-discover]')?.addEventListener('submit', (event) => {
  event.target.querySelector('[role=status]').textContent = 'Finding places…';
  // Disable only [data-suggest] to prevent double submits; quick-search submitters carry
  // name="quick" and value, which browsers omit from the POST body if disabled before submit.
  if (event.submitter?.matches('[data-suggest]')) event.submitter.disabled = true;
});

// ── Trip preset builder ─────────────────────────────────────────────────────

const tripBuilder = document.querySelector('[data-trip-builder]');
if (tripBuilder) {
  const template = tripBuilder.elements.preset;
  const summary = tripBuilder.querySelector('[data-template-summary]');
  /**
   * Populate empty or previously templated trip fields from the chosen preset.
   */
  function applyTemplate() {
    const option = template.selectedOptions[0];
    for (const field of ['name', 'origin', 'destination']) {
      const input = tripBuilder.elements.namedItem(field);
      if (!input.value || input.value === input.dataset.templateValue) input.value = option.dataset[field] || '';
      input.dataset.templateValue = option.dataset[field] || '';
      input.required = !option.value;
    }
    tripBuilder.elements.start.required = !option.value;
    tripBuilder.elements.end.required = !option.value;
    summary.textContent = option.value
      ? option.dataset.stops + ' · ' + option.dataset.days + ' days suggested. You can edit the route after creating the trip.'
      : 'Templates fill in your route and travel modes. Add dates or use the suggested duration.';
  }
  template.addEventListener('change', applyTemplate);
  applyTemplate();
}

// ── Expense quick presets & dynamic split preview ───────────────────────────

const expenseQuick = document.querySelector('.expense-quick');
if (expense && expenseQuick) {
  expenseQuick.hidden = false;
  expenseQuick.addEventListener('click', (event) => {
    const button = event.target.closest('[data-expense-preset]');
    if (!button) return;
    expense.closest('details').open = true;
    expense.elements.title.value = button.dataset.title;
    expense.elements.category.value = button.dataset.category;
    expense.elements.fixed.checked = button.dataset.fixed === '1';
    expense.elements.amount.focus();
  });
}

if (location.hash === '#add-stop') {
  const addStop = document.getElementById('add-stop');
  if (addStop) addStop.open = true;
}


for (const form of document.querySelectorAll('.expense-form')) {
  const time = form.elements.when;
  const participants = [...form.querySelectorAll('[name=participants]')].map(box => ({
    box,
    exact: form.elements.namedItem('exact_' + box.value),
    weight: form.elements.namedItem('weight_' + box.value),
    periods: JSON.parse(box.dataset.periods),
  })).sort((a, b) => a.box.value.localeCompare(b.box.value));
  const preview = form.querySelector('.split-preview');
  const participantFields = form.querySelector('fieldset');
  const modeSelect = form.querySelector('select[name=split]');
  const overrideField = form.elements.override?.closest('label');
  const scale = 10 ** Number(form.dataset.precision);
  const formatter = new Intl.NumberFormat(undefined, {style: 'currency', currency: form.dataset.currency});

  /**
   * Check participants whose membership periods cover the expense timestamp.
   */
  function selectEligible() {
    // Match the server's inclusive join and exclusive departure boundaries.
    const when = time.value.length === 16 ? time.value + ':00' : time.value;
    for (const {box, periods} of participants) {
      box.checked = periods.some(([joined, left]) => when >= joined && (!left || when < left));
    }
  }

  /**
   * Recompute participant visibility and live minor-unit split preview amounts.
   */
  function refreshPreview() {
    const automatic = form.elements.audience.value === 'auto';
    const mode = automatic ? 'Equal' : modeSelect.value;
    const when = time.value.length === 16 ? time.value + ':00' : time.value;
    participantFields.hidden = automatic;
    modeSelect.disabled = automatic;
    // A disabled select is omitted from the submission.
    form.querySelector('[data-auto-split]').disabled = !automatic;
    if (overrideField) overrideField.hidden = automatic;
    for (const {box, exact, weight} of participants) {
      box.disabled = automatic;
      exact.disabled = exact.closest('label').hidden = !box.checked || mode !== 'Exact';
      weight.disabled = weight.closest('label').hidden = !box.checked || mode !== 'Shares';
    }
    let selected = automatic
      ? participants.filter(({periods}) => periods.some(([joined, left]) => when >= joined && (!left || when < left)))
      : participants.filter(({box}) => box.checked);
    if (automatic && !selected.length) selected = participants.filter(({box}) => box.value === form.elements.payer.value);
    const unitCount = Math.round(Number(form.elements.amount.value) * scale);
    if (!Number.isSafeInteger(unitCount) || unitCount <= 0 || !selected.length) {
      preview.textContent = '';
      return;
    }
    if (mode === 'Shares' && selected.some(({weight}) => !/^(?:[1-9][0-9]{0,3}|10000)$/.test(weight.value))) {
      preview.textContent = 'Enter a whole-number weight for each selected traveler.';
      return;
    }
    let shares;
    if (mode === 'Exact') {
      shares = selected.map(({exact}) => Math.round(Number(exact.value) * scale));
    } else {
      // Allocate in integer minor units using the same remainder order as the server.
      const units = BigInt(unitCount);
      const weights = selected.map(({weight}) => mode === 'Shares' ? BigInt(weight.value) : 1n);
      const totalWeight = weights.reduce((a, b) => a + b);
      const numerators = weights.map(weight => weight * units);
      shares = numerators.map(value => Number(value / totalWeight));
      const byRemainder = shares.map((_, index) => index).sort((a, b) => {
        const left = numerators[a] % totalWeight;
        const right = numerators[b] % totalWeight;
        return left === right ? a - b : left > right ? -1 : 1;
      });
      const left = unitCount - shares.reduce((a, b) => a + b);
      for (const index of byRemainder.slice(0, left)) shares[index]++;
    }
    preview.textContent = 'Split preview · ' + selected.map(({box}, index) =>
      box.parentElement.textContent.trim() + ' ' + formatter.format(shares[index] / scale)
    ).join(' · ');
  }
  if (form.dataset.editExpense === '0') selectEligible();
  time.addEventListener('change', () => {
    if (form.dataset.editExpense === '0') selectEligible();
    refreshPreview();
  });
  form.addEventListener('input', refreshPreview);
  form.addEventListener('change', refreshPreview);
  refreshPreview();
}

// ── Live workspace sync polling ─────────────────────────────────────────────

const workspace = document.querySelector('[data-sync-url]');
if (workspace) {
  let dirty = false;
  let checking = false;
  let timer;
  const notice = workspace.querySelector('[data-sync-notice]');
  const summaryView = ['Overview', 'Settlement', 'Activity'].includes(workspace.dataset.tripSection);
  // A new trip version can refresh a summary automatically, while edits stay on screen.
  workspace.addEventListener('input', (event) => {
    if (event.target.form) dirty = true;
  });
  workspace.addEventListener('submit', () => { dirty = true; });
  notice.querySelector('button').addEventListener('click', () => location.reload());
  /**
   * Poll the trip version endpoint and reload or surface a refresh notice on change.
   */
  async function checkTrip() {
    if (document.hidden || checking) return;
    checking = true;
    try {
      const response = await fetch(workspace.dataset.syncUrl, {cache: 'no-store'});
      if (!response.ok) return;
      const state = await response.json();
      if (state.version === Number(workspace.dataset.tripVersion)) return;
      clearInterval(timer);
      if (summaryView && !dirty && !workspace.querySelector('details[open]') && !workspace.contains(document.activeElement)) {
        location.reload();
      } else {
        notice.hidden = false;
      }
    } catch {
      // Keep the trip visible during temporary connection loss.
    } finally {
      checking = false;
    }
  }
  /**
   * Start or pause version polling based on tab visibility and notice state.
   */
  function schedulePolling() {
    clearInterval(timer);
    if (!document.hidden && notice.hidden) timer = setInterval(checkTrip, 5000);
  }
  document.addEventListener('visibilitychange', schedulePolling);
  schedulePolling();
}

// ── Category breakdown donut chart ──────────────────────────────────────────

const donut = document.querySelector('[data-category-chart]');
if (donut) {
  const chart = JSON.parse(donut.dataset.categoryChart);
  const palette = ['#294ac1', '#d45139', '#608739', '#b78306', '#a45079', '#62667e'];
  const ctx = donut.getContext('2d');
  const total = chart.reduce((sum, item) => sum + item.amount, 0);
  if (ctx && total) {
    donut.hidden = false;
    const center = donut.width / 2;
    const startAngle = -Math.PI / 2;
    /**
     * Draw category arcs up to the normalized animation progress [0, 1].
     * @param {number} progress
     */
    function drawChart(progress) {
      ctx.clearRect(0, 0, donut.width, donut.height);
      let angle = startAngle;
      for (const [index, item] of chart.entries()) {
        const end = angle + item.amount / total * 2 * Math.PI * progress;
        ctx.beginPath();
        ctx.strokeStyle = palette[index % palette.length];
        ctx.lineWidth = 21;
        ctx.arc(center, center, center - 16, angle, end);
        ctx.stroke();
        angle = end;
      }
    }
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) drawChart(1);
    else {
      const start = performance.now();
      /**
       * Step the donut chart sweep animation frame-by-frame.
       * @param {number} now
       */
      function animate(now) {
        const progress = Math.min(1, (now - start) / 450);
        drawChart(progress);
        if (progress < 1) requestAnimationFrame(animate);
      }
      requestAnimationFrame(animate);
    }
  }
}
