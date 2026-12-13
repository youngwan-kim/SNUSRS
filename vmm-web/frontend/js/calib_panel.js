// Calibration panel — visualization follows original vmmsc (calibration_module.cpp)
// Per-VMM result panels, one plot per VMM per calibration.
'use strict';

// ── Theme (matches monitor.js) ────────────────────────────────────────────────
const _C = {
  bg:    '#0d1b2a',
  grid:  '#2a2a4a',
  text:  '#e0e0e0',
  dim:   '#8888aa',
  ok:    '#4caf50',
  err:   '#f44336',
  warn:  '#ff9800',
};
const _LAY = {
  paper_bgcolor: 'transparent',
  plot_bgcolor:  _C.bg,
  font:   { color: _C.text, size: 11 },
  margin: { l: 58, r: 16, t: 28, b: 42 },
  legend: { bgcolor: 'transparent', font: { size: 10 } },
  xaxis:  { gridcolor: _C.grid, zerolinecolor: _C.grid },
  yaxis:  { gridcolor: _C.grid, zerolinecolor: _C.grid },
};
function _lay(o) {
  return {
    ..._LAY, ...o,
    xaxis: { ..._LAY.xaxis, ...(o.xaxis || {}) },
    yaxis: { ..._LAY.yaxis, ...(o.yaxis || {}) },
    ...(o.yaxis2 ? { yaxis2: { ..._LAY.yaxis, ...(o.yaxis2 || {}) } } : {}),
  };
}
const _OPTS = { responsive: true, displayModeBar: false };

// ── Math helpers ──────────────────────────────────────────────────────────────

// Abramowitz & Stegun erf approximation (max error 1.5e-7)
function _erf(x) {
  const a = [0.254829592, -0.284496736, 1.421413741, -1.453152027, 1.061405429];
  const sign = x < 0 ? -1 : 1;
  x = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * x);
  const y = 1 - ((((a[4]*t + a[3])*t + a[2])*t + a[1])*t + a[0])*t*Math.exp(-x*x);
  return sign * y;
}
function _erfc(x) { return 1 - _erf(x); }

// 2-point slope from arrays at indices i0, i1
function _slope2(xs, ys, i0, i1) {
  const dx = xs[i1] - xs[i0];
  return dx !== 0 ? (ys[i1] - ys[i0]) / dx : 0;
}

// ── Poll helper ───────────────────────────────────────────────────────────────
async function _pollJob(jobId, onProg, onDone, onErr) {
  async function tick() {
    let job;
    try { job = await apiGet(`/api/calib/job/${jobId}`); }
    catch (e) { onErr(String(e)); return; }
    if      (job.status === 'running') { onProg(job.progress, job.step); setTimeout(tick, 800); }
    else if (job.status === 'done')    { onDone(job.result); }
    else                               { onErr(job.error || 'error'); }
  }
  setTimeout(tick, 800);
}

// ── Config helpers ────────────────────────────────────────────────────────────
function _fec() {
  const c = window.App && window.App.config;
  return c && c.fecs && c.fecs.length ? c.fecs[0] : null;
}
function _fecOrWarn() {
  const f = _fec(); if (!f) { toast('Load a config first', 'err'); } return f;
}

// ── DOM helpers ───────────────────────────────────────────────────────────────
function _card(title) {
  const d = document.createElement('div');
  d.className = 'card'; d.style.marginBottom = '1rem';
  const h = document.createElement('div'); h.className = 'card-title'; h.textContent = title;
  d.appendChild(h); return d;
}
function _p(text) {
  const p = document.createElement('p');
  p.style.cssText = 'font-size:.8rem;color:var(--text-dim);margin-bottom:.6rem';
  p.textContent = text; return p;
}
function _row(...els) {
  const d = document.createElement('div');
  d.style.cssText = 'display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;margin-bottom:.5rem';
  els.forEach(e => d.appendChild(e)); return d;
}
function _lbl(t) {
  const s = document.createElement('span');
  s.style.cssText = 'font-size:.8rem;color:var(--text-dim)'; s.textContent = t; return s;
}
function _num(v, mn, mx, st, w) {
  const i = document.createElement('input'); i.type = 'number';
  i.value = v; i.min = mn; i.max = mx; i.step = st || 1;
  i.style.width = w || '80px'; return i;
}
function _btn(t, cls) {
  const b = document.createElement('button'); b.textContent = t; if (cls) b.className = cls; return b;
}
function _sel(opts) {
  const s = document.createElement('select');
  s.style.cssText = 'font-size:.8rem;padding:2px 4px';
  opts.forEach(([v,l]) => { const o=document.createElement('option'); o.value=v; o.textContent=l; s.appendChild(o); });
  return s;
}

