"""复议与申诉：晚到图块、补设门界、最窄保守时间界。

规则要点：
- 屏幕上圈的区域按当时镜头配准投回线路，不可默认相机覆盖整个宽度；
- 两套证据是否在同一扇可证门线，用实时坐标区间判定；
- 补设门界只认候选动作后回读的落点，且 epoch 不符的旧亮沿档不能解释
  新落点的通过；
- 允许使用真实存在照片中的局部证据；缺证仍为空白，不能把部分缺失的
  时间轨推算成完整穿越；
- 凑不齐完整时序的斜穿不能当作可证违规。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .intervals import Iv, conservative_bound
from .routes import CameraMount, gate_band

PROVEN = "proven-same-gate"
UNPROVEN = "unproven-partial"
CONTRADICTED = "contradicted"

# 外站报来的观察点与本地投影之间允许的合成坐标容差（厘米）
OBS_TOLERANCE_CM = 2.0


@dataclass
class EvidenceVerdict:
    ref: str
    adopted: bool
    reason: str


@dataclass
class Assessment:
    case_id: str
    photographed: Iv | None
    projected: tuple[Iv, Iv] | None
    gate_candidates: list[str] = field(default_factory=list)
    excluded_gates: list[str] = field(default_factory=list)
    status: str = UNPROVEN
    same_gate: str | None = None
    verdicts: list[EvidenceVerdict] = field(default_factory=list)
    conservative: Iv | None = None
    conflict: bool = False
    violation_provable: bool = False

    def as_dict(self) -> dict:
        return {
            "case": self.case_id,
            "status": self.status,
            "same_gate": self.same_gate,
            "photographed": self.photographed.as_list() if self.photographed else None,
            "projected": ([self.projected[0].as_list(), self.projected[1].as_list()]
                          if self.projected else None),
            "gate_candidates": list(self.gate_candidates),
            "excluded_gates": list(self.excluded_gates),
            "verdicts": [vars(v) for v in self.verdicts],
            "conservative": self.conservative.as_list() if self.conservative else None,
            "conflict": self.conflict,
            "violation_provable": self.violation_provable,
        }


def assess_appeal(case_id: str, request: dict, mount: CameraMount,
                  lanes: list[dict], placements: list[dict],
                  captures: list[dict], current_epoch: int,
                  photographed: Iv | None,
                  time_evidence: list[Iv] = ()) -> Assessment:
    verdicts: list[EvidenceVerdict] = []
    # 1) 拍摄时刻的镜头配准必须当时有效
    if photographed is None or not mount.valid_at(photographed.lo):
        return Assessment(case_id, photographed, None,
                          verdicts=[EvidenceVerdict(
                              "camera-registration", False,
                              "拍摄时刻无有效配准，不可投回线路")])
    x_iv, y_iv = mount.project_crop(request["crop_px"])

    # 2) 观察点与投影的粗一致性（外站报点 vs 本地配准）
    obs = request.get("observed_position_cm")
    if obs is not None:
        dx = min(abs(obs[0] - x_iv.lo), abs(obs[0] - x_iv.hi),
                 0 if x_iv.contains(obs[0]) else float("inf"))
        dy = min(abs(obs[1] - y_iv.lo), abs(obs[1] - y_iv.hi),
                 0 if y_iv.contains(obs[1]) else float("inf"))
        if dx > OBS_TOLERANCE_CM or dy > OBS_TOLERANCE_CM:
            verdicts.append(EvidenceVerdict(
                "observed-position", False,
                "外站观察点与当时配准投影差距超容差"))

    # 3) 候选门线：投影区间与门带相交才可谈同一门线
    candidates: list[str] = []
    excluded: list[str] = []
    for lane in lanes:
        gx, gy = gate_band(lane)
        if x_iv.overlaps(gx) and y_iv.overlaps(gy):
            candidates.append(lane["id"])
        else:
            excluded.append(lane["id"])

    # 4) 补设门界与补采帧：只采纳同 epoch 且横向覆盖观察区间的
    adopted_any = False
    for cap in captures:
        ref = f"frame-{cap['frame']}"
        if cap["epoch"] != current_epoch:
            verdicts.append(EvidenceVerdict(
                ref, False,
                f"epoch {cap['epoch']} 非当前 {current_epoch}，旧亮沿档不能解释新落点"))
            continue
        window = Iv(*cap["window"])
        if not (window.contains(x_iv.lo) and window.contains(x_iv.hi)):
            verdicts.append(EvidenceVerdict(
                ref, False, "采样窗口未覆盖观察横向区间，缺证仍为空白"))
            continue
        verdicts.append(EvidenceVerdict(ref, True, "同 epoch 且窗口覆盖"))
        adopted_any = True
    for pl in placements:
        ref = f"gate-{pl['device']}"
        span = Iv(*pl["cross_span_cm"])
        if pl["epoch"] != current_epoch:
            verdicts.append(EvidenceVerdict(
                ref, False,
                f"epoch {pl['epoch']} 非当前 {current_epoch}，旧门界不作新判据"))
            continue
        if not (span.contains(x_iv.lo) and span.contains(x_iv.hi)):
            verdicts.append(EvidenceVerdict(
                ref, False, "门界横向跨度未覆盖观察区间"))
            continue
        verdicts.append(EvidenceVerdict(ref, True, "门界覆盖观察区间"))
        adopted_any = True

    # 5) 结论：证据不足保留不确定区间，绝不推算成完整穿越
    status = PROVEN if (adopted_any and len(candidates) == 1) else UNPROVEN
    same_gate = candidates[0] if status == PROVEN else None
    bound, conflict = conservative_bound(time_evidence)
    return Assessment(
        case_id=case_id,
        photographed=photographed,
        projected=(x_iv, y_iv),
        gate_candidates=candidates,
        excluded_gates=excluded,
        status=status,
        same_gate=same_gate,
        verdicts=verdicts,
        conservative=bound,
        conflict=conflict,
        violation_provable=False,  # 时序不完整，斜穿不可证为违规
    )
