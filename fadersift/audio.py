"""WAV input/output and level measurement.

v0.1 contract: mono, 16-bit PCM WAV at 48 kHz, one file per role.
Full-scale amplitude is 1.0. Silence is reported as a null dB value
with a silence flag, never as a made-up number.
"""

from __future__ import annotations

import hashlib
import math
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 48000
SILENCE_RMS_DBFS = -70.0


class AudioError(ValueError):
    """Raised when an input file breaks the v0.1 audio contract."""


def read_wav(path: Path) -> np.ndarray:
    """Read a mono 16-bit PCM 48 kHz WAV file as float samples in [-1, 1]."""
    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.getnframes()
            raw = handle.readframes(frames)
    except (wave.Error, EOFError, FileNotFoundError) as exc:
        raise AudioError(f"{path.name}: cannot read WAV file ({exc})") from exc
    if channels != 1:
        raise AudioError(f"{path.name}: expected mono, got {channels} channels")
    if width != 2:
        raise AudioError(f"{path.name}: expected 16-bit PCM, got {width * 8}-bit")
    if rate != SAMPLE_RATE:
        raise AudioError(f"{path.name}: expected {SAMPLE_RATE} Hz, got {rate} Hz")
    return np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0


def write_wav(path: Path, samples: np.ndarray) -> None:
    """Write float samples in [-1, 1] as a mono 16-bit PCM 48 kHz WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -1.0, 32767.0 / 32768.0)
    pcm = np.round(clipped * 32768.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm.tobytes())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rms_dbfs(samples: np.ndarray) -> float | None:
    """RMS level in dBFS, or None for digital silence."""
    if samples.size == 0:
        return None
    mean_square = float(np.mean(np.square(samples)))
    if mean_square <= 0.0:
        return None
    return 10.0 * math.log10(mean_square)


def peak_dbfs(samples: np.ndarray) -> float | None:
    """Sample peak in dBFS, or None for digital silence."""
    if samples.size == 0:
        return None
    peak = float(np.max(np.abs(samples)))
    if peak <= 0.0:
        return None
    return 20.0 * math.log10(peak)


def measure(samples: np.ndarray) -> dict:
    rms = rms_dbfs(samples)
    return {
        "rms_dbfs": None if rms is None else round(rms, 3),
        "peak_dbfs": (lambda p: None if p is None else round(p, 3))(peak_dbfs(samples)),
        "silence": rms is None or rms <= SILENCE_RMS_DBFS,
        "clipped_samples": int(np.sum(np.abs(samples) >= 32767.0 / 32768.0)),
    }


def window_slice(samples: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    start = max(0, int(round(start_s * SAMPLE_RATE)))
    end = min(samples.size, int(round(end_s * SAMPLE_RATE)))
    return samples[start:end]


def band_energy_db(samples: np.ndarray) -> dict[str, float | None]:
    """Coarse spectrum band levels (dBFS RMS per band) for the report."""
    bands = {"low_20_250": (20, 250), "mid_250_4000": (250, 4000), "high_4000_16000": (4000, 16000)}
    if samples.size == 0 or float(np.max(np.abs(samples))) == 0.0:
        return {name: None for name in bands}
    spectrum = np.fft.rfft(samples * np.hanning(samples.size))
    freqs = np.fft.rfftfreq(samples.size, d=1.0 / SAMPLE_RATE)
    power = (np.abs(spectrum) ** 2) / max(1.0, float(np.sum(np.hanning(samples.size)) ** 2))
    result: dict[str, float | None] = {}
    for name, (low, high) in bands.items():
        mask = (freqs >= low) & (freqs < high)
        band_power = float(np.sum(power[mask])) * 2.0
        result[name] = None if band_power <= 0 else round(10.0 * math.log10(band_power), 2)
    return result
