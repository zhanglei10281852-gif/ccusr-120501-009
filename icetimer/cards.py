"""旧评审台的二进制计时卡。

小端 ``<0xC15B:uint16, start_generation:uint16, run_id:uint32,
split_from_ms:uint32, split_through_ms:uint32, frame_id:uint32,
rank_mode:uint8>``，后为覆盖前 21 字节的 CRC32。
rank_mode：0=只知区间，1=可进行精度复核，2=只保有已发生事实。
"""
from __future__ import annotations

from dataclasses import dataclass
import enum
import struct
import zlib

from .intervals import Iv

KIND = 0xC15B
CARD = struct.Struct("<HHIIIIB")
CARD_SIZE = CARD.size + 4  # 25


class RankMode(enum.IntEnum):
    INTERVAL_ONLY = 0    # 只知区间
    PRECISION_REVIEW = 1  # 可进行精度复核
    FACTS_ONLY = 2       # 只保有已发生事实


@dataclass(frozen=True)
class ResultCard:
    generation: int
    run: int
    split: Iv
    frame_id: int
    mode: RankMode

    def encode(self) -> bytes:
        body = CARD.pack(KIND, self.generation, self.run,
                         int(self.split.lo), int(self.split.hi),
                         self.frame_id, int(self.mode))
        return body + struct.pack("<I", zlib.crc32(body))

    @classmethod
    def decode(cls, raw: bytes) -> "ResultCard":
        if len(raw) != CARD_SIZE:
            raise ValueError("计时卡长度不符")
        body = raw[: CARD.size]
        crc = struct.unpack_from("<I", raw, CARD.size)[0]
        if zlib.crc32(body) != crc:
            raise ValueError("计时卡 CRC 不符")
        kind, generation, run, lo, hi, frame, mode = CARD.unpack(body)
        if kind != KIND or hi < lo:
            raise ValueError("原计时卡无法核对")
        return cls(generation, run, Iv(lo, hi), frame, RankMode(mode))
