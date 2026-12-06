"""HTTP 部署端口的联调：查询、迟来分片补录、申诉办理。"""
import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from icetimer.server import make_handler
from icetimer.service import TimingService

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class ApiCase(unittest.TestCase):
    """每个用例一套独立服务，互不污染。"""

    @classmethod
    def setUpClass(cls):
        cls.service = TimingService(ROOT)
        cls.service.ingest_all_native()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         make_handler(cls.service))
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}{path}") as resp:
            return json.loads(resp.read())

    def post(self, path, doc):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(doc).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())


class ReadOnlyApi(ApiCase):
    def test_health(self):
        self.assertEqual(self.get("/health"), {"ok": True})

    def test_queries_are_separate(self):
        warmups = self.get("/query/warmups")
        self.assertEqual(len(warmups), 1)
        self.assertEqual(warmups[0]["site"], "warmup-return")
        starts = self.get("/query/starts")
        self.assertTrue(any(s["site"] == "north-start" for s in starts))
        crossings = self.get("/query/crossings")
        self.assertTrue(any(c["site"] == "north-finish" for c in crossings))
        frames = self.get("/query/frames")
        f29 = [f for f in frames if f["frame"] == 29]
        self.assertEqual(f29[0]["missing"], [0])  # 迟来分片未到时缺 part 0

    def test_segment_endpoint(self):
        seg = self.get("/segments/48")
        self.assertEqual(seg["split"], [1474, 1479])
        self.assertEqual(seg["precision"], "engineering-precision")


class MutationApi(ApiCase):
    def test_late_fragment_then_appeal(self):
        later = json.loads((ROOT / "later-fragments.json").read_text())
        got = self.post("/ingest/late-fragment", {
            "datagram_hex": later["fragments"][0],
            "dealer": later["dealer"], "take_at": later["take_at"]})
        self.assertTrue(got["registered"]["payload"]["frame_complete"])
        frames = self.get("/query/frames")
        f29 = [f for f in frames if f["frame"] == 29]
        self.assertTrue(f29[0]["complete"])
        self.assertTrue(f29[0]["arrived_late"])
        appeal = self.post("/appeals", {})
        self.assertEqual(appeal["status"], "unproven-partial")
        self.assertFalse(appeal["violation_provable"])
        rankings = self.get("/query/rankings")
        self.assertIn("pending-independent",
                      {r["category"] for r in rankings})


if __name__ == "__main__":
    unittest.main()
