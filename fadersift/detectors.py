"""Independent warning detectors (Milestone 3).

Warnings never create an approvable action and never change audio.
Each result carries channel, class, sample range, evidence,
configuration, status and reason. The tone detector is experimental:
a recording alone cannot establish acoustic feedback, and it only
runs on channels the manifest marks with "tone_monitor": true until
it is validated on musical stems.
"""

from __future__ import annotations

import math

import numpy as np

from .audio import SAMPLE_RATE, rms_dbfs

RAIL = 32767.0 / 32768.0
CLIP_RUN_MIN = 3
NOISE_RISE_DB = 6.0
TONE_PROMINENCE_DB = 25.0
TONE_MIN_DURATION_S = 2.0


def _event(channel, cls, start_s, end_s, status, reason, evidence, config):
    return {
        "channel": channel,
        "class": cls,
        "start_s": round(start_s, 3),
        "end_s": round(end_s, 3),
        "start_sample": int(round(start_s * SAMPLE_RATE)),
        "end_sample": int(round(end_s * SAMPLE_RATE)),
        "status": status,
        "reason": reason,
        "evidence": evidence,
        "config": config,
        "approvable": False,
    }


def detect_clipping(channel_id: str, samples: np.ndarray) -> list[dict]:
    """Count PCM rails before any normalization. Isolated hits are
    reported separately from consecutive runs; only runs warn."""
    rails = np.abs(samples) >= RAIL
    total = int(np.sum(rails))
    if total == 0:
        return []
    runs = []
    start = None
    for index, hit in enumerate(rails):
        if hit and start is None:
            start = index
        if not hit and start is not None:
            runs.append((start, index))
            start = None
    if start is not None:
        runs.append((start, len(rails)))
    long_runs = [(a, b) for a, b in runs if b - a >= CLIP_RUN_MIN]
    isolated = total - sum(b - a for a, b in long_runs)
    evidence = {
        "rail_samples": total,
        "runs": len(runs),
        "longest_run": max(b - a for a, b in runs),
        "isolated_hits": isolated,
    }
    config = {"rail": "abs(sample) >= 32767/32768", "run_min": CLIP_RUN_MIN}
    if not long_runs:
        return [
            _event(channel_id, "clipping", runs[0][0] / SAMPLE_RATE, runs[-1][1] / SAMPLE_RATE,
                   "info", "isolated rail hits only; no consecutive run, not treated as clipping",
                   evidence, config)
        ]
    return [
        _event(channel_id, "clipping", long_runs[0][0] / SAMPLE_RATE, long_runs[-1][1] / SAMPLE_RATE,
               "warning",
               "consecutive samples at PCM rails; source peaks are lost and balance advice over this channel is suppressed",
               evidence, config)
    ]


def detect_noise_floor(channel_id: str, samples: np.ndarray, baseline_dbfs: float | None) -> list[dict]:
    """Compare matched quiet windows with a supplied clean baseline.
    Abstains (unknown) without a baseline or without quiet windows."""
    config = {"window_s": 1.0, "hop_s": 0.5, "rise_threshold_db": NOISE_RISE_DB, "baseline_dbfs": baseline_dbfs}
    if baseline_dbfs is None:
        return [_event(channel_id, "noise_floor", 0, len(samples) / SAMPLE_RATE, "unknown",
                       "no clean baseline supplied; noise floor cannot be judged", {}, config)]
    windows = []
    start = 0.0
    duration = len(samples) / SAMPLE_RATE
    while start + 1.0 <= duration + 1e-9:
        segment = samples[int(start * SAMPLE_RATE): int((start + 1.0) * SAMPLE_RATE)]
        windows.append((start, rms_dbfs(segment)))
        start += 0.5
    quiet = [(s, r) for s, r in windows if r is not None and r < -35.0]
    if len(quiet) < 2:
        return [_event(channel_id, "noise_floor", 0, duration, "unknown",
                       "no usable quiet windows; uninterrupted loud material", {"quiet_windows": len(quiet)}, config)]
    risen = [(s, r) for s, r in quiet if r > baseline_dbfs + NOISE_RISE_DB]
    if len(risen) < 2:
        return []
    max_rise = max(r for _, r in risen) - baseline_dbfs
    return [
        _event(channel_id, "noise_floor", risen[0][0], risen[-1][0] + 1.0, "warning",
               f"quiet-window floor rose {max_rise:.1f} dB above the clean baseline",
               {"max_rise_db": round(max_rise, 2), "risen_windows": len(risen), "quiet_windows": len(quiet)},
               config)
    ]


