// Results page: plots of one ROOT file or of two, and single clusters. The server fills the histograms (vmmreco/results.py).
const Results = { paths: [], detector: null, position: '', data: null, cluster: null, stale: false,
  whole: null };       // conversion of a whole run shown, or one of its subruns: {path, parts}
const FILE_COLORS = ['#2a78d6', '#d9622b'];
const PLOT_AXIS = { showline: true, mirror: true, ticks: 'inside', zeroline: false };
const formatCount = n => n === null || n === undefined ? '–' : n.toLocaleString('en');
const formatValue = v => v === null ? '–' : Number(v.toPrecision(4)).toString();

async function loadResults() {
  if (!Results.paths.length) return;
  let data;
  const number = id => $(id).value === '' ? null : Number($(id).value);
  const asked = { paths: Results.paths, detector: Results.detector, position: Results.position, fe55: $('fe55').checked,
    fit_low: number('fit-low'), fit_high: number('fit-high'), cells: Math.min(Math.max(Math.round(number('cells') ?? 8), 1), 64) };
  Results.stale = false;
  try { data = await api('/api/results', asked); } catch (e) { toast(e.message); return false; }
  if (asked.paths !== Results.paths || asked.position !== Results.position) return;       // out of date
  Object.assign(Results, { data, paths: data.paths, detector: data.detector });
  if (data.parts[0].length) Results.whole = { path: data.paths[0], parts: data.parts[0] };
  else if (!Results.whole?.parts.includes(data.paths[0].replace(/\/[^/]*$/, ''))) Results.whole = null;
  renderResults();
  await loadCluster({ number: 0 });
  return true;
}
const showResults = () => Results.stale ? loadResults() : Results.data && renderResults();

function renderResults() {
  const { data } = Results, two = Results.paths.length > 1;
  $('no-result').hidden = true;
  $('compare-result').disabled = $('result-detector').disabled = $('result-position').disabled = false;
  $('compare-end').hidden = $('normalise-label').hidden = !two;
  $('result-detector').replaceChildren(...data.detectors.map(d => element('option', { value: d, textContent: d })));
  $('result-detector').value = data.detector;
  $('result-position').replaceChildren(...Object.entries(data.positions).map(([value, textContent]) => element('option', { value, textContent })));
  $('result-position').value = Results.position;
  const whole = Results.whole;
  $('result-part-label').hidden = !whole;
  if (whole) {
    const name = path => path.split('/').pop();
    $('result-part').replaceChildren(element('option', { value: whole.path, textContent: `Whole run (${whole.parts.length})` }),
      ...whole.parts.map(p => element('option', { value: p, textContent: name(p) })));
    $('result-part').value = whole.parts.find(p => Results.paths[0].startsWith(p + '/')) ?? whole.path;
  }

  $('result-files').replaceChildren(...data.files.map((file, i) => {
    const parts = [`${formatCount(file.hits)} hits`, `${formatCount(file.clusters)} clusters`
      + (file.copies ? ' (vmm-sdat wrote every one twice; counted once here)' : '')];
    for (const m of file.matched ?? [])
      parts.push(`plane ${m.plane}: ${formatCount(m.clusters)} clusters, ${Math.round(100 * m.matched)} % matched`);
    const runParts = data.parts[i].length;
    const label = Results.paths[i].split('/').slice(-2).join('/') + (runParts ? ` (whole run, ${runParts} subrun${runParts === 1 ? '' : 's'})` : '');
    const line = element('p', {}, element('b', { textContent: `${'AB'[i]}  ` }), `${label} — ${parts.join('; ')}`);
    line.title = Results.paths[i];
    if (two) { const mark = element('i'); mark.style.background = FILE_COLORS[i]; line.prepend(mark); }
    else line.firstChild.remove();
    return line;
  }), ...(data.partial ? [element('p', { className: 'note', textContent: 'Large file: the first 5 million entries are shown.' })] : []));

  $('result-plots').querySelectorAll('.plot').forEach(p => Plotly.purge(p));
  $('result-plots').replaceChildren();
  for (const plot of data.plots)
    if (plot.kind === 'map') plot.counts.forEach((_, i) => drawMap(plot, i, two));
    else if (plot.kind === 'values') plot.values.forEach((_, i) => drawValues(plot, i, two));
    else drawHistogram(plot, two);
}

