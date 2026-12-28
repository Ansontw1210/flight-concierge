"""Static 24/7 Web Dashboard exporter (`docs/index.html` + `docs/data.json`).

Works in two modes seamlessly:
1. Hosted 24/7 for $0 on GitHub Pages (automatically updated by GitHub Actions).
2. Opened locally directly in any browser (`file:///.../docs/index.html`), because
   initial data is embedded safely as JSON in addition to writing `data.json`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from .config import EUR_REVERSE_ORIGINS, EX_HUB_PROFILES
from .db import FlightDatabase
from .models import (
    CABIN_LABELS_ZH,
    STRATEGY_LABELS_ZH,
    TRACK_LABELS_ZH,
    utc_now_iso,
)
from .quota import QuotaStatus
from .strategies import BR_CI_JX_4LEG_RULES


def _public_url(value: str) -> str:
    try:
        u = urlsplit(value)
        return value if u.scheme in ("http", "https") and u.hostname and not u.username and not u.password else ""
    except ValueError:
        return ""


def build_dashboard_payload(
    *,
    db: FlightDatabase,
    quota_status: Optional[QuotaStatus] = None,
    min_depart_date: str = "2027-03-01",
) -> Dict[str, Any]:
    """Assemble the complete JSON payload consumed by the static web dashboard."""
    offers = db.get_latest_offers(min_depart_date=min_depart_date, limit=500)
    bug_alerts = db.get_recent_bug_alerts(limit=120)
    history = db.get_price_history_series(limit=400)

    eu_econ = [
        o.effective_price_twd
        for o in offers
        if o.region == "europe" and o.cabin == "economy" and o.effective_price_twd > 0
    ]
    eu_prem = [
        o.effective_price_twd
        for o in offers
        if o.region == "europe"
        and o.cabin in ("business", "premium_economy")
        and o.effective_price_twd > 0
    ]
    asia_econ = [
        o.effective_price_twd
        for o in offers
        if o.region == "asia" and o.cabin == "economy" and o.effective_price_twd > 0
    ]

    summary = {
        "generated_at": utc_now_iso(),
        "latest_fare_checked_at": max((o.checked_at for o in offers), default=None),
        "latest_nonlegacy_fare_checked_at": max(
            (o.checked_at for o in offers if o.source != "romewatch_legacy"),
            default=None,
        ),
        "min_depart_date": min_depart_date,
        "total_offers": len(offers),
        "total_deals": sum(1 for o in offers if o.is_deal),
        "total_bug_candidates": sum(1 for o in offers if o.is_bug_candidate),
        "total_external_alerts": len(bug_alerts),
        "total_premium_alerts": sum(1 for a in bug_alerts if a.is_premium),
        "total_cn_tagged": sum(
            1 for o in offers if o.is_chinese_carrier or o.transits_mainland_china
        ),
        "cheapest_eu_economy_twd": min(eu_econ) if eu_econ else None,
        "cheapest_eu_premium_twd": min(eu_prem) if eu_prem else None,
        "cheapest_asia_economy_twd": min(asia_econ) if asia_econ else None,
        "total_db_observations": db.count_offers(),
    }

    return {
        "summary": summary,
        "quota": quota_status.to_dict()
        if quota_status
        else {
            "monthly_limit": 250,
            "daily_limit": 8,
            "monthly_used": 0,
            "daily_used": 0,
            "monthly_remaining": 250,
            "daily_remaining": 8,
            "effective_run_budget": 8,
            "recommended_daily_pace": 8,
        },
        "labels": {
            "cabin": CABIN_LABELS_ZH,
            "strategy": STRATEGY_LABELS_ZH,
            "track": TRACK_LABELS_ZH,
        },
        "reference": {
            "ex_hub_profiles": EX_HUB_PROFILES,
            "br_ci_jx_4leg_rules": BR_CI_JX_4LEG_RULES,
            "eur_reverse_origins": EUR_REVERSE_ORIGINS,
        },
        "offers": [
            {
                **o.to_dict(),
                "comparable_prices": db.get_comparable_prices(o),
                "booking_url": _public_url(o.booking_url),
                "extra_urls": [u for u in o.extra_urls if _public_url(u)],
            }
            for o in offers
        ],
        "bug_alerts": [
            {**a.to_dict(), "url": _public_url(a.url)}
            for a in bug_alerts
        ],
        "history": history,
        "health": db.health_snapshot(),
    }


def _safe_json_for_script_tag(obj: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> tag."""
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_DASHBOARD_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#070B14" />
  <title>台灣機票管家 · Flight Concierge 24/7 智慧票價雷達</title>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2338bdf8'/%3E%3Cstop offset='100%25' stop-color='%236366f1'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='64' height='64' rx='16' fill='url(%23g)'/%3E%3Cpath d='M48 16L14 29l13 5 5 13 16-31zm-19 15l11-9-8 12-3-3z' fill='%23fff'/%3E%3C/svg%3E" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;600;700&family=Noto+Sans+TC:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap" rel="stylesheet" />
  <style>
    :root, [data-theme="dark"] {
      color-scheme: dark;
      --bg: #070b14;
      --bg-glow: radial-gradient(ellipse 80% 45% at 50% -10%, rgba(56, 189, 248, 0.14), transparent 70%),
                 radial-gradient(ellipse 55% 40% at 85% 5%, rgba(99, 102, 241, 0.12), transparent 65%);
      --surface: #0e1525;
      --surface-elev: #131c31;
      --surface-hover: #18233c;
      --surface-glass: rgba(11, 17, 30, 0.8);
      --input-bg: #090f1d;
      --border: rgba(148, 163, 184, 0.14);
      --border-strong: rgba(148, 163, 184, 0.26);
      --text: #f8fafc;
      --text-2: #cbd5e1;
      --muted: #94a3b8;
      --subtle: #64748b;
      --accent: #38bdf8;
      --accent-2: #6366f1;
      --accent-soft: rgba(56, 189, 248, 0.13);
      --accent-border: rgba(56, 189, 248, 0.35);
      --emerald: #10b981;
      --emerald-text: #34d399;
      --emerald-soft: rgba(16, 185, 129, 0.14);
      --rose: #f43f5e;
      --rose-text: #fda4af;
      --rose-soft: rgba(244, 63, 94, 0.15);
      --amber: #f59e0b;
      --amber-text: #fcd34d;
      --amber-soft: rgba(245, 158, 11, 0.15);
      --violet: #a855f7;
      --violet-text: #d8b4fe;
      --violet-soft: rgba(168, 85, 247, 0.16);
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.35);
      --shadow-md: 0 8px 28px -8px rgba(0, 0, 0, 0.55);
      --shadow-lg: 0 22px 55px -15px rgba(0, 0, 0, 0.72);
      --chart-grid: rgba(148, 163, 184, 0.12);
      --chart-bg: #090f1d;
    }

    [data-theme="light"] {
      color-scheme: light;
      --bg: #f3f6fb;
      --bg-glow: radial-gradient(ellipse 80% 40% at 50% -10%, rgba(14, 165, 233, 0.12), transparent 65%),
                 radial-gradient(ellipse 50% 35% at 88% 0%, rgba(99, 102, 241, 0.08), transparent 60%);
      --surface: #ffffff;
      --surface-elev: #f8fafc;
      --surface-hover: #f1f5f9;
      --surface-glass: rgba(255, 255, 255, 0.85);
      --input-bg: #f8fafc;
      --border: rgba(15, 23, 42, 0.09);
      --border-strong: rgba(15, 23, 42, 0.18);
      --text: #0f172a;
      --text-2: #334155;
      --muted: #64748b;
      --subtle: #94a3b8;
      --accent: #0284c7;
      --accent-2: #4f46e5;
      --accent-soft: rgba(2, 132, 199, 0.09);
      --accent-border: rgba(2, 132, 199, 0.28);
      --emerald: #059669;
      --emerald-text: #047857;
      --emerald-soft: rgba(5, 150, 105, 0.1);
      --rose: #e11d48;
      --rose-text: #be123c;
      --rose-soft: rgba(225, 29, 72, 0.1);
      --amber: #d97706;
      --amber-text: #b45309;
      --amber-soft: rgba(217, 119, 6, 0.11);
      --violet: #7c3aed;
      --violet-text: #6d28d9;
      --violet-soft: rgba(124, 58, 237, 0.1);
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
      --shadow-md: 0 8px 24px -6px rgba(15, 23, 42, 0.08), 0 1px 3px rgba(15, 23, 42, 0.04);
      --shadow-lg: 0 22px 50px -12px rgba(15, 23, 42, 0.18);
      --chart-grid: rgba(15, 23, 42, 0.08);
      --chart-bg: #f8fafc;
    }

    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; overflow-x: clip; }
    body {
      margin: 0;
      font-family: "Plus Jakarta Sans", "Noto Sans TC", -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif;
      background-color: var(--bg);
      background-image: var(--bg-glow);
      background-attachment: fixed;
      color: var(--text);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
      min-height: 100vh;
      overflow-x: clip;
    }

    .mono {
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-variant-numeric: tabular-nums;
    }
    .tnum { font-variant-numeric: tabular-nums; }
    a { color: var(--accent); text-decoration: none; }
    a:hover { text-decoration: underline; }
    button { font-family: inherit; }

    /* Top Sticky Navigation */
    .topbar {
      position: sticky;
      top: 0;
      z-index: 50;
      background: var(--surface-glass);
      backdrop-filter: blur(16px);
      -webkit-backdrop-filter: blur(16px);
      border-bottom: 1px solid var(--border);
    }
    .topbar-inner {
      max-width: 1400px;
      margin: 0 auto;
      padding: 12px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 11px;
      flex-shrink: 1;
      min-width: 0;
    }
    .brand-mark {
      width: 36px;
      height: 36px;
      border-radius: 10px;
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      display: grid;
      place-items: center;
      color: #fff;
      box-shadow: 0 4px 14px rgba(56, 189, 248, 0.35);
      flex-shrink: 0;
    }
    .brand-title {
      font-size: 16px;
      font-weight: 800;
      letter-spacing: -0.01em;
      display: flex;
      align-items: center;
      gap: 8px;
      line-height: 1.2;
    }
    .brand-sub {
      font-size: 11px;
      color: var(--muted);
      font-weight: 500;
      letter-spacing: 0.02em;
    }
    .live-pill {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 0.04em;
      background: var(--emerald-soft);
      color: var(--emerald-text);
      border: 1px solid rgba(16, 185, 129, 0.28);
    }
    .live-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--emerald);
      box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7);
      animation: pulse 2.2s infinite;
    }
    @keyframes pulse {
      0% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
      70% { box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }
      100% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
    }

    .nav-tabs {
      display: flex;
      align-items: center;
      gap: 4px;
      padding: 4px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .nav-tabs::-webkit-scrollbar { display: none; }
    .tab-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: transparent;
      color: var(--muted);
      border: 1px solid transparent;
      padding: 7px 13px;
      border-radius: 9px;
      cursor: pointer;
      font-size: 13px;
      font-weight: 600;
      white-space: nowrap;
      transition: all 0.16s ease;
    }
    .tab-btn:hover { color: var(--text); background: var(--surface-hover); }
    .tab-btn.active {
      background: var(--surface);
      color: var(--text);
      border-color: var(--border-strong);
      box-shadow: var(--shadow-sm);
    }
    .tab-count {
      font-size: 11px;
      font-weight: 700;
      padding: 1px 6px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
    }
    .tab-btn.active .tab-count {
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      color: #fff;
    }

    .topbar-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }
    .quota-chip {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px 11px;
      border-radius: 10px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      color: var(--text-2);
      font-size: 12px;
      cursor: pointer;
      transition: border-color 0.15s;
    }
    .quota-chip:hover { border-color: var(--accent-border); }
    .quota-mini-bar {
      display: block;
      width: 44px;
      height: 5px;
      border-radius: 99px;
      background: var(--border-strong);
      overflow: hidden;
    }
    .quota-mini-fill {
      display: block;
      height: 100%;
      background: linear-gradient(90deg, var(--emerald), var(--accent));
      border-radius: 99px;
      transition: width 0.3s;
    }
    .icon-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      height: 36px;
      padding: 0 11px;
      border-radius: 10px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      color: var(--text-2);
      cursor: pointer;
      font-size: 12px;
      font-weight: 600;
      transition: all 0.15s ease;
    }
    .icon-btn:hover {
      border-color: var(--border-strong);
      background: var(--surface-hover);
      color: var(--text);
    }
    .icon-btn.square { width: 36px; padding: 0; }
    .saved-badge {
      background: var(--amber);
      color: #0b0f19;
      font-size: 10px;
      font-weight: 800;
      padding: 1px 6px;
      border-radius: 999px;
      display: none;
    }
    .saved-badge.show { display: inline-block; }

    /* Container & Hero Strip */
    .container {
      max-width: 1400px;
      margin: 0 auto;
      padding: 22px 24px 56px;
    }
    .hero-strip {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-end;
      gap: 14px;
      margin-bottom: 18px;
    }
    .hero-title {
      margin: 0;
      font-size: 24px;
      font-weight: 800;
      letter-spacing: -0.02em;
    }
    .hero-sub {
      margin: 4px 0 0;
      font-size: 13px;
      color: var(--muted);
    }
    .hero-meta {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      font-size: 12px;
      color: var(--muted);
    }
    .meta-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 11px;
      border-radius: 999px;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--text-2);
    }

    /* KPI Bento Grid */
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 24px;
    }
    .kpi-card {
      position: relative;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 15px 16px;
      cursor: pointer;
      text-align: left;
      color: inherit;
      transition: transform 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
      box-shadow: var(--shadow-sm);
      overflow: hidden;
    }
    .kpi-card:hover {
      transform: translateY(-2px);
      border-color: var(--accent-border);
      box-shadow: var(--shadow-md);
    }
    .kpi-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .kpi-label { font-size: 12px; color: var(--muted); font-weight: 600; }
    .kpi-icon {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      display: grid;
      place-items: center;
      flex-shrink: 0;
    }
    .kpi-icon.sky { background: var(--accent-soft); color: var(--accent); }
    .kpi-icon.emerald { background: var(--emerald-soft); color: var(--emerald-text); }
    .kpi-icon.rose { background: var(--rose-soft); color: var(--rose-text); }
    .kpi-icon.amber { background: var(--amber-soft); color: var(--amber-text); }
    .kpi-icon.violet { background: var(--violet-soft); color: var(--violet-text); }
    .kpi-value {
      font-size: 22px;
      font-weight: 800;
      letter-spacing: -0.02em;
      margin-top: 8px;
      line-height: 1.15;
    }
    .kpi-sub { font-size: 11px; color: var(--muted); margin-top: 5px; }

    /* Tab Panels */
    .tab-panel { display: none; animation: fadeIn 0.2s ease; }
    .tab-panel.active { display: block; }
    @keyframes fadeIn {
      from { opacity: 0; transform: translateY(4px); }
      to { opacity: 1; transform: translateY(0); }
    }

    /* Section Headings */
    .section-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 12px;
    }
    .section-title {
      margin: 0;
      font-size: 15px;
      font-weight: 700;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .section-sub { font-size: 12px; color: var(--muted); }

    /* Spotlight Featured Row */
    .spotlight-wrap { margin-bottom: 22px; }
    .spotlight-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 14px;
    }
    .spot-card {
      position: relative;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px 18px;
      box-shadow: var(--shadow-md);
      display: flex;
      flex-direction: column;
      gap: 12px;
      overflow: hidden;
      transition: transform 0.16s ease, border-color 0.16s ease;
    }
    .spot-card::before {
      content: "";
      position: absolute;
      inset: 0 0 auto 0;
      height: 3px;
      background: linear-gradient(90deg, var(--accent), var(--accent-2));
    }
    .spot-card.is-bug::before { background: linear-gradient(90deg, var(--rose), var(--amber)); }
    .spot-card.is-deal::before { background: linear-gradient(90deg, var(--emerald), var(--accent)); }
    .spot-card:hover { transform: translateY(-2px); border-color: var(--accent-border); }
    .spot-tag {
      font-size: 11px;
      font-weight: 700;
      color: var(--accent);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }

    /* Quick Preset Chips */
    .preset-row {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .preset-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 13px;
      border-radius: 999px;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--text-2);
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .preset-chip:hover { border-color: var(--border-strong); background: var(--surface-hover); color: var(--text); }
    .preset-chip.active {
      background: var(--accent-soft);
      border-color: var(--accent-border);
      color: var(--accent);
    }

    /* Filter Bar */
    .filter-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px;
      margin-bottom: 16px;
      box-shadow: var(--shadow-sm);
    }
    .filter-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
    }
    .field label {
      display: block;
      font-size: 11px;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 5px;
      letter-spacing: 0.02em;
    }
    .field select, .field input {
      width: 100%;
      height: 36px;
      padding: 0 11px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--input-bg);
      color: var(--text);
      font-size: 13px;
      font-family: inherit;
      outline: none;
      transition: border-color 0.15s, box-shadow 0.15s;
    }
    .field select:focus, .field input:focus {
      border-color: var(--accent);
      box-shadow: 0 0 0 3px var(--accent-soft);
    }

    /* Toolbar above results */
    .results-toolbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 14px;
    }
    .results-count { font-size: 13px; color: var(--muted); }
    .results-count strong { color: var(--text); }
    .toolbar-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .seg-toggle {
      display: inline-flex;
      padding: 3px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
    }
    .seg-btn {
      border: none;
      background: transparent;
      color: var(--muted);
      padding: 5px 11px;
      border-radius: 7px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }
    .seg-btn.active {
      background: var(--surface-elev);
      color: var(--text);
      box-shadow: var(--shadow-sm);
    }

    /* Badges */
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 3px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      white-space: nowrap;
      line-height: 1.25;
    }
    .b-cn { background: var(--rose-soft); color: var(--rose-text); border: 1px solid rgba(244, 63, 94, 0.42); }
    .b-bug { background: linear-gradient(135deg, #e11d48, #f97316); color: #fff; box-shadow: 0 2px 10px rgba(225, 29, 72, 0.35); }
    .b-deal { background: var(--emerald-soft); color: var(--emerald-text); border: 1px solid rgba(16, 185, 129, 0.36); }
    .b-biz { background: var(--amber-soft); color: var(--amber-text); border: 1px solid rgba(245, 158, 11, 0.4); }
    .b-pe { background: var(--violet-soft); color: var(--violet-text); border: 1px solid rgba(168, 85, 247, 0.38); }
    .b-econ { background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-border); }
    .b-lcc { background: var(--amber-soft); color: var(--amber-text); border: 1px solid rgba(245, 158, 11, 0.35); }
    .b-track { background: var(--surface-elev); color: var(--text-2); border: 1px solid var(--border); }
    .b-save { background: var(--emerald-soft); color: var(--emerald-text); border: 1px solid rgba(16, 185, 129, 0.32); }

    /* Boarding-Pass Flight Deal Cards */
    .deals-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }
    .deal-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px 18px;
      display: flex;
      flex-direction: column;
      gap: 13px;
      box-shadow: var(--shadow-sm);
      transition: transform 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
      position: relative;
    }
    .deal-card:hover {
      transform: translateY(-2px);
      border-color: var(--accent-border);
      box-shadow: var(--shadow-md);
    }
    .deal-card.is-bug { border-color: rgba(244, 63, 94, 0.45); }
    .deal-card.is-cn { border-left: 3px solid var(--rose); }
    .deal-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 10px;
    }
    .deal-badges { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
    .star-btn {
      width: 30px;
      height: 30px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-elev);
      color: var(--muted);
      cursor: pointer;
      display: grid;
      place-items: center;
      flex-shrink: 0;
      transition: all 0.15s;
    }
    .star-btn:hover { color: var(--amber); border-color: rgba(245, 158, 11, 0.4); }
    .star-btn.saved {
      background: var(--amber-soft);
      border-color: rgba(245, 158, 11, 0.5);
      color: var(--amber);
    }

    /* Route Flight Path Schematic */
    .route-box {
      display: flex;
      flex-direction: column;
      gap: 8px;
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
    }
    .leg-row {
      display: grid;
      grid-template-columns: auto 1fr auto;
      align-items: center;
      gap: 12px;
    }
    .airport-end { display: flex; flex-direction: column; }
    .airport-end.right { text-align: right; }
    .iata-code {
      font-size: 20px;
      font-weight: 800;
      letter-spacing: 0.03em;
      line-height: 1.1;
    }
    .city-name { font-size: 11.5px; color: var(--muted); margin-top: 2px; }
    .flight-line {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 3px;
      min-width: 72px;
    }
    .flight-track {
      width: 100%;
      display: flex;
      align-items: center;
      gap: 6px;
      color: var(--accent);
    }
    .flight-track::before, .flight-track::after {
      content: "";
      flex: 1;
      height: 1px;
      border-top: 1.5px dashed var(--border-strong);
    }
    .flight-meta-mini { font-size: 10.5px; color: var(--muted); white-space: nowrap; }
    .return-leg-strip {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding-top: 8px;
      border-top: 1px dashed var(--border);
      font-size: 12px;
      color: var(--text-2);
    }

    .deal-meta-grid {
      display: flex;
      flex-wrap: wrap;
      gap: 8px 16px;
      font-size: 12.5px;
      color: var(--text-2);
    }
    .meta-item {
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }
    .meta-item svg { color: var(--muted); flex-shrink: 0; }

    .deal-footer {
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      gap: 12px;
      padding-top: 10px;
      border-top: 1px solid var(--border);
      margin-top: auto;
    }
    .price-block { display: flex; flex-direction: column; }
    .price-main {
      font-size: 23px;
      font-weight: 800;
      letter-spacing: -0.02em;
      line-height: 1.1;
    }
    .price-main.is-bug { color: var(--rose-text); }
    .price-main.is-deal { color: var(--emerald-text); }
    .price-sub { font-size: 11px; color: var(--muted); margin-top: 3px; }
    .deal-actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }

    /* Buttons */
    .btn-primary {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: 10px;
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      color: #fff !important;
      border: none;
      font-size: 12.5px;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
      text-decoration: none !important;
      box-shadow: 0 4px 14px rgba(56, 189, 248, 0.25);
      transition: transform 0.14s ease, filter 0.14s ease;
    }
    .btn-primary:hover { filter: brightness(1.08); transform: translateY(-1px); }
    .btn-ghost {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 5px;
      padding: 8px 12px;
      border-radius: 10px;
      background: var(--surface-elev);
      color: var(--text-2);
      border: 1px solid var(--border);
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: all 0.14s ease;
    }
    .btn-ghost:hover { border-color: var(--border-strong); color: var(--text); background: var(--surface-hover); }

    /* Pro Table View */
    .table-wrap {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      overflow-x: auto;
      box-shadow: var(--shadow-sm);
    }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th {
      text-align: left;
      padding: 12px 14px;
      background: var(--surface-elev);
      color: var(--muted);
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: 0.03em;
      white-space: nowrap;
      border-bottom: 1px solid var(--border);
    }
    td {
      padding: 13px 14px;
      border-bottom: 1px solid var(--border);
      vertical-align: middle;
    }
    tbody tr:last-child td { border-bottom: none; }
    tbody tr:hover { background: var(--surface-hover); }

    /* Generic Card */
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px 20px;
      box-shadow: var(--shadow-sm);
    }
    .card h3 { margin: 0 0 8px; font-size: 16px; font-weight: 700; }
    .card-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(310px, 1fr));
      gap: 14px;
    }

    /* Radar Intelligence Feed */
    .radar-sources {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      padding: 12px 16px;
      border-radius: 14px;
      background: var(--surface);
      border: 1px solid var(--border);
      margin-bottom: 14px;
      font-size: 12px;
      color: var(--muted);
    }
    .source-pill {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      color: var(--text-2);
      font-weight: 600;
    }
    .alert-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-left: 4px solid var(--accent);
      border-radius: 14px;
      padding: 16px 18px;
      margin-bottom: 12px;
      box-shadow: var(--shadow-sm);
      transition: transform 0.15s, border-color 0.15s;
    }
    .alert-card:hover { transform: translateY(-1px); border-color: var(--border-strong); }
    .alert-card.bug { border-left-color: var(--rose); }
    .alert-card.prem { border-left-color: var(--amber); }
    .score-meter {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 11px;
      color: var(--muted);
    }
    .score-bar { display: inline-block; width: 48px; height: 5px; border-radius: 99px; background: var(--border-strong); overflow: hidden; }
    .score-fill { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--emerald)); }

    /* Ex-Hub Visual Flow & Cards */
    .flow-diagram {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      padding: 14px 16px;
      border-radius: 14px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      margin-bottom: 14px;
    }
    .flow-step {
      display: flex;
      flex-direction: column;
      padding: 8px 12px;
      border-radius: 10px;
      background: var(--surface);
      border: 1px solid var(--border);
      min-width: 128px;
    }
    .flow-step .step-k { font-size: 10.5px; color: var(--accent); font-weight: 700; }
    .flow-step .step-v { font-size: 13px; font-weight: 700; margin-top: 2px; }
    .flow-arrow { color: var(--muted); font-weight: 700; }
    .hub-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .hub-card:hover { border-color: var(--accent-border); transform: translateY(-2px); box-shadow: var(--shadow-md); }
    .hub-card.selected { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }

    /* Reverse Nested Dual-Trip Visualizer */
    .two-col {
      display: grid;
      grid-template-columns: 1.25fr 0.95fr;
      gap: 16px;
      align-items: start;
    }
    .calc-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
      margin: 14px 0;
    }
    .timeline-box {
      padding: 14px 16px;
      border-radius: 12px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      margin-top: 12px;
    }
    .tl-row {
      display: grid;
      grid-template-columns: 88px 1fr;
      align-items: center;
      gap: 10px;
      margin-top: 8px;
    }
    .tl-label { font-size: 11.5px; font-weight: 700; color: var(--text-2); }
    .tl-bar {
      padding: 7px 11px;
      border-radius: 8px;
      font-size: 12px;
      font-weight: 600;
      display: flex;
      justify-content: space-between;
      gap: 8px;
    }
    .tl-bar.ticket-a {
      background: var(--accent-soft);
      border: 1px solid var(--accent-border);
      color: var(--accent);
    }
    .tl-bar.ticket-b {
      margin: 0 12%;
      background: var(--violet-soft);
      border: 1px solid rgba(168, 85, 247, 0.4);
      color: var(--violet-text);
    }
    .verdict-card {
      border-radius: 14px;
      padding: 16px 18px;
      background: var(--emerald-soft);
      border: 1px solid rgba(16, 185, 129, 0.35);
      margin-top: 14px;
    }
    .verdict-card.negative {
      background: var(--rose-soft);
      border-color: rgba(244, 63, 94, 0.35);
    }

    /* History Chart & Interactive Tooltip */
    .chart-shell {
      position: relative;
      width: 100%;
      overflow: hidden;
      border-radius: 14px;
      background: var(--chart-bg);
      border: 1px solid var(--border);
      padding: 12px;
    }
    .chart-stats {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }
    .mini-stat {
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
    }
    .mini-stat .k { font-size: 11px; color: var(--muted); font-weight: 600; }
    .mini-stat .v { font-size: 18px; font-weight: 800; margin-top: 3px; }
    .chart-tooltip {
      position: absolute;
      pointer-events: none;
      background: var(--surface);
      border: 1px solid var(--border-strong);
      border-radius: 10px;
      padding: 9px 12px;
      font-size: 12px;
      box-shadow: var(--shadow-lg);
      opacity: 0;
      transform: translate(-50%, -115%);
      transition: opacity 0.12s ease;
      z-index: 10;
      min-width: 155px;
    }
    .chart-tooltip.show { opacity: 1; }

    /* Empty State & Pagination */
    .empty-state {
      text-align: center;
      padding: 48px 20px;
      background: var(--surface);
      border: 1px dashed var(--border-strong);
      border-radius: 16px;
      color: var(--muted);
    }
    .empty-icon {
      width: 48px;
      height: 48px;
      border-radius: 14px;
      background: var(--surface-elev);
      border: 1px solid var(--border);
      display: inline-grid;
      place-items: center;
      color: var(--accent);
      margin-bottom: 12px;
    }
    .empty-title { font-size: 15px; font-weight: 700; color: var(--text); margin-bottom: 6px; }
    .load-more-wrap {
      display: flex;
      justify-content: center;
      gap: 10px;
      margin-top: 18px;
    }

    /* Modal & Shortlist Drawer */
    .backdrop {
      position: fixed;
      inset: 0;
      background: rgba(2, 6, 23, 0.68);
      backdrop-filter: blur(6px);
      z-index: 90;
      display: none;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }
    .backdrop.open { display: flex; }
    .modal {
      width: 100%;
      max-width: 620px;
      max-height: 88vh;
      overflow-y: auto;
      background: var(--surface);
      border: 1px solid var(--border-strong);
      border-radius: 18px;
      padding: 22px 24px;
      box-shadow: var(--shadow-lg);
    }
    .modal-stats-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 14px;
      font-size: 13px;
    }
    .drawer-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(2, 6, 23, 0.55);
      backdrop-filter: blur(4px);
      z-index: 85;
      display: none;
      justify-content: flex-end;
    }
    .drawer-backdrop.open { display: flex; }
    .drawer {
      width: 100%;
      max-width: 420px;
      height: 100%;
      background: var(--surface);
      border-left: 1px solid var(--border-strong);
      padding: 20px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      overflow-y: auto;
      box-shadow: var(--shadow-lg);
    }

    /* Toast */
    .toast {
      position: fixed;
      right: 22px;
      bottom: 22px;
      z-index: 99;
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border-strong);
      border-radius: 12px;
      padding: 11px 16px;
      font-size: 13px;
      font-weight: 600;
      box-shadow: var(--shadow-lg);
      opacity: 0;
      transform: translateY(10px);
      pointer-events: none;
      transition: all 0.2s ease;
    }
    .toast.show { opacity: 1; transform: translateY(0); }

    footer {
      border-top: 1px solid var(--border);
      margin-top: 44px;
      padding: 24px 0 12px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      font-size: 12px;
      color: var(--muted);
    }

    /* Responsive Breakpoints */
    @media (max-width: 1180px) {
      .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
      .spotlight-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .topbar-inner { flex-wrap: wrap; }
      .nav-tabs { order: 3; width: 100%; }
    }
    @media (max-width: 860px) {
      .deals-grid, .spotlight-grid, .two-col { grid-template-columns: 1fr; }
      .filter-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .chart-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .container { padding: 16px 14px 48px; }
      .topbar-inner { padding: 10px 14px; }
    }
    @media (max-width: 560px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .kpi-card { padding: 12px; }
      .kpi-value { font-size: 18px; }
      .filter-grid, .calc-grid, .modal-stats-grid { grid-template-columns: 1fr; }
      .topbar-inner { gap: 8px; }
      .brand-mark { width: 32px; height: 32px; }
      .brand-title { font-size: 14.5px; gap: 6px; }
      .quota-chip { padding: 5px 8px; gap: 6px; }
      .quota-chip .quota-text-long, .quota-chip .quota-mini-bar { display: none; }
      .saved-btn-label { display: none; }
      .brand-sub { display: none; }
      .tl-bar.ticket-b { margin: 0 4%; }
    }
  </style>
