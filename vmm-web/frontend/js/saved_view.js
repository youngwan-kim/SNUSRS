// Live monitor: show the saved histograms of a past run or subrun instead of the live ones, and
// compare with the reference histograms (an overlay in the spectra, and a table per VMM).

const _sv = {
  source: null,         // null: live; else {run, subrun (null: whole run)}
  snap: null,           // histograms of the source
  runs: [],             // runs with saved histograms, from /api/run/list
  ref: null,            // reference histograms
  refTime: null,        // reference loaded, by the time it was set
  live: null,           // last live snapshot, for the comparison
};
const _svEl = id => document.getElementById(id);
const REF_COLOR = '#cc6600';     // reference line in plots with one spectrum

// Query string for requests about the shown histograms ('' for live)
function sourceQuery() {
  if (!_sv.source) return '';
  return `&run=${_sv.source.run}` + (_sv.source.subrun == null ? '' : `&subrun=${_sv.source.subrun}`);
}

// What the Live monitor shows: the saved histograms if chosen, else the live ones
function monitorSnapshot(live) {
  _sv.live = live;
  return _sv.source ? _sv.snap : live;
}

const showingSaved = () => _sv.source != null;

// ── choosing the source ───────────────────────────────────────────────────────

async function _loadRunChoice() {
  try { _sv.runs = (await apiGet('/api/run/list')).filter(r => (r.subruns || []).some(s => s.histograms)); }
  catch (e) { return; }
  const select = _svEl('mon-source'), current = select.value;
  select.replaceChildren(new Option('Live data', ''), ..._sv.runs.map(r =>
    new Option(`Run ${r.run} (${r.run_type}, ${r.start ? new Date(r.start * 1000).toLocaleString('sv-SE') : '—'})`, r.run)));
  select.value = [...select.options].some(o => o.value === current) ? current : '';
}

function _fillSubruns(run) {
  const select = _svEl('mon-subrun');
  const info = _sv.runs.find(r => r.run === run);
  const saved = (info?.subruns || []).filter(s => s.histograms);
  select.replaceChildren(new Option('all subruns', ''), ...saved.map(s => new Option(`subrun ${s.subrun}`, s.subrun)));
  select.hidden = !run;
}

async function showSaved(run, subrun = null) {
  if (run == null) {
    _sv.source = _sv.snap = null;
  } else {
    let snap;
    const query = `run=${run}` + (subrun == null ? '' : `&subrun=${subrun}`);
    try { snap = await apiGet('/api/acq/status?' + query); }
    catch (e) { toast('Cannot show the run: ' + e.message, 'err'); _syncSourceControls(); return; }
    _sv.source = { run, subrun };
    _sv.snap = snap;
  }
  _syncSourceControls();
  _clearPlots();
  _hitrateX = []; _hitrateY = [];
  const snap = monitorSnapshot(_sv.live);
  if (snap) updatePlots(snap);
  if (App.state) renderSaved(App.state, (id, on) => { _svEl(id).disabled = !on; });
}

function _syncSourceControls() {
  const s = _sv.source;
  if (s && ![..._svEl('mon-source').options].some(o => o.value === String(s.run))) {
    _svEl('mon-source').append(new Option(`Run ${s.run}`, s.run));
  }
  _svEl('mon-source').value = s ? s.run : '';
  _fillSubruns(s?.run);
  _svEl('mon-subrun').value = s?.subrun ?? '';
  _svEl('mon-live-btn').hidden = !s;
  _svEl('mon-saved-note').textContent = s && _sv.snap ? `${_sv.snap.source.label}: ${_sv.snap.total_hits.toLocaleString()} hits`
    + (_sv.snap.source.start && _sv.snap.source.end ? `, ${formatDuration(_sv.snap.source.end - _sv.snap.source.start)}` : '')
    : '';
  document.body.classList.toggle('showing-saved', !!s);
}

_svEl('mon-source').addEventListener('focus', _loadRunChoice);
_svEl('mon-source').addEventListener('change', e => showSaved(e.target.value ? Number(e.target.value) : null));
_svEl('mon-subrun').addEventListener('change', e =>
  showSaved(_sv.source.run, e.target.value === '' ? null : Number(e.target.value)));
_svEl('mon-live-btn').addEventListener('click', () => showSaved(null));
window.addEventListener('load', _loadRunChoice);

// From the Run history page
_svEl('runs-show-btn').addEventListener('click', async () => {
  await _loadRunChoice();
  navigate('monitor');
  showSaved(_selectedRun);
});

// ── reference ─────────────────────────────────────────────────────────────────

function renderSaved(state, enable) {
  const ref = state.reference;
  if (showingSaved()) {                                     // they would clear the live histograms
    enable('mon-reset-btn', false);
    enable('ch-clear-btn', false);
  }
  const info = _sv.runs.find(r => r.run === _selectedRun);
  enable('runs-show-btn', !!info || (_selectedRun != null && _sv.runs.length === 0));
  enable('ref-set-btn', hasControl() && (showingSaved() || (state.stats?.total_hits ?? 0) > 0));
  enable('ref-clear-btn', hasControl() && !!ref);
  _svEl('ref-set-btn').textContent = showingSaved() ? 'Use the shown run as reference' : 'Use the live histograms as reference';
  _svEl('ref-label').textContent = ref
    ? `${ref.label}: ${ref.hits.toLocaleString()} hits, set ${new Date(ref.time * 1000).toLocaleString('sv-SE')}`
    : 'none. Choose a good run, or take good data, and make it the reference.';
  if ((ref?.time ?? null) !== _sv.refTime) _loadReference(ref);
}

