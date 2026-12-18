// Live monitor: spectra of one channel, or of four following ones, after the plot window of the
// BabyMIND front-end program. Chosen with the controls, or by clicking a channel in the occupancy
// plot, a Channel × ADC heatmap or the Hits per channel plot.

const SPECTRUM_PLOTS = ['plot-chv-0', 'plot-chv-1', 'plot-chv-2', 'plot-chv-3'];
const CHANNEL_PLOTS = ['plot-chv-hits', ...SPECTRUM_PLOTS];
const N_CHANNELS = 64;
// scale: values per bin as counted by the server; margin: bins shown left and right of the hits
const QUANTITIES = {
  adc:  { title: 'Charge (ADC)',       axis: 'ADC (counts)', scale: 1,  margin: 8 },
  tdc:  { title: 'Fine time (TDC)',    axis: 'TDC (counts)', scale: 1,  margin: 4 },
  bcid: { title: 'Coarse time (BCID)', axis: 'BCID',         scale: 32, margin: 2 },
};
const LOG_FLOOR = 0.5;      // where empty bins are drawn on a logarithmic axis
// drawn: the spectra on the page, for the files
const _chv = { key: null, channel: 0, snap: null, loading: false, again: false, drawn: null };
const _chvEl = id => document.getElementById(id);

// From the monitor (once per second while plots are live) and after a new choice
function updateChannelView(snap) {
  _chv.snap = snap;
  const keys = Object.keys(snap.channels_per_vmm || {});
  _fillVmmChoice(keys);
  if (!_chv.key || !keys.includes(_chv.key)) {
    if (!keys.length) return;
    _chv.key = keys[0];
    _chvEl('ch-vmm').value = _chv.key;
  }
  _drawHitsPerChannel(snap.channels_per_vmm[_chv.key], refShown() ? _sv.ref.channels_per_vmm?.[_chv.key] : null);
  _loadChannel();
}

