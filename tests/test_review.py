"""申诉与复议：投影回线路、同门线判定、保守界、迟来证据。"""
import unittest
from pathlib import Path

from icetimer.intervals import Iv, conservative_bound
from icetimer.review import PROVEN, UNPROVEN
from icetimer.service import TimingService

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class AppealAssessment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = TimingService(ROOT)
        cls.service.ingest_all_native()
        cls.assessment = cls.service.file_appeal()

    def test_crop_projects_back_via_registration_at_that_time(self):
        a = self.assessment
        self.assertIsNotNone(a.projected)
        x_iv, y_iv = a.projected
        # 裁切框 [4,3,4,3] 投回南门带附近
        self.assertAlmostEqual(x_iv.mid, 27.4, delta=0.2)
        self.assertAlmostEqual(y_iv.mid, 14.6, delta=0.2)
        # 拍摄时刻 [9025,9029] 晚于配准生效 8400：配准当时有效
        self.assertTrue(self.service.camera_mount().valid_at(a.photographed.lo))

    def test_north_crossing_not_provable(self):
        a = self.assessment
        # 投影区间与北门带不相交 → 不可当作北线过线证据
        self.assertIn("lane-south", a.gate_candidates)
        self.assertIn("lane-north", a.excluded_gates)
        self.assertFalse(self.service.review_return["request"]
                         ["use_as_north_crossing_proof"])

    def test_supplementary_evidence_epoch_and_coverage_rules(self):
        verdicts = {v.ref: v for v in self.assessment.verdicts}
        # 当前 epoch 6 的帧 31 窗口 [25.0,26.0] 盖不住观察区间 → 不采纳
        self.assertFalse(verdicts["frame-31"].adopted)
        # epoch 4 的帧 55 / car-5：旧亮沿档不能解释新落点
        self.assertFalse(verdicts["frame-55"].adopted)
        self.assertIn("epoch", verdicts["frame-55"].reason)
        self.assertFalse(verdicts["gate-car-5"].adopted)
        # car-3 跨度 [24.9,26.1] 也盖不住 [26.7,28.2]
        self.assertFalse(verdicts["gate-car-3"].adopted)

    def test_no_complete_crossing_inferred(self):
        a = self.assessment
        # 证据不足：保留不确定，不得推算成完整穿越，斜穿不可证为违规
        self.assertEqual(a.status, UNPROVEN)
        self.assertIsNone(a.same_gate)
        self.assertFalse(a.violation_provable)
        self.assertNotEqual(a.status, PROVEN)

    def test_conservative_bound_of_photo_time(self):
        a = self.assessment
        # 外站报时 [9025,9029] 与本机帧时钟一致 → 最窄保守界即交集
        self.assertEqual(a.conservative.as_list(), [9025, 9029])
        self.assertFalse(a.conflict)

    def test_appeal_lands_in_review_inbox_as_pending(self):
        refs = [i["id"] for i in self.service.review_inbox]
        self.assertIn("seen-late-7", refs)
        cats = {r.get("category") for r in self.service.rankings()}
        self.assertIn("pending-independent", cats)
        self.assertIn("final-ranking", cats)          # run 48（默认北向安排）
        self.assertIn("unranked-participation", cats)  # run 52


class ConservativeBound(unittest.TestCase):
    def test_intersection_when_consistent(self):
        bound, conflict = conservative_bound([Iv(8004, 8007), Iv(8003, 8008)])
        self.assertEqual(bound.as_list(), [8004, 8007])
        self.assertFalse(conflict)

    def test_envelope_and_flag_when_conflicting(self):
        bound, conflict = conservative_bound([Iv(7980, 7986), Iv(8004, 8007)])
        self.assertEqual(bound.as_list(), [7980, 8007])
        self.assertTrue(conflict)

    def test_empty(self):
        self.assertEqual(conservative_bound([]), (None, False))


class LateEvidenceJoinsOriginalReview(unittest.TestCase):
    def test_late_fragment_keeps_original_result_and_enters_review(self):
        service = TimingService(ROOT)
        service.ingest_all_native()
        before = service.segment(48, "when_reference_north").split.as_list()
        service.ingest_late_fragments()
        # 原成绩不变；迟来分片只进复议通道
        after = service.segment(48, "when_reference_north").split.as_list()
        self.assertEqual(before, after)
        frame29 = service.assembler.frames[(4, 6, 29)]
        self.assertTrue(frame29.complete)
        self.assertTrue(frame29.arrived_late)
        part0 = frame29.parts[0]
        self.assertEqual((part0.dealer, part0.take_at), ("referee-user", 9600))


if __name__ == "__main__":
    unittest.main()
