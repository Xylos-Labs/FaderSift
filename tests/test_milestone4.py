"""Milestone 4: report sign correction and benchmark audit export."""

import tempfile
import unittest
from pathlib import Path

from fadersift.benchmark import run_benchmark
from fadersift.generate import generate
from fadersift.report import render_report
from fadersift.session import analyse
from fadersift.state import approve, undo


class ReportSignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, scenario, proposal_id):
        demo = self.root / scenario
        generate(demo, scenario=scenario, seed=42)
        run = self.root / f"run-{scenario}"
        analyse(demo / "stems", demo / "session.json", run)
        approve(run, proposal_id)
        return run

    def test_bass_excess_positive_6_to_3(self):
        run = self.make("loud-bass", "bass-1")
        text = render_report(run).read_text()
        self.assertIn("Excess above reference</td><td>6.00 dB</td><td>3.00 dB</td>", text)
        self.assertIn("Correction to target (signed)</td><td>-6.00 dB</td><td>-3.00 dB</td>", text)
        self.assertNotIn("Excess above reference</td><td>-6.00", text)
        undo(run)
        text = render_report(run).read_text()
        self.assertIn("Excess above reference</td><td>6.00 dB</td><td>6.00 dB</td>", text)

    def test_vocal_shortfall_still_6_to_3(self):
        run = self.make("quiet-vocal", "vocal-1")
        text = render_report(run).read_text()
        self.assertIn("Shortfall below reference</td><td>6.00 dB</td><td>3.00 dB</td>", text)
        self.assertIn("Excess above reference</td><td>0.00 dB</td><td>0.00 dB</td>", text)


class BenchmarkAuditTest(unittest.TestCase):
    def test_per_family_csv_and_audit_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_benchmark("smoke", Path(tmp) / "smoke")
            self.assertTrue((Path(tmp) / "smoke" / "per-family.csv").exists())
            self.assertEqual(len(result["per_family_rows"]), 2)
            self.assertEqual(result["audit"]["intentional_accent_exposure_seconds"], 40.0)
            row = result["per_family_rows"][0]
            self.assertIn("accent_proposals_persistence", row)
            self.assertEqual(row["eligible_faults"], 2)


if __name__ == "__main__":
    unittest.main()
