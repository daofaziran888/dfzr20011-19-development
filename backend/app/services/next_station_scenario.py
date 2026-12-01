"""“两部手机先后标记 08”端到端剧本与断言。

剧本严格按任务描述编排（服务端虚拟时钟，可重复、可在 HTTP 接口里直接运行）：

1. 小李（手机 phone-li，第一标记人）在 09:01 把 08 站标为下一站，定位回执
   迟到 35 秒、误差半径 150 米；
2. 小陈（手机 phone-chen，第二标记人）在 09:01:40 同样标记 08，回执同样迟到；
3. 附近检索区分可领取/仅查看：08 尚有 15 分钟临时关闭倒计时、09 可走、
   甲点已改派旁班只能查看；150 米精度下 20 米(07) 与 100 米(10) 先后不可判定；
4. 值守为小李短时保留 08（240 秒）；小陈刷新看到 08 保留给小李、自己不可领；
   小李本人看到“保留给我”；
5. 保留超时（09:06:10 到期）后刷新触发过时释放：08 回到可领池，且全程没有
   任何领取/派给记录——保留不等于派给；
6. 后标记的小陈在 09:07 先到达并原子领取 08 → 手机 phone-chen 拿到 08 凭据；
   小陈随即凭凭据签到；
7. 第一人小李 09:08 继续领取 08 → 被拒 ALREADY_CLAIMED，被告知赢家是小陈并
   引导改领 09；小李改领 09 成功并签到；
8. 已办记录保留班组与领取位置，改筛选/改附近半径后仍可查回；
9. 本次待做排除小李已走的 09、小陈已走的 08（各自视角）与旁班接手的甲点；
10. 时钟走过 09:15 临时关闭时刻：08 的关闭事件落账，已签发凭据与签到仍有效。

运行：``python -m app.services.next_station_scenario`` 或调用
``run_two_phone_scenario()``；HTTP 入口为 ``POST /api/next-station/scenario/run``。
"""
from __future__ import annotations

import traceback
from datetime import datetime, timedelta
from typing import Any

from app.services.geo import offset_coord
from app.services.next_station import (
    FIX_LAT,
    FIX_LNG,
    NextStationService,
    iso,
)

SCENARIO_DATE = (2026, 12, 1)


def _at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(*SCENARIO_DATE, hour, minute, second)


class VirtualClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def set(self, value: datetime) -> None:
        self.now = value

    def advance(self, **kwargs: Any) -> None:
        self.now += timedelta(**kwargs)


def _near_payload(lat: float, lng: float, north: float, east: float,
                  accuracy: float = 150.0, reported: datetime | None = None,
                  received: datetime | None = None) -> dict[str, Any]:
    nlat, nlng = offset_coord(lat, lng, north, east)
    payload: dict[str, Any] = {
        "lat": round(nlat, 7),
        "lng": round(nlng, 7),
        "accuracy_m": accuracy,
    }
    if reported is not None:
        payload["reported_at"] = iso(reported)
    if received is not None:
        payload["received_at"] = iso(received)
    return payload


def _fix_payload(north: float, east: float, **kwargs: Any) -> dict[str, Any]:
    return _near_payload(FIX_LAT, FIX_LNG, north, east, **kwargs)