// Progress bar
function _prog(id) {
  const w = document.createElement('div'); w.id=id+'_w'; w.style.cssText='display:none;margin:.3rem 0';
  const b = document.createElement('div'); b.style.cssText='background:var(--border);border-radius:4px;height:7px;overflow:hidden;margin-bottom:.15rem';
  const f = document.createElement('div'); f.id=id+'_f'; f.style.cssText='height:100%;width:0%;background:var(--accent);transition:width .3s';
  const l = document.createElement('span'); l.id=id+'_l'; l.style.cssText='font-size:.72rem;color:var(--text-dim)';
  b.appendChild(f); w.appendChild(b); w.appendChild(l); return w;
}
function _showProg(id, pct, step) {
  const w=document.getElementById(id+'_w'), f=document.getElementById(id+'_f'), l=document.getElementById(id+'_l');
  if(w) w.style.display='block'; if(f) f.style.width=pct+'%'; if(l) l.textContent=step||'';
}
function _hideProg(id) { const w=document.getElementById(id+'_w'); if(w) w.style.display='none'; }

// Result area that holds per-VMM panels
function _resultsArea(id) {
  const d = document.createElement('div'); d.id = id; d.className = 'calib-results'; d.style.display='none'; return d;
}

// One VMM panel: returns {panel, plotId}
function _vmmPanel(label, plotH) {
  const panel = document.createElement('div'); panel.className = 'vmm-result-panel';
  const title = document.createElement('div'); title.className = 'vmm-result-title'; title.textContent = label;
  const plotId = 'cp_' + Math.random().toString(36).slice(2,8);
  const pDiv = document.createElement('div'); pDiv.id = plotId; pDiv.style.height = (plotH||240)+'px';
  const stat = document.createElement('div'); stat.id = plotId+'_stat'; stat.className = 'calib-stat-row';
  panel.appendChild(title); panel.appendChild(pDiv); panel.appendChild(stat);
  return {panel, plotId, statId: plotId+'_stat'};
}
function _setStat(statId, html) {
  const el=document.getElementById(statId); if(el) el.innerHTML=html;
}

// Show results area, clear old content
function _showResults(areaId) {
  const el = document.getElementById(areaId);
  if (!el) return;
  el.innerHTML = ''; el.style.display = 'grid';
}

// VMM select dropdown
function _vmmSel(id) {
  const sel = document.createElement('select'); sel.id=id;
  sel.style.cssText='font-size:.8rem;padding:2px 4px';
  const fec = _fec();
  if (!fec) { const o=document.createElement('option'); o.textContent='no config'; sel.appendChild(o); return sel; }
  for (const hyb of (fec.hybrids||[])) {
    for (let vi=0; vi<2; vi++) {
      if (!(`vmm${vi}` in hyb)) continue;
      const o=document.createElement('option');
      o.value=JSON.stringify({hi:hyb.hybrid,vi});
      o.textContent=`Hyb${hyb.hybrid} VMM${vi}`;
      sel.appendChild(o);
    }
  }
  return sel;
}

// ── Plotly wrapper ────────────────────────────────────────────────────────────
function _plot(id, traces, layout) {
  const el = document.getElementById(id);
  if (!el || typeof Plotly === 'undefined') return;
  Plotly.react(el, traces, _lay(layout), _OPTS);
}

// ── renderCalib ───────────────────────────────────────────────────────────────
function renderCalib() {
  const body = document.getElementById('calib-body');
  if (!body) return;
  if (body.childElementCount) return;     // keep earlier results when coming back to the page
  body.appendChild(_makePulserDacCard());
  body.appendChild(_makeThrDacCard());
  // The cards below are not connected: the server routines are being ported again from vmmsc.
  const pending = _card('Not available yet');
  pending.appendChild(_p('Pedestal, threshold, S-curve and latency calibrations are being rewritten. '
    + 'The previous version changed the peaking time of the whole chip. Use vmmsc for these for now.'));
  body.appendChild(pending);
}
window.renderCalib = renderCalib;

