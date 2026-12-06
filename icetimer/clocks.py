"""本地时钟到公共时刻的线性换算。

每个锚点给出某设备某次启动的一个本地读数及其共同时刻区间。假定速率
1:1，换算精度即锚点区间宽度；同一 (device, boot) 的多个锚点取偏移交集，
互不相交则保持未知，绝不硬算。没有锚点的设备一律得 None（保持未知部分）。
"""
from __future__ import annotations

from dataclasses import dataclass

from .intervals import Iv


@dataclass(frozen=True)
class Anchor:
    device: str
    boot: int
    local: int
    common: Iv


class ClockBook:
    def __init__(self) -> None:
        self._anchors: dict[tuple[str, int], list[Anchor]] = {}

    def add(self, device: str, boot: int, local: int, common: Iv) -> None:
        key = (device, boot)
        self._anchors.setdefault(key, []).append(Anchor(device, boot, local, common))

    def anchors(self) -> list[Anchor]:
        return [a for group in self._anchors.values() for a in group]

    def offset(self, device: str, boot: int) -> Iv | None:
        """共同时刻 = 本地读数 + 偏移；偏移取自各锚点交集。"""
        anchors = self._anchors.get((device, boot))
        if not anchors:
            return None
        lo = max(a.common.lo - a.local for a in anchors)
        hi = min(a.common.hi - a.local for a in anchors)
        if lo > hi:
            return None  # 锚点互相矛盾：保持未知
        return Iv(lo, hi)

    def to_common(self, device: str, boot: int, tick: int) -> Iv | None:
        off = self.offset(device, boot)
        if off is None:
            return None
        return Iv(tick + off.lo, tick + off.hi)

    def known(self, device: str, boot: int) -> bool:
        return self.offset(device, boot) is not None
