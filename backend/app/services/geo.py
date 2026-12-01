"""地理距离与定位误差区间计算。

手机上报的定位带误差半径（本场景为 150 米），因此不能只给一个点估计距离，
更不能据此断言两个相近点位（例如 20 米与 100 米）谁一定更近。

这里用两个可复核的标准结果：

1. Haversine 公式计算上报坐标到界桩坐标的大圆距离 ``d``（点估计）；
2. 误差圆盘模型下，真实位置落在上报点 ``accuracy_m`` 半径内，由三角不等式，
   真实距离的保守区间恰为 ``[max(0, d - accuracy_m), d + accuracy_m]``。

区间重叠时，两个点的远近关系不可判定（indeterminate），调用方必须原样保留说明。
"""
from __future__ import annotations

import math
from typing import Sequence

EARTH_RADIUS_M = 6_371_000.0
METERS_PER_DEG_LAT = 111_320.0


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """返回两个 WGS84 十进制坐标之间的大圆距离（米）。"""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def offset_coord(lat: float, lng: float, north_m: float, east_m: float) -> tuple[float, float]:
    """以米为单位的局部北/东偏移换算成十进制经纬度（仅用于构造演练坐标）。"""
    d_lat = north_m / METERS_PER_DEG_LAT
    meters_per_deg_lng = METERS_PER_DEG_LAT * math.cos(math.radians(lat))
    d_lng = east_m / meters_per_deg_lng if meters_per_deg_lng else 0.0
    return lat + d_lat, lng + d_lng


def distance_bounds(distance_m: float, accuracy_m: float) -> tuple[float, float]:
    """误差圆盘下真实距离的上下界（米，下界不小于 0）。"""
    accuracy = max(0.0, float(accuracy_m or 0.0))
    d = max(0.0, float(distance_m))
    return max(0.0, d - accuracy), d + accuracy


def round_range(bounds: Sequence[float], digits: int = 1) -> list[float]:
    return [round(float(bounds[0]), digits), round(float(bounds[1]), digits)]


def ordering_relation(
    range_a: Sequence[float], range_b: Sequence[float]
) -> str:
    """比较两个真实距离区间。

    返回 ``a_closer`` / ``b_closer`` / ``indeterminate``。
    只有当一个区间的上界严格小于另一个区间的下界时，才能确定远近。
    """
    lo_a, hi_a = float(range_a[0]), float(range_a[1])
    lo_b, hi_b = float(range_b[0]), float(range_b[1])
    if hi_a < lo_b:
        return "a_closer"
    if hi_b < lo_a:
        return "b_closer"
    return "indeterminate"


def range_text(bounds: Sequence[float]) -> str:
    return f"{round(float(bounds[0])):g}–{round(float(bounds[1])):g} 米"
