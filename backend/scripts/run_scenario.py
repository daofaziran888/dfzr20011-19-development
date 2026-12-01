#!/usr/bin/env python3
"""运行下一站领办两部手机剧本，并把完整报告写入 runtime/next_station_scenario_report.json。

用法（在 backend 目录下）：
    .venv/bin/python scripts/run_scenario.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.services.next_station_scenario import run_two_phone_scenario  # noqa: E402


def main() -> int:
    report = run_two_phone_scenario()
    runtime_dir = BACKEND_DIR / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    out = runtime_dir / "next_station_scenario_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"剧本：{report.get('title')}")
    print(f"断言：{report.get('checks_passed')}/{report.get('checks_total')} 通过；all_passed={report.get('all_passed')}")
    outcome = report.get("outcome") or {}
    w = outcome.get("winner_08") or {}
    print(f"08 凭据得主：{w.get('ranger_name')}（{w.get('phone_id')}）{w.get('credential_code')}")
    li = outcome.get("first_marker_li_attempt_08") or {}
    print(f"第一标记人小李领08结果：{li.get('result_code')}；引导备选：{li.get('suggested')}")
    print(f"小李改领09：{(outcome.get('li_switched_to_09') or {}).get('credential_code')}")
    hr = outcome.get("hold_release") or {}
    print(f"08 保留过时释放：{hr.get('hold_code')} 原因={hr.get('reason')} 释放于={hr.get('released_at')}")
    print(f"完整报告：{out}")
    if report.get("error"):
        print("剧本异常：", report["error"])
        return 1
    return 0 if report.get("all_passed") else 1


if __name__ == "__main__":
    sys.exit(main())
