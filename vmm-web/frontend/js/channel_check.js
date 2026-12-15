// Live monitor: channels far above (noisy) or below (dead, low) the median of their VMM

let _ccResult = null;

function renderChannelCheck(state, enable) {
  enable('cc-check-btn', state.revision > 0);
  const ticked = document.querySelectorAll('#cc-body input:checked').length;
  const canMask = hasControl() && !state.run.active && !state.acq_running && !state.busy && !state.calib?.active;
  enable('cc-mask-btn', canMask && ticked > 0);
  document.getElementById('cc-mask-btn').title = canMask ? 'Mask the ticked channels in the active configuration'
    : !hasControl() ? 'Take control to mask channels' : 'Stop the run and acquisition to change the configuration';
}

const _vmmName = v => `FEC ${v.fec} hybrid ${v.hybrid} VMM ${v.chip}`;

document.getElementById('cc-check-btn').addEventListener('click', async () => {
  const noisy = document.getElementById('cc-noisy').value, dead = document.getElementById('cc-dead').value;
  try {
    _ccResult = await apiGet(`/api/acq/channel_check?noisy_factor=${noisy}&dead_fraction=${dead}` + sourceQuery());
  } catch (e) { toast('Cannot check the channels: ' + e.message, 'err'); return; }
  _drawChannelCheck(_ccResult);
});

function _drawChannelCheck(result) {
  const statusText = { ok: '', 'few hits': 'too few hits to find dead channels', 'no hits': 'no hits at all' };
  const summary = result.vmms.map(v => {
    const problem = statusText[v.status];
    return `${_vmmName(v)}: ${v.hits.toLocaleString()} hits, median ${Math.round(v.median)} per channel`
      + (v.masked ? `, ${v.masked} masked` : '') + (problem ? ` — ${problem}` : '');
  });
  const el = document.getElementById('cc-summary');
  el.replaceChildren(...summary.map((text, i) => Object.assign(document.createElement('div'),
    { textContent: text, className: result.vmms[i].status === 'ok' ? '' : 'cc-warn' })));
  const body = document.getElementById('cc-body');
  const rows = result.vmms.flatMap(v => v.channels.map(c => {
    const row = document.createElement('tr');
    row.className = 'cc-' + c.verdict;
    const tick = Object.assign(document.createElement('input'), { type: 'checkbox', checked: c.verdict === 'noisy' });
    tick.addEventListener('click', e => e.stopPropagation());
    tick.addEventListener('change', () => App.state && renderChannelCheck(App.state, (id, on) => { document.getElementById(id).disabled = !on; }));
    row.dataset.fec = v.fec; row.dataset.hybrid = v.hybrid; row.dataset.chip = v.chip; row.dataset.channel = c.channel;
    const cells = [_vmmName(v), c.channel, c.hits.toLocaleString(), c.ratio ?? '—', c.verdict];
    row.append(Object.assign(document.createElement('td'), {}), ...cells.map(t => Object.assign(document.createElement('td'), { textContent: t })));
    row.firstChild.append(tick);
    row.title = 'Click to show this channel in the Channel panel';
    if (v.key) row.addEventListener('click', () => selectChannel(v.key, c.channel, true));
    return row;
  }));
  body.replaceChildren(...rows);
  if (!rows.length) {
    const row = body.insertRow(), cell = row.insertCell();
    cell.colSpan = 6; cell.textContent = 'No noisy or dead channels found.';
  }
  document.getElementById('cc-note').textContent =
    `${result.noisy} noisy, ${result.dead} dead or low. Noisy channels are ticked; tick or untick, then mask.`;
  if (App.state) renderChannelCheck(App.state, (id, on) => { document.getElementById(id).disabled = !on; });
}

document.getElementById('cc-mask-btn').addEventListener('click', async () => {
  const rows = [...document.querySelectorAll('#cc-body input:checked')].map(i => i.closest('tr').dataset);
  if (!App.config || !rows.length) return;
  for (const r of rows) {
    const fec = App.config.fecs.find(f => String(f.fec) === r.fec);
    const hybrid = fec?.hybrids.find(h => String(h.hybrid) === r.hybrid);
    const vmm = hybrid?.[`vmm${r.chip}`];
    if (!vmm) continue;
    const key = `channel${String(r.channel).padStart(2, '0')}`;
    vmm[key] = { ...(vmm[key] || defaultChannel()), sm: 1 };
  }
  try {
    await syncConfig();
    renderTree(); renderChMap();
    toast(`${rows.length} channel(s) masked. Press Configure to send them, Save to keep them in the file.`);
    document.querySelectorAll('#cc-body input:checked').forEach(i => {
      i.checked = false; i.disabled = true; i.closest('tr').classList.add('cc-masked');
    });
  } catch (e) { toast('Not masked: ' + e.message, 'err'); }
});
