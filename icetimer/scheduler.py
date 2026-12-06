"""门架补设调度：落点前可回撤暂定任务；回撤不作废他门记录。

规则要点：
- 落点仅来自候选动作后回读（physical_calibration）；
- 设防请求（承诺）须落在交接预订时窗内，落点回读可随后完成；
- 门架占用另一独立道已承诺给下一组的交接时窗时，该任务不得采用；
- 暂定任务在物理落点前可回撤，且不作废已经通过另一门的记录。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .intervals import Iv
from .routes import point_in_poly

ADOPTED = "adopted"
TENTATIVE = "tentative"
WITHDRAWN = "withdrawn"
NON_ADOPTABLE = "non-adoptable"


@dataclass
class Booking:
    ref: str
    region: str
    window: Iv
    details: str = ""


@dataclass
class PlacementTask:
    device: str
    scope: str
    epoch: int
    can_reach: list
    actual: tuple | None = None
    actual_at: int | None = None
    cross_span: Iv | None = None
    arm_request_at: int | None = None
    state: str = TENTATIVE
    reasons: list[str] = field(default_factory=list)

    @property
    def mounted(self) -> bool:
        return self.actual_at is not None


class PlacementScheduler:
    def __init__(self, bookings: list[Booking], tasks: list[PlacementTask]) -> None:
        self.bookings = {b.ref: b for b in bookings}
        self.tasks = {t.device: t for t in tasks}

    @classmethod
    def from_dicts(cls, placement_doc: dict, actions=()) -> "PlacementScheduler":
        bookings = [
            Booking(b["ref"], b["region"], Iv(b["from"], b["through"]),
                    b.get("details", ""))
            for b in placement_doc.get("approach_bookings", [])
        ]
        arm_times = {}
        for a in actions:
            if a.get("phase") == "arm-request":
                arm_times[a["now"]] = a["received"]
        tasks = [
            PlacementTask(
                device=p["device"], scope=p["scope"], epoch=p["epoch"],
                can_reach=p["can_reach_cm"], actual=tuple(p["actual"]),
                actual_at=p["actual_at"], cross_span=Iv(*p["cross_span_cm"]),
                arm_request_at=arm_times.get(p["device"]),
            )
            for p in placement_doc.get("placements", [])
        ]
        return cls(bookings, tasks)

    def booking_for(self, task: PlacementTask) -> Booking | None:
        for b in self.bookings.values():
            if b.region == task.scope:
                return b
        return None

    def evaluate(self, task: PlacementTask) -> PlacementTask:
        if task.state == WITHDRAWN:
            return task
        booking = self.booking_for(task)
        if booking is None:
            task.state = NON_ADOPTABLE
            task.reasons.append("无对应交接预订")
            return task
        if task.arm_request_at is None or not booking.window.contains(task.arm_request_at):
            task.state = NON_ADOPTABLE
            task.reasons.append("未在承诺时窗内收到设防请求")
            return task
        if not task.mounted:
            task.state = TENTATIVE  # 落点前仍是暂定任务，可回撤
            return task
        if not point_in_poly(task.actual, task.can_reach):
            task.state = NON_ADOPTABLE
            task.reasons.append("落点超出可达区域")
            return task
        task.state = ADOPTED
        return task

    def evaluate_all(self) -> dict[str, PlacementTask]:
        return {d: self.evaluate(t) for d, t in self.tasks.items()}

    def withdraw(self, device: str) -> PlacementTask:
        """从实物落点前的暂定任务回撤；已落点的只能标记不采用。"""
        task = self.tasks[device]
        if task.mounted:
            raise ValueError("已物理落点，只能标记不采用，不能回撤")
        task.state = WITHDRAWN
        task.reasons.append("落点前回撤")
        return task
