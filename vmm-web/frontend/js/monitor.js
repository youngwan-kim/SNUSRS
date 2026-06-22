// ── ACQ control ──────────────────────────────────────────────────────────────

let _ws = null;
let _monitorActive = true;   // plots update whenever WS is active

document.getElementById('acq-start-btn').addEventListener('click', async () => {
  if (!App.config) return toast('Load and configure FECs first', 'err');
  try {
    const r = await apiPost('/api/acq/start', { config: App.config, broadcast: false });
    if (r.ok) {
      App.acqRunning = true;
      setAcqUI(true);
      startMonitorWS();
      toast('ACQ started');
    } else {
      toast('ACQ start failed: ' + JSON.stringify(r.details), 'err');
    }
  } catch(e) { toast('ACQ start error: ' + e.message, 'err'); }
});

document.getElementById('acq-stop-btn').addEventListener('click', async () => {
  if (!App.config) return;
  try {
    await apiPost('/api/acq/stop', { config: App.config, broadcast: false });
    App.acqRunning = false;
    setAcqUI(false);
    stopMonitorWS();
    toast('ACQ stopped');
  } catch(e) { toast('ACQ stop error: ' + e.message, 'err'); }
});

function setAcqUI(running) {
  document.getElementById('acq-start-btn').disabled = running;
  document.getElementById('acq-stop-btn').disabled  = !running;
  document.getElementById('mon-connect-btn').disabled = false;
  const hdr = document.getElementById('header-status');
  hdr.textContent = running ? 'ACQ' : 'IDLE';
  hdr.className   = 'status-pill ' + (running ? 'acq' : 'idle');
  if (typeof setAllHybridState === 'function') {
    setAllHybridState(running ? 'acq' : 'cfg');
  }
  if (!running && typeof onAcqStop === 'function') {
    onAcqStop();
  }
}

function updateAcqStats(snap) {
  document.getElementById('stat-hits').textContent   = snap.total_hits?.toLocaleString() ?? '—';
  document.getElementById('stat-rate').textContent   = snap.hit_rate_hz ?? '—';
  document.getElementById('stat-frames').textContent = snap.total_frames?.toLocaleString() ?? '—';
}

// ── WebSocket live data ───────────────────────────────────────────────────────

function startMonitorWS() {
  if (_ws) { _ws.close(); _ws = null; }
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  _ws = new WebSocket(`${proto}://${location.host}/api/acq/ws`);
  _ws.onmessage = e => {
    const snap = JSON.parse(e.data);
    updateAcqStats(snap);
    if (_monitorActive) updatePlots(snap);
  };
  _ws.onerror = () => toast('Monitor WS error', 'err');
}

function stopMonitorWS() {
  if (_ws) { _ws.close(); _ws = null; }
}

// ── Monitor page ──────────────────────────────────────────────────────────────

document.getElementById('mon-connect-btn').addEventListener('click', () => {
  _monitorActive = !_monitorActive;
  const btn = document.getElementById('mon-connect-btn');
  const pill = document.getElementById('mon-status');
  btn.textContent = _monitorActive ? 'Disconnect' : 'Connect';
  pill.textContent = _monitorActive ? 'live' : 'offline';
  pill.className   = 'status-pill ' + (_monitorActive ? 'acq' : 'idle');
  if (_monitorActive && !_ws) startMonitorWS();
});

// ── Debug panel ───────────────────────────────────────────────────────────────

let _debugInterval = null;

document.getElementById('mon-debug-btn').addEventListener('click', async () => {
  const panel = document.getElementById('mon-debug-panel');
  const visible = panel.style.display !== 'none';
  panel.style.display = visible ? 'none' : 'block';
  document.getElementById('mon-debug-btn').textContent = visible ? 'Debug' : 'Hide Debug';
  if (!visible) {
    await refreshDebug();
    _debugInterval = setInterval(refreshDebug, 2000);
  } else {
    clearInterval(_debugInterval);
    _debugInterval = null;
  }
});

