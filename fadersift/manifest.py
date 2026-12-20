"""Manifest assistant: scan stems, generate and validate manifests."""

from __future__ import annotations

import json
import math
import re
import wave
from pathlib import Path

from .audio import SAMPLE_RATE
from .session import SessionError


def scan_stems(stems_dir: Path) -> list[dict]:
    rows = []
    for path in sorted(Path(stems_dir).glob("*.wav")):
        try:
            with wave.open(str(path), "rb") as handle:
                frames = handle.getnframes()
                rate = handle.getframerate()
                rows.append({
                    "file": path.name,
                    "duration_s": round(frames / rate, 3) if rate else None,
                    "sample_rate": rate,
                    "bit_depth": handle.getsampwidth() * 8,
                    "channels": handle.getnchannels(),
                    "samples": frames,
                })
        except (wave.Error, EOFError) as exc:
            rows.append({"file": path.name, "error": f"cannot read WAV header ({exc})"})
    return rows


def _stable_id(filename: str, used: set[str]) -> str:
    stem = Path(filename).stem.lower()
    base = re.sub(r"[^a-z0-9]+", "-", stem).strip("-") or "channel"
    candidate, suffix = base, 2
    while candidate in used:
        candidate = f"{base}-{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def init_manifest(stems_dir: Path, out_path: Path) -> dict:
    if out_path.exists():
        raise SessionError(f"manifest already exists, refusing to overwrite: {out_path}")
    rows = scan_stems(stems_dir)
    if not rows:
        raise SessionError(f"no WAV files found in {stems_dir}")
    problems = []
    for row in rows:
        if "error" in row:
            problems.append(f"{row['file']}: {row['error']}")
        elif row["channels"] != 1 or row["bit_depth"] != 16 or row["sample_rate"] != SAMPLE_RATE:
            problems.append(
                f"{row['file']}: unsupported format {row['channels']}ch {row['bit_depth']}-bit "
                f"{row['sample_rate']} Hz (need mono 16-bit {SAMPLE_RATE} Hz); not converted"
            )
    if problems:
        raise SessionError("; ".join(problems))
    lengths = {row["samples"] for row in rows}
    if len(lengths) != 1:
        raise SessionError(f"stems must have equal sample counts, got {sorted(lengths)}")
    used: set[str] = set()
    manifest = {
        "session_id": Path(stems_dir).resolve().name,
        "alignment_confirmed": False,
        "channels": [
            {"id": _stable_id(row["file"], used), "file": row["file"], "role": _stable_id(row["file"], set())}
            for row in rows
        ],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def validate_manifest(stems_dir: Path, manifest_path: Path) -> dict:
    stems_dir = Path(stems_dir).resolve()
    try:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SessionError(f"cannot read manifest {manifest_path}: {exc}") from exc
    channels = manifest.get("channels")
    if not isinstance(channels, list) or not channels:
        raise SessionError("manifest must list at least one channel")
    if not isinstance(manifest.get("alignment_confirmed"), bool):
        raise SessionError("alignment_confirmed must be a boolean")
    ids = [entry.get("id") for entry in channels]
    if len(set(ids)) != len(ids):
        raise SessionError(f"duplicate channel ids: {ids}")
    lengths = set()
    for entry in channels:
        for key in ("id", "file", "role"):
            if key not in entry:
                raise SessionError(f"channel entry missing '{key}': {entry}")
        relative = Path(entry["file"])
        if relative.is_absolute():
            raise SessionError(f"{entry['id']}: absolute paths are not allowed: {entry['file']}")
        resolved = (stems_dir / relative).resolve()
        if stems_dir not in resolved.parents:
            raise SessionError(f"{entry['id']}: path escapes the stems directory: {entry['file']}")
        if not resolved.exists():
            raise SessionError(f"{entry['id']}: missing file {entry['file']}")
        reference = entry.get("reference_rms_dbfs")
        if reference is not None and not (isinstance(reference, (int, float)) and math.isfinite(reference)):
            raise SessionError(f"{entry['id']}: reference_rms_dbfs must be a finite number")
        for interval in entry.get("protected_intervals", []):
            if not (isinstance(interval, list) and len(interval) == 2
                    and all(isinstance(v, (int, float)) and math.isfinite(v) for v in interval)
                    and 0 <= interval[0] < interval[1]):
                raise SessionError(f"{entry['id']}: invalid protected interval {interval}")
        rows = {row["file"]: row for row in scan_stems(stems_dir)}
        row = rows.get(entry["file"])
        if row is None or "error" in row:
            raise SessionError(f"{entry['id']}: cannot read {entry['file']}")
        if row["channels"] != 1 or row["bit_depth"] != 16 or row["sample_rate"] != SAMPLE_RATE:
            raise SessionError(f"{entry['id']}: unsupported format in {entry['file']}")
        lengths.add(row["samples"])
    if len(lengths) != 1:
        raise SessionError(f"stems must have equal sample counts, got {sorted(lengths)}")
    if not manifest["alignment_confirmed"]:
        raise SessionError(
            "alignment is not confirmed; set alignment_confirmed to true only "
            "after confirming every stem shares the same start"
        )
    return manifest
