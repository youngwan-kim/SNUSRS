// The detector, drawn face-on: strips or pads coloured by their hits, with the VMMs along the edges.
// VMMs are moved here by dragging, from the list or within the drawing.
const Drawing = {
  view: 'xy',               // 'xy' or the number of a plane
  xy: null,                 // quick x–y map of mapping check
  hover: null,              // channel under the pointer: {vmm, ch}
  drag: null,               // {name, x, y, moved, target}
  layout: null,
};
const PROFILE = 46, BAR = 20, MARGIN = 46;

// ── contents ─────────────────────────────────────────────────────────────────

// [{vmm, ch, position, hits}] of one plane
function planeChannels(detector, plane) {
  const list = [];
  for (const e of State.geometry.vmms) {
    const name = vmmName(e), hits = State.hits[name];
    for (let ch = 0; ch < 64; ch++)
      if (e.detector[ch] === detector.id && e.plane[ch] === plane && e.id0[ch] >= 0)
        list.push({ vmm: name, ch, position: e.id0[ch], hits: hits ? hits[ch] : 0 });
  }
  return list;
}

function padChannels(detector) {
  const list = [];
  for (const e of State.geometry.vmms) {
    if (!e.id1) continue;
    const name = vmmName(e), hits = State.hits[name];
    for (let ch = 0; ch < 64; ch++)
      if (e.detector[ch] === detector.id && e.id0[ch] >= 0 && e.id1[ch] >= 0)
        list.push({ vmm: name, ch, x: e.id0[ch], y: e.id1[ch], hits: hits ? hits[ch] : 0 });
  }
  return list;
}

// Blocks for the edge: first and last strip of each VMM, and whether the channels count upwards
function planeBlocks(channels) {
  const blocks = new Map();
  for (const c of channels) {
    const b = blocks.get(c.vmm) ?? { vmm: c.vmm, low: Infinity, high: -Infinity, sum: 0, first: null, last: null };
    b.low = Math.min(b.low, c.position);
    b.high = Math.max(b.high, c.position);
    b.first ??= c.position;
    b.last = c.position;
    blocks.set(c.vmm, b);
  }
  return [...blocks.values()];
}

const scale = (hits, most) => {
  if (!most) return 0;
  return $('log-scale').checked ? Math.log1p(hits) / Math.log1p(most) : hits / most;
};

// ── drawing ──────────────────────────────────────────────────────────────────

function currentPlanes(detector) {              // [plane along the bottom, plane along the left]
  if (Drawing.view === 'xy') return [0, 1];
  return Drawing.view === 1 ? [0, 1] : [Drawing.view, null];
}

function draw() {
  const detector = findDetector(State.detector);
  if (!detector) return;
  const canvas = $('canvas'), width = canvas.clientWidth;
  const height = Math.min(Math.max(380, width * 0.72), 620);
  const ratio = window.devicePixelRatio || 1;
  canvas.style.height = height + 'px';
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const g = canvas.getContext('2d');
  g.scale(ratio, ratio);
  g.font = '11px "DejaVu Sans", Tahoma, Arial, sans-serif';
  if (detector.kind === 'pads') drawPads(g, detector, width, height);
  else drawStrips(g, detector, width, height);
}

