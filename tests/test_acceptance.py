"""First acceptance test from the revised v0.1 proposal."""

import json
import tempfile
import unittest
from pathlib import Path

from fadersift.audio import read_wav, rms_dbfs, sha256_file, window_slice
from fadersift.generate import generate
from fadersift.session import analyse
from fadersift.state import StateError, approve, preview_measurement, reject, undo


class AcceptanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, scenario="quiet-vocal"):
        demo = self.root / scenario
        generate(demo, scenario=scenario, seed=42)
        run = self.root / f"run-{scenario}"
        result = analyse(demo / "stems", demo / "session.json", run)
        return demo, run, result

    def test_quiet_vocal_window_measures_minus_26(self):
        demo, _, _ = self.make_run()
        vocal = read_wav(demo / "stems" / "vocal.wav")
        self.assertAlmostEqual(rms_dbfs(window_slice(vocal, 10, 12)), -26.0, delta=0.1)

    def test_proposal_is_plus_3_and_files_unchanged(self):
        demo, run, result = self.make_run()
        hashes_before = {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")}
        self.assertEqual(len(result["proposals"]), 1)
        proposal = result["proposals"][0]
        self.assertEqual(proposal["proposed_delta_db"], 3.0)
        self.assertAlmostEqual(proposal["start_s"], 8.0, delta=0.26)
        self.assertAlmostEqual(proposal["end_s"], 16.0, delta=0.26)
        hashes_after = {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")}
        self.assertEqual(hashes_before, hashes_after)

    def test_reject_keeps_virtual_state_and_logs(self):
        _, run, result = self.make_run()
        reject(run, result["proposals"][0]["id"])
        state = json.loads((run / "state.json").read_text())
        self.assertEqual(state["virtual_gains"], [])
        decisions = json.loads((run / "decisions.json").read_text())
        self.assertEqual(decisions[-1]["decision"], "rejected")

    def test_approve_preview_minus_23_then_undo_restores(self):
        demo, run, result = self.make_run()
        proposal = result["proposals"][0]
        hashes_before = {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")}
        preview = preview_measurement(run, proposal)
        self.assertAlmostEqual(preview["after"]["rms_dbfs"], -23.0, delta=0.1)
        record = approve(run, proposal["id"])
        self.assertAlmostEqual(record["remaining_error_db"], 3.0, delta=0.1)
        with self.assertRaises(StateError):
            approve(run, proposal["id"])  # duplicate approval rejected
        undo(run)
        state = json.loads((run / "state.json").read_text())
        self.assertEqual(state["virtual_gains"], [])
        hashes_after = {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")}
        self.assertEqual(hashes_before, hashes_after)

    def test_silence_abstains(self):
        _, _, result = self.make_run("silent-vocal")
        self.assertEqual(result["proposals"], [])
        self.assertTrue(any("lacks active vocal evidence" in a["reason"] for a in result["abstentions"]))

    def test_clean_and_intentional_drop_get_no_proposal(self):
        for scenario in ("clean", "intentional-drop"):
            _, _, result = self.make_run(scenario)
            self.assertEqual(result["proposals"], [], scenario)


if __name__ == "__main__":
    unittest.main()
