"""End-to-end orchestration pipelines for 24/7 BUG radar and daily fare scans."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Optional

from .airtrfx_scraper import scrape_airtrfx_targets
from .analytics import evaluate_offers_and_detect_anomalies
from .bug_radar import run_external_bug_radar
from .config import Settings
from .dashboard_export import export_static_dashboard
from .db import FlightDatabase
from .models import BugAlert, FareOffer
from .notifier_discord import DiscordNotifier
from .notifier_email import EmailNotifier
from .planner import build_daily_search_plan
from .quota import QuotaManager
from .serpapi_client import SerpApiClient, SerpApiQuotaError
from .strategies import enrich_ex_hub_offers, evaluate_eur_reverse_whitelist

logger = logging.getLogger(__name__)


def run_bug_radar_cycle(
    settings: Settings,
    *,
    notify: bool = True,
    export_dashboard: bool = True,
    radar_fn=run_external_bug_radar,
) -> Dict[str, Any]:
    """24/7 zero-SerpAPI-quota external BUG & Business/Premium Economy radar cycle.

    Safe to run every 15 minutes on GitHub Actions.
    """
    db = FlightDatabase(settings.db_path)
    db.import_romewatch_history(settings.romewatch_history_path)

    quota = QuotaManager(
        db,
        monthly_limit=settings.serpapi_monthly_limit,
        daily_limit=settings.serpapi_daily_limit,
    )

    fetched: List[BugAlert] = radar_fn()
    new_alerts = db.upsert_bug_alerts(fetched)

    discord_sent = 0
    if notify and new_alerts:
        discord = DiscordNotifier(settings.effective_bug_webhook_url)
        if discord.enabled:
            sent_ids: List[str] = []
            discord_sent = discord.send_bug_alerts(
                new_alerts,
                dashboard_url=settings.dashboard_public_url,
                sent_alert_ids_out=sent_ids,
            )
            if sent_ids:
                db.mark_bug_alerts_notified(sent_ids, channel="discord")
                db.record_notification(
                    channel="discord",
                    kind="bug_radar",
                    item_count=len(sent_ids),
                    success=True,
                )

    dash_path = None
    if export_dashboard:
        dash_path = str(
            export_static_dashboard(
                db=db,
                out_dir=settings.dashboard_out_dir,
                quota_status=quota.status(),
                min_depart_date=settings.min_depart_date.isoformat(),
            )
        )

    return {
        "fetched_alerts": len(fetched),
        "new_alerts": len(new_alerts),
        "discord_sent": discord_sent,
        "dashboard_path": dash_path,
    }


def run_daily_fare_scan(
    settings: Settings,
    *,
    today: Optional[date] = None,
    use_serpapi: bool = True,
    use_airtrfx: bool = True,
    notify_discord: bool = True,
    notify_email: bool = True,
    export_dashboard: bool = True,
    serpapi_client: Optional[SerpApiClient] = None,
    airtrfx_fn=scrape_airtrfx_targets,
) -> Dict[str, Any]:
    """Daily full-horizon fare scan (2027-03-01 to +330d) with quota budgeting & multi-channel reporting."""
    today = today or date.today()
    db = FlightDatabase(settings.db_path)
    imported_legacy = db.import_romewatch_history(settings.romewatch_history_path)

    quota = QuotaManager(
        db,
        monthly_limit=settings.serpapi_monthly_limit,
        daily_limit=settings.serpapi_daily_limit,
    )
    q_before = quota.status()

    collected: List[FareOffer] = []
    tasks_executed = 0

    # 1. Zero-quota airline airTRFX scrape
    if use_airtrfx:
        try:
            airtrfx_offers = airtrfx_fn(min_depart_date=settings.min_depart_date)
            collected.extend(airtrfx_offers)
        except Exception as exc:
            logger.warning("airTRFX scrape error: %s", exc)

    # 2. Quota-budgeted SerpAPI dual-window scan
    if use_serpapi and settings.serpapi_key and q_before.effective_run_budget > 0:
        client = serpapi_client or SerpApiClient(settings.serpapi_key, quota=quota)
        plan = build_daily_search_plan(
            today=today,
            min_depart_date=settings.min_depart_date,
            max_horizon_days=settings.max_horizon_days,
            max_tasks=q_before.effective_run_budget,
        )
        for task in plan:
            try:
                offers = client.execute_task(task)
                collected.extend(offers)
                tasks_executed += 1
            except SerpApiQuotaError as exc:
                logger.warning("Stopping SerpAPI loop cleanly: %s", exc)
                break
            except Exception as exc:
                logger.warning("Task %s failed: %s", task.task_id, exc)

    # 3. Strategy enrichment (Ex-Hub positioning & vs-TPE DB benchmark + EUR->TPE whitelist notes)
    db_tpe_benchmarks = db.get_tpe_benchmarks(min_depart_date=settings.min_depart_date.isoformat())
    enrich_ex_hub_offers(collected, db_tpe_benchmarks=db_tpe_benchmarks)
    for o in collected:
        if o.strategy == "reverse_europe":
            evaluate_eur_reverse_whitelist(o)

    # 4. Internal P10/median anomaly detection & deal evaluation BEFORE inserting into DB
    internal_bug_alerts = evaluate_offers_and_detect_anomalies(collected, db=db)

    # 5. Persist new observations & internal bug alerts
    inserted_offers = db.insert_offers(collected)
    new_internal_bugs = db.upsert_bug_alerts(internal_bug_alerts)

    # Gather fresh combined view for reports & dashboard
    latest_offers = db.get_latest_offers(
        min_depart_date=settings.min_depart_date.isoformat(),
        limit=250,
    )
    recent_bugs = db.get_recent_bug_alerts(limit=30)
    q_after = quota.status()

    # 6. Export 24/7 static Web Dashboard
    dash_path = None
    if export_dashboard:
        dash_path = str(
            export_static_dashboard(
                db=db,
                out_dir=settings.dashboard_out_dir,
                quota_status=q_after,
                min_depart_date=settings.min_depart_date.isoformat(),
            )
        )

    # 7. Discord notifications (instant alert for new internal BUGs + daily summary)
    discord_bug_sent = 0
    discord_digest_sent = 0
    if notify_discord:
        if new_internal_bugs:
            bug_notifier = DiscordNotifier(settings.effective_bug_webhook_url)
            if bug_notifier.enabled:
                sent_bug_ids: List[str] = []
                discord_bug_sent = bug_notifier.send_bug_alerts(
                    new_internal_bugs,
                    dashboard_url=settings.dashboard_public_url,
                    sent_alert_ids_out=sent_bug_ids,
                )
                if sent_bug_ids:
                    db.mark_bug_alerts_notified(sent_bug_ids, channel="discord")

        daily_notifier = DiscordNotifier(settings.discord_webhook_url)
        if daily_notifier.enabled:
            report_offers = collected if collected else latest_offers[:10]
            discord_digest_sent = daily_notifier.send_daily_digest(
                report_offers,
                quota_summary=q_after.to_dict(),
                dashboard_url=settings.dashboard_public_url,
            )
            db.record_notification(
                channel="discord",
                kind="daily_digest",
                item_count=discord_digest_sent,
                success=discord_digest_sent > 0,
            )

    # 8. HTML Email digest
    email_sent = False
    if notify_email and settings.email_enabled:
        emailer = EmailNotifier(
            host=settings.smtp_host,
            port=settings.smtp_port,
            user=settings.smtp_user,
            password=settings.smtp_password,
            recipients=settings.email_to,
        )
        try:
            report_offers = collected if collected else latest_offers[:30]
            emailed_bugs = recent_bugs[:12]
            email_sent = emailer.send_digest(
                offers=report_offers,
                bug_alerts=emailed_bugs,
                quota_summary=q_after.to_dict(),
                dashboard_url=settings.dashboard_public_url,
            )
            if email_sent and emailed_bugs:
                db.mark_bug_alerts_notified([a.alert_id for a in emailed_bugs], channel="email")
            db.record_notification(
                channel="email",
                kind="daily_digest",
                item_count=len(report_offers),
                success=email_sent,
            )
        except Exception as exc:
            logger.error("Email digest failed: %s", exc)
            db.record_notification(
                channel="email",
                kind="daily_digest",
                item_count=0,
                success=False,
                detail=str(exc),
            )

    return {
        "imported_romewatch_rows": imported_legacy,
        "serpapi_tasks_executed": tasks_executed,
        "offers_collected": len(collected),
        "offers_inserted": inserted_offers,
        "internal_bug_alerts": len(new_internal_bugs),
        "discord_bug_sent": discord_bug_sent,
        "discord_digest_sent": discord_digest_sent,
        "email_sent": email_sent,
        "quota": q_after.to_dict(),
        "dashboard_path": dash_path,
    }
