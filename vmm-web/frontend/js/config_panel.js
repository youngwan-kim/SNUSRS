// ── Config panel — tab-based UI ───────────────────────────────────────────────

// ── VMM global register metadata (matches vmm.h / vmm.cpp defaults) ──────────
const VMM_GLOBAL_REGS = [
  // Signal
  { key:'sg',       max:7,    def:2,   label:'sg',       desc:'Gain: 0=0.5, 1=1, 2=3, 3=4.5, 4=6, 5=9, 6=12, 7=16 mV/fC', group:'Signal' },
  { key:'st',       max:3,    def:0,   label:'st',       desc:'Peaking time: 0=200ns, 1=100ns, 2=50ns, 3=25ns',             group:'Signal' },
  { key:'stc',      max:3,    def:0,   label:'stc',      desc:'Conversion time: 0=60ns, 1=100ns, 2=350ns, 3=650ns',         group:'Signal' },
  { key:'sfam',     max:1,    def:0,   label:'sfam',     desc:'Timing: 0=at threshold, 1=at peak',                          group:'Signal' },
  { key:'sfm',      max:1,    def:0,   label:'sfm',      desc:'Filter mode enable',                                         group:'Signal' },
  { key:'sfa',      max:1,    def:0,   label:'sfa',      desc:'Filter active',                                              group:'Signal' },
  { key:'sbip',     max:1,    def:1,   label:'sbip',     desc:'Bipolar input (1=enable)',                                   group:'Signal' },
  { key:'sng',      max:1,    def:0,   label:'sng',      desc:'Negative polarity',                                          group:'Signal' },
  { key:'ssh',      max:1,    def:0,   label:'ssh',      desc:'Sample-and-hold mode',                                       group:'Signal' },
  // Threshold
  { key:'sdt',      max:1023, def:300, label:'sdt',      desc:'Coarse threshold DAC (0–1023)',                              group:'Threshold' },
  { key:'sdcks',    max:1,    def:0,   label:'sdcks',    desc:'Threshold DAC clock select',                                 group:'Threshold' },
  { key:'sdcka',    max:1,    def:0,   label:'sdcka',    desc:'Threshold DAC clock active',                                 group:'Threshold' },
  { key:'sdck6b',   max:1,    def:0,   label:'sdck6b',   desc:'6-bit threshold DAC clock',                                  group:'Threshold' },
  // Test Pulse
  { key:'sdp10',    max:1023, def:300, label:'sdp10',    desc:'Test pulse DAC amplitude (0–1023)',                          group:'Test Pulse' },
  { key:'sdp',      max:1,    def:0,   label:'sdp',      desc:'Test pulse polarity (0=positive)',                           group:'Test Pulse' },
  { key:'sp',       max:1,    def:0,   label:'sp',       desc:'Test pulse enable to pads',                                  group:'Test Pulse' },
  { key:'stpp',     max:1,    def:0,   label:'stpp',     desc:'Test pulse to pad',                                          group:'Test Pulse' },
  // ADC
  { key:'s10b',     max:1,    def:1,   label:'s10b',     desc:'10-bit ADC enable',                                          group:'ADC' },
  { key:'s8b',      max:1,    def:1,   label:'s8b',      desc:'8-bit ADC enable',                                           group:'ADC' },
  { key:'s6b',      max:1,    def:0,   label:'s6b',      desc:'6-bit ADC enable',                                           group:'ADC' },
  { key:'s32',      max:1,    def:0,   label:'s32',      desc:'32-sample average mode',                                     group:'ADC' },
  { key:'sc10b',    max:3,    def:3,   label:'sc10b',    desc:'10b ADC clock: 0=200+120ns, 1=200+60ns(MSB), 2=200+60ns(LSB), 3=200ns', group:'ADC' },
  { key:'sc8b',     max:3,    def:3,   label:'sc8b',     desc:'8b ADC clock: 0=100+120ns, 1=100+60ns(MSB), 2=100+60ns(LSB), 3=100ns',  group:'ADC' },
  { key:'sc6b',     max:1,    def:0,   label:'sc6b',     desc:'6-bit ADC clock',                                            group:'ADC' },
  { key:'stot',     max:1,    def:0,   label:'stot',     desc:'Time-over-threshold mode',                                   group:'ADC' },
  { key:'sttt',     max:1,    def:0,   label:'sttt',     desc:'ToT threshold crossing',                                     group:'ADC' },
  // Monitor
  { key:'sm5_sm0',  max:67,   def:67,  label:'sm5_sm0',  desc:'Monitor: 0–63=channel, 64=Pulser DAC, 65=Threshold DAC, 66=Bandgap, 67=Temp sensor', group:'Monitor' },
  { key:'scmx',     max:1,    def:0,   label:'scmx',     desc:'Channel monitor enable (auto-set by sm5_sm0)',               group:'Monitor' },
  { key:'sbmx',     max:1,    def:0,   label:'sbmx',     desc:'Monitor bandwidth select',                                   group:'Monitor' },
  { key:'sbft',     max:1,    def:0,   label:'sbft',     desc:'Monitor filter bypass (top)',                                group:'Monitor' },
  { key:'sbfp',     max:1,    def:0,   label:'sbfp',     desc:'Monitor filter bypass (peak)',                               group:'Monitor' },
  { key:'sbfm',     max:1,    def:1,   label:'sbfm',     desc:'Monitor filter bypass (main)',                               group:'Monitor' },
  { key:'slg',      max:1,    def:0,   label:'slg',       desc:'Leakage current monitor',                                   group:'Monitor' },
  { key:'srat',     max:1,    def:0,   label:'srat',     desc:'Neighbour-trigger readout',                                  group:'Monitor' },
  // Readout
  { key:'sfrst',    max:1,    def:0,   label:'sfrst',    desc:'FIFO reset',                                                 group:'Readout' },
  { key:'stcr',     max:1,    def:0,   label:'stcr',     desc:'Test clock reset',                                           group:'Readout' },
  { key:'sdrv',     max:1,    def:0,   label:'sdrv',     desc:'Driver strength',                                            group:'Readout' },
  { key:'ssart',    max:1,    def:0,   label:'ssart',    desc:'Serial ART readout',                                         group:'Readout' },
  { key:'srec',     max:1,    def:0,   label:'srec',     desc:'Serial receive',                                             group:'Readout' },
  { key:'stlc',     max:1,    def:0,   label:'stlc',     desc:'TTC L0 command',                                             group:'Readout' },
  // Trigger
  { key:'sL0enaV',  max:1,    def:0,   label:'sL0enaV',  desc:'L0 enable for VMM',                                         group:'Trigger' },
  { key:'slh',      max:1,    def:0,   label:'slh',      desc:'L0 latency hold',                                            group:'Trigger' },
  { key:'slxh',     max:1,    def:0,   label:'slxh',     desc:'L0 extended hold',                                           group:'Trigger' },
  { key:'stgc',     max:1,    def:0,   label:'stgc',     desc:'sTGC mode enable',                                           group:'Trigger' },
  // Control
  { key:'reset1',   max:1,    def:0,   label:'reset1',   desc:'Soft reset 1',                                               group:'Control' },
  { key:'reset2',   max:1,    def:0,   label:'reset2',   desc:'Soft reset 2',                                               group:'Control' },
  // LVDS
  { key:'slvs',     max:1,    def:0,   label:'slvs',     desc:'LVDS driver enable',                                         group:'LVDS' },
  { key:'slvsbc',   max:1,    def:0,   label:'slvsbc',   desc:'LVDS bunch-crossing clock',                                  group:'LVDS' },
  { key:'slvstp',   max:1,    def:0,   label:'slvstp',   desc:'LVDS test pulse',                                            group:'LVDS' },
  { key:'slvstk',   max:1,    def:0,   label:'slvstk',   desc:'LVDS token clock',                                           group:'LVDS' },
  { key:'slvsdt',   max:1,    def:0,   label:'slvsdt',   desc:'LVDS data',                                                  group:'LVDS' },
  { key:'slvsart',  max:1,    def:0,   label:'slvsart',  desc:'LVDS ART',                                                   group:'LVDS' },
  { key:'slvstki',  max:1,    def:0,   label:'slvstki',  desc:'LVDS token clock input',                                     group:'LVDS' },
  { key:'slvsena',  max:1,    def:0,   label:'slvsena',  desc:'LVDS enable',                                                group:'LVDS' },
  { key:'slvs6b',   max:1,    def:0,   label:'slvs6b',   desc:'LVDS 6-bit mode',                                            group:'LVDS' },
  // L0 Window (GReg2)
  { key:'nskipm_i',  max:1,    def:0,  label:'nskipm_i',  desc:'Skip mode enable',                                         group:'L0 Window' },
  { key:'sL0cktest', max:1,    def:0,  label:'sL0cktest', desc:'L0 clock test',                                            group:'L0 Window' },
  { key:'sL0dckinv', max:1,    def:0,  label:'sL0dckinv', desc:'L0 data clock invert',                                     group:'L0 Window' },
  { key:'sL0ckinv',  max:1,    def:0,  label:'sL0ckinv',  desc:'L0 clock invert',                                          group:'L0 Window' },
  { key:'sL0ena',    max:1,    def:0,  label:'sL0ena',    desc:'L0 window enable',                                         group:'L0 Window' },
  { key:'truncate_i',max:63,   def:0,  label:'truncate_i',desc:'L0 truncate (0–63)',                                       group:'L0 Window' },
  { key:'nskip_i',   max:127,  def:0,  label:'nskip_i',   desc:'L0 skip count (0–127)',                                    group:'L0 Window' },
  { key:'window_i',  max:7,    def:0,  label:'window_i',  desc:'L0 window size (0–7)',                                     group:'L0 Window' },
  { key:'rollover_i',max:4095, def:0,  label:'rollover_i',desc:'BCID rollover (0–4095)',                                   group:'L0 Window' },
  { key:'L0offset_i',max:4095, def:0,  label:'L0offset_i',desc:'L0 BC offset (0–4095)',                                    group:'L0 Window' },
  { key:'offset_i',  max:4095, def:0,  label:'offset_i',  desc:'BCID channel-tag offset (0–4095)',                         group:'L0 Window' },
];

