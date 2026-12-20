"""Session loading, analysis windows and bounded gain proposals.

First balance rule (provisional): three consecutive active 2-second
windows (0.5-second hop) deviating more than 2 dB in the same
direction from the engineer's reference produce one proposal, bounded
to a 3 dB step. Silence, protected intervals, missing references and
suspected source clipping cause abstention, with the reason recorded.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import uuid
from pathlib import Path

import numpy as np

from . import __version__
from .detectors import run_detectors
from .audio import SAMPLE_RATE, AudioError, band_energy_db, measure, read_wav, rms_dbfs, sha256_file, window_slice

WINDOW_S = 2.0
HOP_S = 0.5
DEVIATION_THRESHOLD_DB = 2.0
PERSISTENT_WINDOWS = 3
MAX_STEP_DB = 3.0
MAX_CUMULATIVE_DB = 6.0
PEAK_CEILING_DBFS = -1.0


class SessionError(ValueError):
    pass


def load_session(stems_dir: Path, manifest_path: Path) -> dict:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SessionError(f"cannot read manifest {manifest_path}: {exc}") from exc
    channels = manifest.get("channels")
    if not isinstance(channels, list) or not channels:
        raise SessionError("manifest must list at least one channel")
    loaded = []
    lengths = set()
    for entry in channels:
        for key in ("id", "file", "role"):
            if key not in entry:
                raise SessionError(f"channel entry missing '{key}': {entry}")
        path = stems_dir / entry["file"]
        try:
            samples = read_wav(path)
        except AudioError as exc:
            raise SessionError(str(exc)) from exc
        lengths.add(samples.size)
        loaded.append({**entry, "path": path, "samples": samples, "sha256": sha256_file(path)})
    if len(lengths) != 1:
        raise SessionError(f"stems must have equal sample counts, got {sorted(lengths)}")
    if not manifest.get("alignment_confirmed"):
        raise SessionError(
            "alignment is not confirmed in the manifest; equal duration alone "
            "cannot establish that stems share a start"
        )
    return {"manifest": manifest, "channels": loaded, "samples": lengths.pop()}


def _protected(channel: dict, start: float, end: float) -> bool:
    for interval in channel.get("protected_intervals", []):
        if start < float(interval[1]) and end > float(interval[0]):
            return True
    return False


def _windows(channel: dict, duration_s: float) -> list[dict]:
    reference = channel.get("reference_rms_dbfs")
    windows = []
    start = 0.0
    while start + WINDOW_S <= duration_s + 1e-9:
        end = start + WINDOW_S
        segment = window_slice(channel["samples"], start, end)
        stats = measure(segment)
        deviation = None
        if reference is not None and stats["rms_dbfs"] is not None:
            deviation = round(stats["rms_dbfs"] - float(reference), 3)
        windows.append(
            {
                "start_s": round(start, 3),
                "end_s": round(end, 3),
                "rms_dbfs": stats["rms_dbfs"],
                "peak_dbfs": stats["peak_dbfs"],
                "silence": stats["silence"],
                "clipped_samples": stats["clipped_samples"],
                "deviation_db": deviation,
                "protected": _protected(channel, start, end),
            }
        )
        start += HOP_S
    return windows


def _refine_interval(channel: dict, approx_start: float, approx_end: float, sign: int) -> tuple[float, float]:
    """Localise region edges with 0.25 s sub-windows so proposals do not
    spill onto healthy audio either side of a fault."""
    reference = float(channel["reference_rms_dbfs"])
    step = 0.25
    duration = channel["samples"].size / SAMPLE_RATE

    def deviating(start: float) -> bool:
        segment = window_slice(channel["samples"], start, start + step)
        rms = rms_dbfs(segment)
        if rms is None:
            return False
        return sign * (rms - reference) > DEVIATION_THRESHOLD_DB

    start = approx_start
    while start - step >= 0 and deviating(start - step):
        start -= step
    while start + step < approx_end and not deviating(start):
        start += step
    end = approx_end
    while end + step <= duration and deviating(end):
        end += step
    while end - step > start and not deviating(end - step):
        end -= step
    return round(start, 3), round(end, 3)


def _proposals_for(channel: dict, windows: list[dict], persistent: int = PERSISTENT_WINDOWS) -> tuple[list[dict], list[dict]]:
    proposals: list[dict] = []
    abstentions: list[dict] = []
    if channel.get("reference_rms_dbfs") is None:
        abstentions.append({"channel": channel["id"], "category": "no_reference", "reason": "no active-level reference; measurements only"})
        return proposals, abstentions
    active = [w for w in windows if not w["silence"]]
    if not active:
        abstentions.append(
            {"channel": channel["id"], "category": "silent", "reason": "no active windows; lacks active vocal evidence" if channel["role"] == "vocal" else "no active windows; no evidence for balance advice"}
        )
        return proposals, abstentions
    run: list[dict] = []
    runs: list[list[dict]] = []
    for window in windows:
        deviation = window["deviation_db"]
        eligible = (
            deviation is not None
            and abs(deviation) > DEVIATION_THRESHOLD_DB
            and not window["silence"]
            and not window["protected"]
            and window["clipped_samples"] == 0
        )
        if eligible and (not run or (deviation > 0) == (run[-1]["deviation_db"] > 0)):
            run.append(window)
        else:
            if len(run) >= persistent:
                runs.append(run)
            run = [window] if eligible else []
    if len(run) >= persistent:
        runs.append(run)
    if channel.get("protected_intervals") and not runs:
        abstentions.append({"channel": channel["id"], "category": "protected", "reason": "protected by engineer: deviation falls in a protected interval; left unchanged"})
    if not runs and not channel.get("protected_intervals"):
        abstentions.append({"channel": channel["id"], "category": "within_tolerance", "reason": "within tolerance: no persistent deviation beyond threshold"})
    for group in runs:
        deviations = [w["deviation_db"] for w in group]
        median_deviation = float(np.median(deviations))
        sign = 1 if median_deviation > 0 else -1
        start, end = _refine_interval(channel, group[0]["start_s"], group[-1]["end_s"], sign)
        delta = max(-MAX_STEP_DB, min(MAX_STEP_DB, -median_deviation))
        evidence_windows = [
            {
                "start_s": w["start_s"],
                "end_s": w["end_s"],
                "start_sample": int(round(w["start_s"] * SAMPLE_RATE)),
                "end_sample": int(round(w["end_s"] * SAMPLE_RATE)),
                "active": not w["silence"],
                "deviation_db": w["deviation_db"],
                "boundary": "fully_inside" if w["start_s"] >= start and w["end_s"] <= end else "partial_overlap",
            }
            for w in group
        ]
        fully_inside = sum(1 for w in evidence_windows if w["boundary"] == "fully_inside")
        proposals.append(
            {
                "id": f"{channel['id']}-{len(proposals) + 1}",
                "channel": channel["id"],
                "role": channel["role"],
                "start_s": start,
                "end_s": end,
                "start_sample": int(round(start * SAMPLE_RATE)),
                "end_sample": int(round(end * SAMPLE_RATE)),
                "evidence_windows": evidence_windows,
                "evidence_span_s": [group[0]["start_s"], group[-1]["end_s"]],
                "window_config": {"window_s": WINDOW_S, "hop_s": HOP_S, "boundary_rule": "windows overlapping the fault may contribute if deviation exceeds threshold; edit interval is refined with 0.25 s sub-windows"},
                "reference_rms_dbfs": float(channel["reference_rms_dbfs"]),
                "measured_deviation_db": round(median_deviation, 3),
                "proposed_delta_db": round(delta, 3),
                "evidence": (
                    f"{len(group)} contributing windows ({fully_inside} fully inside the edit interval, "
                    f"{len(group) - fully_inside} boundary windows partially overlapping), "
                    f"{'below' if sign < 0 else 'above'} target by more than {DEVIATION_THRESHOLD_DB} dB; "
                    f"evidence span {group[0]['start_s']:.2f}-{group[-1]['end_s']:.2f}s, edit span {start:.2f}-{end:.2f}s"
                ),
                "reason": (
                    f"persistent deviation of {median_deviation:.1f} dB; step limited to "
                    f"{MAX_STEP_DB:.0f} dB, remaining error stays for a later analysis"
                ),
                "status": "pending",
            }
        )
    return proposals, abstentions


def analyse(stems_dir: Path, manifest_path: Path, out_dir: Path) -> dict:
    session = load_session(stems_dir, manifest_path)
    duration_s = session["samples"] / SAMPLE_RATE
    run_id = uuid.uuid4().hex[:12]
    channels_out = []
    proposals: list[dict] = []
    abstentions: list[dict] = []
    for channel in session["channels"]:
        windows = _windows(channel, duration_s)
        channel_proposals, channel_abstentions = _proposals_for(channel, windows)
        proposals.extend(channel_proposals)
        abstentions.extend(channel_abstentions)
        channels_out.append(
            {
                "id": channel["id"],
                "role": channel["role"],
                "file": channel["file"],
                "sha256": channel["sha256"],
                "reference_rms_dbfs": channel.get("reference_rms_dbfs"),
                "overall": measure(channel["samples"]),
                "bands_dbfs": band_energy_db(channel["samples"]),
                "windows": windows,
            }
        )
    warnings, tempo = run_detectors(session["channels"])
    result = {
        "warnings": warnings,
        "tempo": tempo,
        "run_id": run_id,
        "revision": 0,
        "software": {"fadersift": __version__, "python": sys.version.split()[0], "platform": platform.platform()},
        "config": {
            "window_s": WINDOW_S,
            "hop_s": HOP_S,
            "deviation_threshold_db": DEVIATION_THRESHOLD_DB,
            "persistent_windows": PERSISTENT_WINDOWS,
            "max_step_db": MAX_STEP_DB,
            "max_cumulative_db": MAX_CUMULATIVE_DB,
            "peak_ceiling_dbfs": PEAK_CEILING_DBFS,
        },
        "session_id": session["manifest"].get("session_id"),
        "duration_s": duration_s,
        "stems_dir": str(stems_dir),
        "manifest": str(manifest_path),
        "channels": channels_out,
        "proposals": proposals,
        "abstentions": abstentions,
        "virtual_gains": [],
        "disabled": False,
        "events": [],
    }
    result["config_hash"] = hashlib.sha256(json.dumps(result["config"], sort_keys=True).encode()).hexdigest()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "analysis.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (out_dir / "state.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (out_dir / "decisions.json").write_text("[]\n", encoding="utf-8")
    return result