// ── Helpers for iterating VMMs ────────────────────────────────────────────────
function _fecLabel(fec_cfg) { return `FEC${fec_cfg.fec ?? 0}`; }

// ── PEDESTAL ──────────────────────────────────────────────────────────────────
// vmmsc: blue line, X=channel(0-66), Y=Pedestal [mV] range 0-350
function _makePedestalCard() {
  const card = _card('Pedestal Measurement');
  card.appendChild(_p('Baseline per channel via I2C (sm5_sm0 = channel, no test pulse).'));
  const runBtn = _btn('Measure', 'primary');
  const area   = _resultsArea('ped_area');
  runBtn.addEventListener('click', async () => {
    const fec = _fecOrWarn(); if (!fec) return;
    runBtn.disabled = true;
    try {
      const r = await apiPost('/api/calib/pedestal', {fec_cfg: fec});
      _showResults('ped_area');
      for (const [label, v] of Object.entries(r)) {
        const {panel, plotId, statId} = _vmmPanel(label, 240);
        document.getElementById('ped_area').appendChild(panel);
        _plotPedestal(plotId, v);
        const s = v.stats || {};
        _setStat(statId,
          `Mean: <b>${s.mean??'—'} mV</b> &nbsp;σ: <b>${s.stddev??'—'} mV</b>`
          + ` &nbsp;Range: ${s.min??'—'}–${s.max??'—'} mV`
          + (s.bad ? ` &nbsp;<span style="color:${_C.err}">⚠ high spread</span>` : ''));
      }
      toast('Pedestal done', 'ok');
    } catch (e) { toast('Pedestal error: ' + e.message, 'err'); }
    runBtn.disabled = false;
  });
  card.appendChild(_row(runBtn));
  card.appendChild(area);
  return card;
}

function _plotPedestal(plotId, v) {
  const ped = v.pedestals_mv || [];
  const ch  = [...Array(ped.length).keys()];
  _plot(plotId, [{
    x: ch, y: ped, mode: 'lines', name: 'Pedestal',
    line: {color: 'rgb(0,0,255)', width: 1},
  }], {
    title: {text: 'Pedestal [mV]', font:{size:12}},
    xaxis: {title:{text:'channel'}, range:[0,66]},
    yaxis: {title:{text:'Pedestal [mV]'}, range:[0,350]},
    showlegend: true,
  });
}

// ── PULSER DAC CHAR ───────────────────────────────────────────────────────────
// vmmsc: blue line, X=Pulser setting [DAC] 0-1023, Y=Pulser DAC [mV] 0-1023
// Legend: slope_low, offset_low, slope_high, offset_high (from source)
function _makePulserDacCard() {
  const card = _card('Pulser DAC Characterisation');
  card.appendChild(_p('Sweeps sdp10 (0–1000, 11 steps). I2C readback at sm5_sm0=64.'));
  const runBtn = _btn('Measure', 'primary');
  const area   = _resultsArea('pdac_area');
  runBtn.addEventListener('click', async () => {
    runBtn.disabled = true;
    try {
      await syncConfig();
      const r = await apiPost('/api/calib/pulser_dac');
      _showResults('pdac_area');
      for (const [label, v] of Object.entries(r)) {
        const {panel, plotId, statId} = _vmmPanel(label, 240);
        document.getElementById('pdac_area').appendChild(panel);
        _plotDacChar(plotId, statId, v, 'Pulser setting [DAC]', 'Pulser DAC [mV]');
      }
      window.dispatchEvent(new Event('resize'));   // the panels share one row
      toast('Pulser DAC char done', 'ok');
    } catch (e) { toast('Pulser DAC error: ' + e.message, 'err'); }
    runBtn.disabled = false;
  });
  card.appendChild(_row(runBtn));
  card.appendChild(area);
  return card;
}

