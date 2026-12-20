import unittest

from fadersift.osc import MixerLink, MixerSimulator, db_to_fader, decode, encode, fader_address, fader_to_db


class OscTests(unittest.TestCase):
    def test_roundtrip(self):
        address, value = decode(encode("/ch/1/fdr", 0.75))
        self.assertEqual(address, "/ch/1/fdr")
        self.assertAlmostEqual(value, 0.75, places=5)

    def test_profiles(self):
        self.assertEqual(fader_address("wing", 3), "/ch/3/fdr")
        self.assertEqual(fader_address("x32", 3), "/ch/03/mix/fader")

    def test_db_mapping_bounds(self):
        # WING takes the dB value itself.
        self.assertEqual(db_to_fader(-3.0, "wing"), -3.0)
        self.assertEqual(db_to_fader(-200, "wing"), -144.0)
        # X32 piecewise fader law anchors.
        self.assertAlmostEqual(db_to_fader(0, "x32"), 0.75, places=5)
        self.assertAlmostEqual(db_to_fader(-10, "x32"), 0.5, places=5)
        self.assertAlmostEqual(db_to_fader(10, "x32"), 1.0, places=5)
        self.assertEqual(db_to_fader(-120, "x32"), 0.0)

    def test_step_limit(self):
        link = MixerLink()
        with self.assertRaises(ValueError):
            link.set_fader_db(1, -20.0, -10.0)
        record = link.set_fader_db(1, -20.0, -17.0)
        self.assertTrue(record["dry_run"])

    def test_fader_roundtrip(self):
        for profile in ("wing", "x32"):
            for db in (10, 0, -10, -30, -60):
                self.assertAlmostEqual(fader_to_db(db_to_fader(db, profile), profile), db, places=4)

    def test_readback_requires_connection(self):
        with self.assertRaises(ValueError):
            MixerLink().read_fader_db(1)

    def test_simulator_receives_write(self):
        try:
            simulator = MixerSimulator()
        except PermissionError:
            self.skipTest("UDP not permitted in this environment")
        try:
            link = MixerLink(host="127.0.0.1", port=simulator.port, dry_run=False)
            try:
                link.set_fader_db(2, -20.0, -18.0)
            except PermissionError:
                self.skipTest("UDP send not permitted in this environment")
            message = simulator.poll()
            self.assertEqual(message[0], "/ch/2/fdr")
            link.close()
        finally:
            simulator.close()


if __name__ == "__main__":
    unittest.main()
