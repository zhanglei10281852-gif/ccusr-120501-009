"""两套现有消费端从同一场数据实际核对取回与更正分发。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from icetimer.archive import build_bundle, verify_bundle
from icetimer.service import TimingService

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
LEGACY = ROOT / "compat" / "legacy_score.py"
PACKET = ROOT / "compat" / "review_packet.py"


def run_consumer(script, artifact):
    proc = subprocess.run(
        [sys.executable, str(script), str(artifact)],
        capture_output=True, text=True, cwd=ROOT)
    return proc


class LegacyDeskConsumer(unittest.TestCase):
    def test_reads_fixture_cards(self):
        proc = run_consumer(LEGACY, FIXTURES / "old-award.bin")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual((got["run"], got["mode"]), (23, 0))
        self.assertEqual(got["range"], [1390, 1416])

    def test_reads_service_emitted_run59_card(self):
        service = TimingService(FIXTURES)
        service.ingest_all_native()
        card = service.next_round_card()
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "run59.bin"
            out.write_bytes(card.encode())
            proc = run_consumer(LEGACY, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual((got["run"], got["mode"]), (59, 1))
        self.assertEqual(got["range"], [707, 709])

    def test_rejects_tampered_card(self):
        raw = bytearray((FIXTURES / "old-award.bin").read_bytes())
        raw[10] ^= 0x01
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.bin"
            bad.write_bytes(bytes(raw))
            proc = run_consumer(LEGACY, bad)
        self.assertNotEqual(proc.returncode, 0)


class ArchiveStationConsumer(unittest.TestCase):
    def test_reads_fixture_bundles(self):
        proc = run_consumer(PACKET, FIXTURES / "old-round.zip")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual((got["run"], got["rights"]), (23, "legacy-display-only"))

    def test_reads_service_emitted_run59_bundle(self):
        service = TimingService(FIXTURES)
        service.ingest_all_native()
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "run59.zip"
            service.next_round_bundle(out)
            proc = run_consumer(PACKET, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual((got["run"], got["rights"]), (59, "desk-south"))
        self.assertEqual(got["captured_frame"], 56)


class CorrectionDistribution(unittest.TestCase):
    """局部改版提交后：两个消费端各自重新核对；旧卡在对方领到新版前可查。"""

    def test_revision_flow(self):
        service = TimingService(FIXTURES)
        service.ingest_all_native()
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            # 低精度合法数据先在旧读取端完成报领
            low_card = service.next_round_card()
            low_path = d / "r1.bin"
            low_path.write_bytes(low_card.encode())
            first = json.loads(run_consumer(LEGACY, low_path).stdout)
            self.assertEqual(first["run"], 59)

            # 实际新门采到对应选手后，局部改版提交给近端档案端
            frame = service.assembler.frames[(7, 8, 56)]
            r2 = d / "r2.zip"
            build_bundle(r2, {"run": 59, "edition": "south-59-r2",
                              "rights": "desk-south", "captured_frame": 56,
                              "note": "局部改版：补采门界读回"},
                         {"finish.pgm": frame.to_pgm()})
            got = json.loads(run_consumer(PACKET, r2).stdout)
            self.assertEqual(got["edition"], "south-59-r2")

            # 旧台在真正领到新版前仍可读原成绩
            again = json.loads(run_consumer(LEGACY, low_path).stdout)
            self.assertEqual(again, first)


if __name__ == "__main__":
    unittest.main()
