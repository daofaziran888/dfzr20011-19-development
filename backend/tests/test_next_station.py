"""下一站领办凭据测试。

覆盖任务派发手机页新能力的关键不变量：
- 附近结果按当班任务检索并区分可领取/仅查看；
- 150 米定位误差下保留 20m/100m 不可定先后的可验证区间；
- 甲点已改派旁班后不能再领；
- 值守短时保留是 TTL 软预留，超时过时释放，保留不等于派给；
- 两部手机先后标记 08 后，后标记的小陈先到达并原子领取 08，
  第一标记人小李领取被拒后改领 09；
- 并发领取同一站只有一个凭据赢家；
- 凭据签到后计入本人已走，旁班接手不计本次待做；
- 已办记录保留班组与领取位置，换筛选条件仍可查回。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

T0 = datetime(2026, 12, 1, 9, 0, 0)


def fresh_store(suffix: str) -> str:
    """创建独立测试 Store 单例（与 tests/test_business.py 同一套路）。"""
    db_path = tempfile.mktemp(suffix=f"_next_{suffix}.sqlite3")
    Path(db_path).unlink(missing_ok=True)
    os.environ["WORKBENCH_DB"] = db_path
    import app.store as sm

    sm.store.path = Path(db_path)
    sm.store.__init__()
    return db_path


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def set(self, value: datetime) -> None:
        self.now = value


class TestNearbyAndUncertainty(unittest.TestCase):
    """附近检索分类与距离不确定性说明。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.db = fresh_store("nearby")
        from app.services.next_station import NextStationService

        cls.clock = FakeClock(T0)
        cls.svc = NextStationService(clock=cls.clock)
        cls.svc.reset_scenario(T0)

    @classmethod
    def tearDownClass(cls) -> None:
        Path(cls.db).unlink(missing_ok=True)

    def test_01_scenario_has_08_09_jia_and_uncertainty_fixtures(self) -> None:
        """剧本包含 08（临关）、09（可走）、甲点（改派）与 20/100m 对照点。"""
        doc = self.svc.scenario_state()
        codes = {s["code"] for s in doc["stations"]}
        self.assertTrue({"07", "10", "08", "09", "甲", "06"}.issubset(codes), codes)
        s08 = next(s for s in doc["stations"] if s["code"] == "08")
        self.assertIn("closure", s08)
        self.assertEqual(s08["closure"]["closes_at"], "2026-12-01 09:15:00")
        jia = next(s for s in doc["stations"] if s["code"] == "甲")
        self.assertEqual(jia["assignment"]["state"], "reassigned")

    def test_02_nearby_classifies_claimable_vs_view_only(self) -> None:
        """附近结果区分可领取与只能查看，甲点为改派仅查看。"""
        result = self.svc.nearby(ranger_id="ranger-li", accuracy_m=150.0)
        self.assertTrue(result["ok"])
        by_code = {i["station_code"]: i for i in result["items"]}
        self.assertEqual(by_code["08"]["state"], "claimable")
        self.assertTrue(by_code["08"]["claimable"])
        self.assertEqual(by_code["09"]["state"], "claimable")
        self.assertIsNone(by_code["09"]["closure"])
        self.assertEqual(by_code["甲"]["state"], "reassigned")
        self.assertFalse(by_code["甲"]["claimable"])
        self.assertTrue(by_code["甲"]["view_only"])
        self.assertIn("旁班", by_code["甲"]["state_text"])
        self.assertEqual(result["summary"]["reassigned"], 1)

    def test_03_150m_accuracy_keeps_20m_vs_100m_order_indeterminate(self) -> None:
        """150m 误差下 07(~20m) 与 10(~100m) 区间重叠，不得断言准确先后。"""
        result = self.svc.nearby(lat=32.6367, lng=117.2633, accuracy_m=150.0)
        by_code = {i["station_code"]: i for i in result["items"]}
        d07 = by_code["07"]
        d10 = by_code["10"]
        self.assertAlmostEqual(d07["distance_m"], 20.0, delta=1.5)
        self.assertAlmostEqual(d10["distance_m"], 100.0, delta=1.5)
        self.assertEqual(d07["distance_range_m"], [0.0, round(d07["distance_m"] + 150.0, 1)])
        self.assertEqual(d10["distance_range_m"][0], 0.0)
        self.assertAlmostEqual(d10["distance_range_m"][1], 250.0, delta=1.5)
        analysis = result["ordering"]
        highlight = analysis["highlight_pair"]
        self.assertIsNotNone(highlight)
        self.assertEqual({highlight["a_code"], highlight["b_code"]}, {"07", "10"})
        self.assertEqual(highlight["relation"], "indeterminate")
        self.assertIn("不能假装", analysis["statement"])
        self.assertIn("formula", analysis["verification"])
        # 点估计排序保留，但只是参考顺序。
        self.assertEqual(analysis["point_estimate_order"][:2], ["07", "10"])

    def test_04_closure_countdown(self) -> None:
        """08 在 09:02 查询时剩余约 13 分钟关闭。"""
        self.clock.set(datetime(2026, 12, 1, 9, 2, 0))
        result = self.svc.nearby()
        s08 = next(i for i in result["items"] if i["station_code"] == "08")
        self.assertEqual(s08["closure"]["seconds_left"], 780)
        self.assertIn("13 分钟", s08["closure"]["text"])

    def test_05_keyword_and_radius_filters(self) -> None:
        """关键字与半径筛选可用，距离区间随结果返回。"""
        kw = self.svc.nearby(keyword="09")
        self.assertEqual([i["station_code"] for i in kw["items"]], ["09"])
        near = self.svc.nearby(radius_m=50, accuracy_m=150.0)
        codes = [i["station_code"] for i in near["items"]]
        self.assertIn("07", codes)
        self.assertNotIn("08", codes)