function plotBox(parent, title, note, wide) {
  const plot = element('div', { className: 'plot' });
  parent.append(element('div', { className: 'result-plot' + (wide ? ' wide' : '') },
    element('h4', { textContent: title }), element('p', { className: 'note', textContent: note }), plot));
  return plot;
}

const centres = axis => Array.from({ length: axis.bins }, (_, i) => axis.low + (i + .5) * axis.step);
const outsideText = n => n ? `, ${formatCount(n)} outside` : '';
const PLOT_OPTIONS = { displayModeBar: false, responsive: true };
const plotLayout = more => ({ margin: { l: 52, r: 12, t: 8, b: 38 }, font: { size: 11 }, showlegend: false, ...more });

function drawMap(plot, i, two) {
  const log = $('result-log').checked, counts = plot.counts[i];
  const box = plotBox($('result-plots'), plot.title + (two ? `, ${'AB'[i]}` : ''),
    plot.outside[i] ? `${formatCount(plot.outside[i])} outside` : '', true);
  const width = plot.x.bins * plot.x.step, height = plot.y.bins * plot.y.step, alike = Math.max(width, height) / Math.min(width, height) < 3;
  Plotly.newPlot(box, [{ type: 'heatmap', x: centres(plot.x), y: centres(plot.y), text: counts,
    z: counts.map(row => row.map(v => v ? log ? Math.log10(v) : v : null)), colorscale: 'Viridis', zmin: 0,
    colorbar: { thickness: 10, title: { text: log ? 'log₁₀ clusters' : 'clusters', side: 'right' } },
    hovertemplate: `${plot.x.title} %{x:.4~g}<br>${plot.y.title} %{y:.4~g}<br>%{text} clusters<extra></extra>` }],
    plotLayout({ xaxis: { ...PLOT_AXIS, title: plot.x.title, ...(alike ? { constrain: 'domain' } : {}) },
      yaxis: { ...PLOT_AXIS, title: plot.y.title, ...(alike ? { scaleanchor: 'x', constrain: 'domain' } : {}) } }), PLOT_OPTIONS);
  if (plot.name === 'map') box.on('plotly_click', e => {
    const near = [e.points[0].x, e.points[0].y], c = Results.cluster;
    const again = c?.near && c.file === i && c.near.join() === near.join();
    loadCluster({ near, number: again ? c.number + 1 : 0, file: i });
  });
}

// Gain map: a value per cell; cells with too few clusters stay empty
function drawValues(plot, i, two) {
  const values = plot.values[i], counts = plot.counts[i], spread = plot.spread[i];
  const note = (spread === null ? 'Too few cells with enough clusters for a spread' : `RMS / mean of the cells ${(100 * spread).toFixed(1)} %`)
    + ` · cells with ≥ ${plot.min} clusters` + (plot.peak ? ' · clusters of the main peak (mean ± 2σ of the fit)' : ' · all clusters (no fit)');
  const box = plotBox($('result-plots'), plot.title + (two ? `, ${'AB'[i]}` : ''), note, true);
  const width = plot.x.bins * plot.x.step, height = plot.y.bins * plot.y.step, alike = Math.max(width, height) / Math.min(width, height) < 3;
  const text = values.map((row, j) => row.map((v, k) => `${v === null ? '–' : v.toFixed(0)} ${plot.unit}<br>${formatCount(counts[j][k])} clusters`));
  Plotly.newPlot(box, [{ type: 'heatmap', x: centres(plot.x), y: centres(plot.y), z: values, text, colorscale: 'Viridis',
    colorbar: { thickness: 10, title: { text: plot.unit, side: 'right' } }, xgap: 1, ygap: 1,
    hovertemplate: `${plot.x.title} %{x:.4~g}<br>${plot.y.title} %{y:.4~g}<br>%{text}<extra></extra>` }],
    plotLayout({ plot_bgcolor: '#e4e1dc', xaxis: { ...PLOT_AXIS, title: plot.x.title, ...(alike ? { constrain: 'domain' } : {}) },
      yaxis: { ...PLOT_AXIS, title: plot.y.title, ...(alike ? { scaleanchor: 'x', constrain: 'domain' } : {}) } }), PLOT_OPTIONS);
}

