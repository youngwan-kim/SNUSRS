// Run tab: settings, Start Run / Stop Run / Message Acknowledged, progress. Runs tab: history.

const _runField = name => document.getElementById('run-' + name);
let _runFormFilled = false;

function formatDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const two = n => String(n).padStart(2, '0');
  return `${two(Math.floor(s / 3600))}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
}

function formatBytes(bytes) {
  if (bytes == null) return '—';
  const units = ['B', 'kB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (bytes >= 1000 && i < units.length - 1) { bytes /= 1000; i++; }
  return `${bytes.toFixed(i ? 1 : 0)} ${units[i]}`;
}

// Rough remaining time, e.g. "3 h 20 min", "2 d 4 h"
function formatTimeLeft(seconds) {
  const m = Math.floor(seconds / 60), h = Math.floor(m / 60), d = Math.floor(h / 24);
  return d ? `${d} d ${h % 24} h` : h ? `${h} h ${m % 60} min` : `${m} min`;
}

// ── Settings ─────────────────────────────────────────────────────────────────

function _fillRunForm(run) {
  const s = run.settings;
  _runField('type').value = s.run_type;
  _runField('minutes').value = Math.floor(s.subrun_length_s / 60);
  _runField('seconds').value = s.subrun_length_s % 60;
  _runField('count').value = s.n_subruns;
  _runField('comment').value = s.comment;
  _runField('number').value = run.next_run;
}

const _number = name => {
  const value = Number(_runField(name).value);
  if (!Number.isInteger(value) || value < 0) throw new Error(`Check the field “${_runField(name).dataset.name}”`);
  return value;
};

document.getElementById('run-start-btn').addEventListener('click', async () => {
  try {
    const settings = {
      run: _number('number'),
      run_type: _runField('type').value.trim(),
      subrun_length_s: _number('minutes') * 60 + _number('seconds'),
      n_subruns: _number('count'),
      comment: _runField('comment').value.trim(),
    };
    await syncConfig();
    const { run } = await apiPost('/api/run/start', settings);
    toast(`Run ${run} started`);
  } catch (e) { toast(e.message, 'err'); }
});

async function _runCommand(path) {
  try { await apiPost(path); } catch (e) { toast(e.message, 'err'); }
}
document.getElementById('run-stop-btn').addEventListener('click', () => _runCommand('/api/run/stop'));
document.getElementById('run-ack-btn').addEventListener('click', () => _runCommand('/api/run/acknowledge'));

// ── Progress ─────────────────────────────────────────────────────────────────

const _STEPS = [
  ['configuring', 'Configure'], ['starting', 'Start recorder and ACQ'], ['taking data', 'Taking data'],
  ['stopping', 'ACQ off and close file'], ['pause', 'Next subrun'],
];
document.getElementById('run-steps').replaceChildren(..._STEPS.map(([state, label]) => {
  const li = document.createElement('li');
  li.textContent = label;
  li.dataset.state = state;
  return li;
}));

let _wasActive = null;

function renderRun(state, enable) {
  const run = state.run, mine = hasControl();
  if (!_runFormFilled || (_wasActive && !run.active)) {
    _fillRunForm(run);
    _runFormFilled = true;
  }
  if (_wasActive !== run.active) loadRuns();
  _wasActive = run.active;

  const ready = mine && state.revision > 0 && !run.active && !run.message;
  const alarm = state.housekeeping?.blocking;
  enable('run-start-btn', ready && !alarm && !state.acq_running && !state.busy);
  enable('run-stop-btn', mine && run.active && !run.stopping);
  enable('run-ack-btn', mine && !!run.message);
  document.querySelectorAll('#run-settings input').forEach(i => { i.disabled = run.active; });

  // why Start Run is not possible
  document.getElementById('run-hint').textContent =
    !mine ? 'Take control to start a run.'
      : run.message ? 'Read the message and press Message Acknowledged.'
      : run.active ? ''
      : !state.revision ? 'Load a configuration first (Configuration tab).'
      : alarm ? 'Acknowledge the alarms first (Live monitor tab).'
      : state.acq_running ? 'Acquisition is on. Press Stop ACQ first.' : '';

  const box = document.getElementById('run-message');
  box.hidden = !run.message;
  box.textContent = run.message || '';

  document.querySelectorAll('#run-steps li').forEach(li =>
    li.classList.toggle('current', run.active && li.dataset.state === run.state));
  const show = (id, text) => { document.getElementById(id).textContent = text; };
  show('run-now', run.run == null ? '—' : `${run.run} (${run.run_type})`);
  show('run-status', run.active ? (run.stopping ? 'stopping' : run.state) : run.status ?? '—');
  show('run-subrun', run.active ? `${run.subrun + (run.state === 'pause' ? 0 : 1)} of ${run.n_subruns}`
    : run.run == null ? '—' : `${run.subrun} of ${run.n_subruns} done`);
  show('run-time', run.elapsed_s == null ? '—' : formatDuration(run.elapsed_s)
    + (run.subrun_length_s ? ` / ${formatDuration(run.subrun_length_s)}` : ''));
  show('run-file', run.file_bytes == null ? '—' : formatBytes(run.file_bytes));
  show('run-recorder', run.recorder ?? '—');
  const p = state.processing;
  const short = file => file.match(/Run_0*(\d+)_SubRun_0*(\d+)/)?.slice(1).join('.') ?? file;    // run.subrun
  const recent = p?.last && Date.now() / 1000 - p.last.time < 3600;
  show('run-convert', !p ? '—' : p.current ? `converting ${short(p.current)}` + (p.waiting ? ` (+${p.waiting})` : '')
    : recent ? (p.last.ok ? `${short(p.last.file)} done, ${Math.round(p.last.seconds)} s` : `${short(p.last.file)} failed`)
    : p.enabled ? (p.program ? 'after each subrun' : 'not found') : 'off');
  document.getElementById('run-convert').title = !p ? '' : p.current ? `${p.current}, ${p.waiting} more waiting`
    : recent ? `${p.last.file}: ${p.last.ok ? 'converted' : p.last.message}` : p.program ?? `${p.wanted} not found`;
  document.getElementById('run-convert').classList.toggle('error', !!p && (p.enabled && !p.program
    || !p.current && !!p.last && !p.last.ok && Date.now() / 1000 - p.last.time < 3600));
  _enableConvert(state);

  const bar = document.getElementById('run-progress');
  if (run.active && run.state === 'taking data' && !run.subrun_length_s) bar.removeAttribute('value');
  else bar.value = run.elapsed_s != null && run.subrun_length_s ? run.elapsed_s / run.subrun_length_s : 0;
}

// ── History ──────────────────────────────────────────────────────────────────

let _selectedRun = null;

// Convert run: the selected run, finished, with convertFile found on the DAQ PC
function _enableConvert(state = App.state) {
  const btn = document.getElementById('runs-convert-btn');
  const running = state?.run.active && state.run.run === _selectedRun;
  btn.disabled = !hasControl() || _selectedRun == null || running || !state?.processing?.program;
  btn.title = !state?.processing?.program ? 'convertFile was not found on the DAQ PC'
    : running ? 'The files of a running run are converted as they are closed (if switched on)'
    : 'Run convertFile on every file of the selected run, with the arguments under DAQ → Processing';
}

document.getElementById('runs-convert-btn').addEventListener('click', async () => {
  try {
    const r = await apiPost(`/api/processing/run/${_selectedRun}`);
    toast(`Run ${_selectedRun}: ${r.files} file(s) queued for convertFile`);
  } catch (e) { toast('Not converted: ' + e.message, 'err'); }
});

async function loadRuns() {
  let runs;
  try { runs = await apiGet('/api/run/list'); }
  catch (e) { toast('Cannot list the runs: ' + e.message, 'err'); return; }
  const body = document.getElementById('runs-body');
  body.replaceChildren(...runs.map(info => {
    const subruns = info.subruns || [];
    const sum = key => subruns.reduce((total, s) => total + (s[key] || 0), 0);
    const row = document.createElement('tr');
    const cells = [info.run, info.run_type,
      info.start ? new Date(info.start * 1000).toLocaleString('sv-SE') : '—',
      info.start && info.end ? formatDuration(info.end - info.start) : '—',
      subruns.length, sum('hits').toLocaleString(), sum('lost_frames') + sum('dropped'),
      formatBytes(sum('bytes')), info.status, info.comment || ''];
    row.append(...cells.map(text => Object.assign(document.createElement('td'), { textContent: text })));
    row.classList.add('status-' + info.status);
    if (info.run === _selectedRun) row.classList.add('selected');
    row.addEventListener('click', () => {
      body.querySelectorAll('.selected').forEach(r => r.classList.remove('selected'));
      row.classList.add('selected');
      _selectedRun = info.run;
      _showRun(info);
      _enableConvert();
    });
    return row;
  }));
}

function _showRun(info) {
  const lines = [`Folder   ${info.folder}`, `Config   ${info.config_name ?? '—'}`];
  if (info.message) lines.push(`Message  ${info.message}`);
  for (const s of info.subruns || []) {
    lines.push('', `Subrun ${s.subrun}  ${s.file}`,
      `  ${formatDuration(s.end - s.start)}   ${s.hits.toLocaleString()} hits   ${s.frames.toLocaleString()} frames`
      + `   ${s.lost_frames} lost   ${formatBytes(s.bytes)}`
      + `   ${s.recorder}${s.dropped ? `, dropped ${s.dropped} packets` : ''}`);
  }
  document.getElementById('run-details').textContent = lines.join('\n');
}

document.getElementById('runs-reload-btn').addEventListener('click', loadRuns);
