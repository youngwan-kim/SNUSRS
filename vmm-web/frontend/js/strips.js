// Live monitor: hits per detector strip, with the detector map written like convertFile's -vmm and -axis

let _stripPlanes = '';      // detector.plane list of the plots shown

function clearStripPlots() {
  const area = document.getElementById('strip-plots');
  area.querySelectorAll('.js-plotly-plot').forEach(Plotly.purge);
  area.replaceChildren();
  _stripPlanes = '';
}

function updateStripPlots(planes) {
  if (!planes) return;
  const area = document.getElementById('strip-plots');
  const names = planes.map(p => `${p.detector}.${p.plane}`).join();
  if (names !== _stripPlanes) {
    clearStripPlots();
    _stripPlanes = names;
    for (const p of planes) {
      const box = document.createElement('div');
      box.className = 'plot-box';
      box.innerHTML = `<div class="plot-title">Detector ${p.detector}, plane ${p.plane}</div>`
        + `<div id="plot-strip-${p.detector}-${p.plane}" style="height:220px"></div>`;
      area.append(box);
    }
  }
  document.getElementById('strip-note').textContent = planes.length
    ? 'Hits per strip since the last reset.'
    : 'No strip map yet. Enter the -vmm and -axis of your convertFile command under Strip map.';
  for (const p of planes) {
    const el = document.getElementById(`plot-strip-${p.detector}-${p.plane}`);
    const layout = { ...PLOT_LAYOUT, bargap: 0,
      xaxis: { ...PLOT_LAYOUT.xaxis, range: [-0.5, p.hits.length - 0.5], title: { text: 'strip', font: { size: 10 } } },
      yaxis: { ...PLOT_LAYOUT.yaxis, rangemode: 'tozero', title: { text: 'hits', font: { size: 10 } } } };
    Plotly.react(el, [{ x: p.hits.map((_, i) => i), y: p.hits, type: 'bar',
      marker: { color: PLOT_COLORS[p.plane] }, hovertemplate: 'strip %{x}: %{y} hits<extra></extra>' }],
      layout, { responsive: true, displayModeBar: false });
  }
}

// ── dialog ───────────────────────────────────────────────────────────────────

const _stripField = id => document.getElementById('strip-' + id);

function _stripArgs() {
  const vmm = _stripField('vmm').value.replace(/\s+/g, ''), axis = _stripField('axis').value.replace(/\s+/g, '');
  _stripField('args').textContent = (vmm ? `-vmm "${vmm}"` : '') + (axis ? ` -axis "${axis}"` : '')
    + (_stripField('swap').checked ? ' -map gem_swapped' : '');
}
['vmm', 'axis', 'swap'].forEach(id => _stripField(id).addEventListener('input', _stripArgs));

document.getElementById('strip-map-btn').addEventListener('click', async () => {
  try {
    const map = await apiGet('/api/acq/strip_map');
    _stripField('vmm').value = map.vmm;
    _stripField('axis').value = map.axis;
    _stripField('swap').checked = map.swap;
  } catch (e) { toast('Cannot read the strip map: ' + e.message, 'err'); return; }
  _stripArgs();
  _stripField('save').title = hasControl() ? '' : 'Take control to change the strip map';
  _stripField('dialog').showModal();
});

// Every VMM of the configuration on detector 0, plane 0, in order; to be edited
_stripField('fill-btn').addEventListener('click', () => {
  const entries = [];
  for (const fec of App.config?.fecs || []) {
    const id = Number(String(fec.ip_fec).split('.').pop()) % 16;
    for (const h of fec.hybrids || []) for (const i of [0, 1]) if (`vmm${i}` in h) entries.push(`[0,0,${id},${2 * h.hybrid + i}]`);
  }
  if (!entries.length) { toast('Load a configuration first', 'err'); return; }
  _stripField('vmm').value = `[${entries.join(',')}]`;
  _stripField('axis').value = '';
  _stripArgs();
});

_stripField('dialog').addEventListener('close', async () => {
  if (_stripField('dialog').returnValue !== 'ok') return;
  try {
    await apiPut('/api/acq/strip_map', { vmm: _stripField('vmm').value.trim(), axis: _stripField('axis').value.trim(),
                                         swap: _stripField('swap').checked });
    toast('Strip map saved');
  } catch (e) { toast('Not saved: ' + e.message, 'err'); }
});