const fitText = (f, fe55) => !f ? 'no fit' : `peak ${formatValue(f.mean)} ± ${formatValue(f.mean_error)} ADC, FWHM ${f.resolution.toFixed(1)} %`
  + (fe55 ? f.escape ? `, escape ${f.ratio.toFixed(3)} of the peak` : ', no escape peak' : '');

function drawHistogram(plot, two) {
  const same = two && $('normalise').checked && plot.kind !== 'share', share = plot.kind === 'share';
  const note = plot.counts.map((_, i) => `${two ? 'AB'[i] + ': ' : ''}` + (plot.fit ? fitText(plot.fit[i], plot.fe55)
    : share ? `${formatValue(plot.mean[i])} % in all` : `mean ${formatValue(plot.mean[i])}, median ${formatValue(plot.median[i])}`)
    + outsideText(plot.outside[i])).join(' · ') + (share ? ` · strips with ≥ ${plot.min} clusters` : '');
  const useful = !['time', 'hits0', 'hits1', 'hits2'].includes(plot.name);
  const box = plotBox($('result-plots'), plot.title, useful ? note : '');
  // one empty bin at each end closes the outline
  const { low, step, bins } = plot.x, x = centres({ low: low - step, step, bins: bins + 2 });
  const traces = plot.counts.map((counts, i) => {
    const sum = counts.reduce((a, b) => a + b, 0) || 1;
    return { x, y: [share ? null : 0, ...(same ? counts.map(v => 100 * v / sum) : counts), share ? null : 0], type: 'scatter', mode: 'lines', name: 'AB'[i],
      line: { shape: 'hvh', width: two && !i ? 3 : 1.6, color: FILE_COLORS[i] }, ...(two || share ? {} : { fill: 'tozeroy', fillcolor: '#2a78d633' }),
      hovertemplate: `%{x:.4~g}: %{y:.4~g}${same || share ? ' %' : ''}<extra>${two ? 'AB'[i] : ''}</extra>` };
  });
  // fitted curves, scaled like their histogram
  for (const [i, f] of (plot.fit ?? []).entries()) {
    if (!f) continue;
    const sum = plot.counts[i].reduce((a, b) => a + b, 0) || 1, scale = same ? 100 / sum : 1;
    for (const part of [f, f.escape].filter(Boolean))
      traces.push({ x: part.curve.x, y: part.curve.y.map(v => v * scale), type: 'scatter', mode: 'lines', showlegend: false,
        line: { dash: 'dash', width: 2, color: two ? FILE_COLORS[i] : '#222' }, hoverinfo: 'skip' });
  }
  Plotly.newPlot(box, traces, plotLayout({ hovermode: 'x', showlegend: two, legend: { x: 1, xanchor: 'right', y: 1 }, xaxis: { ...PLOT_AXIS, title: plot.x.title,
      range: [low, low + bins * step], ...(step === 1 && bins <= 16 ? { dtick: 1 } : {}) },
    yaxis: { ...PLOT_AXIS, title: share ? '% matched' : same ? '% of entries' : plot.name.startsWith('hits') ? 'hits' : 'clusters',
      ...(share ? { range: [0, 105] } : $('result-log').checked ? { type: 'log' } : { rangemode: 'tozero' }) } }), PLOT_OPTIONS);
}

// ── single cluster ───────────────────────────────────────────────────────────

