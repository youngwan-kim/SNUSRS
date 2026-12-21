// Opening and saving, keys, start

async function openCapture(path) {
  $('capture-name').textContent = 'Reading…';
  try {
    State.capture = await api('/api/open', { path });
    State.hits = Object.fromEntries(State.capture.vmms.map(v => [`${v.fec}.${v.vmm}`, v.channels]));
    if (State.capture.sample) toast('Large file: the first 2 million hits are shown', 'ok');
  } catch (e) { toast(e.message); }
  changed('capture');
  refreshChecks();
}

const mayDiscard = async () => !isDirty() || ask('The geometry has changes that are not saved.', 'Discard them');

$('open-capture').addEventListener('click', async () => {
  const path = await chooseFile({ title: 'Open capture', kind: 'capture' });
  if (path) openCapture(path);
});

$('open-geometry').addEventListener('click', async () => {
  if (!await mayDiscard()) return;
  const path = await chooseFile({ title: 'Open geometry or project', kind: 'json' });
  if (!path) return;
  try {
    const { geometry, parameters, notes } = await api('/api/geometry/load', { path });
    Object.assign(State, { geometry, saved: geometry, path, undo: [], redo: [], selection: [], detector: null });
    if (parameters) State.parameters = parameters;          // a project; a geometry file leaves them as they are
    if (notes.length) toast(notes.join('\n'));
  } catch (e) { return toast(e.message); }
  changed();
  refreshChecks();
});

$('strip-map').addEventListener('click', async () => {
  if (!await mayDiscard()) return;
  let answer;
  try { answer = await api('/api/strip-map'); } catch (e) { return toast(e.message); }
  // not saved yet: it is a new geometry made from vmm-web's map
  Object.assign(State, { geometry: answer.geometry, saved: null, path: null, undo: [], redo: [], selection: [], detector: null });
  toast(`Strip map of vmm-web: -vmm ${answer.saved.vmm}${answer.saved.axis ? ' -axis ' + answer.saved.axis : ''}`
    + `${answer.saved.swap ? ', odd and even swapped' : ''}. Save it to use it with convertFile.`, 'ok');
  changed();
  refreshChecks();
});

const isProject = path => path.endsWith('.vmmreco.json');

async function save(path, overwrite) {
  const geometry = State.geometry;
  if (State.checks.some(c => c.level === 'error')
      && !await ask('The geometry still has errors (see Problems).', 'Save anyway')) return;
  try {
    await api(isProject(path) ? '/api/project/save' : '/api/geometry/save',
      { path, geometry, overwrite, ...(isProject(path) ? { parameters: State.parameters } : {}) });
  } catch (e) {
    if (!overwrite && e.message.endsWith('exists already')
        && await ask(`${path.split('/').pop()} exists already.`, 'Replace it')) return save(path, true);
    if (!e.message.endsWith('exists already')) toast(e.message);
    return;
  }
  State.saved = geometry;
  State.path = path;
  renderTop();
  toast(`Saved ${path}`, 'ok');
}

$('save-geometry').addEventListener('click', () => save(State.path, true));
$('save-geometry-as').addEventListener('click', async () => {
  const path = await chooseFile({ title: 'Save geometry', kind: 'json', save: true,
    name: (State.path?.split('/').pop() ?? 'geometry.json').replace(/\.vmmreco\.json$/, '.json') });
  if (path) save(path, false);
});

$('save-project-as').addEventListener('click', async () => {
  let path = await chooseFile({ title: 'Save project', kind: 'json', save: true,
    name: (State.path?.split('/').pop() ?? 'detector.json').replace(/(\.vmmreco)?\.json$/, '.vmmreco.json') });
  if (!path) return;
  if (!isProject(path)) path = path.replace(/\.json$/, '.vmmreco.json');
  save(path, false);
});

$('undo').addEventListener('click', undo);
$('redo').addEventListener('click', redo);
addEventListener('keydown', e => {
  if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'z' || e.target.matches('input') || document.querySelector('dialog[open]')) return;
  e.preventDefault();
  (e.shiftKey ? redo : undo)();
});
addEventListener('beforeunload', e => { if (isDirty()) e.preventDefault(); });

changed();
api('/api/start').then(({ capture }) => { if (capture) openCapture(capture); }).catch(e => toast(e.message));
