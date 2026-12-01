"""下一站领办凭据领域服务。

业务规则（对应“任务派发手机页 · 附近可走路线”需求）：

* 巡护员在手机上按当班巡护任务检索附近仍能领走的界桩，结果区分
  ``claimable``（可领取）与 ``view_only``（只能查看）。
* “标记为下一站”只是意向记录（mark），不预留、不派给任何人；两部手机
  先后标记 08 不决定归属。
* 值守可以对急着去现场的人授予短时保留（hold，带 TTL）。保留期间只有
  被保留人本人可领；保留不是派给——超时未领取由扫描器过时释放，回到
  可领池。
* 只有 ``claim`` 在一个 SQLite 写事务里原子成功，才签发“下一站领办凭据”
  （credential），界桩至此才算派给领取人；同一界桩并发/重复领取只有一个
  赢家，后到者得到 ``ALREADY_CLAIMED`` 与赢家信息，并被引导改领其他可走点。
* 凭据用于巡护路线签到（checkin）；签到后该点计入“本人已走”，不再列入
  本次待做；已改派旁班的点（甲点）计入“旁班接手”，同样不计本班待做。
* 已领记录永久保存班组与领取位置，独立于附近筛选条件，随时可查回。
* 定位带 ``accuracy_m`` 误差半径时，距离同时返回点估计与可信区间；区间
  重叠的点位不给确定先后，保留可复核的算法与输入。
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Callable
import uuid

from app.services.geo import (
    distance_bounds,
    haversine_m,
    offset_coord,
    ordering_relation,
    range_text,
    round_range,
)
from app.store import store

DOC_KEY = "next_station"

# 演练坐标原点：淠河 A 段种子界桩（N32°38'12" E117°15'48"）附近。
FIX_LAT = 32.636700
FIX_LNG = 117.263300
DEFAULT_ACCURACY_M = 150.0
LATE_RECEIPT_THRESHOLD_SECONDS = 10

TEAM_A = {
    "team_id": "team-a",
    "team_name": "淠河A段原班巡护组",
    "shift_task_id": "DISP-20261201-A01",
    "task_content": "淠河A段当班巡护：06–10号界桩线（08站15分钟后临时关闭）",
    "route_ref": "PATR-0001",
    "shift_date": "2026-12-01",
}
TEAM_B = {
    "team_id": "team-b",
    "team_name": "淠河B段接班组（旁班）",
    "task_ref": "DISP-20261130-B07",
}
RANGER_DIRECTORY = [
    {
        "ranger_id": "ranger-li",
        "alias": "li",
        "name": "小李",
        "phone_id": "phone-li",
        "team_id": "team-a",
    },
    {
        "ranger_id": "ranger-chen",
        "alias": "chen",
        "name": "小陈",
        "phone_id": "phone-chen",
        "team_id": "team-a",
    },
]
DUTY_DIRECTORY = {
    "duty_id": "duty-zhou",
    "name": "周值班",
    "role": "值守",
    "phone_id": "duty-console",
}


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", ""))
    except ValueError:
        return None


def _station(
    code: str,
    name: str,
    marker_code: str,
    north_m: float,
    east_m: float,
    *,
    closure: dict[str, Any] | None = None,
    assignment: dict[str, Any] | None = None,
    walkable: bool = True,
) -> dict[str, Any]:
    lat, lng = offset_coord(FIX_LAT, FIX_LNG, north_m, east_m)
    station: dict[str, Any] = {
        "code": code,
        "name": name,
        "marker_code": marker_code,
        "lat": round(lat, 7),
        "lng": round(lng, 7),
        "walkable": walkable,
        "on_shift_route": True,
    }
    if closure:
        station["closure"] = closure
    if assignment:
        station["assignment"] = assignment
    return station


def build_scenario_doc(now: datetime) -> dict[str, Any]:
    """构造“小李/小陈竞领 08”剧本的初始场景文档（状态全部为空）。"""
    t0 = now
    stations = [
        _station(
            "07", "07号界桩（近岸点）", "MARK-SHH-007",
            north_m=20.0, east_m=0.0,
        ),
        _station(
            "10", "10号界桩（桥东点）", "MARK-SHH-010",
            north_m=0.0, east_m=100.0,
        ),
        _station(
            "甲", "甲点（旧任务甲点）", "MARK-OLD-JIA",
            north_m=150.0, east_m=-120.0,
            assignment={
                "state": "reassigned",
                "team_id": TEAM_B["team_id"],
                "team_name": TEAM_B["team_name"],
                "task_ref": TEAM_B["task_ref"],
                "reassigned_at": iso(t0 - timedelta(days=1)),
                "reason": "旧任务的甲点已经改派旁班接手",
            },
        ),
        _station(
            "08", "08号界桩（闸口通道）", "MARK-SHH-008",
            north_m=300.0, east_m=0.0,
            closure={
                "closes_at": iso(t0 + timedelta(minutes=15)),
                "reason": "上游闸口临时检修，08站通道15分钟后关闭",
            },
        ),
        _station(
            "09", "09号界桩（河湾点）", "MARK-SHH-009",
            north_m=300.0, east_m=240.0,
        ),
        _station(
            "06", "06号界桩（上游点）", "MARK-SHH-006",
            north_m=-420.0, east_m=0.0,
        ),
    ]
    return {
        "doc_kind": "next_station_scenario",
        "version": 1,
        "scenario_t0": iso(t0),
        "time_note": "时间由服务时钟决定；剧本演练使用固定虚拟时钟，保证可重复。",
        "team": dict(TEAM_A),
        "rangers": [dict(r) for r in RANGER_DIRECTORY],
        "duty": dict(DUTY_DIRECTORY),
        "other_teams": [dict(TEAM_B)],
        "default_fix": {
            "lat": FIX_LAT,
            "lng": FIX_LNG,
            "accuracy_m": DEFAULT_ACCURACY_M,
        },
        "stations": stations,
        "marks": [],
        "holds": [],
        "claims": [],
        "checkins": [],
        "attempts": [],
        "events": [],
        "seq": {"mark": 0, "hold": 0, "claim": 0, "checkin": 0, "event": 0, "attempt": 0},
    }


class NextStationService:
    """下一站领办凭据领域服务；所有写操作在 ``next_station`` 文档事务内完成。"""

    DOC_KEY = DOC_KEY

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or datetime.now

    # ── 基础工具 ──────────────────────────────────────────────

    def now(self) -> datetime:
        return self._clock()

    @contextmanager
    def _doc_tx(self):
        """打开 next_station 文档写事务；空文档时按当前时钟初始化剧本。"""
        with store.edit(self.DOC_KEY):
            rows = store.rows(self.DOC_KEY)
            if not rows:
                rows.append(build_scenario_doc(self.now()))
            doc = rows[0]
            self._sweep_expired(doc, self.now())
            yield doc

    def _event(
        self,
        doc: dict[str, Any],
        kind: str,
        message: str,
        now: datetime | None = None,
        **ref: Any,
    ) -> dict[str, Any]:
        doc["seq"]["event"] += 1
        event = {
            "id": doc["seq"]["event"],
            "at": iso(now or self.now()),
            "kind": kind,
            "message": message,
            **ref,
        }
        doc["events"].append(event)
        return event

    def _resolve_ranger(
        self,
        doc: dict[str, Any],
        ranger_id: str | None = None,
        phone_id: str | None = None,
        ranger_name: str | None = None,
    ) -> dict[str, Any] | None:
        """按 ranger_id / alias / phone_id / 姓名 解析当班巡护员。

        并发测试等场景允许传入目录外的临时身份（仍归入本班），但手机页只
        暴露小李、小陈两个身份。
        """
        key = (ranger_id or phone_id or ranger_name or "").strip()
        if not key:
            return None
        for ranger in doc.get("rangers", []):
            if key in (
                ranger.get("ranger_id"),
                ranger.get("alias"),
                ranger.get("phone_id"),
                ranger.get("name"),
            ):
                return dict(ranger)
        if ranger_id or ranger_name:
            return {
                "ranger_id": ranger_id or f"ranger-{key}",
                "alias": None,
                "name": ranger_name or key,
                "phone_id": phone_id or f"phone-{key}",
                "team_id": doc["team"]["team_id"],
            }
        return None

    @staticmethod
    def _find_station(doc: dict[str, Any], code: str | int | None) -> dict[str, Any] | None:
        if code is None:
            return None
        text = str(code)
        return next((s for s in doc["stations"] if s["code"] == text), None)

    @staticmethod
    def _active_hold(doc: dict[str, Any], code: str) -> dict[str, Any] | None:
        return next(
            (h for h in doc["holds"] if h["station_code"] == code and h["status"] == "active"),
            None,
        )

    @staticmethod
    def _claim_of(doc: dict[str, Any], code: str) -> dict[str, Any] | None:
        return next((c for c in doc["claims"] if c["station_code"] == code), None)

    # ── 时间过期扫描：保留过时释放、临时关闭到达 ───────────────

    def _sweep_expired(self, doc: dict[str, Any], now: datetime) -> None:
        for hold in doc.get("holds", []):
            if hold.get("status") != "active":
                continue
            expires = parse_dt(hold.get("expires_at"))
            if expires is not None and expires <= now:
                hold["status"] = "released"
                hold["released_at"] = iso(now)
                hold["release_reason"] = "ttl_expired"
                self._event(
                    doc,
                    "hold_released",
                    f"{hold['station_code']} 站的短时保留 {hold['hold_code']} "
                    f"（给 {hold['ranger_name']}）超时仍未领取，已过时释放回可领池；"
                    "保留期间未产生派给。",
                    now=now,
                    station_code=hold["station_code"],
                    hold_code=hold["hold_code"],
                    ranger_id=hold["ranger_id"],
                )
        for station in doc.get("stations", []):
            closure = station.get("closure")
            if not closure or closure.get("closure_event"):
                continue
            closes = parse_dt(closure.get("closes_at"))
            if closes is not None and closes <= now:
                closure["closure_event"] = "emitted"
                closure["closed_at"] = iso(now)
                self._event(
                    doc,
                    "station_closed",
                    f"{station['code']} 站临时关闭时间已到，停止新的领办；"
                    "此前已签发的凭据与签到仍然有效。",
                    now=now,
                    station_code=station["code"],
                )

    # ── 位置归一化与距离视图 ──────────────────────────────────

    def _norm_location(self, location: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
        loc = location or {}
        try:
            lat = float(loc.get("lat", doc_default_lat()))
            lng = float(loc.get("lng", doc_default_lng()))
            accuracy = float(loc.get("accuracy_m", DEFAULT_ACCURACY_M))
        except (TypeError, ValueError):
            lat, lng, accuracy = FIX_LAT, FIX_LNG, DEFAULT_ACCURACY_M
        accuracy = max(0.0, min(accuracy, 10_000.0))
        reported_at = loc.get("reported_at") or iso(now)
        received_at = loc.get("received_at") or iso(now)
        reported = parse_dt(reported_at)
        received = parse_dt(received_at)
        delay = int((received - reported).total_seconds()) if reported and received else None
        late = bool(delay is not None and delay > LATE_RECEIPT_THRESHOLD_SECONDS)
        return {
            "lat": round(lat, 7),
            "lng": round(lng, 7),
            "accuracy_m": accuracy,
            "reported_at": reported_at,
            "received_at": received_at,
            "delay_seconds": delay,
            "receipt_late": late,
        }

    def _closure_view(self, station: dict[str, Any], now: datetime) -> dict[str, Any] | None:
        closure = station.get("closure")
        if not closure:
            return None
        closes = parse_dt(closure.get("closes_at"))
        seconds_left = int((closes - now).total_seconds()) if closes else None
        closed = seconds_left is not None and seconds_left <= 0
        if seconds_left is None:
            text = "关闭时间未知"
        elif closed:
            text = "已到临时关闭时间"
        elif seconds_left < 300:
            text = f"还有 {seconds_left // 60} 分 {seconds_left % 60} 秒关闭"
        else:
            text = f"还有 {seconds_left // 60} 分钟关闭"
        return {
            "closes_at": closure.get("closes_at"),
            "seconds_left": seconds_left if seconds_left is not None and seconds_left > 0 else 0,
            "closed": closed,
            "reason": closure.get("reason", ""),
            "text": text,
        }

    def _hold_public(self, hold: dict[str, Any] | None, now: datetime) -> dict[str, Any] | None:
        if not hold:
            return None
        expires = parse_dt(hold.get("expires_at"))
        remaining = int((expires - now).total_seconds()) if expires else None
        return {
            "id": hold["id"],
            "hold_code": hold["hold_code"],
            "station_code": hold["station_code"],
            "ranger_id": hold["ranger_id"],
            "ranger_name": hold["ranger_name"],
            "phone_id": hold.get("phone_id"),
            "granted_by": hold.get("granted_by"),
            "granted_at": hold.get("granted_at"),
            "expires_at": hold.get("expires_at"),
            "ttl_seconds": hold.get("ttl_seconds"),
            "remaining_seconds": max(remaining, 0) if remaining is not None else None,
            "status": hold.get("status"),
            "reason": hold.get("reason", ""),
        }

    @staticmethod
    def _claim_public(claim: dict[str, Any] | None) -> dict[str, Any] | None:
        return dict(claim) if claim else None

    def _station_view(
        self,
        doc: dict[str, Any],
        station: dict[str, Any],
        now: datetime,
        viewer_id: str | None = None,
        fix: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        closure = self._closure_view(station, now)
        hold = self._active_hold(doc, station["code"])
        claim = self._claim_of(doc, station["code"])
        assignment = station.get("assignment")
        reassigned = bool(assignment and assignment.get("state") == "reassigned")
        closed = bool(closure and closure["closed"])

        distance_m = None
        bounds = None
        if fix:
            distance_m = haversine_m(fix["lat"], fix["lng"], station["lat"], station["lng"])
            bounds = distance_bounds(distance_m, fix.get("accuracy_m", DEFAULT_ACCURACY_M))

        # 状态优先级：改派 > 已领取 > 已关闭 > 保留中 > 可领取。
        if reassigned:
            state = "reassigned"
            claimable = False
            state_text = (
                f"{station['code']} 点是旧任务点位，已改派{assignment.get('team_name')}接手"
                f"（{assignment.get('reason', '已改派')}）；当班只能查看，不能再领。"
            )
        elif claim:
            state = "claimed"
            claimable = False
            state_text = (
                f"{station['code']} 站已由 {claim['ranger_name']}（{claim['team_name']}，"
                f"手机 {claim.get('phone_id')}）领取，凭据 {claim['credential_code']}，"
                "该点仅可查看。"
            )
        elif closed:
            state = "closed"
            claimable = False
            state_text = f"{station['code']} 站已临时关闭，停止领办：{closure['reason']}"
        elif hold:
            mine = viewer_id is not None and hold["ranger_id"] == viewer_id
            state = "held"
            claimable = mine
            if mine:
                state_text = (
                    f"值守已为你短时保留 {station['code']} 站（{self._hold_public(hold, now)['remaining_seconds']} 秒后到期）；"
                    "请尽快领取生成凭据，超时未领保留会自动释放。"
                )
            else:
                state_text = (
                    f"{station['code']} 站正短时保留给 {hold['ranger_name']}"
                    f"（{self._hold_public(hold, now)['remaining_seconds']} 秒后到期）；"
                    "保留期间仅本人可领，且在其确实领取前不算派给他。"
                )
        else:
            state = "claimable"
            claimable = True
            if closure and not closed:
                state_text = f"{station['code']} 站仍可领取；{closure['reason']}，{closure['text']}。"
            else:
                state_text = f"{station['code']} 站当前可领取，领取后签发下一站领办凭据。"

        view: dict[str, Any] = {
            "station_code": station["code"],
            "name": station["name"],
            "marker_code": station["marker_code"],
            "lat": station["lat"],
            "lng": station["lng"],
            "walkable": station.get("walkable", True),
            "on_shift_route": station.get("on_shift_route", True),
            "state": state,
            "state_text": state_text,
            "claimable": claimable,
            "view_only": not claimable,
            "held_for_me": state == "held" and viewer_id is not None and hold is not None
            and hold["ranger_id"] == viewer_id,
            "mine": claim is not None and viewer_id is not None and claim["ranger_id"] == viewer_id,
            "closure": closure,
            "hold": self._hold_public(hold, now),
            "claim": self._claim_public(claim),
            "assignment": assignment,
            "distance_m": round(distance_m, 1) if distance_m is not None else None,
            "distance_range_m": round_range(bounds) if bounds else None,
            "distance_text": None,
            "suggested_station_code": None,
        }
        if distance_m is not None and bounds is not None:
            accuracy = fix.get("accuracy_m", DEFAULT_ACCURACY_M) if fix else DEFAULT_ACCURACY_M
            view["distance_text"] = (
                f"按上报坐标直线约 {round(distance_m):g} 米；定位误差半径 {accuracy:g} 米，"
                f"真实距离可信区间 {range_text(bounds)}（不保证点估计先后）"
            )
        return view

    def _ordering_analysis(self, items: list[dict[str, Any]], accuracy: float) -> dict[str, Any]:
        """对带区间的距离结果做可验证的先后分析，重点保留 20m/100m 不确定对。"""
        pair_records: list[dict[str, Any]] = []
        for i, a in enumerate(items):
            if not a.get("distance_range_m"):
                continue
            for b in items[i + 1:]:
                if not b.get("distance_range_m"):
                    continue
                relation = ordering_relation(a["distance_range_m"], b["distance_range_m"])
                if relation != "indeterminate":
                    continue
                pair_records.append(
                    {
                        "a_code": a["station_code"],
                        "b_code": b["station_code"],
                        "a_distance_m": a["distance_m"],
                        "b_distance_m": b["distance_m"],
                        "a_range_m": a["distance_range_m"],
                        "b_range_m": b["distance_range_m"],
                        "relation": "indeterminate",
                        "explanation": (
                            f"{a['station_code']} 区间 {a['distance_range_m'][0]:g}–"
                            f"{a['distance_range_m'][1]:g}m 与 {b['station_code']} 区间 "
                            f"{b['distance_range_m'][0]:g}–{b['distance_range_m'][1]:g}m 重叠，"
                            "误差半径内无法确定准确先后"
                        ),
                    }
                )
        highlight = next(
            (
                p for p in pair_records
                if {p["a_code"], p["b_code"]} == {"07", "10"}
                or (p["a_distance_m"] is not None and p["b_distance_m"] is not None
                    and min(p["a_distance_m"], p["b_distance_m"]) <= 25
                    and max(p["a_distance_m"], p["b_distance_m"]) >= 90)
            ),
            None,
        )
        order = sorted(
            [i for i in items if i.get("distance_m") is not None],
            key=lambda x: x["distance_m"],
        )
        if highlight:
            statement = (
                f"定位精度为 {accuracy:g} 米时，不能假装 20 米与 100 米一定有准确先后："
                f"{highlight['a_code']} 号桩点估计约 {highlight['a_distance_m']:g} 米、"
                f"可信区间 {range_text(highlight['a_range_m'])}；"
                f"{highlight['b_code']} 号桩点估计约 {highlight['b_distance_m']:g} 米、"
                f"可信区间 {range_text(highlight['b_range_m'])}；两区间重叠，"
                "因此列表只按上报坐标的点估计排序供参考，归属以服务端原子领取顺序为准。"
            )
        else:
            statement = (
                f"定位误差半径 {accuracy:g} 米：距离同时给出点估计与可信区间；"
                "区间重叠的点位先后不可确定，请勿按点估计强行排队。"
            )
        return {
            "accuracy_m": accuracy,
            "method": "haversine_wgs84_point_plus_error_disk_bounds",
            "point_estimate_order": [i["station_code"] for i in order],
            "indeterminate_pairs": pair_records,
            "highlight_pair": highlight,
            "statement": statement,
            "verification": {
                "formula": "d=haversine(lat,lng,marker); range=[max(0,d-accuracy_m), d+accuracy_m]",
                "inputs": {
                    "accuracy_m": accuracy,
                    "coordinate_system": "WGS84 decimal degrees",
                    "range_model": "ranger true position inside reported fix accuracy disk",
                },
            },
        }

    # ── 场景重置与当班任务同步 ────────────────────────────────

    def reset_scenario(self, now: datetime | None = None) -> dict[str, Any]:
        target = now or self.now()
        with store.edit(self.DOC_KEY):
            rows = store.rows(self.DOC_KEY)
            doc = build_scenario_doc(target)
            if rows:
                rows[0] = doc
                del rows[1:]
            else:
                rows.append(doc)
        # 跨模块把当班任务单同步到“任务派发”列表（事务已提交，避免嵌套写锁）。
        self._sync_dispatch_task(doc)
        return doc

    @staticmethod
    def _sync_dispatch_task(doc: dict[str, Any]) -> None:
        team = doc["team"]
        with store.edit("dispatch"):
            rows = store.rows("dispatch")
            code = team["shift_task_id"]
            existing = next((r for r in rows if r.get("登记编号") == code), None)
            fields = {
                "任务内容": f"当班巡护：{team['task_content']}",
                "指派人员": "小李、小陈",
                "执行时段": f"{team['shift_date']} 当班",
                "完成状态": "进行中",
                "负责人": doc["duty"]["name"],
                "生效版本": "v1.0",
                "备注说明": "下一站领办凭据演练任务；路线含08站（临关）、09站与已改派甲点",
            }
            if existing is not None:
                existing.update(fields)
                existing["status"] = "已确认"
                existing["pending"] = False
            else:
                new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
                rows.append(
                    {
                        "id": new_id,
                        "status": "已确认",
                        "pending": False,
                        "abnormal": False,
                        "登记编号": code,
                        **fields,
                    }
                )

    def scenario_state(self) -> dict[str, Any]:
        rows = store.rows(self.DOC_KEY)
        return rows[0] if rows else {"initialized": False}

    # ── 附近检索 ─────────────────────────────────────────────

    def nearby(
        self,
        *,
        ranger_id: str | None = None,
        phone_id: str | None = None,
        ranger_name: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        accuracy_m: float | None = None,
        radius_m: float | None = None,
        keyword: str | None = None,
    ) -> dict[str, Any]:
        with self._doc_tx() as doc:
            now = self.now()
            viewer = self._resolve_ranger(doc, ranger_id, phone_id, ranger_name)
            default_fix = doc.get("default_fix", {})
            use_lat = float(lat) if lat is not None else float(default_fix["lat"])
            use_lng = float(lng) if lng is not None else float(default_fix["lng"])
            use_acc = float(accuracy_m) if accuracy_m is not None else float(
                default_fix.get("accuracy_m", DEFAULT_ACCURACY_M)
            )
            fix = {"lat": use_lat, "lng": use_lng, "accuracy_m": use_acc}

            keyword_text = (keyword or "").strip().casefold()
            views: list[dict[str, Any]] = []
            for station in doc["stations"]:
                if keyword_text:
                    haystack = " ".join(
                        str(station.get(k, ""))
                        for k in ("code", "name", "marker_code")
                    ).casefold()
                    if keyword_text not in haystack:
                        continue
                view = self._station_view(doc, station, now, viewer["ranger_id"] if viewer else None, fix)
                views.append(view)

            # 可领取备选（用于“08 不可领时该去 09”的引导），按点估计距离排序。
            claimable_views = [v for v in views if v["claimable"]]
            claimable_sorted = sorted(
                claimable_views,
                key=lambda v: (v["distance_m"] is None, v["distance_m"] or 0),
            )
            nearest_claimable = claimable_sorted[0]["station_code"] if claimable_sorted else None
            for view in views:
                if not view["claimable"] and view["state"] in ("held", "claimed", "closed"):
                    view["suggested_station_code"] = nearest_claimable

            if radius_m is not None:
                views = [
                    v for v in views
                    if v["distance_m"] is not None and v["distance_m"] <= float(radius_m)
                ]

            views.sort(key=lambda v: (v["distance_m"] is None, v["distance_m"] or 0))
            ordering = self._ordering_analysis(views, use_acc)
            summary = {
                "total": len(views),
                "claimable": sum(1 for v in views if v["state"] == "claimable"),
                "held": sum(1 for v in views if v["state"] == "held"),
                "claimed": sum(1 for v in views if v["state"] == "claimed"),
                "reassigned": sum(1 for v in views if v["state"] == "reassigned"),
                "closed": sum(1 for v in views if v["state"] == "closed"),
                "view_only": sum(1 for v in views if v["view_only"]),
            }
            return {
                "ok": True,
                "server_time": iso(now),
                "context": {
                    "team": doc["team"],
                    "rangers": doc["rangers"],
                    "duty": doc["duty"],
                    "scenario_t0": doc.get("scenario_t0"),
                },
                "viewer": viewer,
                "location": fix,
                "distance_method": "haversine_wgs84",
                "ordering": ordering,
                "items": views,
                "summary": summary,
                "suggested_alternative": nearest_claimable,
                "message": (
                    f"已按当班任务「{doc['team']['task_content']}」检索附近界桩；"
                    "可领取与仅查看已分开标注，距离保留误差区间。"
                ),
            }

    # ── 标记下一站（意向） ────────────────────────────────────

    def mark_next(
        self,
        *,
        station_code: str,
        ranger_id: str | None = None,
        phone_id: str | None = None,
        ranger_name: str | None = None,
        location: dict[str, Any] | None = None,
        note: str | None = None,
        client_ref: str | None = None,
    ) -> dict[str, Any]:
        with self._doc_tx() as doc:
            now = self.now()
            ranger = self._resolve_ranger(doc, ranger_id, phone_id, ranger_name)
            if ranger is None:
                return {"ok": False, "code": "UNKNOWN_RANGER", "message": "无法识别巡护员身份（ranger_id/phone_id）"}
            station = self._find_station(doc, station_code)
            if station is None:
                return {"ok": False, "code": "NOT_FOUND", "message": f"界桩 {station_code} 不在当班巡护路线上"}

            loc = self._norm_location(location, now)
            doc["seq"]["mark"] += 1
            mark = {
                "id": doc["seq"]["mark"],
                "mark_code": f"NEXT-MARK-{doc['seq']['mark']:04d}",
                "seq": doc["seq"]["mark"],
                "client_ref": client_ref,
                "ranger_id": ranger["ranger_id"],
                "ranger_name": ranger["name"],
                "team_id": ranger["team_id"],
                "phone_id": ranger.get("phone_id") or phone_id or f"phone-{ranger['ranger_id']}",
                "station_code": station["code"],
                "station_name": station["name"],
                "marked_at": iso(now),
                "location": loc,
                "note": note or "",
            }
            doc["marks"].append(mark)
            receipt_desc = (
                f"定位回执迟到 {loc['delay_seconds']} 秒"
                if loc["receipt_late"] and loc["delay_seconds"] is not None
                else "定位回执正常"
            )
            self._event(
                doc,
                "next_marked",
                f"{ranger['name']}（手机 {mark['phone_id']}）把 {station['code']} 站标为下一站；"
                f"仅为意向，不占桩、不派单；{receipt_desc}，误差半径 {loc['accuracy_m']:g} 米。",
                now=now,
                station_code=station["code"],
                mark_id=mark["id"],
                phone_id=mark["phone_id"],
                ranger_id=ranger["ranger_id"],
            )
            view = self._station_view(doc, station, now, ranger["ranger_id"], loc)
            return {
                "ok": True,
                "code": "MARKED",
                "message": f"已把 {station['code']} 站标记为下一站（意向记录，不预留、不派给）",
                "mark": mark,
                "station": view,
            }

    # ── 值守短时保留 ─────────────────────────────────────────

    def grant_hold(
        self,
        *,
        station_code: str,
        ranger_id: str | None = None,
        phone_id: str | None = None,
        ranger_name: str | None = None,
        granted_by: str | None = None,
        ttl_seconds: int = 300,
        reason: str | None = None,
    ) -> dict[str, Any]:
        with self._doc_tx() as doc:
            now = self.now()
            station = self._find_station(doc, station_code)
            if station is None:
                return {"ok": False, "code": "NOT_FOUND", "message": f"界桩 {station_code} 不存在"}
            ranger = self._resolve_ranger(doc, ranger_id, phone_id, ranger_name)
            if ranger is None:
                return {"ok": False, "code": "UNKNOWN_RANGER", "message": "保留对象巡护员身份无法识别"}
            if station.get("assignment", {}).get("state") == "reassigned":
                return {
                    "ok": False, "code": "REASSIGNED",
                    "message": f"{station['code']} 甲点已改派旁班，不能对本班保留或领办",
                }
            if self._claim_of(doc, station["code"]) is not None:
                claim = self._claim_of(doc, station["code"])
                return {
                    "ok": False, "code": "ALREADY_CLAIMED",
                    "message": f"{station['code']} 站已由 {claim['ranger_name']} 领取，无需保留",
                    "claim": self._claim_public(claim),
                }
            closure = self._closure_view(station, now)
            if closure and closure["closed"]:
                return {"ok": False, "code": "CLOSED", "message": f"{station['code']} 站已临时关闭，不能保留"}
            existing = self._active_hold(doc, station["code"])
            if existing is not None:
                if existing["ranger_id"] == ranger["ranger_id"]:
                    return {
                        "ok": True, "code": "HOLD_EXISTS", "reused": True,
                        "message": f"{station['code']} 站已为 {ranger['name']} 保留，沿用原保留单",
                        "hold": self._hold_public(existing, now),
                    }
                return {
                    "ok": False, "code": "HOLD_EXISTS",
                    "message": (
                        f"{station['code']} 站已短时保留给 {existing['ranger_name']}"
                        f"（{self._hold_public(existing, now)['remaining_seconds']} 秒到期），"
                        "值守不能同时保留给两人"
                    ),
                    "hold": self._hold_public(existing, now),
                }

            # 真实手机页默认 300 秒、值守表单下限 30 秒；接口允许更短 TTL
            # 以便自动化演练验证“过时释放”。
            ttl = max(1, min(int(ttl_seconds or 300), 86_400))
            doc["seq"]["hold"] += 1
            hold = {
                "id": doc["seq"]["hold"],
                "hold_code": f"HOLD-{doc['seq']['hold']:04d}",
                "station_code": station["code"],
                "ranger_id": ranger["ranger_id"],
                "ranger_name": ranger["name"],
                "phone_id": ranger.get("phone_id") or phone_id,
                "team_id": ranger["team_id"],
                "granted_by": granted_by or doc["duty"]["name"],
                "granted_at": iso(now),
                "ttl_seconds": ttl,
                "expires_at": iso(now + timedelta(seconds=ttl)),
                "status": "active",
                "reason": reason or "急着去现场，值守同意短时保留",
            }
            doc["holds"].append(hold)
            self._event(
                doc,
                "hold_granted",
                f"值守 {hold['granted_by']} 为 {ranger['name']} 短时保留 {station['code']} 站 "
                f"{ttl} 秒（{hold['expires_at']} 到期）；保留不等于派给，领取后才签发凭据。",
                now=now,
                station_code=station["code"],
                hold_code=hold["hold_code"],
                ranger_id=ranger["ranger_id"],
            )
            view = self._station_view(doc, station, now, ranger["ranger_id"])
            return {
                "ok": True, "code": "HOLD_GRANTED",
                "message": f"已为 {ranger['name']} 短时保留 {station['code']} 站 {ttl} 秒；逾期未领取自动释放",
                "hold": self._hold_public(hold, now),
                "station": view,
            }

    def release_hold(
        self,
        *,
        hold_code: str | None = None,
        station_code: str | None = None,
        released_by: str | None = None,
    ) -> dict[str, Any]:
        with self._doc_tx() as doc:
            now = self.now()
            hold = None
            if hold_code:
                hold = next((h for h in doc["holds"] if h["hold_code"] == hold_code), None)
            elif station_code:
                hold = self._active_hold(doc, str(station_code))
            if hold is None:
                return {"ok": False, "code": "NOT_FOUND", "message": "没有找到生效中的保留单"}
            if hold["status"] != "active":
                return {"ok": False, "code": "NOT_ACTIVE", "message": f"保留单 {hold['hold_code']} 已是 {hold['status']} 状态"}
            hold["status"] = "released"
            hold["released_at"] = iso(now)
            hold["release_reason"] = "manual"
            hold["released_by"] = released_by or doc["duty"]["name"]
            self._event(
                doc,
                "hold_released",
                f"值守 {hold['released_by']} 手动释放 {hold['station_code']} 站保留 {hold['hold_code']}，"
                "点位回到可领池。",
                now=now,
                station_code=hold["station_code"],
                hold_code=hold["hold_code"],
            )
            station = self._find_station(doc, hold["station_code"])
            view = self._station_view(doc, station, now) if station else None
            return {
                "ok": True, "code": "HOLD_RELEASED",
                "message": f"{hold['station_code']} 站保留已释放，其他巡护员现在可以检索并领取",
                "hold": self._hold_public(hold, now),
                "station": view,
            }

    # ── 原子领取：签发下一站领办凭据 ──────────────────────────

    def claim(
        self,
        *,
        station_code: str,
        ranger_id: str | None = None,
        phone_id: str | None = None,
        ranger_name: str | None = None,
        location: dict[str, Any] | None = None,
        client_ref: str | None = None,
    ) -> dict[str, Any]:
        # 整个校验+签发在 store.edit 的 BEGIN IMMEDIATE 写事务内，
        # 并发的两部手机在此串行化，保证同一站只有一个凭据赢家。
        with self._doc_tx() as doc:
            now = self.now()
            ranger = self._resolve_ranger(doc, ranger_id, phone_id, ranger_name)
            if ranger is None:
                return {"ok": False, "code": "UNKNOWN_RANGER", "message": "无法识别领取人身份"}
            station = self._find_station(doc, station_code)
            if station is None:
                return {"ok": False, "code": "NOT_FOUND", "message": f"界桩 {station_code} 不在当班巡护路线上"}

            def record_attempt(code: str, message: str, loc: dict[str, Any] | None) -> None:
                doc["seq"]["attempt"] += 1
                doc["attempts"].append(
                    {
                        "id": doc["seq"]["attempt"],
                        "at": iso(now),
                        "station_code": station["code"],
                        "ranger_id": ranger["ranger_id"],
                        "ranger_name": ranger["name"],
                        "phone_id": ranger.get("phone_id") or phone_id,
                        "code": code,
                        "message": message,
                        "location": loc,
                    }
                )
                self._event(
                    doc, "claim_denied",
                    f"{ranger['name']}（手机 {ranger.get('phone_id') or phone_id}）领取 "
                    f"{station['code']} 站被拒：{message}",
                    now=now, station_code=station["code"],
                    ranger_id=ranger["ranger_id"], code=code,
                )

            # 幂等：同一 client_ref 或同一人重复点领取，回原凭据。
            if client_ref:
                prior = next((c for c in doc["claims"] if c.get("client_ref") == client_ref), None)
                if prior is not None:
                    return {
                        "ok": True, "code": "CLAIMED", "reused": True,
                        "message": "该领取请求已处理，返回原凭据",
                        "credential": self._claim_public(prior),
                    }
            mine = next(
                (c for c in doc["claims"]
                 if c["station_code"] == station["code"] and c["ranger_id"] == ranger["ranger_id"]),
                None,
            )
            if mine is not None:
                return {
                    "ok": True, "code": "CLAIMED", "reused": True,
                    "message": f"你已领取 {station['code']} 站，凭据 {mine['credential_code']}",
                    "credential": self._claim_public(mine),
                }

            loc = self._norm_location(location, now)
            distance = haversine_m(loc["lat"], loc["lng"], station["lat"], station["lng"])
            lo, hi = distance_bounds(distance, loc["accuracy_m"])
            claim_location = {
                **loc,
                "distance_m": round(distance, 1),
                "distance_range_m": round_range((lo, hi)),
                "distance_method": "haversine_wgs84_point_plus_error_disk_bounds",
            }

            assignment = station.get("assignment")
            if assignment and assignment.get("state") == "reassigned":
                msg = f"{station['code']} 已改派{assignment.get('team_name')}，不能再领"
                record_attempt("REASSIGNED", msg, claim_location)
                alternatives = self._claimable_codes(doc, now, loc, exclude=station["code"])
                return {
                    "ok": False, "code": "REASSIGNED", "message": msg,
                    "view_only": True,
                    "suggested": alternatives[:3],
                    "alternatives": alternatives,
                }

            existing = self._claim_of(doc, station["code"])
            if existing is not None:
                msg = (
                    f"{station['code']} 已被 {existing['ranger_name']}（手机 {existing.get('phone_id')}）"
                    f"领取，凭据 {existing['credential_code']}；你不能重复领取"
                )
                record_attempt("ALREADY_CLAIMED", msg, claim_location)
                alternatives = self._claimable_codes(doc, now, loc, exclude=station["code"])
                return {
                    "ok": False, "code": "ALREADY_CLAIMED", "message": msg,
                    "winner": {
                        "ranger_id": existing["ranger_id"],
                        "ranger_name": existing["ranger_name"],
                        "phone_id": existing.get("phone_id"),
                        "team_name": existing.get("team_name"),
                        "credential_code": existing["credential_code"],
                        "claimed_at": existing["claimed_at"],
                    },
                    "suggested": alternatives[:1],
                    "alternatives": alternatives,
                    "guide": (
                        f"08 站的下一站凭据已归 {existing['ranger_name']}；"
                        + (f"可改领仍可走的 {alternatives[0]} 站。" if alternatives else "当前没有其他可领站点。")
                    ),
                }

            closure = self._closure_view(station, now)
            if closure and closure["closed"]:
                msg = f"{station['code']} 站已过临时关闭时间，停止领办（{closure['reason']}）"
                record_attempt("CLOSED", msg, claim_location)
                alternatives = self._claimable_codes(doc, now, loc, exclude=station["code"])
                return {
                    "ok": False, "code": "CLOSED", "message": msg,
                    "alternatives": alternatives,
                }

            hold = self._active_hold(doc, station["code"])
            if hold is not None and hold["ranger_id"] != ranger["ranger_id"]:
                remaining = self._hold_public(hold, now)["remaining_seconds"]
                msg = (
                    f"{station['code']} 正短时保留给 {hold['ranger_name']}"
                    f"（{remaining} 秒后到期）；保留期内你不能领取，"
                    "可等待释放或改领其他可走站"
                )
                record_attempt("HOLD_ACTIVE", msg, claim_location)
                alternatives = self._claimable_codes(doc, now, loc, exclude=station["code"])
                return {
                    "ok": False, "code": "HOLD_ACTIVE", "message": msg,
                    "hold": self._hold_public(hold, now),
                    "suggested": alternatives[:1],
                    "alternatives": alternatives,
                    "guide": (
                        f"08 保留给 {hold['ranger_name']} 且尚未领取；"
                        + (f"建议改领无临时关闭的 {alternatives[0]} 站。" if alternatives else "暂无其他可领站。")
                    ),
                }

            # 唯一成功路径：签发凭据。
            doc["seq"]["claim"] += 1
            seq = doc["seq"]["claim"]
            credential_code = f"NX-{now.strftime('%Y%m%d')}-{station['code']}-{seq:03d}"
            claim = {
                "id": seq,
                "credential_code": credential_code,
                "token": uuid.uuid4().hex,
                "client_ref": client_ref,
                "station_code": station["code"],
                "station_name": station["name"],
                "marker_code": station["marker_code"],
                "ranger_id": ranger["ranger_id"],
                "ranger_name": ranger["name"],
                "phone_id": ranger.get("phone_id") or phone_id or f"phone-{ranger['ranger_id']}",
                "team_id": ranger["team_id"],
                "team_name": doc["team"]["team_name"] if ranger["team_id"] == doc["team"]["team_id"]
                else next((t["team_name"] for t in doc.get("other_teams", []) if t["team_id"] == ranger["team_id"]), ranger["team_id"]),
                "shift_task_id": doc["team"]["shift_task_id"],
                "route_ref": doc["team"].get("route_ref"),
                "claimed_at": iso(now),
                "status": "已领办",
                "claim_location": claim_location,
                "hold_id": hold["id"] if hold else None,
                "hold_code": hold["hold_code"] if hold else None,
            }
            doc["claims"].append(claim)
            if hold is not None:
                hold["status"] = "claimed"
                hold["claimed_by_claim"] = credential_code
                hold["closed_at"] = iso(now)
            self._event(
                doc,
                "claim_issued",
                f"{ranger['name']}（手机 {claim['phone_id']}）原子领取 {station['code']} 站成功，"
                f"签发下一站领办凭据 {credential_code}；班组 {claim['team_name']}，"
                f"领取位置误差半径 {claim_location['accuracy_m']:g} 米、距桩点估计 "
                f"{claim_location['distance_m']:g} 米（区间 {range_text(claim_location['distance_range_m'])}）。",
                now=now,
                station_code=station["code"],
                credential_code=credential_code,
                ranger_id=ranger["ranger_id"],
                phone_id=claim["phone_id"],
            )
            view = self._station_view(doc, station, now, ranger["ranger_id"], loc)
            return {
                "ok": True,
                "code": "CLAIMED",
                "message": f"领取成功：{station['code']} 站的下一站凭据 {credential_code} 已签发到手机 {claim['phone_id']}",
                "credential": self._claim_public(claim),
                "station": view,
            }

    def _claimable_codes(
        self,
        doc: dict[str, Any],
        now: datetime,
        fix: dict[str, Any],
        exclude: str | None = None,
    ) -> list[str]:
        """返回当前对任意人都可领的站点代码（无改派/领取/关闭/有效保留），按距离排序。"""
        codes: list[tuple[float, str]] = []
        for station in doc["stations"]:
            if station["code"] == exclude:
                continue
            if station.get("assignment", {}).get("state") == "reassigned":
                continue
            if self._claim_of(doc, station["code"]) is not None:
                continue
            closure = self._closure_view(station, now)
            if closure and closure["closed"]:
                continue
            if self._active_hold(doc, station["code"]) is not None:
                continue
            d = haversine_m(fix["lat"], fix["lng"], station["lat"], station["lng"])
            codes.append((d, station["code"]))
        codes.sort(key=lambda x: x[0])
        return [code for _, code in codes]

    # ── 凭凭据签到（开始巡护路线） ───────────────────────────

    def checkin(
        self,
        *,
        credential_code: str | None = None,
        token: str | None = None,
        location: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._doc_tx() as doc:
            now = self.now()
            claim = next(
                (
                    c for c in doc["claims"]
                    if (credential_code and c["credential_code"] == credential_code)
                    or (token and c.get("token") == token)
                ),
                None,
            )
            if claim is None:
                return {"ok": False, "code": "CREDENTIAL_NOT_FOUND", "message": "下一站领办凭据不存在或已失效"}
            loc = self._norm_location(location, now)
            if claim.get("status") == "已签到":
                existing = next((c for c in doc["checkins"] if c["credential_code"] == claim["credential_code"]), None)
                return {
                    "ok": True, "code": "CHECKED_IN", "reused": True,
                    "message": f"凭据 {claim['credential_code']} 已签到，无需重复",
                    "credential": self._claim_public(claim),
                    "checkin": existing,
                }
            doc["seq"]["checkin"] += 1
            checkin = {
                "id": doc["seq"]["checkin"],
                "checkin_code": f"CHECKIN-{doc['seq']['checkin']:04d}",
                "credential_code": claim["credential_code"],
                "token": claim.get("token"),
                "claim_id": claim["id"],
                "station_code": claim["station_code"],
                "station_name": claim["station_name"],
                "route_ref": claim.get("route_ref"),
                "ranger_id": claim["ranger_id"],
                "ranger_name": claim["ranger_name"],
                "phone_id": claim.get("phone_id"),
                "team_name": claim["team_name"],
                "checked_in_at": iso(now),
                "location": loc,
            }
            doc["checkins"].append(checkin)
            claim["status"] = "已签到"
            claim["checkin_at"] = iso(now)
            self._event(
                doc,
                "checked_in",
                f"{claim['ranger_name']} 使用凭据 {claim['credential_code']} 对 {claim['station_code']} 站"
                f"开始巡护路线签到（{checkin['checkin_code']}）；该点计入本人已走。",
                now=now,
                station_code=claim["station_code"],
                credential_code=claim["credential_code"],
                checkin_code=checkin["checkin_code"],
            )
            return {
                "ok": True, "code": "CHECKED_IN",
                "message": f"已凭凭据 {claim['credential_code']} 完成 {claim['station_code']} 站签到，巡护路线开始",
                "credential": self._claim_public(claim),
                "checkin": checkin,
            }

    # ── 已办记录（换筛选条件也能查回） ───────────────────────

    def records(
        self,
        *,
        ranger_id: str | None = None,
        team_id: str | None = None,
        keyword: str | None = None,
        status: str | None = None,
        station_code: str | None = None,
    ) -> dict[str, Any]:
        rows = store.rows(self.DOC_KEY)
        doc = rows[0] if rows else {}
        claims = list(doc.get("claims", []))
        if ranger_id:
            claims = [c for c in claims if c.get("ranger_id") == ranger_id or c.get("phone_id") == ranger_id]
        if team_id:
            claims = [c for c in claims if c.get("team_id") == team_id]
        if station_code:
            claims = [c for c in claims if c.get("station_code") == str(station_code)]
        if status:
            claims = [c for c in claims if c.get("status") == status]
        if keyword and keyword.strip():
            kw = keyword.strip().casefold()
            claims = [
                c for c in claims
                if kw in " ".join(
                    str(c.get(k, ""))
                    for k in ("station_code", "station_name", "marker_code", "credential_code",
                              "ranger_name", "team_name", "phone_id")
                ).casefold()
            ]
        claims.sort(key=lambda c: c.get("claimed_at", ""), reverse=True)
        return {
            "ok": True,
            "total": len(claims),
            "items": [self._claim_public(c) for c in claims],
            "note": "已办记录持久保存班组与领取位置；附近页的距离/关键字筛选不影响这里的查回。",
        }

    # ── 本次待做：排除旁班接手与本人已走 ─────────────────────

    def todo(self, *, ranger_id: str | None = None, phone_id: str | None = None) -> dict[str, Any]:
        with self._doc_tx() as doc:
            now = self.now()
            viewer = self._resolve_ranger(doc, ranger_id, phone_id)
            viewer_id = viewer["ranger_id"] if viewer else None
            groups: dict[str, list[Any]] = {
                "todo": [],
                "my_pending_checkin": [],
                "mine_done": [],
                "team_claimed_by_others": [],
                "taken_over_by_other_shift": [],
                "closed": [],
            }
            for station in doc["stations"]:
                assignment = station.get("assignment")
                if assignment and assignment.get("state") == "reassigned":
                    groups["taken_over_by_other_shift"].append(
                        {
                            "station_code": station["code"],
                            "name": station["name"],
                            "team_name": assignment.get("team_name"),
                            "reason": assignment.get("reason"),
                            "view": self._station_view(doc, station, now, viewer_id),
                        }
                    )
                    continue
                claim = self._claim_of(doc, station["code"])
                closure = self._closure_view(station, now)
                if claim is not None:
                    item = {
                        "station_code": station["code"],
                        "name": station["name"],
                        "credential_code": claim["credential_code"],
                        "ranger_name": claim["ranger_name"],
                        "ranger_id": claim["ranger_id"],
                        "status": claim.get("status"),
                        "claimed_at": claim.get("claimed_at"),
                    }
                    if viewer_id and claim["ranger_id"] == viewer_id:
                        if claim.get("status") == "已签到":
                            groups["mine_done"].append(item)
                        else:
                            groups["my_pending_checkin"].append(item)
                    else:
                        groups["team_claimed_by_others"].append(item)
                    continue
                if closure and closure["closed"]:
                    groups["closed"].append(
                        {"station_code": station["code"], "name": station["name"], "text": closure["text"]}
                    )
                    continue
                hold = self._active_hold(doc, station["code"])
                view = self._station_view(doc, station, now, viewer_id)
                if hold is not None and (viewer_id is None or hold["ranger_id"] != viewer_id):
                    # 别人保留中的点对我不是可直接待做，但仍列出并说明去向。
                    groups["todo"].append({**view, "todo_reason": f"保留给 {hold['ranger_name']}，到期释放后可领"})
                else:
                    groups["todo"].append({**view, "todo_reason": "可领取" if not hold else "保留给我，待领取"})

            counts = {key: len(value) for key, value in groups.items()}
            return {
                "ok": True,
                "server_time": iso(now),
                "viewer": viewer,
                "team": doc["team"],
                "counts": counts,
                "groups": groups,
                "rule": (
                    "本次待做只含当班路线上仍可领、或保留给我/我已领待签到的点；"
                    "旁班接手的点（甲点）与本人已凭凭据签到走过的点不计入本次待做。"
                ),
            }


def doc_default_lat() -> float:
    return FIX_LAT


def doc_default_lng() -> float:
    return FIX_LNG
