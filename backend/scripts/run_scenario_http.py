#!/usr/bin/env python3
"""对正在运行的后端做“两部手机”真实 HTTP 竞领演练（仅用标准库）。

用法：
    python scripts/run_scenario_http.py [base_url]

默认 http://127.0.0.1:8000。流程与 backend/tests/test_next_station.py
中的服务层剧本一致，但每一步都是独立 HTTP 请求，模拟两台手机先后操作；
保留 TTL 压缩为 3 秒以便真实等待“过时释放”。

退出码 0 表示全部断言通过。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
API = f"{BASE}/api/next-station"

checks: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    checks.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def call(method: str, path: str, body: dict | None = None, query: dict | None = None) -> dict:
    url = f"{API}{path}"
    if query:
        from urllib.parse import urlencode

        url += "?" + urlencode({k: v for k, v in query.items() if v is not None})
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # 业务错误也以 JSON 返回，这里兜底
        raw = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"ok": False, "code": f"HTTP_{exc.code}", "message": raw[:200]}


def main() -> int:
    print(f"目标服务：{BASE}")
    # 健康检查走 /api/health（不在 next-station 前缀下）。
    try:
        with urllib.request.urlopen(f"{BASE}/api/health", timeout=10) as resp:
            health = json.loads(resp.read().decode())
        check("后端健康检查", health.get("ok") is True, str(health))
    except Exception as exc:  # noqa: BLE001
        print(f"无法连接后端 {BASE}：{exc}")
        return 2

    reset = call("POST", "/scenario/reset")
    check("重置场景", reset.get("ok") is True, str(reset))

    fix = {"lat": 32.6367, "lng": 117.2633, "accuracy_m": 150.0}

    # 1) 手机1 小李先标记 08（回执迟到 35s、误差 150m）。
    li_mark = call("POST", "/marks", {
        "ranger_id": "ranger-li", "phone_id": "phone-li", "station_code": "08",
        "location": {**fix, "reported_at": "2026-12-01 09:00:20",
                     "received_at": "2026-12-01 09:00:55"},
    })
    check("手机1 小李标记08（seq=1，回执迟到）",
          li_mark.get("ok") and li_mark["mark"]["seq"] == 1
          and li_mark["mark"]["location"]["receipt_late"] is True,
          json.dumps(li_mark, ensure_ascii=False)[:300])

    # 2) 手机2 小陈后标记 08。
    chen_mark = call("POST", "/marks", {
        "ranger_id": "ranger-chen", "phone_id": "phone-chen", "station_code": "08",
        "location": fix,
    })
    check("手机2 小陈标记08（seq=2）",
          chen_mark.get("ok") and chen_mark["mark"]["seq"] == 2,
          json.dumps(chen_mark, ensure_ascii=False)[:300])

    # 3) 附近检索：分类 + 误差区间。
    nearby = call("GET", "/nearby", query={"ranger_id": "ranger-chen", "accuracy_m": 150})
    items = {i["station_code"]: i for i in nearby.get("items", [])}
    check("附近结果含08可领/09可领/甲改派仅查看",
          items.get("08", {}).get("state") == "claimable"
          and items.get("09", {}).get("state") == "claimable"
          and items.get("甲", {}).get("state") == "reassigned"
          and items.get("甲", {}).get("claimable") is False,
          json.dumps({k: v.get("state") for k, v in items.items()}, ensure_ascii=False))
    hl = nearby.get("ordering", {}).get("highlight_pair")
    check("150m精度保留07(20m)/10(100m)先后不确定区间",
          hl is not None and hl["relation"] == "indeterminate"
          and {hl["a_code"], hl["b_code"]} == {"07", "10"},
          json.dumps(hl, ensure_ascii=False)[:300])

    # 4) 值守为小李短时保留 08，TTL=3 秒（压缩等待）。
    hold = call("POST", "/holds", {
        "station_code": "08", "ranger_id": "ranger-li",
        "granted_by": "周值班", "ttl_seconds": 3, "reason": "急着去现场",
    })
    check("值守授予小李08短时保留", hold.get("ok") and hold.get("code") == "HOLD_GRANTED",
          json.dumps(hold, ensure_ascii=False)[:300])
    hold_code = hold.get("hold", {}).get("hold_code")

    # 5) 小陈手机立刻刷新：08 保留给小李，不可领。
    chen_held = call("GET", "/nearby", query={"ranger_id": "ranger-chen"})
    c08 = next(i for i in chen_held["items"] if i["station_code"] == "08")
    check("小陈手机看到08保留给小李且自己不可领",
          c08["state"] == "held" and c08["claimable"] is False
          and c08["hold"]["ranger_id"] == "ranger-li",
          c08.get("state_text", ""))

    # 6) 等待 TTL 过时释放，再刷新。
    time.sleep(3.6)
    chen_released = call("GET", "/nearby", query={"ranger_id": "ranger-chen"})
    r08 = next(i for i in chen_released["items"] if i["station_code"] == "08")
    check("保留超时后08过时释放、重回可领池", r08["state"] == "claimable" and r08["claimable"],
          r08.get("state_text", ""))

    # 7) 后标记的小陈先到达并领取 08（携带接近08的150m定位）。
    chen_claim = call("POST", "/claims", {
        "station_code": "08", "ranger_id": "ranger-chen", "phone_id": "phone-chen",
        "location": {"lat": 32.63956, "lng": 117.26317, "accuracy_m": 150},
        "client_ref": "http-drill-chen-08",
    })
    check("手机2 小陈领取08成功并拿到凭据",
          chen_claim.get("ok") and chen_claim.get("credential", {}).get("phone_id") == "phone-chen"
          and chen_claim["credential"]["station_code"] == "08",
          json.dumps(chen_claim, ensure_ascii=False)[:400])
    chen_code = chen_claim.get("credential", {}).get("credential_code")

    chen_ci = call("POST", "/checkins", {"credential_code": chen_code,
                                          "location": {"lat": 32.63945, "lng": 117.2633, "accuracy_m": 150}})
    check("小陈凭08凭据签到", chen_ci.get("ok") and chen_ci["credential"]["status"] == "已签到",
          json.dumps(chen_ci, ensure_ascii=False)[:200])

    # 8) 第一人小李继续领取 08 → 拒绝并引导 09。
    li_claim_08 = call("POST", "/claims", {
        "station_code": "08", "ranger_id": "ranger-li", "phone_id": "phone-li",
        "location": {"lat": 32.63948, "lng": 117.26373, "accuracy_m": 150},
        "client_ref": "http-drill-li-08",
    })
    check("手机1 小李领取08被拒(ALREADY_CLAIMED)，赢家小陈",
          (not li_claim_08.get("ok")) and li_claim_08.get("code") == "ALREADY_CLAIMED"
          and li_claim_08["winner"]["ranger_name"] == "小陈"
          and li_claim_08["winner"]["credential_code"] == chen_code,
          json.dumps(li_claim_08, ensure_ascii=False)[:400])
    check("小李被引导改领09", li_claim_08.get("suggested") == ["09"],
          str(li_claim_08.get("suggested")))

    # 9) 小李改领 09 并签到。
    li_claim_09 = call("POST", "/claims", {
        "station_code": "09", "ranger_id": "ranger-li", "phone_id": "phone-li",
        "location": {"lat": 32.63953, "lng": 117.26597, "accuracy_m": 150},
        "client_ref": "http-drill-li-09",
    })
    check("手机1 小李改领09成功",
          li_claim_09.get("ok") and li_claim_09["credential"]["station_code"] == "09"
          and li_claim_09["credential"]["ranger_id"] == "ranger-li",
          json.dumps(li_claim_09, ensure_ascii=False)[:300])
    li_code = li_claim_09.get("credential", {}).get("credential_code")
    li_ci = call("POST", "/checkins", {"credential_code": li_code})
    check("小李凭09凭据签到", li_ci.get("ok") and li_ci["credential"]["status"] == "已签到",
          json.dumps(li_ci, ensure_ascii=False)[:200])

    # 10) 已办记录与待做口径。
    records = call("GET", "/records")
    check("已办记录2条且含班组/领取位置",
          records.get("total") == 2
          and all(c.get("team_name") and c.get("claim_location", {}).get("accuracy_m") == 150
                  for c in records.get("items", [])),
          json.dumps(records, ensure_ascii=False)[:400])
    todo_li = call("GET", "/todo", query={"ranger_id": "ranger-li"})
    check("小李待做排除09(本人已走)与甲(旁班接手)，08在他人已领组",
          [i["station_code"] for i in todo_li["groups"]["mine_done"]] == ["09"]
          and [i["station_code"] for i in todo_li["groups"]["taken_over_by_other_shift"]] == ["甲"]
          and any(i["station_code"] == "08" for i in todo_li["groups"]["team_claimed_by_others"]),
          json.dumps(todo_li.get("counts"), ensure_ascii=False))

    # 11) 任务派发页别名路由可用（手机页入口同一套能力）。
    from urllib.parse import urlencode

    alias_url = f"{BASE}/api/dispatch/nearby?" + urlencode({"ranger_id": "ranger-li"})
    with urllib.request.urlopen(alias_url, timeout=10) as resp:
        alias_data = json.loads(resp.read().decode())
    check("别名 GET /api/dispatch/nearby 可用", alias_data.get("ok") is True
          and len(alias_data.get("items", [])) == 6, str(alias_data.get("summary")))
    with urllib.request.urlopen(f"{BASE}/api/dispatch/next-station/records", timeout=10) as resp:
        alias_rec = json.loads(resp.read().decode())
    check("别名 GET /api/dispatch/next-station/records 可用", alias_rec.get("total") == 2,
          str(alias_rec.get("total")))

    failed = [name for name, ok, _ in checks if not ok]
    print(f"\n共 {len(checks)} 项断言，通过 {len(checks) - len(failed)}，失败 {len(failed)}")
    if failed:
        print("失败项：" + "；".join(failed))
        return 1
    print("两部手机 HTTP 竞领演练全部通过：手机2(小陈)得到08凭据，手机1(小李)改领09。")
    print(f"  08 凭据：{chen_code}（小陈 phone-chen）")
    print(f"  09 凭据：{li_code}（小李 phone-li）")
    print(f"  08 保留单：{hold_code}，3 秒 TTL 后过时释放")
    return 0


if __name__ == "__main__":
    sys.exit(main())
