// Small helpers for all pages (no external libraries).
(function () {
  // Solar date pickers: keep the "day" list valid for the chosen month/year.
  document.querySelectorAll('.solar-picker').forEach(function (picker) {
    var year = picker.querySelector('[name$="_year"]');
    var month = picker.querySelector('[name$="_month"]');
    var day = picker.querySelector('[name$="_day"]');
    if (!year || !month || !day) return;
    var leaps = (picker.dataset.leap || '').split(',');
    function update() {
      var m = Number(month.value), y = String(year.value);
      var max = m <= 6 ? 31 : (m <= 11 ? 30 : (leaps.indexOf(y) >= 0 ? 30 : 29));
      var wanted = Math.min(Number(day.value) || 1, max);
      day.innerHTML = '';
      for (var n = 1; n <= max; n++) {
        var option = document.createElement('option');
        option.value = n; option.textContent = n;
        day.appendChild(option);
      }
      day.value = String(wanted);
    }
    year.addEventListener('change', update);
    month.addEventListener('change', update);
  });

  // Pages marked data-autorefresh="seconds" reload themselves (unless someone is typing).
  var auto = document.querySelector('[data-autorefresh]');
  if (auto) {
    setTimeout(function () {
      var tag = document.activeElement && document.activeElement.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      window.location.reload();
    }, Number(auto.dataset.autorefresh) * 1000);
  }

  // Forms with data-confirm ask before submitting.
  document.querySelectorAll('form[data-confirm]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });
})();

// Buttons marked data-print open the browser's print dialog.
document.querySelectorAll('[data-print]').forEach(function (button) {
  button.addEventListener('click', function () { window.print(); });
});