async function loadCluster({ number, near = null, file = Results.cluster?.file ?? 0 }) {
  file = Math.min(file, Results.paths.length - 1);
  if (!Results.data.files[file].clusters) { $('cluster-card').hidden = true; return; }
  let c;
  try {
    c = await api('/api/results/cluster', { path: Results.paths[file], detector: Results.detector, number, near, position: Results.position });
  } catch (e) { return toast(e.message); }
  Results.cluster = { ...c, near, file };
  $('cluster-card').hidden = false;
  $('cluster-number').value = c.number + 1;
  $('cluster-number').max = c.clusters;
  $('cluster-count').textContent = `of ${formatCount(c.clusters)}${Results.paths.length > 1 ? ' in ' + 'AB'[file] : ''}`;
  $('cluster-back').disabled = c.number === 0;
  $('cluster-next').disabled = c.number === c.clusters - 1;
  $('cluster-info').textContent = `x = ${c.position[0].toFixed(2)}, y = ${c.position[1].toFixed(2)}, ${c.time.toFixed(6)} s`;
  $('cluster-plots').querySelectorAll('.plot').forEach(p => Plotly.purge(p));
  $('cluster-plots').replaceChildren();
  if (c.pads) return drawPadCluster(c);
  for (const p of c.planes) {
    const name = ['x', 'y', 'Third plane'][p.plane], range = [Math.min(...p.strips) - 3, Math.max(...p.strips) + 3];
    const common = { xaxis: { ...PLOT_AXIS, title: 'strip', range, tickformat: 'd' } };
    Plotly.newPlot(plotBox($('cluster-plots'), `${name}: charge`, 'Dashed: position'), [{ type: 'bar', x: p.strips, y: p.adcs, width: .9,
      marker: { color: FILE_COLORS[0] }, hovertemplate: 'strip %{x}: %{y} ADC<extra></extra>' }],
      plotLayout({ ...common, yaxis: { ...PLOT_AXIS, title: 'ADC' }, shapes: [{ type: 'line', x0: p.position, x1: p.position,
        yref: 'paper', y0: 0, y1: 1, line: { dash: 'dash', width: 1.5, color: '#333' } }] }), PLOT_OPTIONS);
    Plotly.newPlot(plotBox($('cluster-plots'), `${name}: time`, 'Since the time of the cluster in x'), [{ type: 'scatter', mode: 'markers',
      x: p.strips, y: p.times, marker: { size: 9, color: FILE_COLORS[0] }, hovertemplate: 'strip %{x}: %{y:.1f} ns<extra></extra>' }],
      plotLayout({ ...common, yaxis: { ...PLOT_AXIS, title: 'ns' } }), PLOT_OPTIONS);
  }
}

function drawPadCluster(c) {
  const p = c.planes[0];
  if (!p) return;
  const axis = (title, values) => ({ ...PLOT_AXIS, title, tickformat: 'd', range: [Math.min(...values) - 2.5, Math.max(...values) + 2.5], constrain: 'domain' });
  for (const [title, values, unit] of [['Charge', p.adcs, 'ADC'], ['Time since the time of the cluster', p.times, 'ns']])
    Plotly.newPlot(plotBox($('cluster-plots'), title, ''), [{ type: 'scatter', mode: 'markers+text', x: p.strips, y: p.other,
      text: values.map(v => v.toFixed(0)), textposition: 'top center',
      marker: { symbol: 'square', size: 16, color: values, colorscale: 'Viridis', colorbar: { thickness: 10, title: { text: unit, side: 'right' } } },
      hovertemplate: 'pad %{x}, %{y}: %{text} ' + unit + '<extra></extra>' }],
      plotLayout({ xaxis: axis('x (pad)', p.strips), yaxis: { ...axis('y (pad)', p.other), scaleanchor: 'x' } }), PLOT_OPTIONS);
}

// ── controls ─────────────────────────────────────────────────────────────────

async function chooseResult(title) { return chooseFile({ title, kind: 'root' }); }
async function setResults(paths) {
  const before = { paths: Results.paths, detector: Results.detector };
  Results.paths = paths;
  if (await loadResults() === false) Object.assign(Results, before);
}
$('open-result').addEventListener('click', async () => { const p = await chooseResult('Open ROOT file'); if (p) setResults([p]); });
$('compare-result').addEventListener('click', async () => {
  const p = await chooseResult('Compare with'); if (p) setResults([Results.paths[0], p]);
});
$('compare-end').addEventListener('click', () => setResults([Results.paths[0]]));
$('result-part').addEventListener('change', e => setResults([e.target.value, ...Results.paths.slice(1)]));
$('result-detector').addEventListener('change', e => { Results.detector = Number(e.target.value); loadResults(); });
$('result-position').addEventListener('change', e => { Results.position = e.target.value; loadResults(); });
for (const id of ['result-log', 'normalise']) $(id).addEventListener('change', () => Results.data && renderResults());
for (const id of ['fe55', 'fit-low', 'fit-high', 'cells']) $(id).addEventListener('change', () => Results.paths.length && loadResults());
$('cluster-back').addEventListener('click', () => loadCluster({ number: Results.cluster.number - 1 }));
$('cluster-next').addEventListener('click', () => loadCluster({ number: Results.cluster.number + 1 }));
$('cluster-number').addEventListener('change', e => loadCluster({ number: (Math.round(Number(e.target.value)) || 1) - 1 }));