// Channel register metadata — ALL fields are number spinboxes (matching vmmsc spinbox UI)
const CHANNEL_REGS = [
  { key:'sc',    max:1,  label:'sc',   title:'Large sensor capacitance mode (1 = on, for sensors >~200 pF)' },
  { key:'sl',    max:1,  label:'sl',   title:'Leakage current disable (0 = leakage enabled, 1 = disabled)' },
  { key:'st',    max:1,  label:'st',   title:'300 fF test capacitor (1 = enabled)' },
  { key:'sth',   max:1,  label:'sth',  title:'Multiply test capacitor ×10 (1 = enabled)' },
  { key:'sm',    max:1,  label:'sm',   title:'Mask enable (1 = channel is masked / disabled from readout)' },
  { key:'smx',   max:1,  label:'smx',  title:'Channel monitor mode (0 = analog output, 1 = trimmed threshold)' },
  { key:'sd',    max:31, label:'sd',   title:'Threshold trim DAC (0–31)' },
  { key:'sz10b', max:31, label:'sz10', title:'10-bit ADC offset trim (0–31)' },
  { key:'sz08b', max:15, label:'sz08', title:'8-bit ADC offset trim (0–15)' },
  { key:'sz06b', max:7,  label:'sz06', title:'6-bit ADC offset trim (0–7)' },
];

