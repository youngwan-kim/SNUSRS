// Calibration tab. The server runs the calibrations (backend/calibration); this page has the
// settings, the progress, and the plots of the last result, which every window can see.

const _VMM = ['vmm', 'VMM', 'all'];
const _ONE_VMM = ['vmm', 'VMM', 'one'];
const _ACQ = ms => ['acq_ms', 'Time per step [ms]', ms, 50, 100000];

// Parameters: [name, label, default, min, max], a list of choices, or a tick box
const CALIBRATIONS = {
  health: { title: 'Health check (test pulses)',
    params: [_VMM, ['acq_ms', 'Pulse time [ms]', 1000, 100, 100000], ['pulser_dac', 'Pulser DAC (0 = automatic)', 0, 0, 1023]],
    text: 'Sends test pulses to every channel, with the threshold half-way up the pulse, and compares each channel '
      + 'with the others of its VMM (dead, weak) and its charge with the last health check (changed by more than 10 %). '
      + 'Takes a few seconds. Nothing is changed in the configuration.' },
  pedestal: { title: 'Pedestal', params: [_VMM],
    text: 'Reads the baseline of every channel with the ADC on the hybrid.' },
  threshold: { title: 'Threshold: measure', params: [_VMM],
    text: 'Reads pedestal and threshold of every channel, with the trims as configured.' },
  threshold_mv: { title: 'Threshold: calibrate in mV',
    params: [_VMM, ['target_mv', 'Threshold above pedestal [mV]', 40, 1, 500]],
    text: 'Finds the global threshold (sdt) and the channel trims (sd) that put every channel at the same '
      + 'height above its own pedestal. Takes a minute or more per VMM.' },
  noise_trim: { title: 'Threshold: trim noisy channels',
    params: [_VMM, ['max_counts', 'Noisy from [hits per step]', 10, 1, 1e9], _ACQ(1000),
      ['mask', 'Mask channels that stay noisy', false]],
    text: 'Takes data without test pulses and raises the threshold of noisy channels with their trim (sd). '
      + 'A channel with trim 0 already has its highest threshold and can only be masked, so calibrate in mV first. '
      + 'Switch off beam and sources: every hit counts as noise.' },
  scurve: { title: 'S-curve',
    params: [_ONE_VMM, ['scan', 'Scan', [['threshold', 'Threshold DAC'], ['pulser', 'Pulser DAC']]],
      ['pulser_dac', 'Pulser DAC (0 = automatic)', 0, 0, 1023],
      ['threshold_dac', 'Threshold DAC (0 = automatic)', 0, 0, 1023],
      ['width', 'Scan width [DAC steps]', 60, 20, 200], _ACQ(1000)],
    text: 'Measures the hit rate of test pulses while one DAC is scanned, and fits the edge of every channel.' },
  latency_reset: { title: 'Reset latency', latency: true,
    text: 'Compares the BCID of test pulse hits with the BC counter of the FEC for latency_reset 42–56.' },
  latency_tp: { title: 'Test pulse latency', latency: true,
    text: 'Compares the BCID of test pulse hits with the time of the pulse for tp_latency 60–74.' },
  pulser_dac: { title: 'Pulser DAC', params: [_VMM],
    text: 'Measures the pulser DAC at 11 settings.' },
  threshold_dac: { title: 'Threshold DAC', params: [_VMM],
    text: 'Measures the threshold DAC at 11 settings.' },
};
for (const c of Object.values(CALIBRATIONS)) {
  if (c.latency) c.params = [['channel', 'Channel with test pulse', 8, 0, 63],
    ['threshold_dac', 'Threshold DAC (−1 = 243, 0 = as configured)', -1, -1, 1023], _ACQ(500)];
}

const _calibEl = name => document.getElementById('calib-' + name);
const _calibKind = _calibEl('kind');
_calibKind.append(...Object.entries(CALIBRATIONS).map(([kind, c]) => new Option(c.title, kind)));

// ── Settings ─────────────────────────────────────────────────────────────────

function _vmmOptions(all) {
  const options = all ? [new Option('All', 'all')] : [];
  for (const fec of App.config?.fecs || []) {
    for (const hybrid of fec.hybrids || []) {
      for (const i of [0, 1]) {
        const n = 2 * hybrid.hybrid + i;
        if (`vmm${i}` in hybrid) options.push(new Option(`FEC ${fec.fec} VMM ${n}`, `${fec.fec}.${n}`));
      }
    }
  }
  return options;
}