function drawStrips(g, detector, width, height) {
  const [a, b] = currentPlanes(detector);
  const twoPlanes = b !== null && detector.size.length > b;
  const left = twoPlanes ? MARGIN + BAR + PROFILE + 6 : MARGIN;
  const area = { x: left, y: 10, w: width - left - 14, h: height - 10 - (MARGIN + BAR + PROFILE + 6) };
  const n = [detector.size[a] || 64, twoPlanes ? detector.size[b] || 64 : 1];
  if (twoPlanes) area.w = Math.min(area.w, area.h * Math.max(n[0] / n[1], 0.5));     // as on the detector
  const mirror = $('mirror').checked;
  const L = Drawing.layout = { kind: 'strips', area, n, planes: [a, twoPlanes ? b : null], mirror };
  L.px = strip => area.x + (mirror ? 1 - strip / n[0] : strip / n[0]) * area.w;       // edge of a strip
  L.py = strip => area.y + area.h - strip / n[1] * area.h;
  L.stripX = x => Math.floor((mirror ? 1 - (x - area.x) / area.w : (x - area.x) / area.w) * n[0]);
  L.stripY = y => Math.floor((area.y + area.h - y) / area.h * n[1]);

  g.fillStyle = '#f4f4f4';
  g.fillRect(area.x, area.y, area.w, area.h);
  const channels = [planeChannels(detector, a), twoPlanes ? planeChannels(detector, b) : []];
  L.channels = channels;

  const shown = Drawing.view === 'xy' ? null : twoPlanes && Drawing.view === b ? 1 : 0;
  if (shown === null && Drawing.xy) {
    const { bins, size, counts } = Drawing.xy, most = Math.max(...counts.map(row => Math.max(...row)));
    g.fillStyle = viridis(0);
    g.fillRect(area.x, area.y, area.w, area.h);
    for (let i = 0; i < bins[0]; i++) for (let j = 0; j < bins[1]; j++) {
      if (!counts[i][j]) continue;
      const x0 = L.px(i * size[0] / bins[0]), x1 = L.px((i + 1) * size[0] / bins[0]);
      const y0 = L.py((j + 1) * size[1] / bins[1]), y1 = L.py(j * size[1] / bins[1]);
      g.fillStyle = viridis(scale(counts[i][j], most));
      g.fillRect(Math.min(x0, x1), y0, Math.abs(x1 - x0) + 0.5, y1 - y0 + 0.5);
    }
  } else if (shown === null) {
    g.fillStyle = '#777';
    g.textAlign = 'center';
    g.fillText(State.capture ? 'No hits in both planes at the same time yet' : 'Open a capture to see hits',
      area.x + area.w / 2, area.y + area.h / 2);
  } else {
    const most = Math.max(0, ...channels[shown].map(c => c.hits));
    for (const c of channels[shown]) {
      g.fillStyle = State.capture ? viridis(scale(c.hits, most)) : '#cfd8e3';
      if (shown === 0) {
        const x0 = L.px(c.position), x1 = L.px(c.position + 1);
        g.fillRect(Math.min(x0, x1), area.y, Math.max(Math.abs(x1 - x0) - 0.3, 0.5), area.h);
      } else {
        const y1 = L.py(c.position), y0 = L.py(c.position + 1);
        g.fillRect(area.x, y0, area.w, Math.max(y1 - y0 - 0.3, 0.5));
      }
    }
  }

  drawEdge(g, L, 0, channels[0]);
  if (twoPlanes) drawEdge(g, L, 1, channels[1]);
  g.strokeStyle = '#000';
  g.strokeRect(area.x, area.y, area.w, area.h);

  // strip under the pointer
  const at = Drawing.hover && channels.flatMap((list, axis) => list.filter(
    c => c.vmm === Drawing.hover.vmm && c.ch === Drawing.hover.ch).map(c => ({ ...c, axis })))[0];
  if (at) {
    g.fillStyle = 'rgba(255, 60, 60, .75)';
    if (at.axis === 0) g.fillRect(Math.min(L.px(at.position), L.px(at.position + 1)), area.y, Math.max(area.w / n[0], 1.5), area.h + PROFILE + 4);
    else g.fillRect(area.x - PROFILE - 4, L.py(at.position + 1), area.w + PROFILE + 4, Math.max(area.h / n[1], 1.5));
  }
  const target = Drawing.drag?.target;
  if (target) {
    g.fillStyle = 'rgba(74, 120, 181, .35)';
    const axis = target.plane === a ? 0 : 1, span = target.span;
    if (axis === 0) {
      const x0 = L.px(target.start), x1 = L.px(target.start + span);
      g.fillRect(Math.min(x0, x1), area.y, Math.abs(x1 - x0), height - area.y - MARGIN);
    } else g.fillRect(MARGIN, L.py(target.start + span), area.x + area.w - MARGIN, L.py(target.start) - L.py(target.start + span));
  }
}