async function refreshDebug() {
  try {
    const d = await apiGet('/api/acq/debug');
    const el = document.getElementById('mon-debug-content');
    el.innerHTML = `
      <span style="color:var(--text-dim)">Running:</span> ${d.running ? '<span style="color:var(--ok)">yes</span>' : 'no'}<br>
      <span style="color:var(--text-dim)">Pkts received:</span> ${d.pkts_received}
      &nbsp;|&nbsp; <span style="color:var(--text-dim)">ID ok:</span> ${d.pkts_id_ok}
      &nbsp;|&nbsp; <span style="color:var(--err)">ID mismatch:</span> ${d.pkts_id_mismatch}<br>
      <span style="color:var(--text-dim)">Records:</span> ${d.records_total}
      &nbsp;|&nbsp; <span style="color:var(--ok)">Hits:</span> ${d.records_hits}
      &nbsp;|&nbsp; <span style="color:var(--text-dim)">Markers:</span> ${d.records_markers}<br>
      <span style="color:var(--text-dim)">Last pkt size:</span> ${d.last_pkt_size} B
      &nbsp;|&nbsp; <span style="color:var(--text-dim)">Last data_id:</span> ${d.last_data_id_hex}<br>
      ${d.last_hit ? `<span style="color:var(--text-dim)">Last hit:</span> ch=${d.last_hit.channel} vmm=${d.last_hit.vmm} adc=${d.last_hit.adc} bcid=${d.last_hit.bcid} tdc=${d.last_hit.tdc} ot=${d.last_hit.ot}` : '<span style="color:var(--text-dim)">Last hit: none</span>'}
    `;
  } catch(e) {
    document.getElementById('mon-debug-content').textContent = 'Error: ' + e.message;
  }
}

// ── Reset histograms ─────────────────────────────────────────────────────────

let _vmmPlotIds = new Set();

document.getElementById('mon-reset-btn').addEventListener('click', () => {
  _hitrateX = []; _hitrateY = [];
  _plotsInit = {};
  ['plot-hitrate','plot-adc','plot-occupancy','plot-2d',
   'plot-adc-vmm','plot-ch-adc-all'].forEach(id => {
    const el = document.getElementById(id);
    if (el) Plotly.purge(el);
  });
  _vmmPlotIds.forEach(id => {
    const el = document.getElementById(id);
    if (el) Plotly.purge(el);
  });
  _vmmPlotIds.clear();
  const wrap = document.getElementById('plot-ch-adc-per-vmm');
  if (wrap) wrap.innerHTML = '';
  ['plot-bcid-vmm', 'plot-tdc-vmm'].forEach(id => {
    const el = document.getElementById(id);
    if (el) Plotly.purge(el);
  });
  toast('Histograms reset');
});

// ── Plotly plots ──────────────────────────────────────────────────────────────

let _plotsInit = {};
let _hitrateX = [], _hitrateY = [];

function _ensurePlot(id, data, layout) {
  const el = document.getElementById(id);
  if (!el) return;
  const opts = { responsive: true, displayModeBar: false };
  if (!_plotsInit[id]) {
    Plotly.newPlot(el, data, layout, opts);
    _plotsInit[id] = true;
  } else {
    Plotly.react(el, data, layout, opts);
  }
}

const _LAYOUT_BASE = {
  paper_bgcolor: 'transparent', plot_bgcolor: '#0d1b2a',
  font: { color: '#e0e0e0', size: 11 },
  margin: { l: 45, r: 10, t: 10, b: 35 },
  xaxis: { gridcolor: '#2a2a4a', zerolinecolor: '#2a2a4a' },
  yaxis: { gridcolor: '#2a2a4a', zerolinecolor: '#2a2a4a' },
};

