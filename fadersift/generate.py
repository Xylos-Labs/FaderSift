"""Deterministic synthetic fixtures.

The analyser never reads the evaluation file. Fault times, injected
amounts and expected answers live there for the scorer only.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE, write_wav

DURATION_S = 20.0
VOCAL_REFERENCE_DBFS = -20.0
FAULT_START_S = 8.0
FAULT_END_S = 16.0
FAULT_DROP_DB = 6.0

# role -> (frequency Hz, RMS dBFS). Sine stems keep RMS exact and testable.
STEMS = {
    "vocal": (220.0, VOCAL_REFERENCE_DBFS),
    "guitar": (330.0, -26.0),
    "bass": (55.0, -24.0),
    "keys": (440.0, -28.0),
    "drums": (110.0, -25.0),
}


def _sine(freq: float, rms_dbfs: float, seconds: float, phase: float) -> np.ndarray:
    t = np.arange(int(seconds * SAMPLE_RATE), dtype=np.float64) / SAMPLE_RATE
    amplitude = math.sqrt(2.0) * 10.0 ** (rms_dbfs / 20.0)
    return amplitude * np.sin(2.0 * math.pi * freq * t + phase)


def generate(out_dir: Path, scenario: str = "quiet-vocal", seed: int = 42) -> dict:
    if scenario not in {"quiet-vocal", "clean", "silent-vocal", "intentional-drop",
                        "loud-bass", "loud-bass-protected", "silent-bass", "mixed-faults"}:
        raise ValueError(f"unknown scenario: {scenario}")
    rng = np.random.default_rng(seed)
    stems_dir = out_dir / "stems"
    stems_dir.mkdir(parents=True, exist_ok=True)
    channels = []
    for role, (freq, level) in STEMS.items():
        samples = _sine(freq, level, DURATION_S, phase=float(rng.uniform(0, 6.28)))
        if role == "vocal" and scenario in {"quiet-vocal", "intentional-drop"}:
            start = int(FAULT_START_S * SAMPLE_RATE)
            end = int(FAULT_END_S * SAMPLE_RATE)
            samples[start:end] *= 10.0 ** (-FAULT_DROP_DB / 20.0)
        if role == "vocal" and scenario == "silent-vocal":
            samples[:] = 0.0
        if role == "bass" and scenario in {"loud-bass", "loud-bass-protected", "mixed-faults"}:
            start = int(FAULT_START_S * SAMPLE_RATE)
            end = int(FAULT_END_S * SAMPLE_RATE)
            samples[start:end] *= 10.0 ** (FAULT_DROP_DB / 20.0)
        if role == "vocal" and scenario == "mixed-faults":
            start = int(FAULT_START_S * SAMPLE_RATE)
            end = int(FAULT_END_S * SAMPLE_RATE)
            samples[start:end] *= 10.0 ** (-FAULT_DROP_DB / 20.0)
        if role == "bass" and scenario == "silent-bass":
            samples[:] = 0.0
        filename = f"{role}.wav"
        write_wav(stems_dir / filename, samples)
        channel = {"id": role, "file": filename, "role": role}
        if role == "vocal" and scenario not in {"loud-bass", "loud-bass-protected", "silent-bass"}:
            channel["reference_rms_dbfs"] = VOCAL_REFERENCE_DBFS
            if scenario == "intentional-drop":
                channel["protected_intervals"] = [[FAULT_START_S, FAULT_END_S]]
        if role == "bass" and scenario in {"loud-bass", "loud-bass-protected", "silent-bass", "mixed-faults"}:
            channel["reference_rms_dbfs"] = STEMS["bass"][1]
            if scenario == "loud-bass-protected":
                channel["protected_intervals"] = [[FAULT_START_S, FAULT_END_S]]
        channels.append(channel)
    manifest = {
        "session_id": f"{scenario}-seed{seed}",
        "sample_rate": SAMPLE_RATE,
        "alignment_confirmed": True,
        "channels": channels,
    }
    (out_dir / "session.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    evaluation = {
        "scenario": scenario,
        "seed": seed,
        "fault": None
        if scenario in {"clean", "silent-vocal", "silent-bass"}
        else {
            "channel": "bass" if scenario.startswith("loud-bass") else "vocal",
            "start_s": FAULT_START_S,
            "end_s": FAULT_END_S,
            "drop_db": FAULT_DROP_DB,
            "intentional": scenario in {"intentional-drop", "loud-bass-protected"},
        },
    }
    (out_dir / "evaluation.json").write_text(json.dumps(evaluation, indent=2) + "\n", encoding="utf-8")
    return {"out": str(out_dir), "scenario": scenario, "seed": seed, "channels": list(STEMS)}
