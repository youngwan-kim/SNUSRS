// ── Recording panel: native file picker + pcapng WebSocket streaming ──────────
// Data path: FEC → server UDP listener → /api/acq/pcap/ws → browser → file

App.recording    = false;
App._recWritable = null;
App._recWs       = null;
App._recBytes    = 0;

// ── Helpers ───────────────────────────────────────────────────────────────────

function formatBytes(bytes) {
  if (bytes == null) return '—';
  if (bytes < 1024)             return bytes + ' B';
  if (bytes < 1048576)          return (bytes / 1024).toFixed(1) + ' kB';
  if (bytes < 1073741824)       return (bytes / 1048576).toFixed(1) + ' MB';
  return (bytes / 1073741824).toFixed(2) + ' GB';
}
window.formatBytes = formatBytes;

// ── Record toggle button ──────────────────────────────────────────────────────

document.getElementById('rec-toggle-btn').addEventListener('click', async () => {
  if (App.recording) {
    await _stopRecording();
  } else {
    if (!App.acqRunning) return toast('Start ACQ first', 'err');
    await _startRecording();
  }
});

function _setRecordUI(recording) {
  const btn = document.getElementById('rec-toggle-btn');
  btn.textContent = recording ? '■ Stop Rec' : '● Record';
  btn.className   = 'sb-btn' + (recording ? ' recording' : '');
}

// Called by renderState in fec_panel.js when ACQ stops
function onAcqStop() {
  if (App.recording) _stopRecording();
}
window.onAcqStop = onAcqStop;

// ── Native file-picker + WebSocket recording ──────────────────────────────────

async function _startRecording() {
  if (!('showSaveFilePicker' in window)) {
    return toast('Native file picker requires Chrome or Edge', 'err');
  }

  // 1. Open OS save dialog
  let fileHandle;
  try {
    fileHandle = await window.showSaveFilePicker({
      suggestedName: 'capture.pcapng',
      types: [{ description: 'pcap-NG capture', accept: { 'application/octet-stream': ['.pcapng'] } }],
    });
  } catch(e) {
    if (e.name !== 'AbortError') toast('File picker: ' + e.message, 'err');
    return;   // user cancelled
  }

  // 2. Open writable stream to the chosen file
  let writable;
  try {
    writable = await fileHandle.createWritable();
  } catch(e) {
    return toast('Cannot write to file: ' + e.message, 'err');
  }

  // 3. Connect to pcapng stream WebSocket
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${proto}://${location.host}/api/acq/pcap/ws`);
  ws.binaryType = 'arraybuffer';

  App.recording    = true;
  App._recWritable = writable;
  App._recWs       = ws;
  App._recBytes    = 0;
  _setRecordUI(true);
  _startThroughput();

  // 4. Pipe WebSocket binary frames directly into the file
  ws.onmessage = async (e) => {
    try {
      await writable.write(e.data);
      App._recBytes += e.data.byteLength;
    } catch(err) {
      ws.close();
    }
  };

  ws.onerror = () => toast('Recording stream error', 'err');

  ws.onclose = () => {
    if (App.recording) _finishRecording(false);
  };

  toast('Recording started', 'ok');
}

async function _stopRecording() {
  if (App._recWs) {
    App._recWs.onclose = null;   // prevent double-call
    App._recWs.close();
    App._recWs = null;
  }
  await _finishRecording(true);
}

async function _finishRecording(success) {
  _stopThroughput();
  App.recording = false;
  _setRecordUI(false);

  const bytes = App._recBytes;
  if (App._recWritable) {
    try { await App._recWritable.close(); } catch(e) {}
    App._recWritable = null;
  }
  App._recBytes = 0;

  if (success) toast(`Saved ${formatBytes(bytes)}`, 'ok');
}

// ── Throughput tracking (client-side, based on bytes written to file) ─────────

let _recThrottleTimer = null;
let _recPrevBytes = 0;
let _recPrevTime  = 0;

function _startThroughput() {
  _recPrevBytes = 0;
  _recPrevTime  = Date.now();
  _recThrottleTimer = setInterval(() => {
    const now   = Date.now();
    const bytes = App._recBytes;
    const bps   = (bytes - _recPrevBytes) / ((now - _recPrevTime) / 1000);
    _recPrevBytes = bytes;
    _recPrevTime  = now;
    _showThroughput(bps);
  }, 1000);
}

function _stopThroughput() {
  clearInterval(_recThrottleTimer);
  _recThrottleTimer = null;
  const block = document.getElementById('stat-throughput-block');
  if (block) block.style.opacity = '.35';
  const el = document.getElementById('stat-throughput');
  if (el) { el.textContent = '—'; }
  const u = document.getElementById('stat-throughput-unit');
  if (u) u.textContent = 'B/s';
}

function _showThroughput(bps) {
  const block  = document.getElementById('stat-throughput-block');
  const el     = document.getElementById('stat-throughput');
  const unitEl = document.getElementById('stat-throughput-unit');
  if (!el || !unitEl || !block) return;
  block.style.opacity = '1';
  if (bps < 1024) {
    el.textContent = bps.toFixed(0); unitEl.textContent = 'B/s';
  } else if (bps < 1048576) {
    el.textContent = (bps / 1024).toFixed(1); unitEl.textContent = 'kB/s';
  } else {
    el.textContent = (bps / 1048576).toFixed(2); unitEl.textContent = 'MB/s';
  }
}