function updatePlots(snap) {
  const mode = document.getElementById('mon-mode-select').value;

  // ── Hit rate timeline ────────────────────────────────────────────────────
  _hitrateX.push(new Date().toISOString());
  _hitrateY.push(snap.hit_rate_hz ?? 0);
  if (_hitrateX.length > 120) { _hitrateX.shift(); _hitrateY.shift(); }

  _ensurePlot('plot-hitrate',
    [{ x: _hitrateX, y: _hitrateY, type: 'scatter', mode: 'lines',
       line: { color: '#e94560', width: 1.5 }, fill: 'tozeroy',
       fillcolor: 'rgba(233,69,96,0.1)' }],
    { ..._LAYOUT_BASE,
      xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'time', font: { size: 10 } } },
      yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'Hz', font: { size: 10 } } },
    }
  );

  // ── ADC charge spectrum (cumulative histogram) ────────────────────────────
  if (snap.adc && snap.adc.length) {
    // Trim x-axis to show only the populated region (first/last non-zero bin)
    let lo = 0, hi = snap.adc.length - 1;
    while (lo < hi && snap.adc[lo] === 0) lo++;
    while (hi > lo && snap.adc[hi] === 0) hi--;
    // Show at least ±10 bins of context
    lo = Math.max(0, lo - 10);
    hi = Math.min(snap.adc.length - 1, hi + 10);

    const xs = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
    const ys = snap.adc.slice(lo, hi + 1);

    _ensurePlot('plot-adc',
      [{ x: xs, y: ys, type: 'bar',
         marker: { color: '#533483' } }],
      { ..._LAYOUT_BASE,
        xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'ADC (counts)', font: { size: 10 } }, range: [lo, hi] },
        yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'hits', font: { size: 10 } } },
        bargap: 0,
      }
    );
  }

  // ── Channel occupancy heatmap ─────────────────────────────────────────────
  if (snap.ch_occ && snap.ch_occ.length) {
    _ensurePlot('plot-occupancy',
      [{ z: snap.ch_occ, type: 'heatmap',
         colorscale: 'Viridis', showscale: true,
         colorbar: { thickness: 8, outlinewidth: 0, tickfont: { size: 9 } },
       }],
      { ..._LAYOUT_BASE,
        xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'channel', font: { size: 10 } } },
        yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'VMM', font: { size: 10 } } },
      }
    );
  }

  // ── 2D position (clustering) ──────────────────────────────────────────────
  if (mode === 'cluster' && snap.clusters_x) {
    _ensurePlot('plot-2d',
      [{ x: snap.clusters_x, y: snap.clusters_y, type: 'histogram2d',
         colorscale: 'Hot', reversescale: false,
         colorbar: { thickness: 8, outlinewidth: 0 } }],
      { ..._LAYOUT_BASE,
        xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'X (strip)', font: { size: 10 } } },
        yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'Y (strip)', font: { size: 10 } } },
      }
    );
  }

  // ── Charge spectrum per VMM ───────────────────────────────────────────────
  _updateAdcPerVmm(snap);

  // ── Channel × ADC (all VMMs) and per-VMM heatmaps ─────────────────────────
  _updateChAdcPlots(snap);

  // ── BCID and TDC histograms per VMM ───────────────────────────────────────
  _updateVmmHistogram('plot-bcid-vmm', snap.bcid_per_vmm,
    Array.from({ length: 128 }, (_, i) => i * 32), 'BCID', '#4fc3f7');
  _updateVmmHistogram('plot-tdc-vmm', snap.tdc_per_vmm,
    Array.from({ length: 256 }, (_, i) => i), 'TDC', '#81c784');
}

const _VMM_COLORS = [
  '#e94560','#4fc3f7','#81c784','#ffb74d',
  '#ce93d8','#80deea','#ffcc02','#ef9a9a',
  '#80cbc4','#a5d6a7','#fff176','#b39ddb',
  '#f48fb1','#90caf9','#c5e1a5','#ffe082',
];

function _updateAdcPerVmm(snap) {
  if (!snap.adc_per_vmm || !Object.keys(snap.adc_per_vmm).length) return;

  // Find non-zero ADC range across all VMMs for axis trimming
  let lo = 1023, hi = 0;
  for (const counts of Object.values(snap.adc_per_vmm)) {
    for (let i = 0; i < counts.length; i++) {
      if (counts[i] > 0) { lo = Math.min(lo, i); hi = Math.max(hi, i); }
    }
  }
  if (lo > hi) return;
  lo = Math.max(0, lo - 8);
  hi = Math.min(1023, hi + 8);

  const xs = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
  const traces = Object.entries(snap.adc_per_vmm).map(([vid, counts]) => ({
    x: xs, y: counts.slice(lo, hi + 1),
    type: 'bar', name: `VMM ${vid}`,
    marker: { color: _VMM_COLORS[+vid % _VMM_COLORS.length], opacity: 0.75 },
  }));

  _ensurePlot('plot-adc-vmm', traces, {
    ..._LAYOUT_BASE,
    barmode: 'overlay', bargap: 0,
    xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'ADC (counts)', font: { size: 10 } }, range: [lo, hi] },
    yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'hits', font: { size: 10 } } },
    legend: { font: { size: 10 }, bgcolor: 'transparent' },
    showlegend: true,
  });
}