// Hits per strip, and the VMMs, along the bottom (axis 0) or the left (axis 1)
function drawEdge(g, L, axis, channels) {
  const { area, n } = L, most = Math.max(0, ...channels.map(c => c.hits));
  const blocks = planeBlocks(channels);
  L.blocks = L.blocks ?? [];
  L.blocks[axis] = blocks;
  const bottom = area.y + area.h;
  g.fillStyle = '#35618f';
  for (const c of channels) {
    const length = scale(c.hits, most) * PROFILE;
    if (axis === 0) {
      const x0 = L.px(c.position), x1 = L.px(c.position + 1);
      g.fillRect(Math.min(x0, x1), bottom + 3, Math.max(Math.abs(x1 - x0), 0.6), length);
    } else {
      const y1 = L.py(c.position), y0 = L.py(c.position + 1);
      g.fillRect(area.x - 3 - length, y0, length, Math.max(y1 - y0, 0.6));
    }
  }
  for (const b of blocks) {
    const selected = State.selection.includes(b.vmm);
    const up = b.last > b.first;
    let x, y, w, h, along;
    if (axis === 0) {
      const x0 = L.px(b.low), x1 = L.px(b.high + 1);
      [x, y, w, h] = [Math.min(x0, x1), bottom + PROFILE + 6, Math.abs(x1 - x0), BAR];
      along = up !== L.mirror;
    } else {
      [x, y, w, h] = [MARGIN, L.py(b.high + 1), BAR, L.py(b.low) - L.py(b.high + 1)];
      along = up;
    }
    if (selected) {
      g.fillStyle = 'rgba(255, 255, 255, .18)';
      g.strokeStyle = '#e02020';
      const band = axis === 0 ? [x, area.y, w, area.h] : [area.x, y, area.w, h];
      g.fillRect(...band);
      g.setLineDash([4, 3]);
      g.strokeRect(...band);
      g.setLineDash([]);
    }
    g.fillStyle = blockColor(b.vmm);
    g.fillRect(x, y, w, h);
    g.strokeStyle = selected ? '#e02020' : '#555';
    g.lineWidth = selected ? 2 : 1;
    g.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    g.lineWidth = 1;
    // name and the direction in which the channels count
    g.save();
    g.translate(x + w / 2, y + h / 2);
    if (axis === 1) g.rotate(-Math.PI / 2);
    g.fillStyle = '#000';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    const room = axis === 0 ? w : h;
    g.fillText(room > 52 ? (along ? `${b.vmm} →` : `← ${b.vmm}`) : room > 24 ? b.vmm : '', 0, 0);
    g.restore();
  }
  g.fillStyle = '#000';
  g.textBaseline = 'middle';
  const step = [8, 16, 32, 64, 128, 256, 512, 1024, 4096, 16384].find(s => n[axis] / s <= 8) ?? 65536;
  const name = `${['x', 'y', 'third'][L.planes[axis]]} strip (plane ${L.planes[axis]})`;
  for (let s = 0; s <= n[axis]; s += step) {
    if (axis === 0) { g.textAlign = 'center'; g.fillText(s, L.px(s), bottom + PROFILE + BAR + 16); }
    else { g.textAlign = 'right'; g.fillText(s, MARGIN - 4, Math.min(L.py(s), bottom - 5)); }
  }
  if (axis === 0) { g.textAlign = 'center'; g.fillText(name, area.x + area.w / 2, bottom + PROFILE + BAR + 30); }
  else {
    g.save();
    g.translate(8, area.y + area.h / 2);
    g.rotate(-Math.PI / 2);
    g.textAlign = 'center';
    g.fillText(name, 0, 0);
    g.restore();
  }
}