async function _loadReference(ref) {
  _sv.refTime = ref?.time ?? null;
  _sv.ref = null;
  if (ref) {
    try { _sv.ref = await apiGet('/api/acq/status?reference=true'); }
    catch (e) { toast('Cannot read the reference: ' + e.message, 'err'); }
  }
  _drawComparison();
}

const refShown = () => !!_sv.ref && _svEl('ref-overlay').checked;

_svEl('ref-overlay').addEventListener('change', () => {
  const snap = monitorSnapshot(_sv.live);
  if (snap) updatePlots(snap);
});

_svEl('ref-set-btn').addEventListener('click', async () => {
  const body = _sv.source ? { run: _sv.source.run, subrun: _sv.source.subrun } : {};
  try { const r = await apiPut('/api/acq/reference', body); toast(`Reference: ${r.label}`); }
  catch (e) { toast('Reference not set: ' + e.message, 'err'); }
});

_svEl('ref-clear-btn').addEventListener('click', async () => {
  if (!confirm('Remove the reference histograms?')) return;
  try { await apiRequest('DELETE', '/api/acq/reference'); toast('Reference removed'); }
  catch (e) { toast(e.message, 'err'); }
});

// The reference spectrum of a VMM, scaled to the same number of hits as the shown one
function refScaled(refCounts, shownCounts) {
  if (!refCounts || !shownCounts) return null;
  const sum = a => a.reduce((s, v) => s + v, 0);
  const r = sum(refCounts), s = sum(shownCounts);
  return r && s ? refCounts.map(v => v * s / r) : null;
}

const refTrace = (x, y, color, name) => ({ x, y, name, type: 'scatter', mode: 'lines', hoverinfo: 'skip',
  line: { shape: 'hvh', width: 1.2, color, dash: 'dot' }, opacity: 0.8 });

// ── comparison per VMM ────────────────────────────────────────────────────────

// Mean hits per second: the last 10 s of live data, over everything saved otherwise
function _vmmRate(snap, key, live) {
  const y = snap?.rate_per_vmm?.hz?.[key];
  if (!y || !y.length) return null;
  // saved: without the first and last second, which are only partly inside
  const part = live ? y.slice(-10) : y.length > 2 ? y.slice(1, -1) : y;
  return part.reduce((s, v) => s + v, 0) / part.length;
}

function _meanAdc(counts) {
  let n = 0, sum = 0;
  counts?.forEach((c, i) => { n += c; sum += c * i; });
  return n ? sum / n : null;
}

// Largest difference of the two normalised cumulative ADC distributions (0: same shape, 1: no overlap)
function _shapeDifference(a, b) {
  const na = a.reduce((s, v) => s + v, 0), nb = b.reduce((s, v) => s + v, 0);
  if (!na || !nb) return null;
  let ca = 0, cb = 0, worst = 0;
  for (let i = 0; i < a.length; i++) { ca += a[i] / na; cb += b[i] / nb; worst = Math.max(worst, Math.abs(ca - cb)); }
  return worst;
}

function _drawComparison(snap = monitorSnapshot(_sv.live)) {
  const body = _svEl('ref-body');
  if (!_sv.ref || !snap) { body.replaceChildren(); return; }
  const keys = [...new Set([...Object.keys(snap.adc_per_vmm || {}), ...Object.keys(_sv.ref.adc_per_vmm || {})])]
    .sort((a, b) => { const [fa, va] = a.split('.').map(Number), [fb, vb] = b.split('.').map(Number); return fa - fb || va - vb; });
  const fmt = (v, digits = 0) => v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: digits });
  body.replaceChildren(...keys.map(key => {
    const shown = snap.adc_per_vmm?.[key], ref = _sv.ref.adc_per_vmm?.[key];
    const rate = _vmmRate(snap, key, !showingSaved() && snap.running), refRate = _vmmRate(_sv.ref, key, false);
    const mean = _meanAdc(shown), refMean = _meanAdc(ref);
    const shape = shown && ref ? _shapeDifference(shown, ref) : null;
    const rateOff = rate != null && refRate ? Math.abs(Math.log(Math.max(rate, 1e-9) / refRate)) > Math.log(1.5) : false;
    const row = document.createElement('tr');
    const cells = [vmmLabel(key), fmt(rate, 1), fmt(refRate, 1), fmt(mean, 1), fmt(refMean, 1),
      shape == null ? (shown ? 'not in the reference' : 'no hits now') : `${(shape * 100).toFixed(0)} %`];
    row.append(...cells.map(t => Object.assign(document.createElement('td'), { textContent: t })));
    if (rateOff || (rate != null && refRate != null && !rate)) row.cells[1].className = 'hk-warn';
    if (shape == null || shape > 0.1) row.cells[5].className = 'hk-warn';
    return row;
  }));
}
