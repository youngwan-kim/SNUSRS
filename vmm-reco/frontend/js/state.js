// The capture, the geometry and what is selected. The geometry has the format of vmmreco/geometry.py;
// every change is made by the server (geometry.edit), so that the command line does the same.
const State = {
  capture: null,                                // answer of /api/open
  hits: {},                                     // "fec.vmm" → [64 counts]
  geometry: { detectors: [], vmms: [] },
  checks: [],
  path: null,                                   // file of the geometry
  saved: null,                                  // geometry as it was saved, to know of changes
  undo: [], redo: [],
  parameters: { detectors: {} },                // only what differs from the defaults; see project.py
  detector: null,                               // number of the detector shown
  selection: [],                                // names of the selected VMMs
};

const vmmName = e => `${e.fec}.${e.vmm}`;
const findVmm = name => State.geometry.vmms.find(e => vmmName(e) === name);
const findDetector = number => State.geometry.detectors.find(d => d.id === number);
const isDirty = () => State.geometry !== State.saved && State.geometry.detectors.length > 0;

// Called after every change; the views add themselves here
const onChange = [];
function changed(what = 'geometry') {
  if (!findDetector(State.detector)) State.detector = State.geometry.detectors[0]?.id ?? null;
  const known = new Set([...State.geometry.vmms.map(vmmName), ...Object.keys(State.hits)]);
  State.selection = State.selection.filter(name => known.has(name));
  for (const view of onChange) view(what);
}

// One request after the other, so that fast clicks do not overtake each other
let _queue = Promise.resolve();
function edit(...operations) {
  const run = async () => {
    const before = State.geometry;
    const answer = await api('/api/geometry/edit',
      { geometry: before, operations, vmms: State.capture?.vmms ?? null });
    State.checks = answer.checks;
    if (operations.length) {
      State.undo.push(before);
      State.redo = [];
      State.geometry = answer.geometry;
    }
    changed();
  };
  const result = _queue.then(run);
  _queue = result.catch(() => {});
  return result;
}
const tryEdit = (...operations) => edit(...operations).catch(e => toast(e.message));
const refreshChecks = () => tryEdit();

function step(from, to) {
  _queue = _queue.then(() => {
    if (!from.length) return;
    to.push(State.geometry);
    State.geometry = from.pop();
    changed();
  });
  refreshChecks();
}
const undo = () => step(State.undo, State.redo);
const redo = () => step(State.redo, State.undo);

function select(name, add = false) {
  if (!add) State.selection = name ? [name] : [];
  else if (State.selection.includes(name)) State.selection = State.selection.filter(n => n !== name);
  else State.selection = [...State.selection, name];
  const entry = findVmm(name);
  if (entry && !entry.detector.includes(State.detector)) State.detector = entry.detector[0];
  changed('selection');
}
