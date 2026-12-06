"""固定前序：参考装置一次一个方向的两套完整安排。"""
import unittest
from pathlib import Path

from icetimer.scenario import (
    Preamble, build_plan, compare, reference_fits_both,
)
from icetimer.segments import FULL, RANGE
from icetimer.service import TimingService

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class BothChoicesDeliver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pre = Preamble.load(ROOT)
        cls.north = build_plan(cls.pre, "when_reference_north")
        cls.south = build_plan(cls.pre, "when_reference_south")

    def test_both_choices_meet_all_commitments(self):
        # 两组至少一份可核验最低结果 + 至少一份完成精度，且如期
        self.assertEqual(self.north.problems(self.pre), [])
        self.assertEqual(self.south.problems(self.pre), [])

    def test_reference_one_direction_per_shift(self):
        self.assertFalse(reference_fits_both(self.pre))  # 一次走不了两个方向
        ref = self.pre.schedule["reference"]
        for plan in (self.north, self.south):
            self.assertGreaterEqual(plan.deployment.lo, ref["deployment_window"][0])
            self.assertLessEqual(plan.deployment.hi, ref["deployment_window"][1])
            self.assertGreaterEqual(plan.deployment.width,
                                    ref["time_each_direction_ms"])

    def test_choice_north_values(self):
        p = self.north
        self.assertEqual(p.verified_run, 48)
        self.assertEqual(p.deployment.as_list(), [8230, 8820])
        r48 = p.runs[48].result
        self.assertEqual(r48.start.as_list(), [8004, 8007])
        self.assertEqual(r48.finish.as_list(), [9481, 9483])
        self.assertEqual(r48.split.as_list(), [1474, 1479])  # 宽 5：完成精度
        self.assertEqual(r48.precision, FULL)
        r52 = p.runs[52].result
        self.assertEqual(r52.split.as_list(), [989, 1014])   # 宽 25：最低可核验
        self.assertEqual(r52.precision, RANGE)
        # 与 conditional-captures 的来件互证
        caps = self.pre.captures["when_reference_north"]
        self.assertEqual(r48.finish.as_list(), caps["north_precise_finish"])
        self.assertEqual(r52.start.as_list(), caps["south_minimum_release"])
        self.assertEqual(r52.finish.as_list(), caps["south_result"])

    def test_choice_south_values(self):
        p = self.south
        self.assertEqual(p.verified_run, 52)
        self.assertEqual(p.deployment.as_list(), [8240, 8830])
        r52 = p.runs[52].result
        self.assertEqual(r52.start.as_list(), [8840, 8842])
        self.assertEqual(r52.finish.as_list(), [9510, 9512])
        self.assertEqual(r52.split.as_list(), [668, 672])    # 宽 4：完成精度
        self.assertEqual(r52.precision, FULL)
        r48 = p.runs[48].result
        self.assertEqual(r48.split.as_list(), [1443, 1465])  # 宽 22：最低可核验
        self.assertEqual(r48.precision, RANGE)
        caps = self.pre.captures["when_reference_south"]
        self.assertEqual(r52.start.as_list(), caps["south_precise_start"])
        self.assertEqual(r48.start.as_list(), caps["north_minimum_start"])
        self.assertEqual(r48.finish.as_list(), caps["north_result"])

    def test_real_differences_between_choices(self):
        diff = compare(self.north, self.south)
        # 下一次实机发令窗口不同
        self.assertNotEqual(diff["deployment"]["when_reference_north"],
                            diff["deployment"]["when_reference_south"])
        # 完整证据归属不同
        self.assertEqual(diff["verified_run"]["when_reference_north"], 48)
        self.assertEqual(diff["verified_run"]["when_reference_south"], 52)
        # 见证时点不同
        self.assertEqual(diff["witness_at"]["when_reference_north"],
                         {48: 9510, 52: 9780})
        self.assertEqual(diff["witness_at"]["when_reference_south"],
                         {48: 9520, 52: 9540})


class PartialFilesRules(unittest.TestCase):
    def setUp(self):
        self.service = TimingService(ROOT)
        self.service.ingest_all_native()  # 不含迟来分片：帧 29 缺 part 0

    def test_partial_files_no_pre_report(self):
        # 补测期两端只有部分文件：run 48 复议所涉帧未齐 → 不得先报正式收件
        self.assertEqual(self.service.pending_reasons(48),
                         ["复议所涉帧 29 尚未齐片"])
        self.assertFalse(self.service.may_publish_official(48))

    def test_partial_files_do_not_block_other_channel(self):
        # run 48 未齐不阻塞 run 52 本可开的通道
        self.assertFalse(self.service.channel_open(52, 8729))
        self.assertTrue(self.service.channel_open(52, 8730))
        self.assertTrue(self.service.channel_open(48, 8440))

    def test_late_fragment_unblocks_publish(self):
        self.service.ingest_late_fragments()  # 9600 取回 part 0
        self.assertEqual(self.service.pending_reasons(48), [])
        self.assertTrue(self.service.may_publish_official(48))


if __name__ == "__main__":
    unittest.main()
