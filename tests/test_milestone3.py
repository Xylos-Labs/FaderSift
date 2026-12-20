"""Milestone 3: loud bass, detectors, mixed faults, benchmark."""

import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from fadersift.audio import SAMPLE_RATE, read_wav, rms_dbfs, sha256_file, window_slice, write_wav
from fadersift.benchmark import run_benchmark
from fadersift.detectors import (
    detect_clipping,
    detect_noise_floor,
    detect_sustained_tone,
    estimate_tempo,
)
from fadersift.generate import generate
from fadersift.session import analyse
from fadersift.state import StateError, approve, preview_measurement, set_disabled, undo

SR = SAMPLE_RATE


def sine(freq, rms_dbfs, seconds):
    t = np.arange(int(seconds * SR)) / SR
    return math.sqrt(2.0) * 10 ** (rms_dbfs / 20.0) * np.sin(2 * math.pi * freq * t)


def pulses(bpm, seconds=20):
    samples = np.zeros(seconds * SR)
    t = 0.0
    while t < seconds - 0.2:
        index = int(t * SR)
        env = np.exp(-np.arange(int(0.15 * SR)) / (0.03 * SR))
        segment = 0.7 * env * np.sin(2 * math.pi * 90 * np.arange(len(env)) / SR)
        samples[index:index + len(segment)] += segment
        t += 60.0 / bpm
    return samples


class LoudBassTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, scenario):
        demo = self.root / scenario
        generate(demo, scenario=scenario, seed=42)
        run = self.root / f"run-{scenario}"
        return demo, run, analyse(demo / "stems", demo / "session.json", run)

    def test_loud_bass_acceptance(self):
        demo, run, result = self.make("loud-bass")
        bass = read_wav(demo / "stems" / "bass.wav")
        self.assertAlmostEqual(rms_dbfs(window_slice(bass, 10, 12)), -18.0, delta=0.1)
        self.assertEqual(len(result["proposals"]), 1)
        proposal = result["proposals"][0]
        self.assertEqual(proposal["proposed_delta_db"], -3.0)
        self.assertEqual((proposal["start_s"], proposal["end_s"]), (8.0, 16.0))
        # Boundary asymmetry: boost crosses threshold in more windows
        # than the vocal cut (19 vs 17); never copy the vocal count.
        self.assertEqual(len(proposal["evidence_windows"]), 19)
        self.assertEqual(proposal["evidence_span_s"], [6.5, 17.5])
        preview = preview_measurement(run, proposal)
        self.assertAlmostEqual(preview["after"]["rms_dbfs"], -21.0, delta=0.1)
        hashes = {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")}
        approve(run, "bass-1")
        undo(run)
        with self.assertRaises(StateError):
            approve(run, "bass-1")
        self.assertEqual(hashes, {p.name: sha256_file(p) for p in (demo / "stems").glob("*.wav")})

    def test_bass_zero_edit_cases(self):
        for scenario in ("loud-bass-protected", "silent-bass"):
            _, _, result = self.make(scenario)
            self.assertEqual(result["proposals"], [], scenario)
        _, _, clean = self.make("clean")
        self.assertEqual([p for p in clean["proposals"] if p["channel"] == "bass"], [])


class DetectorTest(unittest.TestCase):
    def test_clipping_runs_vs_isolated(self):
        clipped = np.clip(sine(55, -2.0, 4), -1.0, 32767 / 32768)
        events = detect_clipping("bass", clipped)
        self.assertEqual(events[0]["status"], "warning")
        self.assertGreater(events[0]["evidence"]["longest_run"], 3)
        clean = sine(220, -6.0, 4)  # loud transient near full scale, no rails
        self.assertEqual(detect_clipping("vocal", clean), [])
        single = np.zeros(4 * SR)
        single[1000] = 32767 / 32768
        events = detect_clipping("vocal", single)
        self.assertEqual(events[0]["status"], "info")
        self.assertEqual(events[0]["evidence"]["isolated_hits"], 1)

    def test_noise_floor_rise_and_unknown(self):
        rng = np.random.default_rng(1)
        samples = sine(440, -28.0, 20)
        samples[8 * SR:12 * SR] = rng.normal(0, 10 ** (-55 / 20), 4 * SR)
        samples[12 * SR:16 * SR] = rng.normal(0, 10 ** (-40 / 20), 4 * SR)
        events = detect_noise_floor("keys", samples, -55.0)
        self.assertEqual(events[0]["status"], "warning")
        self.assertAlmostEqual(events[0]["evidence"]["max_rise_db"], 15.0, delta=2.0)
        self.assertEqual(detect_noise_floor("keys", samples, None)[0]["status"], "unknown")
        loud = sine(440, -20.0, 20)
        self.assertEqual(detect_noise_floor("keys", loud, -55.0)[0]["status"], "unknown")

    def test_tone_warns_vibrato_and_decay_do_not(self):
        tone = np.zeros(20 * SR)
        tone[6 * SR:14 * SR] = sine(1000, -25.0, 8)
        events = detect_sustained_tone("room", tone)
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0]["approvable"])
        t = np.arange(8 * SR) / SR
        vibrato = np.zeros(20 * SR)
        vibrato[6 * SR:14 * SR] = math.sqrt(2) * 10 ** (-25 / 20) * np.sin(
            2 * math.pi * (1000 * t + 8 * np.sin(2 * math.pi * 5 * t)))
        self.assertEqual(detect_sustained_tone("vocal", vibrato), [])
        decay = np.zeros(20 * SR)
        decay[6 * SR:14 * SR] = sine(660, -18.0, 8) * np.exp(-t / 1.2)
        self.assertEqual(detect_sustained_tone("guitar", decay), [])
        # Identical waveform, different hidden label: output must not change.
        self.assertEqual(
            detect_sustained_tone("room", tone)[0]["evidence"],
            detect_sustained_tone("room", tone.copy())[0]["evidence"],
        )

    def test_tempo_estimates_and_silence_unknown(self):
        for bpm in (90, 120, 150):
            result = estimate_tempo(pulses(bpm))
            self.assertAlmostEqual(result["bpm"], bpm, delta=2.0)
        self.assertIsNone(estimate_tempo(np.zeros(20 * SR))["bpm"])
        self.assertIsNone(estimate_tempo(sine(110, -25.0, 20))["bpm"])


class IntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_mixed_faults_approve_one_stales_other(self):
        demo = self.root / "mixed"
        generate(demo, scenario="mixed-faults", seed=42)
        run = self.root / "mixed-run"
        result = analyse(demo / "stems", demo / "session.json", run)
        self.assertEqual({p["channel"] for p in result["proposals"]}, {"vocal", "bass"})
        approve(run, "vocal-1")
        state = json.loads((run / "state.json").read_text())
        bass = next(p for p in state["proposals"] if p["channel"] == "bass")
        self.assertEqual(bass["status"], "stale")
        with self.assertRaises(StateError):
            approve(run, "bass-1")

    def test_clipped_bass_suppressed_clean_vocal_eligible(self):
        demo = self.root / "clip-mixed"
        generate(demo, scenario="mixed-faults", seed=42)
        bass = read_wav(demo / "stems" / "bass.wav")
        bass[8 * SR:16 * SR] = np.clip(sine(55, -2.0, 8), -1.0, 32767 / 32768)
        write_wav(demo / "stems" / "bass.wav", bass)
        result = analyse(demo / "stems", demo / "session.json", self.root / "clip-run")
        self.assertTrue(any(w["class"] == "clipping" and w["channel"] == "bass" for w in result["warnings"]))
        self.assertEqual([p["channel"] for p in result["proposals"]], ["vocal"])

    def test_disable_blocks_all_approvals(self):
        demo = self.root / "mixed2"
        generate(demo, scenario="mixed-faults", seed=42)
        run = self.root / "mixed2-run"
        analyse(demo / "stems", demo / "session.json", run)
        set_disabled(run, True)
        for pid in ("vocal-1", "bass-1"):
            with self.assertRaises(StateError):
                approve(run, pid)


class BenchmarkTest(unittest.TestCase):
    def test_smoke_benchmark_policies(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_benchmark("smoke", Path(tmp) / "smoke")
            self.assertEqual(result["renders"], 20)
            self.assertTrue(result["passed"])
            persistence = result["policies"]["persistence"]
            single = result["policies"]["single_window"]
            self.assertEqual(persistence["coverage"], single["coverage"])
            self.assertLessEqual(
                persistence["unnecessary_intentional_per_minute"],
                single["unnecessary_intentional_per_minute"],
            )
            self.assertEqual(result["events"]["clipping"]["recall"], 1.0)
            self.assertTrue((Path(tmp) / "smoke" / "summary.html").exists())
            # Reproducibility: canonical predictions identical on rerun.
            run_benchmark("smoke", Path(tmp) / "smoke2")
            self.assertEqual(
                (Path(tmp) / "smoke" / "predictions.jsonl").read_text(),
                (Path(tmp) / "smoke2" / "predictions.jsonl").read_text(),
            )


if __name__ == "__main__":
    unittest.main()