// ── THRESHOLD DAC CHAR ────────────────────────────────────────────────────────
function _makeThrDacCard() {
  const card = _card('Threshold DAC Characterisation');
  card.appendChild(_p('Sweeps sdt (0–1000, 11 steps). I2C readback at sm5_sm0=65.'));
  const runBtn = _btn('Measure', 'primary');
  const area   = _resultsArea('tdac_area');
  runBtn.addEventListener('click', async () => {
    runBtn.disabled = true;
    try {
      await syncConfig();
      const r = await apiPost('/api/calib/threshold_dac');
      _showResults('tdac_area');
      for (const [label, v] of Object.entries(r)) {
        const {panel, plotId, statId} = _vmmPanel(label, 240);
        document.getElementById('tdac_area').appendChild(panel);
        _plotDacChar(plotId, statId, v, 'Threshold setting [DAC]', 'Threshold DAC [mV]');
      }
      window.dispatchEvent(new Event('resize'));   // the panels share one row
      toast('Threshold DAC char done', 'ok');
    } catch (e) { toast('Threshold DAC error: ' + e.message, 'err'); }
    runBtn.disabled = false;
  });
  card.appendChild(_row(runBtn));
  card.appendChild(area);
  return card;
}

// Shared DAC char plot — vmmsc shows one blue line + slope/offset in legend
function _plotDacChar(plotId, statId, v, xTitle, yTitle) {
  const dac = v.dac || [];
  const mv  = v.mv  || [];

  // slope_low  = 2-point slope from indices 0→1
  // slope_high = 2-point slope from indices 2→10 (last two valid points)
  const slope_low   = _slope2(dac, mv, 0, 1);
  const offset_low  = mv[0] || 0;
  const slope_high  = _slope2(dac, mv, 2, 10);
  const offset_high = (mv[10] || 0) - slope_high * dac[10];

  _plot(plotId, [{
    x: dac, y: mv, mode: 'lines+markers',
    line: {color: '#4fc3f7', width: 1.5}, marker: {size: 5},
  }], {
    xaxis: {title:{text: xTitle}, range:[0,1023]},
    yaxis: {title:{text: yTitle}, range:[0,1023]},
    showlegend: false,
  });

  _setStat(statId,
    `Slope (low): <b>${slope_low.toFixed(3)}</b> mV/DAC &nbsp;|&nbsp; `
    + `Slope (high): <b>${slope_high.toFixed(3)}</b> mV/DAC &nbsp;|&nbsp; `
    + `Offset (high): <b>${offset_high.toFixed(1)}</b> mV`);
}

// ── THRESHOLD MEASURE / CALIBRATE ─────────────────────────────────────────────
// Measure — vmmsc: 3 lines per VMM: Total (blue), Channel (darkGreen), Global (red dashed)
// Calibrate — vmmsc: multiple colored lines (one per DAC bit) + red Best + green Calibrated
function _makeThresholdCard() {
  const card = _card('Threshold Measure / Calibrate');
  card.appendChild(_p(
    'Measure: total, channel, global threshold per channel. ' +
    'Calibrate: sweeps DAC bits, fits best sdt and per-channel sd trims.'
  ));

  const modeBtn = _btn('Mode: Measure', 'bool-toggle bool-on');
  let mode = 'measure';
  const dLbl = _lbl('Δ above pedestal (mV):');
  const dInp = _num(10, 0, 200, 1, '70px');
  dLbl.style.display = dInp.style.display = 'none';
  modeBtn.addEventListener('click', () => {
    mode = mode === 'measure' ? 'calibrate' : 'measure';
    modeBtn.textContent = 'Mode: ' + (mode === 'measure' ? 'Measure' : 'Calibrate');
    modeBtn.classList.toggle('bool-on', mode === 'measure');
    dLbl.style.display = dInp.style.display = mode === 'calibrate' ? '' : 'none';
  });

  const runBtn = _btn('Run', 'primary');
  const progId = 'thr_prog';
  const prog   = _prog(progId);
  const area   = _resultsArea('thr_area');

  runBtn.addEventListener('click', async () => {
    const fec = _fecOrWarn(); if (!fec) return;
    runBtn.disabled = true;
    _showProg(progId, 0, 'starting…');
    try {
      const {job_id} = await apiPost('/api/calib/threshold',
        {fec_cfg: fec, mode, delta_mv: parseFloat(dInp.value)||10});
      _pollJob(job_id,
        (p, s) => _showProg(progId, p, s),
        result => {
          _hideProg(progId);
          _showResults('thr_area');
          for (const [label, v] of Object.entries(result)) {
            const h = v.mode === 'calibrate' ? 280 : 240;
            const {panel, plotId, statId} = _vmmPanel(label, h);
            document.getElementById('thr_area').appendChild(panel);
            if (v.mode === 'calibrate') _plotThresholdCalib(plotId, statId, v);
            else                         _plotThresholdMeasure(plotId, statId, v);
          }
          toast('Threshold ' + mode + ' done', 'ok');
          runBtn.disabled = false;
        },
        err => { _hideProg(progId); toast('Threshold error: '+err,'err'); runBtn.disabled=false; }
      );
    } catch(e) { _hideProg(progId); toast('Threshold error: '+e.message,'err'); runBtn.disabled=false; }
  });

  card.appendChild(_row(modeBtn, dLbl, dInp, runBtn));
  card.appendChild(prog);
  card.appendChild(area);
  return card;
}