const FEC_FIELDS = [
  { key:'ip_fec',             label:'ip_fec',            type:'text',   max:0,     title:'FEC IP address' },
  { key:'ip_daq',             label:'ip_daq',            type:'text',   max:0,     title:'DAQ server IP' },
  { key:'fen',                label:'fen',               type:'number', max:3,     title:'FEN index (0–3)' },
  { key:'ring',               label:'ring',              type:'number', max:11,    title:'Ring index (0–11)' },
  { key:'debug_data_format',  label:'debug_data_format', type:'number', max:1,     title:'Debug data format (0/1)' },
  { key:'latency_reset',      label:'latency_reset',     type:'number', max:65535, title:'Latency reset' },
  { key:'latency_data_max',   label:'latency_data_max',  type:'number', max:65535, title:'Latency data max' },
  { key:'latency_data_error', label:'latency_data_error',type:'number', max:65535, title:'Latency data error' },
  { key:'tp_offset_first',    label:'tp_offset_first',   type:'number', max:65535, title:'TP offset first (ns)' },
  { key:'tp_offset',          label:'tp_offset',         type:'number', max:65535, title:'TP offset (ns)' },
  { key:'tp_latency',         label:'tp_latency',        type:'number', max:65535, title:'TP latency' },
  { key:'tp_number',          label:'tp_number',         type:'number', max:65535, title:'TP pulses per ACQ cycle' },
];

const HYBRID_FIELDS = [
  { key:'TP_disable', label:'TP_disable', max:1,   title:'Disable test pulse to this hybrid (1=disable)' },
  { key:'TP_pol',     label:'TP_pol',     max:1,   title:'Test pulse polarity' },
  { key:'TP_skew',    label:'TP_skew',    max:255, title:'Test pulse skew' },
  { key:'TP_width',   label:'TP_width',   max:255, title:'Test pulse width' },
];

