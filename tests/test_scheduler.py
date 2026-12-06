"""补设门架调度：承诺时窗、落点回读、回撤不作废他门记录。"""
import unittest
from pathlib import Path

from icetimer.scheduler import (
    ADOPTED, NON_ADOPTABLE, TENTATIVE, Booking, PlacementScheduler, PlacementTask,
)
from icetimer.intervals import Iv
from icetimer.service import TimingService

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class PlacementEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = TimingService(ROOT)
        cls.sched = cls.service.placement_scheduler()
        cls.results = cls.sched.evaluate_all()

    def test_car3_adopted(self):
        t = self.results["car-3"]
        # 设防请求 9710 落在 run59-open 承诺时窗 [9650,9800] 内
        self.assertEqual(t.arm_request_at, 9710)
        self.assertEqual(t.state, ADOPTED)
        self.assertEqual(t.epoch, 6)

    def test_car5_not_adoptable(self):
        t = self.results["car-5"]
        # 无承诺时窗内的设防请求；落点 10075 也晚于 run63-review 的 10070
        self.assertEqual(t.state, NON_ADOPTABLE)
        self.assertIn("未在承诺时窗内收到设防请求", t.reasons)

    def test_service_level_adopted_list(self):
        self.assertEqual(self.service.adopted_placements(), ["car-3"])


class Withdrawal(unittest.TestCase):
    def test_tentative_task_withdrawable_before_landing(self):
        sched = PlacementScheduler(
            [Booking("b1", "area-x", Iv(100, 200))],
            [PlacementTask(device="car-9", scope="area-x", epoch=7,
                           can_reach=[[0, 0], [10, 0], [10, 10], [0, 10]],
                           arm_request_at=150)],
        )
        task = sched.evaluate(sched.tasks["car-9"])
        self.assertEqual(task.state, TENTATIVE)  # 未落点：暂定
        sched.withdraw("car-9")
        self.assertEqual(sched.tasks["car-9"].state, "withdrawn")

    def test_mounted_task_cannot_withdraw(self):
        sched = PlacementScheduler(
            [Booking("b1", "area-x", Iv(100, 200))],
            [PlacementTask(device="car-9", scope="area-x", epoch=7,
                           can_reach=[[0, 0], [10, 0], [10, 10], [0, 10]],
                           actual=(5, 5), actual_at=180, arm_request_at=150)],
        )
        with self.assertRaises(ValueError):
            sched.withdraw("car-9")

    def test_withdrawal_keeps_other_gate_records(self):
        service = TimingService(ROOT)
        service.ingest_all_native()
        sched = service.placement_scheduler()
        # 模拟：car-5 落点前回撤（把 actual_at 抹掉恢复暂定）
        sched.tasks["car-5"].actual_at = None
        sched.tasks["car-5"].actual = None
        sched.withdraw("car-5")
        # car-3 的采用与 run 59 的产物不受影响
        self.assertEqual(sched.evaluate(sched.tasks["car-3"]).state, ADOPTED)
        card = service.next_round_card()
        self.assertEqual(card.split.as_list(), [707, 709])


class SiteRetirement(unittest.TestCase):
    def test_retire_site_revokes_future_claims_but_keeps_records(self):
        from icetimer.service import EvidenceItem, RightsError
        service = TimingService(ROOT)
        service.ingest_all_native()
        # 独立站已读 + 原始出发证据先入册
        service.consumed.append({"station": "desk-north",
                                 "manifest": {"run": 48, "edition": "north-48-v1"}})
        service.retire_site("north-start")
        # 未来领取被撤销
        with self.assertRaises(RightsError):
            service.register(EvidenceItem(("claim", "north-start", 1),
                                          "site-claim", None, "north-start", None))
        # 已读、原始出发证据分别留好（遮挡沿仍在册）
        self.assertEqual(service.consumed[0]["manifest"]["run"], 48)
        starts = [e for e in service.official_starts()
                  if e.site == "north-start" and e.payload["edge"] == "occlude"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0].common.as_list(), [8004, 8007])


class RightsScope(unittest.TestCase):
    def test_archive_rights_scope(self):
        from icetimer.archive import verify_bundle
        service = TimingService(ROOT)
        manifest = verify_bundle(ROOT / "review-current.zip")
        # 报名先后不构成提前解出他队图证的依据
        self.assertTrue(service.authorize("desk-north", manifest))
        self.assertFalse(service.authorize("desk-south", manifest))
        with self.assertRaises(Exception):
            service.record_consumption("desk-south", ROOT / "review-current.zip")
        got = service.record_consumption("desk-north", ROOT / "review-current.zip")
        self.assertEqual(got["run"], 48)


if __name__ == "__main__":
    unittest.main()
