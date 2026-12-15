// ── Housekeeping: front-end table, alarms and temperatures (Live monitor tab) ──
// The server reads the hardware and raises the alarms; this only shows what it reports.

const LINK_TEXT = { unknown: '—', linked: 'linked', error: 'down', cfg: 'configured', acq: 'taking data' };

const _esc = text => String(text ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const _clock = seconds => new Date(seconds * 1000).toLocaleTimeString('en-GB');

function _tempCell(reading, limits) {
  if (!reading) return '<td class="num">—</td>';
  if (reading.raw_mv == null) return '<td class="num hk-err" title="No reply from the ADC">no reply</td>';
  if (reading.temp_c == null) {
    return `<td class="num dim" title="sm5_sm0 selects ${_esc(reading.signal)}: ${reading.raw_mv} mV">${_esc(reading.signal)}</td>`;
  }
  const t = reading.temp_c;
  const cls = t >= limits.temp_error_c ? 'hk-err' : t >= limits.temp_warning_c ? 'hk-warn' : '';
  return `<td class="num ${cls}" title="${reading.raw_mv} mV">${t.toFixed(1)}</td>`;
}

function _renderFrontEnd(state) {
  const body = document.getElementById('hk-body');
  const fecs = App.config?.fecs || [];
  if (!fecs.length) {
    body.innerHTML = '<tr><td colspan="8" class="dim">No configuration loaded.</td></tr>';
    return;
  }
  const hk = state.housekeeping || {}, limits = hk.limits || {};
  const values = state.readings?.values || {};
  const rows = [];
  for (const fec of fecs) {
    const s = state.fecs?.[fec.fec] || {}, data = hk.data?.[fec.fec];
    const reach = s.reachable == null ? '—' : s.reachable ? 'answers' : '<span class="hk-err">no reply</span>';
    rows.push(`<tr class="hk-fec"><td>FEC ${fec.fec} <span class="dim">${_esc(fec.ip_fec)}</span></td>
      <td>${reach}</td><td>${_esc(s.system?.firmware ?? '—')}</td>
      <td class="mono">${_esc(s.system?.mac ?? '')}</td><td></td><td></td>
      <td class="num">${data ? data.frames.toLocaleString() : '—'}</td>
      <td class="num${data?.lost_frames ? ' hk-warn' : ''}">${data ? data.lost_frames.toLocaleString() : '—'}</td></tr>`);
    for (const hyb of fec.hybrids || []) {
      const h = hyb.hybrid, link = s.hybrids?.[h] || 'unknown', info = s.hybrid_info?.[h];
      const number = s.links?.[h];
      const id = info?.id || '';
      rows.push(`<tr><td class="hk-hyb">Hybrid ${h}${info ? ` <span class="dim">position ${info.geo}</span>` : ''}</td>
        <td class="${link === 'error' ? 'hk-err' : ''}">${LINK_TEXT[link] || link}${number != null ? ` <span class="dim">(${number})</span>` : ''}</td>
        <td>${_esc(info?.firmware ?? '—')}</td>
        <td class="mono" title="${_esc(id)}">${id ? _esc(id.slice(0, 8) + '…' + id.slice(-4)) : ''}</td>
        ${_tempCell(values[`${fec.fec}.${h}.0`], limits)}${_tempCell(values[`${fec.fec}.${h}.1`], limits)}
        <td></td><td></td></tr>`);
    }
  }
  body.innerHTML = rows.join('');

  const mode = { run: 'during runs', always: 'continuously', off: 'only with Read now' }[limits.mode];
  document.getElementById('hk-note').textContent =
    (hk.last_read ? `Last read ${_clock(hk.last_read)}. ` : 'Not read yet. ')
    + `The hardware is read ${mode}` + (limits.mode === 'off' ? '.' : `, every ${limits.interval_s} s.`);
}

function _renderAlarms(hk) {
  const alarms = hk?.alarms || [];
  const list = document.getElementById('alarm-list');
  list.innerHTML = alarms.length ? alarms.map(a => {
    const status = !a.active ? 'gone' : a.acknowledged ? 'acknowledged' : '';
    return `<li class="alarm-${a.level}${status ? ' alarm-done' : ''}" title="First ${_clock(a.first)}, last ${_clock(a.last)}">
      <span class="alarm-time">${_clock(a.first)}</span> ${_esc(a.text)}${status ? ` <span class="dim">(${status})</span>` : ''}</li>`;
  }).join('') : '<li class="dim">No alarms.</li>';

  const open = alarms.filter(a => !a.acknowledged);
  const errors = open.filter(a => a.level === 'error').length, warnings = open.length - errors;
  const summary = document.getElementById('alarm-summary');
  const parts = [errors && `${errors} error${errors > 1 ? 's' : ''}`, warnings && `${warnings} warning${warnings > 1 ? 's' : ''}`].filter(Boolean);
  summary.textContent = parts.length ? parts.join(', ') : alarms.length ? 'Acknowledged' : 'No alarms';
  summary.className = errors ? 'alarm-error' : warnings ? 'alarm-warning' : '';
  document.getElementById('alarm-box').classList.toggle('alarm-on', errors > 0);
}

// ── Temperature history: fetched when there is a new reading ─────────────────

let _historyRead = undefined;

async function _updateTemperaturePlot(hk) {
  if (!hk || hk.last_read === _historyRead) return;
  _historyRead = hk.last_read;
  let history;
  try { history = await apiGet('/api/housekeeping/history'); } catch (e) { return; }
  const traces = Object.entries(history).map(([key, points], i) => {
    const [fec, hybrid, vmm] = key.split('.');
    return {
      x: points.map(p => new Date(p[0] * 1000)), y: points.map(p => p[1]),
      type: 'scatter', mode: 'lines+markers', name: `FEC ${fec} VMM ${2 * hybrid + Number(vmm)}`,
      line: { color: PLOT_COLORS[i % PLOT_COLORS.length], width: 1.25 }, marker: { size: 3 },
    };
  });
  const limit = (y, color) => ({ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: y, y1: y,
                                 line: { color, width: 1, dash: 'dot' } });
  const { temp_warning_c: warn, temp_error_c: error } = hk.limits;
  const layout = {
    ...PLOT_LAYOUT,
    xaxis: { ...PLOT_LAYOUT.xaxis },
    yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: '°C' } },
    showlegend: true, legend: { orientation: 'h', y: 1.12, bgcolor: 'transparent', font: { size: 10 } },
    shapes: [limit(warn, '#a05a00'), limit(error, '#c00000')],
  };
  if (!traces.length) {
    layout.annotations = [{ text: 'No temperature readings yet', xref: 'paper', yref: 'paper',
                            x: 0.5, y: 0.5, showarrow: false, font: { color: '#777' } }];
  }
  Plotly.react('plot-temp', traces, layout, { responsive: true, displayModeBar: false });
}

