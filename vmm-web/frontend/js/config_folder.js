// Folder of the configuration files on the DAQ PC: shown next to the file list, chosen in a dialog.

const _fd = { path: null, info: null };
const _fdEl = id => document.getElementById(id);
const _plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

async function showConfigFolder() {
  try {
    _fd.info = await apiGet('/api/config/folder');
    const label = _fdEl('cfg-folder');
    label.textContent = '\u200e' + _fd.info.folder + '\u200e';   // shortened at the start, but read left to right
    label.title = `Configuration folder: ${_fd.info.folder} (${_plural(_fd.info.files, 'file')})`;
  } catch (e) { /* the file list reports problems with the server */ }
}

async function _browse(path) {
  try {
    const r = await apiGet('/api/config/browse?path=' + encodeURIComponent(path ?? ''));
    _fd.path = r.path;
    _fdEl('folder-path').value = r.path;
    _fdEl('folder-up').disabled = !r.parent;
    _fdEl('folder-up').onclick = () => _browse(r.parent);
    _fdEl('folder-home').onclick = () => _browse(r.home);
    const list = _fdEl('folder-list');
    list.replaceChildren(...r.folders.map(name => {
      const item = document.createElement('li');
      item.textContent = name;
      item.addEventListener('click', () => _browse(r.path.replace(/[\\/]$/, '') + '/' + name));
      return item;
    }));
    if (!r.folders.length) {
      const item = document.createElement('li');
      item.className = 'none';
      item.textContent = 'No folders in here';
      list.append(item);
    }
    _fdEl('folder-note').textContent = `${_plural(r.files, 'configuration file')} (.json) in this folder`;
  } catch (e) { toast(e.message, 'err'); }
}

async function _useFolder(path) {
  try {
    await apiPut('/api/config/folder', { folder: path });
    _fdEl('folder-dialog').close();
    await showConfigFolder();
    await loadFileList();
    toast('Configuration folder: ' + path);
  } catch (e) { toast(e.message, 'err'); }
}

_fdEl('cfg-folder-btn').addEventListener('click', async () => {
  await showConfigFolder();
  const info = _fd.info;
  if (!info) return;
  _fdEl('folder-fixed').hidden = !info.fixed;
  // one click on a known folder uses it
  _fdEl('folder-offers').replaceChildren(...info.offers.map(o => {
    const button = document.createElement('button');
    button.innerHTML = `<b></b><span class="path"></span>`;
    button.querySelector('b').textContent = `${o.label} (${_plural(o.files, 'file')})`;
    button.querySelector('.path').textContent = o.path;
    button.disabled = o.path === info.folder;
    button.addEventListener('click', () => _useFolder(o.path));
    return button;
  }));
  _fdEl('folder-dialog').showModal();
  _browse(info.folder);
});

_fdEl('folder-go').addEventListener('click', () => _browse(_fdEl('folder-path').value));
_fdEl('folder-path').addEventListener('keydown', e => { if (e.key === 'Enter') _browse(_fdEl('folder-path').value); });
_fdEl('folder-use').addEventListener('click', () => _useFolder(_fd.path));
_fdEl('cfg-reload-list').addEventListener('click', showConfigFolder);

showConfigFolder();
