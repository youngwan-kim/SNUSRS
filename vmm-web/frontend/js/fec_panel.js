// ── FEC Control panel ────────────────────────────────────────────────────────

// Hybrid states come from the server: 'unknown' | 'linked' | 'error' | 'cfg' | 'acq'
const _fecState = fec => App.state?.fecs?.[fec.fec];
const _hybState = (fec, hybrid) => _fecState(fec)?.hybrids?.[hybrid] || 'unknown';

function _stateIcon(state) {
  return { unknown: '—', linked: '↑', error: '✗', cfg: '✓', acq: '●' }[state] || '—';
}

function _makeHybSlot(hybIdx, state, large) {
  const el = document.createElement('div');
  el.className = `hyb-slot ${state}`;
  el.title = `Hybrid ${hybIdx} — ${state}`;
  if (large) {
    el.style.width = '38px';
    el.style.height = '38px';
  }
  el.innerHTML =
    `<span class="slot-ic">${_stateIcon(state)}</span>` +
    `<span class="slot-idx">H${hybIdx}</span>`;
  return el;
}

// ── Full rack diagram (FEC Control page) ─────────────────────────────────────

function renderFecRack() {
  const rack = document.getElementById('fec-rack');
  if (!rack) return;
  rack.innerHTML = '';

  if (!App.config || !App.config.fecs || !App.config.fecs.length) {
    rack.innerHTML = '<p style="color:var(--text-dim);font-size:.82rem">Load a config to see FEC status.</p>';
    return;
  }

  for (const fec of App.config.fecs) {
    const card = document.createElement('div');
    card.className = 'fec-card';

    // Card header: ping dot + FEC label + IP
    const hdr = document.createElement('div');
    hdr.className = 'fec-card-header';

    const dot = document.createElement('div');
    const reachable = _fecState(fec)?.reachable;
    dot.className = 'fec-ping-dot' + (reachable == null ? '' : reachable ? ' ok' : ' err');

    const idSpan = document.createElement('span');
    idSpan.className = 'fec-card-id';
    idSpan.textContent = `FEC ${fec.fec}`;

    const ipSpan = document.createElement('span');
    ipSpan.className = 'fec-card-ip';
    ipSpan.textContent = fec.ip_fec;

    hdr.appendChild(dot);
    hdr.appendChild(idSpan);
    hdr.appendChild(ipSpan);
    card.appendChild(hdr);

    // 8 hybrid slots (H0–H7)
    const configuredIds = new Set((fec.hybrids || []).map(h => h.hybrid));
    const strip = document.createElement('div');
    strip.className = 'hyb-strip';

    for (let hi = 0; hi < 8; hi++) {
      if (!configuredIds.has(hi)) {
        const slot = _makeHybSlot(hi, 'unknown', true);
        slot.style.opacity = '.2';
        strip.appendChild(slot);
      } else {
        const state = _hybState(fec, hi);
        const slot = _makeHybSlot(hi, state, true);
        const link = _fecState(fec)?.links?.[hi];
        if (link != null) slot.title += ` (link state ${link})`;
        strip.appendChild(slot);
      }
    }

    card.appendChild(strip);
    rack.appendChild(card);
  }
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
      strip.appendChild(_makeHybSlot(hyb.hybrid, state, false));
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
  const free = mine && loaded && !state.busy;
  const manual = free && !run.active && !run.message;     // would disturb a run
  const enable = (id, on) => { document.getElementById(id).disabled = !on; };
  enable('fec-ping-btn', free);
  enable('fec-link-btn', free);
  enable('i2c-read-btn', free);
  enable('fec-config-btn', manual && !state.acq_running);
  enable('fec-reset-btn', manual && expert && !state.acq_running);
  enable('acq-start-btn', manual && expert && state.configured && !state.acq_running);
  // never hidden behind the expert switch while acquisition is on
  enable('acq-stop-btn', mine && loaded && !run.active && (state.acq_running || expert));
  enable('mon-reset-btn', manual);
  enable('cfg-load-btn', mine && !run.active && !run.message);
  enable('cfg-new-btn', mine && !run.active && !run.message);
  enable('cfg-save-btn', mine && loaded);
  enable('cfg-saveas-btn', mine && loaded);
  enable('server-stop-btn', mine && App.local && !run.active);

  const pill = document.getElementById('header-status');
  pill.textContent = run.message ? 'ERROR' : run.active ? `RUN ${run.run}`
    : state.busy ? state.busy.toUpperCase() : state.acq_running ? 'ACQ ON' : 'IDLE';
  pill.className = 'status-pill ' + (run.message ? 'err' : state.acq_running ? 'acq' : 'idle');
  document.title = (run.active ? `Run ${run.run} — ` : run.message ? 'ERROR — ' : '') + 'SNUSRS DAQ Control';
  document.getElementById('status-config').textContent = !loaded ? 'No configuration'
    : `${state.config_name} — ${state.configured ? 'sent to the FECs' : 'not sent to the FECs yet'}`;
  document.getElementById('stat-disk').textContent =
    run.file_bytes == null ? '—' : `${formatBytes(run.write_rate)}/s`;
  if (state.stats) updateAcqStats(state.stats);
  renderRun(state, enable);
  renderCalibState(state, enable);
  renderReadings(state.readings);
  renderFecRack();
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
  renderFecRack();
  renderHybridArea();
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
