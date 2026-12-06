"""冰雪市集体验赛：两条短道的计时与复核服务（合成数据，自包含部署）。

职责：
- 入库各类原生来件（旧光电串行流、相机分片、新计时台 JSON 行、脚环
  提取包、本机实际 release/beam-crossing），按来源键去重——改线路后
  已发生的出发与回程不得被复制成另一轮抵达；
- 热身、正式出发、实际过线、看台收到图各自能查；
- 依据当时有效线路、参赛条次与共同时间范围出分段，证据不足保留区间；
- 补测期两端只拿到部分文件时，不得先报正式计时收件，也不得阻塞另一
  站本可开的通道；
- 复议：晚到分片/迟来回读进原成绩的独立复议，原成绩保持可查；
- 权利范围：归档包只在其 rights 指定的站可读。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import camera as cam_mod
from . import legacy as legacy_mod
from . import newtimer as nt_mod
from . import wearables as wear_mod
from .archive import build_bundle, verify_bundle
from .cards import RankMode, ResultCard
from .clocks import ClockBook
from .intervals import Iv, conservative_bound
from .review import Assessment, assess_appeal
from .routes import AffineMap, CameraMount, RouteBook
from .scenario import Plan, Preamble, build_plan
from .scheduler import ADOPTED, PlacementScheduler
from .segments import FULL, SegmentResult

DEFAULT_CHOICE = "when_reference_north"


class DuplicateEvidence(Exception):
    """同一来源同一序号不得复制成另一轮抵达。"""


class RightsError(Exception):
    """超出本权利范围。"""


class NotReady(Exception):
    """证据未齐，不得先报正式计时收件。"""


@dataclass
class EvidenceItem:
    key: tuple
    kind: str
    run: int | None
    site: str | None
    common: Iv | None
    payload: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "run": self.run,
            "site": self.site,
            "common": self.common.as_list() if self.common else None,
            "payload": {k: v for k, v in self.payload.items() if k != "event"},
        }


class TimingService:
    def __init__(self, fixtures) -> None:
        root = Path(fixtures)
        self.root = root
        self.lanes_doc = json.loads((root / "lanes.json").read_text(encoding="utf-8"))
        self.moves_doc = json.loads((root / "moves.json").read_text(encoding="utf-8"))
        self.preamble = Preamble.load(root)
        self.assignment = json.loads((root / "wearable-assignment.json").read_text(encoding="utf-8"))
        self.next_round = json.loads((root / "next-round.json").read_text(encoding="utf-8"))
        self.placement_doc = json.loads((root / "mobile-placement.json").read_text(encoding="utf-8"))
        self.review_return = json.loads((root / "review-return.json").read_text(encoding="utf-8"))
        self.received_frames = json.loads((root / "received-frames.json").read_text(encoding="utf-8"))
        self.last_arrived = json.loads((root / "last-arrived-frames.json").read_text(encoding="utf-8"))
        self.later_fragments = json.loads((root / "later-fragments.json").read_text(encoding="utf-8"))

        self.routes = RouteBook.from_dict(self.moves_doc)
        self.detector_map = legacy_mod.DetectorMap(self.lanes_doc["detector_map"])
        self.clocks = self._base_clocks()
        self.rentals = wear_mod.RentalBook.from_dict(self.assignment)
        self.legacy_parser = legacy_mod.LegacyParser()
        self.assembler = cam_mod.FrameAssembler()
        self.nt_log = nt_mod.NewTimerLog(nt_mod.parse_ndjson(
            (root / "armed-controls.ndjson").read_text(encoding="utf-8")))

        self.evidence: list[EvidenceItem] = []
        self._keys: set[tuple] = set()
        self.retired_sites: set[str] = set()
        self.consumed: list[dict] = []      # 独立站已读
        self.republished: list[dict] = []   # 确实重新发布
        self.review_inbox: list[dict] = []  # 晚到、待独立复议

    # ------------------------------------------------------------------
    # 时钟与配准
    # ------------------------------------------------------------------
    def _base_clocks(self) -> ClockBook:
        clocks = ClockBook()
        for c in self.lanes_doc["clocks"]:
            clocks.add(c["id"], c["boot"], c["tick"], Iv(*c["common"]))
        for a in self.assignment["anchors"]:
            clocks.add(f"wearable-{a['wearable']}", a["boot"], a["local"],
                       Iv(*a["common"]))
        nrc = self.next_round["next_round_device_clock"]
        clocks.add(nrc["device"], nrc["boot"], nrc["tick"], Iv(*nrc["common"]))
        for c in self.placement_doc["capture_clocks"]:
            clocks.add(f"cam-{c['camera']}", c["boot"], c["tick"], Iv(*c["common"]))
        return clocks

    def camera_mount(self) -> CameraMount:
        m = self.placement_doc["camera_mount_actual"][0]
        cam_id = int(m["device"].split("-")[1])
        bounds, uses = None, None
        for v in self.moves_doc["view_limits"]:
            if v["camera"] == cam_id and v["mount"] == m["view"]:
                bounds = v["world_bounds"]
                uses = v.get("uses_version")
        return CameraMount(
            camera=cam_id, boot=m["boot"], view=m["view"],
            applied_from=m["applied_from"],
            pixels_to_site=AffineMap.from_control_points(m["pixels_to_site"]),
            world_bounds=bounds, uses_version=uses,
        )

    # ------------------------------------------------------------------
    # 入库（去重：改线路后不得复制成另一轮抵达）
    # ------------------------------------------------------------------
    def register(self, item: EvidenceItem) -> EvidenceItem:
        if item.key in self._keys:
            raise DuplicateEvidence(f"证据 {item.key} 已存在，不得复制成另一轮抵达")
        if item.site and item.site in self.retired_sites:
            raise RightsError(f"场点 {item.site} 已撤下，未来领取被撤销")
        self._keys.add(item.key)
        self.evidence.append(item)
        return item

    def ingest_legacy_stream(self, data: bytes) -> list[EvidenceItem]:
        out = []
        for ev in self.legacy_parser.feed(data):
            found = self.detector_map.lookup(ev)
            site, marker = found if found else (None, None)
            common = self.clocks.to_common(f"ctr-{ev.detector}", ev.boot, ev.ms)
            route = self.routes.at(common.mid).version if common else None
            out.append(self.register(EvidenceItem(
                ("legacy", ev.detector, ev.boot, ev.seq), "legacy-edge",
                None, site, common,
                {"edge": ev.kind, "input": ev.input, "marker": marker,
                 "route": route})))
        return out

    def ingest_camera_datagram(self, raw: bytes, received=None,
                               dealer=None, take_at=None) -> EvidenceItem:
        dg = cam_mod.Datagram.parse(raw)
        frame = self.assembler.feed_datagram(
            dg, Iv(*received) if received else None, dealer, take_at)
        return self.register(EvidenceItem(
            ("cam-part", dg.camera, dg.boot, dg.frame, dg.part), "camera-part",
            None, None,
            self.clocks.to_common(f"cam-{dg.camera}", dg.boot, dg.tick),
            {"frame": dg.frame, "part": dg.part, "dealer": dealer,
             "take_at": take_at, "frame_complete": frame.complete}))

    def ingest_ndjson(self, text: str) -> list[EvidenceItem]:
        out = []
        for e in nt_mod.parse_ndjson(text):
            self.nt_log.events.append(e)
            out.append(self.register(EvidenceItem(
                ("nt", e.where, e.epoch, e.boot, e.event, e.tick),
                f"nt-{e.event}", e.run, e.where, None,
                {"epoch": e.epoch, "boot": e.boot, "aim": e.aim})))
        return out

    def ingest_wearables(self, raw: bytes) -> list[EvidenceItem]:
        out = []
        for rec in wear_mod.parse_records(raw):
            rental = self.rentals.attribute(rec)
            common = self.rentals.clocks.to_common(
                f"wearable-{rec.wearable}", rec.boot, rec.tick)
            out.append(self.register(EvidenceItem(
                ("wear", rec.wearable, rec.boot, rec.seq), "wearable-record",
                rental.run if rental else None, None, common,
                {"borrower": rental.borrower if rental else None,
                 "x_cm": rec.x_cm, "quality": rec.quality})))
        return out

    def ingest_physical(self) -> list[EvidenceItem]:
        """next-round.json 的本机实际 release/beam-crossing。"""
        out = []
        nr = self.next_round
        dev = nr["next_round_device_clock"]["device"]
        for p in nr["physically_completed"]:
            common = self.clocks.to_common(dev, p["boot"], p["tick"])
            out.append(self.register(EvidenceItem(
                ("phys", dev, p["boot"], p["seq"]), p["kind"], nr["run"],
                p["scope"], common, {"device": dev, "tick": p["tick"]})))
        return out

    def ingest_all_native(self) -> dict:
        """把随包合成来件全部入库（迟来分片除外，它走复议通道）。"""
        counts = {}
        counts["legacy"] = len(self.ingest_legacy_stream(
            (self.root / "legacy-gates.bin").read_bytes()))
        for item in self.received_frames:
            self.ingest_camera_datagram(bytes.fromhex(item["datagram_hex"]),
                                        received=item.get("received_range"))
        counts["received_frames"] = len(self.received_frames)
        for item in self.last_arrived:
            self.ingest_camera_datagram(bytes.fromhex(item["datagram_hex"]))
        counts["last_arrived"] = len(self.last_arrived)
        counts["wearables"] = len(self.ingest_wearables(
            (self.root / "wearables.bin").read_bytes()))
        counts["physical"] = len(self.ingest_physical())
        return counts

    def ingest_late_fragments(self) -> list[EvidenceItem]:
        """复议员事后取回的迟来分片：进原成绩的独立复议通道。"""
        doc = self.later_fragments
        out = []
        for hexfrag in doc["fragments"]:
            out.append(self.ingest_camera_datagram(
                bytes.fromhex(hexfrag), dealer=doc["dealer"],
                take_at=doc["take_at"]))
        return out

    # ------------------------------------------------------------------
    # 查询：热身 / 正式出发 / 实际过线 / 看台收到图
    # ------------------------------------------------------------------
    def warmups(self) -> list[EvidenceItem]:
        return [e for e in self.evidence if e.site == "warmup-return"]

    def official_starts(self) -> list[EvidenceItem]:
        out = [e for e in self.evidence
               if e.kind == "legacy-edge" and e.site and e.site.endswith("-start")]
        out += [e for e in self.evidence if e.kind == "release"]
        out += [e for e in self.evidence if e.kind == "nt-armed"]
        return out

    def crossings(self) -> list[EvidenceItem]:
        out = [e for e in self.evidence
               if e.kind in ("beam-crossing", "nt-beam-crossing")]
        out += [e for e in self.evidence
                if e.kind == "legacy-edge" and e.site
                and ("finish" in e.site or "gate" in e.site)]
        return out

    def spectator_frames(self) -> list[dict]:
        """看台收到图：各帧的实收区间与齐缺状态。"""
        out = []
        for f in sorted(self.assembler.frames.values(),
                        key=lambda f: (f.camera, f.boot, f.frame_id)):
            ranges = [p.received.as_list() for p in f.parts.values() if p.received]
            out.append({
                "camera": f.camera, "boot": f.boot, "frame": f.frame_id,
                "complete": f.complete, "missing": f.missing,
                "received": ranges, "arrived_late": f.arrived_late,
            })
        return out

    # ------------------------------------------------------------------
    # 分段与安排
    # ------------------------------------------------------------------
    def plan(self, choice: str = DEFAULT_CHOICE) -> Plan:
        return build_plan(self.preamble, choice)

    def segment(self, run: int, choice: str = DEFAULT_CHOICE) -> SegmentResult:
        return self.plan(choice).runs[run].result

    # ------------------------------------------------------------------
    # 补测期规则：部分文件不先报、不阻塞他站
    # ------------------------------------------------------------------
    def pending_reasons(self, run: int) -> list[str]:
        reasons = []
        prior = self.review_return.get("consumed_prior", {})
        req = self.review_return.get("request", {})
        if prior.get("round") == run and req:
            frames = [f for f in self.assembler.frames.values()
                      if f.camera == req.get("refers_to_camera")
                      and f.frame_id == req.get("frame")]
            if not frames or not all(f.complete for f in frames):
                reasons.append(f"复议所涉帧 {req.get('frame')} 尚未齐片")
        return reasons

    def may_publish_official(self, run: int) -> bool:
        return not self.pending_reasons(run)

    def channel_open(self, run: int, now: int) -> bool:
        """另一站本可开的通道不被本端未齐的文件阻塞。"""
        for comp in self.preamble.schedule["competitors"]:
            if comp["run"] == run:
                gate = comp.get("opens", comp.get("resume", 0))
                return now >= gate
        return False

    # ------------------------------------------------------------------
    # run 59：下一轮实机发令与两类消费端产物
    # ------------------------------------------------------------------
    def next_round_card(self) -> ResultCard:
        """run 59 的带误差上界分段卡（旧评审台可读）。"""
        nr = self.next_round
        dev = nr["next_round_device_clock"]["device"]
        boot = nr["next_round_device_clock"]["boot"]
        ticks = {p["scope"]: p["tick"] for p in nr["physically_completed"]}
        start = self.clocks.to_common(dev, boot, ticks["start"])
        finish = self.clocks.to_common(dev, boot, ticks["finish"])
        if start is None or finish is None:
            raise NotReady("run 59 的起终锚点未齐")
        split = finish.sub(start)
        finish_frames = [f for f in self.assembler.complete()
                         if f.tick == ticks["finish"]]
        frame_id = finish_frames[0].frame_id if finish_frames else 0
        return ResultCard(nr["run_generation"], nr["run"], split,
                          frame_id, RankMode.PRECISION_REVIEW)

    def next_round_bundle(self, path) -> dict:
        """run 59 的近端档案端包（rights=desk-south）。"""
        nr = self.next_round
        frames = [f for f in self.assembler.complete()
                  if f.frame_id == 56]
        if not frames:
            raise NotReady("run 59 的终点帧未齐片")
        manifest = {
            "run": nr["run"],
            "edition": f"south-{nr['run']}-r1",
            "rights": "desk-south",
            "captured_frame": 56,
        }
        return build_bundle(path, manifest, {"finish.pgm": frames[0].to_pgm()})

    # ------------------------------------------------------------------
    # 复议与申诉
    # ------------------------------------------------------------------
    def current_epoch(self) -> int:
        return max(p["epoch"] for p in self.placement_doc["placements"])

    def assess_appeal(self) -> Assessment:
        req = self.review_return["request"]
        mount = self.camera_mount()
        photographed = Iv(*req["actual_photographed_at"])
        frame_clock = self.clocks.to_common(
            f"cam-{req['refers_to_camera']}", 6, 75)
        time_evidence = [photographed] + ([frame_clock] if frame_clock else [])
        return assess_appeal(
            req["id"], req, mount, self.lanes_doc["lanes"],
            self.placement_doc["placements"],
            self.placement_doc["actual_capture"],
            self.current_epoch(), photographed, time_evidence,
        )

    def file_appeal(self) -> Assessment:
        """从独立裁判接收端办理一份新复议：登记并评估。"""
        assessment = self.assess_appeal()
        self.review_inbox.append({
            "id": self.review_return["request"]["id"],
            "run": self.review_return["consumed_prior"]["round"],
            "assessment": assessment,
        })
        return assessment

    def collect_late_wearable(self) -> list[dict]:
        """脚环迟来回读：进原成绩的独立复议，不影响新租借期。"""
        out = []
        for c in self.rentals.late_deliveries():
            item = {"id": f"wearable-late-run{c['round']}",
                    "run": c["round"], "crossing": c}
            self.review_inbox.append(item)
            out.append(item)
        return out

    def wearable_review_pack(self, run: int) -> dict:
        """分段复核冲突时：旧裁判拿最窄保守界，新复议端拿全部依据。

        保守界只取"同一被测量"的证据：光电起点沿与本轮脚环锚点；
        训练过程样本列入依据清单，不参与时间界。
        """
        wear = [e for e in self.evidence
                if e.kind == "wearable-record" and e.run == run and e.common]
        photo = [e for e in self.evidence
                 if e.kind == "legacy-edge" and e.common]
        passings = [e for e in self.evidence
                    if e.kind in ("release", "beam-crossing") and e.common]
        ivs = [e.common for e in photo
               if e.site and e.site.endswith("-start")
               and e.payload.get("edge") == "occlude"]
        rental = self.rentals.rental_of(run)
        if rental is not None:
            ivs += self.rentals.rental_anchor_commons(rental)
        bound, conflict = conservative_bound(ivs)
        return {
            "run": run,
            "conservative": bound.as_list() if bound else None,
            "conflict": conflict,
            "evidence": {
                "photoelectric": [e.as_dict() for e in photo],
                "wearable": [e.as_dict() for e in wear],
                "passings": [e.as_dict() for e in passings],
            },
        }

    # ------------------------------------------------------------------
    # 调度、权利与排名
    # ------------------------------------------------------------------
    def placement_scheduler(self) -> PlacementScheduler:
        return PlacementScheduler.from_dicts(
            self.placement_doc, self.review_return.get("new_actions", []))

    def adopted_placements(self) -> list[str]:
        sched = self.placement_scheduler()
        return [d for d, t in sched.evaluate_all().items() if t.state == ADOPTED]

    def retire_site(self, site: str) -> None:
        """撤下场点：撤掉未来领取；已读、重发布、原始出发证据分别留好。"""
        self.retired_sites.add(site)

    def record_consumption(self, station: str, bundle_path) -> dict:
        directory = verify_bundle(bundle_path)
        if not self.authorize(station, directory):
            raise RightsError(f"{station} 无权读取 rights={directory.get('rights')}")
        self.consumed.append({"station": station, "manifest": directory})
        return directory

    @staticmethod
    def authorize(station: str, manifest: dict) -> bool:
        """报名先后不构成提前解出他队图证的依据。"""
        return manifest.get("rights") == station

    def rankings(self, choice: str = DEFAULT_CHOICE) -> list[dict]:
        """区分：决赛排名 / 无官方名次的参与记录 / 待独立取证。"""
        out = []
        for run, pr in sorted(self.plan(choice).runs.items()):
            category = ("final-ranking" if pr.result.precision == FULL
                        else "unranked-participation")
            out.append({"run": run, "category": category,
                        "split": pr.result.split.as_list()})
        for item in self.review_inbox:
            out.append({"ref": item["id"], "category": "pending-independent"})
        return out