const VMM_GLOBAL_GROUP_ORDER = [
  'Signal','Threshold','Test Pulse','ADC','Monitor','Readout','Trigger','Control','LVDS','L0 Window'
];

// ── Default constructors ──────────────────────────────────────────────────────

function defaultGlobals() {
  const g = {};
  VMM_GLOBAL_REGS.forEach(r => { g[r.key] = r.def; });
  return g;
}

function defaultChannel() {
  return { sc:0, sd:0, sl:0, sm:0, smx:0, st:0, sth:0, sz06b:0, sz08b:0, sz10b:0 };
}

function defaultVmm(idx) {
  const v = { vmm: idx, description: '', ...defaultGlobals() };
  for (let i = 0; i < 64; i++) v[`channel${String(i).padStart(2,'0')}`] = defaultChannel();
  return v;
}

function defaultHybrid(idx) {
  return {
    hybrid: idx, description: '',
    TP_disable: 0, TP_pol: 0, TP_skew: 0, TP_width: 0,
    vmm0: defaultVmm(0), vmm1: defaultVmm(1),
  };
}

function defaultFec(idx) {
  return {
    fec: idx, fen: 0, ring: 0, description: '',
    ip_fec: `10.0.0.${2 + idx}`, ip_daq: '10.0.0.3',
    debug_data_format: 0,
    latency_reset: 47, latency_data_max: 4087, latency_data_error: 0,
    tp_offset: 1000, tp_offset_first: 0, tp_latency: 65, tp_number: 1,
    hybrids: [defaultHybrid(0)],
  };
}

// ── File list ─────────────────────────────────────────────────────────────────

async function loadFileList() {
  const sel = document.getElementById('cfg-file-select');
  try {
    const files = await apiGet('/api/config/list');
    sel.innerHTML = '<option value="">— select config —</option>' +
      files.map(f => `<option value="${f}">${f}</option>`).join('');
    if (App.configFile) sel.value = App.configFile;
  } catch(e) { toast('Failed to list configs: ' + e.message, 'err'); }
}

function _unlockControls() {
  ['cfg-save-btn','cfg-saveas-btn','fec-ping-btn','fec-config-btn','fec-reset-btn','i2c-read-btn']
    .forEach(id => { const el = document.getElementById(id); if (el) el.disabled = false; });
  App.hybStates = {};
  if (typeof renderFecRack    === 'function') renderFecRack();
  if (typeof renderHybridArea === 'function') renderHybridArea();
}

document.getElementById('cfg-load-btn').addEventListener('click', async () => {
  const file = document.getElementById('cfg-file-select').value;
  if (!file) return toast('Select a config file first', 'err');
  try {
    App.config = await apiGet('/api/config/' + encodeURIComponent(file));
    App.configFile = file;
    _migrateGlobals();
    renderTree();
    _unlockControls();
    toast('Loaded ' + file);
  } catch(e) { toast('Load failed: ' + e.message, 'err'); }
});

document.getElementById('cfg-new-btn').addEventListener('click', () => {
  App.config = { fecs: [defaultFec(0)] };
  App.configFile = 'new_config.json';
  document.getElementById('cfg-file-select').value = '';
  renderTree();
  _unlockControls();
  toast('New default config — save before use');
});

document.getElementById('cfg-save-btn').addEventListener('click',   () => saveConfig(App.configFile));
document.getElementById('cfg-saveas-btn').addEventListener('click', () => {
  const name = prompt('Save as filename (no path):', App.configFile);
  if (name) saveConfig(name.endsWith('.json') ? name : name + '.json');
});
document.getElementById('cfg-reload-list').addEventListener('click', loadFileList);

async function saveConfig(filename) {
  if (!App.config) return;
  try {
    await apiPost('/api/config/save', { filename, data: App.config, backup: true });
    App.configFile = filename;
    await loadFileList();
    document.getElementById('cfg-file-select').value = filename;
    toast('Saved ' + filename);
  } catch(e) { toast('Save failed: ' + e.message, 'err'); }
}

// Backfill global register defaults for configs saved without them
function _migrateGlobals() {
  if (!App.config) return;
  const defs = defaultGlobals();
  for (const fec of App.config.fecs || []) {
    for (const hyb of fec.hybrids || []) {
      for (const vk of ['vmm0', 'vmm1']) {
        const vmm = hyb[vk];
        if (!vmm) continue;
        for (const [k, v] of Object.entries(defs)) {
          if (vmm[k] === undefined) vmm[k] = v;
        }
      }
    }
  }
}

// ── Tab state (persists across re-renders) ────────────────────────────────────

