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
<main><section class="card"><h2>Waveform (edited interval highlighted)</h2>
<canvas id="wave" width="900" height="140"></canvas><h2>Channels</h2><div id="strips"></div></section>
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
}
(async () => { state = await api('/api/state'); render(); swap('/audio/before.wav', 'Before'); })();
</script></body></html>
"""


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
        }

    def audio_bytes(self, which: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "export"
            export_run(self.run_dir, out)
            return (out / f"{which}.wav").read_bytes()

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
            self.send_response(code)
            self.send_header("Content-Type", content_type)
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
