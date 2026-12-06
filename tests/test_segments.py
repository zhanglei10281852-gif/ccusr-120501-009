"""时钟换算、站点映射、分段有效性与去重规则。"""
import unittest
from pathlib import Path

from icetimer.clocks import ClockBook
from icetimer.intervals import Iv
from icetimer.legacy import LegacyParser
from icetimer.newtimer import NewTimerLog, parse_ndjson
from icetimer.service import DuplicateEvidence, TimingService

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class ClockConversion(unittest.TestCase):
    def setUp(self):
        self.service = TimingService(ROOT)

    def test_linear_conversion_width_preserved(self):
        # ctr-1 boot 3: tick 10 ↔ [8004,8007] → tick 1404 保持 3ms 宽
        iv = self.service.clocks.to_common("ctr-1", 3, 1404)
        self.assertEqual(iv.as_list(), [9398, 9401])

    def test_unknown_device_stays_unknown(self):
        self.assertIsNone(self.service.clocks.to_common("cam-7", 8, 798))
        self.assertIsNone(self.service.clocks.to_common("nobody", 0, 0))

    def test_conflicting_anchors_stay_unknown(self):
        clocks = ClockBook()
        clocks.add("d", 1, 10, Iv(100, 102))
        clocks.add("d", 1, 20, Iv(500, 502))  # 与上一锚点矛盾
        self.assertIsNone(clocks.to_common("d", 1, 30))


class SiteMapping(unittest.TestCase):
    def setUp(self):
        self.service = TimingService(ROOT)
        self.items = self.service.ingest_legacy_stream(
            (ROOT / "legacy-gates.bin").read_bytes())

    def test_restart_remaps_input_meaning(self):
        by_key = {(i.key[1], i.key[2], i.key[3]): i for i in self.items}
        # boot 3 的 input 4 是北线起点；boot 4 同一输入变成热身回程
        self.assertEqual(by_key[(1, 3, 251)].site, "north-start")
        self.assertEqual(by_key[(1, 4, 0)].site, "warmup-return")
        self.assertEqual(by_key[(2, 10, 50)].site, "south-gate")

    def test_edges_get_common_time_and_route(self):
        by_key = {(i.key[1], i.key[2], i.key[3]): i for i in self.items}
        self.assertEqual(by_key[(1, 3, 251)].common.as_list(), [8004, 8007])
        self.assertEqual(by_key[(1, 3, 251)].payload["route"], "track-A")
        self.assertEqual(by_key[(1, 4, 0)].common.as_list(), [9190, 9200])
        self.assertEqual(by_key[(1, 4, 0)].payload["route"], "track-B")

    def test_queries_split_warmup_start_crossing(self):
        self.assertEqual(len(self.service.warmups()), 1)
        starts = self.service.official_starts()
        self.assertTrue(any(e.site == "north-start" for e in starts))
        crossings = self.service.crossings()
        self.assertTrue(any(e.site == "north-finish" for e in crossings))
        self.assertTrue(any(e.site == "south-gate" for e in crossings))
        # 热身回程不算正式出发也不算过线
        self.assertFalse(any(e.site == "warmup-return" for e in starts))
        self.assertFalse(any(e.site == "warmup-return" for e in crossings))


class Deduplication(unittest.TestCase):
    def test_route_change_cannot_clone_arrivals(self):
        service = TimingService(ROOT)
        raw = (ROOT / "legacy-gates.bin").read_bytes()
        first = service.ingest_legacy_stream(raw)
        self.assertEqual(len(first), 6)
        # 改线路（track-A→B 已于 8310 生效）后同一批沿不得复制成另一轮抵达
        with self.assertRaises(DuplicateEvidence):
            service.ingest_legacy_stream(raw)


class NewTimerScope(unittest.TestCase):
    def setUp(self):
        text = (ROOT / "armed-controls.ndjson").read_text(encoding="utf-8")
        self.log = NewTimerLog(parse_ndjson(text))

    def test_chain_in_scope(self):
        self.assertTrue(self.log.chain_ok(52, 17, 7))
        scoped = self.log.scoped(52, 17, 7)
        self.assertEqual([e.event for e in scoped],
                         ["command_set", "armed", "beam-crossing"])

    def test_no_writeback_across_epoch_boot(self):
        # epoch 18/boot 8 的事件不回写 run 52 的旧组
        scoped = self.log.scoped(52, 17, 7)
        self.assertFalse(any(e.epoch == 18 for e in scoped))
        foreign = [e for e in self.log.events if e.epoch == 18]
        self.assertTrue(all(e.run == 59 for e in foreign))


class PairingRules(unittest.TestCase):
    def test_no_pairing_by_arrival_order_alone(self):
        # 构造两条无条次绑定的相邻沿：只允许按 run/条次配对
        from icetimer.segments import Entry, build_segment
        entry = Entry(48, "lane-north", "review")
        seg = build_segment(entry, Iv(8004, 8007), Iv(9481, 9483), 5, 22)
        self.assertEqual(seg.split.as_list(), [1474, 1479])
        # 时序不成立（终点早于起点）直接拒绝
        with self.assertRaises(ValueError):
            build_segment(entry, Iv(9481, 9483), Iv(8004, 8007), 5, 22)


if __name__ == "__main__":
    unittest.main()