let _activeFecTab = 0;
const _activeHybTab = {};    // fi → hybridId
const _collapsedGrp = new Set(['LVDS', 'L0 Window', 'Control']);  // start collapsed
const _chExpanded   = {};    // "fi:hi:vk" → bool

// ── Main render ───────────────────────────────────────────────────────────────

function renderTree() { renderConfigPanel(); }

function renderConfigPanel() {
  const root = document.getElementById('cfg-tree');
  root.innerHTML = '';
  if (!App.config || !App.config.fecs || !App.config.fecs.length) {
    root.innerHTML = '<p style="color:var(--text-dim);font-size:.82rem">Select and load a config file, or click New Default.</p>';
    return;
  }
  _activeFecTab = Math.min(_activeFecTab, App.config.fecs.length - 1);
  if (_activeFecTab < 0) _activeFecTab = 0;
  root.appendChild(makeFecTabs());
}

// ── FEC tabs ──────────────────────────────────────────────────────────────────

function makeFecTabs() {
  const wrap = document.createElement('div');

  const bar = document.createElement('div');
  bar.className = 'tab-bar';

  App.config.fecs.forEach((fec, fi) => {
    const tab = document.createElement('div');
    tab.className = 'tab' + (fi === _activeFecTab ? ' active' : '');

    const lbl = document.createElement('span');
    lbl.textContent = `FEC ${fec.fec}`;
    tab.appendChild(lbl);

    const rm = _rmIcon('Remove FEC ' + fec.fec);
    rm.addEventListener('click', e => {
      e.stopPropagation();
      if (App.config.fecs.length === 1) return toast('Cannot remove the last FEC', 'err');
      if (!confirm(`Remove FEC ${fec.fec}?`)) return;
      App.config.fecs.splice(fi, 1);
      _activeFecTab = Math.min(_activeFecTab, App.config.fecs.length - 1);
      renderConfigPanel();
    });
    tab.appendChild(rm);

    tab.addEventListener('click', e => {
      if (e.target.closest('.tab-rm')) return;
      _activeFecTab = fi;
      renderConfigPanel();
    });
    bar.appendChild(tab);
  });

  const addTab = document.createElement('div');
  addTab.className = 'tab add-tab';
  addTab.textContent = '+ FEC';
  addTab.addEventListener('click', () => {
    const next = App.config.fecs.reduce((mx, f) => Math.max(mx, f.fec + 1), 0);
    App.config.fecs.push(defaultFec(next));
    _activeFecTab = App.config.fecs.length - 1;
    renderConfigPanel();
  });
  bar.appendChild(addTab);
  wrap.appendChild(bar);

  const fec = App.config.fecs[_activeFecTab];
  const content = document.createElement('div');
  content.className = 'cfg-fec-content';
  content.appendChild(makeFecSettings(fec, _activeFecTab));
  content.appendChild(makeHybridTabs(fec, _activeFecTab));
  wrap.appendChild(content);
  return wrap;
}

// ── FEC settings ──────────────────────────────────────────────────────────────

function makeFecSettings(fec, fi) {
  const { wrap, body } = _collapsible('FEC Settings', false);
  const grid = document.createElement('div');
  grid.className = 'reg-grid';

  FEC_FIELDS.forEach(f => {
    if (!(f.key in fec)) return;
    const { row, inp } = _regRow(f.label, f.title);
    inp.type = f.type === 'text' ? 'text' : 'number';
    if (f.type === 'number') { inp.min = 0; inp.max = f.max || 65535; inp.step = 1; }
    inp.value = fec[f.key];
    inp.addEventListener('change', () => {
      App.config.fecs[fi][f.key] = f.type === 'text'
        ? inp.value
        : Math.max(0, Math.min(f.max || 65535, parseInt(inp.value, 10) || 0));
    });
    grid.appendChild(row);
  });

  body.appendChild(grid);
  return wrap;
}

// ── Hybrid tabs ───────────────────────────────────────────────────────────────

