// List of VMMs, tabs of the detectors, operations on the selection, channel table, problems

function renderPalette() {
  const names = [...new Set([...Object.keys(State.hits), ...State.geometry.vmms.map(vmmName)])];
  const order = name => { const [fec, vmm] = name.split('.').map(Number); return fec * 100 + vmm; };
  names.sort((a, b) => order(a) - order(b));
  $('palette-hint').textContent = !names.length ? 'Open a capture to see which VMMs have data.'
    : 'Drag a VMM onto the detector.';
  $('palette').replaceChildren(...names.map(name => {
    const e = findVmm(name), hits = State.hits[name];
    const used = e && e.id0.some(v => v >= 0);
    let state, attention = false;
    if (!used) [state, attention] = ['not mapped', true];
    else if (State.capture && !hits) [state, attention] = [`det ${e.detector[0]}, no hits`, true];
    else state = `det ${e.detector[0]}` + (e.id1 ? '' : `, plane ${[...new Set(e.plane)].join('+')}`);
    const item = element('div', { className: 'vmm-item', title: `FEC ${name.split('.')[0]}, VMM ${name.split('.')[1]}`
      + (hits ? `: ${hits.reduce((a, b) => a + b)} hits` : '') },
      element('b', { textContent: name }),
      element('span', { className: 'state' + (attention ? ' attention' : ''), textContent: state }));
    item.classList.toggle('selected', State.selection.includes(name));
    item.style.borderLeftColor = used ? blockColor(name) : '#bbb';
    if (hits) {                                 // hits per channel
      const c = element('canvas', { width: 256, height: 22 }), g = c.getContext('2d'), most = Math.max(...hits);
      g.fillStyle = '#35618f';
      hits.forEach((h, ch) => g.fillRect(ch * 4, 22 - h / most * 22, 3.5, h / most * 22));
      item.append(c);
    }
    item.addEventListener('pointerdown', event => startDrag(event, name));
    return item;
  }));
}

function renderTabs() {
  const tabs = State.geometry.detectors.map(d => {
    const tab = element('div', { className: 'tab', textContent: `Detector ${d.id}` });
    tab.classList.toggle('active', d.id === State.detector);
    tab.onclick = () => { State.detector = d.id; State.selection = []; changed('detector'); };
    return tab;
  });
  const add = element('div', { className: 'tab', textContent: '+ New detector…' });
  add.onclick = () => detectorDialog(null);
  $('detector-tabs').replaceChildren(...tabs, add);
  const d = findDetector(State.detector);
  $('detector-area').hidden = !d;
  $('welcome').hidden = !!d;
  if (!d) return;
  const views = d.kind === 'pads' ? [] : [...(d.size.length > 1 ? [['xy', 'x–y (preview)']] : []),
    ...d.size.map((_, p) => [p, ['x strips', 'y strips', 'Third plane'][p]])];
  if (views.length && !views.some(([v]) => v === Drawing.view)) Drawing.view = views[0][0];
  $('views').replaceChildren(...views.map(([view, text]) => {
    const button = element('button', { textContent: text, className: view === Drawing.view ? 'on' : '' });
    button.onclick = () => { Drawing.view = view; renderTabs(); draw(); };
    return button;
  }));
}

