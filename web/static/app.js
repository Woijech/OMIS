document.querySelectorAll('[data-autosubmit]').forEach(control => {
  control.addEventListener('change', () => control.form.requestSubmit());
});

const dialog = document.querySelector('[role=dialog]');
if (dialog) {
  const backdrop = dialog.closest('.modal-backdrop');
  for (let node = backdrop; node && node !== document.body; node = node.parentElement) {
    for (const sibling of node.parentElement.children) {
      if (sibling !== node) sibling.inert = true;
    }
  }
  (dialog.querySelector('[aria-invalid=true]:enabled') || dialog).focus();
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Escape') dialog.querySelector('[data-dismiss]')?.click();
    if (event.key !== 'Tab') return;
    const focusable = [...dialog.querySelectorAll('a[href], button:enabled, input:enabled, select:enabled')];
    const edge = focusable[event.shiftKey ? 0 : focusable.length - 1];
    if (document.activeElement === edge) {
      event.preventDefault();
      focusable[event.shiftKey ? focusable.length - 1 : 0]?.focus();
    }
  });
}

const readingForm = document.querySelector('.reading-fields');
if (readingForm) {
  const { meterId, dayValue, nightValue } = readingForm.elements;
  function showMeter(resetValues) {
    const { electric, day, night } = meterId.selectedOptions[0].dataset;
    const twoZones = electric === '1';
    dayValue.placeholder = day;
    dayValue.closest('label').querySelector('span').textContent = twoZones ? 'День (T1)' : 'Текущее показание';
    nightValue.placeholder = night;
    nightValue.disabled = !twoZones;
    nightValue.required = twoZones;
    nightValue.closest('label').hidden = !twoZones;
    if (resetValues) {
      dayValue.value = '';
      for (const field of [dayValue, nightValue]) field.removeAttribute('aria-invalid');
    }
    if (resetValues || !twoZones) nightValue.value = '';
  }
  meterId.addEventListener('change', () => showMeter(true));
  showMeter(false);
}

const catalog = document.querySelector('#appliance-catalog');
if (catalog) {
  const { name, power } = catalog.closest('form').elements;
  name.addEventListener('change', () => {
    const match = [...catalog.options].find(option => option.value === name.value);
    if (match) power.value = match.dataset.power;
  });
}

const tariffForm = document.querySelector('.modal form[action^="/admin/tariffs/"]');
if (tariffForm) {
  const { energyType, nightRate } = tariffForm.elements;
  function showRate() {
    nightRate.disabled = energyType.value !== 'ELECTRICITY';
    nightRate.closest('label').hidden = nightRate.disabled;
  }
  energyType.addEventListener('change', showRate);
  showRate();
}