function makeHybridTabs(fec, fi) {
  const wrap = document.createElement('div');
  wrap.style.marginTop = '.75rem';

  const hybIds = fec.hybrids.map(h => h.hybrid);
  if (!hybIds.includes(_activeHybTab[fi])) _activeHybTab[fi] = hybIds[0] ?? 0;
  const activeHybId = _activeHybTab[fi];

  // Section label
  const secLbl = document.createElement('div');
  secLbl.style.cssText = 'font-size:.65rem;letter-spacing:.1em;text-transform:uppercase;color:var(--text-dim);padding:.25rem 0 .35rem;';
  secLbl.textContent = 'Hybrids';
  wrap.appendChild(secLbl);

  const bar = document.createElement('div');
  bar.className = 'tab-bar';

  fec.hybrids.forEach((hyb, hi) => {
    const tab = document.createElement('div');
    tab.className = 'tab' + (hyb.hybrid === activeHybId ? ' active' : '');

    const lbl = document.createElement('span');
    lbl.textContent = `Hybrid ${hyb.hybrid}`;
    tab.appendChild(lbl);

    const rm = _rmIcon('Remove Hybrid ' + hyb.hybrid);
    rm.addEventListener('click', e => {
      e.stopPropagation();
      if (!confirm(`Remove Hybrid ${hyb.hybrid} from FEC ${fec.fec}?`)) return;
      fec.hybrids.splice(hi, 1);
      if (_activeHybTab[fi] === hyb.hybrid)
        _activeHybTab[fi] = fec.hybrids[0]?.hybrid ?? 0;
      renderConfigPanel();
    });
    tab.appendChild(rm);

    tab.addEventListener('click', e => {
      if (e.target.closest('.tab-rm')) return;
      _activeHybTab[fi] = hyb.hybrid;
      renderConfigPanel();
    });
    bar.appendChild(tab);
  });

  const addTab = document.createElement('div');
  addTab.className = 'tab add-tab';
  addTab.textContent = '+ Hybrid';
  addTab.addEventListener('click', () => {
    const existing = fec.hybrids.map(h => h.hybrid);
    let next = 0;
    while (existing.includes(next)) next++;
    if (next > 7) return toast('Max 8 hybrids per FEC', 'err');
    fec.hybrids.push(defaultHybrid(next));
    _activeHybTab[fi] = next;
    renderConfigPanel();
  });
  bar.appendChild(addTab);
  wrap.appendChild(bar);

  const hyb = fec.hybrids.find(h => h.hybrid === activeHybId);
  if (hyb) {
    const hi = fec.hybrids.indexOf(hyb);
    wrap.appendChild(makeHybridContent(hyb, fi, hi));
  }

  return wrap;
}

// ── Hybrid content ────────────────────────────────────────────────────────────

function makeHybridContent(hyb, fi, hi) {
  const div = document.createElement('div');

  // Hybrid settings (4 fields, always visible as a compact row)
  const hybRow = document.createElement('div');
  hybRow.style.cssText = 'display:flex;gap:.5rem;flex-wrap:wrap;align-items:center;margin:.5rem 0 .75rem;';

  HYBRID_FIELDS.forEach(f => {
    const cell = document.createElement('div');
    cell.style.cssText = 'display:flex;align-items:center;gap:.3rem;';

    const lbl = document.createElement('label');
    lbl.textContent = f.label;
    lbl.title = f.title;
    lbl.style.cssText = 'font-size:.72rem;color:var(--text-dim);font-family:var(--mono);white-space:nowrap;';

    const curVal = hyb[f.key] !== undefined ? hyb[f.key] : 0;
    let widget;
    if (f.max === 1) {
      widget = _boolToggle(curVal, v => { App.config.fecs[fi].hybrids[hi][f.key] = v; });
    } else {
      widget = document.createElement('input');
      widget.type = 'number'; widget.min = 0; widget.max = f.max; widget.step = 1;
      widget.value = curVal;
      widget.style.cssText = 'width:56px;text-align:right;font-family:var(--mono);font-size:.78rem;';
      widget.title = f.title;
      widget.addEventListener('change', () => {
        let v = Math.max(0, Math.min(f.max, parseInt(widget.value,10)||0));
        widget.value = v;
        App.config.fecs[fi].hybrids[hi][f.key] = v;
      });
    }

    cell.appendChild(lbl);
    cell.appendChild(widget);
    hybRow.appendChild(cell);
  });
  div.appendChild(hybRow);

  // VMM 0 | VMM 1 side by side
  const panels = document.createElement('div');
  panels.className = 'vmm-panels';

  ['vmm0','vmm1'].forEach((vk, vi) => {
    if (!hyb[vk]) hyb[vk] = defaultVmm(vi);
    const panel = document.createElement('div');
    panel.className = 'vmm-panel';

    const title = document.createElement('div');
    title.className = 'vmm-panel-title';
    title.textContent = `VMM ${vi}`;
    panel.appendChild(title);

    panel.appendChild(makeVmmGlobalRegs(hyb[vk], fi, hi, vk));
    panel.appendChild(makeChannelSection(hyb[vk], fi, hi, vk));
    panels.appendChild(panel);
  });

  div.appendChild(panels);
  return div;
}

