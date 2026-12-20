"""Export the committed virtual mix as playable before/after WAVs.

Read-only with respect to the run: export never changes the revision
or decision history, and only committed virtual gains are rendered.
Pending, rejected, stale and undone proposals never leak into audio.
"""

from __future__ import annotations

import html
import json
import math
import shutil
import tempfile
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE, peak_dbfs, read_wav, sha256_file, write_wav
from .session import PEAK_CEILING_DBFS
from .state import StateError, _check_source_hashes, _load, _preview, _writer_lock


def _validate_mix(name: str, samples: np.ndarray) -> float | None:
    if not np.all(np.isfinite(samples)):
        raise StateError(f"{name} mix contains non-finite samples; export refused")
    peak = peak_dbfs(samples)
    if peak is not None and peak > PEAK_CEILING_DBFS:
        raise StateError(
            f"{name} mix peak {peak:.2f} dBFS exceeds the {PEAK_CEILING_DBFS} dBFS ceiling; "
            "export refused rather than silently clipping or normalizing"
        )
    return peak


def _listen_html(comparison: dict) -> str:
    intervals = comparison["approved_intervals"]
    interval_text = "; ".join(
        f"{html.escape(str(i['channel']))} {i['start_s']:.2f}-{i['end_s']:.2f}s {i['delta_db']:+.1f} dB"
        for i in intervals
    ) or "no approved edits at this revision"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Listen - revision {comparison['revision']}</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;background:#101418;color:#e8edf2}}
button{{font-size:1rem;padding:.5rem 1rem;margin-right:.5rem}}</style></head><body>
<h1>Before / after listening comparison</h1>
<p>Revision {comparison['revision']} - edited interval: {interval_text}</p>
<p>Current position: <span id="pos">0.00</span>s</p>
<audio id="player" controls preload="metadata" src="before.wav"></audio>
<p><button id="before" type="button">Before</button>
<button id="after" type="button">After</button></p>
<p>Fallback: <a href="before.wav" download>download before.wav</a> -
<a href="after.wav" download>download after.wav</a></p>
<script>
const player = document.getElementById('player');
const pos = document.getElementById('pos');
player.addEventListener('timeupdate', () => {{ pos.textContent = player.currentTime.toFixed(2); }});
function swap(src) {{
  const t = player.currentTime;
  const wasPlaying = !player.paused;
  player.src = src;
  player.addEventListener('loadedmetadata', () => {{
    player.currentTime = t;
    if (wasPlaying) player.play();
  }}, {{ once: true }});
}}
document.getElementById('before').addEventListener('click', () => swap('before.wav'));
document.getElementById('after').addEventListener('click', () => swap('after.wav'));
</script>
</body></html>
"""


def export_run(run_dir: Path, out_dir: Path) -> dict:
    run_dir = Path(run_dir)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise StateError(f"export destination already exists: {out_dir}")
    state = _load(run_dir)
    resolved_out = out_dir.resolve()
    for protected in (Path(state["stems_dir"]).resolve(), run_dir.resolve()):
        if resolved_out == protected or protected in resolved_out.parents:
            raise StateError("export destination must not be inside the source or run directory")
    with _writer_lock(run_dir):
        state = _load(run_dir)
        problem = _check_source_hashes(state)
        if problem:
            raise StateError(problem)
        preview = _preview(state)
        before = preview["source_mixed"]
        after = preview["mixed"]
        peak_before = _validate_mix("before", before)
        peak_after = _validate_mix("after", after)
        comparison = {
            "run_id": state["run_id"],
            "revision": state["revision"],
            "sample_rate": SAMPLE_RATE,
            "sample_count": int(before.size),
            "source_hashes": {c["id"]: c["sha256"] for c in state["channels"]},
            "approved_intervals": [
                {
                    "channel": g["channel"],
                    "start_s": g["start_s"],
                    "end_s": g["end_s"],
                    "delta_db": g["delta_db"],
                }
                for g in state["virtual_gains"]
            ],
            "peak_before_dbfs": None if peak_before is None else round(peak_before, 3),
            "peak_after_dbfs": None if peak_after is None else round(peak_after, 3),
        }
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".fadersift-export-", dir=str(out_dir.parent)))
        try:
            write_wav(staging / "before.wav", before)
            write_wav(staging / "after.wav", after)
            for name, expected in (("before.wav", before), ("after.wav", after)):
                decoded = read_wav(staging / name)
                if decoded.size != expected.size:
                    raise StateError(f"{name} length mismatch after writing; export refused")
                step = 1.0 / 32768.0
                if float(np.max(np.abs(decoded - expected))) > step:
                    raise StateError(f"{name} does not match the rendered mix within one PCM step")
            comparison["output_hashes"] = {
                name: sha256_file(staging / name) for name in ("before.wav", "after.wav")
            }
            (staging / "comparison.json").write_text(
                json.dumps(comparison, indent=2) + "\n", encoding="utf-8"
            )
            (staging / "listen.html").write_text(_listen_html(comparison), encoding="utf-8")
            staging.replace(out_dir)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return comparison