function _paramInput([name, , value, min, max]) {
  let input;
  if (name === 'vmm' || Array.isArray(value)) {
    input = document.createElement('select');
    input.append(...(name === 'vmm' ? _vmmOptions(value === 'all') : value.map(([v, text]) => new Option(text, v))));
  } else {
    input = document.createElement('input');
    if (typeof value === 'boolean') Object.assign(input, { type: 'checkbox', checked: value });
    else Object.assign(input, { type: 'number', min, max, value });
  }
  input.id = 'calib-param-' + name;
  return input;
}

function _showCalibForm() {
  const c = CALIBRATIONS[_calibKind.value];
  _calibEl('text').textContent = c.text;
  _calibEl('params').replaceChildren(...c.params.flatMap(p => {
    const input = _paramInput(p);
    const label = Object.assign(document.createElement('label'), { textContent: p[1], htmlFor: input.id });
    return [label, input];
  }));
}
_calibKind.addEventListener('change', _showCalibForm);

// When another configuration is loaded the list of VMMs changes
function refreshCalibVmms() {
  const select = document.getElementById('calib-param-vmm');
  if (!select) return;
  const chosen = select.value;
  select.replaceChildren(..._vmmOptions(CALIBRATIONS[_calibKind.value].params[0] === _VMM));
  if ([...select.options].some(o => o.value === chosen)) select.value = chosen;
}

function _readParams() {
  return Object.fromEntries(CALIBRATIONS[_calibKind.value].params.map(([name, label]) => {
    const input = document.getElementById('calib-param-' + name);
    if (input.type === 'checkbox') return [name, input.checked];
    if (input.type !== 'number') return [name, input.value];
    if (input.value === '' || !input.checkValidity()) {
      throw new Error(`${label}: enter a whole number from ${input.min} to ${input.max}`);
    }
    return [name, Number(input.value)];
  }));
}

_calibEl('start-btn').addEventListener('click', async () => {
  try {
    const params = _readParams();
    await syncConfig();
    await apiPost('/api/calib/start', { kind: _calibKind.value, params });
  } catch (e) { toast(e.message, 'err'); }
});

_calibEl('stop-btn').addEventListener('click', async () => {
  try { await apiPost('/api/calib/stop'); } catch (e) { toast(e.message, 'err'); }
});

_calibEl('apply-btn').addEventListener('click', async () => {
  try {
    await apiPost('/api/calib/apply');
    toast('Applied. Use Configure to send it and Save to keep it.');
  } catch (e) { toast(e.message, 'err'); }
});

// ── State ────────────────────────────────────────────────────────────────────

let _shownResult = null, _drawn = true, _result = null;
const _calibVisible = () => document.getElementById('page-calib').classList.contains('active');

function renderCalibState(state, enable) {
  const c = state.calib, run = state.run;
  if (!c) {      // the page files are read from disk, so they can be newer than the running server
    _calibEl('status').textContent = 'The server is older than this page. Restart it to use the calibrations.';
    _calibEl('status').className = 'note error';
    return;
  }
  enable('calib-start-btn', hasControl() && state.revision > 0 && !state.busy && !c.active
    && !state.acq_running && !run.active && !run.message);
  enable('calib-stop-btn', hasControl() && c.active && !c.stopping);
  enable('health-btn', hasControl() && state.revision > 0 && !state.busy && !c.active
    && !state.acq_running && !run.active && !run.message);
  enable('calib-apply-btn', hasControl() && c.can_apply && !state.busy && !run.active && !run.message);
  _calibEl('progress').value = c.active ? c.progress : 0;
  const title = CALIBRATIONS[c.kind]?.title;
  const status = _calibEl('status');
  status.textContent = c.active ? `${title}: ${c.stopping ? 'stopping' : c.step}`
    : c.message ? `${title}: ${c.message}`
    : c.can_apply ? 'The new settings are not in the configuration yet. Check the plots, then press Apply.'
    : c.applied ? 'Applied to the configuration.' : '';
  status.className = c.message && !c.active ? 'note error' : 'note';
  if (c.result_id !== _shownResult) _loadResult(c.result_id);
}

async function _loadResult(id) {
  _shownResult = id;
  try { _result = id === null ? null : await apiGet('/api/calib/result'); }
  catch (e) { _shownResult = null; return; }
  _drawn = false;
  if (_calibVisible()) renderCalib();
}

