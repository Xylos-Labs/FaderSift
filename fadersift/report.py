"""Self-contained, read-only HTML report derived from committed state.

Comparison first (source versus virtual preview, with the verification
window labelled), then whole-track source meters. All user-controlled
text is escaped. No external assets; the file opens offline.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from .audio import peak_dbfs, rms_dbfs, window_slice
from .state import _preview


def _fmt(value) -> str:
    if value is None:
        return "silence"
    if abs(value) < 0.005:
        value = 0.0
    return f"{value:.2f}"


def _comparison(state: dict) -> str:
    if not state["proposals"]:
        return ""
    proposal = state["proposals"][0]
    try:
        preview = _preview(state)
    except Exception as exc:  # stems moved; report must still render
        return f"<h2>Comparison</h2><p>Preview unavailable: {html.escape(str(exc))}</p>"
    start, end = proposal["start_s"], proposal["end_s"]
    if end - start >= 4.0:
        verify_start, verify_end = start + 2.0, start + 4.0
    else:
        verify_start, verify_end = start, end
    channel = proposal["channel"]
    source_rms = rms_dbfs(window_slice(preview["source"][channel], verify_start, verify_end))
    preview_rms = rms_dbfs(window_slice(preview["channels"][channel], verify_start, verify_end))
    reference = proposal["reference_rms_dbfs"]

    def shortfall(value):
        return None if value is None else max(reference - value, 0.0)

    def excess(value):
        return None if value is None else max(value - reference, 0.0)

    def correction(value):
        return None if value is None else reference - value

    status = proposal["status"]
    preview_label = {
        "approved": "Virtual preview (approved)",
        "pending": "Virtual preview (current, proposal not yet approved)",
        "undone": "Virtual preview (after undo)",
        "rejected": "Virtual preview (proposal rejected)",
        "invalidated": "Virtual preview (proposal invalidated)",
    }.get(status, "Virtual preview")
    return f"""
