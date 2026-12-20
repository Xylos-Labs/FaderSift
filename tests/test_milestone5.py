"""Milestone 5: audible export and manifest assistant."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from fadersift.audio import SAMPLE_RATE, read_wav, rms_dbfs, sha256_file, window_slice
from fadersift.export import export_run
from fadersift.generate import generate
from fadersift.manifest import init_manifest, validate_manifest
from fadersift.session import SessionError, analyse
from fadersift.state import StateError, approve, reject, undo

SR = SAMPLE_RATE


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, scenario="quiet-vocal"):
        demo = self.root / scenario
        generate(demo, scenario=scenario, seed=42)
        run = self.root / f"run-{scenario}"
        analyse(demo / "stems", demo / "session.json", run)
        return demo, run

    def test_approved_export_boundaries_and_levels(self):
        demo, run = self.make()
        approve(run, "vocal-1")
        out = self.root / "approved"
        comparison = export_run(run, out)
        self.assertEqual(comparison["revision"], 1)
        before = read_wav(out / "before.wav")
        after = read_wav(out / "after.wav")
        self.assertEqual(before.size, after.size)
        # Outside [8, 16) s the decoded mixes match exactly.
        self.assertTrue(np.array_equal(before[:8 * SR], after[:8 * SR]))
        self.assertTrue(np.array_equal(before[16 * SR:], after[16 * SR:]))
        self.assertFalse(np.array_equal(before[10 * SR:12 * SR], after[10 * SR:12 * SR]))
        self.assertTrue((out / "listen.html").exists())
        self.assertIn("before.wav", (out / "listen.html").read_text())

    def test_pending_rejected_undone_exports_identical(self):
        _, run = self.make()
        pending = export_run(run, self.root / "pending")
        self.assertEqual(pending["output_hashes"]["before.wav"], pending["output_hashes"]["after.wav"])
        reject(run, "vocal-1")
        rejected = export_run(run, self.root / "rejected")
        self.assertEqual(rejected["output_hashes"]["before.wav"], rejected["output_hashes"]["after.wav"])

        _, run2 = self.make("loud-bass")
        approve(run2, "bass-1")
        approved = export_run(run2, self.root / "bass-approved")
        self.assertNotEqual(approved["output_hashes"]["before.wav"], approved["output_hashes"]["after.wav"])
        undo(run2)
        undone = export_run(run2, self.root / "bass-undone")
        self.assertEqual(undone["output_hashes"]["before.wav"], undone["output_hashes"]["after.wav"])
        # Old export stays tied to its original revision.
        saved = json.loads((self.root / "bass-approved" / "comparison.json").read_text())
        self.assertEqual(saved["revision"], 1)

    def test_repeated_export_identical_and_destination_rules(self):
        _, run = self.make()
        approve(run, "vocal-1")
        first = export_run(run, self.root / "one")
        second = export_run(run, self.root / "two")
        self.assertEqual(first["output_hashes"], second["output_hashes"])
        with self.assertRaises(StateError):
            export_run(run, self.root / "one")
        with self.assertRaises(StateError):
            export_run(run, run / "inside")

    def test_mutated_source_blocks_export_without_partial_folder(self):
        demo, run = self.make()
        approve(run, "vocal-1")
        vocal = demo / "stems" / "vocal.wav"
        data = bytearray(vocal.read_bytes())
        data[-1] ^= 1
        vocal.write_bytes(bytes(data))
        with self.assertRaises(StateError):
            export_run(run, self.root / "blocked")
        self.assertFalse((self.root / "blocked").exists())


class ManifestAssistantTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.demo = self.root / "demo"
        generate(self.demo, scenario="quiet-vocal", seed=42)

    def tearDown(self):
        self.tmp.cleanup()

    def test_init_then_validate_requires_confirmation(self):
        out = self.root / "session.json"
        manifest = init_manifest(self.demo / "stems", out)
        self.assertFalse(manifest["alignment_confirmed"])
        with self.assertRaises(SessionError):
            init_manifest(self.demo / "stems", out)
        with self.assertRaises(SessionError):
            validate_manifest(self.demo / "stems", out)
        manifest["alignment_confirmed"] = True
        out.write_text(json.dumps(manifest))
        validated = validate_manifest(self.demo / "stems", out)
        self.assertEqual(len(validated["channels"]), 5)
        # No references by default: measurements only, no proposals.
        result = analyse(self.demo / "stems", out, self.root / "run")
        self.assertEqual(result["proposals"], [])

    def test_validate_rejects_duplicate_ids_and_escapes(self):
        out = self.root / "bad.json"
        manifest = init_manifest(self.demo / "stems", out)
        manifest["alignment_confirmed"] = True
        manifest["channels"][1]["id"] = manifest["channels"][0]["id"]
        out.write_text(json.dumps(manifest))
        with self.assertRaises(SessionError):
            validate_manifest(self.demo / "stems", out)
        manifest["channels"][1]["id"] = "other"
        manifest["channels"][1]["file"] = "../outside.wav"
        out.write_text(json.dumps(manifest))
        with self.assertRaises(SessionError):
            validate_manifest(self.demo / "stems", out)


if __name__ == "__main__":
    unittest.main()