class TestMarkHoldClaimLifecycle(unittest.TestCase):
    """标记意向、短时保留、过时释放与领取规则。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.db = fresh_store("lifecycle")
        from app.services.next_station import NextStationService

        cls.clock = FakeClock(T0)
        cls.svc = NextStationService(clock=cls.clock)

    def setUp(self) -> None:
        self.clock.set(T0)
        self.svc.reset_scenario(T0)

    def test_06_marks_are_intents_with_late_150m_receipts(self) -> None:
        """两次标记按手机先后留痕，定位回执迟到与误差被保存。"""
        li = self.svc.mark_next(
            station_code="08", ranger_id="ranger-li", phone_id="phone-li",
            location={"lat": 32.6367, "lng": 117.2633, "accuracy_m": 150,
                      "reported_at": "2026-12-01 09:00:20",
                      "received_at": "2026-12-01 09:00:55"},
        )
        self.assertTrue(li["ok"])
        self.assertEqual(li["mark"]["seq"], 1)
        self.assertTrue(li["mark"]["location"]["receipt_late"])
        self.assertEqual(li["mark"]["location"]["delay_seconds"], 35)
        chen = self.svc.mark_next(
            station_code="08", ranger_id="ranger-chen", phone_id="phone-chen",
            location={"lat": 32.6367, "lng": 117.2633, "accuracy_m": 150},
        )
        self.assertEqual(chen["mark"]["seq"], 2)
        # 标记不产生凭据、不占用站点。
        self.assertEqual(self.svc.records(station_code="08")["total"], 0)

    def test_07_hold_for_li_blocks_chen_but_allows_li(self) -> None:
        """保留给小李期间：小陈看到 held 且不可领，小李本人可领。"""
        self.clock.set(datetime(2026, 12, 1, 9, 2, 10))
        hold = self.svc.grant_hold(
            station_code="08", ranger_id="ranger-li", ttl_seconds=240, granted_by="周值班")
        self.assertTrue(hold["ok"], hold)
        self.assertEqual(hold["hold"]["expires_at"], "2026-12-01 09:06:10")

        self.clock.set(datetime(2026, 12, 1, 9, 2, 40))
        chen_view = self.svc.nearby(ranger_id="ranger-chen")
        c08 = next(i for i in chen_view["items"] if i["station_code"] == "08")
        self.assertEqual(c08["state"], "held")
        self.assertFalse(c08["claimable"])
        self.assertEqual(c08["hold"]["ranger_id"], "ranger-li")
        self.assertEqual(c08["hold"]["remaining_seconds"], 210)

        li_view = self.svc.nearby(ranger_id="ranger-li")
        l08 = next(i for i in li_view["items"] if i["station_code"] == "08")
        self.assertTrue(l08["claimable"])
        self.assertTrue(l08["held_for_me"])

        # 小陈在保留期内领取被 HOLD_ACTIVE 拒绝并得到备选引导。
        denied = self.svc.claim(station_code="08", ranger_id="ranger-chen", phone_id="phone-chen")
        self.assertFalse(denied["ok"])
        self.assertEqual(denied["code"], "HOLD_ACTIVE")
        self.assertTrue(denied["alternatives"])

    def test_08_hold_expires_and_releases_without_assignment(self) -> None:
        """保留超时扫描释放：08 回到可领池，且没有领取记录。"""
        self.clock.set(datetime(2026, 12, 1, 9, 2, 10))
        hold = self.svc.grant_hold(station_code="08", ranger_id="ranger-li", ttl_seconds=240)
        code = hold["hold"]["hold_code"]
        self.clock.set(datetime(2026, 12, 1, 9, 6, 40))
        view = self.svc.nearby(ranger_id="ranger-chen")
        s08 = next(i for i in view["items"] if i["station_code"] == "08")
        self.assertEqual(s08["state"], "claimable")
        doc = self.svc.scenario_state()
        record = next(h for h in doc["holds"] if h["hold_code"] == code)
        self.assertEqual(record["status"], "released")
        self.assertEqual(record["release_reason"], "ttl_expired")
        self.assertTrue(any(e["kind"] == "hold_released" and e["hold_code"] == code for e in doc["events"]))
        self.assertEqual(self.svc.records(station_code="08")["total"], 0)

    def test_09_reassigned_jia_cannot_be_claimed(self) -> None:
        """已改派的甲点领取返回 REASSIGNED。"""
        result = self.svc.claim(station_code="甲", ranger_id="ranger-li", phone_id="phone-li")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "REASSIGNED")
        self.assertIn("旁班", result["message"])

    def test_10_closed_station_blocks_new_claims(self) -> None:
        """走过 08 的临时关闭时刻且无人领取时，新领取被 CLOSED 拒绝。"""
        self.clock.set(datetime(2026, 12, 1, 9, 16, 0))
        result = self.svc.claim(station_code="08", ranger_id="ranger-li", phone_id="phone-li")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "CLOSED")

    def test_11_concurrent_claims_have_exactly_one_winner(self) -> None:
        """8 个手机并发领取同一站：写事务串行化，恰好一个凭据。"""
        barrier = threading.Barrier(8)
        results: list[dict] = []
        lock = threading.Lock()

        def attempt(i: int) -> None:
            barrier.wait()
            r = self.svc.claim(
                station_code="09",
                ranger_id=f"ranger-worker-{i}",
                ranger_name=f"测试员{i}",
                phone_id=f"phone-worker-{i}",
                location={"lat": 32.639, "lng": 117.266, "accuracy_m": 150},
                client_ref=f"conc-{i}",
            )
            with lock:
                results.append(r)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(attempt, range(8)))
        wins = [r for r in results if r.get("ok")]
        self.assertEqual(len(wins), 1, [r.get("code") for r in results])
        claims = self.svc.records(station_code="09")
        self.assertEqual(claims["total"], 1)
        # 输家全部得到 ALREADY_CLAIMED。
        self.assertTrue(all(r.get("code") == "ALREADY_CLAIMED" for r in results if not r.get("ok")))

    def test_12_credential_checkin_marks_self_walked_and_todo_excludes(self) -> None:
        """凭据签到后该点计入本人已走，待做与旁班接手口径正确。"""
        claim = self.svc.claim(station_code="09", ranger_id="ranger-li", phone_id="phone-li",
                               location={"lat": 32.639, "lng": 117.266, "accuracy_m": 150})
        self.assertTrue(claim["ok"], claim)
        code = claim["credential"]["credential_code"]
        checkin = self.svc.checkin(credential_code=code)
        self.assertTrue(checkin["ok"])
        self.assertEqual(checkin["credential"]["status"], "已签到")

        todo = self.svc.todo(ranger_id="ranger-li")
        done = [i["station_code"] for i in todo["groups"]["mine_done"]]
        taken = [i["station_code"] for i in todo["groups"]["taken_over_by_other_shift"]]
        todo_codes = [v["station_code"] for v in todo["groups"]["todo"]]
        self.assertEqual(done, ["09"])
        self.assertEqual(taken, ["甲"])
        self.assertNotIn("09", todo_codes)
        self.assertNotIn("甲", todo_codes)

    def test_13_records_keep_team_and_location_and_survive_filters(self) -> None:
        """已办记录保留班组/领取位置，且可按人员关键字状态查回。"""
        c1 = self.svc.claim(station_code="08", ranger_id="ranger-chen", phone_id="phone-chen",
                             location={"lat": 32.6394, "lng": 117.2633, "accuracy_m": 150})
        c2 = self.svc.claim(station_code="09", ranger_id="ranger-li", phone_id="phone-li",
                             location={"lat": 32.6394, "lng": 117.2659, "accuracy_m": 150})
        self.assertTrue(c1["ok"] and c2["ok"])
        li = self.svc.records(ranger_id="ranger-li")
        self.assertEqual(li["total"], 1)
        rec = li["items"][0]
        self.assertEqual(rec["station_code"], "09")
        self.assertEqual(rec["team_name"], "淠河A段原班巡护组")
        self.assertEqual(rec["claim_location"]["accuracy_m"], 150.0)
        self.assertIn("distance_range_m", rec["claim_location"])
        # 改筛选条件仍能查回。
        self.assertEqual(self.svc.records(keyword="NX")["total"], 2)
        self.assertEqual(self.svc.records(status="已领办")["total"], 2)
        self.assertEqual(self.svc.records(ranger_id="ranger-chen", keyword="08")["total"], 1)
        # 附近筛选收窄不影响已办。
        self.svc.nearby(radius_m=10)
        self.assertEqual(self.svc.records()["total"], 2)


class TestTwoPhoneScenarioReport(unittest.TestCase):
    """任务指定的完整剧本：两部手机先后标记 08 → 后标者先到竞领 → 第一人改领 09 → 释放。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.db = fresh_store("scenario")

    @classmethod
    def tearDownClass(cls) -> None:
        Path(cls.db).unlink(missing_ok=True)

    def test_14_full_choreography_all_checks_pass(self) -> None:
        from app.services.next_station_scenario import run_two_phone_scenario

        report = run_two_phone_scenario()
        if not report.get("all_passed"):
            failures = [c for c in report.get("checks", []) if not c["passed"]]
            self.fail(
                f"剧本断言失败 {len(failures)} 条："
                + "; ".join(f"{c['name']}({c['detail'][:120]})" for c in failures)
                + (f"\n{report.get('traceback', '')[-1500:]}" if report.get("error") else "")
            )
        self.assertEqual(report["checks_passed"], report["checks_total"])
        outcome = report["outcome"]
        # 哪台手机得到 08 凭据：后标记的小陈（phone-chen）。
        self.assertEqual(outcome["winner_08"]["ranger_name"], "小陈")
        self.assertEqual(outcome["winner_08"]["phone_id"], "phone-chen")
        self.assertTrue(outcome["winner_08"]["credential_code"].endswith("-08-001"))
        # 第一标记人小李领取 08 失败并被引导改领 09。
        self.assertEqual(outcome["first_marker_li_attempt_08"]["result_code"], "ALREADY_CLAIMED")
        self.assertEqual(outcome["first_marker_li_attempt_08"]["suggested"], ["09"])
        self.assertTrue(outcome["li_switched_to_09"]["credential_code"].endswith("-09-002"))
        self.assertEqual(outcome["li_switched_to_09"]["status"], "已签到")
        # 08 短时保留过时释放。
        self.assertEqual(outcome["hold_release"]["reason"], "ttl_expired")
        self.assertEqual(outcome["hold_release"]["released_at"], "2026-12-01 09:06:40")
        self.assertTrue(outcome["closure_after_15min"]["event_recorded"])
        # 两部手机各有一条已签到已办。
        self.assertEqual(set(outcome["records"]["chen"]), {outcome["winner_08"]["credential_code"]})
        self.assertEqual(set(outcome["records"]["li"]), {outcome["li_switched_to_09"]["credential_code"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