def run_two_phone_scenario() -> dict[str, Any]:
    """执行完整剧本，返回步骤流水、断言清单与问题的明确答案。"""
    clock = VirtualClock(_at(9, 0, 0))
    svc = NextStationService(clock=lambda: clock.now)
    steps: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str = "") -> bool:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
        return bool(passed)

    def record_step(seq: int, at: datetime, name: str, actor: str, phone: str,
                    action: str, result: dict[str, Any], expect_ok: bool = True) -> dict[str, Any]:
        summary = {
            "ok": bool(result.get("ok")),
            "code": result.get("code"),
            "message": result.get("message", ""),
        }
        step = {
            "seq": seq,
            "at": iso(at),
            "actor": actor,
            "phone_id": phone,
            "name": name,
            "action": action,
            "expect_ok": expect_ok,
            "result": summary,
        }
        steps.append(step)
        return step

    try:
        # ── 0. 重置剧本 ──────────────────────────────────────
        t0 = _at(9, 0, 0)
        clock.set(t0)
        doc = svc.reset_scenario(t0)
        coords = {s["code"]: (s["lat"], s["lng"]) for s in doc["stations"]}
        record_step(1, t0, "重置场景：原班小李/小陈与06–10站、甲点就位",
                    "值守", "duty-console", "reset_scenario",
                    {"ok": True, "code": "RESET", "message": f"08站关闭时刻 {doc['stations'][3]['closure']['closes_at']}"})

        # ── 1. 小李（第一标记人）标记 08，回执迟到 35s/150m ──
        clock.set(_at(9, 1, 0))
        li_mark_loc = _fix_payload(
            8, -6,
            reported=_at(9, 0, 20), received=_at(9, 0, 55),
        )
        li_mark = svc.mark_next(
            station_code="08", ranger_id="ranger-li", phone_id="phone-li",
            location=li_mark_loc, note="赶在关闭前到08",
        )
        record_step(2, clock.now, "小李手机(phone-li)先把08标为下一站",
                    "小李", "phone-li", "mark_next(08)", li_mark)
        check("小李标记成功且序号为第1条",
              li_mark.get("ok") and li_mark["mark"]["seq"] == 1,
              str(li_mark.get("mark", {}).get("seq")))
        check("小李定位回执被记录为迟到35秒、误差150米",
              li_mark["mark"]["location"]["receipt_late"] is True
              and li_mark["mark"]["location"]["delay_seconds"] == 35
              and li_mark["mark"]["location"]["accuracy_m"] == 150.0,
              str(li_mark["mark"]["location"]))

        # ── 2. 小陈（第二标记人）标记 08 ─────────────────────
        clock.set(_at(9, 1, 40))
        chen_mark_loc = _fix_payload(
            -5, 9,
            reported=_at(9, 0, 50), received=_at(9, 1, 25),
        )
        chen_mark = svc.mark_next(
            station_code="08", ranger_id="ranger-chen", phone_id="phone-chen",
            location=chen_mark_loc, note="我也去08",
        )
        record_step(3, clock.now, "小陈手机(phone-chen)后把08标为下一站",
                    "小陈", "phone-chen", "mark_next(08)", chen_mark)
        check("小陈标记成功且序号为第2条（标记先后：小李→小陈）",
              chen_mark.get("ok") and chen_mark["mark"]["seq"] == 2,
              str(chen_mark.get("mark", {}).get("seq")))
        check("小陈定位回执同样迟到且误差150米",
              chen_mark["mark"]["location"]["receipt_late"] is True
              and chen_mark["mark"]["location"]["accuracy_m"] == 150.0,
              str(chen_mark["mark"]["location"]))

        # ── 3. 附近检索：分类 + 距离不确定性 ───────────────────
        clock.set(_at(9, 2, 0))
        nearby0 = svc.nearby(
            ranger_id="ranger-chen", phone_id="phone-chen",
            lat=FIX_LAT, lng=FIX_LNG, accuracy_m=150.0,
        )
        record_step(4, clock.now, "小陈检索附近可走界桩（150m精度）",
                    "小陈", "phone-chen", "nearby",
                    {"ok": nearby0["ok"], "code": "NEARBY",
                     "message": f"共{nearby0['summary']['total']}个点，可领{nearby0['summary']['claimable']}，仅查看{nearby0['summary']['view_only']}"})
        items0 = {i["station_code"]: i for i in nearby0["items"]}
        check("08站在结果中且初始可领取、带15分钟关闭倒计时",
              "08" in items0 and items0["08"]["state"] == "claimable"
              and items0["08"]["closure"] is not None
              and 700 <= items0["08"]["closure"]["seconds_left"] <= 800,
              str(items0.get("08", {}).get("closure")))
        check("09站可领取且无临时关闭",
              "09" in items0 and items0["09"]["state"] == "claimable"
              and items0["09"]["closure"] is None,
              str(items0.get("09", {}).get("state")))
        check("甲点（旧任务甲点）已改派旁班，只能查看、不可领取",
              "甲" in items0 and items0["甲"]["state"] == "reassigned"
              and items0["甲"]["claimable"] is False
              and "旁班" in items0["甲"]["state_text"],
              items0.get("甲", {}).get("state_text", ""))
        hl = nearby0["ordering"]["highlight_pair"]
        check("150m精度下保留20m(07)与100m(10)不可确定先后的范围说明",
              hl is not None and {hl["a_code"], hl["b_code"]} == {"07", "10"}
              and hl["a_range_m"][0] == 0 and abs(hl["a_range_m"][1] - 170) < 1
              and hl["b_range_m"][0] == 0 and abs(hl["b_range_m"][1] - 250) < 1
              and "不能假装" in nearby0["ordering"]["statement"]
              and "formula" in nearby0["ordering"]["verification"],
              str(hl))
        check("点估计排序仍保留（07约20m在10约100m之前）但不被当作确定先后",
              nearby0["ordering"]["point_estimate_order"][:2] == ["07", "10"],
              str(nearby0["ordering"]["point_estimate_order"]))

        # ── 4. 值守为小李短时保留 08（240s） ─────────────────
        clock.set(_at(9, 2, 10))
        hold = svc.grant_hold(
            station_code="08", ranger_id="ranger-li",
            granted_by="周值班", ttl_seconds=240, reason="小李急着去08现场",
        )
        record_step(5, clock.now, "值守同意为急着去现场的小李短时保留08（240秒）",
                    "周值班", "duty-console", "grant_hold(08→小李)", hold)
        hold_code = hold.get("hold", {}).get("hold_code")
        check("保留单生效且到期时间为09:06:10",
              hold.get("ok") and hold.get("code") == "HOLD_GRANTED"
              and hold.get("hold", {}).get("expires_at") == iso(_at(9, 6, 10)),
              str(hold.get("hold")))

        # ── 5. 另一部手机小陈看到保留状态与去向 ───────────────
        clock.set(_at(9, 2, 40))
        nearby_chen_held = svc.nearby(ranger_id="ranger-chen", phone_id="phone-chen",
                                      lat=FIX_LAT, lng=FIX_LNG, accuracy_m=150.0)
        chen_08 = next(i for i in nearby_chen_held["items"] if i["station_code"] == "08")
        record_step(6, clock.now, "小陈手机刷新：08保留给小李，自己不可领",
                    "小陈", "phone-chen", "nearby(held)",
                    {"ok": True, "code": chen_08["state"], "message": chen_08["state_text"]})
        check("小陈视角08为held且claimable=False，保留人是小李",
              chen_08["state"] == "held" and chen_08["claimable"] is False
              and chen_08["hold"]["ranger_id"] == "ranger-li"
              and chen_08["hold"]["remaining_seconds"] == 210,
              str(chen_08.get("hold")))
        check("小陈手机能看到08仍有保留期限，并能看到09等可走备选",
              "210" in chen_08["state_text"]
              and any(i["station_code"] == "09" and i["claimable"]
                      for i in nearby_chen_held["items"]),
              chen_08["state_text"])

        nearby_li_held = svc.nearby(ranger_id="ranger-li", phone_id="phone-li",
                                     lat=FIX_LAT, lng=FIX_LNG, accuracy_m=150.0)
        li_08_held = next(i for i in nearby_li_held["items"] if i["station_code"] == "08")
        check("小李本人视角08保留给他且可领取（保留期内）",
              li_08_held["state"] == "held" and li_08_held["claimable"] is True
              and li_08_held["held_for_me"] is True,
              str({k: li_08_held.get(k) for k in ("state", "claimable", "held_for_me")}))

        # ── 6. 保留超时 → 过时释放 ────────────────────────────
        clock.set(_at(9, 6, 40))
        nearby_after_expiry = svc.nearby(ranger_id="ranger-chen", phone_id="phone-chen",
                                         lat=FIX_LAT, lng=FIX_LNG, accuracy_m=150.0)
        chen_08_released = next(i for i in nearby_after_expiry["items"] if i["station_code"] == "08")
        state_doc = svc.scenario_state()
        hold_record = next(h for h in state_doc["holds"] if h["hold_code"] == hold_code)
        release_event = next((e for e in state_doc["events"] if e["kind"] == "hold_released"), None)
        record_step(7, clock.now, "保留超过240秒未领取，刷新触发08过时释放",
                    "系统/值守", "server", "sweep+nearby",
                    {"ok": True, "code": "RELEASED",
                     "message": f"保留单{hold_code}状态={hold_record['status']}；08状态={chen_08_released['state']}"})
        check("超时保留被释放（status=released, reason=ttl_expired）",
              hold_record["status"] == "released"
              and hold_record.get("release_reason") == "ttl_expired"
              and release_event is not None
              and release_event["station_code"] == "08",
              str(hold_record))
        check("释放后08回到可领池，且此前没有任何领取（保留≠派给）",
              chen_08_released["state"] == "claimable" and chen_08_released["claimable"] is True
              and svc.records(station_code="08")["total"] == 0,
              f"state={chen_08_released['state']}, claims08={svc.records(station_code='08')['total']}")

        # ── 7. 后标记的小陈先到达并原子领取 08 ───────────────
        clock.set(_at(9, 7, 0))
        chen_claim_loc = _near_payload(
            coords["08"][0], coords["08"][1], north=18.0, east=-12.0,
            reported=_at(9, 6, 58), received=_at(9, 7, 0),
        )
        chen_claim = svc.claim(
            station_code="08", ranger_id="ranger-chen", phone_id="phone-chen",
            location=chen_claim_loc, client_ref="drill-chen-08",
        )
        record_step(8, clock.now, "后标记的小陈先到达，尝试并成功领取08",
                    "小陈", "phone-chen", "claim(08)", chen_claim)
        winner = chen_claim.get("credential")
        check("08凭据由后标记的小陈(phone-chen)获得（服务端原子提交顺序决定）",
              chen_claim.get("ok") and chen_claim.get("code") == "CLAIMED"
              and winner is not None and winner["ranger_id"] == "ranger-chen"
              and winner["phone_id"] == "phone-chen"
              and winner["station_code"] == "08",
              str(chen_claim.get("code")) + " " + str(winner and winner.get("credential_code")))
        check("小陈凭据保留班组与领取位置（含150m区间）",
              winner is not None and winner["team_name"] == doc["team"]["team_name"]
              and winner["claim_location"]["accuracy_m"] == 150.0
              and len(winner["claim_location"]["distance_range_m"]) == 2
              and winner["claim_location"]["lat"] is not None,
              str(winner and winner.get("claim_location")))
        chen_08_credential = winner["credential_code"] if winner else None

        # 两人到达位置都在150m误差内、到08区间重叠——不能用GPS先后定归属。
        li_claim_loc_near08 = _near_payload(
            coords["08"][0], coords["08"][1], north=10.0, east=40.0,
            reported=_at(9, 7, 55), received=_at(9, 8, 0),
        )
        check("小陈领取位置距08点估计约22m、区间上界约172m（与后续小李位置区间重叠）",
              abs(winner["claim_location"]["distance_m"] - 21.6) < 3
              and winner["claim_location"]["distance_range_m"][1] < 175,
              str(winner["claim_location"]["distance_range_m"]))

        # ── 8. 小陈凭凭据签到 ────────────────────────────────
        clock.set(_at(9, 7, 30))
        chen_checkin = svc.checkin(credential_code=chen_08_credential,
                                   location=_near_payload(coords["08"][0], coords["08"][1], 5, 0))
        record_step(9, clock.now, "小陈用08凭据开始巡护路线签到",
                    "小陈", "phone-chen", "checkin(credential-08)", chen_checkin)
        check("小陈08凭据签到成功，状态变为已签到",
              chen_checkin.get("ok") and chen_checkin.get("code") == "CHECKED_IN"
              and chen_checkin["credential"]["status"] == "已签到",
              str(chen_checkin.get("code")))

        # ── 9. 第一人小李继续领取 08 → 被拒并引导 09 ──────────
        clock.set(_at(9, 8, 0))
        li_claim_08 = svc.claim(
            station_code="08", ranger_id="ranger-li", phone_id="phone-li",
            location=li_claim_loc_near08, client_ref="drill-li-08",
        )
        record_step(10, clock.now, "第一人小李继续，在手机1上尝试领取08",
                    "小李", "phone-li", "claim(08) [应被拒]", li_claim_08, expect_ok=False)
        check("小李领取08被拒：ALREADY_CLAIMED，赢家是小陈",
              (not li_claim_08.get("ok")) and li_claim_08.get("code") == "ALREADY_CLAIMED"
              and li_claim_08["winner"]["ranger_name"] == "小陈"
              and li_claim_08["winner"]["credential_code"] == chen_08_credential,
              str({k: li_claim_08.get(k) for k in ("code", "message", "winner")}))
        check("小李手机得到明确引导：08归小陈，改领最近可走的09站",
              li_claim_08.get("suggested") == ["09"]
              and "09" in li_claim_08.get("guide", ""),
              f"suggested={li_claim_08.get('suggested')} guide={li_claim_08.get('guide')}")

        # ── 10. 小李改领 09 并签到 ───────────────────────────
        clock.set(_at(9, 8, 20))
        li_claim_09_loc = _near_payload(
            coords["09"][0], coords["09"][1], north=15.0, east=10.0, accuracy=150.0,
        )
        li_claim_09 = svc.claim(
            station_code="09", ranger_id="ranger-li", phone_id="phone-li",
            location=li_claim_09_loc, client_ref="drill-li-09",
        )
        record_step(11, clock.now, "小李改领无临时关闭的09站",
                    "小李", "phone-li", "claim(09)", li_claim_09)
        li09 = li_claim_09.get("credential")
        check("小李成功改领09并拿到凭据（手机 phone-li）",
              li_claim_09.get("ok") and li_claim_09.get("code") == "CLAIMED"
              and li09 is not None and li09["station_code"] == "09"
              and li09["ranger_id"] == "ranger-li" and li09["phone_id"] == "phone-li",
              str(li_claim_09.get("code")))
        li09_code = li09["credential_code"] if li09 else None

        clock.set(_at(9, 8, 50))
        li_checkin = svc.checkin(credential_code=li09_code,
                                 location=_near_payload(coords["09"][0], coords["09"][1], 6, -4))
        record_step(12, clock.now, "小李用09凭据签到",
                    "小李", "phone-li", "checkin(credential-09)", li_checkin)
        check("小李09凭据签到成功",
              li_checkin.get("ok") and li_checkin["credential"]["status"] == "已签到",
              str(li_checkin.get("code")))

        # ── 11. 已办记录持久化 + 改筛选可查回 ─────────────────
        all_records = svc.records()
        li_records = svc.records(ranger_id="ranger-li")
        chen_records = svc.records(ranger_id="ranger-chen")
        record_step(13, clock.now, "查询已办记录（不带附近条件）",
                    "系统", "server", "records",
                    {"ok": all_records["ok"], "code": "RECORDS",
                     "message": f"全部{all_records['total']}条；小李{li_records['total']}；小陈{chen_records['total']}"})
        check("已办共2条：小陈08、小李09，均保留班组与领取位置",
              all_records["total"] == 2
              and chen_records["total"] == 1 and chen_records["items"][0]["station_code"] == "08"
              and li_records["total"] == 1 and li_records["items"][0]["station_code"] == "09"
              and li_records["items"][0]["team_name"] == TEAM_A_NAME
              and li_records["items"][0]["claim_location"]["accuracy_m"] == 150.0,
              str([(c["station_code"], c["team_name"]) for c in all_records["items"]]))
        nearby_narrow = svc.nearby(lat=FIX_LAT, lng=FIX_LNG, accuracy_m=150.0, radius_m=50)
        records_after_filter = svc.records(ranger_id="ranger-li", keyword="09", status="已签到")
        check("附近半径改成50米后，已办记录仍能按人员/关键字/状态查回小李09",
              len(nearby_narrow["items"]) >= 1
              and records_after_filter["total"] == 1
              and records_after_filter["items"][0]["credential_code"] == li09_code,
              f"nearby50={[i['station_code'] for i in nearby_narrow['items']]}, "
              f"records={[c['credential_code'] for c in records_after_filter['items']]}")
        fresh_svc = NextStationService(clock=lambda: clock.now)
        check("重新打开服务实例后已办凭据仍在（SQLite 持久化）",
              fresh_svc.records()["total"] == 2
              and fresh_svc.records(station_code="08")["items"][0]["credential_code"] == chen_08_credential,
              str(fresh_svc.records()["total"]))

        # ── 12. 本次待做口径 ─────────────────────────────────
        clock.set(_at(9, 9, 0))
        todo_li = svc.todo(ranger_id="ranger-li")
        todo_chen = svc.todo(ranger_id="ranger-chen")
        li_todo_codes = [v["station_code"] for v in todo_li["groups"]["todo"]]
        chen_todo_codes = [v["station_code"] for v in todo_chen["groups"]["todo"]]
        record_step(14, clock.now, "计算两人本次待做（排除本人已走与旁班接手）",
                    "系统", "server", "todo",
                    {"ok": True, "code": "TODO",
                     "message": f"小李待做{li_todo_codes}；小陈待做{chen_todo_codes}"})
        check("小李视角：09在本人已走、08在班组他人已领、甲点在旁班接手，均不在待做",
              [i["station_code"] for i in todo_li["groups"]["mine_done"]] == ["09"]
              and [i["station_code"] for i in todo_li["groups"]["taken_over_by_other_shift"]] == ["甲"]
              and any(i["station_code"] == "08" for i in todo_li["groups"]["team_claimed_by_others"])
              and "09" not in li_todo_codes and "甲" not in li_todo_codes and "08" not in li_todo_codes,
              str(todo_li["counts"]))
        check("小陈视角：08在本人已走、09在班组他人已领、甲点旁班接手",
              [i["station_code"] for i in todo_chen["groups"]["mine_done"]] == ["08"]
              and any(i["station_code"] == "09" for i in todo_chen["groups"]["team_claimed_by_others"])
              and [i["station_code"] for i in todo_chen["groups"]["taken_over_by_other_shift"]] == ["甲"]
              and "08" not in chen_todo_codes and "甲" not in chen_todo_codes,
              str(todo_chen["counts"]))

        # ── 13. 走过 09:15 临时关闭时刻 ───────────────────────
        clock.set(_at(9, 16, 0))
        nearby_closed = svc.nearby()
        s08_final = next(i for i in nearby_closed["items"] if i["station_code"] == "08")
        closed_event = next((e for e in svc.scenario_state()["events"] if e["kind"] == "station_closed"
                             and e["station_code"] == "08"), None)
        record_step(15, clock.now, "时钟走过08站09:15临时关闭时刻",
                    "系统", "server", "sweep closure",
                    {"ok": True, "code": s08_final["state"],
                     "message": f"关闭事件={'已落账' if closed_event else '无'}；08最终状态={s08_final['state']}，凭据仍有效"})
        check("08临时关闭事件落账；已被小陈领取的08保持claimed，凭据与签到不受关闭影响",
              closed_event is not None and s08_final["state"] == "claimed"
              and svc.records(station_code="08")["items"][0]["status"] == "已签到",
              str({"event": bool(closed_event), "state": s08_final["state"]}))

        # ── 汇总答案 ─────────────────────────────────────────
        final_doc = svc.scenario_state()
        outcome = {
            "winner_08": {
                "ranger_id": winner["ranger_id"],
                "ranger_name": winner["ranger_name"],
                "phone_id": winner["phone_id"],
                "credential_code": chen_08_credential,
                "claimed_at": winner["claimed_at"],
                "mark_seq": 2,
            },
            "first_marker_li_attempt_08": {
                "mark_seq": 1,
                "result_code": li_claim_08.get("code"),
                "message": li_claim_08.get("message"),
                "suggested": li_claim_08.get("suggested"),
            },
            "li_switched_to_09": {
                "credential_code": li09_code,
                "status": li_checkin["credential"]["status"],
            },
            "chen_08_checkin": {"checkin_code": chen_checkin["checkin"]["checkin_code"],
                                "at": chen_checkin["checkin"]["checked_in_at"]},
            "hold_release": {
                "hold_code": hold_code,
                "station_code": "08",
                "granted_to": "小李",
                "expires_at": hold.get("hold", {}).get("expires_at"),
                "released_at": hold_record.get("released_at"),
                "reason": hold_record.get("release_reason"),
            },
            "closure_after_15min": {"closes_at": _iso(_at(9, 15, 0)), "event_recorded": closed_event is not None},
            "records": {"total": all_records["total"],
                        "li": [c["credential_code"] for c in li_records["items"]],
                        "chen": [c["credential_code"] for c in chen_records["items"]]},
            "todo_counts_li": todo_li["counts"],
            "todo_counts_chen": todo_chen["counts"],
        }
        all_passed = all(c["passed"] for c in checks)
        return {
            "ok": True,
            "title": "两部手机先后标记08：后标者先到竞领、第一人改领09、保留过时释放",
            "t0": iso(t0),
            "clock_model": "virtual deterministic clock",
            "steps": steps,
            "checks": checks,
            "checks_passed": sum(1 for c in checks if c["passed"]),
            "checks_total": len(checks),
            "all_passed": all_passed,
            "outcome": outcome,
            "final_counts": {
                "marks": len(final_doc["marks"]),
                "holds": len(final_doc["holds"]),
                "claims": len(final_doc["claims"]),
                "checkins": len(final_doc["checkins"]),
                "attempts": len(final_doc["attempts"]),
                "events": len(final_doc["events"]),
            },
        }
    except Exception as exc:  # 剧本本身的缺陷也要以报告形式返回，便于核验
        return {
            "ok": False,
            "title": "两部手机竞领08演练",
            "steps": steps,
            "checks": checks,
            "all_passed": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }


TEAM_A_NAME = "淠河A段原班巡护组"


def _iso(dt: datetime) -> str:
    return iso(dt)


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    report = run_two_phone_scenario()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report.get("all_passed"):
        sys.exit(1)
