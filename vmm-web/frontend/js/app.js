// Central app state and routing
window.App = {
  config: null,       // currently loaded config object
  configFile: null,   // filename
  acqRunning: false,
};

// ── Navigation ──────────────────────────────────────────────────────────────
function navigate(pageId) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('nav a').forEach(a => a.classList.remove('active'));
  const page = document.getElementById('page-' + pageId);
  if (page) page.classList.add('active');
  const link = document.querySelector(`nav a[data-page="${pageId}"]`);
  if (link) link.classList.add('active');
}

document.querySelectorAll('nav a[data-page]').forEach(a => {
  a.addEventListener('click', e => {
    e.preventDefault();
    navigate(a.dataset.page);
    if (a.dataset.page === 'chmap')  renderChMap();
    if (a.dataset.page === 'calib') renderCalib();
  });
});

// ── Toast notifications ──────────────────────────────────────────────────────
let toastTimer = null;
function toast(msg, type = 'ok') {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = 'show ' + type;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.className = '', 3000);
}
window.toast = toast;

// ── API helpers ──────────────────────────────────────────────────────────────
async function apiGet(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
async function apiPost(path, body) {
  const r = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
window.apiGet = apiGet;
window.apiPost = apiPost;

// ── Default page ─────────────────────────────────────────────────────────────
navigate('config');