function renderSelection() {
  const mapped = State.selection.map(findVmm).filter(Boolean);
  $('selection-title').textContent = State.selection.length ? `VMM ${State.selection.join(', ')}` : 'Selection';
  $('selection-hint').textContent = !State.selection.length
    ? 'Click a VMM in the drawing or in the list. Shift-click selects several.'
    : !mapped.length ? 'Not mapped. Drag it from the list onto a detector.' : '';
  $('operations').hidden = !mapped.length;
  const pads = mapped.length > 0 && mapped.every(e => e.id1);
  document.querySelectorAll('#operations .pads').forEach(node => node.hidden = !pads);
  if (mapped.length !== 1) { $('channel-details').hidden = true; return; }
  $('channel-details').hidden = false;
  const [e] = mapped, hits = State.hits[vmmName(e)];
  $('channel-head').innerHTML = `<tr><th>Channel</th>${pads ? '<th>x</th><th>y</th>' : '<th>Strip</th>'}<th>Hits</th></tr>`;
  $('channel-rows').replaceChildren(...e.id0.map((_, ch) => {
    const inputs = [e.id0, ...(pads ? [e.id1] : [])].map(list =>
      element('input', { className: 'ch-int', inputMode: 'numeric', value: list[ch] < 0 ? '' : list[ch] }));
    const apply = () => {
      const values = inputs.map(i => i.value.trim());
      if (values.some(v => v && !/^\d+$/.test(v))) { toast('Give whole numbers from 0, or nothing'); return changed('selection'); }
      // a pad needs both numbers; with one of them still empty, wait for the other
      if (pads && values.filter(Boolean).length === 1 && e.id0[ch] < 0) return;
      const numbers = values.every(Boolean) ? values.map(Number) : values.map(() => -1);
      tryEdit({ op: 'set_channels', vmm: vmmName(e), channels: { [ch]: pads ? numbers : numbers[0] } });
    };
    inputs.forEach(i => i.addEventListener('change', apply));
    const row = element('tr', {}, element('td', { textContent: ch }),
      ...inputs.map(i => element('td', {}, i)), element('td', { textContent: hits ? hits[ch] : '–' }));
    row.dataset.ch = ch;
    row.onpointerenter = () => setHover({ vmm: vmmName(e), ch });
    row.onpointerleave = () => setHover(null);
    return row;
  }));
}

function renderChecks() {
  $('checks').replaceChildren(...(State.checks.length ? State.checks.map(c => {
    const item = element('li', { className: c.level, textContent: c.text });
    if (c.vmm) { item.dataset.vmm = c.vmm; item.onclick = () => select(c.vmm); }
    return item;
  }) : [element('li', { className: 'info', textContent: State.geometry.vmms.length ? 'None found' : 'No geometry yet' })]));
}

function renderTop() {
  const c = State.capture;
  $('capture-name').textContent = !c ? 'No capture open'
    : `${c.name}: ${c.hits.toLocaleString('en')} hits${c.sample ? ' (first part of the file)' : ''}`;
  $('capture-name').title = c ? [c.path, ...c.notes].join('\n') : '';
  const any = State.geometry.detectors.length > 0;
  $('geometry-name').textContent = any ? (State.path?.split('/').pop() ?? 'New geometry') + (isDirty() ? ' (not saved)' : '') : '';
  $('geometry-name').title = State.path ?? '';
  $('save-geometry').disabled = !any || !State.path || (!isDirty() && !State.path.endsWith('.vmmreco.json'));
  $('save-geometry-as').disabled = $('save-project-as').disabled = !any;
  $('undo').disabled = !State.undo.length;
  $('redo').disabled = !State.redo.length;
}

onChange.push(renderTop, renderPalette, renderTabs, renderSelection, renderChecks, draw);

// ── operations ───────────────────────────────────────────────────────────────

const mappedSelection = () => State.selection.filter(findVmm);

document.querySelectorAll('#operations [data-op]').forEach(button => button.addEventListener('click', () => {
  const vmms = mappedSelection(), op = button.dataset.op;
  if (op === 'flip0' || op === 'flip1') return tryEdit({ op: 'flip', vmms, axis: +op.slice(-1) });
  if (op === 'exchange') {
    let [a, b] = State.selection;
    if (State.selection.length === 1) {         // the other chip of the hybrid
      const [fec, vmm] = a.split('.').map(Number);
      b = `${fec}.${vmm ^ 1}`;
    } else if (State.selection.length !== 2) return toast('Select one VMM or two');
    return tryEdit({ op, a, b });
  }
  tryEdit({ op, vmms });
}));

$('shift').addEventListener('click', () => {
  const by = [$('shift0'), $('shift1')].map(i => Number(i.value || 0));
  if (!by.every(Number.isInteger)) return toast('Give whole numbers');
  const pads = mappedSelection().every(name => findVmm(name).id1);
  tryEdit({ op: 'shift', vmms: mappedSelection(), by: by[0], by1: pads ? by[1] : 0 });
});

