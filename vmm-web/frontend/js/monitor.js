// ── ACQ control ──────────────────────────────────────────────────────────────

document.getElementById('acq-start-btn').addEventListener('click',
  () => fecCommand('/api/acq/start', 'Acquisition started', 'Acquisition not started. See the log.'));

document.getElementById('acq-stop-btn').addEventListener('click', async () => {
  const r = await fecCommand('/api/acq/stop', 'Acquisition stopped', 'ACQ off was not confirmed. See the log.');
  if (r && !r.ok && confirm('A FEC did not confirm ACQ off, so it may still be sending data.\n\n'
                            + 'Mark acquisition as stopped anyway?')) {
    fecCommand('/api/acq/stop?force=true', '', 'Marked as stopped without confirmation');
  }
});

function updateAcqStats(stats) {
  const show = (id, value) => { document.getElementById(id).textContent = value?.toLocaleString() ?? '—'; };
  show('stat-hits', stats.total_hits);
  show('stat-rate', stats.hit_rate_hz);
  show('stat-frames', stats.total_frames);
  show('stat-lost', stats.lost_frames);
  document.getElementById('stat-lost').style.color = stats.lost_frames ? 'var(--err)' : '';
}

// ── Live data ─────────────────────────────────────────────────────────────────

let _plotsPaused = false;
let _lastHits = null;

function connectMonitor() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${proto}://${location.host}/api/acq/ws`);
  ws.onmessage = e => {
    const live = JSON.parse(e.data);
    const pill = document.getElementById('mon-status');
    pill.textContent = _plotsPaused ? 'paused' : showingSaved() ? 'saved run' : live.running ? 'live' : 'stopped';
    pill.className = 'status-pill ' + (live.running && !_plotsPaused && !showingSaved() ? 'acq' : 'idle');
    // total_hits going down means that the histograms were reset
    if (_lastHits !== null && live.total_hits < _lastHits && !showingSaved()) _clearPlots();
    _lastHits = live.total_hits;
    // the Run page always shows the live data
    const onRunPage = document.getElementById('page-run').classList.contains('active');
    const snap = onRunPage ? live : monitorSnapshot(live);
    if (!_plotsPaused && snap && (snap.running || snap.total_hits)) updatePlots(snap);
  };
  ws.onclose = () => setTimeout(connectMonitor, 2000);
}
window.addEventListener('load', connectMonitor);

