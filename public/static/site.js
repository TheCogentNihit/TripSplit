const expense=document.querySelector('#expense-form');
if(expense){
  const time=expense.elements.when;
  const participantsByPeriod = [...expense.querySelectorAll('[name=participants]')].map(box =>
    [box, JSON.parse(box.dataset.periods)]
  );
  function participants(){
    const when = time.value.length === 16 ? time.value + ':00' : time.value;
    for (const [box, periods] of participantsByPeriod) {
      box.checked = periods.some(([joined, left]) => when >= joined && (!left || when < left));
    }
  }
  function exact(){
    for(const label of expense.querySelectorAll('.exact'))label.hidden=expense.elements.split.value!=='Exact';
  }
  participants();exact();time.addEventListener('change',participants);expense.elements.split.addEventListener('change',exact);
  if(location.hash==='#entry')document.querySelector('#entry').open=true;
}
const invite = document.querySelector('#invite');
if (invite) {
  invite.value = new URL(invite.dataset.path, window.location.origin).href;
  document.querySelector('[data-copy]').addEventListener('click', async (event) => {
    invite.select();
    try {
      await navigator.clipboard.writeText(invite.value);
      event.target.textContent = 'Copied';
    } catch {
      event.target.textContent = 'Select and copy the link above';
    }
  });
}
document.querySelector('[data-discover]')?.addEventListener('submit', (event) => {
  event.target.querySelector('[role=status]').textContent = 'Finding places…';
  // Keep the clicked quick-search value in the submitted form.
  if (event.submitter?.matches('[data-suggest]')) event.submitter.disabled = true;
});

const tripBuilder = document.querySelector('[data-trip-builder]');
if (tripBuilder) {
  const template = tripBuilder.elements.preset;
  const summary = tripBuilder.querySelector('[data-template-summary]');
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

if(expense){
  const preview=expense.querySelector('.split-preview');
  const scale=10**Number(expense.dataset.precision);
  const formatter=new Intl.NumberFormat(undefined,{style:'currency',currency:expense.dataset.currency});
  function previewShares(){
    const boxes=[...expense.querySelectorAll('[name=participants]:checked')].sort((a,b)=>a.value.localeCompare(b.value));
    const units=Math.round(Number(expense.elements.amount.value)*scale);
    if(!units||!boxes.length){preview.textContent='';return;}
    const lines=boxes.map((box,i)=>{
      const share=expense.elements.split.value==='Exact'
        ? Number(expense.elements.namedItem('exact_'+box.value).value)
        : (Math.floor(units/boxes.length)+(i<units%boxes.length?1:0))/scale;
      return box.parentElement.textContent.trim()+' '+formatter.format(share);
    });
    preview.textContent='Split preview · '+lines.join(' · ');
  }
  expense.addEventListener('input',previewShares);expense.addEventListener('change',previewShares);
}