<h2>Comparison: {html.escape(channel)} {proposal['proposed_delta_db']:+.1f} dB over {start:.2f}-{end:.2f} s ({html.escape(status)})</h2>
<p class="note">Edit interval {start:.2f}-{end:.2f} s (samples {proposal.get('start_sample')} to {proposal.get('end_sample')}, start inclusive, end exclusive).
Verification window {verify_start:.2f}-{verify_end:.2f} s inside the edit interval.
The step stopped at {proposal['proposed_delta_db']:+.1f} dB because of the step limit; another step needs a new analysis and approval.</p>
<table><tr><th>Measure</th><th>Source</th><th>{html.escape(preview_label)}</th></tr>
<tr><td>RMS over {verify_start:.2f}-{verify_end:.2f} s</td><td>{_fmt(source_rms)} dBFS</td><td>{_fmt(preview_rms)} dBFS</td></tr>
<tr><td>Reference</td><td>{reference:.1f} dBFS</td><td>{reference:.1f} dBFS</td></tr>
<tr><td>Excess above reference</td><td>{_fmt(excess(source_rms))} dB</td><td>{_fmt(excess(preview_rms))} dB</td></tr>
<tr><td>Shortfall below reference</td><td>{_fmt(shortfall(source_rms))} dB</td><td>{_fmt(shortfall(preview_rms))} dB</td></tr>
<tr><td>Correction to target (signed)</td><td>{_fmt(correction(source_rms))} dB</td><td>{_fmt(correction(preview_rms))} dB</td></tr>
<tr><td>Channel peak, whole track</td><td>{_fmt(peak_dbfs(preview['source'][channel]))} dBFS</td><td>{_fmt(peak_dbfs(preview['channels'][channel]))} dBFS</td></tr>
<tr><td>Summed peak, whole track</td><td>{_fmt(peak_dbfs(preview['source_mixed']))} dBFS</td><td>{_fmt(peak_dbfs(preview['mixed']))} dBFS</td></tr>
</table>"""


def render_report(run_dir: Path) -> Path:
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    events = state.get("events", [])
    rows = []
    for channel in state["channels"]:
        overall = channel["overall"]
        bands = channel["bands_dbfs"]
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(channel['id']))}</td>"
            f"<td>{html.escape(str(channel['role']))}</td>"
            f"<td>{html.escape(str(channel['file']))}</td>"
            f"<td>{_fmt(overall['rms_dbfs'])}</td>"
            f"<td>{_fmt(overall['peak_dbfs'])}</td>"
            f"<td>{overall['clipped_samples']}</td>"
            f"<td>{_fmt(bands['low_20_250'])} / {_fmt(bands['mid_250_4000'])} / {_fmt(bands['high_4000_16000'])}</td>"
            f"<td>{html.escape(str(channel['sha256'])[:12])}</td>"
            "</tr>"
        )
    proposals = []
    for proposal in state["proposals"]:
        windows = proposal.get("evidence_windows", [])
        fully = sum(1 for w in windows if w["boundary"] == "fully_inside")
        proposals.append(
            "<li>"
            f"<strong>{html.escape(proposal['id'])}</strong> "
            f"{html.escape(proposal['channel'])} {proposal['start_s']:.2f}s to {proposal['end_s']:.2f}s: "
            f"{proposal['proposed_delta_db']:+.1f} dB ({html.escape(proposal['status'])}). "
            f"{html.escape(proposal['evidence'])}. {html.escape(proposal['reason'])}. "
            f"Contributing windows stored: {len(windows)} ({fully} fully inside, {len(windows) - fully} boundary)."
            "</li>"
        )
    abstentions = "".join(
        f"<li>{html.escape(item['channel'])} [{html.escape(item.get('category', 'unknown'))}]: {html.escape(item['reason'])}</li>"
        for item in state["abstentions"]
    )
    history = "".join(
        f"<li>#{item['sequence']} {html.escape(item.get('decision', item.get('action', '')))}"
        f"{' ' + html.escape(str(item.get('proposal'))) if item.get('proposal') else ''}"
        f" (revision {item.get('revision_before')} to {item.get('revision_after')})</li>"
        for item in events
    )
    warnings_html = "".join(
        f"<li>{html.escape(w['channel'])} [{html.escape(w['class'])}/{html.escape(w['status'])}] "
        f"{w['start_s']:.2f}-{w['end_s']:.2f}s: {html.escape(w['reason'])}</li>"
        for w in state.get("warnings", [])
    )
    config = state["config"]
    document = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>SONORA run {html.escape(state['run_id'])}</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;background:#101418;color:#e8edf2}}
table{{border-collapse:collapse;margin-bottom:1rem}}td,th{{border:1px solid #3a4552;padding:.4rem .6rem;text-align:left}}
h1{{font-size:1.4rem}}.note{{color:#9fb0c0}}</style></head><body>
<h1>SONORA (working name) - analysis report</h1>
<p class="note">Run {html.escape(state['run_id'])}, revision {state['revision']}, session {html.escape(str(state.get('session_id')))},
assistant {'disabled' if state.get('disabled') else 'enabled'}.
Config: window {config['window_s']} s, hop {config['hop_s']} s, threshold {config['deviation_threshold_db']} dB,
persistent windows {config['persistent_windows']}, max step {config['max_step_db']} dB, peak ceiling {config['peak_ceiling_dbfs']} dBFS.
Levels are file levels in dBFS. They do not infer audience sound pressure.
Source files are never modified; approved changes apply to a virtual copy only.</p>
{_comparison(state)}
<h2>Channels - whole-track source measurements</h2>
<p class="note">Whole-track RMS covers the full file and differs from selected-window RMS above. Bands: low 20-250 Hz, mid 250-4000 Hz, high 4000-16000 Hz.</p>
<table><tr><th>Channel</th><th>Role</th><th>File</th><th>Whole-track RMS dBFS</th><th>Whole-track peak dBFS</th><th>Clipped samples</th><th>Bands low/mid/high dBFS</th><th>Source SHA-256</th></tr>
{''.join(rows)}</table>
<h2>Proposals</h2><ul>{''.join(proposals) or '<li>None</li>'}</ul>
<h2>Warnings (never approvable)</h2><ul>{warnings_html or '<li>None</li>'}</ul>
<p class="note">{"Tempo unavailable" if state.get('tempo', {}).get('bpm') is None else "Tempo: " + html.escape(str(state['tempo']['bpm'])) + " BPM from " + html.escape(str(state['tempo'].get('source')))}.</p>
<h2>Abstentions</h2><ul>{abstentions or '<li>None</li>'}</ul>
<h2>Decision history</h2><ul>{history or '<li>No decisions yet</li>'}</ul>
</body></html>
"""
    out = run_dir / "report.html"
    out.write_text(document, encoding="utf-8")
    return out
