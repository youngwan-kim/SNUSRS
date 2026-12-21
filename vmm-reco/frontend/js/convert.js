// Conversion page: captures, parameters of convertFile, and the conversions under way
const Convert = { specs: null, captures: [], shownJob: null, timer: null, command: null };

function showPage(page) {
  document.querySelectorAll('#pages a').forEach(a => a.classList.toggle('active', a.dataset.page === page));
  document.querySelectorAll('.page-geometry, .page-convert, .page-results').forEach(
    node => node.hidden = !node.classList.contains('page-' + page));
  if (page === 'convert') { renderParameters(); pollJobs(); }
  else if (page === 'results') showResults();
  else draw();
}
document.querySelectorAll('#pages a').forEach(a => a.addEventListener('click', () => showPage(a.dataset.page)));

// ── captures ─────────────────────────────────────────────────────────────────

function addCaptures(paths) {
  Convert.captures = [...new Set([...Convert.captures, ...paths])];
  renderCaptures();
}

function renderCaptures() {
  $('capture-list').replaceChildren(...(Convert.captures.length ? Convert.captures.map(path => {
    const remove = element('button', { textContent: '×', title: 'Take off the list' });
    remove.onclick = () => { Convert.captures = Convert.captures.filter(p => p !== path); renderCaptures(); };
    return element('li', {}, remove, element('span', { textContent: path }));
  }) : [element('li', { className: 'note', textContent: 'None yet' })]));
  $('add-folder').disabled = !State.capture;
  updateCommand();
}

$('add-capture').addEventListener('click', async () => {
  const path = await chooseFile({ title: 'Add capture', kind: 'capture' });
  if (path) addCaptures([path]);
});
$('add-folder').addEventListener('click', async () => {
  try {
    const here = await api('/api/files?folder=' + encodeURIComponent(State.capture.path));
    addCaptures(here.files.map(f => `${here.folder.replace(/\/$/, '')}/${f.name}`));
  } catch (e) { toast(e.message); }
});

// ── parameters ───────────────────────────────────────────────────────────────

const detectorValues = id => State.parameters.detectors[id] ??= {};

function parameterInput(spec, values) {
  const value = values[spec.name] ?? spec.default;
  let input;
  if (spec.kind === 'choice') {
    input = element('select', {}, ...spec.choices.map(([v, text]) => element('option', { value: v, textContent: text })));
    input.value = value;
  } else if (spec.kind === 'switch') input = element('input', { type: 'checkbox', checked: value });
  else input = element('input', { type: spec.kind === 'number' ? 'number' : 'text', value, spellcheck: false,
    ...(spec.kind === 'number' ? { min: spec.low, max: spec.high, step: 'any' } : {}) });
  input.addEventListener('change', () => {
    if (spec.kind === 'switch') values[spec.name] = input.checked;
    else if (spec.kind === 'choice') values[spec.name] = spec.choices.find(([v]) => String(v) === input.value)[0];
    else if (spec.kind === 'number') {
      if (input.value === '') input.value = spec.default;           // empty: back to the default
      values[spec.name] = Number(input.value);
    } else values[spec.name] = input.value;
    renderParameters();
  });
  const cell = element('span', {}, input);
  if (spec.kind === 'file') {
    const choose = element('button', { textContent: 'Choose…' });
    choose.onclick = async () => {
      const path = await chooseFile({ title: spec.label, kind: 'json' });
      if (path) { values[spec.name] = path; renderParameters(); }
    };
    cell.append(' ', choose);
  }
  if (spec.unit) cell.append(element('span', { className: 'unit', textContent: ' ' + spec.unit }));
  return cell;
}

const isChanged = (spec, values) => (values[spec.name] ?? spec.default) !== spec.default;

function parameterLabel(spec, changed) {
  return element('label', { textContent: spec.label, title: `${spec.help}\nDefault: ${spec.default === '' ? 'none' : spec.default}`.trim(),
    className: changed ? 'changed' : '' });
}

function renderParameters() {
  const { specs } = Convert, { detectors } = State.geometry;
  $('no-detector').hidden = detectors.length > 0;
  $('reset-parameters').hidden = !detectors.length;
  if (!specs) return;
  if (!detectors.length) { $('parameters').replaceChildren(); updateCommand(); return; }
  const focus = document.activeElement?.dataset?.key;
  const named = (cell, key) => { cell.firstChild.dataset.key = key; return element('td', {}, cell); };
  const common = element('table', {}, ...specs.common.map(spec => element('tr', {},
    element('td', {}, parameterLabel(spec, isChanged(spec, State.parameters))),
    named(parameterInput(spec, State.parameters), spec.name))));
  const each = element('table', {}, element('tr', {}, element('th'),
    ...detectors.map(d => element('th', { textContent: `Detector ${d.id}` }))));
  for (const spec of specs.detector) {
    const used = detectors.filter(d => !spec.only || spec.only === d.kind);
    if (!used.length) continue;
    each.append(element('tr', {},
      element('td', {}, parameterLabel(spec, used.some(d => isChanged(spec, detectorValues(d.id))))),
      ...detectors.map(d => used.includes(d) ? named(parameterInput(spec, detectorValues(d.id)), `${d.id}.${spec.name}`)
        : element('td', { textContent: '–' }))));
  }
  $('parameters').replaceChildren(common, each);
  if (focus) $('parameters').querySelector(`[data-key="${focus}"]`)?.focus();
  updateCommand();
}