// Measure mode: 3 lines (Total=blue, Channel=darkGreen, Global=red dashed)
function _plotThresholdMeasure(plotId, statId, v) {
  const thr  = v.thresholds_mv || [];
  const ch   = [...Array(thr.length).keys()];
  const mean = thr.length ? thr.reduce((a,b)=>a+(b||0),0)/thr.length : 0;
  // Channel threshold = deviation from global (per-channel variation)
  const chThr = thr.map(t => (t||0) - mean);
  // Global = constant flat line at mean
  const global = Array(thr.length).fill(mean);

  _plot(plotId, [
    { x:ch, y:thr,    mode:'lines', name:'Total Threshold',   line:{color:'blue', width:1} },
    { x:ch, y:chThr,  mode:'lines', name:'Channel Threshold', line:{color:'darkgreen', width:1} },
    { x:ch, y:global, mode:'lines', name:'Global Threshold',  line:{color:'red', width:1, dash:'dash'} },
  ], {
    title: {text:'Threshold [mV]', font:{size:12}},
    xaxis: {title:{text:'channel'}, range:[0,66]},
    yaxis: {title:{text:'Threshold [mV]'}, range:[0,300]},
    showlegend: true,
  });

  _setStat(statId, `Global (mean): <b>${mean.toFixed(1)} mV</b>`);
}

// Calibrate mode: per-DAC-bit colored lines + red best-common + green calibrated
function _plotThresholdCalib(plotId, statId, v) {
  const ped    = v.pedestals_mv || [];
  const trims  = v.sd_trims     || [];
  const ch     = [...Array(ped.length).keys()];
  const target = v.target_mv || 0;
  const sdt    = v.global_sdt;

  // vmmsc: Y = Threshold - Pedestal [mV], 0-300
  // We show: per-channel pedestal-offset as the "bit lines" proxy
  // Best common value (red) = target delta flat line
  // Calibrated (green) = per-channel calibrated delta (pedestal_offset + trim_correction ≈ 0)

  const mean_ped = ped.length ? ped.reduce((a,b)=>a+(b||0),0)/ped.length : 0;
  const delta_mv = target - mean_ped;  // the target delta above mean pedestal

  // Simulate "bit lines": pedestal_offset at each channel = ped[ch] - mean_ped
  // This shows the spread the calibration is trying to correct
  const ped_offset = ped.map(p => (p||0) - mean_ped);
  // Calibrated result: ped_offset[ch] + trim_correction ≈ 0
  // trim_correction = -(ped_offset[ch]) ideally, so calibrated ≈ 0 + delta_mv for all ch
  // Approximate: show (trim - 15.5) / 15.5 * some_scale — skip if no dac_fit
  const fit = v.dac_fit || {};
  const step_mv = (fit.slope || 1) * (1023/31); // mV per sd-trim step

  const calibrated = trims.map((trim,i) =>
    ped_offset[i] + (trim - 15.5) * step_mv
  );

  _plot(plotId, [
    // Pedestal offset per channel (the spread to be corrected)
    { x:ch, y:ped_offset, mode:'lines', name:'Pedestal offset',
      line:{color:'rgb(100,100,200)', width:1}, showlegend:true },
    // Best common value (red, 4px) — constant target delta
    { x:[0,ch.length-1], y:[delta_mv,delta_mv], mode:'lines', name:'Best common value',
      line:{color:'red', width:4} },
    // Calibrated (green, 4px) — post-trim expected result
    { x:ch, y:calibrated, mode:'lines', name:'Calibrated curve',
      line:{color:'green', width:4} },
  ], {
    title: {text:'Threshold − Pedestal [mV]', font:{size:12}},
    xaxis: {title:{text:'channel'}, range:[0,66]},
    yaxis: {title:{text:'Threshold − Pedestal [mV]'}, autorange:true},
    showlegend: true,
  });

  _setStat(statId,
    `Optimal sdt: <b>${sdt}</b> &nbsp;|&nbsp; `
    + `Target: <b>${target.toFixed(1)} mV</b> &nbsp;|&nbsp; `
    + `Mean pedestal: <b>${mean_ped.toFixed(1)} mV</b>`);
}

