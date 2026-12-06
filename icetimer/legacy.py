"""旧光电计时读头的串行协议。

记录为小端 ``<0x85AD:uint16, detector:uint8, boot:uint8, seq:uint16,
millisecond:uint32, input:uint8, edge:uint8>``，末尾为覆盖前 12 字节的
CRC32。沿 1 为遮挡、0 为恢复。片段可跨读取边界；设备重启后 boot 变化、
seq 从零重计。``STAGE``/``RELEASE`` 是串行命令，其状态回应不当作过线。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import struct
import zlib

MAGIC = 0x85AD
PACKET = struct.Struct("<HBBHIBBI")
assert PACKET.size == 16

CMD_STAGE = b"STAGE\r"
CMD_RELEASE = b"RELEASE\r"


@dataclass(frozen=True)
class EdgeEvent:
    detector: int
    boot: int
    seq: int
    ms: int
    input: int
    edge: int  # 1=遮挡 0=恢复

    @property
    def kind(self) -> str:
        return "occlude" if self.edge == 1 else "release"


class LegacyParser:
    """流式解析：容忍任意切分，坏包按字节重新同步。"""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[EdgeEvent]:
        self._buf += data
        out: list[EdgeEvent] = []
        magic = struct.pack("<H", MAGIC)
        while True:
            idx = self._buf.find(magic)
            if idx < 0:
                # 末尾可能留着半个魔数 0xAD
                keep = 1 if self._buf.endswith(b"\xad") else 0
                del self._buf[: len(self._buf) - keep]
                break
            if idx:
                del self._buf[:idx]
            if len(self._buf) < PACKET.size:
                break  # 等下一段读取
            packet = bytes(self._buf[: PACKET.size])
            head, detector, boot, seq, ms, input_, edge, crc = PACKET.unpack(packet)
            if head == MAGIC and zlib.crc32(packet[:12]) == crc:
                out.append(EdgeEvent(detector, boot, seq, ms, input_, edge))
                del self._buf[: PACKET.size]
            else:
                del self._buf[:1]  # 伪同步，逐字节重找
        return out


@dataclass
class BootSegment:
    detector: int
    boot: int
    events: list[EdgeEvent] = field(default_factory=list)
    restarted: bool = False  # 同一检测器此前已有别的 boot（重启重计）


def segment_boots(events) -> list[BootSegment]:
    """按 (detector, boot) 切段；boot 更替即一次重启，计数从零重计。"""
    segs: list[BootSegment] = []
    seen: set[int] = set()
    for ev in events:
        if segs and segs[-1].detector == ev.detector and segs[-1].boot == ev.boot:
            segs[-1].events.append(ev)
        else:
            segs.append(BootSegment(ev.detector, ev.boot, [ev], ev.detector in seen))
            seen.add(ev.detector)
    return segs


def count_resets(events) -> list[int]:
    """同 (detector, boot) 内 seq 倒退的位置（重启或回绕线索，保留不掩盖）。"""
    bad: list[int] = []
    prev: dict[tuple[int, int], int] = {}
    for i, ev in enumerate(events):
        key = (ev.detector, ev.boot)
        if key in prev and ev.seq < prev[key]:
            bad.append(i)
        prev[key] = ev.seq
    return bad


class DetectorMap:
    """(detector, input, boot) → 站点与现场标识。重启后同一输入可换含义。"""

    def __init__(self, entries) -> None:
        self._map = {
            (e["detector"], e["input"], e["boot"]): (e["site"], e["marker"])
            for e in entries
        }

    def lookup(self, ev: EdgeEvent) -> tuple[str, str] | None:
        return self._map.get((ev.detector, ev.input, ev.boot))