$('reset-parameters').addEventListener('click', () => { State.parameters = { detectors: {} }; renderParameters(); });

// ── command and conversions ──────────────────────────────────────────────────

// Parameters of removed detectors stay in State in case of an undo, but are not sent
const request = () => ({ captures: Convert.captures, geometry: State.geometry, output: $('output').value.trim(),
  parameters: State.parameters });

let _commandNumber = 0;
async function updateCommand() {
  if ($('convert-page').hidden) return;
  const number = ++_commandNumber, show = (text, error) => {
    if (number !== _commandNumber) return;
    $('command').textContent = text;
    $('command').classList.toggle('error', error);
    Convert.command = error ? null : text;
    $('convert').disabled = error || !Convert.captures.length || !Convert.specs?.program;
    $('copy-arguments').disabled = error;
  };
  if (!State.geometry.vmms.length) return show('No geometry yet', true);
  try {
    const captures = Convert.captures.length ? Convert.captures : ['capture.pcapng'];
    show((await api('/api/convert/command', { ...request(), captures })).command, false);
  } catch (e) { show(e.message, true); }
}

$('convert').addEventListener('click', async () => {
  if (State.checks.some(c => c.level === 'error')
      && !await ask('The geometry has errors (see Problems on the Geometry page).', 'Convert anyway')) return;
  try {
    const jobs = await api('/api/convert', request());
    Convert.shownJob = jobs[0].id;
    pollJobs();
  } catch (e) { toast(e.message); }
});

$('copy-arguments').addEventListener('click', async () => {
  if (!State.path || isDirty() || State.path.endsWith('.vmmreco.json'))
    return toast('First save the geometry (Save geometry as…): vmm-web needs its file');
  // vmm-web fills in {file} and runs the program itself; paths must be complete there
  const quote = text => /^[\w./:,+-]+$/.test(text) ? text : `'${text.replaceAll("'", "'\\''")}'`;
  const words = Convert.command.split(' ');
  let text = words.slice(words.indexOf('-bc')).join(' ').replace(/[{}]/g, '$&$&');
  if (State.parameters.cal) text = text.replace('-cal calibration.json', () => '-cal ' + quote(State.parameters.cal));
  text = `-f {file} -geo ${quote(State.path)} ${text}`;
  try { await copyText(text); toast('Copied', 'ok'); } catch (e) { toast('Cannot copy: ' + e.message); }
});

const seconds = s => s === null ? '' : s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.floor(s % 60)} s`;

async function pollJobs() {
  clearTimeout(Convert.timer);
  let jobs;
  try {
    jobs = await api('/api/jobs');
    renderJobs(jobs);
    const shown = jobs.find(j => j.id === Convert.shownJob);
    $('job-log').hidden = !shown;
    if (shown) {
      const { log } = await api(`/api/jobs/${shown.id}/log`), box = $('job-log');
      if (box.textContent !== log) { box.textContent = log; box.scrollTop = box.scrollHeight; }
    }
  } catch (e) { return toast(e.message); }
  if (jobs.some(j => ['waiting', 'running'].includes(j.state)) && !$('convert-page').hidden)
    Convert.timer = setTimeout(pollJobs, 700);
}

function renderJobs(jobs) {
  $('jobs').replaceChildren(...jobs.map(job => {
    const active = ['waiting', 'running'].includes(job.state);
    const button = element('button', { textContent: active ? 'Cancel' : 'Log' });
    button.onclick = async () => {
      if (active) await api(`/api/jobs/${job.id}/cancel`, {}).catch(e => toast(e.message));
      else Convert.shownJob = Convert.shownJob === job.id ? null : job.id;
      pollJobs();
    };
    const buttons = element('td', {}, button);
    if (job.root) {
      const show = element('button', { textContent: 'Results' });
      show.onclick = () => { Results.paths = [job.root]; Results.stale = true; showPage('results'); };
      buttons.append(' ', show);
    }
    if (job.run && job.root) {
      const whole = element('button', { textContent: 'Whole run', title: 'The clusters of all converted subruns of the run together' });
      whole.onclick = () => { Results.paths = [job.run]; Results.stale = true; showPage('results'); };
      buttons.append(' ', whole);
    }
    const size = job.size === null ? '' : ` (${(job.size / 1e6).toFixed(1)} MB)`;
    const name = element('td', { textContent: job.name + (job.repaired ? ' *' : '') });
    if (job.repaired) name.title = 'Converted from a corrected copy: the file was written with packet size limit 0 (old built-in recorder of vmm-web)';
    return element('tr', {}, name, element('td', { textContent: job.state, className: job.state }),
      element('td', { textContent: seconds(job.seconds) }),
      element('td', { textContent: job.root ? job.root + size : job.message }), buttons);
  }));
}

onChange.push(what => {
  if (what === 'capture' && State.capture) addCaptures([State.capture.path]);
  if (!$('convert-page').hidden && what !== 'selection') renderParameters();
});

api('/api/parameters').then(specs => {
  Convert.specs = specs;
  $('program').textContent = specs.program ? `Program: ${specs.program}`
    : 'convertFile was not found. Build vmm-sdat in ~/vmm-sdat/build, or start vmmreco with SNUSRS_CONVERT set to the program.';
  $('program').classList.toggle('log-error', !specs.program);
  renderParameters();
}).catch(e => toast(e.message));
renderCaptures();
