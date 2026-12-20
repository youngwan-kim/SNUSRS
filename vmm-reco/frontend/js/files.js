// Dialog for files on the computer of the server
// chooseFile({title, kind: 'capture' | 'json', save: false, name}) → full path, or null
const Files = { folder: localStorage.getItem('folder') || '' };

function chooseFile({ title, kind, save = false, name = '' }) {
  const dialog = $('file-dialog');
  let here = null, result = null;
  $('file-title').textContent = title;
  $('file-ok').textContent = save ? 'Save' : 'Open';
  $('file-name-row').hidden = !save;
  $('file-name').value = name;
  $('file-error').textContent = '';

  let selected = null;
  const join = file => here.folder.replace(/\/$/, '') + '/' + file;
  async function show(folder) {
    try {
      here = await api(`/api/files?kind=${kind}&folder=${encodeURIComponent(folder)}`);
    } catch (e) {
      $('file-error').textContent = e.message;
      if (!here && folder) return show('');       // the last folder is gone
      return;
    }
    $('file-error').textContent = '';
    Files.folder = here.folder;
    localStorage.setItem('folder', here.folder);
    $('file-folder').value = here.folder;
    $('file-up').disabled = !here.parent;
    selected = null;
    const rows = here.folders.map(folderName => {
      const row = element('div', {}, element('span', { textContent: '📁 ' + folderName }));
      row.onclick = () => show(join(folderName));
      return row;
    });
    for (const file of here.files) {
      const size = file.size < 1e6 ? `${Math.ceil(file.size / 1e3)} kB` : `${(file.size / 1e6).toFixed(1)} MB`;
      const row = element('div', {}, element('span', { textContent: file.name }), element('span', { textContent: size }),
        element('span', { textContent: new Date(file.time * 1000).toLocaleString('sv-SE').slice(0, 16) }));
      row.onclick = () => {
        $('file-list').querySelector('.selected')?.classList.remove('selected');
        row.classList.add('selected');
        selected = file.name;
        if (save) $('file-name').value = file.name;
      };
      row.ondblclick = accept;
      rows.push(row);
    }
    $('file-list').replaceChildren(...rows);
  }

  function accept() {
    let file = save ? $('file-name').value.trim() : selected;
    if (!file) { $('file-error').textContent = save ? 'Give a name.' : 'Choose a file.'; return; }
    if (save && !file.endsWith('.json')) file += '.json';
    result = join(file);
    dialog.close();
  }

  return new Promise(resolve => {
    $('file-ok').onclick = accept;
    $('file-cancel').onclick = () => dialog.close();
    $('file-up').onclick = () => show(here.parent);
    $('file-folder').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); show(e.target.value); } };
    $('file-name').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); accept(); } };
    dialog.onclose = () => resolve(result);
    dialog.showModal();
    show(Files.folder);
  });
}
