"""新计时台的 JSON 行日志。

command_set=已收到，armed=现场触发板实际生效，beam-crossing=独立硬件看到
通过，disarmed=关闭完成。不同 epoch/boot 不回写旧组。
"""
from __future__ import annotations

from dataclasses import dataclass
import json


@dataclass(frozen=True)
class NtEvent:
    where: str
    epoch: int
    boot: int
    event: str
    tick: int
    cloud_at: int | None = None
    aim: str | None = None
    run: int | None = None
    input: int | None = None


def parse_ndjson(text: str) -> list[NtEvent]:
    out: list[NtEvent] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        out.append(NtEvent(
            where=d["where"], epoch=d["epoch"], boot=d["boot"],
            event=d["event"], tick=d["tick"],
            cloud_at=d.get("cloud_at"), aim=d.get("aim"),
            run=d.get("run"), input=d.get("input"),
        ))
    return out


class NewTimerLog:
    def __init__(self, events) -> None:
        self.events = list(events)

    def scoped(self, run: int, epoch: int, boot: int) -> list[NtEvent]:
        """只取本轮本 epoch/boot 的事件。"""
        return [e for e in self.events
                if e.run == run and e.epoch == epoch and e.boot == boot]

    def writeback_attempts(self, run: int, epoch: int, boot: int) -> list[NtEvent]:
        """声称属于本 run 但 epoch/boot 不符的事件（禁止回写旧组）。"""
        return [e for e in self.events
                if e.run == run and (e.epoch, e.boot) != (epoch, boot)]

    def chain_ok(self, run: int, epoch: int, boot: int) -> bool:
        """command_set → armed → beam-crossing 按采样顺序齐全。"""
        kinds = [e.event for e in sorted(self.scoped(run, epoch, boot),
                                         key=lambda e: e.tick)]
        pos = -1
        for want in ("command_set", "armed", "beam-crossing"):
            try:
                pos = kinds.index(want, pos + 1)
            except ValueError:
                return False
        return True
