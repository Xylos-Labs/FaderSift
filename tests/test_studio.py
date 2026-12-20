import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from fadersift.studio import Studio, make_handler


class StudioTest(unittest.TestCase):
    def test_dashboard_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Studio(Path(tmp))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(studio, "test-token"))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urllib.request.urlopen(f"{base}/?token=test-token") as r:
                    self.assertIn("FaderSift Studio", r.read().decode())
                with self.assertRaises(Exception):
                    urllib.request.urlopen(f"{base}/api/state?token=wrong")
                with urllib.request.urlopen(f"{base}/api/state?token=test-token") as r:
                    state = json.loads(r.read())
                self.assertEqual(len(state["channels"]), 5)
                self.assertEqual(state["proposals"][0]["status"], "pending")
                req = urllib.request.Request(
                    f"{base}/api/approve?token=test-token",
                    data=json.dumps({"id": "vocal-1", "revision": 0}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req) as r:
                    state = json.loads(r.read())
                self.assertEqual(state["revision"], 1)
                self.assertEqual(state["proposals"][0]["status"], "approved")
                with urllib.request.urlopen(f"{base}/audio/after.wav?token=test-token") as r:
                    self.assertEqual(r.headers.get_content_type(), "audio/wav")
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
