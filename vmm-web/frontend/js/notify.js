// Notifications by chat webhook, Telegram or email (DAQ → Notifications…)

const _NT_FIELDS = {
  name: ['nt-name', 'value'], errors: ['nt-errors', 'checked'], warnings: ['nt-warnings', 'checked'],
  run_end: ['nt-run-end', 'checked'], webhook_url: ['nt-webhook', 'value'], telegram_token: ['nt-tg-token', 'value'],
  telegram_chat: ['nt-tg-chat', 'value'], email_to: ['nt-to', 'value'], email_from: ['nt-from', 'value'],
  smtp_host: ['nt-host', 'value'], smtp_port: ['nt-port', 'value'], smtp_user: ['nt-user', 'value'],
  smtp_password: ['nt-password', 'value'],
};

function renderNotify(state, enable) {
  enable('notify-btn', hasControl());
  const n = state.notify, el = document.getElementById('notify-summary');
  if (!n) return;
  const what = [n.errors && 'errors', n.warnings && 'warnings', n.run_end && 'run ends'].filter(Boolean).join(', ');
  el.textContent = n.channels.length ? `Notifications by ${n.channels.join(', ')}: ${what || 'nothing'}` : '';
  el.classList.toggle('error', !!n.last && !n.last.ok);
  el.title = n.last ? `Last sent ${new Date(n.last.time * 1000).toLocaleString('sv-SE')}`
    + (n.last.ok ? '' : `, failed: ${n.last.message}`) : '';
}

function _notifyValues() {
  const values = {};
  for (const [key, [id, prop]] of Object.entries(_NT_FIELDS)) {
    const v = document.getElementById(id)[prop];
    values[key] = key === 'smtp_port' ? Number(v) : typeof v === 'string' ? v.trim() : v;
  }
  return values;
}

document.getElementById('notify-btn').addEventListener('click', async () => {
  let current;
  try { current = await apiGet('/api/notify'); }
  catch (e) { toast('Cannot read the notification settings: ' + e.message, 'err'); return; }
  for (const [key, [id, prop]] of Object.entries(_NT_FIELDS)) document.getElementById(id)[prop] = current[key];
  document.getElementById('notify-dialog').showModal();
});

document.getElementById('notify-dialog').addEventListener('close', async () => {
  if (document.getElementById('notify-dialog').returnValue !== 'ok') return;
  try { await apiPut('/api/notify', _notifyValues()); toast('Notification settings saved'); }
  catch (e) { toast('Not saved: ' + e.message, 'err'); }
});

document.getElementById('nt-test-btn').addEventListener('click', async () => {
  try {
    const saved = await apiPut('/api/notify', _notifyValues());
    for (const [key, [id, prop]] of Object.entries(_NT_FIELDS)) document.getElementById(id)[prop] = saved[key];
    toast('Sending…');
    const results = await apiPost('/api/notify/test');
    const failed = Object.entries(results).filter(([, error]) => error);
    toast(failed.length ? 'Not sent: ' + failed.map(([c, e]) => `${c}: ${e}`).join('; ')
      : `Test message sent by ${Object.keys(results).join(', ')}`, failed.length ? 'err' : 'ok');
  } catch (e) { toast(e.message, 'err'); }
});
