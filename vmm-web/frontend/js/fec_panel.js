// ── FEC Control panel ────────────────────────────────────────────────────────

// Hybrid state store keyed by "ip:hybIdx"
// States: 'unknown' | 'linked' | 'error' | 'cfg' | 'acq'
App.hybStates = {};

function _hybKey(ip, hybIdx) { return `${ip}:${hybIdx}`; }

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
    dot.className = 'fec-ping-dot';
    dot.id = `ping-dot-${fec.ip_fec.replace(/\./g, '-')}`;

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
        const state = App.hybStates[_hybKey(fec.ip_fec, hi)] || 'unknown';
        strip.appendChild(_makeHybSlot(hi, state, true));
      }
    }

    // Index labels row below slots
    const labelRow = document.createElement('div');
    labelRow.style.cssText = 'display:flex;gap:3px;';
    for (let hi = 0; hi < 8; hi++) {
      const lbl = document.createElement('div');
      lbl.className = 'hyb-slot-label';
      lbl.style.width = '38px';
      lbl.textContent = configuredIds.has(hi) ? '' : '';
      labelRow.appendChild(lbl);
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
    area.innerHTML = '<span style="font-size:.72rem;color:var(--text-dim);font-style:italic">no config</span>';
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
      const state = App.hybStates[_hybKey(fec.ip_fec, hyb.hybrid)] || 'unknown';
      strip.appendChild(_makeHybSlot(hyb.hybrid, state, false));
    }

    group.appendChild(lbl);
    group.appendChild(strip);
    area.appendChild(group);

    // Separator between FECs
    if (fec !== App.config.fecs[App.config.fecs.length - 1]) {
      const sep = document.createElement('div');
      sep.style.cssText = 'width:1px;height:26px;background:var(--border);margin:0 2px;align-self:flex-end;';
      area.appendChild(sep);
    }
  }
}

// ── State helpers ────────────────────────────────────────────────────────────

function setAllHybridState(state) {
  if (!App.config || !App.config.fecs) return;
  for (const fec of App.config.fecs) {
    for (const hyb of (fec.hybrids || [])) {
      App.hybStates[_hybKey(fec.ip_fec, hyb.hybrid)] = state;
    }
  }
  renderFecRack();
  renderHybridArea();
}

function _setFecHybridState(ip, state) {
  if (!App.config || !App.config.fecs) return;
  const fec = App.config.fecs.find(f => f.ip_fec === ip);
  if (!fec) return;
  for (const hyb of (fec.hybrids || [])) {
    App.hybStates[_hybKey(ip, hyb.hybrid)] = state;
  }
}

function _setFecPingDot(ip, ok) {
  const dot = document.getElementById(`ping-dot-${ip.replace(/\./g, '-')}`);
  if (dot) { dot.className = `fec-ping-dot ${ok ? 'ok' : 'err'}`; }
}

// ── Buttons ───────────────────────────────────────────────────────────────────

function fecCfgList() {
  if (!App.config || !App.config.fecs) return [];
  return App.config.fecs;
}

document.getElementById('fec-ping-btn').addEventListener('click', async () => {
  const fecs = fecCfgList();
  if (!fecs.length) return toast('Load a config first', 'err');

  await Promise.all(fecs.map(async fec => {
    try {
      const r = await apiPost('/api/fec/ping', { fec_cfg: fec });
      _setFecPingDot(fec.ip_fec, r.ok);
    } catch(e) {
      _setFecPingDot(fec.ip_fec, false);
    }
  }));

  renderFecRack();
  renderHybridArea();
  toast('Ping complete');
});

document.getElementById('fec-config-btn').addEventListener('click', async () => {
  const fecs = fecCfgList();
  if (!fecs.length) return toast('Load a config first', 'err');

  let allOk = true;
  for (const fec of fecs) {
    try {
      const r = await apiPost('/api/fec/configure', { fec_cfg: fec, clock_source: 2 });
      _setFecPingDot(fec.ip_fec, r.ok);

      if (r.ok && r.details) {
        // Set per-hybrid state from details
        for (const hyb of (fec.hybrids || [])) {
          const hi = hyb.hybrid;
          const hybOk = r.details[`config_hybrid_${hi}`] !== false;
          const vmm0ok = r.details[`config_vmm_${hi}_0`] !== false;
          const vmm1ok = r.details[`config_vmm_${hi}_1`] !== false;
          const state = (hybOk && vmm0ok && vmm1ok) ? 'cfg' : 'error';
          App.hybStates[_hybKey(fec.ip_fec, hi)] = state;
        }
      } else {
        _setFecHybridState(fec.ip_fec, r.ok ? 'cfg' : 'error');
      }

      if (!r.ok) allOk = false;
    } catch(e) {
      _setFecPingDot(fec.ip_fec, false);
      _setFecHybridState(fec.ip_fec, 'error');
      allOk = false;
    }
  }

  renderFecRack();
  renderHybridArea();
  toast(allOk ? 'FECs configured' : 'Some FECs failed — check status', allOk ? 'ok' : 'err');
  if (allOk) {
    document.getElementById('acq-start-btn').disabled = false;
  }
});

document.getElementById('fec-reset-btn').addEventListener('click', async () => {
  if (!confirm('Reset all FECs?')) return;
  const fecs = fecCfgList();

  await Promise.all(fecs.map(async fec => {
    try {
      await apiPost('/api/fec/reset', { fec_cfg: fec });
    } catch(e) { /* ignore */ }
    _setFecHybridState(fec.ip_fec, 'unknown');
    _setFecPingDot(fec.ip_fec, false);
  }));

  renderFecRack();
  renderHybridArea();
  toast('Reset sent');
});
