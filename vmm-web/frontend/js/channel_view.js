// Live monitor: spectra of one channel. Chosen with the controls, or by clicking a channel in the
// occupancy plot, a Channel × ADC heatmap or the Hits per channel plot.

const CHANNEL_PLOTS = ['plot-chv-hits', 'plot-chv-adc', 'plot-chv-tdc', 'plot-chv-bcid'];
const _chv = { key: null, channel: 0, snap: null, loading: false, again: false };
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
  const colors = counts.map((_, i) => i === _chv.channel ? PLOT_COLORS[1] : PLOT_COLORS[0]);
  const x = counts.map((_, i) => i);
  const traces = [{ x, y: counts, type: 'bar', name: 'shown', marker: { color: colors }, hovertemplate: 'channel %{x}: %{y} hits<extra></extra>' }];
  const ref = refScaled(refCounts, counts);
  if (ref) traces.push(refTrace(x, ref, REF_COLOR, 'reference'));
  _ensurePlot('plot-chv-hits', traces,
    { ...PLOT_LAYOUT, bargap: 0.1, showlegend: false,
      xaxis: { ...PLOT_LAYOUT.xaxis, range: [-0.5, 63.5], title: { text: 'channel', font: { size: 10 } } },
      yaxis: { ...PLOT_LAYOUT.yaxis, rangemode: 'tozero', title: { text: 'hits', font: { size: 10 } } } },
    point => selectChannel(_chv.key, point.x));
}

// One request at a time; a choice made meanwhile is loaded right after
async function _loadChannel() {
  if (_chv.loading) { _chv.again = true; return; }
  _chv.loading = true;
  try {
    do {
      _chv.again = false;
      const [fec, vmm] = _chv.key.split('.');
      const query = `/api/acq/channel?fec=${fec}&vmm=${vmm}&channel=${_chv.channel}`;
      const ch = await apiGet(query + sourceQuery());
      const ref = refShown() ? await apiGet(query + '&reference=true').catch(() => null) : null;
      if (`${ch.fec}.${ch.vmm}` === _chv.key && ch.channel === _chv.channel) _drawChannel(ch, ref);
    } while (_chv.again);
  } catch (e) {
    _chvEl('ch-info').textContent = 'Cannot read the channel: ' + e.message;
  } finally { _chv.loading = false; }
}

function _drawChannel(ch, ref) {
  const fmt = (mean, rms) => mean == null ? '—' : `${mean} ± ${rms}`;
  const setting = _channelSetting(ch.fec, ch.vmm, ch.channel);
  _chvEl('ch-info').textContent = `${vmmLabel(_chv.key)} channel ${ch.channel}: `
    + `${ch.hits.toLocaleString()} hits, ADC ${fmt(ch.adc_mean, ch.adc_rms)}, TDC ${fmt(ch.tdc_mean, ch.tdc_rms)}, `
    + `${ch.over_threshold.toLocaleString()} over threshold` + (setting ? ` — ${setting}` : '');

  const spectrum = (id, key, scale, title, trim) => {
    const counts = ch[key];
    let lo = 0, hi = counts.length - 1;
    if (trim && ch.hits) {
      while (lo < hi && !counts[lo]) lo++;
      while (hi > lo && !counts[hi]) hi--;
      lo = Math.max(0, lo - trim); hi = Math.min(counts.length - 1, hi + trim);
    }
    const xs = Array.from({ length: hi - lo + 1 }, (_, i) => (lo + i) * scale);
    const traces = [_histogram(xs, counts.slice(lo, hi + 1), PLOT_COLORS[0], 'shown')];
    const scaled = ref && refScaled(ref[key], counts);
    if (scaled) traces.push(refTrace(xs, scaled.slice(lo, hi + 1), REF_COLOR, 'reference'));
    _ensurePlot(id, traces,
      { ...PLOT_LAYOUT,
        xaxis: { ...PLOT_LAYOUT.xaxis, title: { text: title, font: { size: 10 } } },
        yaxis: { ...PLOT_LAYOUT.yaxis, rangemode: 'tozero', title: { text: 'hits', font: { size: 10 } } },
        annotations: ch.hits ? [] : [{ text: 'No hits in this channel', showarrow: false, font: { size: 11, color: '#666' },
                                       xref: 'paper', yref: 'paper', x: 0.5, y: 0.5 }] });
  };
  spectrum('plot-chv-adc', 'adc', 1, 'ADC (counts)', 8);
  spectrum('plot-chv-tdc', 'tdc', 1, 'TDC (counts)', 4);
  spectrum('plot-chv-bcid', 'bcid', 32, 'BCID (32 per bin)', 2);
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
_chvEl('ch-prev').addEventListener('click', () => selectChannel(_chv.key, (_chv.channel + 63) % 64));
_chvEl('ch-next').addEventListener('click', () => selectChannel(_chv.key, (_chv.channel + 1) % 64));
