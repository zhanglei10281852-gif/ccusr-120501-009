"""协议层联调：串行流跨边界、重启重计、相机分片、脚环、计时卡、归档包。"""
import json
import struct
import unittest
import zlib
from pathlib import Path

from icetimer.archive import build_bundle, verify_bundle
from icetimer.camera import Datagram, FrameAssembler
from icetimer.cards import RankMode, ResultCard
from icetimer.intervals import Iv
from icetimer.legacy import LegacyParser, count_resets, segment_boots
from icetimer.wearables import parse_records

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class LegacyStream(unittest.TestCase):
    def setUp(self):
        self.data = (ROOT / "legacy-gates.bin").read_bytes()

    def test_every_two_way_split_yields_same_events(self):
        ref = LegacyParser()
        want = ref.feed(self.data)
        self.assertEqual(len(want), 6)
        for cut in range(len(self.data) + 1):
            p = LegacyParser()
            got = p.feed(self.data[:cut]) + p.feed(self.data[cut:])
            self.assertEqual(got, want, f"切分点 {cut} 结果不一致")

    def test_three_way_split_and_trailing_garbage(self):
        p = LegacyParser()
        got = p.feed(self.data[:7]) + p.feed(self.data[7:40]) + p.feed(self.data[40:])
        got += p.feed(b"\x00\xad")  # 半个魔数留在缓冲里
        got += p.feed(b"\x85")      # 补齐后也不构成完整包
        self.assertEqual(len(got), 6)

    def test_restart_recounts_from_zero(self):
        events = LegacyParser().feed(self.data)
        segs = segment_boots(events)
        det1 = [s for s in segs if s.detector == 1]
        self.assertEqual(len(det1), 2)
        self.assertEqual(det1[0].boot, 3)
        self.assertFalse(det1[0].restarted)
        self.assertEqual(det1[1].boot, 4)
        self.assertTrue(det1[1].restarted)          # 重启
        self.assertEqual(det1[1].events[0].seq, 0)  # 从零重计
        self.assertEqual(count_resets(events), [])

    def test_corrupted_packet_is_skipped_and_resynced(self):
        bad = bytearray(self.data)
        bad[20] ^= 0xFF  # 破坏第二包 CRC
        events = LegacyParser().feed(bytes(bad))
        self.assertEqual(len(events), 5)
        self.assertEqual([e.seq for e in events], [251, 253, 0, 50, 51])


class CameraFrames(unittest.TestCase):
    def setUp(self):
        self.received = json.loads((ROOT / "received-frames.json").read_text())
        self.later = json.loads((ROOT / "later-fragments.json").read_text())

    def assemble(self):
        asm = FrameAssembler()
        for item in self.received:
            asm.feed(bytes.fromhex(item["datagram_hex"]),
                     received=Iv(*item["received_range"]))
        return asm

    def test_out_of_order_parts_reassemble(self):
        asm = self.assemble()
        f28 = asm.frames[(4, 6, 28)]
        self.assertTrue(f28.complete)
        self.assertEqual(f28.to_pgm(), (ROOT / "frame-28.pgm").read_bytes())

    def test_frame29_waits_for_late_fragment(self):
        asm = self.assemble()
        f29 = asm.frames[(4, 6, 29)]
        self.assertFalse(f29.complete)
        self.assertEqual(f29.missing, [0])
        # 复议员 9600 才取回 part 0
        asm.feed(bytes.fromhex(self.later["fragments"][0]),
                 dealer=self.later["dealer"], take_at=self.later["take_at"])
        self.assertTrue(f29.complete)
        self.assertTrue(f29.arrived_late)
        self.assertEqual(f29.to_pgm(), (ROOT / "frame-29.pgm").read_bytes())

    def test_datagram_validation(self):
        with self.assertRaises(ValueError):
            Datagram.parse(b"\x00\x01")
        with self.assertRaises(ValueError):
            Datagram.parse(bytes.fromhex("00" * 15 + "00"))  # 空分片

    def test_duplicate_part_rejected(self):
        asm = self.assemble()
        raw = bytes.fromhex(self.received[0]["datagram_hex"])
        with self.assertRaises(ValueError):
            asm.feed(raw)


class WearableRecords(unittest.TestCase):
    def test_parse_and_crc(self):
        recs = parse_records((ROOT / "wearables.bin").read_bytes())
        self.assertEqual(len(recs), 9)
        self.assertEqual({r.wearable for r in recs}, {51, 52})
        boots51 = {r.boot for r in recs if r.wearable == 51}
        self.assertEqual(boots51, {4, 5})  # 换租借人未归零：两段缓存并存

    def test_bad_crc_rejected(self):
        raw = bytearray((ROOT / "wearables.bin").read_bytes())
        raw[5] ^= 0x01
        with self.assertRaises(ValueError):
            parse_records(bytes(raw))


class ResultCards(unittest.TestCase):
    def test_decode_fixtures(self):
        old = ResultCard.decode((ROOT / "old-award.bin").read_bytes())
        self.assertEqual((old.run, old.mode), (23, RankMode.INTERVAL_ONLY))
        self.assertEqual(old.split.as_list(), [1390, 1416])
        nxt = ResultCard.decode((ROOT / "next-race-59.bin").read_bytes())
        self.assertEqual((nxt.generation, nxt.run), (18, 59))
        self.assertEqual(nxt.split.as_list(), [707, 709])
        self.assertEqual((nxt.frame_id, nxt.mode), (56, RankMode.PRECISION_REVIEW))

    def test_roundtrip_and_tamper(self):
        card = ResultCard(18, 59, Iv(707, 709), 56, RankMode.PRECISION_REVIEW)
        raw = card.encode()
        self.assertEqual(ResultCard.decode(raw), card)
        with self.assertRaises(ValueError):
            ResultCard.decode(raw[:-1] + b"\x00")


class Bundles(unittest.TestCase):
    def test_verify_fixture_bundles(self):
        m_old = verify_bundle(ROOT / "old-round.zip")
        self.assertEqual((m_old["run"], m_old["rights"]), (23, "legacy-display-only"))
        m_cur = verify_bundle(ROOT / "review-current.zip")
        self.assertEqual((m_cur["run"], m_cur["rights"]), (48, "desk-north"))
        m_59 = verify_bundle(ROOT / "next-race-59.zip")
        self.assertEqual((m_59["run"], m_59["captured_frame"]), (59, 56))

    def test_roundtrip_and_rejections(self):
        tmp = Path(self._testMethodName + ".zip")
        try:
            build_bundle(tmp, {"run": 1, "rights": "desk-x"}, {"a.pgm": b"P5\n1 1\n255\n\x00"})
            self.assertEqual(verify_bundle(tmp)["run"], 1)
            # 目录外来件
            import zipfile
            with zipfile.ZipFile(tmp, "a") as z:
                z.writestr("extra.bin", b"x")
            with self.assertRaises(ValueError):
                verify_bundle(tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def test_tampered_object_rejected(self):
        tmp = Path("tampered.zip")
        try:
            build_bundle(tmp, {"run": 2, "rights": "desk-y"}, {"b.pgm": b"12345"})
            import zipfile
            # 重写内容但保留旧目录摘要
            with zipfile.ZipFile(tmp, "a") as z:
                z.writestr("b.pgm", b"XXXXX")
            with self.assertRaises(ValueError):
                verify_bundle(tmp)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
