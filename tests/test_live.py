import math
import unittest

import numpy as np

from fadersift.live import PeakHold, measure


class LiveMeasureTests(unittest.TestCase):
    def test_silence(self):
        result = measure(np.zeros(4800))
        self.assertEqual(result["rms_dbfs"], float("-inf"))
        self.assertFalse(result["clipping"])

    def test_sine_levels(self):
        t = np.arange(48000) / 48000
        result = measure(0.1 * np.sin(2 * np.pi * 220 * t))
        self.assertAlmostEqual(result["peak_dbfs"], -20.0, places=1)
        self.assertAlmostEqual(result["rms_dbfs"], -23.0, places=1)

    def test_clipping_needs_three_rails(self):
        self.assertFalse(measure([1.0, 1.0, 0.0])["clipping"])
        self.assertTrue(measure([1.0, 1.0, 1.0])["clipping"])

    def test_peak_hold_and_reset(self):
        hold = PeakHold()
        hold.update(-12.0)
        hold.update(-20.0)
        self.assertEqual(hold.value, -12.0)
        hold.reset()
        self.assertEqual(hold.value, float("-inf"))


if __name__ == "__main__":
    unittest.main()
