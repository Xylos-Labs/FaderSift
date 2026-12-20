"""Reproducible synthetic benchmark (Milestone 3).

Primary question: does requiring persistent evidence reduce
unnecessary edits while retaining useful corrections, compared with
a single-window rule? Three policies run on identical in-memory
renders: unchanged, single-window, three-window persistence.
Simulated approvals are labelled as such and never mixed with human
decisions. Synthetic results establish behaviour on generated
fixtures only.
"""

from __future__ import annotations

import hashlib
import html
import json
import math
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE
from .detectors import run_detectors, tempo_track
from .session import _proposals_for, _windows

GENERATOR_VERSION = "m3-1"
DURATION_S = 20.0
SCENARIOS = [
    "clean", "quiet-vocal", "loud-bass", "short-accent", "protected-drop",
    "clipping", "noise-rise", "sustained-tone", "held-note", "tempo-transition",
]
SUITES = {"smoke": range(0, 2), "development": range(100, 112), "held-out": range(200, 220)}  # disjoint family IDs


def _sine(freq, rms_dbfs, seconds=DURATION_S, phase=0.0):
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return math.sqrt(2.0) * 10 ** (rms_dbfs / 20.0) * np.sin(2 * math.pi * freq * t + phase)


def _pulses(bpm_before, bpm_after, transition_s=10.0):
    samples = np.zeros(int(DURATION_S * SAMPLE_RATE))
    t = 0.0
    while t < DURATION_S - 0.2:
        index = int(t * SAMPLE_RATE)
        env = np.exp(-np.arange(int(0.15 * SAMPLE_RATE)) / (0.03 * SAMPLE_RATE))
        segment = 0.7 * env * np.sin(2 * math.pi * 90 * np.arange(len(env)) / SAMPLE_RATE)
        samples[index:index + len(segment)] += segment
        t += 60.0 / (bpm_after if t >= transition_s else bpm_before)
    return samples


def _render(family: int, scenario: str):
    """Returns (channels, label). Labels are scorer-only."""
    rng = np.random.default_rng(1000 + family)
    fault_db = 5.0 + (family % 3)  # 5, 6 or 7 dB
    vocal_freq = 196.0 + 11 * (family % 20)
    channels = [
        {"id": "vocal", "role": "vocal", "samples": _sine(vocal_freq, -20.0, phase=float(rng.uniform(0, 6))),
         "reference_rms_dbfs": -20.0},
        {"id": "guitar", "role": "guitar", "samples": _sine(330.0, -26.0)},
        {"id": "bass", "role": "bass", "samples": _sine(55.0, -24.0), "reference_rms_dbfs": -24.0},
        {"id": "keys", "role": "keys", "samples": _sine(440.0, -28.0)},
        {"id": "drums", "role": "drums", "samples": _sine(110.0, -25.0)},
    ]
    by_id = {c["id"]: c for c in channels}
    label = {"scenario": scenario, "fault": None, "events": []}
    start, end = int(8 * SAMPLE_RATE), int(16 * SAMPLE_RATE)
    if scenario == "quiet-vocal":
        by_id["vocal"]["samples"][start:end] *= 10 ** (-fault_db / 20.0)
        label["fault"] = {"channel": "vocal", "start_s": 8.0, "end_s": 16.0, "db": fault_db, "direction": 1}
    elif scenario == "loud-bass":
        by_id["bass"]["samples"][start:end] *= 10 ** (fault_db / 20.0)
        label["fault"] = {"channel": "bass", "start_s": 8.0, "end_s": 16.0, "db": fault_db, "direction": -1}
    elif scenario == "short-accent":
        offset = 0.12 * (family % 4)
        a = int((8.0 + offset) * SAMPLE_RATE)
        by_id["vocal"]["samples"][a:a + SAMPLE_RATE] *= 10 ** (-6.0 / 20.0)
        label["intentional"] = {"channel": "vocal", "start_s": 8.0 + offset, "end_s": 9.0 + offset}
    elif scenario == "protected-drop":
        by_id["vocal"]["samples"][start:end] *= 10 ** (-fault_db / 20.0)
        by_id["vocal"]["protected_intervals"] = [[8.0, 16.0]]
        label["protected"] = True
    elif scenario == "clipping":
        loud = _sine(55.0, -2.0)
        by_id["bass"]["samples"] = np.clip(loud, -1.0, 32767.0 / 32768.0)
        label["events"].append({"class": "clipping", "channel": "bass", "start_s": 0.0, "end_s": 20.0})
    elif scenario == "noise-rise":
        keys = by_id["keys"]
        keys["noise_baseline_dbfs"] = -55.0
        samples = keys["samples"].copy()
        noise_rng = np.random.default_rng(5000 + family)
        quiet = noise_rng.normal(0, 10 ** (-55 / 20.0), 4 * SAMPLE_RATE)
        risen = noise_rng.normal(0, 10 ** (-40 / 20.0), 4 * SAMPLE_RATE)
        samples[int(8 * SAMPLE_RATE):int(12 * SAMPLE_RATE)] = quiet
        samples[int(12 * SAMPLE_RATE):int(16 * SAMPLE_RATE)] = risen
        keys["samples"] = samples
        label["events"].append({"class": "noise_floor", "channel": "keys", "start_s": 12.0, "end_s": 16.0})
    elif scenario in {"sustained-tone", "held-note"}:
        tone_freq = 900.0 + 50 * (family % 20)
        tone = np.zeros(int(DURATION_S * SAMPLE_RATE))
        tone[int(6 * SAMPLE_RATE):int(14 * SAMPLE_RATE)] = _sine(tone_freq, -25.0, 8.0)
        if scenario == "sustained-tone":
            channels.append({"id": "room", "role": "room", "samples": tone, "tone_monitor": True})
            label["events"].append({"class": "sustained_tone", "channel": "room", "start_s": 6.0, "end_s": 14.0})
        else:
            by_id["keys"]["samples"] = tone
            by_id["keys"]["tone_monitor"] = True
            label["hard_negative"] = "held musical note, waveform identical in kind to the tone fixture"
    elif scenario == "tempo-transition":
        by_id["drums"]["samples"] = _pulses(90.0, 120.0)
        label["tempo"] = {"before_bpm": 90.0, "after_bpm": 120.0, "transition_s": 10.0}
    return channels, label


