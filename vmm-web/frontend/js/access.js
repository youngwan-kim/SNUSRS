// Control of the DAQ: one client at a time may send commands, everybody can watch.

// Per window and kept over a reload
App.control = JSON.parse(sessionStorage.getItem('control') || 'null');     // {token, id}
App.local = false;          // this browser runs on the DAQ PC

const hasControl = () => !!App.control && App.state?.control.id === App.control.id;

function _setControl(control) {
  App.control = control;
  if (control) sessionStorage.setItem('control', JSON.stringify(control));
  else sessionStorage.removeItem('control');
  if (App.state) renderState(App.state);
}

async function takeControl(name = '', password = '') {
  const control = await apiPost('/api/control/take', { name, password });
  if (App.state) App.state.control = { id: control.id, holder: name || 'DAQ PC' };
  _setControl(control);
}

const _controlDialog = document.getElementById('control-dialog');

document.getElementById('control-btn').addEventListener('click', async () => {
  if (hasControl()) {
    try { await apiPost('/api/control/release'); } catch (e) { toast(e.message, 'err'); }
    _setControl(null);
    return;
  }
  const info = await apiGet('/api/control');
  const holder = App.state?.control.holder;
  document.getElementById('control-text').textContent =
    !info.local && !info.password_set
      ? 'No password is set on the DAQ PC, so other computers can only watch. Run set_password.py there.'
      : holder && info.local ? `${holder} has control now and will lose it.`
      : holder ? `${holder} has control. Ask them to release it.`
      : 'You will be able to send commands. Others can still watch.';
  document.getElementById('control-password-row').hidden = info.local;
  document.getElementById('control-name').value = localStorage.getItem('controlName') || '';
  document.getElementById('control-password').value = '';
  _controlDialog.showModal();
});

document.getElementById('control-form').addEventListener('submit', async e => {
  if (e.submitter?.value === 'cancel') return;        // closes the dialog
  e.preventDefault();
  const name = document.getElementById('control-name').value;
  try {
    await takeControl(name, document.getElementById('control-password').value);
    localStorage.setItem('controlName', name);
    _controlDialog.close();
  } catch (err) { document.getElementById('control-text').textContent = err.message; }
});

function renderControl(state) {
  const mine = hasControl();
  if (App.control && !mine) {
    _setControl(null);
    toast(state.control.holder ? `${state.control.holder} took control` : 'You no longer have control', 'err');
    return;
  }
  document.getElementById('control-holder').textContent =
    mine ? 'You have control' : state.control.holder ? `${state.control.holder} has control` : 'Nobody has control';
  document.getElementById('control-btn').textContent = mine ? 'Release control' : 'Take control…';
}

setInterval(() => { if (hasControl()) apiPost('/api/control/alive').catch(() => {}); }, 10000);

// The DAQ PC takes control by itself when nobody has it
async function initControl() {
  App.local = (await apiGet('/api/control')).local;
  if (App.local && !App.control && !App.state.control.holder) {
    try { await takeControl(); } catch (e) { toast(e.message, 'err'); }
  }
}

document.getElementById('server-stop-btn').addEventListener('click', async () => {
  if (!confirm('Stop the DAQ server? All windows lose the connection.')) return;
  try { await apiPost('/api/control/shutdown'); toast('The server is shutting down'); }
  catch (e) { toast(e.message, 'err'); }
});
