// ── Front-end buttons, status bar and the state of the controls ─────────────

// Hybrid states come from the server: 'unknown' | 'linked' | 'error' | 'cfg' | 'acq'
const _fecState = fec => App.state?.fecs?.[fec.fec];
const _hybState = (fec, hybrid) => _fecState(fec)?.hybrids?.[hybrid] || 'unknown';

function _stateIcon(state) {
  return { unknown: '—', linked: '↑', error: '✗', cfg: '✓', acq: '●' }[state] || '—';
}

function _makeHybSlot(hybIdx, state) {
  const el = document.createElement('div');
  el.className = `hyb-slot ${state}`;
  el.title = `Hybrid ${hybIdx} — ${state}`;
  el.innerHTML =
    `<span class="slot-ic">${_stateIcon(state)}</span>` +
    `<span class="slot-idx">H${hybIdx}</span>`;
  return el;
}

// ── Mini hybrid strip in status bar ─────────────────────────────────────────

function renderHybridArea() {
  const area = document.getElementById('sb-hyb-area');
  if (!area) return;
  area.innerHTML = '';

  if (!App.config || !App.config.fecs || !App.config.fecs.length) {
    area.innerHTML = 'no configuration';
    return;
  }

  for (const fec of App.config.fecs) {
    const group = document.createElement('div');
    group.style.cssText = 'display:flex;flex-direction:column;gap:1px;align-items:flex-start;';

    const lbl = document.createElement('div');
    lbl.style.cssText = 'font-size:.58rem;color:var(--text-dim);font-family:var(--mono);line-height:1;padding-bottom:1px;';
    lbl.textContent = `F${fec.fec}`;

    const strip = document.createElement('div');
    strip.className = 'hyb-strip';

    for (const hyb of (fec.hybrids || [])) {
      const state = _hybState(fec, hyb.hybrid);
      strip.appendChild(_makeHybSlot(hyb.hybrid, state));
    }

    group.appendChild(lbl);
    group.appendChild(strip);
    area.appendChild(group);
  }
}

// ── State from the server ────────────────────────────────────────────────────

function renderState(state) {
  App.acqRunning = state.acq_running;
  const run = state.run, loaded = state.revision > 0, mine = hasControl();
  const expert = document.getElementById('expert-chk').checked;
  const busy = state.busy === 'housekeeping' ? null : state.busy;    // a short read, not worth showing
  const free = mine && loaded && !state.busy;
  const manual = free && !run.active && !run.message;     // would disturb a run
  const enable = (id, on) => { document.getElementById(id).disabled = !on; };
  enable('fec-ping-btn', free);
  enable('fec-link-btn', free);
  enable('fec-config-btn', manual && !state.acq_running);
  enable('fec-reset-btn', manual && expert && !state.acq_running);
  enable('acq-start-btn', manual && expert && state.configured && !state.acq_running);
  // never hidden behind the expert switch while acquisition is on
  enable('acq-stop-btn', mine && loaded && !run.active && (state.acq_running || expert));
  enable('mon-reset-btn', manual);
  enable('ch-clear-btn', manual);
  enable('cfg-folder-btn', mine);
  enable('cfg-load-btn', mine && !run.active && !run.message);
  enable('cfg-new-btn', mine && !run.active && !run.message);
  enable('cfg-save-btn', mine && loaded);
  enable('cfg-saveas-btn', mine && loaded);
  enable('server-stop-btn', mine && App.local && !run.active);

  const pill = document.getElementById('header-status');
  const alarm = state.housekeeping?.blocking;
  pill.textContent = run.message ? 'ERROR' : run.active ? `RUN ${run.run}` + (alarm ? ' — ALARM' : '')
    : alarm ? 'ALARM' : busy ? busy.toUpperCase() : state.acq_running ? 'ACQ ON' : 'IDLE';
  pill.className = 'status-pill ' + (run.message || alarm ? 'err' : state.acq_running ? 'acq' : 'idle');
  document.title = (run.active ? `Run ${run.run} — ` : run.message ? 'ERROR — ' : '') + 'SNUSRS DAQ Control';
  document.getElementById('status-config').textContent = !loaded ? 'No configuration'
    : `${state.config_name} — ${state.configured ? 'sent to the FECs' : 'not sent to the FECs yet'}`;
  document.getElementById('stat-disk').textContent =
    run.file_bytes == null ? '—' : `${formatBytes(run.write_rate)}/s`;
  document.getElementById('stat-free').textContent = formatBytes(run.disk_free);
  const left = document.getElementById('stat-left');
  left.textContent = run.time_left_s == null ? '—' : formatTimeLeft(run.time_left_s);
  left.classList.toggle('hk-warn', run.time_left_s != null && run.time_left_s < 3600);
  if (state.stats) updateAcqStats(state.stats);
  renderRun(state, enable);
  renderCalibState(state, enable);
  renderHousekeeping(state, enable);
  renderTools(state, enable);
  renderChannelCheck(state, enable);
  enable('strip-save', hasControl());
  renderNotify(state, enable);
  renderSaved(state, enable);
  enable('cfgh-restore-btn', mine && !run.active && !run.message && !state.acq_running && !busy
         && /^(history|run):/.test(document.getElementById('cfgh-a').value));
  renderHybridArea();
  renderControl(state);
}

document.getElementById('expert-chk').addEventListener('change', () => { if (App.state) renderState(App.state); });

// Called when another configuration becomes the local copy
function onConfigReplaced() {
  document.getElementById('cfg-file-select').value = App.configFile || '';
  renderTree();
  refreshCalibVmms();
  renderChMap();
  renderHybridArea();
  if (App.state) renderHousekeeping(App.state, (id, on) => { document.getElementById(id).disabled = !on; });
}

// ── Buttons ──────────────────────────────────────────────────────────────────
// Details of every command appear in the log.

async function fecCommand(path, done, failed) {
  try {
    if (!App.acqRunning && !App.state.run.active && !App.state.run.message) await syncConfig();
    const r = await apiPost(path);
    toast(r.ok ? done : failed, r.ok ? 'ok' : 'err');
    return r;
  } catch (e) {
    toast(e.message, 'err');
    return null;
  }
}

document.getElementById('fec-ping-btn').addEventListener('click',
  () => fecCommand('/api/fec/ping', 'All FECs answer', 'Some FECs do not answer. See the log.'));
document.getElementById('fec-link-btn').addEventListener('click',
  () => fecCommand('/api/fec/link_status', 'All hybrids linked', 'Some hybrids are not linked. See the log.'));
document.getElementById('fec-config-btn').addEventListener('click',
  () => fecCommand('/api/fec/configure', 'FECs configured', 'Configuration failed. See the log.'));
document.getElementById('fec-reset-btn').addEventListener('click', () => {
  if (confirm('Reset all FECs?')) fecCommand('/api/fec/reset', 'Reset sent', 'Reset failed. See the log.');
});
