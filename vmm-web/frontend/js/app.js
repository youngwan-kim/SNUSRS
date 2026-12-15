// Central app state and routing
window.App = {
  config: null,       // local, editable copy of the server's active configuration
  configFile: null,   // filename
  revision: 0,        // server revision the local copy is based on
  state: null,        // last state sent by the server (see backend/core/state.py)
  acqRunning: false,
};

// ── Plot style: white, with a box around the axes, as in ROOT ─────────────────
const _PLOT_AXIS = {
  gridcolor: '#e4e4e4', zeroline: false, showline: true, mirror: true,
  linecolor: '#000', ticks: 'inside', ticklen: 4, tickcolor: '#000',
};
const PLOT_LAYOUT = {
  paper_bgcolor: '#fff', plot_bgcolor: '#fff',
  font: { color: '#000', size: 11, family: 'DejaVu Sans, Tahoma, Arial, sans-serif' },
  margin: { l: 50, r: 14, t: 12, b: 38 },
  xaxis: _PLOT_AXIS, yaxis: _PLOT_AXIS,
};
// Plotly writes into the objects it is given, so nobody may change the shared ones
Object.freeze(_PLOT_AXIS);
Object.freeze(PLOT_LAYOUT);
const PLOT_COLORS = ['#0033cc','#cc0000','#008800','#cc6600','#8800aa','#008b8b','#8b5a2b','#d0207a',
                     '#5577ee','#ee6655','#55aa55','#ddaa00','#bb77dd','#44bbbb','#777777','#000000'];

// ── Navigation ──────────────────────────────────────────────────────────────
function navigate(pageId) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('nav a').forEach(a => a.classList.remove('active'));
  const page = document.getElementById('page-' + pageId);
  if (page) page.classList.add('active');
  const link = document.querySelector(`nav a[data-page="${pageId}"]`);
  if (link) link.classList.add('active');
  window.dispatchEvent(new Event('resize'));    // plots follow the size of their page
}

document.querySelectorAll('nav a[data-page]').forEach(a => {
  a.addEventListener('click', e => {
    e.preventDefault();
    navigate(a.dataset.page);
    if (a.dataset.page === 'chmap')  renderChMap();
    if (a.dataset.page === 'calib') renderCalib();
    if (a.dataset.page === 'runs') loadRuns();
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
async function apiRequest(method, path, body) {
  const r = await fetch(path, {
    method,
    headers: {
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(App.control ? { 'X-Control-Token': App.control.token } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (r.ok) return r.json();
  let message = `${r.status} ${r.statusText}`;
  try {
    const { detail } = await r.json();
    if (Array.isArray(detail)) message = detail.map(d => d.msg.replace(/^Value error, /, '')).join('; ');
    else if (detail) message = typeof detail === 'string' ? detail : JSON.stringify(detail);
  } catch (e) { /* not JSON: keep the status text */ }
  throw new Error(message);
}
const apiGet  = path => apiRequest('GET', path);
const apiPost = (path, body) => apiRequest('POST', path, body);
const apiPut  = (path, body) => apiRequest('PUT', path, body);
window.apiGet = apiGet;
window.apiPost = apiPost;

// ── Active configuration ─────────────────────────────────────────────────────
// The server holds the configuration that is sent to the hardware. Edits are made on a local copy
// and uploaded by syncConfig() before every command that uses them.

let _syncedJson = 'null';

function _adoptConfig({ config, name, revision }) {
  App.config = config;
  App.configFile = name;
  App.revision = revision;
  _syncedJson = JSON.stringify(config);
  _migrateGlobals();
  onConfigReplaced();
}

const configEdited = () => JSON.stringify(App.config) !== _syncedJson;

async function syncConfig() {
  if (!App.config) throw new Error('Load a configuration first');
  const json = JSON.stringify(App.config);
  if (json === _syncedJson) return;
  await ownConfigChange(async () => {
    const r = await apiPut('/api/config/active',
      { config: App.config, name: App.configFile, base_revision: App.revision });
    App.revision = r.revision;
    _syncedJson = json;
  });
}

// While this client changes the configuration itself, a new revision is not someone else's change.
let _ownChanges = 0;
async function ownConfigChange(action) {
  _ownChanges++;
  try { return await action(); }
  finally {
    _ownChanges--;
    if (App.state) _followRevision();
  }
}

// ── Server state and log ─────────────────────────────────────────────────────

let _lastLogId = 0;
let _firstState = true;

function connectState() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${proto}://${location.host}/api/ws`);
  const pill = document.getElementById('conn-status');
  ws.onopen = () => {
    pill.textContent = 'connected'; pill.className = 'status-pill ok';
    _lastLogId = 0;
    _firstState = true;
    document.getElementById('log-list').replaceChildren();
  };
  ws.onmessage = e => {
    const { state, log } = JSON.parse(e.data);
    log.forEach(_appendLog);
    _applyState(state);
  };
  ws.onclose = () => {
    pill.textContent = 'server not reachable'; pill.className = 'status-pill err';
    setTimeout(connectState, 2000);
  };
}

function _appendLog(entry) {
  if (entry.id <= _lastLogId) return;
  _lastLogId = entry.id;
  const list = document.getElementById('log-list');
  const atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 20;
  const line = document.createElement('div');
  line.className = 'log-' + entry.level;
  line.textContent = `${new Date(entry.time * 1000).toLocaleTimeString('en-GB')}  ${entry.message}`;
  list.appendChild(line);
  while (list.childElementCount > 2000) list.firstChild.remove();
  if (atEnd) list.scrollTop = list.scrollHeight;
}

function _applyState(state) {
  App.state = state;
  renderState(state);
  if (_firstState) {
    _firstState = false;
    initControl();
  }
  _followRevision();
}

let _warnedRevision = null;

// Take over a configuration activated by another client, unless there are local edits
async function _followRevision() {
  const revision = App.state.revision;
  if (_ownChanges || revision === 0 || revision === App.revision) return;
  // After our own change the last state can still be the older one. After a server restart the
  // revision counts from 1 again, so it is checked against the server rather than compared here.
  if (App.config && configEdited()) {
    if (_warnedRevision !== revision) {
      _warnedRevision = revision;
      toast('The configuration was changed by another client. Reload it to continue editing.', 'err');
    }
    return;
  }
  _ownChanges++;
  try {
    const active = await apiGet('/api/config/active');
    if (active.revision !== App.revision) _adoptConfig(active);
  } catch (e) {
    toast('Cannot load the active configuration: ' + e.message, 'err');
  } finally { _ownChanges--; }
}

window.addEventListener('load', connectState);

// ── Default page ─────────────────────────────────────────────────────────────
navigate('run');
