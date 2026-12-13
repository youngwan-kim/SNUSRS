// Menu bar, log buttons and help window

const _menus = [...document.querySelectorAll('.menu')];

function _openMenu(menu) {
  _menus.forEach(m => m.classList.toggle('open', m === menu));
  menu?.querySelectorAll('[data-click]').forEach(item => {
    item.disabled = document.getElementById(item.dataset.click).disabled;
  });
}

_menus.forEach(menu => {
  menu.firstElementChild.addEventListener('click',
    () => _openMenu(menu.classList.contains('open') ? null : menu));
  // with one menu open, moving along the bar opens the others
  menu.addEventListener('mouseenter', () => { if (_menus.some(m => m.classList.contains('open'))) _openMenu(menu); });
});

document.querySelectorAll('.menu-items button').forEach(item => item.addEventListener('click', () => {
  _openMenu(null);
  if (item.dataset.page) document.querySelector(`nav a[data-page="${item.dataset.page}"]`).click();
  if (item.dataset.focus) document.getElementById(item.dataset.focus).focus();
  if (item.dataset.click) document.getElementById(item.dataset.click).click();
}));

document.addEventListener('click', e => { if (!e.target.closest('.menu')) _openMenu(null); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') _openMenu(null); });

// ── Log ──────────────────────────────────────────────────────────────────────

document.getElementById('log-clear-btn').addEventListener('click',
  () => document.getElementById('log-list').replaceChildren());     // this window only

// Saves the whole log of the server, also what was cleared from the screen
document.getElementById('log-save-btn').addEventListener('click', async () => {
  try {
    const entries = await apiGet('/api/log');
    const stamp = seconds => new Date(seconds * 1000).toLocaleString('sv-SE');   // 2026-12-31 23:59:59
    const text = entries.map(e => `${stamp(e.time)}  ${e.level.toUpperCase().padEnd(7)}  ${e.message}\n`).join('');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    link.download = `SNUSRS_log_${stamp(Date.now() / 1000).replace(/[- :]/g, '')}.txt`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  } catch (e) { toast('Cannot save the log: ' + e.message, 'err'); }
});

document.getElementById('help-btn').addEventListener('click',
  () => document.getElementById('help-dialog').showModal());
