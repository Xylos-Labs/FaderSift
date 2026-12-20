"""Pure measurement logic for the read-only live monitor (FS-12)."""
from __future__ import annotations

import math

import numpy as np

RAIL = 32767 / 32768


def dbfs(value: float) -> float:
    return 20 * math.log10(value) if value > 0 else float("-inf")


def measure(samples) -> dict:
    data = np.asarray(samples, dtype=np.float64)
    if data.size == 0:
        return {"rms_dbfs": float("-inf"), "peak_dbfs": float("-inf"),
                "rail_samples": 0, "clipping": False}
    rms = float(np.sqrt(np.mean(data ** 2)))
    peak = float(np.max(np.abs(data)))
    rails = int(np.sum(np.abs(data) >= RAIL))
    return {"rms_dbfs": dbfs(rms), "peak_dbfs": dbfs(peak),
            "rail_samples": rails, "clipping": rails >= 3}


class PeakHold:
    def __init__(self):
        self.value = float("-inf")

    def update(self, peak_dbfs: float) -> float:
        self.value = max(self.value, peak_dbfs)
        return self.value

    def reset(self) -> None:
        self.value = float("-inf")