// ── S-CURVE ───────────────────────────────────────────────────────────────────
// vmmsc mode 1: Rate [kHz] vs measured DAC, one per VMM (all channels overlaid)
//   - Blue line + markers + error bars (√hits / acq_time)
//   - Red line: erfc fit for each channel
// vmmsc mode 0 (summary): Mean [mV] vs channel (all 64), with error bars = sigma
function _makeScurveCard() {
  const card = _card('S-Curve');
  card.appendChild(_p(
    'Sweeps threshold or pulser DAC. Shows Rate [kHz] vs DAC (all channels) ' +
    'and fit summary (mean threshold ± sigma per channel).'
  ));

  const vmmSel   = _vmmSel('sc_vmm');
  const typeSel  = _sel([['0','Threshold scan'],['1','Pulser scan']]);
  const widthInp = _num(60, 10, 400, 5, '70px');
  const acqInp   = _num(300, 100, 2000, 100, '70px');
  const runBtn   = _btn('Run', 'primary');
  const progId   = 'sc_prog';
  const prog     = _prog(progId);
  const area     = _resultsArea('sc_area');

  runBtn.addEventListener('click', async () => {
    const fec = _fecOrWarn(); if (!fec) return;
    const vv = JSON.parse(vmmSel.value || '{"hi":0,"vi":0}');
    runBtn.disabled = true;
    _showProg(progId, 0, 'starting…');
    try {
      const params = {
        hybrid_id:  vv.hi, vmm_id: vv.vi,
        scan_type:  parseInt(typeSel.value),
        scan_width: parseInt(widthInp.value),
        acq_ms:     parseInt(acqInp.value),
      };
      const {job_id} = await apiPost('/api/calib/scurve', {fec_cfg: fec, params});
      _pollJob(job_id,
        (p, s) => _showProg(progId, p, s),
        result => {
          _hideProg(progId);
          _renderScurveResult(result, vv, fec);
          toast('S-curve done', 'ok');
          runBtn.disabled = false;
        },
        err => { _hideProg(progId); toast('S-curve error: '+err,'err'); runBtn.disabled=false; }
      );
    } catch(e) { _hideProg(progId); toast('S-curve error: '+e.message,'err'); runBtn.disabled=false; }
  });

  card.appendChild(_row(_lbl('VMM:'),vmmSel,_lbl('Scan:'),typeSel,
                        _lbl('Width:'),widthInp,_lbl('Acq ms:'),acqInp,runBtn));
  card.appendChild(prog);
  card.appendChild(area);
  return card;
}

function _renderScurveResult(result, vv, fec_cfg) {
  _showResults('sc_area');
  const label = `Hyb${vv.hi} VMM${vv.vi}`;

  // Plot 1: Rate [kHz] vs DAC (all channels overlaid)
  const {panel: p1, plotId: id1, statId: st1} = _vmmPanel(label + ' — Rate [kHz] vs DAC', 280);
  document.getElementById('sc_area').appendChild(p1);
  _plotScurveRate(id1, st1, result);

  // Plot 2: Fit Mean [mV] vs channel (summary)
  const {panel: p2, plotId: id2} = _vmmPanel(label + ' — Fit Mean & Sigma vs channel', 240);
  document.getElementById('sc_area').appendChild(p2);
  _plotScurveSummary(id2, result);
}

