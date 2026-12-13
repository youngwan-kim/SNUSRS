// ── I2C / Temperature panel ──────────────────────────────────────────────────

let _i2cPollTimer = null;
let _tempHistory  = {};   // label → [{t, val}]

document.getElementById('i2c-read-btn').addEventListener('click', readI2C);

document.getElementById('i2c-auto-chk').addEventListener('change', function() {
  if (this.checked) {
    const secs = parseInt(document.getElementById('i2c-interval-sel').value, 10) * 1000;
    readI2C();
    _i2cPollTimer = setInterval(readI2C, secs);
    document.getElementById('i2c-status').textContent = 'polling';
    document.getElementById('i2c-status').className = 'status-pill ok';
  } else {
    clearInterval(_i2cPollTimer);
    _i2cPollTimer = null;
    document.getElementById('i2c-status').textContent = 'idle';
    document.getElementById('i2c-status').className = 'status-pill idle';
  }
});

async function readI2C() {
  if (!hasControl()) return;
  try { await apiPost('/api/fec/i2c_status'); }
  catch (e) { toast('ADC read error: ' + e.message, 'err'); }
}

// Readings arrive with the state, so every window shows them
let _lastReading = null;
function renderReadings(readings) {
  if (!readings || readings.time === _lastReading) return;
  _lastReading = readings.time;
  renderI2CTable(readings.values);
  updateTempHistory(readings.values, new Date(readings.time * 1000));
  renderTempPlot();
}

function renderI2CTable(readings) {
  const tbl = document.getElementById('i2c-table');
  if (!Object.keys(readings).length) {
    tbl.innerHTML = '<p style="color:var(--text-dim);font-size:.8rem">No readings yet.</p>';
    return;
  }
  let html = `<table style="border-collapse:collapse;font-size:.8rem;font-family:var(--mono);width:100%">
    <thead><tr style="background:var(--card)">
      <th style="padding:.3rem .6rem;text-align:left;color:var(--text-dim)">VMM</th>
      <th style="padding:.3rem .6rem;text-align:left;color:var(--text-dim)">Signal</th>
      <th style="padding:.3rem .6rem;text-align:right;color:var(--text-dim)">Temperature (°C)</th>
      <th style="padding:.3rem .6rem;text-align:right;color:var(--text-dim)">Raw MO (mV)</th>
    </tr></thead><tbody>`;

  for (const [label, vals] of Object.entries(readings)) {
    const temp = vals.temp_c ?? '—';
    const raw  = vals.raw_mv ?? '—';
    let tempColor = 'var(--text)';
    let bg = '';
    if (typeof temp === 'number') {
      if (temp > 70)       { tempColor = 'var(--err)';  bg = '#f9d0cc'; }
      else if (temp > 60)  { tempColor = 'var(--warn)'; bg = '#fde4c0'; }
      else if (temp > 40)  { tempColor = '#7a6000';     bg = '#fdf6d0'; }
    }
    html += `<tr style="border-bottom:1px solid var(--border);${bg ? 'background:'+bg : ''}">
      <td style="padding:.25rem .6rem">${label}</td>
      <td style="padding:.25rem .6rem">${vals.signal}</td>
      <td style="padding:.25rem .6rem;text-align:right;color:${tempColor};font-weight:600">${temp}</td>
      <td style="padding:.25rem .6rem;text-align:right;color:var(--text-dim)">${raw}</td>
    </tr>`;
  }
  html += '</tbody></table>';
  tbl.innerHTML = html;
}

function updateTempHistory(readings, timestamp) {
  for (const [label, vals] of Object.entries(readings)) {
    if (vals.temp_c == null) continue;
    if (!_tempHistory[label]) _tempHistory[label] = [];
    _tempHistory[label].push({ t: timestamp, v: vals.temp_c });
    if (_tempHistory[label].length > 200) _tempHistory[label].shift();
  }
}

let _tempPlotInit = false;
function renderTempPlot() {
  const el = document.getElementById('plot-temp');
  if (!el || !Object.keys(_tempHistory).length) return;

  const traces = Object.entries(_tempHistory).map(([label, pts], i) => ({
    x: pts.map(p => p.t),
    y: pts.map(p => p.v),
    type: 'scatter', mode: 'lines+markers',
    name: label,
    line: { color: PLOT_COLORS[i % PLOT_COLORS.length], width: 1.5 },
    marker: { size: 4 },
  }));

  const layout = {
    ...PLOT_LAYOUT,
    xaxis: { ...PLOT_LAYOUT.xaxis },
    yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: 'Temperature (°C)', font: { size: 10 } } },
    legend: { font: { size: 10 }, bgcolor: 'transparent' },
    showlegend: true,
    shapes: [
      // warning threshold at 60°C
      { type: 'line', x0: 0, x1: 1, xref: 'paper', y0: 60, y1: 60,
        line: { color: '#ff9800', width: 1, dash: 'dot' } },
      // danger threshold at 70°C
      { type: 'line', x0: 0, x1: 1, xref: 'paper', y0: 70, y1: 70,
        line: { color: '#f44336', width: 1, dash: 'dot' } },
    ],
  };

  const opts = { responsive: true, displayModeBar: false };
  if (!_tempPlotInit) {
    Plotly.newPlot(el, traces, layout, opts);
    _tempPlotInit = true;
  } else {
    Plotly.react(el, traces, layout, opts);
  }
}
