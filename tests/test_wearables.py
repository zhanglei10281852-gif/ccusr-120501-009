"""脚环租借：交接证明、缓存归属、迟来回读与 run 59 产物。"""
import unittest
from pathlib import Path

from icetimer.cards import RankMode
from icetimer.service import TimingService
from icetimer.wearables import Rental, RentalBook, parse_records

ROOT = Path(__file__).resolve().parents[1] / "fixtures"


class Attribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = TimingService(ROOT)
        cls.items = cls.service.ingest_wearables(
            (ROOT / "wearables.bin").read_bytes())

    def test_boot_separates_rental_periods(self):
        by_run = {}
        for e in self.items:
            by_run.setdefault(e.run, []).append(e)
        # boot 4 的缓存归 junior-8/run 48，boot 5 归 junior-11/run 59
        self.assertEqual(len(by_run[48]), 5)
        self.assertEqual(len(by_run[59]), 3)
        self.assertTrue(all(e.payload["borrower"] == "junior-8"
                            for e in by_run[48]))
        self.assertTrue(all(e.payload["borrower"] == "junior-11"
                            for e in by_run[59]))
        # 无锚点的脚环 52 不归任何租借期
        self.assertEqual(len(by_run[None]), 1)

    def test_new_user_not_contaminated_by_old_cache(self):
        j11 = [e for e in self.items if e.payload["borrower"] == "junior-11"]
        self.assertTrue(all(e.key[2] == 5 for e in j11))  # 只含 boot 5


class HandoverProof(unittest.TestCase):
    def setUp(self):
        self.service = TimingService(ROOT)
        self.book = self.service.rentals

    def test_run59_handover_proven(self):
        rental = self.book.rental_of(59)
        proof = self.book.prove_handover(rental)
        self.assertTrue(proof.ok, proof.reasons)
        self.assertEqual(proof.evidence["registration_at"], 9580)
        reads = proof.evidence["start_device_reads"]
        self.assertEqual(reads[0]["input"], "release-control-91")
        self.assertEqual(reads[0]["adoption_at"], 9720)
        self.assertTrue(proof.evidence["boot_advanced"])  # boot 4 → 5

    def test_missing_start_device_readback_fails(self):
        ghost = Rental(wearable=51, borrower="junior-12", run=60, claimed_at=9900)
        proof = self.book.prove_handover(ghost)
        self.assertFalse(proof.ok)
        self.assertIn("起点设备未回读本轮实体接过脚环", proof.reasons)


class LateWearableDelivery(unittest.TestCase):
    def setUp(self):
        self.service = TimingService(ROOT)
        self.service.ingest_all_native()

    def test_late_sample_goes_to_original_review_only(self):
        items = self.service.collect_late_wearable()
        self.assertEqual(len(items), 1)
        late = items[0]
        self.assertEqual(late["run"], 48)  # 归 run 48 的复议
        self.assertEqual(late["crossing"]["raw_late_at"], 9760)
        self.assertTrue(late["crossing"]["emitted_before_return"])
        # run 59 的分段不受末段断连影响
        card = self.service.next_round_card()
        self.assertEqual(card.split.as_list(), [707, 709])

    def test_original_result_unchanged_by_late_delivery(self):
        before = self.service.segment(48, "when_reference_north").split.as_list()
        self.service.collect_late_wearable()
        after = self.service.segment(48, "when_reference_north").split.as_list()
        self.assertEqual(before, after)


class Run59Artifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = TimingService(ROOT)
        cls.service.ingest_all_native()

    def test_card_matches_fixture_bytes(self):
        card = self.service.next_round_card()
        self.assertEqual(card.mode, RankMode.PRECISION_REVIEW)
        self.assertEqual(card.frame_id, 56)  # 终点帧按 tick 798 绑定
        self.assertEqual(card.encode(),
                         (ROOT / "next-race-59.bin").read_bytes())

    def test_bundle_matches_fixture_manifest(self):
        import tempfile
        from icetimer.archive import verify_bundle
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "bundle.zip"
            manifest = self.service.next_round_bundle(out)
            want = verify_bundle(ROOT / "next-race-59.zip")
            self.assertEqual(manifest["run"], want["run"])
            self.assertEqual(manifest["edition"], want["edition"])
            self.assertEqual(manifest["rights"], want["rights"])
            self.assertEqual(manifest["objects"], want["objects"])
            # 自校验通过
            self.assertEqual(verify_bundle(out)["objects"], want["objects"])

    def test_prior_consumption_independent(self):
        prior = self.service.next_round["prior_review_consumption"]
        self.assertTrue(prior["is_independent_from_run59"])
        self.assertEqual(prior["run"], 48)


class WearableReviewPack(unittest.TestCase):
    def setUp(self):
        self.service = TimingService(ROOT)
        self.service.ingest_all_native()

    def test_conflict_yields_conservative_bound_and_full_evidence(self):
        pack = self.service.wearable_review_pack(48)
        # 脚环 boot4 锚点 [7980,7986] 与光电起点 [8004,8007] 不相交 → 冲突
        self.assertTrue(pack["conflict"])
        self.assertEqual(pack["conservative"], [7980, 8007])  # 最窄保守包络
        # 新复议端拿到光电、脚环与真实通过时机三类依据
        self.assertTrue(pack["evidence"]["photoelectric"])
        self.assertTrue(pack["evidence"]["wearable"])
        self.assertIn("passings", pack["evidence"])


if __name__ == "__main__":
    unittest.main()
