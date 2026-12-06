"""公共时间区间与保守运算。

所有“共同时刻”都是合成活动日的相对毫秒闭区间。证据不足时保留区间
宽度，不得取中点冒充精确值；坐标区间同样用本类型表达。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Iv:
    """闭区间 [lo, hi]（合成活动相对毫秒，或场地坐标厘米）。"""

    lo: float
    hi: float

    def __post_init__(self) -> None:
        if self.hi < self.lo:
            raise ValueError(f"区间端点倒置: {self.lo} > {self.hi}")

    @property
    def width(self) -> float:
        return self.hi - self.lo

    @property
    def mid(self) -> float:
        return (self.lo + self.hi) / 2

    @classmethod
    def point(cls, value: float) -> "Iv":
        return cls(value, value)

    @classmethod
    def from_list(cls, pair) -> "Iv":
        lo, hi = pair
        return cls(lo, hi)

    def shifted(self, delta: float) -> "Iv":
        return Iv(self.lo + delta, self.hi + delta)

    def sub(self, other: "Iv") -> "Iv":
        """区间差：finish - start 的保守包络（宽度为两者之和）。"""
        return Iv(self.lo - other.hi, self.hi - other.lo)

    def overlaps(self, other: "Iv") -> bool:
        return self.lo <= other.hi and other.lo <= self.hi

    def intersection(self, other: "Iv") -> "Iv | None":
        lo, hi = max(self.lo, other.lo), min(self.hi, other.hi)
        return Iv(lo, hi) if lo <= hi else None

    def envelope(self, other: "Iv") -> "Iv":
        return Iv(min(self.lo, other.lo), max(self.hi, other.hi))

    def contains(self, value: float) -> bool:
        return self.lo <= value <= self.hi

    def as_list(self) -> list:
        return [self.lo, self.hi]


def conservative_bound(ivs) -> tuple["Iv | None", bool]:
    """最窄保守时间界。

    证据一致（有公共交集）时取交集——这是最窄且仍被全部证据覆盖的界；
    证据冲突时返回包络并标记 conflict=True，绝不假装一致。
    """
    ivs = list(ivs)
    if not ivs:
        return None, False
    lo = max(iv.lo for iv in ivs)
    hi = min(iv.hi for iv in ivs)
    if lo <= hi:
        return Iv(lo, hi), False
    env = ivs[0]
    for iv in ivs[1:]:
        env = env.envelope(iv)
    return env, True