document.getElementById('mon-connect-btn').addEventListener('click', e => {
  _plotsPaused = !_plotsPaused;
  e.target.textContent = _plotsPaused ? 'Resume plots' : 'Pause plots';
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
      &nbsp;|&nbsp; <span style="color:var(--text-dim)">Last error:</span> ${d.last_error ?? 'none'}<br>
      ${d.last_hit ? `<span style="color:var(--text-dim)">Last hit:</span> fec=${d.last_hit.fec} ch=${d.last_hit.channel} vmm=${d.last_hit.vmm} adc=${d.last_hit.adc} bcid=${d.last_hit.bcid} tdc=${d.last_hit.tdc} ot=${d.last_hit.ot}` : '<span style="color:var(--text-dim)">Last hit: none</span>'}
    `;
  } catch(e) {
    document.getElementById('mon-debug-content').textContent = 'Error: ' + e.message;
  }
}

// ── Reset histograms ─────────────────────────────────────────────────────────

let _vmmPlotIds = new Set();

document.getElementById('mon-reset-btn').addEventListener('click', async () => {
  try { await apiPost('/api/acq/reset_histograms'); toast('Histograms reset'); }
  catch (e) { toast(e.message, 'err'); }
});

function _clearPlots() {
  _hitrateX = []; _hitrateY = [];
  _plotsInit = {};
  ['plot-hitrate','plot-rate-vmm','plot-run-rate','plot-run-adc','plot-adc','plot-occupancy',
   'plot-adc-vmm','plot-ch-adc-all', ...CHANNEL_PLOTS].forEach(id => {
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
  clearStripPlots();
  ['plot-bcid-vmm', 'plot-tdc-vmm'].forEach(id => {
    const el = document.getElementById(id);
    if (el) Plotly.purge(el);
  });
}

// ── Plotly plots ──────────────────────────────────────────────────────────────

let _plotsInit = {};
let _hitrateX = [], _hitrateY = [];

// onClick(point): called when a point of the plot is clicked
function _ensurePlot(id, data, layout, onClick) {
  const el = document.getElementById(id);
  if (!el) return;
  const opts = { responsive: true, displayModeBar: false };
  if (!_plotsInit[id]) {
    Plotly.newPlot(el, data, layout, opts);
    if (onClick) el.on('plotly_click', e => e.points.length && onClick(e.points[0]));
    _plotsInit[id] = true;
  } else {
    Plotly.react(el, data, layout, opts);
  }
}

const _LAYOUT_BASE = PLOT_LAYOUT;
const _histogram = (x, y, color, name) => (
  { x, y, name, type: 'scatter', mode: 'lines', line: { shape: 'hvh', width: 1.2, color } });

function updatePlots(snap) {
  // ── Hit rate timeline ────────────────────────────────────────────────────
  if (snap.running) {
    _hitrateX.push(new Date());
    _hitrateY.push(snap.hit_rate_hz);
  }
  if (_hitrateX.length > 120) { _hitrateX.shift(); _hitrateY.shift(); }

  // Plots drawn while the page is hidden would get the wrong size
  const visible = page => document.getElementById('page-' + page).classList.contains('active');
  const onRunPage = visible('run');
  if (!onRunPage && !visible('monitor')) return;

  _ensurePlot(onRunPage ? 'plot-run-rate' : 'plot-hitrate',
    [{ x: [..._hitrateX], y: [..._hitrateY], type: 'scatter', mode: 'lines',
       line: { color: PLOT_COLORS[0], width: 1.5 } }],
    { ..._LAYOUT_BASE,
      xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'time', font: { size: 10 } } },
      yaxis: { ..._LAYOUT_BASE.yaxis, rangemode: 'tozero', title: { text: 'Hz', font: { size: 10 } } },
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

    const traces = [_histogram(xs, ys, PLOT_COLORS[0], 'shown')];
    const ref = !onRunPage && refShown() && refScaled(_sv.ref.adc, snap.adc);
    if (ref) traces.push(refTrace(xs, ref.slice(lo, hi + 1), REF_COLOR, 'reference'));
    _ensurePlot(onRunPage ? 'plot-run-adc' : 'plot-adc', traces,
      { ..._LAYOUT_BASE,
        xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'ADC (counts)', font: { size: 10 } }, range: [lo, hi] },
        yaxis: { ..._LAYOUT_BASE.yaxis, rangemode: 'tozero', title: { text: 'hits', font: { size: 10 } } },
      }
    );
  }

  if (onRunPage) return;

  // ── Hit rate per VMM: a VMM or hybrid that stops sending shows up here ───
  _updateRatePerVmm(snap.rate_per_vmm);

  // ── Channel occupancy heatmap ─────────────────────────────────────────────
  const vmms = Object.keys(snap.channels_per_vmm);
  if (vmms.length) {
    _ensurePlot('plot-occupancy',
      [{ z: Object.values(snap.channels_per_vmm), y: vmms.map(vmmLabel), type: 'heatmap',
         colorscale: 'Viridis', showscale: true,
         colorbar: { thickness: 8, outlinewidth: 0, tickfont: { size: 9 } },
       }],
      { ..._LAYOUT_BASE,
        xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'channel', font: { size: 10 } } },
        yaxis: { ..._LAYOUT_BASE.yaxis },     // a copy: Plotly stores the axis type in it
        margin: { ..._LAYOUT_BASE.margin, l: 90 },
      },
      point => selectChannel(vmms[point.pointIndex[0]], point.x, true)
    );
  }

  // ── Charge spectrum per VMM ───────────────────────────────────────────────
  _updateAdcPerVmm(snap);

  // ── Channel × ADC (all VMMs) and per-VMM heatmaps ─────────────────────────
  _updateChAdcPlots(snap);

  // ── BCID and TDC histograms per VMM ───────────────────────────────────────
  _updateVmmHistogram('plot-bcid-vmm', snap.bcid_per_vmm,
    Array.from({ length: 128 }, (_, i) => i * 32), 'BCID', _sv.ref?.bcid_per_vmm);
  _updateVmmHistogram('plot-tdc-vmm', snap.tdc_per_vmm,
    Array.from({ length: 256 }, (_, i) => i), 'TDC', _sv.ref?.tdc_per_vmm);

  updateChannelView(snap);
  updateStripPlots(snap.strips);
  _drawComparison(snap);
}

function _updateRatePerVmm(rates) {
  if (!rates || !rates.t.length) return;
  const x = rates.t.map(t => new Date(t * 1000));
  const traces = Object.entries(rates.hz).map(([key, y], i) => ({
    x, y, name: vmmLabel(key), type: 'scatter', mode: 'lines',
    line: { color: PLOT_COLORS[i % PLOT_COLORS.length], width: 1.3 } }));
  _ensurePlot('plot-rate-vmm', traces, {
    ..._LAYOUT_BASE,
    xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'time', font: { size: 10 } } },
    yaxis: { ..._LAYOUT_BASE.yaxis, rangemode: 'tozero', title: { text: 'Hz', font: { size: 10 } } },
    legend: { font: { size: 10 }, bgcolor: 'transparent' }, showlegend: true,
  });
}

// Keys from the server look like "2.5": FEC 2, VMM 5 (the FEC ID in the data: last IP byte modulo 16)
function vmmLabel(key) {
  const [fec, vmm] = key.split('.');
  return `FEC ${fec} VMM ${vmm}`;
}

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
  const traces = Object.entries(snap.adc_per_vmm).map(([key, counts], i) => 
    _histogram(xs, counts.slice(lo, hi + 1), PLOT_COLORS[i % PLOT_COLORS.length], vmmLabel(key)));
  _addReference(traces, snap.adc_per_vmm, _sv.ref?.adc_per_vmm, lo, hi, xs);

  _ensurePlot('plot-adc-vmm', traces, {
    ..._LAYOUT_BASE,
    
    xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: 'ADC (counts)', font: { size: 10 } }, range: [lo, hi] },
    yaxis: { ..._LAYOUT_BASE.yaxis, rangemode: 'tozero', title: { text: 'hits', font: { size: 10 } } },
    legend: { font: { size: 10 }, bgcolor: 'transparent' },
    showlegend: true,
  });
}

// Dotted reference spectra, each in the colour of its VMM and scaled to its number of hits
function _addReference(traces, perVmm, refPerVmm, lo, hi, xs) {
  if (!refShown() || !refPerVmm) return;
  Object.entries(perVmm).forEach(([key, counts], i) => {
    const ref = refScaled(refPerVmm[key], counts);
    if (ref) traces.push(refTrace(xs, ref.slice(lo, hi + 1), PLOT_COLORS[i % PLOT_COLORS.length], 'ref. ' + vmmLabel(key)));
  });
}

// Shared layout for BCID/TDC histogram placeholders
function _vmmHistLayout(xTitle) {
  return {
    ..._LAYOUT_BASE, 
    xaxis: { ..._LAYOUT_BASE.xaxis, title: { text: xTitle, font: { size: 10 } } },
    yaxis: { ..._LAYOUT_BASE.yaxis, rangemode: 'tozero', title: { text: 'hits',  font: { size: 10 } } },
    legend: { font: { size: 10 }, bgcolor: 'transparent' }, showlegend: true,
  };
}

// Generic overlaid bar histogram per VMM (reused for BCID, TDC)
function _updateVmmHistogram(plotId, perVmm, xLabels, xTitle, refPerVmm) {
  const layout = _vmmHistLayout(xTitle);

  if (!perVmm || !Object.keys(perVmm).length) {
    _ensurePlot(plotId, [], {
      ...layout,
      annotations: [{ text: 'Waiting for data…', showarrow: false,
        font: { size: 11, color: '#666' }, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5 }],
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
        font: { size: 11, color: '#666' }, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5 }],
    });
    return;
  }
  lo = Math.max(0, lo - 2); hi = Math.min(xLabels.length - 1, hi + 2);

  const xs = xLabels.slice(lo, hi + 1);
  const traces = Object.entries(perVmm).map(([key, counts], i) => 
    _histogram(xs, counts.slice(lo, hi + 1), PLOT_COLORS[i % PLOT_COLORS.length], vmmLabel(key)));
  _addReference(traces, perVmm, refPerVmm, lo, hi, xs);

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
      box.innerHTML = `<div class="plot-title">Channel × ADC — ${vmmLabel(vid)}</div>
                       <div id="${plotId}" style="height:240px"></div>`;
      wrap.appendChild(box);
    }

    _ensurePlot(plotId,
      [{ z: mat, x: chLabels, y: _ADC_BIN_LABELS,
         type: 'heatmap', colorscale: 'Viridis', showscale: true,
         colorbar: heatColorbar }],
      heatLayout,
      point => selectChannel(vid, point.x, true)
    );
  }
}