// ── VMM global registers (grouped, collapsible) ────────────────────────────────

function makeVmmGlobalRegs(vmm, fi, hi, vkey) {
  const div = document.createElement('div');

  // Build group map
  const grouped = {};
  VMM_GLOBAL_REGS.forEach(r => {
    if (!grouped[r.group]) grouped[r.group] = [];
    grouped[r.group].push(r);
  });

  VMM_GLOBAL_GROUP_ORDER.forEach(gname => {
    const regs = grouped[gname];
    if (!regs) return;

    const isCollapsed = _collapsedGrp.has(gname);
    const grpDiv = document.createElement('div');
    grpDiv.className = 'reg-group';

    const hdr = document.createElement('div');
    hdr.className = 'reg-group-hdr';

    const arrow = document.createElement('span');
    arrow.className = 'rg-arrow' + (isCollapsed ? '' : ' open');
    arrow.textContent = '▶';

    const lbl = document.createElement('span');
    lbl.textContent = ' ' + gname;

    hdr.appendChild(arrow);
    hdr.appendChild(lbl);

    const body = document.createElement('div');
    body.className = 'reg-group-body' + (isCollapsed ? ' collapsed' : '');

    hdr.addEventListener('click', () => {
      const c = body.classList.toggle('collapsed');
      arrow.classList.toggle('open', !c);
      if (c) _collapsedGrp.add(gname); else _collapsedGrp.delete(gname);
    });

    const grid = document.createElement('div');
    grid.className = 'reg-grid';
    grid.style.marginTop = '.2rem';

    regs.forEach(r => {
      const curVal = vmm[r.key] !== undefined ? vmm[r.key] : r.def;
      if (r.max === 1) {
        const row = document.createElement('div');
        row.className = 'reg-row';
        const lbl = document.createElement('label');
        lbl.textContent = r.label; lbl.title = r.desc;
        lbl.style.fontSize = '.75rem';
        row.appendChild(lbl);
        row.appendChild(_boolToggle(curVal, v => { vmm[r.key] = v; }));
        grid.appendChild(row);
      } else {
        const { row, inp } = _regRow(r.label, r.desc);
        inp.type = 'number'; inp.min = 0; inp.max = r.max; inp.step = 1;
        inp.value = curVal;
        inp.addEventListener('change', () => {
          let v = Math.max(0, Math.min(r.max, parseInt(inp.value,10)||0));
          inp.value = v;
          vmm[r.key] = v;
        });
        grid.appendChild(row);
      }
    });

    body.appendChild(grid);
    grpDiv.appendChild(hdr);
    grpDiv.appendChild(body);
    div.appendChild(grpDiv);
  });

  return div;
}

// ── Channel table section (collapsible via <details>) ─────────────────────────

function makeChannelSection(vmm, fi, hi, vkey) {
  const ck = `${fi}:${hi}:${vkey}`;

  const details = document.createElement('details');
  details.style.marginTop = '.4rem';
  if (_chExpanded[ck]) details.open = true;
  details.addEventListener('toggle', () => { _chExpanded[ck] = details.open; });

  const summary = document.createElement('summary');
  summary.className = 'ch-summary';
  summary.textContent = 'Channels (0–63)';
  details.appendChild(summary);

  const tblWrap = document.createElement('div');
  tblWrap.className = 'ch-table-wrap';
  tblWrap.style.marginTop = '.3rem';

  const tbl = document.createElement('table');
  tbl.className = 'ch-table';

  // Header row
  const thead = document.createElement('thead');
  const hr = document.createElement('tr');
  const thCh = document.createElement('th');
  thCh.textContent = 'ch';
  hr.appendChild(thCh);

  CHANNEL_REGS.forEach(f => {
    const th = document.createElement('th');
    th.style.cursor = 'pointer';
    if (f.max > 1) {
      th.innerHTML = `${f.label}<br><span style="font-size:.55rem;color:var(--text-dim)">(0–${f.max})</span>`;
      th.title = f.title + '\nClick: set all channels';
      th.addEventListener('click', () => {
        const v = parseInt(prompt(`Set ALL channels — ${f.title} (0–${f.max}):`, '0'), 10);
        if (isNaN(v) || v < 0 || v > f.max) return;
        _setAllChannel(vmm, f.key, v, tbl);
      });
    } else {
      th.textContent = f.label;
      th.title = f.title + '\nClick: set all → 1 | Shift+click: set all → 0';
      th.addEventListener('click', e => {
        _setAllChannel(vmm, f.key, e.shiftKey ? 0 : 1, tbl);
      });
    }
    hr.appendChild(th);
  });

  thead.appendChild(hr);
  tbl.appendChild(thead);

  const tbody = document.createElement('tbody');
  for (let i = 0; i < 64; i++) {
    const chKey = `channel${String(i).padStart(2,'0')}`;
    if (!vmm[chKey]) vmm[chKey] = defaultChannel();
    const ch = vmm[chKey];
    const tr = document.createElement('tr');

    const numTd = document.createElement('td');
    numTd.className = 'ch-row-num';
    numTd.textContent = i;
    tr.appendChild(numTd);

    CHANNEL_REGS.forEach(f => {
      const td = document.createElement('td');
      const curVal = ch[f.key] !== undefined ? ch[f.key] : 0;
      if (f.max === 1) {
        const btn = _boolToggle(curVal, v => { ch[f.key] = v; });
        btn.dataset.field = f.key;
        btn.classList.add('ch-bool');
        td.appendChild(btn);
      } else {
        const inp = document.createElement('input');
        inp.type = 'number'; inp.min = 0; inp.max = f.max; inp.step = 1;
        inp.value = curVal;
        inp.className = 'ch-int';
        inp.title = f.title;
        inp.dataset.field = f.key;
        inp.addEventListener('change', () => {
          let v = Math.max(0, Math.min(f.max, parseInt(inp.value,10)||0));
          inp.value = v;
          ch[f.key] = v;
        });
        td.appendChild(inp);
      }
      tr.appendChild(td);
    });

    tbody.appendChild(tr);
  }

  tbl.appendChild(tbody);
  tblWrap.appendChild(tbl);
  details.appendChild(tblWrap);
  return details;
}