def detect_sustained_tone(channel_id: str, samples: np.ndarray) -> list[dict]:
    """Experimental: persistent narrow spectral peak with stable level.
    Warns about a possible sustained tone only; held musical notes can
    produce the same waveform, so this cannot establish feedback."""
    config = {"frame_s": 0.5, "hop_s": 0.25, "prominence_db": TONE_PROMINENCE_DB,
              "min_duration_s": TONE_MIN_DURATION_S, "experimental": True}
    frame = int(0.5 * SAMPLE_RATE)
    hop = int(0.25 * SAMPLE_RATE)
    if len(samples) < frame:
        return []
    window = np.hanning(frame)
    candidates = []
    for start in range(0, len(samples) - frame + 1, hop):
        segment = samples[start:start + frame]
        if rms_dbfs(segment) is None or rms_dbfs(segment) < -55.0:
            candidates.append(None)
            continue
        spectrum = np.abs(np.fft.rfft(segment * window))
        freqs = np.fft.rfftfreq(frame, d=1.0 / SAMPLE_RATE)
        band = (freqs >= 200) & (freqs <= 8000)
        band_spec = spectrum[band]
        band_freqs = freqs[band]
        peak_index = int(np.argmax(band_spec))
        peak = band_spec[peak_index]
        median = float(np.median(band_spec)) + 1e-12
        prominence = 20.0 * math.log10(peak / median)
        if prominence >= TONE_PROMINENCE_DB:
            candidates.append((start / SAMPLE_RATE, float(band_freqs[peak_index]), float(peak), prominence))
        else:
            candidates.append(None)
    events = []
    group: list = []
    groups = []
    for item in candidates:
        if item is not None and (not group or abs(item[1] - group[0][1]) <= 0.02 * group[0][1]):
            group.append(item)
        else:
            if group:
                groups.append(group)
            group = [item] if item is not None else []
    if group:
        groups.append(group)
    for group in groups:
        duration = group[-1][0] + 0.5 - group[0][0]
        if duration < TONE_MIN_DURATION_S:
            continue
        levels = [20.0 * math.log10(item[2]) for item in group]
        median_level = float(np.median(levels))
        steady = [item for item, level in zip(group, levels) if level >= median_level - 3.0]
        if len(steady) < len(group) * 0.5:
            continue  # decaying or swelling source, e.g. guitar sustain
        group = steady
        levels = [20.0 * math.log10(item[2]) for item in group]
        duration = group[-1][0] + 0.5 - group[0][0]
        if duration < TONE_MIN_DURATION_S or max(levels) - min(levels) > 6.0:
            continue
        freq = float(np.median([item[1] for item in group]))
        events.append(
            _event(channel_id, "sustained_tone", group[0][0], group[-1][0] + 0.5, "warning",
                   "possible sustained narrow tone; a recording alone cannot establish acoustic feedback, "
                   "a held musical note can look identical",
                   {"frequency_hz": round(freq, 1), "duration_s": round(duration, 2),
                    "prominence_db": round(float(np.median([i[3] for i in group])), 1),
                    "level_range_db": round(max(levels) - min(levels), 2)},
                   config)
        )
    return events


