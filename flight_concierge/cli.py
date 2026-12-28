"""Command-line interface for Flight Concierge."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from typing import Optional, Sequence

from .config import load_settings
from .dashboard_export import export_static_dashboard
from .db import FlightDatabase
from .pipeline import run_bug_radar_cycle, run_daily_fare_scan
from .planner import build_daily_search_plan
from .quota import QuotaManager
from .serpapi_client import SerpApiClient, SerpApiQuotaError


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="flight_concierge",
        description="台灣機票管家 24/7 CLI（台北出發 / 外站 / 相反 / 亞洲 / 商務豪經 / BUG 雷達）",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="啟用詳細日誌")
    sub = parser.add_subparsers(dest="command", required=True)

    p_daily = sub.add_parser("daily", help="執行每日全範圍票價掃描（2027-03 起）")
    p_daily.add_argument("--no-serpapi", action="store_true", help="跳過 SerpAPI（不消耗月配額）")
    p_daily.add_argument("--no-airtrfx", action="store_true", help="跳過航司 airTRFX 抓取")
    p_daily.add_argument("--no-notify", action="store_true", help="跳過 Discord 與 Email 推播")

    p_radar = sub.add_parser("bug-radar", help="執行 24/7 外部 BUG / 商務艙 / 豪經艙雷達（0 配額）")
    p_radar.add_argument("--no-notify", action="store_true", help="跳過 Discord 推播")

    sub.add_parser("export-dashboard", help="重新匯出靜態網頁看板 (docs/index.html + docs/data.json)")
    sub.add_parser("status", help="檢視資料庫統計與 SerpAPI 配額狀態")
    sub.add_parser("plan", help="預覽今日雙視窗搜尋計畫（不呼叫 API）")
    sub.add_parser("import-romewatch", help="唯讀匯入 RomeWatch/history.csv 作為歷史基準")

    sub.add_parser("check-serpapi", help="檢查 SerpApi 帳戶，不搜尋機票")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    settings = load_settings()

    if args.command == "check-serpapi":
        if not settings.serpapi_key:
            print("MissingKey")
            return 2
        try:
            client = SerpApiClient(settings.serpapi_key, enforce_account_budget=True)
            print("AccountOK remaining:", client.check_account_budget())
            return 0
        except SerpApiQuotaError as exc:
            print(str(exc))
            return 2

    if args.command == "daily":
        res = run_daily_fare_scan(
            settings,
            use_serpapi=not args.no_serpapi,
            use_airtrfx=not args.no_airtrfx,
            notify_discord=not args.no_notify,
            notify_email=not args.no_notify,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 2 if res.get("serpapi_failed") or res.get("qc_status") == "FAILED" else 0

    if args.command == "bug-radar":
        res = run_bug_radar_cycle(settings, notify=not args.no_notify)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 2 if res.get("qc_status") == "FAILED" else 0

    if args.command == "export-dashboard":
        db = FlightDatabase(settings.db_path)
        db.import_romewatch_history(settings.romewatch_history_path)
        quota = QuotaManager(
            db,
            monthly_limit=settings.serpapi_monthly_limit,
            daily_limit=settings.serpapi_daily_limit,
        )
        out = export_static_dashboard(
            db=db,
            out_dir=settings.dashboard_out_dir,
            quota_status=quota.status(),
            min_depart_date=settings.min_depart_date.isoformat(),
        )
        print(json.dumps({"dashboard_path": str(out)}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "import-romewatch":
        db = FlightDatabase(settings.db_path)
        cnt = db.import_romewatch_history(settings.romewatch_history_path)
        print(json.dumps({"imported_rows": cnt, "total_offers": db.count_offers()}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "plan":
        plan = build_daily_search_plan(
            today=date.today(),
            min_depart_date=settings.min_depart_date,
            max_horizon_days=settings.max_horizon_days,
            max_tasks=settings.serpapi_daily_limit,
        )
        print(json.dumps([t.to_dict() for t in plan], ensure_ascii=False, indent=2))
        return 0

    if args.command == "status":
        db = FlightDatabase(settings.db_path)
        quota = QuotaManager(
            db,
            monthly_limit=settings.serpapi_monthly_limit,
            daily_limit=settings.serpapi_daily_limit,
        ).status()
        info = {
            "db_path": str(settings.db_path),
            "total_observations": db.count_offers(),
            "recent_bug_alerts": len(db.get_recent_bug_alerts(limit=100)),
            "min_depart_date": settings.min_depart_date.isoformat(),
            "serpapi_key_configured": bool(settings.serpapi_key),
            "discord_configured": bool(settings.discord_webhook_url),
            "email_configured": settings.email_enabled,
            "quota": quota.to_dict(),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