function _plotScurveRate(plotId, statId, result) {
  const dac   = result.dac_values || [];
  const acqMs = result.acq_ms || 300;
  const pc    = result.per_channel || {};
  const scanType = result.scan_type || 0;

  const traces = [];
  let fitCount = 0, goodCount = 0;

  for (const [ch, d] of Object.entries(pc)) {
    const hits = d.hits || [];
    if (hits.every(h => h === 0)) continue;
    goodCount++;

    // Rate [kHz] = hits / acq_ms  (hits per ms = kHz)
    const rate   = hits.map(h => h / acqMs);
    const errBar = hits.map(h => Math.sqrt(Math.max(h,1)) / acqMs);

    // All channel data traces: faded blue, no legend
    traces.push({
      x: dac, y: rate,
      error_y: {type:'data', array: errBar, visible:true, color:'rgba(100,100,180,0.4)', thickness:1},
      mode: 'lines+markers', showlegend: false,
      line:   {color: 'rgba(0,0,200,0.25)', width: 1},
      marker: {color: 'rgba(0,0,200,0.25)', size: 3, symbol:'circle'},
    });

    // Fit overlay (red, per-channel erfc curve)
    if (d.fit && d.fit.mu != null && d.fit.sigma > 0) {
      fitCount++;
      const maxRate = Math.max(...rate);
      const step = (dac[dac.length-1] - dac[0]) / (dac.length * 10 - 1);
      const fitX = [], fitY = [];
      for (let i = 0; i < dac.length*10; i++) {
        const x = dac[0] + step * i;
        const arg = (x - d.fit.mu) / (Math.SQRT2 * d.fit.sigma);
        const y = maxRate * 0.5 * (d.fit.rising ? _erfc(-arg) : _erfc(arg));
        fitX.push(x); fitY.push(y);
      }
      traces.push({
        x: fitX, y: fitY, mode: 'lines', showlegend: false,
        line: {color: 'rgba(255,0,0,0.4)', width: 1},
      });
    }
  }

  // Add one dummy trace for the legend entries
  if (goodCount) traces.push({
    x:[null],y:[null], mode:'lines', name:`channels (${goodCount} active)`,
    line:{color:'rgba(0,0,200,0.6)',width:1},
  });
  if (fitCount) traces.push({
    x:[null],y:[null], mode:'lines', name:`erfc fit (${fitCount} ch)`,
    line:{color:'rgba(255,0,0,0.8)',width:1},
  });

  const xLabel = scanType === 0 ? 'Threshold DAC (sdt)' : 'Pulser DAC (sdp10)';
  _plot(plotId, traces, {
    title: {text:'Rate [kHz] vs DAC', font:{size:12}},
    xaxis: {title:{text: xLabel}},
    yaxis: {title:{text:'Rate [kHz]'}, rangemode:'tozero'},
    showlegend: true,
  });

  _setStat(statId, `Active channels: <b>${goodCount}</b> / 64 &nbsp;|&nbsp; Fitted: <b>${fitCount}</b> / ${goodCount}`);
}

function _plotScurveSummary(plotId, result) {
  // vmmsc mode 0: X=channel, Y=Fit Mean [mV] with error bars (sigma), blue disc+line
  const pc = result.per_channel || {};
  const ch = [], mu = [], sigma = [], errBar = [];
  for (let c = 0; c < 64; c++) {
    const d = pc[String(c)];
    if (!d || !d.fit || d.fit.mu == null) continue;
    ch.push(c); mu.push(d.fit.mu); sigma.push(d.fit.sigma); errBar.push(d.fit.sigma);
  }
  if (!ch.length) return;

  _plot(plotId, [
    {
      x: ch, y: mu,
      error_y: {type:'data', array:errBar, visible:true, color:'rgba(180,180,180,0.7)', thickness:1},
      mode: 'lines+markers', name:'Fit mean',
      line:   {color:'blue', width:2},
      marker: {color:'blue', size:3, symbol:'circle'},
    },
  ], {
    title: {text:'Fit Mean [mV] vs channel', font:{size:12}},
    xaxis: {title:{text:'channel'}, range:[0,66]},
    yaxis: {title:{text:'Mean [mV]'}, autorange:true},
    showlegend: true,
  });
}

