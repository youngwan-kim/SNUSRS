// Mapping check: strip against strip for hits at the same time, and suggestions. Made by the server
// (preview.check_mapping) after each change.
let _checkNumber = 0, _checkTimer = null, _checkedFor = null;

function scheduleCheck(what) {
  if (what === 'selection') return;
  const key = `${State.capture?.path} ${State.detector}`;
  if (key !== _checkedFor) { _checkedFor = key; Drawing.xy = null; clearCheck(); }
  clearTimeout(_checkTimer);
  _checkNumber++;                                       // answers still under way are out of date
  if (State.capture && State.detector !== null) _checkTimer = setTimeout(runCheck, 120);
}

function clearCheck() {
  $('suggestions').replaceChildren();
  $('suggestion-box').hidden = true;
  $('check-plots').querySelectorAll('.plot').forEach(p => Plotly.purge(p));
  $('check-plots').replaceChildren();
}

async function runCheck() {
  const number = _checkNumber, window_ = Number($('window').value);
  if (!(window_ > 0)) return toast('The time window must be above 0');
  let result;
  try {
    result = await api('/api/check', { path: State.capture.path, geometry: State.geometry, detector: State.detector, window: window_ });
  } catch (e) { if (number === _checkNumber) toast(e.message); return; }
  if (number !== _checkNumber) return;
  Drawing.xy = result.xy?.events ? result.xy : null;
  draw();

  $('suggestions').replaceChildren(...result.suggestions.map(s => {
    const apply = element('button', { textContent: 'Apply' });
    apply.onclick = () => { apply.disabled = true; State.selection = s.vmms; tryEdit(...s.operations); };
    return element('div', { className: 'suggestion' }, element('span', { textContent: s.text }), apply);
  }));

  $('suggestion-box').hidden = !result.suggestions.length;
  $('check-help').textContent = result.planes[0]?.plane === null
    ? 'A particle fires neighbouring pads at the same time: the better the mapping, the more pairs are neighbours. '
      + 'Suggestions for pads cover exchanged odd and even channels only.'
    : 'A particle fires neighbouring strips at the same time. With the right mapping, hits close in time lie along '
      + 'the diagonal; a wrong one shows steps, gaps or a cross.';

  $('check-plots').querySelectorAll('.plot').forEach(p => Plotly.purge(p));
  $('check-plots').replaceChildren();
  for (const p of result.planes) {
    const name = p.plane === null ? 'Pads' : `Plane ${p.plane}`;
    const text = p.pairs ? `${name}: ${Math.round(100 * p.neighbours)} % of ${p.pairs.toLocaleString('en')} pairs are neighbours`
      : `${name}: no hits at the same time`;
    const plot = element('div', { className: 'plot' });
    const box = element('div', { className: 'check-plot' }, element('p', { className: 'note', textContent: text }));
    $('check-plots').append(box);
    if (p.plane === null || !p.pairs) continue;
    box.append(plot);
    const axis = { showline: true, mirror: true, ticks: 'inside', zeroline: false };
    Plotly.newPlot(plot, [{ type: 'heatmap', z: p.matrix.map(row => row.map(v => v ? Math.log10(v) : null)), text: p.matrix,
      dx: p.step, dy: p.step, colorscale: 'Viridis', showscale: false,
      hovertemplate: 'strips %{x} and %{y}: %{text} pairs<extra></extra>' }],
      { margin: { l: 45, r: 10, t: 10, b: 38 }, font: { size: 11 }, xaxis: { ...axis, title: 'strip' },
        yaxis: { ...axis, title: 'strip at the same time' } }, { displayModeBar: false, responsive: true });
  }
}

onChange.push(scheduleCheck);
$('window').addEventListener('change', () => scheduleCheck('window'));