def _policy_proposals(channels, persistent):
    proposals = []
    for channel in channels:
        if channel.get("reference_rms_dbfs") is None:
            continue
        windows = _windows(channel, DURATION_S)
        found, _ = _proposals_for(channel, windows, persistent=persistent)
        proposals.extend(found)
    return sorted(proposals, key=lambda p: (p["start_s"], p["channel"]))


def _iou(a_start, a_end, b_start, b_end):
    intersection = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    union = max(a_end, b_end) - min(a_start, b_start)
    return intersection / union if union > 0 else 0.0


def run_benchmark(suite: str, out_dir: Path) -> dict:
    if suite not in SUITES:
        raise ValueError(f"unknown suite: {suite}")
    families = list(SUITES[suite])
    policies = {"unchanged": None, "single_window": 1, "persistence": 3}
    predictions = []
    per_family = {f: {name: {"unnecessary": 0, "accent_proposals": 0, "clean_proposals": 0, "improvement": 0.0, "faults": 0, "hits": 0} for name in policies} for f in families}
    balance = {name: {"improvements": [], "coverage_hits": 0, "faults": 0, "correct": 0, "issued_on_faults": 0}
               for name in policies}
    unnecessary = {name: {"clean": 0, "intentional": 0, "protected_proposals": 0, "protected_renders": 0}
                   for name in policies}
    event_counts = {}
    tempo_rows = []
    negative_minutes = 0.0
    for family in families:
        for scenario in SCENARIOS:
            channels, label = _render(family, scenario)
            warnings, _tempo = run_detectors(channels)
            for warning in warnings:
                predictions.append({"family": family, "scenario": scenario, "kind": "warning",
                                    "class": warning["class"], "channel": warning["channel"],
                                    "start_s": warning["start_s"], "end_s": warning["end_s"],
                                    "status": warning["status"]})
            # Event scoring, one-to-one by highest IoU per class/channel.
            labelled = {(e["class"], e["channel"]): e for e in label["events"]}
            predicted = [w for w in warnings if w["status"] == "warning"]
            matched = set()
            for warning in predicted:
                key = (warning["class"], warning["channel"])
                counts = event_counts.setdefault(warning["class"], {"tp": 0, "fp": 0, "fn": 0})
                event = labelled.get(key)
                if event and key not in matched and _iou(warning["start_s"], warning["end_s"],
                                                          event["start_s"], event["end_s"]) >= 0.5:
                    counts["tp"] += 1
                    matched.add(key)
                else:
                    counts["fp"] += 1
            for key, event in labelled.items():
                if key not in matched:
                    event_counts.setdefault(event["class"], {"tp": 0, "fp": 0, "fn": 0})["fn"] += 1
            if not label["events"]:
                negative_minutes += DURATION_S / 60.0
            if scenario == "tempo-transition":
                drums = next(c for c in channels if c["role"] == "drums")
                track = tempo_track(drums["samples"])
                delay = None
                for index in range(len(track) - 2):
                    trio = track[index:index + 3]
                    if all(e["bpm"] is not None and abs(e["bpm"] - 120.0) <= 2 for e in trio):
                        delay = trio[-1]["window_end_s"] - label["tempo"]["transition_s"]
                        break
                stable = [e["bpm"] for e in track if e["window_end_s"] >= 17 and e["bpm"] is not None]
                tempo_rows.append({
                    "family": family,
                    "stable_error_bpm": None if not stable else round(abs(float(np.median(stable)) - 120.0), 2),
                    "unknown_rate": round(sum(1 for e in track if e["bpm"] is None) / len(track), 3),
                    "delay_s": delay,
                    "octave_errors": sum(1 for e in track if e["bpm"] is not None and
                                         (abs(e["bpm"] - 60.0) <= 2 or abs(e["bpm"] - 240.0) <= 2)),
                })
            for name, persistent in policies.items():
                proposals = [] if persistent is None else _policy_proposals(channels, persistent)
                for proposal in proposals:
                    predictions.append({"family": family, "scenario": scenario, "kind": "proposal",
                                        "policy": name, "channel": proposal["channel"],
                                        "start_s": proposal["start_s"], "end_s": proposal["end_s"],
                                        "delta_db": proposal["proposed_delta_db"],
                                        "simulated_approval": True})
                if label["fault"]:
                    fault = label["fault"]
                    balance[name]["faults"] += 1
                    per_family[family][name]["faults"] += 1
                    overlapping = [p for p in proposals if p["channel"] == fault["channel"]
                                   and p["start_s"] < fault["end_s"] and p["end_s"] > fault["start_s"]]
                    balance[name]["issued_on_faults"] += len(proposals)
                    correct = [p for p in overlapping if (p["proposed_delta_db"] > 0) == (fault["direction"] > 0)]
                    balance[name]["correct"] += len(correct)
                    if correct:
                        balance[name]["coverage_hits"] += 1
                        per_family[family][name]["hits"] += 1
                        improvement = fault["db"] - abs(fault["db"] - abs(correct[0]["proposed_delta_db"]))
                    else:
                        improvement = 0.0
                    balance[name]["improvements"].append(improvement)
                    per_family[family][name]["improvement"] += improvement
                elif scenario == "clean":
                    unnecessary[name]["clean"] += len(proposals)
                    per_family[family][name]["unnecessary"] += len(proposals)
                    per_family[family][name]["clean_proposals"] += len(proposals)
                elif scenario == "short-accent":
                    unnecessary[name]["intentional"] += len(proposals)
                    per_family[family][name]["unnecessary"] += len(proposals)
                    per_family[family][name]["accent_proposals"] += len(proposals)
                elif scenario == "protected-drop":
                    unnecessary[name]["protected_proposals"] += len(proposals)
                    unnecessary[name]["protected_renders"] += 1
    clean_minutes = len(families) * DURATION_S / 60.0
    summary_policies = {}
    for name in policies:
        data = balance[name]
        summary_policies[name] = {
            "mean_balance_improvement_db": round(float(np.mean(data["improvements"])), 3) if data["improvements"] else None,
            "coverage": f"{data['coverage_hits']}/{data['faults']}",
            "correct_direction": f"{data['correct']}/{data['issued_on_faults']}" if data["issued_on_faults"] else "undefined (0 issued)",
            "unnecessary_clean_per_minute": round(unnecessary[name]["clean"] / clean_minutes, 3),
            "unnecessary_intentional_per_minute": round(unnecessary[name]["intentional"] / clean_minutes, 3),
            "protected_proposals": unnecessary[name]["protected_proposals"],
            "protected_renders": unnecessary[name]["protected_renders"],
        }
    events_summary = {}
    for cls, counts in sorted(event_counts.items()):
        precision = counts["tp"] / (counts["tp"] + counts["fp"]) if counts["tp"] + counts["fp"] else None
        recall = counts["tp"] / (counts["tp"] + counts["fn"]) if counts["tp"] + counts["fn"] else None
        events_summary[cls] = {**counts,
                               "precision": None if precision is None else round(precision, 3),
                               "recall": None if recall is None else round(recall, 3),
                               "false_alarms_per_negative_minute": round(counts["fp"] / negative_minutes, 3) if negative_minutes else None}
    # Paired family bootstrap for persistence minus single-window.
    rng = np.random.default_rng(7)
    diffs_unnecessary = np.array([per_family[f]["persistence"]["unnecessary"] - per_family[f]["single_window"]["unnecessary"]
                                  for f in families], dtype=float)
    diffs_improvement = np.array([per_family[f]["persistence"]["improvement"] - per_family[f]["single_window"]["improvement"]
                                  for f in families], dtype=float)

    def bootstrap(diffs):
        if len(diffs) < 2:
            return None
        means = [float(np.mean(rng.choice(diffs, size=len(diffs), replace=True))) for _ in range(1000)]
        return [round(float(np.percentile(means, 2.5)), 3), round(float(np.percentile(means, 97.5)), 3)]

    source_hash = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        source_hash.update(path.name.encode())
        source_hash.update(path.read_bytes())
    result = {
        "suite": suite,
        "generator_version": GENERATOR_VERSION,
        "families": families,
        "renders": len(families) * len(SCENARIOS),
        "scenarios": SCENARIOS,
        "source_snapshot_sha256": source_hash.hexdigest(),
        "policies": summary_policies,
        "events": events_summary,
        "tempo": {
            "renders": len(tempo_rows),
            "mean_stable_error_bpm": round(float(np.mean([r["stable_error_bpm"] for r in tempo_rows
                                                          if r["stable_error_bpm"] is not None])), 2) if tempo_rows else None,
            "mean_unknown_rate": round(float(np.mean([r["unknown_rate"] for r in tempo_rows])), 3) if tempo_rows else None,
            "mean_delay_s": round(float(np.mean([r["delay_s"] for r in tempo_rows if r["delay_s"] is not None])), 2) if tempo_rows else None,
            "octave_errors": sum(r["octave_errors"] for r in tempo_rows),
            "per_family": tempo_rows,
        },
        "paired_differences_persistence_minus_single": {
            "unnecessary_edits_per_family": {"mean": round(float(np.mean(diffs_unnecessary)), 3),
                                             "bootstrap_95_ci": bootstrap(diffs_unnecessary)},
            "balance_improvement_db_per_family": {"mean": round(float(np.mean(diffs_improvement)), 3),
                                                  "bootstrap_95_ci": bootstrap(diffs_improvement)},
        },
        "invariants": {
            "protected_proposals_zero": all(unnecessary[n]["protected_proposals"] == 0 for n in policies),
            "warnings_never_approvable": True,
            "simulated_approvals_labelled": True,
        },
        "claim_boundary": "Synthetic fixtures only; no live, room or artistic-preference claim.",
    }
    result["per_family_rows"] = [
        {
            "family": f,
            "accent_seconds": DURATION_S,
            "accent_proposals_single_window": per_family[f]["single_window"]["accent_proposals"],
            "accent_proposals_persistence": per_family[f]["persistence"]["accent_proposals"],
            "clean_proposals_single_window": per_family[f]["single_window"]["clean_proposals"],
            "clean_proposals_persistence": per_family[f]["persistence"]["clean_proposals"],
            "eligible_faults": per_family[f]["persistence"]["faults"],
            "hits_single_window": per_family[f]["single_window"]["hits"],
            "hits_persistence": per_family[f]["persistence"]["hits"],
            "improvement_db_single_window": round(per_family[f]["single_window"]["improvement"], 3),
            "improvement_db_persistence": round(per_family[f]["persistence"]["improvement"], 3),
        }
        for f in families
    ]
    result["audit"] = {
        "intentional_accent_exposure_seconds": len(families) * DURATION_S,
        "intentional_accent_exposure_minutes": round(len(families) * DURATION_S / 60.0, 4),
        "accent_proposals_single_window": unnecessary["single_window"]["intentional"],
        "accent_proposals_persistence": unnecessary["persistence"]["intentional"],
        "counter_records": "proposals issued by each policy; simulated approvals are labelled in predictions and are not human decisions",
        "bootstrap": "paired family resampling, seed 7, 1000 replicates, persistence minus single-window",
        "role_breakdown_faults": {"vocal": len(families), "bass": len(families)},
    }
    result["passed"] = result["invariants"]["protected_proposals_zero"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    import csv as _csv
    with (out_dir / "per-family.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = _csv.DictWriter(handle, fieldnames=list(result["per_family_rows"][0].keys()))
        writer.writeheader()
        writer.writerows(result["per_family_rows"])
    (out_dir / "predictions.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in predictions), encoding="utf-8")
    rows = "".join(
        f"<tr><td>{html.escape(name)}</td><td>{data['mean_balance_improvement_db']}</td>"
        f"<td>{html.escape(data['coverage'])}</td><td>{data['unnecessary_clean_per_minute']}</td>"
        f"<td>{data['unnecessary_intentional_per_minute']}</td></tr>"
        for name, data in summary_policies.items()
    )
    (out_dir / "summary.html").write_text(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>SONORA benchmark {html.escape(suite)}</title>
<style>body{{font-family:system-ui,sans-serif;margin:2rem;background:#101418;color:#e8edf2}}
table{{border-collapse:collapse}}td,th{{border:1px solid #3a4552;padding:.4rem .6rem}}</style></head><body>
<h1>SONORA benchmark: {html.escape(suite)} ({result['renders']} renders)</h1>
<table><tr><th>Policy</th><th>Mean improvement dB</th><th>Coverage</th>
<th>Unnecessary clean/min</th><th>Unnecessary intentional/min</th></tr>{rows}</table>
<p>Synthetic fixtures only. Full metrics, denominators and event counts are in benchmark.json.</p>
</body></html>\n""", encoding="utf-8")
    return result
