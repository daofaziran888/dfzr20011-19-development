"""下一站领办凭据 HTTP 接口。

主接口前缀 ``/api/next-station``；同时在 ``/api/dispatch/next-station/*``
与 ``/api/dispatch/nearby`` 下暴露同一组能力，对应“任务派发手机页”的入口位置。
业务判断全部在 ``app.services.next_station`` / ``next_station_scenario``。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from app.services.next_station import NextStationService
from app.services.next_station_scenario import run_two_phone_scenario

router = APIRouter()
primary = APIRouter(prefix="/api/next-station", tags=["下一站领办凭据"])
dispatch_alias = APIRouter(prefix="/api/dispatch", tags=["任务派发-下一站领办"])
snake_alias = APIRouter(prefix="/api/next_station", tags=["下一站领办凭据(模块键别名)"])


def _svc() -> NextStationService:
    return NextStationService()


# ── 上下文与附近检索 ─────────────────────────────────────────

@primary.get("/context")
def get_context() -> dict[str, Any]:
    doc = _svc().scenario_state()
    return {
        "ok": True,
        "team": doc.get("team"),
        "rangers": doc.get("rangers", []),
        "duty": doc.get("duty"),
        "scenario_t0": doc.get("scenario_t0"),
        "initialized": bool(doc),
    }


@primary.get("/nearby")
def api_nearby(
    ranger_id: str | None = Query(default=None),
    phone_id: str | None = Query(default=None),
    ranger_name: str | None = Query(default=None),
    lat: float | None = Query(default=None),
    lng: float | None = Query(default=None),
    accuracy_m: float | None = Query(default=None, ge=0, le=10000),
    radius_m: float | None = Query(default=None, ge=0),
    keyword: str | None = Query(default=None),
) -> dict[str, Any]:
    return _svc().nearby(
        ranger_id=ranger_id, phone_id=phone_id, ranger_name=ranger_name,
        lat=lat, lng=lng, accuracy_m=accuracy_m,
        radius_m=radius_m, keyword=keyword,
    )


# ── 标记 / 保留 / 领取 / 签到 ────────────────────────────────

@primary.post("/marks")
def api_mark(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return _svc().mark_next(
        station_code=payload.get("station_code") or payload.get("station"),
        ranger_id=payload.get("ranger_id"),
        phone_id=payload.get("phone_id"),
        ranger_name=payload.get("ranger_name"),
        location=payload.get("location"),
        note=payload.get("note"),
        client_ref=payload.get("client_ref"),
    )


@primary.post("/holds")
def api_grant_hold(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return _svc().grant_hold(
        station_code=payload.get("station_code") or payload.get("station"),
        ranger_id=payload.get("ranger_id"),
        phone_id=payload.get("phone_id"),
        ranger_name=payload.get("ranger_name"),
        granted_by=payload.get("granted_by"),
        ttl_seconds=int(payload.get("ttl_seconds", 300) or 300),
        reason=payload.get("reason"),
    )


@primary.post("/holds/release")
def api_release_hold(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return _svc().release_hold(
        hold_code=payload.get("hold_code"),
        station_code=payload.get("station_code"),
        released_by=payload.get("released_by"),
    )


@primary.post("/claims")
def api_claim(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return _svc().claim(
        station_code=payload.get("station_code") or payload.get("station"),
        ranger_id=payload.get("ranger_id"),
        phone_id=payload.get("phone_id"),
        ranger_name=payload.get("ranger_name"),
        location=payload.get("location"),
        client_ref=payload.get("client_ref"),
    )


@primary.post("/checkins")
def api_checkin(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return _svc().checkin(
        credential_code=payload.get("credential_code") or payload.get("credential"),
        token=payload.get("token"),
        location=payload.get("location"),
    )


# ── 已办记录与本次待做 ──────────────────────────────────────

@primary.get("/records")
def api_records(
    ranger_id: str | None = Query(default=None),
    team_id: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    station_code: str | None = Query(default=None),
) -> dict[str, Any]:
    return _svc().records(
        ranger_id=ranger_id, team_id=team_id, keyword=keyword,
        status=status, station_code=station_code,
    )


@primary.get("/todo")
def api_todo(
    ranger_id: str | None = Query(default=None),
    phone_id: str | None = Query(default=None),
) -> dict[str, Any]:
    return _svc().todo(ranger_id=ranger_id, phone_id=phone_id)


# ── 场景演练与重置 ──────────────────────────────────────────

@primary.post("/scenario/reset")
def api_scenario_reset() -> dict[str, Any]:
    doc = _svc().reset_scenario()
    return {"ok": True, "code": "RESET", "message": "场景已重置为 2026-12-01 09:00 剧本", "scenario_t0": doc["scenario_t0"]}


@primary.post("/scenario/run")
def api_scenario_run() -> dict[str, Any]:
    return run_two_phone_scenario()


@primary.get("/scenario/state")
def api_scenario_state() -> dict[str, Any]:
    return {"ok": True, "doc": _svc().scenario_state()}


# ── 任务派发页别名路由（复用同一批处理函数） ────────────────

dispatch_routes: list[tuple[str, Any, list[str]]] = [
    ("/nearby", api_nearby, ["GET"]),
    ("/next-station/marks", api_mark, ["POST"]),
    ("/next-station/holds", api_grant_hold, ["POST"]),
    ("/next-station/holds/release", api_release_hold, ["POST"]),
    ("/next-station/claims", api_claim, ["POST"]),
    ("/next-station/checkins", api_checkin, ["POST"]),
    ("/next-station/records", api_records, ["GET"]),
    ("/next-station/todo", api_todo, ["GET"]),
    ("/next-station/scenario/run", api_scenario_run, ["POST"]),
    ("/next-station/scenario/reset", api_scenario_reset, ["POST"]),
]
for path, handler, methods in dispatch_routes:
    dispatch_alias.add_api_route(path, handler, methods=methods)

# 下划线模块键别名：与本仓库 patrol_route / offline_sync 等模块命名约定一致。
snake_routes: list[tuple[str, Any, list[str]]] = [
    ("/context", get_context, ["GET"]),
    ("/nearby", api_nearby, ["GET"]),
    ("/marks", api_mark, ["POST"]),
    ("/holds", api_grant_hold, ["POST"]),
    ("/holds/release", api_release_hold, ["POST"]),
    ("/claims", api_claim, ["POST"]),
    ("/checkins", api_checkin, ["POST"]),
    ("/records", api_records, ["GET"]),
    ("/todo", api_todo, ["GET"]),
    ("/scenario/reset", api_scenario_reset, ["POST"]),
    ("/scenario/run", api_scenario_run, ["POST"]),
    ("/scenario/state", api_scenario_state, ["GET"]),
]
for path, handler, methods in snake_routes:
    snake_alias.add_api_route(path, handler, methods=methods)

router.include_router(primary)
router.include_router(dispatch_alias)
router.include_router(snake_alias)