// Plots have no size while the page is hidden, so they are drawn when it is opened
function renderCalib() {
  if (_drawn) return;
  _drawn = true;
  const area = _calibEl('results');
  area.querySelectorAll('.js-plotly-plot').forEach(Plotly.purge);
  area.replaceChildren();
  _calibEl('result-title').textContent = '';
  if (!_result) return;
  _calibEl('result-title').textContent =
    `${_result.title}, ${new Date(_result.time * 1000).toLocaleString('sv-SE')}, ${_result.config_name ?? ''}`
    + (_result.lost_frames ? ` — ${_result.lost_frames} frames lost, the counts are too low` : '');
  _DRAW[_result.kind](_result.result);
  window.dispatchEvent(new Event('resize'));    // the first plots were drawn before the others took their space
}

// ── Plots ────────────────────────────────────────────────────────────────────

const _CHANNELS = [...Array(64).keys()];
const _BLUE = PLOT_COLORS[0], _RED = PLOT_COLORS[1], _GREEN = PLOT_COLORS[2], _ORANGE = PLOT_COLORS[3];

// One framed plot; returns the function that replaces its contents
function _calibPlot(title, note = '') {
  const box = document.createElement('div'), plot = document.createElement('div');
  box.className = 'plot-box';
  plot.style.height = '260px';
  const add = (cls, text) => Object.assign(document.createElement('div'), { className: cls, textContent: text });
  box.append(add('plot-title', title), plot, add('calib-stat-row', note));
  _calibEl('results').append(box);
  return { box, draw(traces, xTitle, yTitle, layout = {}) {
    Plotly.react(plot, traces, {
      ...PLOT_LAYOUT, showlegend: traces.filter(t => t.name).length > 1,
      legend: { orientation: 'h', x: 0, y: 1.02, yanchor: 'bottom', bgcolor: 'rgba(0,0,0,0)' },
      margin: { l: 56, r: 14, t: 28, b: 38 }, ...layout,
      xaxis: { ...PLOT_LAYOUT.xaxis, title: { text: xTitle }, ...layout.xaxis },
      yaxis: { ...PLOT_LAYOUT.yaxis, title: { text: yTitle }, ...layout.yaxis },
    }, { responsive: true, displayModeBar: false });
  } };
}

const _steps = (y, name, color) => ({ x: _CHANNELS, y, name, mode: 'lines', line: { color, width: 1.5, shape: 'hvh' } });
const _level = (value, name) => ({ x: [0, 63], y: [value, value], name, mode: 'lines', line: { color: _RED, width: 1, dash: 'dash' } });
const _CH_AXIS = { xaxis: { range: [-1, 64] } };

function _spread(values) {
  const v = values.filter(x => x != null);
  if (!v.length) return 'no readings';
  const mean = v.reduce((a, b) => a + b, 0) / v.length;
  const rms = Math.sqrt(v.reduce((a, b) => a + (b - mean) ** 2, 0) / v.length);
  const missing = values.length - v.length;
  return `mean ${mean.toFixed(1)} mV, RMS ${rms.toFixed(1)} mV, range ${Math.min(...v)}–${Math.max(...v)} mV`
    + (missing ? `, ${missing} readings failed` : '');
}
const _minus = (a, b) => a.map((v, i) => (v == null || b[i] == null ? null : v - b[i]));
const _list = channels => channels.length ? channels.join(', ') : 'none';

function _drawDac(result, name) {
  for (const v of result.vmms) {
    const lo = v.dac.indexOf(200), hi = v.dac.indexOf(1000);
    const slope = (v.mv[hi] - v.mv[lo]) / (v.dac[hi] - v.dac[lo]);
    const ok = v.mv[hi] != null && v.mv[lo] != null;
    _calibPlot(v.label, ok ? `${slope.toFixed(3)} mV per step, offset ${(v.mv[hi] - slope * v.dac[hi]).toFixed(1)} mV`
      : 'readings failed')
      .draw([{ x: v.dac, y: v.mv, mode: 'lines+markers', line: { color: _BLUE, width: 1.5 } }],
        `${name} setting`, `${name} [mV]`);
  }
}

