// Helpers used everywhere
const $ = id => document.getElementById(id);

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}

let _toastTimer = null;
function toast(message, type = 'err') {
  $('toast').textContent = message;
  $('toast').className = 'show ' + type;
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => $('toast').className = '', 5000);
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch (e) { throw new Error('The vmmreco server does not answer. Is it still running?'); }
  if (response.ok) return response.json();
  let message = `${response.status} ${response.statusText}`;
  try {
    const { detail } = await response.json();
    if (Array.isArray(detail)) message = detail.map(d => d.msg).join('; ');
    else if (detail) message = detail;
  } catch (e) { /* not JSON: keep the status text */ }
  throw new Error(message);
}

async function copyText(text) {
  try { return await navigator.clipboard.writeText(text); } catch (e) { /* not allowed, e.g. in the desktop window */ }
  const area = element('textarea', { value: text });
  document.body.append(area);
  area.select();
  const copied = document.execCommand('copy');
  area.remove();
  if (!copied) throw new Error('the browser does not allow it');
}

// Yes or no; resolves to true or false
function ask(text, yes) {
  $('ask-text').textContent = text;
  $('ask-yes').textContent = yes;
  const dialog = $('ask-dialog');
  return new Promise(resolve => {
    let answer = false;
    $('ask-yes').onclick = () => { answer = true; dialog.close(); };
    $('ask-no').onclick = () => dialog.close();
    dialog.onclose = () => resolve(answer);
    dialog.showModal();
  });
}

// Viridis, from 9 points
const _VIRIDIS = [[68,1,84],[71,44,122],[59,81,139],[44,113,142],[33,144,141],[39,173,129],[92,200,99],[170,220,50],[253,231,37]];
function viridis(fraction) {
  const x = Math.min(Math.max(fraction, 0), 1) * 8, i = Math.min(Math.floor(x), 7), f = x - i;
  return `rgb(${_VIRIDIS[i].map((v, k) => Math.round(v + f * (_VIRIDIS[i + 1][k] - v))).join(',')})`;
}

// Distinct colours of the VMM blocks
const BLOCK_COLORS = ['#7aa6d9','#e6a15c','#86bf7d','#d98a8a','#b39ad1','#c2a284','#7cc4c4','#d6c05a'];
const blockColor = name => {
  const [fec, vmm] = name.split('.').map(Number);
  return BLOCK_COLORS[(vmm + 3 * fec) % BLOCK_COLORS.length];
};
