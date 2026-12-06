"""速滑计时脚环（BLE 提取包）与租借台账。

记录为小端 ``<wearable:uint16, boot:uint16, seq:uint16, tick:uint32,
x_cm:int16, a_cm_s2:int16, quality:uint8>`` 加四字节 CRC32。脚环自身不含
人名；换租借人未归零时旧缓存仍在。归属一律按 (wearable, boot) 与租借
窗口判定，不得把上一租借期的缓存归到同名脚环的新使用者。开始新的选手
记录之前，登记机与经过起点的设备需要证明本轮实体已正确接过脚环。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import struct
import zlib

from .clocks import ClockBook
from .intervals import Iv

RECORD = struct.Struct("<HHHIhhB")
RECORD_SIZE = RECORD.size + 4  # 19


@dataclass(frozen=True)
class WearableRecord:
    wearable: int
    boot: int
    seq: int
    tick: int
    x_cm: int
    a_cm_s2: int
    quality: int


def parse_records(raw: bytes) -> list[WearableRecord]:
    if len(raw) % RECORD_SIZE:
        raise ValueError("脚环提取包长度不是记录整数倍")
    out: list[WearableRecord] = []
    for off in range(0, len(raw), RECORD_SIZE):
        chunk = raw[off : off + RECORD_SIZE]
        body = chunk[: RECORD.size]
        crc = struct.unpack_from("<I", chunk, RECORD.size)[0]
        if zlib.crc32(body) != crc:
            raise ValueError(f"脚环记录 CRC 不符 @{off}")
        out.append(WearableRecord(*RECORD.unpack(body)))
    return out


@dataclass
class Rental:
    wearable: int
    borrower: str
    run: int
    claimed_at: int | None = None
    accepted_at: int | None = None
    returned_at: int | None = None
    actual_start_at: int | None = None
    tags: list[int] = field(default_factory=list)

    @property
    def start(self) -> int:
        v = self.claimed_at if self.claimed_at is not None else self.accepted_at
        if v is None:
            raise ValueError("租借缺少认领时间")
        return v

    @property
    def end(self) -> float:
        return self.returned_at if self.returned_at is not None else float("inf")


@dataclass
class HandoverProof:
    ok: bool
    reasons: list[str]
    evidence: dict


class RentalBook:
    """租借台账：租赁窗口、脚环锚点、起点回读。"""

    def __init__(self, rentals: list[Rental], clocks: ClockBook, crossings: list[dict]) -> None:
        self.rentals = list(rentals)
        self.clocks = clocks
        self.crossings = list(crossings)
        self._boot_owner: dict[tuple[int, int], Rental] = {}
        self._bind_boots()

    @classmethod
    def from_dict(cls, d: dict) -> "RentalBook":
        fields = Rental.__dataclass_fields__
        rentals = [Rental(**{k: v for k, v in b.items() if k in fields})
                   for b in d["bracelets"]]
        clocks = ClockBook()
        for a in d.get("anchors", []):
            clocks.add(f"wearable-{a['wearable']}", a["boot"], a["local"], Iv(*a["common"]))
        return cls(rentals, clocks, d.get("crossings", []))

    def _bind_boots(self) -> None:
        """把每个 (wearable, boot) 锚点绑到公共时刻落在其窗口内的租借期。"""
        for anchor in self.clocks.anchors():
            wearable = int(anchor.device.split("-")[1])
            for r in self.rentals:
                if (r.wearable == wearable and r.start <= anchor.common.lo
                        and anchor.common.hi <= r.end):
                    self._boot_owner[(wearable, anchor.boot)] = r

    def boot_owner(self, wearable: int, boot: int) -> Rental | None:
        return self._boot_owner.get((wearable, boot))

    def attribute(self, record: WearableRecord) -> Rental | None:
        """样本归属：只认 boot 与租借窗口，不认脚环号本身。"""
        owner = self.boot_owner(record.wearable, record.boot)
        if owner is None:
            return None
        common = self.clocks.to_common(f"wearable-{record.wearable}",
                                       record.boot, record.tick)
        if common is None or not (owner.start <= common.lo and common.hi <= owner.end):
            return None
        return owner

    def rental_of(self, run: int) -> Rental | None:
        for r in self.rentals:
            if r.run == run:
                return r
        return None

    def prove_handover(self, rental: Rental) -> HandoverProof:
        """新选手记录开启前：登记机认领 + 起点设备回读 + boot 更替。"""
        reasons: list[str] = []
        evidence: dict = {}
        if rental.claimed_at is None and rental.accepted_at is None:
            reasons.append("登记机无本轮认领记录")
        else:
            evidence["registration_at"] = (
                rental.claimed_at if rental.claimed_at is not None else rental.accepted_at)
        start_reads = [c for c in self.crossings
                       if c.get("round") == rental.run
                       and "release-control" in str(c.get("input", ""))]
        if not start_reads:
            reasons.append("起点设备未回读本轮实体接过脚环")
        else:
            evidence["start_device_reads"] = start_reads
            adoption = start_reads[0].get("adoption_at")
            if (rental.actual_start_at is not None and adoption is not None
                    and adoption > rental.actual_start_at):
                reasons.append("起点回读晚于本轮实际出发")
        prev = [r for r in self.rentals
                if r.wearable == rental.wearable and r is not rental and r.start < rental.start]
        if prev:
            prev_boots = {b for (w, b), owner in self._boot_owner.items()
                          if owner is prev[-1] and w == rental.wearable}
            this_boots = {b for (w, b), owner in self._boot_owner.items()
                          if owner is rental and w == rental.wearable}
            evidence["boot_advanced"] = sorted(prev_boots) != sorted(this_boots)
            if not evidence["boot_advanced"]:
                reasons.append("脚环 boot 未更替，无法区分新旧租借期缓存")
            if prev[-1].returned_at is None:
                evidence["previous_unreturned"] = True  # 末段断连：记录但不阻断
        return HandoverProof(not reasons, reasons, evidence)

    def rental_anchor_commons(self, rental: Rental) -> list[Iv]:
        """该租借期名下各 boot 锚点的公共时刻区间。"""
        out = []
        for anchor in self.clocks.anchors():
            wearable = int(anchor.device.split("-")[1])
            if self._boot_owner.get((wearable, anchor.boot)) is rental:
                out.append(anchor.common)
        return out

    def late_deliveries(self) -> list[dict]:
        """归还前已发出、迟到的回读：进原成绩的独立复议，不进新租借期。"""
        return [c for c in self.crossings if c.get("raw_late_at") is not None]