$('exchange-planes').addEventListener('click', () => tryEdit({ op: 'exchange_planes', detector: State.detector }));
$('remove-detector').addEventListener('click', () => tryEdit({ op: 'remove_detector', detector: State.detector }));
$('edit-detector').addEventListener('click', () => detectorDialog(findDetector(State.detector)));

// ── new detector, or number and size of one ──────────────────────────────────

function detectorDialog(existing) {
  const dialog = $('detector-dialog'), kind = $('det-kind');
  $('detector-title').textContent = existing ? `Detector ${existing.id}` : 'New detector';
  $('detector-error').textContent = '';
  dialog.querySelectorAll('.new').forEach(node => node.hidden = !!existing);
  kind.disabled = !!existing;
  const used = State.geometry.detectors.map(d => d.id);
  $('det-number').value = existing ? existing.id : [...Array(16).keys()].find(i => !used.includes(i)) ?? '';
  const free = Object.keys(State.hits).filter(name => !findVmm(name));

  const fill = () => {
    const pads = kind.value === 'pads';
    $('det-size0-label').textContent = pads ? 'Pads in x' : 'Strips in x';
    $('det-size1-label').textContent = pads ? 'Pads in y' : 'Strips in y (0: none)';
    $('det-vmms0-label').textContent = pads ? 'VMMs (8 × 8 each)' : 'VMMs in x';
    $('det-vmms1-label').textContent = 'VMMs in y';
    $('det-vmms1-label').hidden = $('det-vmms1').hidden = pads || !!existing;
    if (existing) {
      $('det-size0').value = existing.size[0];
      $('det-size1').value = existing.size[1] ?? 0;
      return;
    }
    const half = Math.ceil(free.length / 2);
    $('det-vmms0').value = (pads ? free : free.slice(0, half)).join(', ');
    $('det-vmms1').value = free.slice(half).join(', ');
    $('det-size0').value = pads ? 8 * Math.max(1, Math.ceil(Math.sqrt(free.length))) : 64 * Math.max(half, 1);
    $('det-size1').value = pads ? 8 * Math.max(1, Math.ceil(free.length / Math.ceil(Math.sqrt(free.length || 1)))) : 64 * Math.max(free.length - half, free.length ? 0 : 1);
  };
  kind.value = existing?.kind ?? 'strips';
  kind.onchange = fill;
  fill();

  $('detector-cancel').onclick = () => dialog.close();
  $('detector-ok').onclick = async () => {
    const number = Number($('det-number').value), pads = kind.value === 'pads';
    const size = [Number($('det-size0').value), Number($('det-size1').value)];
    const error = text => { $('detector-error').textContent = text; };
    if (!$('det-number').value || !Number.isInteger(number) || number < 0 || number > 15) return error('The detector number goes from 0 to 15.');
    if (!size.every(n => Number.isInteger(n) && n >= 0) || (pads ? !size[0] || !size[1] : !size[0] && !size[1])) return error('Give the size in whole numbers.');
    if (!pads && !size[1]) size.length = 1;
    const operations = [];
    if (existing) {
      if (existing.size.length === 3) size.push(existing.size[2]);
      operations.push({ op: 'set_detector', detector: existing.id, number, size });
    } else {
      operations.push({ op: 'add_detector', kind: kind.value, size, detector: number });
      const lists = [$('det-vmms0').value, pads ? '' : $('det-vmms1').value].map(t => t.split(/[\s,]+/).filter(Boolean));
      const all = lists.flat();
      if (new Set(all).size !== all.length) return error('A VMM is given twice.');
      const columns = Math.max(1, Math.floor(size[0] / 8));
      lists.forEach((names, plane) => names.forEach((vmm, i) => operations.push(pads
        ? { op: 'place_pads', vmm, detector: number, x: 8 * (i % columns), y: 8 * Math.floor(i / columns) }
        : { op: 'place', vmm, detector: number, plane, start: 64 * i })));
    }
    try {
      await edit(...operations);
      if (existing && number !== existing.id) {             // its parameters go with it
        State.parameters.detectors[number] = State.parameters.detectors[existing.id] ?? {};
        delete State.parameters.detectors[existing.id];
      }
      State.detector = number;
      dialog.close();
      changed('detector');
    } catch (e) { error(e.message); }
  };
  dialog.showModal();
}