function drawPads(g, detector, width, height) {
  const [nx, ny] = detector.size.map(n => n || 8), mirror = $('mirror').checked;
  const cell = Math.min((width - MARGIN - 20) / nx, (height - MARGIN - 16) / ny);
  const area = { x: MARGIN + 6, y: 10, w: cell * nx, h: cell * ny };
  const L = Drawing.layout = { kind: 'pads', area, cell, n: [nx, ny], mirror };
  L.px = x => area.x + (mirror ? nx - 1 - x : x) * cell;                  // corner of a pad
  L.py = y => area.y + (ny - 1 - y) * cell;
  const channels = L.channels = padChannels(detector), most = Math.max(0, ...channels.map(c => c.hits));
  g.fillStyle = '#f4f4f4';
  g.fillRect(area.x, area.y, area.w, area.h);
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  for (const c of channels) {
    const value = scale(c.hits, most);
    g.fillStyle = State.capture ? viridis(value) : '#cfd8e3';
    g.fillRect(L.px(c.x) + 0.5, L.py(c.y) + 0.5, cell - 1, cell - 1);
    const hover = Drawing.hover?.vmm === c.vmm && Drawing.hover?.ch === c.ch;
    if (hover) { g.strokeStyle = '#ff3c3c'; g.lineWidth = 3; g.strokeRect(L.px(c.x) + 1.5, L.py(c.y) + 1.5, cell - 3, cell - 3); g.lineWidth = 1; }
    if (cell >= 26) {
      g.fillStyle = State.capture && value < 0.6 ? '#fff' : '#000';
      g.fillText(c.ch, L.px(c.x) + cell / 2, L.py(c.y) + cell / 2);
    }
  }
  // outline of each VMM: the sides where the next pad belongs to another one
  const owner = new Map(channels.map(c => [`${c.x},${c.y}`, c.vmm]));
  for (const pass of [false, true]) for (const c of channels) {
    const selected = State.selection.includes(c.vmm);
    if (selected !== pass) continue;
    g.strokeStyle = selected ? '#e02020' : blockColor(c.vmm);
    g.lineWidth = 3;
    const x0 = L.px(c.x), y0 = L.py(c.y), side = mirror ? -1 : 1;
    const line = (dx, dy, ...points) => {
      if (owner.get(`${c.x + dx},${c.y + dy}`) === c.vmm) return;
      g.beginPath(); g.moveTo(points[0], points[1]); g.lineTo(points[2], points[3]); g.stroke();
    };
    line(-side, 0, x0, y0, x0, y0 + cell);
    line(side, 0, x0 + cell, y0, x0 + cell, y0 + cell);
    line(0, 1, x0, y0, x0 + cell, y0);
    line(0, -1, x0, y0 + cell, x0 + cell, y0 + cell);
  }
  g.lineWidth = 1;
  g.strokeStyle = '#000';
  g.strokeRect(area.x, area.y, area.w, area.h);
  g.fillStyle = '#000';
  const step = Math.max(1, Math.ceil(nx / 16)), stepY = Math.max(1, Math.ceil(ny / 16));
  for (let x = 0; x < nx; x += step) g.fillText(x, L.px(x) + cell / 2, area.y + area.h + 11);
  for (let y = 0; y < ny; y += stepY) g.fillText(y, area.x - 12, L.py(y) + cell / 2);
  g.fillText('pad x (id0)', area.x + area.w / 2, area.y + area.h + 26);
  g.save();
  g.translate(8, area.y + area.h / 2);
  g.rotate(-Math.PI / 2);
  g.fillText('pad y (id1)', 0, 0);
  g.restore();
  const target = Drawing.drag?.target;
  if (target) {
    g.fillStyle = 'rgba(74, 120, 181, .45)';
    const x = mirror ? target.start + target.width - 1 : target.start;
    g.fillRect(L.px(x), L.py(target.start1 + target.height - 1), target.width * cell, target.height * cell);
  }
}

