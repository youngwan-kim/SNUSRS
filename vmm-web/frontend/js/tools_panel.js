// Processing settings, command log, status feeds and the keep-awake note in the status line

function renderTools(state, enable) {
  enable('proc-settings-btn', true);
  enable('proc-save', hasControl());
  enable('cmdlog-btn', true);
  enable('feeds-btn', true);
  const awake = state.keep_awake, el = document.getElementById('status-awake');
  el.textContent = !awake?.held ? '' : awake.problem ? 'PC may go to sleep!' : 'PC kept awake';
  el.title = awake?.problem ? `Cannot keep the PC awake: ${awake.problem}` : awake?.method ? `with ${awake.method}` : '';
  el.classList.toggle('error', !!awake?.held && !!awake.problem);
}

// ── Processing (convertFile) ─────────────────────────────────────────────────

document.getElementById('proc-settings-btn').addEventListener('click', () => {
  const p = App.state?.processing;
  if (!p) return;
  document.getElementById('proc-enabled').checked = p.enabled;
  document.getElementById('proc-args').value = p.arguments;
  const program = document.getElementById('proc-program');
  program.textContent = p.program ?? `${p.wanted} — not found on the DAQ PC`;
  program.classList.toggle('error', !p.program);
  document.getElementById('proc-save').title = hasControl() ? '' : 'Take control to change the settings';
  document.getElementById('proc-dialog').showModal();
});

document.getElementById('proc-dialog').addEventListener('close', async () => {
  if (document.getElementById('proc-dialog').returnValue !== 'ok') return;
  const settings = { enabled: document.getElementById('proc-enabled').checked,
                     arguments: document.getElementById('proc-args').value.trim() };
  try { await apiPut('/api/processing', settings); toast('Processing settings saved'); }
  catch (e) { toast('Not saved: ' + e.message, 'err'); }
});

// ── Command log ──────────────────────────────────────────────────────────────

const _cmdlog = { lastId: 0, lines: [], timer: null };
const _CMDLOG_MAX = 1000;

function _cmdlogLine(e) {
  const t = new Date(e.time * 1000);
  const stamp = t.toLocaleTimeString('sv-SE') + '.' + String(t.getMilliseconds()).padStart(3, '0');
  const arrow = { send: '->', reply: '<-' }[e.dir] ?? '!!';
  const text = e.hex ? e.hex + (e.note ? `  (${e.note})` : '') : e.note;
  return `${stamp}  ${arrow} ${e.ip.padStart(15)}  ${e.port.padEnd(7)} ${String(e.size).padStart(5)} B  ${text}`;
}

async function _cmdlogPoll() {
  let entries;
  try { entries = await apiGet(`/api/commands?since=${_cmdlog.lastId}`); }
  catch { return; }
  if (!entries.length) return;
  _cmdlog.lastId = entries.at(-1).id;
  _cmdlog.lines.push(...entries.map(_cmdlogLine));
  _cmdlog.lines.splice(0, _cmdlog.lines.length - _CMDLOG_MAX);
  if (!document.getElementById('cmdlog-follow').checked) return;
  const pre = document.getElementById('cmdlog-text');
  pre.textContent = _cmdlog.lines.join('\n');
  pre.scrollTop = pre.scrollHeight;
}

document.getElementById('cmdlog-btn').addEventListener('click', () => {
  document.getElementById('cmdlog-folder').textContent = `${App.state?.data_dir ?? '<data folder>'}/commands`;
  document.getElementById('cmdlog-dialog').showModal();
  _cmdlogPoll();
  _cmdlog.timer = setInterval(_cmdlogPoll, 1000);
});

document.getElementById('cmdlog-dialog').addEventListener('close', () => clearInterval(_cmdlog.timer));

document.getElementById('cmdlog-follow').addEventListener('change', e => { if (e.target.checked) _cmdlogPoll(); });

document.getElementById('cmdlog-save').addEventListener('click', () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([_cmdlog.lines.join('\n') + '\n'], { type: 'text/plain' }));
  link.download = `SNUSRS_commands_${new Date().toLocaleString('sv-SE').replace(/[- :]/g, '')}.txt`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});

// ── Status feeds ─────────────────────────────────────────────────────────────

document.getElementById('feeds-btn').addEventListener('click', () => {
  for (const [id, path] of [['feed-json', '/api/feed'], ['feed-txt', '/api/feed.txt'], ['feed-metrics', '/api/metrics']]) {
    const a = document.getElementById(id);
    a.href = path;
    a.textContent = location.origin + path;
  }
  document.getElementById('feed-watch').textContent = `watch -n 2 curl -s ${location.origin}/api/feed.txt`;
  document.getElementById('feeds-dialog').showModal();
});
