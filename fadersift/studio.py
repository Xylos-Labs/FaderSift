"""Local dashboard: loopback-only web UI over the existing state layer.

Python remains the single implementation of analysis and approvals.
The server binds 127.0.0.1, requires an unpredictable session token,
and never serves arbitrary file paths.
"""

from __future__ import annotations

import json
import secrets
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

from .export import export_run
from .generate import generate
from .report import render_report
from .session import analyse
from .state import StateError, _load, _preview, approve, reject, set_disabled, undo

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FaderSift Studio</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;background:#0d1117;color:#e8edf2}
header{display:flex;gap:1rem;align-items:center;padding:.8rem 1.2rem;background:#161b22;flex-wrap:wrap}
main{display:grid;grid-template-columns:1fr 320px;gap:1rem;padding:1rem}
@media(max-width:800px){main{grid-template-columns:1fr}}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:1rem}
.strip{display:inline-block;vertical-align:top;width:130px;margin:.4rem;padding:.6rem;background:#0d1117;border:1px solid #30363d;border-radius:6px}
.meter{height:10px;background:#30363d;border-radius:4px;overflow:hidden}
.meter div{height:100%;background:#3fb950}
button{background:#21262d;color:#e8edf2;border:1px solid #30363d;border-radius:6px;padding:.45rem .9rem;cursor:pointer}
button:focus-visible{outline:2px solid #58a6ff}
canvas{width:100%;height:140px;background:#0d1117;border-radius:6px}
</style></head><body>
<header><strong>FaderSift Studio</strong><span id="revision"></span>
<audio id="player" controls preload="metadata"></audio>
<button id="before" type="button">Before</button><button id="after" type="button">After</button>
<span id="source"></span><span id="pos">0.00s</span>
<button id="disable" type="button">Disable approvals</button></header>
<main><section class="card"><h2>Import stems (drag and drop WAV files here)</h2>
<div id="drop" style="border:2px dashed #30363d;border-radius:8px;padding:1rem;text-align:center">Drop synchronized mono WAV stems, then confirm they share a start.
<p><label><input type="checkbox" id="align"> Stems are aligned</label>
<button id="import" type="button">Import and analyse</button></p></div>
<h2>Waveform (edited interval highlighted)</h2>
<canvas id="wave" width="900" height="140"></canvas>
<h2>Spectrum</h2><canvas id="spectrum" width="900" height="100"></canvas>
<h2>Channels</h2><div id="strips"></div></section>
<section class="card"><h2>Live Monitor (read-only, no recording)</h2>
<p><button id="live-synthetic" type="button">Start synthetic demo</button>
<button id="live-mic" type="button">Start microphone</button>
<button id="live-stop" type="button">Stop</button>
<select id="live-device" aria-label="Audio input device"></select>
<button id="live-reset" type="button">Reset peak hold</button></p>
<p id="live-status" role="status">Stopped. Microphone permission is only requested when you press Start microphone.</p>
<p>RMS <span id="live-rms">-</span> dBFS - Peak <span id="live-peak">-</span> dBFS -
Peak hold <span id="live-hold">-</span> dBFS - <span id="live-clip">no clipping</span></p>
<div class="meter"><div id="live-meter" style="width:0%"></div></div>
<canvas id="live-spectrum" width="900" height="100"></canvas></section>
<aside class="card"><h2>Recommendations</h2><div id="proposals"></div>
<p><button id="undo" type="button">Undo</button>
<button id="export" type="button">Export approved mix</button></p>
<p id="message" role="status"></p></aside></main>
<script>
const token = new URLSearchParams(location.search).get('token');
const player = document.getElementById('player');
let state = null;
async function api(path, body) {
  const res = await fetch(path + '?token=' + token, body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {});
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.status);
  return data;
}
function swap(src, label) {
  const t = player.currentTime, wasPlaying = !player.paused;
  player.src = src + '?token=' + token;
  document.getElementById('source').textContent = label;
  player.addEventListener('loadedmetadata', () => { player.currentTime = t; if (wasPlaying) player.play(); }, {once:true});
}
player.addEventListener('timeupdate', () => document.getElementById('pos').textContent = player.currentTime.toFixed(2) + 's');
document.getElementById('before').onclick = () => swap('/audio/before.wav', 'Before');
document.getElementById('after').onclick = () => swap('/audio/after.wav', 'After');
async function act(path, body) {
  try { state = await api(path, body || {}); render(); }
  catch (e) { document.getElementById('message').textContent = e.message; state = await api('/api/state'); render(); }
}
document.getElementById('undo').onclick = () => act('/api/undo');
document.getElementById('disable').onclick = () => act('/api/disable', {disabled: !state.disabled});
document.getElementById('export').onclick = async () => {
  try { const r = await api('/api/export', {}); document.getElementById('message').textContent = 'Exported revision ' + r.revision; }
  catch (e) { document.getElementById('message').textContent = e.message; }
};
function render() {
  document.getElementById('revision').textContent = 'Revision ' + state.revision + (state.disabled ? ' (approvals disabled)' : '');
  document.getElementById('strips').innerHTML = state.channels.map(c =>
    `<div class="strip"><strong>${c.id}</strong><br>${c.role}<br>RMS ${c.rms ?? 'silence'} dBFS<br>Peak ${c.peak ?? 'silence'} dBFS<br>Reference ${c.reference ?? 'none'}<div class="meter"><div style="width:${Math.max(0, Math.min(100, (c.rms + 60) / 60 * 100))}%"></div></div></div>`).join('');
  document.getElementById('proposals').innerHTML = state.proposals.map(p =>
    `<p><strong>${p.channel}</strong> ${p.start_s}-${p.end_s}s ${p.proposed_delta_db > 0 ? '+' : ''}${p.proposed_delta_db} dB [${p.status}]<br>${p.reason}<br>` +
    (p.status === 'pending' ? `<button onclick="act('/api/approve',{id:'${p.id}',revision:${state.revision}})">Approve</button> <button onclick="act('/api/reject',{id:'${p.id}'})">Reject</button>` : '') + '</p>').join('') || '<p>No recommendations.</p>';
  const canvas = document.getElementById('wave'), ctx = canvas.getContext('2d');
  ctx.clearRect(0,0,900,140); ctx.fillStyle = 'rgba(88,166,255,.25)';
  const dur = state.duration_s;
  state.proposals.forEach(p => ctx.fillRect(p.start_s/dur*900, 0, (p.end_s-p.start_s)/dur*900, 140));
  ctx.strokeStyle = '#3fb950'; ctx.beginPath();
  state.waveform.forEach((v,i) => { const x = i/state.waveform.length*900; ctx.moveTo(x, 70-v*65); ctx.lineTo(x, 70+v*65); });
  ctx.stroke();
  const spec = document.getElementById('spectrum'), sctx = spec.getContext('2d');
  sctx.clearRect(0,0,900,100); sctx.fillStyle = '#58a6ff';
  state.spectrum.forEach((v,i) => { const h = Math.max(0, (v + 90) / 90 * 100); sctx.fillRect(i * 900 / state.spectrum.length, 100 - h, 900 / state.spectrum.length - 2, h); });
}
let dropped = [];
const drop = document.getElementById('drop');
drop.addEventListener('dragover', e => e.preventDefault());
drop.addEventListener('drop', e => { e.preventDefault(); dropped = [...e.dataTransfer.files]; drop.firstChild.textContent = dropped.map(f => f.name).join(', '); });
document.getElementById('import').onclick = async () => {
  if (!document.getElementById('align').checked) { document.getElementById('message').textContent = 'Confirm alignment first.'; return; }
  const files = [];
  for (const f of dropped) {
    const buf = new Uint8Array(await f.arrayBuffer());
    let binary = ''; buf.forEach(b => binary += String.fromCharCode(b));
    files.push({name: f.name, data_b64: btoa(binary)});
  }
  try { state = await api('/api/import', {files}); render(); swap('/audio/before.wav', 'Before'); }
  catch (e) { document.getElementById('message').textContent = e.message; }
};
document.addEventListener('keydown', e => {
  if (e.key === ' ') { e.preventDefault(); player.paused ? player.play() : player.pause(); }
  if (e.key === 'b') swap('/audio/before.wav', 'Before');
  if (e.key === 'a') swap('/audio/after.wav', 'After');
  if (e.key === 'u') act('/api/undo');
});
let liveCtx = null, liveStream = null, liveNodes = [], liveHold = -Infinity, liveTimer = null;
function liveStop(message) {
  liveNodes.forEach(n => { try { n.disconnect(); } catch (e) {} });
  liveNodes = [];
  if (liveStream) liveStream.getTracks().forEach(t => t.stop());
  liveStream = null;
  if (liveCtx) liveCtx.close();
  liveCtx = null;
  clearInterval(liveTimer);
  document.getElementById('live-status').textContent = message || 'Stopped.';
  document.getElementById('live-meter').style.width = '0%';
}
function liveAnalyse(source, label) {
  const analyser = liveCtx.createAnalyser();
  analyser.fftSize = 2048;
  const mute = liveCtx.createGain(); mute.gain.value = 0;
  source.connect(analyser); analyser.connect(mute); mute.connect(liveCtx.destination);
  liveNodes.push(source, analyser, mute);
  const data = new Float32Array(analyser.fftSize);
  const freq = new Uint8Array(analyser.frequencyBinCount);
  document.getElementById('live-status').textContent = 'Monitoring: ' + label + ' (read-only, nothing recorded or sent)';
  liveTimer = setInterval(() => {
    analyser.getFloatTimeDomainData(data);
    let sum = 0, peak = 0, rails = 0;
    data.forEach(v => { sum += v * v; peak = Math.max(peak, Math.abs(v)); if (Math.abs(v) >= 0.999) rails++; });
    const rms = Math.sqrt(sum / data.length);
    const rmsDb = rms > 0 ? 20 * Math.log10(rms) : -Infinity;
    const peakDb = peak > 0 ? 20 * Math.log10(peak) : -Infinity;
    liveHold = Math.max(liveHold, peakDb);
    document.getElementById('live-rms').textContent = isFinite(rmsDb) ? rmsDb.toFixed(1) : '-inf';
    document.getElementById('live-peak').textContent = isFinite(peakDb) ? peakDb.toFixed(1) : '-inf';
    document.getElementById('live-hold').textContent = isFinite(liveHold) ? liveHold.toFixed(1) : '-inf';
    document.getElementById('live-clip').textContent = rails > 2 ? 'CLIPPING (' + rails + ' rail samples)' : 'no clipping';
    document.getElementById('live-meter').style.width = Math.max(0, Math.min(100, (rmsDb + 60) / 60 * 100)) + '%';
    analyser.getByteFrequencyData(freq);
    const canvas = document.getElementById('live-spectrum'), ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, 900, 100); ctx.fillStyle = '#3fb950';
    for (let i = 0; i < 64; i++) {
      const v = freq[Math.floor(Math.pow(i / 64, 2) * freq.length)] / 255;
      ctx.fillRect(i * 900 / 64, 100 - v * 100, 900 / 64 - 2, v * 100);
    }
  }, 100);
}
document.getElementById('live-synthetic').onclick = () => {
  liveStop();
  liveCtx = new (window.AudioContext || window.webkitAudioContext)();
  const osc = liveCtx.createOscillator(); osc.frequency.value = 220;
  const gain = liveCtx.createGain(); gain.gain.value = 0.1;
  osc.connect(gain); osc.start();
  liveAnalyse(gain, 'synthetic demo (220 Hz, silent sink)');
};
document.getElementById('live-mic').onclick = async () => {
  liveStop();
  try {
    const deviceId = document.getElementById('live-device').value;
    liveStream = await navigator.mediaDevices.getUserMedia({audio: deviceId ? {deviceId: {exact: deviceId}} : true});
    liveCtx = new (window.AudioContext || window.webkitAudioContext)();
    const track = liveStream.getAudioTracks()[0];
    track.addEventListener('ended', () => liveStop('Input disconnected. Press Start microphone to recover.'));
    const devices = await navigator.mediaDevices.enumerateDevices();
    document.getElementById('live-device').innerHTML = devices.filter(d => d.kind === 'audioinput')
      .map(d => `<option value="${d.deviceId}">${d.label || 'Microphone'}</option>`).join('');
    liveAnalyse(liveCtx.createMediaStreamSource(liveStream), track.label || 'microphone');
  } catch (e) {
    document.getElementById('live-status').textContent = 'Microphone unavailable: ' + e.message;
  }
};
document.getElementById('live-stop').onclick = () => liveStop();
document.getElementById('live-reset').onclick = () => { liveHold = -Infinity; };
(async () => { state = await api('/api/state'); render(); swap('/audio/before.wav', 'Before'); })();
</script></body></html>
"""


def _spectrum(samples) -> list:
    segment = samples[:48000] if samples.size >= 48000 else samples
    if segment.size == 0:
        return []
    spectrum = np.abs(np.fft.rfft(segment * np.hanning(segment.size)))
    bands = 48
    edges = np.logspace(np.log10(20), np.log10(16000), bands + 1)
    freqs = np.fft.rfftfreq(segment.size, 1 / 48000)
    values = []
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (freqs >= low) & (freqs < high)
        peak = float(np.max(spectrum[mask])) if mask.any() else 0.0
        values.append(round(20 * float(np.log10(peak / segment.size + 1e-12)), 1))
    return values


class Studio:
    """One bundled synthetic session plus its run state."""

    def __init__(self, work_dir: Path):
        self.work_dir = Path(work_dir)
        demo = self.work_dir / "demo"
        if not (demo / "session.json").exists():
            generate(demo, scenario="quiet-vocal", seed=42)
        self.run_dir = self.work_dir / "run"
        if not (self.run_dir / "state.json").exists():
            analyse(demo / "stems", demo / "session.json", self.run_dir)
            render_report(self.run_dir)
        self.export_count = 0

    def state_json(self) -> dict:
        state = _load(self.run_dir)
        preview = _preview(state)
        mixed = preview["source_mixed"]
        buckets = 450
        size = max(1, mixed.size // buckets)
        waveform = [
            round(float(np.max(np.abs(mixed[i * size:(i + 1) * size]))), 4)
            for i in range(buckets) if mixed[i * size:(i + 1) * size].size
        ]
        return {
            "revision": state["revision"],
            "disabled": state["disabled"],
            "duration_s": state["duration_s"],
            "channels": [
                {
                    "id": c["id"], "role": c["role"],
                    "rms": c["overall"]["rms_dbfs"], "peak": c["overall"]["peak_dbfs"],
                    "reference": c["reference_rms_dbfs"],
                }
                for c in state["channels"]
            ],
            "proposals": [
                {key: p[key] for key in ("id", "channel", "start_s", "end_s", "proposed_delta_db", "status", "reason")}
                for p in state["proposals"]
            ],
            "waveform": waveform,
            "spectrum": _spectrum(mixed),
        }

    def audio_bytes(self, which: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "export"
            export_run(self.run_dir, out)
            return (out / f"{which}.wav").read_bytes()

    def import_stems(self, files: list) -> dict:
        import base64

        from .manifest import init_manifest

        stems = self.work_dir / "imported-stems"
        stems.mkdir(parents=True, exist_ok=True)
        for entry in files:
            name = Path(entry["name"]).name
            if not name.lower().endswith(".wav"):
                raise StateError(f"only WAV stems are supported: {name}")
            (stems / name).write_bytes(base64.b64decode(entry["data_b64"]))
        manifest_path = self.work_dir / "imported-session.json"
        if manifest_path.exists():
            manifest_path.unlink()
        manifest = init_manifest(stems, manifest_path)
        manifest["alignment_confirmed"] = True
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        self.run_dir = self.work_dir / "imported-run"
        analyse(stems, manifest_path, self.run_dir)
        render_report(self.run_dir)
        return self.state_json()

    def export(self) -> dict:
        self.export_count += 1
        out = self.work_dir / f"export-{self.export_count}"
        return export_run(self.run_dir, out)


def make_handler(studio: Studio, token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body, content_type="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            range_header = self.headers.get("Range", "")
            if content_type == "audio/wav" and range_header.startswith("bytes="):
                try:
                    start_s, _, end_s = range_header[6:].partition("-")
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else len(body) - 1
                    end = min(end, len(body) - 1)
                    chunk = body[start:end + 1]
                    self.send_response(206)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
                except ValueError:
                    pass
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            if content_type == "audio/wav":
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self, query) -> bool:
            return secrets.compare_digest(parse_qs(query).get("token", [""])[0], token)

        def do_GET(self):
            parsed = urlparse(self.path)
            if not self._authorized(parsed.query):
                return self._send(403, {"error": "invalid session token"})
            try:
                if parsed.path == "/":
                    return self._send(200, PAGE, "text/html; charset=utf-8")
                if parsed.path == "/api/state":
                    return self._send(200, studio.state_json())
                if parsed.path in ("/audio/before.wav", "/audio/after.wav"):
                    return self._send(200, studio.audio_bytes(parsed.path.split("/")[-1][:-4]), "audio/wav")
                return self._send(404, {"error": "not found"})
            except (StateError, ValueError) as exc:
                return self._send(400, {"error": str(exc)})

        def do_POST(self):
            parsed = urlparse(self.path)
            if not self._authorized(parsed.query):
                return self._send(403, {"error": "invalid session token"})
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            try:
                if parsed.path == "/api/approve":
                    approve(studio.run_dir, body["id"], expected_revision=body.get("revision"))
                elif parsed.path == "/api/reject":
                    reject(studio.run_dir, body["id"])
                elif parsed.path == "/api/undo":
                    undo(studio.run_dir)
                elif parsed.path == "/api/disable":
                    set_disabled(studio.run_dir, bool(body.get("disabled")))
                elif parsed.path == "/api/import":
                    return self._send(200, studio.import_stems(body.get("files", [])))
                elif parsed.path == "/api/export":
                    return self._send(200, studio.export())
                else:
                    return self._send(404, {"error": "not found"})
                render_report(studio.run_dir)
                return self._send(200, studio.state_json())
            except (StateError, ValueError, KeyError) as exc:
                return self._send(400, {"error": str(exc)})

    return Handler


def serve(work_dir: Path, port: int = 8765) -> None:
    studio = Studio(work_dir)
    token = secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(studio, token))
    print(f"FaderSift Studio: http://127.0.0.1:{port}/?token={token}")
    print("Loopback only. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
