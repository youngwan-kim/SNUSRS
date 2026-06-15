// ── Channel Mask Map panel ────────────────────────────────────────────────────
// Shows all VMMs across all configured FECs/hybrids.
// Each row = one VMM; 64 toggle buttons control the sm (mask enable) flag.

function renderChMap() {
  const root = document.getElementById('chmap-body');
  if (!root) return;
  root.innerHTML = '';

  if (!App.config || !(App.config.fecs || []).length) {
    root.innerHTML = '<p style="color:var(--text-dim);font-size:.82rem">Load a config first.</p>';
    return;
  }

  const table = document.createElement('table');
  table.className = 'chmap-table';

  // ── Header row ──────────────────────────────────────────────────────────────
  const thead = document.createElement('thead');
  const hr = document.createElement('tr');

  const thLabel = document.createElement('th');
  thLabel.className = 'chmap-label-cell';
  thLabel.textContent = 'VMM';
  hr.appendChild(thLabel);

  const thActions = document.createElement('th');
  thActions.className = 'chmap-actions-cell';
  thActions.textContent = '';
  hr.appendChild(thActions);

  for (let ch = 0; ch < 64; ch++) {
    const th = document.createElement('th');
    th.className = 'chmap-ch-hdr';
    th.textContent = ch;
    // Click column header: toggle all cells in this column
    th.style.cursor = 'pointer';
    th.title = `Channel ${ch} — click to toggle mask for all VMMs`;
    th.addEventListener('click', () => _chmapToggleCol(ch));
    hr.appendChild(th);
  }

  thead.appendChild(hr);
  table.appendChild(thead);

  // ── One row per VMM ─────────────────────────────────────────────────────────
  const tbody = document.createElement('tbody');

  for (const fec of App.config.fecs) {
    for (const hyb of (fec.hybrids || [])) {
      for (const [vk, vi] of [['vmm0', 0], ['vmm1', 1]]) {
        if (!hyb[vk]) hyb[vk] = (typeof defaultVmm === 'function') ? defaultVmm(vi) : {};

        const vmm = hyb[vk];
        const rowId = `chmap-${fec.fec}-${hyb.hybrid}-${vk}`;
        const tr = document.createElement('tr');
        tr.dataset.fec = fec.fec;
        tr.dataset.hyb = hyb.hybrid;
        tr.dataset.vk  = vk;

        // Label
        const tdLabel = document.createElement('td');
        tdLabel.className = 'chmap-label-cell';
        tdLabel.innerHTML = `<span class="chmap-fec">F${fec.fec}</span>` +
                            `<span class="chmap-hyb">H${hyb.hybrid}</span>` +
                            `<span class="chmap-vmm">V${vi}</span>`;
        tr.appendChild(tdLabel);

        // Row actions: Mask all / Unmask all / Invert
        const tdAct = document.createElement('td');
        tdAct.className = 'chmap-actions-cell';

        const btnMask = _chmapBtn('Mask all', 'danger-sm', () => _chmapSetRow(vmm, tr, 1));
        const btnUnmask = _chmapBtn('Clear', 'ok-sm', () => _chmapSetRow(vmm, tr, 0));
        const btnInvert = _chmapBtn('Inv', 'dim-sm', () => _chmapInvertRow(vmm, tr));

        tdAct.appendChild(btnMask);
        tdAct.appendChild(btnUnmask);
        tdAct.appendChild(btnInvert);
        tr.appendChild(tdAct);

        // 64 channel cells
        for (let ch = 0; ch < 64; ch++) {
          const chKey = `channel${String(ch).padStart(2,'0')}`;
          if (!vmm[chKey]) vmm[chKey] = { sc:0, sd:0, sl:0, sm:0, smx:0, st:0, sth:0, sz06b:0, sz08b:0, sz10b:0 };
          const smVal = vmm[chKey].sm || 0;

          const td = document.createElement('td');
          td.className = 'chmap-cell';

          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'chmap-toggle' + (smVal ? ' chmap-masked' : '');
          btn.textContent = smVal ? '×' : '·';
          btn.title = `F${fec.fec}·H${hyb.hybrid}·${vk.toUpperCase()} ch${ch} — sm=${smVal}`;
          btn.dataset.ch = ch;

          btn.addEventListener('click', () => {
            const cur = vmm[chKey].sm || 0;
            const next = cur ? 0 : 1;
            vmm[chKey].sm = next;
            btn.className = 'chmap-toggle' + (next ? ' chmap-masked' : '');
            btn.textContent = next ? '×' : '·';
            btn.title = `F${fec.fec}·H${hyb.hybrid}·${vk.toUpperCase()} ch${ch} — sm=${next}`;
          });

          td.appendChild(btn);
          tr.appendChild(td);
        }

        tbody.appendChild(tr);
      }
    }
  }

  table.appendChild(tbody);
  root.appendChild(table);
}

