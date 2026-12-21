"""Local dashboard: loopback-only web UI over the existing state layer.

Python remains the single implementation of analysis and approvals.
The server binds 127.0.0.1, requires an unpredictable session token,
and never serves arbitrary file paths.
"""

from __future__ import annotations

import json
from threading import RLock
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

from .state import _check_source_hashes

STATIC = Path(__file__).with_name("static")
PAGE = (STATIC / "studio.html").read_text(encoding="utf-8")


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
        self.lock = RLock()
        self.project = secrets.token_hex(8)

    def check(self, data):
        revision = _load(self.run_dir)["revision"]
        if (data.get("project", self.project) != self.project
                or int(data.get("revision", revision)) != revision):
            raise StateError("Project or revision changed. Reload Studio.")

    def buffers(self):
        """Channel-major pairs of original/approved float32 PCM at 48 kHz."""
        state = _load(self.run_dir)
        error = _check_source_hashes(state)
        if error:
            raise StateError(error)
        mix = _preview(state)
        return b"".join(mix[side][ch["id"]].astype("<f4").tobytes()
                        for ch in state["channels"] for side in ("source", "channels"))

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
            "project": self.project,
            "session": ("Night Transit" if state.get("session_id") == "Night Transit"
                        else "Synthetic demo" if self.run_dir.name == "run" else "Imported stems"),
            "samples": int(mixed.size),
            "warnings": state.get("warnings", []),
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

        if not files or len(files) > 16:
            raise StateError("Choose 1–16 WAV stems")
        root = Path(tempfile.mkdtemp(dir=self.work_dir, prefix="session-"))
        stems = root / "stems"
        refs = {}
        stems.mkdir(parents=True, exist_ok=True)
        for entry in files:
            name = Path(entry["name"]).name
            if not name.lower().endswith(".wav"):
                raise StateError(f"only WAV stems are supported: {name}")
            name = name[:-4] + ".wav"
            if (stems / name).exists():
                raise StateError("Duplicate filename")
            (stems / name).write_bytes(base64.b64decode(entry["data_b64"], validate=True))
            if entry.get("reference") is not None:
                ref = float(entry["reference"])
                if not -90 <= ref <= 0:
                    raise StateError("Invalid reference")
                refs[name] = ref
        manifest_path = root / "session.json"
        if manifest_path.exists():
            manifest_path.unlink()
        manifest = init_manifest(stems, manifest_path)
        for channel in manifest["channels"]:
            if channel["file"] in refs:
                channel["reference_rms_dbfs"] = refs[channel["file"]]
        manifest["alignment_confirmed"] = True
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        new_run = root / "analysis"
        analyse(stems, manifest_path, new_run)
        render_report(new_run)
        self.run_dir = new_run
        self.project = secrets.token_hex(8)
        return self.state_json()

    def night_demo(self):
        from .night import night_transit

        root = Path(tempfile.mkdtemp(dir=self.work_dir, prefix="night-"))
        night_transit(root)
        run = root / "analysis"
        analyse(root / "stems", root / "session.json", run)
        render_report(run)
        self.run_dir = run
        self.project = secrets.token_hex(8)
        return self.state_json()

    def mixer_preview(self, proposal_id: str, profile: str = "wing") -> dict:
        """Dry-run OSC packet for an approved proposal. Never sends."""
        from .osc import MixerLink, db_to_fader, encode, fader_address

        state = _load(self.run_dir)
        proposal = next((p for p in state["proposals"] if p["id"] == proposal_id), None)
        if proposal is None:
            raise StateError(f"unknown proposal: {proposal_id}")
        if proposal["status"] != "approved":
            raise StateError("only approved proposals can be previewed for a mixer")
        channels = [c["id"] for c in state["channels"]]
        channel = channels.index(proposal["channel"]) + 1
        link = MixerLink(profile=profile, dry_run=True)
        record = link.set_fader_db(channel, 0.0, proposal["proposed_delta_db"])
        packet = encode(record["address"], db_to_fader(proposal["proposed_delta_db"], profile))
        return {**record, "profile": profile, "packet_hex": packet.hex(),
                "note": "dry-run only, nothing was sent to a mixer"}

    def export(self) -> dict:
        self.export_count += 1
        out = self.work_dir / f"export-{self.export_count}"
        while out.exists():
            self.export_count += 1
            out = self.work_dir / f"export-{self.export_count}"
        return {**export_run(self.run_dir, out), "folder": out.name}


def make_handler(studio: Studio, token: str):
    class Handler(BaseHTTPRequestHandler):
        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                pass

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
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Type", content_type)
            if content_type == "audio/wav":
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self, query) -> bool:
            return secrets.compare_digest(parse_qs(query).get("token", [""])[0], token)

        def do_GET(self):
            with studio.lock:
                self.read_resource()

        def read_resource(self):
            parsed = urlparse(self.path)
            if not self._authorized(parsed.query):
                return self._send(403, {"error": "invalid session token"})
            try:
                if parsed.path in ("/studio.js", "/meter.js", "/live.js"):
                    return self._send(200, (STATIC / parsed.path[1:]).read_bytes(), "text/javascript")
                if parsed.path == "/api/buffers":
                    studio.check({k: v[0] for k, v in parse_qs(parsed.query).items()})
                    return self._send(200, studio.buffers(), "application/octet-stream")
                if parsed.path == "/":
                    return self._send(200, PAGE.replace("__SESSION__", token), "text/html; charset=utf-8")
                if parsed.path == "/api/state":
                    return self._send(200, studio.state_json())
                if parsed.path in ("/audio/before.wav", "/audio/after.wav"):
                    return self._send(200, studio.audio_bytes(parsed.path.split("/")[-1][:-4]), "audio/wav")
                return self._send(404, {"error": "not found"})
            except (StateError, ValueError) as exc:
                return self._send(400, {"error": str(exc)})

        def do_POST(self):
            with studio.lock:
                self.write_action()

        def write_action(self):
            parsed = urlparse(self.path)
            if not self._authorized(parsed.query):
                return self._send(403, {"error": "invalid session token"})
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= 48 * 1024 * 1024:
                return self._send(413, {"error": "Import exceeds Studio size limit"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                studio.check(body)
                if parsed.path == "/api/night":
                    return self._send(200, studio.night_demo())
                if parsed.path == "/api/approve":
                    approve(studio.run_dir, body["id"], expected_revision=body.get("revision"))
                elif parsed.path == "/api/reject":
                    reject(studio.run_dir, body["id"])
                elif parsed.path == "/api/undo":
                    undo(studio.run_dir)
                elif parsed.path == "/api/disable":
                    set_disabled(studio.run_dir, bool(body.get("disabled")))
                elif parsed.path == "/api/import":
                    if body.get("aligned") is not True:
                        raise StateError("Confirm alignment first")
                    return self._send(200, studio.import_stems(body.get("files", [])))
                elif parsed.path == "/api/mixer-preview":
                    return self._send(200, studio.mixer_preview(body.get("id", ""), body.get("profile", "wing")))
                elif parsed.path == "/api/export":
                    return self._send(200, studio.export())
                else:
                    return self._send(404, {"error": "not found"})
                render_report(studio.run_dir)
                return self._send(200, studio.state_json())
            except (StateError, ValueError, KeyError, OSError, TypeError) as exc:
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
