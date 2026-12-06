"""近端相机的分片灰度小图。

UDP 数据报为网络字节序 ``<camera:uint16, boot:uint16, frame:uint32,
tick:uint32, part:uint16, total:uint16>`` 加一段 16×12 灰度图的连续字节。
片段顺序不保证；晚到的分片（例如复议员事后取回）照样可补齐原帧，但
其迟来身份必须保留。boot 更替即新帧身份，旧 boot 的帧不混装。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import struct

from .intervals import Iv

HEADER = struct.Struct(">HHIIHH")
WIDTH, HEIGHT = 16, 12


@dataclass(frozen=True)
class Datagram:
    camera: int
    boot: int
    frame: int
    tick: int
    part: int
    total: int
    payload: bytes

    @classmethod
    def parse(cls, raw: bytes) -> "Datagram":
        if len(raw) < HEADER.size:
            raise ValueError("报文短于帧头")
        camera, boot, frame, tick, part, total = HEADER.unpack_from(raw)
        payload = raw[HEADER.size:]
        if total == 0 or part >= total:
            raise ValueError("分片序号无效")
        if not payload:
            raise ValueError("空分片")
        return cls(camera, boot, frame, tick, part, total, payload)


@dataclass
class PartRecord:
    datagram: Datagram
    received: Iv | None = None   # 看台实收区间
    dealer: str | None = None    # 迟来分片的经手人
    take_at: int | None = None   # 迟来分片的领取时刻


@dataclass
class Frame:
    camera: int
    boot: int
    frame_id: int
    tick: int
    total: int
    parts: dict[int, PartRecord] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return len(self.parts) == self.total

    @property
    def missing(self) -> list[int]:
        return [i for i in range(self.total) if i not in self.parts]

    @property
    def arrived_late(self) -> bool:
        return any(p.take_at is not None for p in self.parts.values())

    def pixels(self) -> bytes:
        if not self.complete:
            raise ValueError(f"帧 {self.frame_id} 缺分片 {self.missing}")
        data = b"".join(self.parts[i].datagram.payload for i in range(self.total))
        if len(data) != WIDTH * HEIGHT:
            raise ValueError("像素长度与 16x12 不符")
        return data

    def to_pgm(self) -> bytes:
        return f"P5\n{WIDTH} {HEIGHT}\n255\n".encode() + self.pixels()


class FrameAssembler:
    """按 (camera, boot, frame) 重组分片。"""

    def __init__(self) -> None:
        self.frames: dict[tuple[int, int, int], Frame] = {}

    def feed(self, raw: bytes, received: Iv | None = None,
             dealer: str | None = None, take_at: int | None = None) -> Frame:
        return self.feed_datagram(Datagram.parse(raw), received, dealer, take_at)

    def feed_datagram(self, dg: Datagram, received: Iv | None = None,
                      dealer: str | None = None, take_at: int | None = None) -> Frame:
        key = (dg.camera, dg.boot, dg.frame)
        frame = self.frames.get(key)
        if frame is None:
            frame = Frame(dg.camera, dg.boot, dg.frame, dg.tick, dg.total)
            self.frames[key] = frame
        if frame.total != dg.total:
            raise ValueError("同帧分片总数不一致")
        if dg.part in frame.parts:
            raise ValueError("重复分片")
        frame.parts[dg.part] = PartRecord(dg, received, dealer, take_at)
        return frame

    def incomplete(self) -> list[Frame]:
        return [f for f in self.frames.values() if not f.complete]

    def complete(self) -> list[Frame]:
        return [f for f in self.frames.values() if f.complete]