// ── Row helpers ───────────────────────────────────────────────────────────────

function _chmapSetRow(vmm, tr, val) {
  for (let ch = 0; ch < 64; ch++) {
    const chKey = `channel${String(ch).padStart(2,'0')}`;
    if (!vmm[chKey]) vmm[chKey] = { sc:0, sd:0, sl:0, sm:0, smx:0, st:0, sth:0, sz06b:0, sz08b:0, sz10b:0 };
    vmm[chKey].sm = val;
  }
  _chmapRefreshRow(tr, vmm);
}

function _chmapInvertRow(vmm, tr) {
  for (let ch = 0; ch < 64; ch++) {
    const chKey = `channel${String(ch).padStart(2,'0')}`;
    if (!vmm[chKey]) vmm[chKey] = { sc:0, sd:0, sl:0, sm:0, smx:0, st:0, sth:0, sz06b:0, sz08b:0, sz10b:0 };
    vmm[chKey].sm ^= 1;
  }
  _chmapRefreshRow(tr, vmm);
}

function _chmapRefreshRow(tr, vmm) {
  tr.querySelectorAll('.chmap-toggle').forEach(btn => {
    const ch = parseInt(btn.dataset.ch, 10);
    const chKey = `channel${String(ch).padStart(2,'0')}`;
    const val = vmm[chKey]?.sm || 0;
    btn.className = 'chmap-toggle' + (val ? ' chmap-masked' : '');
    btn.textContent = val ? '×' : '·';
  });
}

// ── Column toggle ─────────────────────────────────────────────────────────────

function _chmapToggleCol(ch) {
  if (!App.config) return;
  const chKey = `channel${String(ch).padStart(2,'0')}`;

  // Decide: if any VMM has this channel unmasked, mask all; otherwise unmask all
  let anyUnmasked = false;
  for (const fec of App.config.fecs) {
    for (const hyb of (fec.hybrids || [])) {
      for (const vk of ['vmm0','vmm1']) {
        if (hyb[vk] && hyb[vk][chKey] && !hyb[vk][chKey].sm) { anyUnmasked = true; break; }
      }
      if (anyUnmasked) break;
    }
    if (anyUnmasked) break;
  }

  const target = anyUnmasked ? 1 : 0;

  for (const fec of App.config.fecs) {
    for (const hyb of (fec.hybrids || [])) {
      for (const vk of ['vmm0','vmm1']) {
        if (!hyb[vk]) continue;
        if (!hyb[vk][chKey]) hyb[vk][chKey] = { sc:0, sd:0, sl:0, sm:0, smx:0, st:0, sth:0, sz06b:0, sz08b:0, sz10b:0 };
        hyb[vk][chKey].sm = target;
      }
    }
  }

  // Refresh all buttons in this column
  document.querySelectorAll(`#chmap-body .chmap-toggle[data-ch="${ch}"]`).forEach(btn => {
    btn.className = 'chmap-toggle' + (target ? ' chmap-masked' : '');
    btn.textContent = target ? '×' : '·';
  });
}

// ── Small button helper ───────────────────────────────────────────────────────

function _chmapBtn(label, cls, cb) {
  const b = document.createElement('button');
  b.type = 'button';
  b.textContent = label;
  b.className = 'chmap-act-btn ' + cls;
  b.addEventListener('click', cb);
  return b;
}

// ── Nav hook ──────────────────────────────────────────────────────────────────
// renderChMap() is called by the nav router in app.js when this page becomes active.