// ── Called with every state ──────────────────────────────────────────────────

function renderHousekeeping(state, enable) {
  const hk = state.housekeeping, mine = hasControl();
  if (!hk) return;
  enable('hk-read-btn', mine && state.revision > 0);
  enable('alarm-ack-btn', mine && hk.alarms.length > 0);
  enable('al-save', mine);
  _renderFrontEnd(state);
  _renderAlarms(hk);
  _updateTemperaturePlot(hk);
}

// ── Buttons ──────────────────────────────────────────────────────────────────

document.getElementById('hk-read-btn').addEventListener('click', async () => {
  try { await apiPost('/api/housekeeping/read'); toast('Reading the hardware'); }
  catch (e) { toast(e.message, 'err'); }
});

document.getElementById('alarm-ack-btn').addEventListener('click', async () => {
  try { await apiPost('/api/housekeeping/acknowledge'); }
  catch (e) { toast(e.message, 'err'); }
});

document.getElementById('alarm-summary').addEventListener('click', e => {
  e.preventDefault();
  document.querySelector('nav a[data-page="monitor"]').click();
});

const _alarmFields = {
  mode: ['al-mode', 'value', String], interval_s: ['al-interval', 'value', Number],
  temp_warning_c: ['al-warn', 'value', Number], temp_error_c: ['al-error', 'value', Number],
  no_data_s: ['al-nodata', 'value', Number], lost_frames: ['al-lost', 'value', Number],
  stop_run: ['al-stop', 'checked', Boolean],
};

document.getElementById('alarm-settings-btn').addEventListener('click', () => {
  const limits = App.state?.housekeeping?.limits;
  if (!limits) return;
  for (const [key, [id, prop]] of Object.entries(_alarmFields)) document.getElementById(id)[prop] = limits[key];
  document.getElementById('al-save').title = hasControl() ? '' : 'Take control to change the settings';
  document.getElementById('alarm-dialog').showModal();
});

document.getElementById('alarm-dialog').addEventListener('close', async () => {
  if (document.getElementById('alarm-dialog').returnValue !== 'ok') return;
  const limits = {};
  for (const [key, [id, prop, type]] of Object.entries(_alarmFields)) limits[key] = type(document.getElementById(id)[prop]);
  try { await apiPut('/api/housekeeping/limits', limits); toast('Alarm settings saved'); }
  catch (e) { toast('Not saved: ' + e.message, 'err'); }
});