// ── LATENCY ───────────────────────────────────────────────────────────────────
// vmmsc: X=latency value, Y=BCID-reference (modal_bin - ref_bin), range -10 to 10
// One trace per FEC (single plot, not per-VMM)
function _makeLatencyCard() {
  const card = _card('Reset / TP Latency');
  card.appendChild(_p(
    'Sweeps latency_reset (42–56) or tp_latency (60–74). ' +
    'Y-axis: BCID bin offset from reference. Optimal = BCID offset closest to 0 with maximum hits.'
  ));

  const typeSel = _sel([['reset','Reset Latency'],['tp','TP Latency']]);
  const thrInp  = _num(-1, -1, 1023, 1, '70px');
  const chanInp = _num(-1, -1, 63,   1, '60px');
  const runBtn  = _btn('Run', 'primary');
  const progId  = 'lat_prog';
  const prog    = _prog(progId);
  const area    = _resultsArea('lat_area');

  runBtn.addEventListener('click', async () => {
    const fec = _fecOrWarn(); if (!fec) return;
    runBtn.disabled = true;
    _showProg(progId, 0, 'starting…');
    try {
      const {job_id} = await apiPost('/api/calib/latency', {
        fec_cfg:      fec,
        latency_type: typeSel.value,
        channel:      parseInt(chanInp.value),
        threshold:    parseInt(thrInp.value),
      });
      _pollJob(job_id,
        (p, s) => _showProg(progId, p, s),
        result => {
          _hideProg(progId);
          _renderLatencyResult(result, fec);
          toast(`Latency optimal: ${result.optimal}`, 'ok');
          runBtn.disabled = false;
        },
        err => { _hideProg(progId); toast('Latency error: '+err,'err'); runBtn.disabled=false; }
      );
    } catch(e) { _hideProg(progId); toast('Latency error: '+e.message,'err'); runBtn.disabled=false; }
  });

  card.appendChild(_row(_lbl('Type:'),typeSel,_lbl('Threshold (−1=auto):'),thrInp,
                        _lbl('Channel (−1=auto):'),chanInp,runBtn));
  card.appendChild(prog);
  card.appendChild(area);
  return card;
}

function _renderLatencyResult(result, fec_cfg) {
  _showResults('lat_area');
  const fecLabel = _fecLabel(fec_cfg);
  const {panel, plotId, statId} = _vmmPanel(fecLabel, 260);
  document.getElementById('lat_area').appendChild(panel);
  _plotLatency(plotId, statId, result);
}

function _plotLatency(plotId, statId, result) {
  const sweep  = result.sweep || [];
  const opt    = result.optimal;
  const refBin = result.ref_bcid_bin || 0;

  // Y = BCID bin offset from reference (like vmmsc's "BCID - BC counter")
  const x       = sweep.map(s => s[result.lat_key]);
  const yOffset = sweep.map(s => (s.bcid_bin || 0) - refBin);
  const yHits   = sweep.map(s => s.hits);

  // Plotly marker symbols approximating vmmsc styles (disc, triangle, cross, diamond…)
  // Here we have one FEC per run, so just use disc (ssDisc)
  const traces = [
    {
      x, y: yOffset,
      mode: 'lines+markers', name: `${result.lat_key} (BCID offset)`,
      line:   {color: 'rgb(0,0,100)', width: 2},
      marker: {color: 'rgb(0,0,100)', size: 6, symbol: 'circle'},
    },
    {
      x, y: yHits,
      mode: 'lines+markers', name: 'Hits', yaxis: 'y2',
      line:   {color: _C.ok, width: 1, dash: 'dot'},
      marker: {color: _C.ok, size: 4},
    },
  ];

  const optIdx = x.indexOf(opt);
  const shapes = [{
    type:'line', xref:'x', yref:'paper',
    x0:opt, x1:opt, y0:0, y1:1,
    line:{color:_C.warn, width:1.5, dash:'dash'},
  }];
  const annotations = [{
    x:opt, y:1.06, xref:'x', yref:'paper',
    text:`Optimal: ${opt}`, showarrow:false,
    font:{color:_C.warn, size:11},
  }];

  const xLabel = result.lat_key === 'latency_reset' ? 'reset latency' : 'TP latency';
  _plot(plotId, traces, {
    title: {text: xLabel.replace('_',' '), font:{size:12}},
    xaxis: {title:{text: xLabel}, dtick:1},
    yaxis: {title:{text:'BCID − ref'}, range:[-10,10]},
    yaxis2: {title:{text:'Hits'}, overlaying:'y', side:'right', showgrid:false},
    showlegend: true,
    shapes, annotations,
  });

  const best = sweep.find(s => s[result.lat_key] === opt) || {};
  _setStat(statId,
    `Optimal <b>${result.lat_key}</b> = <span style="color:${_C.warn};font-weight:600">${opt}</span>`
    + ` &nbsp;|&nbsp; BCID offset at optimal: <b>${(best.bcid_bin||0) - refBin}</b>`
    + ` &nbsp;|&nbsp; Hits: <b>${best.hits||0}</b>`);
}
