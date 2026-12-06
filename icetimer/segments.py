"""分段成绩：由当时有效线路、参赛条次与共同时间范围决定有效性。

光电与帧指示不能只凭抵达先后对在一起——start/finish 必须绑到同一
参赛条次（run）与当时有效线路，时间证据不够时保留不确定区间。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .intervals import Iv

FULL = "engineering-precision"  # 完成精度（可精度复核）
RANGE = "training-range"        # 最低可核验（只知区间）
BELOW = "below-minimum"         # 不足最低要求


@dataclass(frozen=True)
class Entry:
    run: int
    lane: str
    needs: str
    athlete: str | None = None


@dataclass
class SegmentResult:
    run: int
    lane: str
    start: Iv
    finish: Iv
    split: Iv
    precision: str
    evidence: list[str] = field(default_factory=list)
    edition: str | None = None

    def as_dict(self) -> dict:
        return {
            "run": self.run,
            "lane": self.lane,
            "start": self.start.as_list(),
            "finish": self.finish.as_list(),
            "split": self.split.as_list(),
            "split_width_ms": self.split.width,
            "precision": self.precision,
            "evidence": list(self.evidence),
            "edition": self.edition,
        }


def classify(split: Iv, full_max_ms: float, lane_min_ms: float) -> str:
    if split.width <= full_max_ms:
        return FULL
    if split.width <= lane_min_ms:
        return RANGE
    return BELOW


def build_segment(entry: Entry, start: Iv, finish: Iv,
                  full_max_ms: float, lane_min_ms: float,
                  evidence=()) -> SegmentResult:
    if finish.hi < start.lo:
        raise ValueError("终点区间早于起点区间，时序不成立")
    split = finish.sub(start)
    return SegmentResult(entry.run, entry.lane, start, finish, split,
                         classify(split, full_max_ms, lane_min_ms),
                         list(evidence))