// ── Batch-set one channel field ────────────────────────────────────────────────

function _setAllChannel(vmm, field, val, tbl) {
  for (let i = 0; i < 64; i++) {
    const chKey = `channel${String(i).padStart(2,'0')}`;
    if (!vmm[chKey]) vmm[chKey] = defaultChannel();
    vmm[chKey][field] = val;
  }
  tbl.querySelectorAll(`[data-field="${field}"]`).forEach(el => {
    if (el.classList.contains('bool-toggle')) {
      _boolToggleSet(el, val);
    } else {
      el.value = val;
    }
  });
}

// ── DOM helpers ───────────────────────────────────────────────────────────────

function _boolToggleSet(btn, val) {
  btn.textContent = val ? '1' : '0';
  btn.classList.toggle('bool-on', !!val);
}

function _boolToggle(initVal, onChange) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'bool-toggle';
  let val = initVal ? 1 : 0;
  _boolToggleSet(btn, val);
  btn.addEventListener('click', () => {
    val ^= 1;
    _boolToggleSet(btn, val);
    onChange(val);
  });
  return btn;
}

function _regRow(labelText, titleText) {
  const row = document.createElement('div');
  row.className = 'reg-row';

  const lbl = document.createElement('label');
  lbl.textContent = labelText;
  if (titleText) lbl.title = titleText;
  lbl.style.fontSize = '.75rem';

  const inp = document.createElement('input');
  inp.style.cssText = 'width:68px;text-align:right;font-family:var(--mono);font-size:.75rem;';
  if (titleText) inp.title = titleText;

  row.appendChild(lbl);
  row.appendChild(inp);
  return { row, inp };
}

function _collapsible(title, collapsed = false) {
  const wrap = document.createElement('div');
  wrap.className = 'reg-group';

  const hdr = document.createElement('div');
  hdr.className = 'reg-group-hdr';

  const arrow = document.createElement('span');
  arrow.className = 'rg-arrow' + (collapsed ? '' : ' open');
  arrow.textContent = '▶';

  hdr.appendChild(arrow);
  hdr.appendChild(document.createTextNode(' ' + title));

  const body = document.createElement('div');
  body.className = 'reg-group-body' + (collapsed ? ' collapsed' : '');

  hdr.addEventListener('click', () => {
    const c = body.classList.toggle('collapsed');
    arrow.classList.toggle('open', !c);
  });

  wrap.appendChild(hdr);
  wrap.appendChild(body);
  return { wrap, body, arrow };
}

function _rmIcon(titleText) {
  const span = document.createElement('span');
  span.className = 'tab-rm';
  span.textContent = ' ×';
  span.title = titleText;
  return span;
}

function parseValue(v) {
  const n = Number(v);
  return isNaN(n) ? v : n;
}

function collectFromDOM() {}

loadFileList();
