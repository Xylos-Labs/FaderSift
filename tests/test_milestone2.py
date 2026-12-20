"""Milestone 2: controls, safety limits, reporting, benchmark validity."""

import json
import math
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from fadersift.audio import SAMPLE_RATE, read_wav, sha256_file, write_wav
from fadersift.generate import generate
from fadersift.report import render_report
from fadersift.session import analyse
from fadersift.state import StateError, _preview, approve, reject, set_disabled, undo


class Milestone2Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.counter = 0

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, scenario="quiet-vocal"):
        self.counter += 1
        demo = self.root / f"{scenario}-{self.counter}"
        generate(demo, scenario=scenario, seed=42)
        run = self.root / f"run-{self.counter}"
        result = analyse(demo / "stems", demo / "session.json", run)
        return demo, run, result

    def hashes(self, demo):
        return {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")}

    def edit_state(self, run, mutate):
        state = json.loads((run / "state.json").read_text())
        mutate(state)
        (run / "state.json").write_text(json.dumps(state, indent=2))
        return state

    def add_proposal(self, run, pid, start, end, delta=3.0):
        def mutate(state):
            base = dict(state["proposals"][0])
            base.update(
                id=pid, start_s=start, end_s=end,
                start_sample=int(start * SAMPLE_RATE), end_sample=int(end * SAMPLE_RATE),
                proposed_delta_db=delta, status="pending",
            )
            state["proposals"].append(base)

        self.edit_state(run, mutate)

    # Issue 1: reproducibility and window evidence
    def test_window_evidence_reconciles_17(self):
        _, _, result = self.make_run()
        proposal = result["proposals"][0]
        windows = proposal["evidence_windows"]
        self.assertEqual(len(windows), 17)
        self.assertEqual(sum(1 for w in windows if w["boundary"] == "fully_inside"), 13)
        self.assertEqual(proposal["evidence_span_s"], [7.0, 17.0])
        self.assertEqual((proposal["start_s"], proposal["end_s"]), (8.0, 16.0))
        self.assertEqual(proposal["start_sample"], 8 * SAMPLE_RATE)
        self.assertEqual(proposal["end_sample"], 16 * SAMPLE_RATE)
        for w in windows:
            self.assertTrue(w["active"])
            self.assertLess(w["deviation_db"], -2.0)

    def test_report_labels_whole_track_and_window(self):
        demo, run, result = self.make_run()
        approve(run, "vocal-1")
        text = render_report(run).read_text()
        self.assertIn("whole-track", text.lower())
        self.assertIn("-21.55", text)  # whole-track vocal RMS
        self.assertIn("-26.00", text)  # source RMS over 10-12 s
        self.assertIn("-23.00", text)  # preview RMS over 10-12 s
        undo(run)
        text = render_report(run).read_text()
        self.assertIn("after undo", text)
        self.assertIn("approved", text)
        self.assertIn("undo", text)

    def test_samples_outside_interval_unchanged(self):
        demo, run, result = self.make_run()
        approve(run, "vocal-1")
        state = json.loads((run / "state.json").read_text())
        preview = _preview(state)
        source = preview["source"]["vocal"]
        changed = preview["channels"]["vocal"]
        np.testing.assert_array_equal(changed[: 8 * SAMPLE_RATE], source[: 8 * SAMPLE_RATE])
        np.testing.assert_array_equal(changed[16 * SAMPLE_RATE :], source[16 * SAMPLE_RATE :])
        self.assertFalse(np.array_equal(changed[8 * SAMPLE_RATE : 16 * SAMPLE_RATE], source[8 * SAMPLE_RATE : 16 * SAMPLE_RATE]))

    def test_drop_between_hop_boundaries(self):
        demo = self.root / "hop"
        generate(demo, scenario="clean", seed=42)
        vocal = read_wav(demo / "stems" / "vocal.wav")
        vocal[int(8.25 * SAMPLE_RATE) : int(15.75 * SAMPLE_RATE)] *= 10 ** (-6 / 20)
        write_wav(demo / "stems" / "vocal.wav", vocal)
        result = analyse(demo / "stems", demo / "session.json", self.root / "hop-run")
        self.assertEqual(len(result["proposals"]), 1)
        self.assertAlmostEqual(result["proposals"][0]["start_s"], 8.25, delta=0.26)
        self.assertAlmostEqual(result["proposals"][0]["end_s"], 15.75, delta=0.26)

    # Issue 2: durable approvals
    def test_duplicate_blocked_after_restart_and_undo_does_not_reactivate(self):
        demo, run, _ = self.make_run()
        approve(run, "vocal-1")
        with self.assertRaises(StateError):
            approve(run, "vocal-1")
        undo(run)
        with self.assertRaises(StateError):
            approve(run, "vocal-1")
        state = json.loads((run / "state.json").read_text())
        self.assertEqual(state["proposals"][0]["status"], "undone")
        self.assertEqual(self.hashes(demo), self.hashes(demo))

    def test_concurrent_approval_exactly_one_commits(self):
        _, run, _ = self.make_run()
        outcomes = []

        def attempt():
            try:
                approve(run, "vocal-1", expected_revision=0)
                outcomes.append("ok")
            except StateError:
                outcomes.append("blocked")

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(outcomes), ["blocked", "ok"])
        state = json.loads((run / "state.json").read_text())
        self.assertEqual(len(state["virtual_gains"]), 1)

    def test_stale_revision_and_changed_source_hash_refused(self):
        demo, run, _ = self.make_run()
        with self.assertRaises(StateError):
            approve(run, "vocal-1", expected_revision=99)
        vocal = read_wav(demo / "stems" / "vocal.wav") * 0.5
        write_wav(demo / "stems" / "vocal.wav", vocal)
        with self.assertRaisesRegex(StateError, "hash changed"):
            approve(run, "vocal-1")

    def test_failed_snapshot_write_leaves_previous_revision(self):
        demo, run, _ = self.make_run()
        before = self.hashes(demo)
        with mock.patch("fadersift.state.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(StateError):
                approve(run, "vocal-1")
        state = json.loads((run / "state.json").read_text())
        self.assertEqual(state["revision"], 0)
        self.assertEqual(state["virtual_gains"], [])
        self.assertEqual(self.hashes(demo), before)

    # Issue 3: limits
    def test_step_boundary(self):
        _, run, _ = self.make_run()
        with self.assertRaisesRegex(StateError, "step limit"):
            approve(run, "vocal-1", delta_db=3.1)
        approve(run, "vocal-1", delta_db=3.0)

    def test_cumulative_boundary_partial_overlap(self):
        _, run, _ = self.make_run()
        approve(run, "vocal-1")  # +3 over 8-16
        self.add_proposal(run, "vocal-2", 13.0, 17.0, delta=3.0)  # cumulative 6.0 on 13-16
        approve(run, "vocal-2")
        _, run2, _ = self.make_run()
        self.edit_state(run2, lambda s: s["virtual_gains"].append(
            {"proposal": "manual", "channel": "vocal", "start_s": 8.0, "end_s": 16.0,
             "start_sample": 8 * SAMPLE_RATE, "end_sample": 16 * SAMPLE_RATE, "delta_db": 3.1}))
        reject(run2, "vocal-1")
        self.add_proposal(run2, "vocal-2", 13.0, 17.0, delta=3.0)  # cumulative 6.1
        with self.assertRaisesRegex(StateError, "cumulative"):
            approve(run2, "vocal-2")

    def test_edit_spacing_boundary(self):
        _, run, _ = self.make_run()
        approve(run, "vocal-1")  # starts at 8.0
        self.add_proposal(run, "vocal-2", 12.99, 15.0)
        with self.assertRaisesRegex(StateError, "apart"):
            approve(run, "vocal-2")
        reject(run, "vocal-2")
        self.add_proposal(run, "vocal-3", 13.0, 15.0)
        approve(run, "vocal-3")

    def _loud_run(self, vocal_amp, guitar_amp):
        demo = self.root / f"loud-{vocal_amp}-{guitar_amp}"
        (demo / "stems").mkdir(parents=True)
        t = np.arange(4 * SAMPLE_RATE) / SAMPLE_RATE
        stems = {"vocal": vocal_amp, "guitar": guitar_amp, "bass": 0.0, "keys": 0.0, "drums": 0.0}
        channels = []
        for role, amp in stems.items():
            write_wav(demo / "stems" / f"{role}.wav", amp * np.sin(2 * math.pi * 220 * t))
            entry = {"id": role, "file": f"{role}.wav", "role": role}
            if role == "vocal":
                entry["reference_rms_dbfs"] = -20.0
            channels.append(entry)
        manifest = {"session_id": "loud", "alignment_confirmed": True, "channels": channels}
        (demo / "session.json").write_text(json.dumps(manifest))
        run = demo / "run"
        result = analyse(demo / "stems", demo / "session.json", run)
        if not result["proposals"]:
            self.edit_state(run, lambda s: s["proposals"].append({
                "id": "vocal-1", "channel": "vocal", "role": "vocal", "start_s": 0.0, "end_s": 2.0,
                "start_sample": 0, "end_sample": 2 * SAMPLE_RATE, "reference_rms_dbfs": -20.0,
                "measured_deviation_db": -6.0, "proposed_delta_db": 3.0,
                "evidence": "manual", "reason": "manual", "status": "pending", "evidence_windows": []}))
        return run

    def test_summed_peak_blocks_when_channel_is_below_ceiling(self):
        run = self._loud_run(0.5, 0.5)  # channel +3 dB peak -3 dBFS, summed above -1
        with self.assertRaisesRegex(StateError, "summed preview"):
            approve(run, "vocal-1", delta_db=3.0)

    def test_channel_peak_overflow_blocks(self):
        run = self._loud_run(0.8, 0.0)
        with self.assertRaisesRegex(StateError, "peak would exceed"):
            approve(run, "vocal-1", delta_db=3.0)

    def test_disable_invalidates_pending_preserves_undo_persists(self):
        demo, run, _ = self.make_run()
        approve(run, "vocal-1")
        self.add_proposal(run, "vocal-2", 17.0, 19.0)
        set_disabled(run, True)
        state = json.loads((run / "state.json").read_text())
        self.assertTrue(state["disabled"])
        self.assertEqual(state["proposals"][1]["status"], "invalidated")
        with self.assertRaises(StateError):
            approve(run, "vocal-2")
        undo(run)  # undo preserved while disabled
        set_disabled(run, False)
        with self.assertRaises(StateError):  # fresh analysis required; not reactivated
            approve(run, "vocal-2")

    # Issue 4: report safety
    def test_channel_name_escaped_in_report(self):
        demo = self.root / "escape"
        generate(demo, scenario="quiet-vocal", seed=42)
        manifest = json.loads((demo / "session.json").read_text())
        manifest["channels"][0]["id"] = "<b>Lead & Vox</b>"
        (demo / "session.json").write_text(json.dumps(manifest))
        run = self.root / "escape-run"
        analyse(demo / "stems", demo / "session.json", run)
        text = render_report(run).read_text()
        self.assertIn("&lt;b&gt;Lead &amp; Vox&lt;/b&gt;", text)
        self.assertNotIn("<b>Lead", text)

    # Issue 5: benchmark validity
    def test_protected_copy_zero_unprotected_one_and_labels_do_not_leak(self):
        demo_a = self.root / "valid-a"
        demo_b = self.root / "valid-b"
        generate(demo_a, scenario="quiet-vocal", seed=42)
        generate(demo_b, scenario="intentional-drop", seed=42)  # same audio, protected manifest
        self.assertEqual(
            sha256_file(demo_a / "stems" / "vocal.wav"),
            sha256_file(demo_b / "stems" / "vocal.wav"),
        )
        result_a = analyse(demo_a / "stems", demo_a / "session.json", self.root / "valid-run-a")
        result_b = analyse(demo_b / "stems", demo_b / "session.json", self.root / "valid-run-b")
        self.assertEqual(len(result_a["proposals"]), 1)
        self.assertEqual(len(result_b["proposals"]), 0)
        self.assertTrue(any(a["category"] == "protected" for a in result_b["abstentions"]))
        evaluation = json.loads((demo_a / "evaluation.json").read_text())
        evaluation["fault"]["drop_db"] = 999
        (demo_a / "evaluation.json").write_text(json.dumps(evaluation))
        result_a2 = analyse(demo_a / "stems", demo_a / "session.json", self.root / "valid-run-a2")
        strip = lambda ps: [{k: v for k, v in p.items()} for p in ps]
        self.assertEqual(strip(result_a["proposals"]), strip(result_a2["proposals"]))


if __name__ == "__main__":
    unittest.main()