// ── pointer ──────────────────────────────────────────────────────────────────

// The channel at a place of the canvas, and the VMM whose block is there
function channelAt(x, y) {
  const L = Drawing.layout;
  if (!L) return null;
  const { area } = L;
  if (L.kind === 'pads') {
    if (x < area.x || x >= area.x + area.w || y < area.y || y >= area.y + area.h) return null;
    const px = Math.floor((x - area.x) / L.cell), py = L.n[1] - 1 - Math.floor((y - area.y) / L.cell);
    const padX = L.mirror ? L.n[0] - 1 - px : px;
    return L.channels.find(c => c.x === padX && c.y === py) ?? null;
  }
  const inX = x >= area.x && x < area.x + area.w, inY = y >= area.y && y < area.y + area.h;
  const onLeft = L.planes[1] !== null && x < area.x && inY;
  const axis = onLeft || (inX && inY && Drawing.view === L.planes[1] && L.planes[1] !== null) ? 1
    : inX && y >= area.y ? 0 : null;
  if (axis === null || (Drawing.view === 'xy' && inX && inY)) return null;
  const strip = axis === 0 ? L.stripX(x) : L.stripY(y);
  return L.channels[axis].find(c => c.position === strip) ?? null;
}

// Where a dragged VMM would go
function targetAt(x, y, name) {
  const L = Drawing.layout, detector = findDetector(State.detector), entry = findVmm(name);
  if (!L || !detector || x < 0 || y < 0 || x > $('canvas').clientWidth || y > $('canvas').clientHeight) return null;
  const extent = list => { const used = list.filter(v => v >= 0); return used.length ? Math.max(...used) - Math.min(...used) + 1 : 1; };
  if (L.kind === 'pads') {
    const keep = entry?.id1 && !!entry;
    const width = keep ? extent(entry.id0) : 8, height = keep ? extent(entry.id1) : 8;
    const px = Math.floor((x - L.area.x) / L.cell), py = L.n[1] - 1 - Math.floor((y - L.area.y) / L.cell);
    const snap = (v, size) => Math.max(0, Math.floor(v / size) * size);
    return { start: snap(L.mirror ? L.n[0] - 1 - px : px, width), start1: snap(py, height), width, height };
  }
  const { area } = L;
  let axis = 0;
  if (L.planes[1] !== null) {
    if (y >= area.y + area.h) axis = 0;
    else if (x < area.x) axis = 1;
    else axis = (x - area.x) / area.w < (area.y + area.h - y) / area.h ? 1 : 0;      // the nearer edge
  }
  const keep = entry && !entry.id1, span = keep ? extent(entry.id0) : 64;
  const strip = axis === 0 ? L.stripX(x) : L.stripY(y);
  return { plane: L.planes[axis], start: Math.max(0, Math.floor(strip / 64) * 64), span };
}

const lowest = list => Math.min(...list.filter(v => v >= 0));

function drop(name, target) {
  const detector = findDetector(State.detector), entry = findVmm(name), pads = detector.kind === 'pads';
  const sameKind = entry && !!entry.id1 === pads;
  // another VMM that starts in the same place changes places with this one
  const other = State.geometry.vmms.find(e => vmmName(e) !== name && e.detector[0] === detector.id
    && e.id0.some(v => v >= 0) && lowest(e.id0) === target.start
    && (pads ? e.id1 && lowest(e.id1) === target.start1 : e.plane[0] === target.plane));
  const place = { detector: detector.id, start: target.start, ...(pads ? { start1: target.start1 } : { plane: target.plane }) };
  if (other && !entry) return tryEdit({ op: 'exchange', a: vmmName(other), b: name });
  const operations = [];
  if (!sameKind) operations.push(pads
    ? { op: 'place_pads', vmm: name, detector: detector.id, x: target.start, y: target.start1 }
    : { op: 'place', vmm: name, detector: detector.id, plane: target.plane, start: target.start });
  else if (entry.id0.some(v => v >= 0)) {
    const old = { detector: entry.detector[0], start: lowest(entry.id0), ...(pads ? { start1: lowest(entry.id1) } : { plane: entry.plane[0] }) };
    if (JSON.stringify(old) === JSON.stringify(place)) return;
    operations.push({ op: 'move', vmm: name, ...place });
    if (other) operations.push({ op: 'move', vmm: vmmName(other), ...old });
  } else operations.push(pads
    ? { op: 'place_pads', vmm: name, detector: detector.id, x: target.start, y: target.start1 }
    : { op: 'place', vmm: name, detector: detector.id, plane: target.plane, start: target.start });
  tryEdit(...operations);
}