def estimate_tempo(samples: np.ndarray) -> dict:
    """BPM from onset-envelope autocorrelation. Silence returns unknown."""
    hop = int(0.01 * SAMPLE_RATE)
    frame = int(0.04 * SAMPLE_RATE)
    if len(samples) < frame + hop * 100:
        return {"bpm": None, "status": "unknown", "reason": "too short", "confidence": 0.0}
    # Sliding-window RMS (40 ms window, 10 ms hop) so a steady tone does
    # not alias into fake onsets the way 10 ms block energy does.
    power = np.concatenate([[0.0], np.cumsum(samples ** 2)])
    starts = np.arange(0, len(samples) - frame + 1, hop)
    energy = np.sqrt((power[starts + frame] - power[starts]) / frame)
    if float(np.max(energy)) < 1e-4:
        return {"bpm": None, "status": "unknown", "reason": "silence", "confidence": 0.0}
    spread = (float(np.percentile(energy, 95)) - float(np.percentile(energy, 5))) / (float(np.mean(energy)) + 1e-12)
    if spread < 0.2:
        return {"bpm": None, "status": "unknown", "reason": "no onsets; level is steady", "confidence": 0.0}
    onset = np.maximum(np.diff(energy), 0.0)
    if float(np.max(onset)) <= 0:
        return {"bpm": None, "status": "unknown", "reason": "no onsets", "confidence": 0.0}
    onset = onset - np.mean(onset)
    corr = np.correlate(onset, onset, mode="full")[len(onset) - 1:]
    min_lag, max_lag = 30, 100  # 0.30-1.00 s at 10 ms frames = 60-200 BPM
    segment = corr[min_lag:max_lag + 1]
    if len(segment) == 0 or float(np.max(segment)) <= 0:
        return {"bpm": None, "status": "unknown", "reason": "no periodic onsets", "confidence": 0.0}
    best = float(np.max(segment))
    # Prefer the shortest lag reaching 90% of the best correlation to
    # avoid reporting half tempo for a steady beat.
    lag = min_lag + int(np.argmax(segment >= 0.9 * best))
    confidence = float(segment[lag - min_lag] / (corr[0] + 1e-12))
    if confidence < 0.05:
        return {"bpm": None, "status": "unknown", "reason": "weak periodicity", "confidence": round(confidence, 3)}
    return {"bpm": round(6000.0 / lag, 1), "status": "estimated", "reason": "onset autocorrelation",
            "confidence": round(confidence, 3)}


def tempo_track(samples: np.ndarray, window_s: float = 6.0, hop_s: float = 1.0) -> list[dict]:
    """Windowed tempo estimates, timestamped at the end of each window."""
    estimates = []
    duration = len(samples) / SAMPLE_RATE
    start = 0.0
    while start + window_s <= duration + 1e-9:
        segment = samples[int(start * SAMPLE_RATE): int((start + window_s) * SAMPLE_RATE)]
        result = estimate_tempo(segment)
        estimates.append({"window_start_s": round(start, 2), "window_end_s": round(start + window_s, 2), **result})
        start += hop_s
    return estimates


def run_detectors(channels: list[dict]) -> tuple[list[dict], dict]:
    """channels: dicts with id, role, samples and optional manifest flags."""
    warnings: list[dict] = []
    for channel in channels:
        warnings.extend(detect_clipping(channel["id"], channel["samples"]))
        if channel.get("noise_baseline_dbfs") is not None:
            warnings.extend(detect_noise_floor(channel["id"], channel["samples"], channel["noise_baseline_dbfs"]))
        if channel.get("tone_monitor"):
            warnings.extend(detect_sustained_tone(channel["id"], channel["samples"]))
    drums = next((c for c in channels if c.get("role") == "drums"), None)
    if drums is not None:
        # Mix fallback only when drums are missing; a steady drum stem
        # reporting unknown must not be overridden by mix beating.
        tempo = {"source": drums["id"], **estimate_tempo(drums["samples"])}
    elif channels:
        mix = np.sum([c["samples"] for c in channels], axis=0)
        tempo = {"source": "mix_fallback", **estimate_tempo(mix)}
    else:
        tempo = {"source": None, "bpm": None, "status": "unknown", "reason": "no channels", "confidence": 0.0}
    return warnings, tempo