const _DRAW = {
  health(r) {
    const when = r.compared_with ? new Date(r.compared_with * 1000).toLocaleString('sv-SE') : null;
    for (const v of r.vmms) {
      const old = v.previous;
      _calibPlot(`${v.label}: test pulse hits`,
        (v.median ? `Median ${Math.round(v.median)} hits (${v.rate_hz} Hz). ` : 'No test pulse hits. ')
        + `Dead: ${_list(v.dead)}${v.newly_dead.length ? ` (new: ${_list(v.newly_dead)})` : ''}. Weak: ${_list(v.weak)}. `
        + `Masked: ${_list(v.masked)}.`)
        .draw([...(old ? [_steps(old.hits, `Before (${when})`, _ORANGE)] : []), _steps(v.hits, 'Now', _BLUE)],
          'channel', 'hits', { ..._CH_AXIS, yaxis: { rangemode: 'tozero' } });
      const changed = v.changed.map(c => `${c.channel} (${c.before} → ${c.after})`);
      _calibPlot(`${v.label}: mean charge`,
        old ? `Changed by more than 10 %: ${changed.length ? changed.join(', ') : 'none'}`
          : 'No earlier health check with the same settings to compare with.')
        .draw([...(old ? [_steps(old.adc_mean, `Before (${when})`, _ORANGE)] : []), _steps(v.adc_mean, 'Now', _BLUE)],
          'channel', 'ADC', _CH_AXIS);
    }
  },

  pulser_dac: r => _drawDac(r, 'Pulser DAC'),
  threshold_dac: r => _drawDac(r, 'Threshold DAC'),

  pedestal(r) {
    for (const v of r.vmms) {
      _calibPlot(v.label, _spread(v.pedestal)).draw([_steps(v.pedestal, 'Pedestal', _BLUE)], 'channel', 'pedestal [mV]', _CH_AXIS);
    }
  },

  threshold(r) {
    for (const v of r.vmms) {
      const above = _minus(v.threshold, v.pedestal);
      _calibPlot(v.label, 'Threshold above pedestal: ' + _spread(above)).draw([
        _steps(v.threshold, 'Threshold', _BLUE), _steps(v.pedestal, 'Pedestal', _ORANGE),
        _steps(above, 'Above pedestal', _GREEN)], 'channel', 'mV', _CH_AXIS);
    }
  },

  threshold_mv(r) {
    for (const v of r.vmms) {
      const reached = v.reached.filter(x => x != null);
      const off = _CHANNELS.filter(ch => v.reached[ch] == null || Math.abs(v.reached[ch] - v.target_mv) > 2);
      _calibPlot(`${v.label}: threshold above pedestal`, `${_spread(v.reached)}. More than 2 mV off: ${_list(off)}`)
        .draw([_steps(v.reached, 'Reached', _GREEN), _level(v.target_mv, 'Target')], 'channel', 'mV',
          { ..._CH_AXIS, yaxis: { range: [Math.min(v.target_mv - 10, ...reached) - 2, Math.max(v.target_mv + 10, ...reached) + 2] } });
      _calibPlot(`${v.label}: trims`, `New global threshold sdt = ${v.sdt}`)
        .draw([_steps(v.trims, 'sd', _BLUE)], 'channel', 'trim sd', { ..._CH_AXIS, yaxis: { range: [-1, 32] } });
    }
  },

  noise_trim(r) {
    for (const v of r.vmms) {
      // markers, because a single noisy channel between empty ones has no line; 0 is not on a log axis
      const counts = (y, name, color, size) => ({ x: _CHANNELS, y: y.map(n => n || null), name, mode: 'markers', marker: { color, size } });
      _calibPlot(`${v.label}: noise`, `Still noisy: ${_list(v.still_noisy)}. Newly masked: ${_list(v.masked)}`)
        .draw([counts(v.counts_before, 'Before', _ORANGE, 9), counts(v.counts_after, 'After', _BLUE, 5),
          _level(v.max_counts, 'Limit')], 'channel', 'hits', { ..._CH_AXIS, yaxis: { type: 'log' } });
      const changed = _CHANNELS.filter(ch => v.trims[ch] !== v.trims_before[ch]);
      _calibPlot(`${v.label}: trims`, `Changed: ${_list(changed)}`)
        .draw([_steps(v.trims_before, 'Before', _ORANGE), _steps(v.trims, 'After', _BLUE)], 'channel', 'trim sd',
          { ..._CH_AXIS, yaxis: { range: [-1, 32] } });
    }
  },

  scurve(r) {
    const axis = (r.scan === 'threshold' ? 'threshold' : 'pulser') + ' DAC [mV]';
    const hits = _CHANNELS.filter(ch => r.rate_khz[ch].some(v => v > 0));
    const fitted = _CHANNELS.filter(ch => r.fits[ch]);
    const unfitted = hits.filter(ch => !r.fits[ch]);
    const fixed = r.scan === 'threshold' ? `Pulser DAC ${r.pulser_dac}` : `Threshold DAC ${r.threshold_dac}`;

    const curves = _calibPlot(`${r.label}: S-curves`, `${fixed}${r.fixed_mv == null ? '' : ` (${r.fixed_mv} mV)`}. `
      + `${fitted.length} of ${hits.length} channels with hits fitted.`
      + (unfitted.length ? ` Edge not completely inside the scan, try a larger width: ${_list(unfitted)}` : ''));
    const select = document.createElement('select');
    select.append(new Option('all channels', ''), ..._CHANNELS.map(ch => new Option(`channel ${ch}`, ch)));
    curves.box.append(select);
    const draw = () => {
      const one = select.value !== '';
      const traces = (one ? [Number(select.value)] : hits).flatMap(ch => {
        const rate = r.rate_khz[ch], fit = r.fits[ch];
        const data = { x: r.mv, y: rate, mode: one ? 'markers' : 'lines', text: `channel ${ch}`, hoverinfo: 'x+y+text',
          opacity: one ? 1 : 0.5, marker: { color: _BLUE, size: 5 }, line: { color: _BLUE, width: 1 } };
        if (!one) return [data];
        // √n of the hits counted
        data.error_y = { type: 'data', array: rate.map(v => Math.sqrt(v * r.acq_ms) / r.acq_ms), thickness: 1, width: 2 };
        data.name = 'Data';
        if (!fit) return [data];
        const lo = Math.min(...r.mv), hi = Math.max(...r.mv), sign = r.scan === 'threshold' ? 1 : -1;
        const x = [...Array(201).keys()].map(i => lo + (hi - lo) * i / 200);
        const y = x.map(v => fit.offset + fit.scale * 0.5 * _erfc(sign * (v - fit.mean) / (Math.SQRT2 * fit.sigma)));
        return [data, { x, y, name: 'Fit', mode: 'lines', line: { color: _RED, width: 1.5 } }];
      });
      curves.draw(traces, axis, 'rate [kHz]', { yaxis: { rangemode: 'tozero' } });
    };
    select.addEventListener('change', draw);
    draw();

    const points = (value, error, color) => [{ x: fitted, y: fitted.map(ch => r.fits[ch][value]), mode: 'markers',
      marker: { color, size: 5 }, error_y: { type: 'data', array: fitted.map(ch => r.fits[ch][error]), thickness: 1, width: 2 } }];
    _calibPlot(`${r.label}: 50 % point`, 'Bars: error of the fit')
      .draw(points('mean', 'mean_error', _BLUE), 'channel', axis, _CH_AXIS);
    _calibPlot(`${r.label}: noise (width of the edge)`, 'Bars: error of the fit')
      .draw(points('sigma', 'sigma_error', _GREEN), 'channel', 'sigma [mV]', { ..._CH_AXIS, yaxis: { rangemode: 'tozero' } });
  },

  latency_reset: r => _drawLatency(r, 'BCID − BC counter'),
  latency_tp: r => _drawLatency(r, 'BCID − BCID of the pulse'),
};