// Starts with a press on a VMM, in the list or in the drawing; without movement it is a click
function startDrag(event, name) {
  if (event.button !== 0) return;
  event.preventDefault();
  const from = { x: event.clientX, y: event.clientY }, add = event.shiftKey || event.metaKey || event.ctrlKey;
  let ghost = null;
  Drawing.drag = { name, target: null };
  const move = e => {
    if (!ghost) {
      if (Math.hypot(e.clientX - from.x, e.clientY - from.y) < 5) return;
      ghost = element('div', { id: 'drag-ghost', textContent: name });
      document.body.append(ghost);
    }
    ghost.style.left = e.clientX + 'px';
    ghost.style.top = e.clientY + 'px';
    const box = $('canvas').getBoundingClientRect();
    Drawing.drag.target = box.width ? targetAt(e.clientX - box.left, e.clientY - box.top, name) : null;
    draw();
  };
  const end = e => {
    removeEventListener('pointermove', move);
    removeEventListener('pointerup', end);
    removeEventListener('pointercancel', end);
    removeEventListener('keydown', escape);
    const { target } = Drawing.drag;
    Drawing.drag = null;
    ghost?.remove();
    if (!ghost && e.type === 'pointerup') select(name, add);
    else if (target && e.type === 'pointerup') { select(name); drop(name, target); }
    draw();
  };
  const escape = e => { if (e.key === 'Escape') end(e); };
  addEventListener('pointermove', move);
  addEventListener('pointerup', end);
  addEventListener('pointercancel', end);
  addEventListener('keydown', escape);
}

function setHover(hover) {
  if (hover?.vmm === Drawing.hover?.vmm && hover?.ch === Drawing.hover?.ch) return;
  Drawing.hover = hover;
  const e = hover && findVmm(hover.vmm);
  $('pointer-info').textContent = !e ? ' ' :
    `Detector ${e.detector[hover.ch]}, ${e.id1 ? `pad ${e.id0[hover.ch]}, ${e.id1[hover.ch]}` : `plane ${e.plane[hover.ch]}, strip ${e.id0[hover.ch]}`}`
    + ` = FEC ${e.fec}, VMM ${e.vmm} (hybrid ${e.vmm >> 1}), channel ${hover.ch}`
    + (State.capture ? `: ${State.hits[hover.vmm]?.[hover.ch] ?? 0} hits` : '');
  document.querySelectorAll('#channel-rows tr').forEach(row =>
    row.classList.toggle('hit-row', !!hover && State.selection[0] === hover.vmm && +row.dataset.ch === hover.ch));
  draw();
}

$('canvas').addEventListener('pointermove', e => { if (!Drawing.drag) setHover(channelAt(e.offsetX, e.offsetY)); });
$('canvas').addEventListener('pointerleave', () => setHover(null));
$('canvas').addEventListener('pointerdown', e => {
  const at = channelAt(e.offsetX, e.offsetY);
  if (at) startDrag(e, at.vmm);
  else if (!e.shiftKey) select(null);
});
new ResizeObserver(() => draw()).observe($('drawing'));
for (const id of ['log-scale', 'mirror']) $(id).addEventListener('change', draw);
