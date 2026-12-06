"""固定前序：参考记录装置一次只能走一个方向的两种完整安排。

两条短道同一时段：一组已取起终沿正在复议（run 48，北线），一组尚未
正式出发（run 52，南线）。参考装置 port_capacity=1，本次只能走一个
方向并完成现场核准。无论选哪套：两组都至少拿到可核验最低结果，且
馆方承诺本轮至少交付一份完成精度。两套安排对下一次实机发令窗口、
哪组采用完整证据、见证时点有真实差异。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .clocks import ClockBook
from .intervals import Iv
from .segments import Entry, SegmentResult, build_segment, FULL

CHOICES = ("when_reference_north", "when_reference_south")


@dataclass
class Preamble:
    schedule: dict
    edges: dict
    captures: dict

    @classmethod
    def load(cls, root: Path) -> "Preamble":
        return cls(
            json.loads((root / "schedule.json").read_text(encoding="utf-8")),
            json.loads((root / "conditional-edges.json").read_text(encoding="utf-8")),
            json.loads((root / "conditional-captures.json").read_text(encoding="utf-8")),
        )


@dataclass
class PlannedRun:
    entry: Entry
    result: SegmentResult
    receiver: dict  # station / type / at


@dataclass
class Plan:
    choice: str
    deployment: Iv
    verified_run: int
    runs: dict[int, PlannedRun] = field(default_factory=dict)

    def problems(self, preamble: Preamble) -> list[str]:
        """对照馆方承诺核验：两组最低结果 + 至少一份完成精度，各自如期。"""
        out: list[str] = []
        sched = preamble.schedule
        fulls = 0
        for comp in sched["competitors"]:
            pr = self.runs.get(comp["run"])
            if pr is None:
                out.append(f"run {comp['run']} 无结果")
                continue
            lane_min = sched["minimum"][pr.entry.lane]
            if pr.result.split.width > lane_min["max_width_ms"]:
                out.append(f"run {comp['run']} 分段宽度 {pr.result.split.width} "
                           f"超最低 {lane_min['max_width_ms']}")
            if pr.receiver["at"] > lane_min["due"]:
                out.append(f"run {comp['run']} 交付 {pr.receiver['at']} "
                           f"晚于 {lane_min['due']}")
            if pr.result.precision == FULL:
                fulls += 1
                if pr.result.split.width > sched["full_commitment"]["max_split_uncertainty_ms"]:
                    out.append(f"run {comp['run']} 完成精度超标")
                if pr.receiver["at"] > sched["full_commitment"]["due"]:
                    out.append(f"run {comp['run']} 完成精度交付超时")
        if fulls < sched["full_commitment"]["count"]:
            out.append("完成精度份数不足")
        return out


def build_plan(preamble: Preamble, choice: str) -> Plan:
    """按所选方向，把参考器分派的原始沿换算成共同时间并配对成分段。"""
    if choice not in CHOICES:
        raise ValueError(f"未知安排 {choice}")
    edges = preamble.edges[choice]
    caps = preamble.captures[choice]
    clocks = ClockBook()
    for a in edges["anchors"]:
        clocks.add(a["name"], a["boot"], a["local"], Iv(*a["common"]))
    raw: dict[tuple[int, str], tuple[Iv, dict]] = {}
    for c in edges["captured_raw"]:
        iv = clocks.to_common(c["device"], c["boot"], c["tick"])
        if iv is None:
            raise ValueError(f"设备 {c['device']} 缺少共同时间锚点")
        raw[(c["run"], c["kind"])] = (iv, c)
    sched = preamble.schedule
    plan = Plan(choice, Iv(*caps["dual_tick"]), caps["verified_run"])
    receivers = {r["run"]: r for r in caps["receivers"]}
    for comp in sched["competitors"]:
        run = comp["run"]
        entry = Entry(run, comp["lane"], comp["needs"])
        start_iv, s_ev = raw[(run, "start-physical")]
        finish_iv, f_ev = raw[(run, "beam-crossing")]
        lane_min = sched["minimum"][entry.lane]["max_width_ms"]
        result = build_segment(
            entry, start_iv, finish_iv,
            sched["full_commitment"]["max_split_uncertainty_ms"], lane_min,
            evidence=[f"{s_ev['device']}#{s_ev['seq']}",
                      f"{f_ev['device']}#{f_ev['seq']}"],
        )
        plan.runs[run] = PlannedRun(entry, result, receivers[run])
    return plan


def reference_fits_both(preamble: Preamble) -> bool:
    """一个部署窗口内是否塞得下两个方向（含搬运）。"""
    ref = preamble.schedule["reference"]
    need = 2 * ref["time_each_direction_ms"] + ref["carry_ms"]
    have = ref["deployment_window"][1] - ref["deployment_window"][0]
    return need <= have


def compare(a: Plan, b: Plan) -> dict:
    """两套安排的真实差异：发令窗口、完整证据归属、见证时点与精度。"""
    runs = sorted(set(a.runs) | set(b.runs))
    return {
        "deployment": {a.choice: a.deployment.as_list(),
                       b.choice: b.deployment.as_list()},
        "verified_run": {a.choice: a.verified_run, b.choice: b.verified_run},
        "witness_at": {a.choice: {r: a.runs[r].receiver["at"] for r in runs},
                       b.choice: {r: b.runs[r].receiver["at"] for r in runs}},
        "precision": {a.choice: {r: a.runs[r].result.precision for r in runs},
                      b.choice: {r: b.runs[r].result.precision for r in runs}},
    }