// show: bring the channel plots into view (for clicks elsewhere on the page)
function selectChannel(key, channel, show = false) {
  if (key == null || channel == null) return;
  _chv.key = key;
  _chv.channel = Math.max(0, Math.min(63, Math.round(channel)));
  _chvEl('ch-vmm').value = key;
  _chvEl('ch-num').value = _chv.channel;
  if (_chv.snap) updateChannelView(_chv.snap);
  if (show) _chvEl('ch-view').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// The chosen channel, and with 4 channels the next three
function _shownChannels() {
  const n = Number(_chvEl('ch-count').value);
  return Array.from({ length: n }, (_, i) => _chv.channel + i).filter(c => c < N_CHANNELS);
}

const _logScale = () => _chvEl('ch-log').checked;

function _hitsAxis(largest) {
  const title = { text: 'hits', font: { size: 10 } };
  if (!_logScale()) return { ...PLOT_LAYOUT.yaxis, type: 'linear', rangemode: 'tozero', title };
  return { ...PLOT_LAYOUT.yaxis, type: 'log', dtick: largest > 20 ? 1 : 'D1', title,
           range: [Math.log10(LOG_FLOOR), Math.log10(Math.max(largest, 1) * 2)] };
}

function _fillVmmChoice(keys) {
  const select = _chvEl('ch-vmm');
  const have = [...select.options].map(o => o.value).filter(Boolean);
  if (have.join() === keys.join()) return;
  select.replaceChildren(...keys.map(k => {
    const [, vmm] = k.split('.').map(Number);
    return new Option(`${vmmLabel(k)} (hybrid ${vmm >> 1}, chip ${vmm & 1})`, k);
  }));
  if (!keys.length) select.append(new Option('no data yet', ''));
  if (_chv.key && keys.includes(_chv.key)) select.value = _chv.key;
}

function _drawHitsPerChannel(counts, refCounts) {
  if (!counts) return;
  const shown = _shownChannels();
  const colors = counts.map((_, i) => shown.includes(i) ? PLOT_COLORS[1] : PLOT_COLORS[0]);
  const x = counts.map((_, i) => i);
  const traces = [{ x, y: counts, type: 'bar', name: 'shown', marker: { color: colors }, hovertemplate: 'channel %{x}: %{y} hits<extra></extra>' }];
  const ref = refScaled(refCounts, counts);
  if (ref) traces.push(refTrace(x, ref, REF_COLOR, 'reference'));
  _ensurePlot('plot-chv-hits', traces,
    { ...PLOT_LAYOUT, bargap: 0.1, showlegend: false,
      xaxis: { ...PLOT_LAYOUT.xaxis, range: [-0.5, 63.5], title: { text: 'channel', font: { size: 10 } } },
      yaxis: _hitsAxis(Math.max(...counts)) },
    point => selectChannel(_chv.key, point.x));
}

// One load at a time; a choice made meanwhile is loaded right after
async function _loadChannel() {
  if (_chv.loading) { _chv.again = true; return; }
  _chv.loading = true;
  try {
    do {
      _chv.again = false;
      const key = _chv.key, channels = _shownChannels();
      const [fec, vmm] = key.split('.');
      const withRef = refShown();
      const spectra = await Promise.all(channels.map(async c => {
        const query = `/api/acq/channel?fec=${fec}&vmm=${vmm}&channel=${c}`;
        const [data, ref] = await Promise.all([
          apiGet(query + sourceQuery()),
          withRef ? apiGet(query + '&reference=true').catch(() => null) : null]);
        return { data, ref };
      }));
      if (key === _chv.key && channels.join() === _shownChannels().join()) _drawChannels(key, spectra);
    } while (_chv.again);
  } catch (e) {
    _chvEl('ch-info').textContent = 'Cannot read the channel: ' + e.message;
  } finally { _chv.loading = false; }
}

function _drawChannels(key, spectra) {
  const quantity = _chvEl('ch-quantity').value;
  const quantities = quantity === 'all' ? Object.keys(QUANTITIES) : [quantity];
  const plots = spectra.flatMap(s => quantities.map(q => ({ ...s, quantity: q })));
  _chv.drawn = { key, plots };
  _showInfo(key, spectra.map(s => s.data));

  SPECTRUM_PLOTS.forEach((id, i) => {
    const box = _chvEl(id).parentElement, plot = plots[i];
    box.hidden = !plot;
    if (!plot) return;
    const title = QUANTITIES[plot.quantity].title;
    box.querySelector('.plot-title').textContent = `Channel ${plot.data.channel}: ${title}`;
    _drawSpectrum(id, plot);
  });
  _chvEl('ch-png-btn').disabled = _chvEl('ch-csv-btn').disabled = false;
}

function _showInfo(key, channels) {
  const describe = ch => {
    const fmt = (mean, rms) => mean == null ? '—' : `${mean} ± ${rms}`;
    const setting = _channelSetting(ch.fec, ch.vmm, ch.channel);
    return `${ch.hits.toLocaleString()} hits, ADC ${fmt(ch.adc_mean, ch.adc_rms)}, TDC ${fmt(ch.tdc_mean, ch.tdc_rms)}, `
      + `${ch.over_threshold.toLocaleString()} over threshold` + (setting ? ` — ${setting}` : '');
  };
  const first = channels[0].channel, last = channels[channels.length - 1].channel;
  _chvEl('ch-info').textContent = channels.length === 1
    ? `${vmmLabel(key)} channel ${first}: ${describe(channels[0])}`
    : `${vmmLabel(key)} channels ${first}–${last}: ${channels.reduce((s, c) => s + c.hits, 0).toLocaleString()} hits`;
}

function _rebin(counts, n) {
  const out = new Array(Math.ceil(counts.length / n)).fill(0);
  counts.forEach((v, i) => { out[Math.floor(i / n)] += v; });
  return out;
}

function _drawSpectrum(id, { data, ref, quantity }) {
  const q = QUANTITIES[quantity];
  const rebin = Number(_chvEl('ch-rebin').value), width = q.scale * rebin;     // width: values per bin
  const counts = _rebin(data[quantity], rebin);
  let lo = 0, hi = counts.length - 1;
  if (!_chvEl('ch-full').checked && data.hits) {
    const margin = Math.ceil(q.margin / rebin);
    while (lo < hi && !counts[lo]) lo++;
    while (hi > lo && !counts[hi]) hi--;
    lo = Math.max(0, lo - margin); hi = Math.min(counts.length - 1, hi + margin);
  }
  const bins = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
  // The middle of each bin. The outer edges are added, or the first and last bin would be drawn half.
  const edges = a => [a[0], ...a, a[a.length - 1]];
  const x = [lo * width - 0.5, ...bins.map(b => b * width + (width - 1) / 2), (hi + 1) * width - 0.5];
  const height = v => _logScale() ? Math.max(v, LOG_FLOOR) : v;
  const shown = counts.slice(lo, hi + 1);

  const traces = [{ ..._histogram(x, edges(shown.map(height)), PLOT_COLORS[0], 'shown'), hoverinfo: 'text',
    text: edges(bins.map((b, i) => `${width > 1 ? `${b * width}–${(b + 1) * width - 1}` : b}: ${shown[i].toLocaleString()} hits`)) }];
  const scaled = ref && refScaled(ref[quantity], data[quantity]);
  if (scaled) traces.push(refTrace(x, edges(_rebin(scaled, rebin).slice(lo, hi + 1).map(height)), REF_COLOR, 'reference'));

  const note = data.hits
    ? { text: _statistics(data, quantity), align: 'left', x: 0.99, y: 0.98, xanchor: 'right', yanchor: 'top',
        bgcolor: '#fff', bordercolor: '#000', borderwidth: 1, borderpad: 3, font: { size: 10 } }
    : { text: 'No hits in this channel', x: 0.5, y: 0.5, font: { size: 11, color: '#666' } };
  _ensurePlot(id, traces,
    { ...PLOT_LAYOUT, showlegend: false,
      xaxis: { ...PLOT_LAYOUT.xaxis, range: [lo * width - 0.5, (hi + 1) * width - 0.5],
               title: { text: q.axis + (width > 1 ? `, ${width} per bin` : ''), font: { size: 10 } } },
      yaxis: _hitsAxis(Math.max(...shown)),
      annotations: [{ ...note, showarrow: false, xref: 'paper', yref: 'paper' }] });
}

// Statistics box as in ROOT. BCID has no mean: it only tells the place in the cycle.
function _statistics(data, quantity) {
  const lines = [`Entries ${data.hits.toLocaleString()}`];
  if (quantity !== 'bcid') lines.push(`Mean ${data[quantity + '_mean']}`, `RMS ${data[quantity + '_rms']}`);
  return lines.join('<br>');
}

// Mask, trim and test pulse of the channel in the active configuration. The FEC ID in the data
// is the last byte of the FEC's IP address modulo 16.
function _channelSetting(fecId, vmm, channel) {
  const fec = App.config?.fecs?.find(f => Number(String(f.ip_fec).split('.').pop()) % 16 === fecId);
  const hybrid = fec?.hybrids?.find(h => Number(h.hybrid) === vmm >> 1);
  const c = hybrid?.[`vmm${vmm & 1}`]?.[`channel${String(channel).padStart(2, '0')}`];
  if (!c) return '';
  return [c.sm ? 'masked' : null, `trim sd=${c.sd ?? 0}`, c.st ? 'test pulse on' : null,
          c.smx ? 'on the monitor output' : null].filter(Boolean).join(', ');
}

// ── controls ─────────────────────────────────────────────────────────────────

_chvEl('ch-vmm').addEventListener('change', e => selectChannel(e.target.value || null, _chv.channel));
_chvEl('ch-num').addEventListener('change', e => selectChannel(_chv.key, Number(e.target.value)));
const _step = by => selectChannel(_chv.key, (_chv.channel + by * Number(_chvEl('ch-count').value) + N_CHANNELS) % N_CHANNELS);
_chvEl('ch-prev').addEventListener('click', () => _step(-1));
_chvEl('ch-next').addEventListener('click', () => _step(1));

// Four channels are shown in one quantity only
_chvEl('ch-count').addEventListener('change', () => {
  const four = _chvEl('ch-count').value === '4', quantity = _chvEl('ch-quantity');
  quantity.querySelector('option[value="all"]').disabled = four;
  if (four && quantity.value === 'all') quantity.value = 'adc';
});
['ch-count', 'ch-quantity', 'ch-rebin', 'ch-log', 'ch-full'].forEach(id =>
  _chvEl(id).addEventListener('change', () => { if (_chv.snap) updateChannelView(_chv.snap); }));

_chvEl('ch-clear-btn').addEventListener('click', () => _chvEl('mon-reset-btn').click());

// ── files ────────────────────────────────────────────────────────────────────

function _saveFile(blob, extension) {
  const [fec, vmm] = _chv.drawn.key.split('.'), plots = _chv.drawn.plots;
  const first = plots[0].data.channel, last = plots[plots.length - 1].data.channel;
  const what = [...new Set(plots.map(p => p.quantity))].join('-');
  const time = new Date().toLocaleString('sv-SE').replace(/[- :]/g, '');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = `SNUSRS_FEC${fec}_VMM${vmm}_ch${first}${last > first ? '-' + last : ''}_${what}_${time}.${extension}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

// The shown spectra in one picture, two in a row, with their titles
async function _plotToFile() {
  const W = 640, H = 420, TITLE = 28, SCALE = 2;
  const label = vmmLabel(_chv.drawn.key);
  const boxes = SPECTRUM_PLOTS.map(id => _chvEl(id)).filter(el => !el.parentElement.hidden);
  const pictures = await Promise.all(boxes.map(async el => {
    const title = `${label}, ${el.parentElement.querySelector('.plot-title').textContent}`;
    const image = new Image();
    image.src = await Plotly.toImage(el, { format: 'png', width: W, height: H, scale: SCALE });
    await image.decode();
    return { title, image };
  }));
  const columns = Math.min(2, pictures.length);
  const canvas = document.createElement('canvas');
  canvas.width = columns * W * SCALE;
  canvas.height = Math.ceil(pictures.length / columns) * (H + TITLE) * SCALE;
  const c = canvas.getContext('2d');
  c.scale(SCALE, SCALE);
  c.fillStyle = '#fff';
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.fillStyle = '#000';
  c.font = 'bold 14px "DejaVu Sans", Tahoma, Arial, sans-serif';
  c.textAlign = 'center';
  pictures.forEach(({ title, image }, i) => {
    const x = (i % columns) * W, y = Math.floor(i / columns) * (H + TITLE);
    c.fillText(title, x + W / 2, y + 20);
    c.drawImage(image, x, y + TITLE, W, H);
  });
  _saveFile(await new Promise(done => canvas.toBlob(done, 'image/png')), 'png');
}

function _dataToFile() {
  const rebin = Number(_chvEl('ch-rebin').value);
  const lines = ['fec,vmm,channel,quantity,from,to,hits'];
  for (const { data, quantity } of _chv.drawn.plots) {
    const width = QUANTITIES[quantity].scale * rebin;
    _rebin(data[quantity], rebin).forEach((hits, b) =>
      lines.push([data.fec, data.vmm, data.channel, quantity, b * width, (b + 1) * width - 1, hits].join()));
  }
  _saveFile(new Blob([lines.join('\n') + '\n'], { type: 'text/csv' }), 'csv');
}

_chvEl('ch-png-btn').addEventListener('click', () => _plotToFile().catch(e => toast('Plot not saved: ' + e.message, 'err')));
_chvEl('ch-csv-btn').addEventListener('click', _dataToFile);
