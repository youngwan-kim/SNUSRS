// Configuration → History and compare: configurations sent to the FECs, and the register
// differences between any two configurations.

const _cfgh = id => document.getElementById(id);
const _when = t => t ? new Date(t * 1000).toLocaleString('sv-SE') : '—';

function _cfghOptions(list) {
  const group = (label, options) => {
    const g = document.createElement('optgroup');
    g.label = label;
    g.append(...options);
    return g;
  };
  const groups = [];
  if (App.state?.revision > 0) groups.push(group('Active', [new Option(`Active: ${App.state.config_name ?? 'unnamed'}`, 'active')]));
  if (list.history.length) groups.push(group('Sent to the FECs', list.history.map(e => new Option(`${_when(e.time)}  ${e.name}`, 'history:' + e.id))));
  if (list.runs.length) groups.push(group('Used by a run', list.runs.map(r =>
    new Option(`Run ${r.run} (${r.run_type}, ${_when(r.start)})  ${r.config_name ?? ''}`, 'run:' + r.run))));
  if (list.files.length) groups.push(group('Files', list.files.map(f => new Option(f, 'file:' + f))));
  return groups;
}

_cfgh('cfg-history-btn').addEventListener('click', async () => {
  let list;
  try { list = await apiGet('/api/config/history'); }
  catch (e) { toast('Cannot read the history: ' + e.message, 'err'); return; }
  for (const id of ['cfgh-a', 'cfgh-b']) _cfgh(id).replaceChildren(..._cfghOptions(list));
  const values = [..._cfgh('cfgh-a').options].map(o => o.value);
  if (values.length < 1) { toast('No configuration to compare yet'); return; }
  // by default: the one sent before the last, against the active one (shows changes not sent yet too)
  const sent = values.filter(v => v.startsWith('history:'));
  _cfgh('cfgh-a').value = sent[1] ?? sent[0] ?? values[0];
  _cfgh('cfgh-b').value = values.includes('active') ? 'active' : values[0];
  _cfgh('cfgh-dialog').showModal();
  _compare();
});

async function _compare() {
  const a = _cfgh('cfgh-a').value, b = _cfgh('cfgh-b').value;
  const body = _cfgh('cfgh-body'), summary = _cfgh('cfgh-summary');
  if (App.state) renderState(App.state);
  let r;
  try { r = await apiGet(`/api/config/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`); }
  catch (e) { summary.textContent = 'Cannot compare: ' + e.message; body.replaceChildren(); return; }
  if (a !== _cfgh('cfgh-a').value || b !== _cfgh('cfgh-b').value) return;     // changed meanwhile
  const n = r.changes.length;
  summary.textContent = a === b ? 'The same configuration is chosen twice.'
    : n ? `${n} difference${n > 1 ? 's' : ''} from ${r.a} to ${r.b}` : `${r.a} and ${r.b} are the same.`;
  const show = v => v === null || v === undefined ? '—' : String(v);
  body.replaceChildren(...r.changes.map(c => {
    const row = document.createElement('tr');
    row.append(...[c.where, c.register, c.channels ?? '', show(c.a), show(c.b)]
      .map(t => Object.assign(document.createElement('td'), { textContent: t })));
    return row;
  }));
}

_cfgh('cfgh-a').addEventListener('change', _compare);
_cfgh('cfgh-b').addEventListener('change', _compare);
_cfgh('cfgh-close').addEventListener('click', () => _cfgh('cfgh-dialog').close());

_cfgh('cfgh-restore-btn').addEventListener('click', async () => {
  const source = _cfgh('cfgh-a').value;
  const label = _cfgh('cfgh-a').selectedOptions[0]?.textContent;
  if (!confirm(`Make this configuration the active one?\n\n${label}\n\nThe present one is replaced; `
               + 'save it first if it has changes you want to keep. Then press Configure to send it.')) return;
  try {
    const r = await apiPost('/api/config/restore', { source });
    toast(`Configuration ${r.name} is active. Press Configure to send it.`);
    _cfgh('cfgh-dialog').close();
  } catch (e) { toast('Not restored: ' + e.message, 'err'); }
});
