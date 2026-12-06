"""线路版本、门架位置、相机配准与可到达区域。

坐标为本地合成坐标。赛道移动时先从固定参考点重建正交位置；未知横向
跨度不可按照片宽度补全。线路版本按半开时间段 [valid_from, valid_until)
生效；观测端的小图片只反映当时镜头方向。
"""
from __future__ import annotations

from dataclasses import dataclass

from .intervals import Iv


@dataclass(frozen=True)
class RouteVersion:
    version: str
    points: list
    field: list
    valid_from: float = float("-inf")
    valid_until: float = float("inf")

    def active_at(self, t: float) -> bool:
        return self.valid_from <= t < self.valid_until


class RouteBook:
    def __init__(self, versions) -> None:
        self.versions = list(versions)

    @classmethod
    def from_dict(cls, d: dict) -> "RouteBook":
        vs = [
            RouteVersion(
                p["version"], p["points"], p["field"],
                p.get("valid_from", float("-inf")),
                p.get("valid_until", float("inf")),
            )
            for p in d["positions"]
        ]
        return cls(vs)

    def at(self, t: float) -> RouteVersion | None:
        for v in self.versions:
            if v.active_at(t):
                return v
        return None


def point_in_poly(pt, poly) -> bool:
    x, y = pt
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


@dataclass(frozen=True)
class AffineMap:
    """像素 → 场地坐标的仿射配准（由三组控制点解出）。"""

    a: float
    b: float
    c: float
    d: float
    tx: float
    ty: float

    def project(self, px: float, py: float) -> tuple[float, float]:
        return (self.a * px + self.b * py + self.tx,
                self.c * px + self.d * py + self.ty)

    @classmethod
    def from_control_points(cls, pairs) -> "AffineMap":
        (p0, s0), (p1, s1), (p2, s2) = pairs
        dpx1, dpy1 = p1[0] - p0[0], p1[1] - p0[1]
        dpx2, dpy2 = p2[0] - p0[0], p2[1] - p0[1]
        det = dpx1 * dpy2 - dpx2 * dpy1
        if det == 0:
            raise ValueError("控制点共线，无法配准")
        dsx1, dsx2 = s1[0] - s0[0], s2[0] - s0[0]
        dsy1, dsy2 = s1[1] - s0[1], s2[1] - s0[1]
        a = (dsx1 * dpy2 - dsx2 * dpy1) / det
        b = (dsx2 * dpx1 - dsx1 * dpx2) / det
        c = (dsy1 * dpy2 - dsy2 * dpy1) / det
        d = (dsy2 * dpx1 - dsy1 * dpx2) / det
        return cls(a, b, c, d,
                   s0[0] - a * p0[0] - b * p0[1],
                   s0[1] - c * p0[0] - d * p0[1])


@dataclass
class CameraMount:
    """镜头方向只在 applied_from 之后有效；小图片只反映当时镜头方向。"""

    camera: int
    boot: int
    view: str
    applied_from: int
    pixels_to_site: AffineMap
    world_bounds: list | None = None
    uses_version: str | None = None

    def valid_at(self, t: float) -> bool:
        return t >= self.applied_from

    def project_crop(self, crop) -> tuple[Iv, Iv]:
        """crop=[x, y, w, h] 像素框 → 场地坐标区间（四角投影取包络）。"""
        x, y, w, h = crop
        xs, ys = [], []
        for px, py in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
            sx, sy = self.pixels_to_site.project(px, py)
            xs.append(sx)
            ys.append(sy)
        return Iv(min(xs), max(xs)), Iv(min(ys), max(ys))

    def covers(self, x_iv: Iv, y_iv: Iv) -> bool:
        """视域多边形是否完整覆盖该区间（不可默认相机覆盖整个宽度）。"""
        if not self.world_bounds:
            return False
        corners = [(x_iv.lo, y_iv.lo), (x_iv.lo, y_iv.hi),
                   (x_iv.hi, y_iv.lo), (x_iv.hi, y_iv.hi)]
        return all(point_in_poly(c, self.world_bounds) for c in corners)


def gate_band(lane: dict) -> tuple[Iv, Iv]:
    """门线两端的包络带。"""
    (x0, y0), (x1, y1) = lane["gate_from"], lane["gate_to"]
    return Iv(min(x0, x1), max(x0, x1)), Iv(min(y0, y1), max(y0, y1))