function _drawLatency(r, yTitle) {
  for (const f of r.fecs) {
    const traces = [{ x: r.settings, y: f.offsets, name: 'Measured', mode: 'lines+markers', line: { color: _BLUE, width: 1.5 } }];
    if (f.best !== null) {
      traces.push({ x: [f.best], y: [f.offsets[r.settings.indexOf(f.best)]], name: 'Best', mode: 'markers',
        marker: { color: _RED, size: 12, symbol: 'circle-open', line: { width: 2 } } });
    }
    _calibPlot(f.label, f.best !== null ? `Best ${r.register} = ${f.best}`
      : f.hits ? 'No setting brings the BCIDs together. Nothing to apply.' : 'No hits from this FEC')
      .draw(traces, r.register, yTitle, { xaxis: { dtick: 1 } });
  }
}

// Abramowitz & Stegun 7.1.26, error below 1.5e-7
function _erfc(x) {
  const t = 1 / (1 + 0.3275911 * Math.abs(x));
  const y = ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return x < 0 ? 2 - y : y;
}

_showCalibForm();

// DAQ → Health check: start it with the default settings
document.getElementById('health-btn').addEventListener('click', () => {
  document.querySelector('nav a[data-page="calib"]').click();
  _calibKind.value = 'health';
  _showCalibForm();
  _calibEl('start-btn').click();
});