// Shared layout for BCID/TDC histogram placeholders
function _vmmHistLayout(xTitle) {
  return {
    ..._LAYOUT_BASE, barmode: 'overlay', bargap: 0,
    xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: xTitle, font: { size: 10 } } },
    yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'hits',  font: { size: 10 } } },
    legend: { font: { size: 10 }, bgcolor: 'transparent' }, showlegend: true,
  };
}

// Generic overlaid bar histogram per VMM (reused for BCID, TDC)
function _updateVmmHistogram(plotId, perVmm, xLabels, xTitle, baseColor) {
  const layout = _vmmHistLayout(xTitle);

  if (!perVmm || !Object.keys(perVmm).length) {
    _ensurePlot(plotId, [], {
      ...layout,
      annotations: [{ text: 'Waiting for data…', showarrow: false,
        font: { size: 11, color: '#8888aa' }, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5 }],
    });
    return;
  }

  let lo = xLabels.length - 1, hi = 0;
  for (const counts of Object.values(perVmm)) {
    for (let i = 0; i < counts.length; i++) {
      if (counts[i] > 0) { lo = Math.min(lo, i); hi = Math.max(hi, i); }
    }
  }
  if (lo > hi) {
    // VMMs active but all histogram bins are zero — shouldn't normally happen
    _ensurePlot(plotId, [], {
      ...layout,
      annotations: [{ text: 'No hits yet', showarrow: false,
        font: { size: 11, color: '#8888aa' }, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5 }],
    });
    return;
  }
  lo = Math.max(0, lo - 2); hi = Math.min(xLabels.length - 1, hi + 2);

  const xs = xLabels.slice(lo, hi + 1);
  const traces = Object.entries(perVmm).map(([vid, counts]) => ({
    x: xs, y: counts.slice(lo, hi + 1),
    type: 'bar', name: `VMM ${vid}`,
    marker: { color: _VMM_COLORS[+vid % _VMM_COLORS.length], opacity: 0.75 },
  }));

  _ensurePlot(plotId, traces, layout);
}

// ADC bin index → ADC value label (each bin = 16 ADC counts)
const _ADC_BIN_LABELS = Array.from({ length: 64 }, (_, i) => i * 16);

function _updateChAdcPlots(snap) {
  if (!snap.ch_adc_2d || !Object.keys(snap.ch_adc_2d).length) return;

  const n_ch  = 64;
  const n_bin = 64;

  // ── Sum over VMMs for the "all VMMs" heatmap ──────────────────────────────
  const zAll = Array.from({ length: n_bin }, () => new Array(n_ch).fill(0));
  for (const mat of Object.values(snap.ch_adc_2d)) {
    for (let b = 0; b < n_bin; b++) {
      for (let c = 0; c < n_ch; c++) {
        zAll[b][c] += mat[b][c];
      }
    }
  }

  const chLabels = Array.from({ length: n_ch }, (_, i) => i);
  const heatLayout = {
    ..._LAYOUT_BASE,
    xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'Channel', font: { size: 10 } } },
    yaxis: { ..._LAYOUT_BASE.yaxis, title: { text: 'ADC', font: { size: 10 } } },
  };
  const heatColorbar = { thickness: 8, outlinewidth: 0, tickfont: { size: 9 } };

  _ensurePlot('plot-ch-adc-all',
    [{ z: zAll, x: chLabels, y: _ADC_BIN_LABELS,
       type: 'heatmap', colorscale: 'Viridis', showscale: true,
       colorbar: heatColorbar }],
    heatLayout
  );

  // ── Per-VMM heatmaps (dynamically created) ────────────────────────────────
  const wrap = document.getElementById('plot-ch-adc-per-vmm');
  if (!wrap) return;

  for (const [vid, mat] of Object.entries(snap.ch_adc_2d)) {
    const plotId = `plot-ch-adc-vmm-${vid}`;

    if (!_vmmPlotIds.has(plotId)) {
      _vmmPlotIds.add(plotId);
      const box = document.createElement('div');
      box.className = 'plot-box';
      box.innerHTML = `<div class="plot-title">Channel × ADC — VMM ${vid}</div>
                       <div id="${plotId}" style="height:240px"></div>`;
      wrap.appendChild(box);
    }

    _ensurePlot(plotId,
      [{ z: mat, x: chLabels, y: _ADC_BIN_LABELS,
         type: 'heatmap', colorscale: 'Viridis', showscale: true,
         colorbar: heatColorbar }],
      heatLayout
    );
  }
}
