"""Generate an original eight-stem Studio demo locally. No network or downloads."""
import json
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE, write_wav


def night_transit(root: Path) -> None:
    stems = root / "stems"
    stems.mkdir()
    channels = []
    t = np.arange(16 * SAMPLE_RATE) / SAMPLE_RATE
    rng = np.random.default_rng(832)
    beat, step, bar = t % .5, t % .25, t % 2
    bass = np.take([55, 43.654, 65.406, 48.999], (t // 2).astype(int) % 4)
    note = bass * np.take([1, 1.5, 2, 2.378, 2, 1.5, 1.335, 1.5], (t * 4).astype(int) % 8)

    def sine(phase):
        return np.sin(2 * np.pi * phase)

    def env(x, length):
        return np.minimum(1, np.minimum(x, length - x) * 130)

    def add(name, samples, role=None, reference=None):
        path = stems / (name + ".wav")
        write_wav(path, samples * env(t, 16))
        row = {"id": name, "role": role or name, "file": path.name}
        if reference is not None:
            row["reference_rms_dbfs"] = reference
        channels.append(row)

    add("Kick", .19 * sine(49*beat + 1.7*(1-np.exp(-48*beat))) * np.exp(-13*beat))
    add("Snare", .10 * rng.uniform(-1, 1, len(t)) * np.exp(-18*beat) * (t % 1 >= .5) * (t >= 2))
    add("Hi-hats", .04 * rng.uniform(-1, 1, len(t)) * np.exp(-54*step))
    add("Bass", .11 * sine(bass * beat) * env(beat, .5) * np.exp(-3*beat))
    lead = sine(note * 4 * step) * env(step, .25) * np.exp(-4*step)
    lead *= 10**(-24/20) / np.sqrt(np.mean(lead**2))
    lead *= np.where((t >= 4) & (t < 12), .5, 1)
    add("Lead", lead, "keys", -24)
    add("Keys", .03 * (sine(4*bass*(t%1))+sine(6*bass*(t%1))) *
        env(t%1, 1) * np.exp(-4*(t%1)) * ((t < 4) | (t >= 6)))
    add("Pad", .035 * (sine(2*bass*bar)+sine(3*bass*bar)) * sine(bar/4) * (t >= 2))
    add("Pulse", .046 * sine(note*8*step) * env(step,.25) * np.exp(-18*step) * (t%8 < 6))
    (root / "session.json").write_text(json.dumps({
        "session_id": "Night Transit", "alignment_confirmed": True, "channels": channels
    }), encoding="utf-8")