</head>
<body>
  <!-- Sticky Product Navbar -->
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>
          </svg>
        </div>
        <div>
          <div class="brand-title">
            台灣機票管家
            <span class="live-pill"><span class="live-dot"></span>24/7 LIVE</span>
          </div>
          <div class="brand-sub">Flight Concierge · 歐洲 / 亞洲 / 外站 / 相反 / 商務豪經 / BUG</div>
        </div>
      </div>

      <nav class="nav-tabs" role="tablist" aria-label="主要功能導覽">
        <button class="tab-btn active" data-tab="deals" role="tab" aria-selected="true">
          票價探索 <span class="tab-count tnum" id="tc-deals">0</span>
        </button>
        <button class="tab-btn" data-tab="radar" role="tab" aria-selected="false">
          BUG / 商務雷達 <span class="tab-count tnum" id="tc-radar">0</span>
        </button>
        <button class="tab-btn" data-tab="exhub" role="tab" aria-selected="false">
          外站 &amp; 4段票 <span class="tab-count tnum" id="tc-exhub">0</span>
        </button>
        <button class="tab-btn" data-tab="reverse" role="tab" aria-selected="false">
          相反雙趟計算
        </button>
        <button class="tab-btn" data-tab="history" role="tab" aria-selected="false">
          歷史走勢
        </button>
      </nav>

      <div class="topbar-actions">
        <button class="quota-chip" id="quota-trigger" title="檢視 SerpAPI 本機預算">
          <span class="quota-text-long">配額</span>
          <strong class="mono" id="quota-short">-/-</strong>
          <span class="quota-mini-bar"><span class="quota-mini-fill" id="quota-bar-fill" style="width:0%"></span></span>
        </button>
        <button class="icon-btn" id="open-saved-btn" title="我的收藏清單" aria-label="我的收藏清單">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
          <span class="saved-btn-label">收藏</span>
          <span class="saved-badge tnum" id="saved-count-badge">0</span>
        </button>
        <button class="icon-btn square" id="theme-toggle" title="切換深色 / 淺色主題" aria-label="切換深色或淺色主題">
          <svg id="theme-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>
        </button>
      </div>
    </div>
  </header>

  <main class="container">
    <!-- Hero Command Strip -->
    <section class="hero-strip">
      <div>
        <h1 class="hero-title">全自動機票行情與異常低價中控台</h1>
        <p class="hero-sub">
          監控 <strong id="hero-min-date">2027-03-01</strong> 起全範圍（0–6 個月 &amp; 6–11 個月）· 接受陸籍航空並以 🇨🇳 清楚標示 · 同步盯緊商務艙／豪經艙／BUG 票
        </p>
      </div>
      <div class="hero-meta">
        <span class="meta-pill">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          更新：<strong id="hero-updated">-</strong>
        </span>
        <button class="icon-btn" id="refresh-data-btn" title="重新載入最新 data.json">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
          同步最新
        </button>
      </div>
    </section>

    <!-- 6 Interactive KPI Bento Cards -->
    <section class="kpi-grid" id="kpi-grid" aria-label="關鍵票價指標"></section>

    <!-- TAB 1: DEALS EXPLORER -->
    <details class="filter-card" style="margin:14px 0">
      <summary id="health-title" style="cursor:pointer;font-weight:700">資料來源</summary>
      <div id="health-list" style="line-height:1.9;overflow-wrap:anywhere;font-size:13px"></div>
    </details>
    <section id="tab-deals" class="tab-panel active">
      <div id="spotlight-wrap" class="spotlight-wrap"></div>

      <!-- Quick Filter Presets -->
      <div class="preset-row" id="preset-row" role="group" aria-label="快速篩選">
        <button class="preset-chip active" data-preset="all">✨ 全部報價</button>
        <button class="preset-chip" data-preset="deals">🔥 BUG / 達入手價</button>
        <button class="preset-chip" data-preset="eu">🇪🇺 歐洲航線</button>
        <button class="preset-chip" data-preset="asia">🌏 亞洲便宜</button>
        <button class="preset-chip" data-preset="exhub">🛫 外站出發</button>
        <button class="preset-chip" data-preset="premium">💼 商務 / 豪經</button>
        <button class="preset-chip" data-preset="no_cn">🚫 排除陸籍</button>
        <button class="preset-chip" data-preset="saved">⭐ 我的收藏</button>
      </div>

      <!-- Advanced Filter Panel -->
      <div class="filter-card">
        <div class="filter-grid">
          <div class="field">
            <label for="f-query">搜尋航線 / 城市 / 航司</label>
            <input id="f-query" type="text" placeholder="FCO, 米蘭, HKG, EVA..." />
          </div>
          <div class="field">
            <label for="f-strategy">策略類型</label>
            <select id="f-strategy"><option value="">全部策略</option></select>
          </div>
          <div class="field">
            <label for="f-cabin">艙等</label>
            <select id="f-cabin">
              <option value="">全部艙等</option>
              <option value="economy">經濟艙</option>
              <option value="premium_economy">豪經艙</option>
              <option value="business">商務艙</option>
              <option value="first">頭等艙</option>
            </select>
          </div>
          <div class="field">
            <label for="f-cn">🇨🇳 陸籍航空篩選</label>
            <select id="f-cn">
              <option value="all">接受陸籍（清楚標示 🇨🇳）</option>
              <option value="exclude">僅看非陸籍航空</option>
              <option value="only">僅看陸籍／中國轉機</option>
            </select>
          </div>
          <div class="field">
            <label for="f-region">區域</label>
            <select id="f-region">
              <option value="">全部區域</option>
              <option value="europe">歐洲</option>
              <option value="asia">亞洲</option>
              <option value="other">其他</option>
            </select>
          </div>
          <div class="field">
            <label for="f-route">航線</label>
            <select id="f-route"><option value="">全部航線</option></select>
          </div>
          <div class="field">
            <label for="f-month">出發月份（2027-03 起）</label>
            <select id="f-month"><option value="">全部月份</option></select>
          </div>
          <div class="field">
            <label for="f-maxprice">最高預算 (TWD)</label>
            <input id="f-maxprice" type="number" min="0" step="1000" placeholder="例如 30000" />
          </div>
          <div class="field">
            <label for="f-sort">排序方式</label>
            <select id="f-sort">
              <option value="effective_asc">有效總價（低 → 高）</option>
              <option value="depart_asc">出發日期（近 → 遠）</option>
              <option value="bug_first">BUG / 達標優先</option>
              <option value="days_asc">行程天數（短 → 長）</option>
            </select>
          </div>
        </div>
      </div>

      <details class="filter-card" style="margin-top:12px">
        <summary style="cursor:pointer;font-weight:700">出發日最低價月曆 · TWD</summary>
        <div id="fare-calendar" style="overflow:auto;max-height:420px"></div>
      </details>
      <div class="results-toolbar">
        <div class="results-count" id="deals-count">載入中...</div>
        <div class="toolbar-right">
          <button class="btn-ghost" id="reset-filters-btn" style="padding:6px 11px;font-size:12px;">重設篩選</button>
          <div class="seg-toggle" role="group" aria-label="檢視模式">
            <button class="seg-btn active" id="view-cards-btn" data-view="cards">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
              卡片
            </button>
            <button class="seg-btn" id="view-table-btn" data-view="table">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>
              列表
            </button>
          </div>
        </div>
      </div>

      <div id="deals-container"></div>
      <div id="deals-pagination" class="load-more-wrap"></div>
    </section>

    <!-- TAB 2: BUG & PREMIUM RADAR -->
    <section id="tab-radar" class="tab-panel">
      <div class="radar-sources">
        <span class="live-pill"><span class="live-dot"></span>每 15 分鐘自動巡檢 · 0 API 配額</span>
        <span>監控來源：</span>
        <span class="source-pill">FlyerTalk 372 (經濟/BUG)</span>
        <span class="source-pill">FlyerTalk 740 (商務/頭等)</span>
        <span class="source-pill">Secret Flying</span>
        <span class="source-pill">Travel-Dealz</span>
        <span class="source-pill">PTT Aviation &amp; Points</span>
      </div>

      <div class="filter-card">
        <div class="filter-grid">
          <div class="field">
            <label for="r-query">關鍵字搜尋</label>
            <input id="r-query" type="text" placeholder="Business, FCO, EVA, Error..." />
          </div>
          <div class="field">
            <label for="r-cabin">雷達艙等篩選</label>
            <select id="r-cabin">
              <option value="">全部艙等</option>
              <option value="business">💼 商務艙</option>
              <option value="premium_economy">✨ 豪經艙</option>
              <option value="first">👑 頭等艙</option>
              <option value="economy">經濟艙 / BUG</option>
            </select>
          </div>
          <div class="field">
            <label for="r-onlybug">情報類型</label>
            <select id="r-onlybug">
              <option value="all">全部情報（BUG + 商務/豪經）</option>
              <option value="bug">僅顯示 🔥 BUG / 異常低價</option>
              <option value="premium">僅顯示 💼 商務 / 豪經 / 頭等</option>
            </select>
          </div>
          <div class="field">
            <label for="r-cn">陸籍篩選</label>
            <select id="r-cn">
              <option value="all">全部（清楚標示陸籍 🇨🇳）</option>
              <option value="exclude">僅看非陸籍</option>
            </select>
          </div>
        </div>
      </div>

      <div id="radar-list"></div>
    </section>

    <!-- TAB 3: EX-HUB & 4-LEG RULES -->
    <section id="tab-exhub" class="tab-panel">
      <div class="card" style="margin-bottom:18px;">
        <div class="section-head" style="margin-bottom:10px;">
          <h3 style="margin:0;">🛫 BR 長榮 / CI 華航 / JX 星宇外站 4 段中停台北攻略</h3>
          <span class="badge b-biz">開票必讀規則</span>
        </div>
        <div class="flow-diagram" aria-label="外站4段中停台北結構示意">
          <div class="flow-step"><span class="step-k">接駁單程</span><span class="step-v mono">TPE → 外站</span></div>
          <span class="flow-arrow">→</span>
          <div class="flow-step"><span class="step-k">第 1 段</span><span class="step-v mono">外站 → TPE (中停)</span></div>
          <span class="flow-arrow">→</span>
          <div class="flow-step"><span class="step-k">第 2 段</span><span class="step-v mono">TPE → 歐洲</span></div>
          <span class="flow-arrow">→</span>
          <div class="flow-step"><span class="step-k">第 3 段</span><span class="step-v mono">歐洲 → TPE</span></div>
          <span class="flow-arrow">→</span>
          <div class="flow-step"><span class="step-k">第 4 段</span><span class="step-v mono">TPE → 外站</span></div>
        </div>
        <div id="exhub-rules-list" style="display:grid;gap:8px;"></div>
      </div>

      <div class="section-head">
        <div>
          <h2 class="section-title">熱門外站接駁成本矩陣</h2>
          <div class="section-sub">點擊任一外站卡片，可即時篩選下方該外站報價</div>
        </div>
        <button class="btn-ghost" id="exhub-clear-hub" style="display:none;padding:6px 11px;font-size:12px;">顯示全部外站</button>
      </div>
      <div class="card-grid" id="exhub-profiles-grid" style="margin-bottom:22px;"></div>

      <div class="section-head">
        <h2 class="section-title" id="exhub-offers-title">最新外站報價（已自動加計接駁成本）</h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>外站行程 / 標籤</th>
              <th>日期</th>
              <th>主票 / 接駁拆解</th>
              <th style="text-align:right;">合計（不含宿）</th>
              <th style="text-align:center;">操作</th>
            </tr>
          </thead>
          <tbody id="exhub-tbody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 4: REVERSE DUAL-TRIP CALCULATOR -->
    <section id="tab-reverse" class="tab-panel">
      <div class="two-col">
        <div class="card">
          <div class="section-head" style="margin-bottom:6px;">
            <h3 style="margin:0;">🔁 相反機票雙趟計算機</h3>
            <span class="badge b-econ">嵌套拆票省錢術</span>
          </div>
          <div style="font-size:12.5px;color:var(--muted);margin-bottom:12px;">
            原理：以「票 A 長效母票 (TPE↔HUB)」包住「票 B 反向子票 (HUB↔TPE)」，把兩趟出國組合成更低均價。
          </div>

          <div class="preset-row" id="reverse-presets" style="margin-bottom:10px;">
            <span style="font-size:11.5px;color:var(--muted);font-weight:600;">快速範本：</span>
            <button class="preset-chip" data-rp="NRT,11500,7800,11800">🇯🇵 東京 NRT</button>
            <button class="preset-chip" data-rp="ICN,8900,5600,9200">🇰🇷 首爾 ICN</button>
            <button class="preset-chip" data-rp="BKK,9800,6400,10200">🇹🇭 曼谷 BKK</button>
            <button class="preset-chip" data-rp="CDG,32000,21500,31500">🇫🇷 巴黎 CDG</button>
          </div>

          <div class="calc-grid">
            <div class="field">
              <label for="c-hub">目的地 / 外站機場代碼</label>
              <input id="c-hub" value="NRT" class="mono" />
            </div>
            <div class="field">
              <label for="c-std">一般台北直購單趟來回基準 (TWD)</label>
              <input id="c-std" type="number" min="0" value="11800" step="500" class="mono" />
            </div>
            <div class="field">
              <label for="c-anchor">票 A：長效母票 TPE↔HUB (TWD)</label>
              <input id="c-anchor" type="number" min="0" value="11500" step="500" class="mono" />
            </div>
            <div class="field">
              <label for="c-rev">票 B：反向子票 HUB↔TPE (TWD)</label>
              <input id="c-rev" type="number" min="0" value="7800" step="500" class="mono" />
            </div>
            <div class="field">
              <label for="c-d1">第一趟去程（票 A 去）</label>
              <input id="c-d1" type="date" value="2027-04-01" />
            </div>
            <div class="field">
              <label for="c-d2">第一趟回程（票 B 去）</label>
              <input id="c-d2" type="date" value="2027-04-06" />
            </div>
            <div class="field">
              <label for="c-d3">第二趟去程（票 B 回）</label>
              <input id="c-d3" type="date" value="2027-06-10" />
            </div>
            <div class="field">
              <label for="c-d4">第二趟回程（票 A 回）</label>
              <input id="c-d4" type="date" value="2027-06-15" />
            </div>
          </div>

          <div class="timeline-box" id="nested-timeline"></div>
          <div id="calc-output"></div>
        </div>

        <div class="card">
          <h3 style="margin-bottom:6px;">🇪🇺 歐洲出發反向白名單 (EUR → TPE → EUR)</h3>
          <div style="font-size:12.5px;color:var(--muted);margin-bottom:14px;">
            以下歐洲城市出發往台北之商務艙／豪經艙／經濟艙常較台北出發便宜 25%–50%，系統會自動排程輪巡：
          </div>
          <div id="eur-whitelist-badges" style="display:flex;flex-wrap:wrap;gap:7px;"></div>
          <div style="margin-top:18px;padding-top:16px;border-top:1px solid var(--border);" id="reverse-offers-mini"></div>
        </div>
      </div>
    </section>

    <!-- TAB 5: PRICE HISTORY ANALYTICS -->
    <section id="tab-history" class="tab-panel">
      <div class="card">
        <div class="section-head" style="margin-bottom:14px;">
          <div>
            <h3 style="margin:0;">📈 歷史最低有效票價走勢</h3>
            <div class="section-sub">整合每日掃描與 RomeWatch 歷史基準，滑鼠移至資料點可檢視精確行情</div>
          </div>
          <div class="field" style="min-width:240px;">
            <select id="h-route" aria-label="選擇航線"></select>
          </div>
        </div>
        <div class="chart-stats" id="history-stats"></div>
        <div class="chart-shell" id="history-chart-shell">
          <div id="history-chart"></div>
          <div class="chart-tooltip" id="chart-tooltip"></div>
        </div>
      </div>
    </section>

    <footer>
      <div>
        <strong>台灣機票管家 · Flight Concierge</strong> · 24/7 自動產出 · 更新於 <span id="gen-time" class="mono">-</span>
      </div>
      <div>
        Discord Webhook 免費無月上限（內建退避）· SerpAPI 250 次/月智慧配額控管 · 🇨🇳 陸籍清楚標示
      </div>
    </footer>
  </main>

  <!-- Offer Detail / Quota Modal -->
  <div class="backdrop" id="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="modal-title">
    <div class="modal">
      <div class="section-head" style="margin-bottom:14px;">
        <h3 id="modal-title" style="margin:0;font-size:17px;">詳情</h3>
        <button class="icon-btn square" id="modal-close" aria-label="關閉視窗">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      </div>
      <div id="modal-body"></div>
    </div>
  </div>

  <!-- Saved Shortlist Slide-Over Drawer -->
  <div class="drawer-backdrop" id="drawer-backdrop" role="dialog" aria-modal="true" aria-label="我的收藏清單">
    <div class="drawer">
      <div class="section-head" style="margin-bottom:0;">
        <h3 style="margin:0;font-size:17px;">⭐ 我的收藏清單</h3>
        <div style="display:flex;gap:6px;">
          <button class="btn-ghost" id="clear-saved-btn" style="padding:5px 10px;font-size:11.5px;">清空</button>
          <button class="icon-btn square" id="drawer-close" aria-label="關閉收藏清單">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
          </button>
        </div>
      </div>
      <div style="font-size:12px;color:var(--muted);">收藏資料保存在您的瀏覽器本機，方便跨策略比價。</div>
      <div id="saved-drawer-list" style="display:flex;flex-direction:column;gap:10px;flex:1;"></div>
    </div>
  </div>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>

  <script id="embedded-data" type="application/json">__EMBEDDED_JSON__</script>
  <script>
  (function() {
    'use strict';

    const AIRPORT_ZH = {
      TPE: '台北桃園', TSA: '台北松山', KHH: '高雄', RMQ: '台中',
      FCO: '羅馬', MXP: '米蘭', VCE: '威尼斯', NAP: '拿坡里', FLR: '佛羅倫斯', BLQ: '波隆那',
      CDG: '巴黎戴高樂', ORY: '巴黎奧利', NCE: '尼斯', LYS: '里昂', MRS: '馬賽',
      LHR: '倫敦希斯洛', LGW: '倫敦蓋威克', EDI: '愛丁堡', MAN: '曼徹斯特',
      AMS: '阿姆斯特丹', FRA: '法蘭克福', MUC: '慕尼黑', BER: '柏林', DUS: '杜塞道夫', HAM: '漢堡',
      VIE: '維也納', ZRH: '蘇黎世', GVA: '日內瓦', PRG: '布拉格', BUD: '布達佩斯', WAW: '華沙',
      BCN: '巴塞隆納', MAD: '馬德里', LIS: '里斯本', OPO: '波爾圖', ATH: '雅典', IST: '伊斯坦堡',
      ARN: '斯德哥爾摩', OSL: '奧斯陸', CPH: '哥本哈根', HEL: '赫爾辛基', DUB: '都柏林', BRU: '布魯塞爾',
      NRT: '東京成田', HND: '東京羽田', KIX: '大阪關西', FUK: '福岡', CTS: '札幌新千歲', OKA: '沖繩那霸', NGO: '名古屋',
      ICN: '首爾仁川', GMP: '首爾金浦', PUS: '釜山', CJU: '濟州',
      HKG: '香港', MFM: '澳門',
      BKK: '曼谷蘇凡納布', DMK: '曼谷廊曼', CNX: '清邁', HKT: '普吉島',
      SIN: '新加坡', KUL: '吉隆坡', PEN: '檳城', DPS: '峇里島', CGK: '雅加達',
      SGN: '胡志明市', HAN: '河內', DAD: '峴港', MNL: '馬尼拉', CEB: '宿霧',
      PVG: '上海浦東', SHA: '上海虹橋', PEK: '北京首都', PKX: '北京大興', CAN: '廣州', SZX: '深圳',
      CTU: '成都雙流', TFU: '成都天府', XMN: '廈門', FOC: '福州', HGH: '杭州', CKG: '重慶', WUH: '武漢',
      DXB: '杜拜', DOH: '杜哈', AUH: '阿布達比'
    };

    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
    const fmt = (n) => (n == null || n === '' || isNaN(Number(n))) ? '—' : 'NT$' + Number(n).toLocaleString('zh-TW');
    const safeUrl = (u) => {
      if (!u) return '';
      try {
        const parsed = new URL(String(u));
        return (parsed.protocol === 'https:' || parsed.protocol === 'http:') ? parsed.href : '';
      } catch (_) {
        return '';
      }
    };
    const cityOf = (code) => AIRPORT_ZH[(code || '').toUpperCase()] || '';
    const offerKey = (o) => [
      o.origin, o.destination, o.outbound_route, o.inbound_route,
      o.depart_date, o.return_date, o.strategy, o.cabin,
      (o.airline_codes || []).join(','), o.effective_price_twd
    ].join('|');
    const PLANE_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" style="transform:rotate(90deg);flex-shrink:0;" aria-hidden="true"><path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"/></svg>';

    let DATA = JSON.parse(document.getElementById('embedded-data').textContent);
    let STATE = {
      activeTab: 'deals',
      preset: 'all',
      viewMode: 'cards',
      visibleLimit: 24,
      selectedExHub: '',
      savedKeys: new Set()
    };

    try {
      const savedRaw = localStorage.getItem('fc_saved_v1');
      if (savedRaw) {
        const parsedSaved = JSON.parse(savedRaw);
        if (Array.isArray(parsedSaved)) STATE.savedKeys = new Set(parsedSaved);
      }
      const savedView = localStorage.getItem('fc_view_v1');
      if (savedView === 'cards' || savedView === 'table') STATE.viewMode = savedView;
      const savedTheme = localStorage.getItem('fc_theme_v1');
      if (savedTheme === 'light' || savedTheme === 'dark') {
        document.documentElement.setAttribute('data-theme', savedTheme);
      }
    } catch (_) {}

    function persistSaved() {
      try { localStorage.setItem('fc_saved_v1', JSON.stringify(Array.from(STATE.savedKeys))); } catch (_) {}
      updateSavedBadge();
    }

    let toastTimer = null;
    function showToast(msg) {
      const el = document.getElementById('toast');
      el.textContent = msg;
      el.classList.add('show');
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => el.classList.remove('show'), 2300);
    }

    function formatTaiwanTime(iso) {
      if (!iso) return '—';
      const d = new Date(iso);
      if (isNaN(d.getTime())) return iso;
      try {
        return new Intl.DateTimeFormat('zh-TW', {
          timeZone: 'Asia/Taipei',
          year: 'numeric', month: '2-digit', day: '2-digit',
          hour: '2-digit', minute: '2-digit', hour12: false
        }).format(d) + ' TST';
      } catch (_) {
        return iso.replace('T', ' ').slice(0, 16);
      }
    }

    function cabinBadge(c) {
      const label = (DATA.labels && DATA.labels.cabin && DATA.labels.cabin[c]) || c;
      const cls = (c === 'business' || c === 'first') ? 'b-biz' : (c === 'premium_economy' ? 'b-pe' : 'b-econ');
      return `<span class="badge ${cls}">${esc(label)}</span>`;
    }

    function parseLeg(routeStr, fallbackOrigin, fallbackDest) {
      if (routeStr && routeStr.includes('-')) {
        const segs = routeStr.split('/').map(s => s.trim()).filter(Boolean);
        if (segs.length >= 1) {
          const firstParts = segs[0].split('-').map(s => s.trim()).filter(Boolean);
          const lastParts = segs[segs.length - 1].split('-').map(s => s.trim()).filter(Boolean);
          if (firstParts.length >= 2 && lastParts.length >= 2) {
            return [firstParts[0].toUpperCase(), lastParts[lastParts.length - 1].toUpperCase()];
          }
        }
      }
      return [(fallbackOrigin || 'TPE').toUpperCase(), (fallbackDest || '').toUpperCase()];
    }

    function syncThemeIcon() {
      const isLight = document.documentElement.getAttribute('data-theme') === 'light';
      const metaTheme = document.querySelector('meta[name="theme-color"]');
      if (metaTheme) metaTheme.setAttribute('content', isLight ? '#f3f6fb' : '#070B14');
      const icon = document.getElementById('theme-icon');
      icon.innerHTML = isLight
        ? '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
        : '<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>';
    }

    function switchTab(tabName) {
      STATE.activeTab = tabName;
      document.querySelectorAll('.tab-btn').forEach(b => {
        const on = b.dataset.tab === tabName;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      document.querySelectorAll('.tab-panel').forEach(p => {
        p.classList.toggle('active', p.id === 'tab-' + tabName);
      });
    }

    function updateSavedBadge() {
      const offers = DATA.offers || [];
      const existing = offers.filter(o => savedMatch(offerKey(o)));
      const badge = document.getElementById('saved-count-badge');
      badge.textContent = existing.length;
      badge.classList.toggle('show', existing.length > 0);
    }

    function renderHeaderAndKPI() {
      const s = DATA.summary || {};
      const q = DATA.quota || {};
      const remPct = q.monthly_limit ? Math.max(0, Math.min(100, Math.round(((q.monthly_remaining ?? 0) / q.monthly_limit) * 100))) : 0;

      document.getElementById('quota-short').textContent = `${q.monthly_remaining ?? 0}/${q.monthly_limit ?? 250}`;
      document.getElementById('quota-bar-fill').style.width = `${remPct}%`;
      document.getElementById('hero-min-date').textContent = s.min_depart_date || '2027-03-01';
      document.getElementById('hero-updated').textContent = formatTaiwanTime(s.generated_at);
      document.getElementById('gen-time').textContent = formatTaiwanTime(s.generated_at);

      const exCount = (DATA.offers || []).filter(o => (o.strategy || '').startsWith('ex_hub')).length;
      document.getElementById('tc-deals').textContent = s.total_offers ?? (DATA.offers || []).length;
      document.getElementById('tc-radar').textContent = s.total_external_alerts ?? (DATA.bug_alerts || []).length;
      document.getElementById('tc-exhub').textContent = exCount;

      const kpis = [
        {
          label: '有效報價總數',
          value: (s.total_offers ?? 0).toLocaleString('zh-TW'),
          sub: `累計觀測 ${(s.total_db_observations ?? 0).toLocaleString('zh-TW')} 筆`,
          tone: 'sky',
          action: 'all',
          svg: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>'
        },
        {
          label: '★ 達入手價 / BUG',
          value: `${s.total_deals ?? 0} / ${s.total_bug_candidates ?? 0}`,
          sub: '低於目標價或統計異常',
          tone: 'emerald',
          action: 'deals',
          svg: '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>'
        },
        {
          label: '🔥 外部雷達情報',
          value: (s.total_external_alerts ?? 0).toLocaleString('zh-TW'),
          sub: `商務／豪經情報 ${s.total_premium_alerts ?? 0} 則`,
          tone: 'rose',
          action: 'radar',
          svg: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>'
        },
        {
          label: '歐洲經濟艙最低',
          value: fmt(s.cheapest_eu_economy_twd),
          sub: '點擊篩選歐洲經濟艙',
          tone: 'sky',
          action: 'eu_econ',
          svg: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>'
        },
        {
          label: '歐洲商務 / 豪經',
          value: fmt(s.cheapest_eu_premium_twd),
          sub: '點擊篩選商務／豪經',
          tone: 'amber',
          action: 'eu_prem',
          svg: '<path d="M12 2l3 7h7l-5.5 4.5L18.5 21 12 16.5 5.5 21l2-7.5L2 9h7z"/>'
        },
        {
          label: '亞洲經濟艙最低',
          value: fmt(s.cheapest_asia_economy_twd),
          sub: `🇨🇳 陸籍標示 ${s.total_cn_tagged ?? 0} 筆`,
          tone: 'violet',
          action: 'asia_econ',
          svg: '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>'
        }
      ];

      document.getElementById('kpi-grid').innerHTML = kpis.map(k => `
        <button class="kpi-card" data-kpi-action="${k.action}">
          <div class="kpi-top">
            <span class="kpi-label">${esc(k.label)}</span>
            <span class="kpi-icon ${k.tone}" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${k.svg}</svg>
            </span>
          </div>
          <div class="kpi-value tnum">${esc(k.value)}</div>
          <div class="kpi-sub">${esc(k.sub)}</div>
        </button>
      `).join('');
    }

    function populateFilterOptions() {
      const stratSel = document.getElementById('f-strategy');
      const curS = stratSel.value;
      const strategies = Object.entries((DATA.labels && DATA.labels.strategy) || {});
      stratSel.innerHTML = '<option value="">全部策略</option>' + strategies.map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('');
      stratSel.value = curS;

      const routes = document.getElementById('f-route');
      const selected = routes.value;
      const values = [...new Set(DATA.offers.map(o => o.origin+'-'+o.destination))].sort();
      routes.replaceChildren(new Option('全部航線',''), ...values.map(r => new Option(r,r)));
      routes.value = selected;
      const monthSel = document.getElementById('f-month');
      const curM = monthSel.value;
      const months = Array.from(new Set((DATA.offers || []).map(o => (o.depart_date || '').slice(0, 7)).filter(Boolean))).sort();
      monthSel.innerHTML = '<option value="">全部月份 (2027-03 起)</option>' + months.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
      monthSel.value = curM;
    }

    function renderSpotlight() {
      const wrap = document.getElementById('spotlight-wrap');
      const offers = (DATA.offers || []).filter(o => o.effective_price_twd > 0);
      if (!offers.length) {
        wrap.innerHTML = '';
        return;
      }

      const picks = [];
      const used = new Set();
      const usedRoutes = new Set();
      const addPick = (tag, item, requireDistinctRoute) => {
        if (!item) return;
        const k = offerKey(item);
        const rt = `${item.origin}-${item.destination}:${item.strategy}`;
        if (used.has(k)) return;
        if (requireDistinctRoute && usedRoutes.has(rt)) return;
        used.add(k);
        usedRoutes.add(rt);
        picks.push({ tag, item });
      };

      const byPrice = [...offers].sort((a, b) => a.effective_price_twd - b.effective_price_twd);
      addPick('🏆 全站最低有效總價', byPrice[0], false);
      addPick('🔥 BUG / 達標首選', byPrice.find(o => o.is_bug_candidate) || byPrice.find(o => o.is_deal), false);
      addPick('💼 商務 / 豪經最低', byPrice.find(o => o.cabin === 'business' || o.cabin === 'premium_economy'), false);
      addPick('🛫 精選外站報價', byPrice.find(o => (o.strategy || '').startsWith('ex_hub')), true);
      addPick('🇪🇺 歐洲熱門直達/來回', byPrice.find(o => o.region === 'europe' && !usedRoutes.has(`${o.origin}-${o.destination}:${o.strategy}`)), true);
      for (const o of byPrice) {
        if (picks.length >= 3) break;
        addPick('✨ 精選推薦', o, true);
      }
      for (const o of byPrice) {
        if (picks.length >= 3) break;
        addPick('✨ 精選推薦', o, false);
      }

      const top3 = picks.slice(0, 3);
      wrap.innerHTML = `
        <div class="section-head">
          <h2 class="section-title">✨ 精選焦點報價</h2>
          <span class="section-sub">自動挑選目前最具價值的 3 筆行程</span>
        </div>
        <div class="spotlight-grid">
          ${top3.map(({ tag, item }) => {
            const [o1, d1] = parseLeg(item.outbound_route, item.origin, item.destination);
            const url = safeUrl(item.booking_url);
            const isCn = Boolean(item.is_chinese_carrier || item.transits_mainland_china);
            const cardCls = item.is_bug_candidate ? 'is-bug' : (item.is_deal ? 'is-deal' : '');
            return `
              <article class="spot-card ${cardCls}">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                  <span class="spot-tag">${esc(tag)}</span>
                  <div style="display:flex;gap:4px;flex-wrap:wrap;">
                    ${cabinBadge(item.cabin)}
                    ${isCn ? `<span class="badge b-cn">${esc(item.cn_badge || '🇨🇳 陸籍航空')}</span>` : ''}
                  </div>
                </div>
                <div style="display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:8px 10px;">
                  <div style="min-width:0;">
                    <div class="mono" style="font-size:19px;font-weight:800;">
                      ${esc(o1)} <span style="color:var(--accent);">→</span> ${esc(d1)}
                      ${item.inbound_route && item.inbound_route !== `${d1}-${o1}` ? `<span style="font-size:12px;color:var(--muted);font-weight:600;"> / ${esc(item.inbound_route)}</span>` : ''}
                    </div>
                    <div style="font-size:12px;color:var(--muted);margin-top:2px;">
                      ${esc(cityOf(o1) || o1)} → ${esc(cityOf(d1) || d1)} · ${esc(item.depart_date)} ${item.return_date ? '– ' + esc(item.return_date.slice(5)) : ''} ${item.trip_days ? `(${item.trip_days}天)` : ''}
                    </div>
                  </div>
                  <div class="price-main tnum ${cardCls}" style="font-size:21px;">${fmt(item.effective_price_twd)}</div>
                </div>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding-top:8px;border-top:1px solid var(--border);">
                  <span style="font-size:11.5px;color:var(--muted);">${esc((DATA.labels.strategy || {})[item.strategy] || item.strategy)}</span>
                  <div style="display:flex;gap:6px;">
                    <button class="btn-ghost" data-detail-key="${esc(offerKey(item))}" style="padding:6px 10px;font-size:12px;">詳情</button>
                    ${url ? `<a class="btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer" style="padding:6px 12px;font-size:12px;">訂票 ↗</a>` : ''}
                  </div>
                </div>
              </article>
            `;
          }).join('')}
        </div>
      `;
    }

    function getFilteredOffers() {
      const strat = document.getElementById('f-strategy').value;
      const cabin = document.getElementById('f-cabin').value;
      const cnMode = document.getElementById('f-cn').value;
      const region = document.getElementById('f-region').value;
      const routeFilter = document.getElementById('f-route').value;
      const month = document.getElementById('f-month').value;
      const maxP = Number(document.getElementById('f-maxprice').value || 0);
      const q = (document.getElementById('f-query').value || '').trim().toLowerCase();
      const sortMode = document.getElementById('f-sort').value;

      let rows = (DATA.offers || []).filter(o => {
        const isCn = Boolean(o.is_chinese_carrier || o.transits_mainland_china);
        if (STATE.preset === 'deals' && !o.is_deal && !o.is_bug_candidate) return false;
        if (STATE.preset === 'eu' && o.region !== 'europe') return false;
        if (STATE.preset === 'asia' && o.region !== 'asia') return false;
        if (STATE.preset === 'exhub' && !(o.strategy || '').startsWith('ex_hub')) return false;
        if (STATE.preset === 'premium' && !['business', 'premium_economy', 'first'].includes(o.cabin)) return false;
        if (STATE.preset === 'no_cn' && isCn) return false;
        if (STATE.preset === 'saved' && !savedMatch(offerKey(o))) return false;

        if (strat && o.strategy !== strat) return false;
        if (cabin && o.cabin !== cabin) return false;
        if (cnMode === 'exclude' && isCn) return false;
        if (cnMode === 'only' && !isCn) return false;
        if (region && o.region !== region) return false;
        if (routeFilter && o.origin+'-'+o.destination !== routeFilter) return false;
        if (month && !(o.depart_date || '').startsWith(month)) return false;
        if (maxP > 0 && o.effective_price_twd > maxP) return false;
        if (q) {
          const hay = [
            o.origin, o.destination, cityOf(o.origin), cityOf(o.destination),
            o.outbound_route, o.inbound_route,
            (o.airlines || []).join(' '), o.notes, o.cn_badge,
            (DATA.labels.strategy || {})[o.strategy] || ''
          ].join(' ').toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      rows.sort((a, b) => {
        if (sortMode === 'depart_asc') return (a.depart_date || '').localeCompare(b.depart_date || '') || (a.effective_price_twd - b.effective_price_twd);
        if (sortMode === 'bug_first') return (Number(b.is_bug_candidate) - Number(a.is_bug_candidate)) || (Number(b.is_deal) - Number(a.is_deal)) || (a.effective_price_twd - b.effective_price_twd);
        if (sortMode === 'days_asc') return ((a.trip_days || 999) - (b.trip_days || 999)) || (a.effective_price_twd - b.effective_price_twd);
        return a.effective_price_twd - b.effective_price_twd;
      });
      return rows;
    }

    function renderOfferBadges(o) {
      const badges = [];
      if (o.is_bug_candidate) badges.push('<span class="badge b-bug">🔥 BUG 候選</span>');
      else if (o.is_deal) badges.push('<span class="badge b-deal">★ 達入手價</span>');
      badges.push(cabinBadge(o.cabin));
      const trackLabel = (DATA.labels.track || {})[o.track] || o.track;
      if (trackLabel && o.track !== 'unknown') {
        badges.push(`<span class="badge b-track">${esc(trackLabel)}</span>`);
      }
      if (o.is_chinese_carrier || o.transits_mainland_china) {
        badges.push(`<span class="badge b-cn">${esc(o.cn_badge || '🇨🇳 陸籍航空')}</span>`);
      }
      if (o.is_lcc) {
        badges.push(`<span class="badge b-lcc">🎒 廉航 +行李 ${fmt(o.baggage_estimate_twd)}</span>`);
      }
      if (o.vs_baseline_savings_twd && o.vs_baseline_savings_twd > 0) {
        badges.push(`<span class="badge b-save">省 ${fmt(o.vs_baseline_savings_twd)}</span>`);
      }
      const prices = o.comparable_prices || [];
      if (prices.length) {
        const rank = Math.round(100 * prices.filter(p => p < o.effective_price_twd).length / prices.length);
        const advice = prices.length < 7 ? '樣本不足' : 'P'+rank+' · '+(rank <= 20 ? '可優先確認' : rank >= 75 ? '建議追蹤' : '一般價位');
        badges.push(`<span class="badge">近 90 天 · ${prices.length} 日樣本低點 ${fmt(Math.min(...prices))} · ${advice}</span>`);
      }
      const original = savedMatch(offerKey(o));
      const delta = original ? Number(original.split('|').pop()) - o.effective_price_twd : 0;
      if (delta) badges.push(`<span class="badge">較收藏時${delta>0?'降':'漲'} ${fmt(Math.abs(delta))}</span>`);
      return badges.join('');
    }

    function renderMonitor(rows) {
      const health = DATA.health || [];
      const names = {ok:'正常', failed:'失敗', empty:'查無結果', skipped:'略過'};
      const api = health.find(x => x.source === 'SerpAPI');
      document.getElementById('health-title').textContent =
        '資料來源 · SerpAPI ' + (api ? names[api.status]+' '+api.error : '待檢查') +
        ' · ' + health.filter(x => x.status === 'failed').length + ' 個來源失敗';
      document.getElementById('health-list').innerHTML = health.map(x =>
        `<div><b>${esc(x.source)}</b> · ${esc(names[x.status])} ${esc(x.error)} · 最後成功 ${esc(x.last_ok || '尚無紀錄')} ${x.last_ok?'UTC':''}</div>`
      ).join('') || '等待首次掃描。略過查票的排程會保留上次狀態。';

      const months = new Map();
      for (const o of rows) {
        const date = o.depart_date || '';
        if (!/^20[0-9]{2}-[01][0-9]-[0-3][0-9]$/.test(date) || !(o.effective_price_twd > 0)) continue;
        const m = date.slice(0,7), d = Number(date.slice(-2));
        if (!months.has(m)) months.set(m, {});
        const days = months.get(m);
        if (!days[d] || days[d].effective_price_twd > o.effective_price_twd) days[d] = o;
      }
      document.getElementById('fare-calendar').innerHTML = [...months.keys()].sort().map(m => {
        const start = new Date(m+'-01T00:00:00Z');
        const count = new Date(Date.UTC(start.getUTCFullYear(),start.getUTCMonth()+1,0)).getUTCDate();
        const cells = [...'日一二三四五六'].map(x=>'<b>'+x+'</b>');
        cells.push(...Array(start.getUTCDay()).fill('<span></span>'));
        for (let d=1; d<=count; d++) {
          const o = months.get(m)[d];
          cells.push(o ? `<button class="btn-ghost" style="display:block;padding:5px 0" data-detail-key="${esc(offerKey(o))}">${d}<br><b style="color:var(--accent)">${Number(o.effective_price_twd).toLocaleString()}</b><br>${esc(o.destination)}</button>` : '<span>'+d+'</span>');
        }
        return `<h4>${m}</h4><div style="display:grid;grid-template-columns:repeat(7,minmax(64px,1fr));gap:4px;text-align:center;font-size:12px">${cells.join('')}</div>`;
      }).join('') || '此篩選範圍沒有報價';
    }

    function renderDeals() {
      const rows = getFilteredOffers();
      renderMonitor(rows);
      const total = (DATA.offers || []).length;
      document.getElementById('deals-count').innerHTML = `顯示 <strong>${rows.length}</strong> 筆符合條件的票價（共 ${total} 筆）`;

      const container = document.getElementById('deals-container');
      const pag = document.getElementById('deals-pagination');

      if (!rows.length) {
        container.innerHTML = `
          <div class="empty-state">
            <div class="empty-icon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
            </div>
            <div class="empty-title">目前沒有符合條件的票價</div>
            <div style="font-size:13px;margin-bottom:14px;">試著放寬篩選條件、切換快速標籤，或等待下一次 24/7 自動掃描更新。</div>
            <button class="btn-ghost" id="empty-reset-btn">重設全部篩選</button>
          </div>
        `;
        pag.innerHTML = '';
        return;
      }

      const shown = rows.slice(0, STATE.visibleLimit);
      const remaining = rows.length - shown.length;

      if (STATE.viewMode === 'cards') {
        container.innerHTML = `<div class="deals-grid">${shown.map(o => {
          const key = offerKey(o);
          const isSaved = savedMatch(key);
          const isCn = Boolean(o.is_chinese_carrier || o.transits_mainland_china);
          const [o1, d1] = parseLeg(o.outbound_route, o.origin, o.destination);
          const hasMultiOutbound = Boolean(o.outbound_route && o.outbound_route.includes('/'));
          const hasCustomReturn = Boolean(o.inbound_route && o.inbound_route !== `${d1}-${o1}`);
          const isFourLeg = o.strategy === 'ex_hub_4leg_stopover' || hasMultiOutbound || Boolean(o.inbound_route && o.inbound_route.includes('/'));
          const stopTxt = o.stops === 0 ? '直飛' : (o.stops != null ? `${o.stops} 轉` : '轉機待確認');
          const airlinesTxt = (o.airlines && o.airlines.length) ? o.airlines.join(' / ') : '依 Google Flights 即時顯示';
          const subPrice = o.positioning_cost_twd > 0
            ? `主票 ${fmt(o.price_twd)} + 接駁 ${fmt(o.positioning_cost_twd)}`
            : (o.baggage_estimate_twd > 0 ? `裸票 ${fmt(o.price_twd)} + 行李估算 ${fmt(o.baggage_estimate_twd)}` : ((DATA.labels.strategy || {})[o.strategy] || o.strategy));
          const url = safeUrl(o.booking_url);
          const cardCls = `${o.is_bug_candidate ? 'is-bug' : ''} ${isCn ? 'is-cn' : ''}`.trim();
          const priceCls = o.is_bug_candidate ? 'is-bug' : (o.is_deal ? 'is-deal' : '');

          return `
            <article class="deal-card ${cardCls}">
              <div class="deal-head">
                <div class="deal-badges">${renderOfferBadges(o)}</div>
                <button class="star-btn ${isSaved ? 'saved' : ''}" data-save-key="${esc(key)}" title="${isSaved ? '取消收藏' : '加入收藏'}" aria-label="收藏此行程">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="${isSaved ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
                </button>
              </div>

              <div class="route-box">
                <div class="leg-row">
                  <div class="airport-end">
                    <span class="iata-code mono">${esc(o1)}</span>
                    <span class="city-name">${esc(cityOf(o1) || '出發地')}</span>
                  </div>
                  <div class="flight-line">
                    <div class="flight-track">${PLANE_SVG}</div>
                    <span class="flight-meta-mini">${esc(stopTxt)}${(o.layover_airports && o.layover_airports.length) ? ' · ' + esc(o.layover_airports.join('/')) : ''}</span>
                  </div>
                  <div class="airport-end right">
                    <span class="iata-code mono">${esc(d1)}</span>
                    <span class="city-name">${esc(cityOf(d1) || '目的地')}</span>
                  </div>
                </div>
                ${hasMultiOutbound ? `
                  <div class="return-leg-strip">
                    <span>去程：<strong class="mono">${esc(o.outbound_route)}</strong></span>
                    <span class="badge b-track" style="font-size:10px;">4段中停台北</span>
                  </div>
                ` : ''}
                ${hasCustomReturn ? `
                  <div class="return-leg-strip">
                    <span>回程：<strong class="mono">${esc(o.inbound_route)}</strong></span>
                    <span class="badge b-track" style="font-size:10px;">${isFourLeg ? '4段中停台北' : '不同點進出 / 開口'}</span>
                  </div>
                ` : ''}
              </div>

              <div class="deal-meta-grid">
                <span class="meta-item">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
                  <span class="mono">${esc(o.depart_date)}</span>
                  <span>${o.return_date ? '→ ' + esc(o.return_date) : '（單程）'}</span>
                  ${o.trip_days ? `<span class="badge b-track">${o.trip_days} 天</span>` : ''}
                </span>
                <span class="meta-item">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/></svg>
                  <span>${esc(airlinesTxt)}</span>
                </span>
              </div>

              ${o.anomaly_reason ? `<div style="font-size:11.5px;color:var(--rose-text);font-weight:600;">⚡ ${esc(o.anomaly_reason)}</div>` : ''}

              <div class="deal-footer">
                <div class="price-block">
                  <div class="price-main tnum ${priceCls}">${fmt(o.effective_price_twd)}</div>
                  <div class="price-sub">${esc(subPrice)}</div>
                </div>
                <div class="deal-actions">
                  <button class="btn-ghost" data-detail-key="${esc(key)}">詳情</button>
                  ${url ? `<a class="btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer">前往訂票 ↗</a>` : ''}
                </div>
              </div>
            </article>
          `;
        }).join('')}</div>`;
      } else {
        container.innerHTML = `
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>航線 / 策略 / 標籤</th>
                  <th>出發 – 回程</th>
                  <th>航空公司 / 轉機</th>
                  <th style="text-align:right;">有效總價</th>
                  <th style="text-align:center;">操作</th>
                </tr>
              </thead>
              <tbody>
                ${shown.map(o => {
                  const key = offerKey(o);
                  const isSaved = savedMatch(key);
                  const url = safeUrl(o.booking_url);
                  const stopTxt = o.stops === 0 ? '直飛' : (o.stops != null ? `${o.stops} 轉` : '待確認');
                  const priceColor = o.is_bug_candidate ? 'var(--rose-text)' : (o.is_deal ? 'var(--emerald-text)' : 'var(--text)');
                  return `
                    <tr>
                      <td>
                        <div class="mono" style="font-weight:700;font-size:14px;">
                          ${esc(o.outbound_route || (o.origin + '-' + o.destination))}
                          ${o.inbound_route ? `<span style="color:var(--muted);font-weight:500;"> / ${esc(o.inbound_route)}</span>` : ''}
                        </div>
                        <div style="font-size:11.5px;color:var(--muted);margin:2px 0 5px;">${esc((DATA.labels.strategy || {})[o.strategy] || o.strategy)}</div>
                        <div style="display:flex;flex-wrap:wrap;gap:4px;">${renderOfferBadges(o)}</div>
                      </td>
                      <td style="white-space:nowrap;">
                        <div class="mono" style="font-weight:600;">${esc(o.depart_date)}</div>
                        <div class="mono" style="font-size:12px;color:var(--muted);">${o.return_date ? '→ ' + esc(o.return_date) : '單程'}</div>
                        ${o.trip_days ? `<div style="font-size:11px;color:var(--muted);">${o.trip_days} 天</div>` : ''}
                      </td>
                      <td>
                        <div>${esc((o.airlines || []).join(' / ') || '依訂票頁顯示')}</div>
                        <div style="font-size:11.5px;color:var(--muted);">${esc(stopTxt)}${(o.layover_airports && o.layover_airports.length) ? ' · ' + esc(o.layover_airports.join(', ')) : ''}</div>
                      </td>
                      <td style="text-align:right;white-space:nowrap;">
                        <div class="tnum" style="font-size:16px;font-weight:800;color:${priceColor};">${fmt(o.effective_price_twd)}</div>
                        ${o.positioning_cost_twd > 0 ? `<div style="font-size:11px;color:var(--muted);">主票 ${fmt(o.price_twd)} + 接駁 ${fmt(o.positioning_cost_twd)}</div>` : ''}
                      </td>
                      <td style="text-align:center;white-space:nowrap;">
                        <div style="display:inline-flex;gap:6px;align-items:center;">
                          <button class="star-btn ${isSaved ? 'saved' : ''}" data-save-key="${esc(key)}" title="${isSaved ? '取消收藏' : '加入收藏'}" aria-label="收藏此行程">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="${isSaved ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
                          </button>
                          <button class="btn-ghost" data-detail-key="${esc(key)}" style="padding:6px 10px;font-size:12px;">詳情</button>
                          ${url ? `<a class="btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer" style="padding:6px 11px;font-size:12px;">訂票 ↗</a>` : ''}
                        </div>
                      </td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          </div>
        `;
      }

      if (remaining > 0) {
        pag.innerHTML = `
          <button class="btn-ghost" id="load-more-btn">載入更多（還有 ${remaining} 筆）</button>
          <button class="btn-ghost" id="load-all-btn">展開全部 ${rows.length} 筆</button>
        `;
      } else {
        pag.innerHTML = '';
      }
    }

    function renderRadar() {
      const q = (document.getElementById('r-query').value || '').trim().toLowerCase();
      const cabin = document.getElementById('r-cabin').value;
      const mode = document.getElementById('r-onlybug').value;
      const cn = document.getElementById('r-cn').value;

      const items = (DATA.bug_alerts || []).filter(a => {
        if (cabin && a.cabin !== cabin) return false;
        if (mode === 'bug' && !a.is_bug) return false;
        if (mode === 'premium' && !a.is_premium) return false;
        if (cn === 'exclude' && (a.is_chinese_carrier || a.cn_badge)) return false;
        if (q) {
          const hay = [a.title, a.summary, a.source, a.price_hint, (a.matched_airports || []).join(' '), a.cn_badge].join(' ').toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      const box = document.getElementById('radar-list');
      if (!items.length) {
        box.innerHTML = `
          <div class="empty-state">
            <div class="empty-icon">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg>
            </div>
            <div class="empty-title">雷達持續 24/7 待命巡檢中</div>
            <div style="font-size:13px;max-width:520px;margin:0 auto;">
              目前尚無符合篩選條件的 BUG／商務艙／豪經艙情報。GitHub Actions 每 15 分鐘自動掃描 FlyerTalk 372 &amp; 740、Secret Flying、Travel-Dealz 與 PTT，一旦偵測異常低價將即時推播至 Discord 並同步至此看板。
            </div>
          </div>
        `;
        return;
      }

      box.innerHTML = items.map(a => {
        const cls = a.is_bug ? 'bug' : (a.is_premium ? 'prem' : '');
        const url = safeUrl(a.url);
        const score = Math.max(0, Math.min(100, Number(a.relevance_score || 0)));
        return `
          <article class="alert-card ${cls}">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
              <div style="display:flex;flex-wrap:wrap;gap:5px;align-items:center;">
                ${a.is_bug ? '<span class="badge b-bug">🔥 BUG / 異常低價</span>' : ''}
                ${cabinBadge(a.cabin)}
                ${(a.is_chinese_carrier || a.cn_badge) ? `<span class="badge b-cn">${esc(a.cn_badge || '🇨🇳 陸籍航空')}</span>` : ''}
                <span class="badge b-track">${esc(a.source)}</span>
              </div>
              <span class="score-meter">
                相關度 <strong class="mono">${score}</strong>
                <span class="score-bar"><span class="score-fill" style="width:${score}%"></span></span>
              </span>
            </div>
            <div style="font-size:15.5px;font-weight:700;margin:9px 0 6px;line-height:1.4;">
              ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(a.title)} ↗</a>` : esc(a.title)}
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:8px 16px;font-size:12.5px;color:var(--muted);align-items:center;">
              <span>價格線索：<strong style="color:var(--text);">${esc(a.price_hint || '見原文')}</strong>${a.price_twd_estimate ? `（估算約 <strong class="tnum" style="color:var(--emerald-text);">${fmt(a.price_twd_estimate)}</strong>）` : ''}</span>
              ${(a.matched_airports && a.matched_airports.length) ? `<span>機場：${a.matched_airports.map(ap => `<span class="badge b-track mono">${esc(ap)}</span>`).join(' ')}</span>` : ''}
              <span>偵測：${esc(formatTaiwanTime(a.discovered_at))}</span>
            </div>
            ${a.summary ? `<div style="font-size:12.5px;margin-top:8px;color:var(--text-2);line-height:1.55;">${esc(a.summary)}</div>` : ''}
          </article>
        `;
      }).join('');
    }

    function renderExHub() {
      const rules = (DATA.reference && DATA.reference.br_ci_jx_4leg_rules) || [];
      document.getElementById('exhub-rules-list').innerHTML = rules.map((r, i) => `
        <div style="display:flex;gap:10px;align-items:flex-start;font-size:13px;color:var(--text-2);padding:8px 12px;border-radius:10px;background:var(--surface-elev);border:1px solid var(--border);">
          <span class="badge b-biz mono" style="flex-shrink:0;">0${i + 1}</span>
          <span>${esc(r)}</span>
        </div>
      `).join('');

      const profiles = (DATA.reference && DATA.reference.ex_hub_profiles) || {};
      const clearBtn = document.getElementById('exhub-clear-hub');
      clearBtn.style.display = STATE.selectedExHub ? 'inline-flex' : 'none';

      document.getElementById('exhub-profiles-grid').innerHTML = Object.entries(profiles).map(([code, p]) => `
        <div class="hub-card ${STATE.selectedExHub === code ? 'selected' : ''}" data-hub-select="${esc(code)}" role="button" tabindex="0" aria-pressed="${STATE.selectedExHub === code ? 'true' : 'false'}">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
            <div>
              <span class="mono" style="font-size:18px;font-weight:800;">${esc(code)}</span>
              <span style="font-size:14px;font-weight:700;margin-left:6px;">${esc(p.name)}</span>
            </div>
            ${p.supports_4leg_tpe_stopover ? '<span class="badge b-deal">✓ 4段中停台北</span>' : '<span class="badge b-track">一般外站</span>'}
          </div>
          <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;padding:9px 10px;border-radius:10px;background:var(--surface-elev);margin-bottom:8px;font-size:12px;">
            <div><div style="color:var(--muted);font-size:10.5px;">單程接駁</div><strong class="tnum">${fmt(p.ow_positioning_twd)}</strong></div>
            <div><div style="color:var(--muted);font-size:10.5px;">來回接駁</div><strong class="tnum">${fmt(p.rt_positioning_twd)}</strong></div>
            <div><div style="color:var(--muted);font-size:10.5px;">住宿參考</div><strong class="tnum">${fmt(p.hotel_twd)}</strong></div>
          </div>
          <div style="font-size:12px;color:var(--muted);line-height:1.45;">${esc(p.visa_note)}</div>
        </div>
      `).join('');

      let exRows = (DATA.offers || []).filter(o => (o.strategy || '').startsWith('ex_hub'));
      if (STATE.selectedExHub) {
        exRows = exRows.filter(o => (o.origin || '').toUpperCase() === STATE.selectedExHub);
        document.getElementById('exhub-offers-title').textContent = `外站報價篩選：${STATE.selectedExHub} ${cityOf(STATE.selectedExHub)}（${exRows.length} 筆）`;
      } else {
        document.getElementById('exhub-offers-title').textContent = `最新外站報價（已自動加計接駁成本 · 共 ${exRows.length} 筆）`;
      }

      const tb = document.getElementById('exhub-tbody');
      if (!exRows.length) {
        tb.innerHTML = '<tr><td colspan="5" style="text-align:center;padding:34px;color:var(--muted);">目前無符合該外站的掃描報價，系統每日自動輪巡 HKG / MFM / ICN / BKK / MNL。</td></tr>';
        return;
      }

      tb.innerHTML = exRows.map(o => {
        const url = safeUrl(o.booking_url);
        return `
          <tr>
            <td>
              <div class="mono" style="font-weight:700;font-size:14px;">${esc(o.outbound_route || (o.origin + '-' + o.destination))} ${o.inbound_route ? '/ ' + esc(o.inbound_route) : ''}</div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;">${renderOfferBadges(o)}</div>
              ${o.notes ? `<div style="font-size:11.5px;color:var(--muted);margin-top:4px;">${esc(o.notes)}</div>` : ''}
            </td>
            <td class="mono" style="white-space:nowrap;">${esc(o.depart_date)}<br><span style="color:var(--muted);font-size:12px;">→ ${esc(o.return_date)}</span></td>
            <td style="font-size:12px;">主票 <strong class="tnum">${fmt(o.price_twd)}</strong><br><span style="color:var(--muted);">+ 接駁 ${fmt(o.positioning_cost_twd)}</span></td>
            <td style="text-align:right;font-weight:800;font-size:16px;" class="tnum">${fmt(o.effective_price_twd)}</td>
            <td style="text-align:center;white-space:nowrap;">
              <button class="btn-ghost" data-detail-key="${esc(offerKey(o))}" style="padding:6px 10px;font-size:12px;margin-right:4px;">詳情</button>
              ${url ? `<a class="btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer" style="padding:6px 11px;font-size:12px;">訂票 ↗</a>` : ''}
            </td>
          </tr>
        `;
      }).join('');
    }

    function renderReverse() {
      const whitelist = (DATA.reference && DATA.reference.eur_reverse_origins) || [];
      document.getElementById('eur-whitelist-badges').innerHTML = whitelist.map(c => `
        <span class="badge b-biz mono" style="padding:5px 10px;font-size:12px;">
          ${esc(c)} ${cityOf(c) ? esc(cityOf(c)) : ''} → TPE
        </span>
      `).join('');

      const revOffers = (DATA.offers || []).filter(o => (o.strategy || '').startsWith('reverse_'));
      const box = document.getElementById('reverse-offers-mini');
      if (!revOffers.length) {
        box.innerHTML = '<div style="font-size:12.5px;color:var(--muted);">尚無反向票價紀錄，系統將於每日掃描輪巡上述白名單歐洲與亞洲出發城市。</div>';
      } else {
        box.innerHTML = '<div style="font-weight:700;font-size:13.5px;margin-bottom:8px;">最新反向票價</div>' + revOffers.slice(0, 8).map(o => {
          const url = safeUrl(o.booking_url);
          return `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:9px 0;border-bottom:1px solid var(--border);font-size:13px;">
              <div>
                ${cabinBadge(o.cabin)}
                <strong class="mono">${esc(o.origin)}→${esc(o.destination)}</strong>
                <span class="mono" style="color:var(--muted);font-size:12px;">(${esc(o.depart_date)})</span>
                ${(o.is_chinese_carrier || o.transits_mainland_china || o.cn_badge) ? `<span class="badge b-cn">${esc(o.cn_badge || '🇨🇳 陸籍航空')}</span>` : ''}
              </div>
              <div style="display:flex;align-items:center;gap:8px;">
                <strong class="tnum">${fmt(o.effective_price_twd)}</strong>
                ${url ? `<a class="btn-ghost" href="${esc(url)}" target="_blank" rel="noopener noreferrer" style="padding:4px 9px;font-size:11.5px;">查看 ↗</a>` : ''}
              </div>
            </div>
          `;
        }).join('');
      }
      recalcNested();
    }

    function recalcNested() {
      const parseNonNeg = (id) => {
        const n = Number(document.getElementById(id).value);
        return Number.isFinite(n) && n > 0 ? n : 0;
      };
      const hub = (document.getElementById('c-hub').value || 'NRT').trim().toUpperCase() || 'NRT';
      const a = parseNonNeg('c-anchor');
      const r = parseNonNeg('c-rev');
      const std = parseNonNeg('c-std');
      const d1 = document.getElementById('c-d1').value || '';
      const d2 = document.getElementById('c-d2').value || '';
      const d3 = document.getElementById('c-d3').value || '';
      const d4 = document.getElementById('c-d4').value || '';

      const validDates = Boolean(d1 && d2 && d3 && d4 && d1 < d2 && d2 < d3 && d3 < d4);
      const total2 = a + r;
      const avg1 = Math.round(total2 / 2);
      const std2 = std * 2;
      const save2 = std2 - total2;
      const save1 = Math.round(save2 / 2);
      const pct = std2 > 0 ? Math.round((save2 / std2) * 100) : 0;

      document.getElementById('nested-timeline').innerHTML = `
        <div style="font-size:12px;font-weight:700;color:var(--text);">嵌套票段時間軸視覺圖（${esc(hub)} ${esc(cityOf(hub))}）</div>
        <div class="tl-row">
          <span class="tl-label">票 A 母票</span>
          <div class="tl-bar ticket-a mono">
            <span>${esc(d1 || '去1')} TPE→${esc(hub)}</span>
            <span>${esc(d4 || '回2')} ${esc(hub)}→TPE</span>
          </div>
        </div>
        <div class="tl-row">
          <span class="tl-label">票 B 反向子票</span>
          <div class="tl-bar ticket-b mono">
            <span>${esc(d2 || '回1')} ${esc(hub)}→TPE</span>
            <span>${esc(d3 || '去2')} TPE→${esc(hub)}</span>
          </div>
        </div>
      `;

      const dateWarn = validDates
        ? `<div style="font-size:12px;color:var(--emerald-text);margin-top:8px;">✅ 日期嵌套順序正確：第 1 趟（${esc(d1)}–${esc(d2)}）與第 2 趟（${esc(d3)}–${esc(d4)}）無重疊。</div>`
        : `<div style="font-size:12px;color:var(--rose-text);margin-top:8px;">⚠️ 日期順序異常！必須滿足：第一趟去 &lt; 第一趟回 &lt; 第二趟去 &lt; 第二趟回。</div>`;

      document.getElementById('calc-output').innerHTML = `
        <div class="verdict-card ${save2 < 0 ? 'negative' : ''}">
          <div style="display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px;">
            <div>
              <div style="font-size:12px;color:var(--muted);font-weight:600;">兩趟 ${esc(hub)} 合計（平均每趟 ${fmt(avg1)}）</div>
              <div class="tnum" style="font-size:24px;font-weight:800;margin-top:2px;">${fmt(total2)}</div>
            </div>
            <div style="text-align:right;">
              <div style="font-size:12px;color:var(--muted);">對比台北直購兩趟（${fmt(std2)}）</div>
              <div class="tnum" style="font-size:18px;font-weight:800;color:${save2 >= 0 ? 'var(--emerald-text)' : 'var(--rose-text)'};">
                ${save2 >= 0 ? `共省 ${fmt(save2)} (${pct}%)` : `反貴 ${fmt(-save2)}`}
              </div>
              ${save2 >= 0 ? `<div style="font-size:11.5px;color:var(--emerald-text);">平均每趟省 ${fmt(save1)}</div>` : ''}
            </div>
          </div>
          ${dateWarn}
          <div style="font-size:11.5px;color:var(--muted);margin-top:8px;padding-top:8px;border-top:1px solid var(--border);">
            實戰提醒：建議票 A 與票 B 分開不同航空公司開立，避免同航司嵌套票規（Back-to-Back）爭議，並確認票 A 最長停留天數足夠覆蓋兩趟間隔。
          </div>
        </div>
      `;
    }

    function renderHistoryChart() {
      const hist = DATA.history || [];
      const sel = document.getElementById('h-route');
      const statsBox = document.getElementById('history-stats');
      const chartBox = document.getElementById('history-chart');
      const tooltip = document.getElementById('chart-tooltip');
      tooltip.classList.remove('show');

      const routeDayCounts = new Map();
      for (const h of hist) {
        const key = `${h.route}|${h.cabin}`;
        if (!routeDayCounts.has(key)) routeDayCounts.set(key, new Set());
        routeDayCounts.get(key).add(h.checked_day);
      }
      const routes = Array.from(routeDayCounts.keys()).sort((a, b) => {
        const aTpe = a.startsWith('TPE-') ? 0 : 1;
        const bTpe = b.startsWith('TPE-') ? 0 : 1;
        if (aTpe !== bTpe) return aTpe - bTpe;
        const diffCnt = routeDayCounts.get(b).size - routeDayCounts.get(a).size;
        return diffCnt !== 0 ? diffCnt : a.localeCompare(b);
      });
      if (!routes.length) {
        sel.innerHTML = '<option value="">尚無歷史資料</option>';
        statsBox.innerHTML = '';
        chartBox.innerHTML = '<div class="empty-state" style="border:none;">尚無歷史走勢資料，累積多次每日掃描後將自動繪製趨勢曲線。</div>';
        return;
      }

      const prevVal = sel.value;
      sel.innerHTML = routes.map(rc => {
        const [rt, cb] = rc.split('|');
        const cabinZh = (DATA.labels && DATA.labels.cabin && DATA.labels.cabin[cb]) || cb;
        return `<option value="${esc(rc)}">${esc(rt)} · ${esc(cabinZh)}</option>`;
      }).join('');
      sel.value = routes.includes(prevVal) ? prevVal : routes[0];
      const chosen = sel.value || routes[0];

      // Aggregate by checked_day in case multiple strategies share route+cabin
      const byDayMap = new Map();
      for (const h of hist) {
        if (`${h.route}|${h.cabin}` !== chosen) continue;
        const cur = byDayMap.get(h.checked_day);
        const minP = Number(h.min_price_twd);
        const avgP = Number(h.avg_price_twd || h.min_price_twd);
        const cnt = Number(h.sample_count || 1);
        if (!cur) {
          byDayMap.set(h.checked_day, { checked_day: h.checked_day, min_price_twd: minP, sum_avg: avgP * cnt, sample_count: cnt });
        } else {
          cur.min_price_twd = Math.min(cur.min_price_twd, minP);
          cur.sum_avg += avgP * cnt;
          cur.sample_count += cnt;
        }
      }
      const pts = Array.from(byDayMap.values())
        .map(p => ({ ...p, avg_price_twd: Math.round(p.sum_avg / Math.max(1, p.sample_count)) }))
        .sort((a, b) => a.checked_day.localeCompare(b.checked_day));

      if (!pts.length) return;

      const vals = pts.map(p => p.min_price_twd);
      const minActual = Math.min(...vals);
      const maxActual = Math.max(...vals);
      const avgActual = Math.round(vals.reduce((s, v) => s + v, 0) / vals.length);
      const latest = vals[vals.length - 1];

      statsBox.innerHTML = `
        <div class="mini-stat"><div class="k">區間歷史最低</div><div class="v tnum" style="color:var(--emerald-text);">${fmt(minActual)}</div></div>
        <div class="mini-stat"><div class="k">區間平均低價</div><div class="v tnum">${fmt(avgActual)}</div></div>
        <div class="mini-stat"><div class="k">區間最高</div><div class="v tnum">${fmt(maxActual)}</div></div>
        <div class="mini-stat"><div class="k">最新觀測（${pts.length} 天）</div><div class="v tnum" style="color:var(--accent);">${fmt(latest)}</div></div>
      `;

      const W = 920, H = 300, PL = 66, PR = 26, PT = 24, PB = 42;
      const spread = Math.max(1000, maxActual - minActual);
      const yMin = Math.max(0, Math.floor((minActual - spread * 0.22) / 500) * 500);
      const yMax = Math.ceil((maxActual + spread * 0.18) / 500) * 500;
      const x = (i) => pts.length === 1 ? (PL + W - PR) / 2 : PL + (i / (pts.length - 1)) * (W - PL - PR);
      const y = (v) => H - PB - ((v - yMin) / Math.max(1, yMax - yMin)) * (H - PT - PB);

      const linePath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${x(i).toFixed(1)},${y(p.min_price_twd).toFixed(1)}`).join(' ');
      const areaPath = pts.length > 1
        ? `${linePath} L${x(pts.length - 1).toFixed(1)},${H - PB} L${x(0).toFixed(1)},${H - PB} Z`
        : '';

      const gridLevels = 4;
      let gridSvg = '';
      for (let g = 0; g <= gridLevels; g++) {
        const val = Math.round(yMin + ((yMax - yMin) * g) / gridLevels);
        const yy = y(val).toFixed(1);
        gridSvg += `
          <line x1="${PL}" y1="${yy}" x2="${W - PR}" y2="${yy}" stroke="var(--chart-grid)" stroke-dasharray="4 4" />
          <text x="${PL - 10}" y="${Number(yy) + 4}" fill="var(--muted)" font-size="11" text-anchor="end" class="mono">${val.toLocaleString()}</text>
        `;
      }

      const minY = y(minActual);
      const minIdx = vals.indexOf(minActual);
      const minLabelTxt = `最低 ${fmt(minActual)}`;
      const minPillW = Math.max(96, minLabelTxt.length * 7.6 + 16);
      const minPillY = Math.max(PT + 2, minY - 24);
      const leftPillX = PL + 8;
      const rightPillX = W - PR - minPillW - 4;
      const countHits = (px0) => pts.reduce((acc, p, i) => {
        const cx = x(i), cy = y(p.min_price_twd);
        return acc + ((cx >= px0 - 10 && cx <= px0 + minPillW + 10 && cy >= minPillY - 12 && cy <= minPillY + 32) ? 1 : 0);
      }, 0);
      const leftHits = countHits(leftPillX);
      const rightHits = countHits(rightPillX);
      const labelOnLeft = pts.length > 1 && (leftHits < rightHits || (leftHits === rightHits && minIdx >= pts.length / 2));
      const minPillX = labelOnLeft ? leftPillX : rightPillX;
      const xLabelsIdx = Array.from(new Set([0, Math.floor((pts.length - 1) / 2), pts.length - 1]));
      const xLabelsSvg = xLabelsIdx.map(idx => {
        const anchor = pts.length === 1 ? 'middle' : (idx === 0 ? 'start' : (idx === pts.length - 1 ? 'end' : 'middle'));
        return `<text x="${x(idx).toFixed(1)}" y="${H - 14}" fill="var(--muted)" font-size="11" text-anchor="${anchor}" class="mono">${esc(pts[idx].checked_day)}</text>`;
      }).join('');

      const pointsSvg = pts.map((p, i) => `
        <g class="chart-pt" data-idx="${i}" style="cursor:pointer;">
          <circle cx="${x(i).toFixed(1)}" cy="${y(p.min_price_twd).toFixed(1)}" r="12" fill="transparent" />
          <circle cx="${x(i).toFixed(1)}" cy="${y(p.min_price_twd).toFixed(1)}" r="4.5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2" />
        </g>
      `).join('');

      chartBox.innerHTML = `
        <svg id="history-svg" viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;">
          <defs>
            <linearGradient id="priceAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.34" />
              <stop offset="100%" stop-color="#38bdf8" stop-opacity="0.01" />
            </linearGradient>
          </defs>
          ${gridSvg}
          <line x1="${PL}" y1="${minY.toFixed(1)}" x2="${W - PR}" y2="${minY.toFixed(1)}" stroke="var(--emerald)" stroke-width="1.2" stroke-dasharray="6 4" opacity="0.7" />
          ${areaPath ? `<path d="${areaPath}" fill="url(#priceAreaGrad)" />` : ''}
          <path d="${linePath}" fill="none" stroke="var(--accent)" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" />
          <line id="chart-crosshair" x1="0" y1="${PT}" x2="0" y2="${H - PB}" stroke="var(--accent)" stroke-dasharray="3 3" opacity="0" />
          <g>
            <rect x="${minPillX.toFixed(1)}" y="${minPillY.toFixed(1)}" width="${minPillW.toFixed(1)}" height="20" rx="6" fill="var(--surface)" stroke="var(--emerald)" stroke-opacity="0.55" />
            <text x="${(minPillX + minPillW / 2).toFixed(1)}" y="${(minPillY + 13.5).toFixed(1)}" fill="var(--emerald-text)" font-size="10.5" text-anchor="middle" font-weight="700" class="mono">${esc(minLabelTxt)}</text>
          </g>
          ${xLabelsSvg}
          ${pointsSvg}
        </svg>
      `;

      const svg = document.getElementById('history-svg');
      const shell = document.getElementById('history-chart-shell');
      const crosshair = document.getElementById('chart-crosshair');

      svg.querySelectorAll('.chart-pt').forEach(g => {
        const showPt = () => {
          const idx = Number(g.dataset.idx);
          const p = pts[idx];
          const px = x(idx);
          const py = y(p.min_price_twd);
          crosshair.setAttribute('x1', px.toFixed(1));
          crosshair.setAttribute('x2', px.toFixed(1));
          crosshair.setAttribute('opacity', '0.75');

          const rect = svg.getBoundingClientRect();
          const shellRect = shell.getBoundingClientRect();
          const leftPx = (px / W) * rect.width + (rect.left - shellRect.left);
          const topPx = (py / H) * rect.height + (rect.top - shellRect.top);
          tooltip.style.left = Math.max(85, Math.min(shellRect.width - 85, leftPx)) + 'px';
          tooltip.style.top = Math.max(60, topPx) + 'px';
          tooltip.innerHTML = `
            <div class="mono" style="font-weight:700;margin-bottom:4px;">${esc(p.checked_day)}</div>
            <div>最低：<strong class="tnum" style="color:var(--emerald-text);">${fmt(p.min_price_twd)}</strong></div>
            <div style="color:var(--muted);">均價：<span class="tnum">${fmt(p.avg_price_twd)}</span> · ${p.sample_count} 筆</div>
          `;
          tooltip.classList.add('show');
        };
        g.addEventListener('mouseenter', showPt);
        g.addEventListener('click', showPt);
      });
      svg.addEventListener('mouseleave', () => {
        crosshair.setAttribute('opacity', '0');
        tooltip.classList.remove('show');
      });
    }

    function openOfferModal(key) {
      const o = (DATA.offers || []).find(item => offerKey(item) === key);
      if (!o) return;
      const [o1, d1] = parseLeg(o.outbound_route, o.origin, o.destination);
      const url = safeUrl(o.booking_url);
      const isSaved = savedMatch(key);

      const priceBreakdownParts = [`主票 ${fmt(o.price_twd)}`];
      if (o.positioning_cost_twd > 0) priceBreakdownParts.push(`接駁 ${fmt(o.positioning_cost_twd)}`);
      if (o.baggage_estimate_twd > 0) priceBreakdownParts.push(`行李 ${fmt(o.baggage_estimate_twd)}`);
      const priceBreakdownTxt = priceBreakdownParts.length > 1
        ? priceBreakdownParts.join(' + ')
        : `${fmt(o.price_twd)}（直含・無額外估算）`;

      document.getElementById('modal-title').textContent = `${o1} → ${d1} 行程與費用拆解`;
      document.getElementById('modal-body').innerHTML = `
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px;">${renderOfferBadges(o)}</div>
        <div class="route-box" style="margin-bottom:14px;">
          <div class="leg-row">
            <div class="airport-end"><span class="iata-code mono">${esc(o1)}</span><span class="city-name">${esc(cityOf(o1) || o1)}</span></div>
            <div class="flight-line">
              <div class="flight-track">${PLANE_SVG}</div>
              <span class="flight-meta-mini">${esc((DATA.labels.strategy || {})[o.strategy] || o.strategy)}</span>
            </div>
            <div class="airport-end right"><span class="iata-code mono">${esc(d1)}</span><span class="city-name">${esc(cityOf(d1) || d1)}</span></div>
          </div>
          ${o.outbound_route && o.outbound_route.includes('/') ? `<div class="return-leg-strip"><span>去程多段：<strong class="mono">${esc(o.outbound_route)}</strong></span><span class="badge b-track" style="font-size:10px;">4段中停台北</span></div>` : ''}
          ${o.inbound_route ? `<div class="return-leg-strip"><span>回程路線：<strong class="mono">${esc(o.inbound_route)}</strong></span><span>${o.trip_days ? o.trip_days + ' 天行程' : ''}</span></div>` : ''}
        </div>

        <div class="modal-stats-grid">
          <div class="mini-stat"><div class="k">出發 / 回程日期</div><div class="mono" style="font-weight:700;margin-top:3px;">${esc(o.depart_date)} → ${esc(o.return_date || '單程')}</div></div>
          <div class="mini-stat"><div class="k">有效總價 (TWD)</div><div class="tnum" style="font-size:20px;font-weight:800;color:var(--accent);margin-top:2px;">${fmt(o.effective_price_twd)}</div></div>
          <div class="mini-stat"><div class="k">費用拆解</div><div class="tnum" style="font-weight:600;margin-top:3px;">${esc(priceBreakdownTxt)}</div></div>
          <div class="mini-stat"><div class="k">航空與轉機</div><div style="font-weight:600;margin-top:3px;">${esc((o.airlines || []).join(' / ') || '依訂票頁')} ${o.layover_airports && o.layover_airports.length ? '(' + esc(o.layover_airports.join(', ')) + ')' : ''}</div></div>
        </div>

        ${o.anomaly_reason ? `<div class="verdict-card negative" style="margin-top:0;margin-bottom:12px;font-size:13px;">🔥 異常判讀：${esc(o.anomaly_reason)}</div>` : ''}
        ${o.notes ? `<div style="font-size:12.5px;color:var(--text-2);padding:10px 12px;border-radius:10px;background:var(--surface-elev);border:1px solid var(--border);margin-bottom:12px;">📝 ${esc(o.notes)}</div>` : ''}
        ${(o.warnings && o.warnings.length) ? `<div style="font-size:12px;color:var(--amber-text);padding:10px 12px;border-radius:10px;background:var(--amber-soft);margin-bottom:12px;">⚠️ ${o.warnings.map(esc).join('<br>⚠️ ')}</div>` : ''}

        ${(o.extra_urls && o.extra_urls.length) ? `
          <div style="margin-bottom:14px;">
            <div style="font-size:12px;color:var(--muted);margin-bottom:6px;">接駁段 / 延伸搜尋連結：</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              ${o.extra_urls.map((u, idx) => {
                const su = safeUrl(u);
                return su ? `<a class="btn-ghost" href="${esc(su)}" target="_blank" rel="noopener noreferrer" style="font-size:12px;">接駁段 #${idx + 1} ↗</a>` : '';
              }).join('')}
            </div>
          </div>
        ` : ''}

        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding-top:12px;border-top:1px solid var(--border);">
          <button class="btn-ghost" data-save-key="${esc(key)}">${isSaved ? '★ 已在收藏中' : '☆ 加入收藏清單'}</button>
          ${url ? `<a class="btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer">前往 Google Flights 訂票 ↗</a>` : ''}
        </div>
      `;
      document.getElementById('modal-backdrop').classList.add('open');
    }

    function openQuotaModal() {
      const q = DATA.quota || {};
      const used = Number(q.monthly_used || 0);
      const limit = Number(q.monthly_limit || 0);
      const pct = limit > 0 ? Math.max(0, Math.min(100, Math.round((used / limit) * 100))) : 0;
      document.getElementById('modal-title').textContent = 'SerpAPI 250 次/月智慧配額控管';
      document.getElementById('modal-body').innerHTML = `
        <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:14px;">
          <div class="mini-stat"><div class="k">本月已用 / 上限</div><div class="v mono">${q.monthly_used ?? 0} / ${q.monthly_limit ?? 250}</div></div>
          <div class="mini-stat"><div class="k">本月剩餘配額</div><div class="v mono" style="color:var(--emerald-text);">${q.monthly_remaining ?? 0}</div></div>
          <div class="mini-stat"><div class="k">今日已用 / 日限額</div><div class="v mono">${q.daily_used ?? 0} / ${q.daily_limit ?? 8}</div></div>
          <div class="mini-stat"><div class="k">建議每日節奏</div><div class="v mono">${q.recommended_daily_pace ?? 8} 次/天</div></div>
        </div>
        <div style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--muted);margin-bottom:6px;">
            <span>本月本機預算使用率</span><strong class="mono">${pct}%</strong>
          </div>
          <div style="height:10px;border-radius:99px;background:var(--surface-elev);overflow:hidden;border:1px solid var(--border);">
            <div style="width:${pct}%;height:100%;background:linear-gradient(90deg,var(--emerald),var(--accent));"></div>
          </div>
        </div>
        <div style="font-size:12.5px;color:var(--muted);line-height:1.6;">
          • <strong>外部 BUG / 商務艙雷達</strong>（每 5 分鐘排程）與 <strong>航司 airTRFX</strong> 皆為 0 配額消耗。<br>
          • <strong>Discord Webhook</strong> 無月配額上限，僅受短時間速率控管保護。<br>
          • <strong>SerpAPI</strong> 依剩餘天數分配查詢，保留 6 次緩衝。此處為本機紀錄，帳戶餘額請以 SerpApi 為準。
        </div>
      `;
      document.getElementById('modal-backdrop').classList.add('open');
    }

    function savedMatch(key) {
      const prefix = key.slice(0,key.lastIndexOf('|')+1);
      return [...STATE.savedKeys].find(k => typeof k === 'string' && k.startsWith(prefix));
    }

    function renderSavedDrawer() {
      const box = document.getElementById('saved-drawer-list');
      const items = (DATA.offers || []).filter(o => savedMatch(offerKey(o)));
      if (!items.length) {
        box.innerHTML = '<div class="empty-state" style="padding:36px 14px;"><div class="empty-title">尚未收藏任何行程</div><div style="font-size:12.5px;">點擊任一票價卡片右上角的 ☆ 即可加入比較。</div></div>';
        return;
      }
      box.innerHTML = items.map(o => {
        const key = offerKey(o);
        const url = safeUrl(o.booking_url);
        return `
          <div class="card" style="padding:13px 14px;">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div>
                <div class="mono" style="font-weight:800;font-size:15px;">${esc(o.outbound_route || o.origin + '-' + o.destination)}</div>
                <div class="mono" style="font-size:12px;color:var(--muted);">${esc(o.depart_date)} → ${esc(o.return_date || '單程')}</div>
              </div>
              <div class="tnum" style="font-weight:800;font-size:16px;color:var(--accent);">${fmt(o.effective_price_twd)}</div>
            </div>
            <div style="display:flex;gap:5px;flex-wrap:wrap;margin:8px 0;">${renderOfferBadges(o)}</div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <button class="btn-ghost" data-save-key="${esc(key)}" style="padding:5px 9px;font-size:11.5px;">移除</button>
              <div style="display:flex;gap:6px;">
                <button class="btn-ghost" data-detail-key="${esc(key)}" style="padding:5px 9px;font-size:11.5px;">詳情</button>
                ${url ? `<a class="btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer" style="padding:5px 10px;font-size:11.5px;">訂票 ↗</a>` : ''}
              </div>
            </div>
          </div>
        `;
      }).join('');
    }

    function resetAllFilters() {
      STATE.preset = 'all';
      STATE.visibleLimit = 24;
      ['f-strategy', 'f-cabin', 'f-region', 'f-month', 'f-route', 'f-maxprice', 'f-query'].forEach(id => {
        document.getElementById(id).value = '';
      });
      document.getElementById('f-cn').value = 'all';
      document.getElementById('f-sort').value = 'effective_asc';
      document.querySelectorAll('#preset-row .preset-chip').forEach(c => {
        c.classList.toggle('active', c.dataset.preset === 'all');
      });
      renderDeals();
    }

    function syncViewButtons() {
      document.getElementById('view-cards-btn').classList.toggle('active', STATE.viewMode === 'cards');
      document.getElementById('view-table-btn').classList.toggle('active', STATE.viewMode === 'table');
    }

    function renderAll() {
      syncThemeIcon();
      syncViewButtons();
      renderHeaderAndKPI();
      populateFilterOptions();
      renderSpotlight();
      renderDeals();
      renderRadar();
      renderExHub();
      renderReverse();
      renderHistoryChart();
      updateSavedBadge();
    }

    // Event Delegation & Bindings
    document.querySelectorAll('.tab-btn').forEach(btn => {
      btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    document.getElementById('theme-toggle').addEventListener('click', () => {
      const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', next);
      try { localStorage.setItem('fc_theme_v1', next); } catch (_) {}
      syncThemeIcon();
    });

    document.getElementById('quota-trigger').addEventListener('click', openQuotaModal);
    document.getElementById('modal-close').addEventListener('click', () => document.getElementById('modal-backdrop').classList.remove('open'));
    document.getElementById('modal-backdrop').addEventListener('click', (e) => {
      if (e.target.id === 'modal-backdrop') e.currentTarget.classList.remove('open');
    });

    document.getElementById('open-saved-btn').addEventListener('click', () => {
      renderSavedDrawer();
      document.getElementById('drawer-backdrop').classList.add('open');
    });
    document.getElementById('drawer-close').addEventListener('click', () => document.getElementById('drawer-backdrop').classList.remove('open'));
    document.getElementById('drawer-backdrop').addEventListener('click', (e) => {
      if (e.target.id === 'drawer-backdrop') e.currentTarget.classList.remove('open');
    });
    document.getElementById('clear-saved-btn').addEventListener('click', () => {
      STATE.savedKeys.clear();
      persistSaved();
      renderSavedDrawer();
      renderDeals();
      showToast('已清空收藏清單');
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const modal = document.getElementById('modal-backdrop');
        const drawer = document.getElementById('drawer-backdrop');
        if (modal.classList.contains('open')) {
          modal.classList.remove('open');
        } else if (drawer.classList.contains('open')) {
          drawer.classList.remove('open');
        }
        return;
      }
      if ((e.key === 'Enter' || e.key === ' ') && e.target.closest && e.target.closest('[data-hub-select]')) {
        e.preventDefault();
        const code = e.target.closest('[data-hub-select]').dataset.hubSelect;
        STATE.selectedExHub = (STATE.selectedExHub === code) ? '' : code;
        renderExHub();
      }
    });

    document.getElementById('kpi-grid').addEventListener('click', (e) => {
      const card = e.target.closest('[data-kpi-action]');
      if (!card) return;
      const act = card.dataset.kpiAction;
      if (act === 'radar') {
        switchTab('radar');
        return;
      }
      switchTab('deals');
      resetAllFilters();
      let toastMsg = '';
      if (act === 'deals') {
        STATE.preset = 'deals';
        toastMsg = '已篩選：BUG / 達入手價';
      } else if (act === 'eu_econ') {
        STATE.preset = '';
        document.getElementById('f-region').value = 'europe';
        document.getElementById('f-cabin').value = 'economy';
        toastMsg = '已篩選：歐洲經濟艙';
      } else if (act === 'eu_prem') {
        STATE.preset = 'premium';
        document.getElementById('f-region').value = 'europe';
        toastMsg = '已篩選：歐洲商務 / 豪經艙';
      } else if (act === 'asia_econ') {
        STATE.preset = '';
        document.getElementById('f-region').value = 'asia';
        document.getElementById('f-cabin').value = 'economy';
        toastMsg = '已篩選：亞洲經濟艙';
      }
      document.querySelectorAll('#preset-row .preset-chip').forEach(c => {
        c.classList.toggle('active', c.dataset.preset === STATE.preset);
      });
      renderDeals();
      if (toastMsg) showToast(toastMsg);
    });

    document.getElementById('preset-row').addEventListener('click', (e) => {
      const chip = e.target.closest('[data-preset]');
      if (!chip) return;
      const nextPreset = chip.dataset.preset;
      STATE.preset = nextPreset;
      STATE.visibleLimit = 24;
      if (nextPreset === 'all' || nextPreset === 'saved') {
        document.getElementById('f-region').value = '';
        document.getElementById('f-cabin').value = '';
        document.getElementById('f-strategy').value = '';
        document.getElementById('f-cn').value = 'all';
      } else if (nextPreset === 'eu' || nextPreset === 'asia') {
        document.getElementById('f-region').value = '';
      } else if (nextPreset === 'premium' && document.getElementById('f-cabin').value === 'economy') {
        document.getElementById('f-cabin').value = '';
      } else if (nextPreset === 'no_cn' && document.getElementById('f-cn').value === 'only') {
        document.getElementById('f-cn').value = 'all';
      } else if (nextPreset === 'exhub') {
        const sVal = document.getElementById('f-strategy').value;
        if (sVal && !sVal.startsWith('ex_hub')) document.getElementById('f-strategy').value = '';
      }
      document.querySelectorAll('#preset-row .preset-chip').forEach(c => c.classList.toggle('active', c === chip));
      renderDeals();
    });

    ['f-strategy', 'f-cabin', 'f-cn', 'f-region', 'f-month', 'f-route', 'f-maxprice', 'f-query', 'f-sort'].forEach(id => {
      const el = document.getElementById(id);
      const handler = () => { STATE.visibleLimit = 24; renderDeals(); };
      el.addEventListener('input', handler);
      el.addEventListener('change', handler);
    });

    document.getElementById('reset-filters-btn').addEventListener('click', () => {
      resetAllFilters();
      showToast('已重設全部篩選條件');
    });

    ['view-cards-btn', 'view-table-btn'].forEach(id => {
      document.getElementById(id).addEventListener('click', (e) => {
        STATE.viewMode = e.currentTarget.dataset.view;
        try { localStorage.setItem('fc_view_v1', STATE.viewMode); } catch (_) {}
        syncViewButtons();
        renderDeals();
      });
    });

    // Global delegated handlers for Save / Detail / Pagination / ExHub select
    document.addEventListener('click', (e) => {
      const saveBtn = e.target.closest('[data-save-key]');
      if (saveBtn) {
        const key = saveBtn.dataset.saveKey;
        if (savedMatch(key)) {
          STATE.savedKeys.delete(savedMatch(key));
          showToast('已從收藏清單移除');
        } else {
          STATE.savedKeys.add(key);
          showToast('⭐ 已加入收藏清單');
        }
        persistSaved();
        renderDeals();
        if (document.getElementById('drawer-backdrop').classList.contains('open')) renderSavedDrawer();
        if (document.getElementById('modal-backdrop').classList.contains('open')) openOfferModal(key);
        return;
      }

      const detailBtn = e.target.closest('[data-detail-key]');
      if (detailBtn) {
        openOfferModal(detailBtn.dataset.detailKey);
        return;
      }

      if (e.target.id === 'load-more-btn') {
        STATE.visibleLimit += 24;
        renderDeals();
        return;
      }
      if (e.target.id === 'load-all-btn') {
        STATE.visibleLimit = 9999;
        renderDeals();
        return;
      }
      if (e.target.id === 'empty-reset-btn') {
        resetAllFilters();
        return;
      }

      const hubCard = e.target.closest('[data-hub-select]');
      if (hubCard) {
        const code = hubCard.dataset.hubSelect;
        STATE.selectedExHub = (STATE.selectedExHub === code) ? '' : code;
        renderExHub();
        return;
      }
    });

    document.getElementById('exhub-clear-hub').addEventListener('click', () => {
      STATE.selectedExHub = '';
      renderExHub();
    });

    ['r-query', 'r-cabin', 'r-onlybug', 'r-cn'].forEach(id => {
      const el = document.getElementById(id);
      el.addEventListener('input', renderRadar);
      el.addEventListener('change', renderRadar);
    });

    document.getElementById('reverse-presets').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-rp]');
      if (!btn) return;
      const [hub, anchor, rev, std] = btn.dataset.rp.split(',');
      document.getElementById('c-hub').value = hub;
      document.getElementById('c-anchor').value = anchor;
      document.getElementById('c-rev').value = rev;
      document.getElementById('c-std').value = std;
      recalcNested();
      showToast(`已套用 ${hub} 雙趟嵌套範本`);
    });

    ['c-hub', 'c-anchor', 'c-rev', 'c-std', 'c-d1', 'c-d2', 'c-d3', 'c-d4'].forEach(id => {
      const el = document.getElementById(id);
      el.addEventListener('input', recalcNested);
      el.addEventListener('change', recalcNested);
    });

    document.getElementById('h-route').addEventListener('change', renderHistoryChart);

    function fetchFreshData(isManual) {
      if (!location.protocol.startsWith('http')) {
        if (isManual) showToast('目前為本機離線模式，已顯示內嵌最新資料');
        return;
      }
      fetch('./data.json', { cache: 'no-store' })
        .then(r => r.ok ? r.json() : null)
        .then(fresh => {
          if (fresh && fresh.summary) {
            DATA = fresh;
            renderAll();
            if (isManual) showToast('✅ 已同步最新票價資料');
          }
        })
        .catch(() => {
          if (isManual) showToast('暫時無法連線至 data.json');
        });
    }

    document.getElementById('refresh-data-btn').addEventListener('click', () => fetchFreshData(true));

    renderAll();
    fetchFreshData(false);
  })();
  </script>
</body>
</html>
"""


def render_dashboard_html(payload: Dict[str, Any]) -> str:
    """Render the self-contained interactive HTML5 dashboard."""
    embedded_json = _safe_json_for_script_tag(payload)
    return _DASHBOARD_HTML_TEMPLATE.replace("__EMBEDDED_JSON__", embedded_json, 1)


def export_static_dashboard(
    *,
    db: FlightDatabase,
    out_dir: Path | str,
    quota_status: Optional[QuotaStatus] = None,
    min_depart_date: str = "2027-03-01",
) -> Path:
    """Write `docs/data.json` and `docs/index.html` and return the index.html path."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    payload = build_dashboard_payload(
        db=db,
        quota_status=quota_status,
        min_depart_date=min_depart_date,
    )
    (out / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    index_path = out / "index.html"
    index_path.write_text(render_dashboard_html(payload), encoding="utf-8")
    return index_path
