"""Static 24/7 Web Dashboard exporter (`docs/index.html` + `docs/data.json`).

Works in two modes seamlessly:
1. Hosted 24/7 for $0 on GitHub Pages (automatically updated by GitHub Actions).
2. Opened locally directly in any browser (`file:///.../docs/index.html`), because
   initial data is embedded safely as JSON in addition to writing `data.json`.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Dict, Optional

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

    eu_econ = [o.effective_price_twd for o in offers if o.region == "europe" and o.cabin == "economy" and o.effective_price_twd > 0]
    eu_prem = [o.effective_price_twd for o in offers if o.region == "europe" and o.cabin in ("business", "premium_economy") and o.effective_price_twd > 0]
    asia_econ = [o.effective_price_twd for o in offers if o.region == "asia" and o.cabin == "economy" and o.effective_price_twd > 0]

    summary = {
        "generated_at": utc_now_iso(),
        "latest_fare_checked_at": max((o.checked_at for o in offers), default=None),
        "latest_nonlegacy_fare_checked_at": max((o.checked_at for o in offers if o.source != "romewatch_legacy"), default=None),
        "min_depart_date": min_depart_date,
        "total_offers": len(offers),
        "total_deals": sum(1 for o in offers if o.is_deal),
        "total_bug_candidates": sum(1 for o in offers if o.is_bug_candidate),
        "total_external_alerts": len(bug_alerts),
        "total_premium_alerts": sum(1 for a in bug_alerts if a.is_premium),
        "total_cn_tagged": sum(1 for o in offers if o.is_chinese_carrier or o.transits_mainland_china),
        "cheapest_eu_economy_twd": min(eu_econ) if eu_econ else None,
        "cheapest_eu_premium_twd": min(eu_prem) if eu_prem else None,
        "cheapest_asia_economy_twd": min(asia_econ) if asia_econ else None,
        "total_db_observations": db.count_offers(),
    }

    return {
        "summary": summary,
        "quota": quota_status.to_dict() if quota_status else {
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
        "offers": [{**o.to_dict(), "booking_url": _public_url(o.booking_url), "extra_urls": [u for u in o.extra_urls if _public_url(u)]} for o in offers],
        "bug_alerts": [{**a.to_dict(), "url": _public_url(a.url)} for a in bug_alerts],
        "history": history,
    }


def _safe_json_for_script_tag(obj: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> tag."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def render_dashboard_html(payload: Dict[str, Any]) -> str:
    """Render the self-contained interactive HTML5 dashboard."""
    embedded_json = _safe_json_for_script_tag(payload)
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>✈️ 台灣機票管家 24/7 網頁看板｜歐洲・亞洲・外站・相反・商務艙/BUG</title>
  <style>
    :root {{
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-2: #273449;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #22c55e;
      --red: #ef4444;
      --amber: #f59e0b;
      --purple: #a855f7;
      --gold: #eab308;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .container {{ max-width: 1380px; margin: 0 auto; padding: 20px; }}
    header {{
      background: linear-gradient(135deg, #0c4a6e, #1e3a8a 60%, #312e81);
      border-bottom: 1px solid var(--border);
      padding: 22px 24px;
    }}
    .header-inner {{ max-width: 1380px; margin: 0 auto; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 16px; align-items: center; }}
    h1 {{ margin: 0; font-size: 24px; letter-spacing: 0.3px; }}
    .subtitle {{ color: #cbd5e1; font-size: 13px; margin-top: 4px; }}
    .quota-pill {{
      background: rgba(15, 23, 42, 0.65);
      border: 1px solid rgba(148, 163, 184, 0.35);
      padding: 10px 14px;
      border-radius: 10px;
      font-size: 12px;
      min-width: 240px;
    }}
    .progress-bar {{ height: 6px; background: #334155; border-radius: 99px; overflow: hidden; margin-top: 6px; }}
    .progress-fill {{ height: 100%; background: linear-gradient(90deg, var(--green), var(--accent)); transition: width 0.3s; }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 12px;
      margin-bottom: 20px;
    }}
    .kpi-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px 16px;
    }}
    .kpi-label {{ font-size: 12px; color: var(--muted); }}
    .kpi-value {{ font-size: 24px; font-weight: 700; margin-top: 4px; }}
    .kpi-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}

    .tabs {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 16px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 10px;
    }}
    .tab-btn {{
      background: var(--surface);
      color: var(--muted);
      border: 1px solid var(--border);
      padding: 8px 16px;
      border-radius: 8px;
      cursor: pointer;
      font-size: 14px;
      font-weight: 600;
    }}
    .tab-btn.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
    }}
    .tab-panel {{ display: none; }}
    .tab-panel.active {{ display: block; }}

    .filter-bar {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 10px;
      margin-bottom: 16px;
    }}
    .filter-group label {{ display: block; font-size: 11px; color: var(--muted); margin-bottom: 4px; }}
    .filter-group select, .filter-group input {{
      width: 100%;
      padding: 7px 9px;
      border-radius: 7px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 13px;
    }}

    .table-wrap {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow-x: auto;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th {{
      text-align: left;
      padding: 11px 12px;
      background: var(--surface-2);
      color: var(--muted);
      font-size: 12px;
      white-space: nowrap;
      border-bottom: 1px solid var(--border);
    }}
    td {{
      padding: 11px 12px;
      border-bottom: 1px solid rgba(51, 65, 85, 0.65);
      vertical-align: top;
    }}
    tr:hover {{ background: rgba(56, 189, 248, 0.05); }}

    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      margin: 2px 4px 2px 0;
      white-space: nowrap;
    }}
    .b-cn {{ background: rgba(239, 68, 68, 0.22); color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.6); }}
    .b-bug {{ background: #dc2626; color: #fff; }}
    .b-deal {{ background: rgba(34, 197, 94, 0.2); color: #86efac; border: 1px solid rgba(34, 197, 94, 0.5); }}
    .b-biz {{ background: rgba(234, 179, 8, 0.22); color: #fde047; border: 1px solid rgba(234, 179, 8, 0.55); }}
    .b-pe {{ background: rgba(168, 85, 247, 0.22); color: #d8b4fe; border: 1px solid rgba(168, 85, 247, 0.55); }}
    .b-econ {{ background: rgba(56, 189, 248, 0.16); color: #7dd3fc; }}
    .b-lcc {{ background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.5); }}
    .b-track {{ background: rgba(148, 163, 184, 0.18); color: #e2e8f0; }}

    .btn-book {{
      display: inline-block;
      padding: 6px 11px;
      background: #0284c7;
      color: #fff !important;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 600;
      white-space: nowrap;
    }}
    .btn-book:hover {{ background: #0369a1; text-decoration: none; }}

    .card-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .card h3 {{ margin: 0 0 8px 0; font-size: 16px; }}
    .alert-item {{
      border-left: 4px solid var(--accent);
      background: var(--surface);
      border-radius: 8px;
      padding: 12px 14px;
      margin-bottom: 10px;
    }}
    .alert-item.bug {{ border-left-color: var(--red); }}
    .alert-item.prem {{ border-left-color: var(--gold); }}

    .calc-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin: 12px 0; }}
    .calc-result {{
      background: rgba(34, 197, 94, 0.12);
      border: 1px solid rgba(34, 197, 94, 0.45);
      border-radius: 10px;
      padding: 14px;
      margin-top: 12px;
    }}
    .notice-box {{
      background: rgba(245, 158, 11, 0.1);
      border-left: 4px solid var(--amber);
      padding: 12px 14px;
      border-radius: 8px;
      font-size: 13px;
      margin-bottom: 14px;
    }}
    .empty-state {{ text-align: center; padding: 36px 16px; color: var(--muted); }}
    footer {{ text-align: center; color: var(--muted); font-size: 12px; padding: 24px 0 36px; }}
  </style>
</head>
<body>
  <header>
    <div class="header-inner">
      <div>
        <h1>✈️ 台灣機票管家 24/7 網頁看板</h1>
        <div class="subtitle">
          範圍：2027-03-01 起全範圍（0–6 個月 &amp; 6–11 個月）｜台北出發・外站・相反・亞洲便宜・商務/豪經・BUG 雷達｜🇨🇳 陸籍航空清楚標示
        </div>
      </div>
      <div class="quota-pill" id="quota-box">載入配額中...</div>
    </div>
  </header>

  <div class="container">
    <div class="kpi-grid" id="kpi-grid"></div>

    <div class="tabs" role="tablist">
      <button class="tab-btn active" data-tab="deals">✈️ 票價總覽看板</button>
      <button class="tab-btn" data-tab="radar">🔥 BUG / 商務 / 豪經雷達</button>
      <button class="tab-btn" data-tab="exhub">🛫 外站 &amp; BR/CI/JX 4段票</button>
      <button class="tab-btn" data-tab="reverse">🔁 相反機票雙趟計算機</button>
      <button class="tab-btn" data-tab="history">📈 歷史價格走勢</button>
    </div>

    <!-- TAB 1: ALL DEALS -->
    <section id="tab-deals" class="tab-panel active">
      <div class="filter-bar">
        <div class="filter-group">
          <label for="f-strategy">策略類型</label>
          <select id="f-strategy"><option value="">全部策略</option></select>
        </div>
        <div class="filter-group">
          <label for="f-cabin">艙等</label>
          <select id="f-cabin">
            <option value="">全部艙等</option>
            <option value="economy">經濟艙</option>
            <option value="premium_economy">豪經艙</option>
            <option value="business">商務艙</option>
            <option value="first">頭等艙</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="f-cn">🇨🇳 陸籍航空篩選</label>
          <select id="f-cn">
            <option value="all">接受陸籍（清楚標示 🇨🇳）</option>
            <option value="exclude">僅看非陸籍航空</option>
            <option value="only">僅看陸籍／中國轉機</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="f-region">區域</label>
          <select id="f-region">
            <option value="">全部區域</option>
            <option value="europe">歐洲</option>
            <option value="asia">亞洲</option>
            <option value="other">其他</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="f-month">出發月份（2027-03 起）</label>
          <select id="f-month"><option value="">全部月份</option></select>
        </div>
        <div class="filter-group">
          <label for="f-maxprice">最高預算 (TWD)</label>
          <input id="f-maxprice" type="number" min="0" step="1000" placeholder="例如 30000" />
        </div>
        <div class="filter-group">
          <label for="f-query">關鍵字（機場 / 航司）</label>
          <input id="f-query" type="text" placeholder="FCO, MXP, HKG, EVA..." />
        </div>
        <div class="filter-group">
          <label for="f-sort">排序方式</label>
          <select id="f-sort">
            <option value="effective_asc">有效總價（低→高）</option>
            <option value="depart_asc">出發日期（近→遠）</option>
            <option value="bug_first">BUG / 達標優先</option>
          </select>
        </div>
      </div>

      <div id="deals-count" style="font-size:13px;color:var(--muted);margin-bottom:8px;"></div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>航線 / 策略 / 標籤</th>
              <th>日期（天數）</th>
              <th>航空公司 / 轉機</th>
              <th style="text-align:right;">有效總價 (TWD)</th>
              <th style="text-align:center;">訂票</th>
            </tr>
          </thead>
          <tbody id="deals-tbody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 2: BUG & PREMIUM RADAR -->
    <section id="tab-radar" class="tab-panel">
      <div class="filter-bar">
        <div class="filter-group">
          <label for="r-cabin">雷達艙等篩選</label>
          <select id="r-cabin">
            <option value="">全部艙等</option>
            <option value="business">💼 商務艙</option>
            <option value="premium_economy">✨ 豪經艙</option>
            <option value="first">👑 頭等艙</option>
            <option value="economy">經濟艙 / BUG</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="r-onlybug">類型篩選</label>
          <select id="r-onlybug">
            <option value="all">全部情報（BUG + 商務/豪經）</option>
            <option value="bug">僅顯示 🔥 BUG / 異常低價</option>
            <option value="premium">僅顯示 💼 商務/豪經/頭等</option>
          </select>
        </div>
        <div class="filter-group">
          <label for="r-cn">陸籍篩選</label>
          <select id="r-cn">
            <option value="all">全部（標示陸籍）</option>
            <option value="exclude">排除陸籍</option>
          </select>
        </div>
      </div>
      <div id="radar-list"></div>
    </section>

    <!-- TAB 3: EX-HUB & 4-LEG RULES -->
    <section id="tab-exhub" class="tab-panel">
      <div class="notice-box" id="exhub-rules-box"></div>
      <h3 style="margin-top:0;">各外站接駁基準成本與簽證提醒</h3>
      <div class="card-grid" id="exhub-profiles-grid"></div>
      <h3 style="margin-top:20px;">最新外站報價（已自動加計接駁成本）</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>外站行程 / 標籤</th>
              <th>日期</th>
              <th>主票 / 接駁</th>
              <th style="text-align:right;">合計 (不含宿)</th>
              <th style="text-align:center;">訂票</th>
            </tr>
          </thead>
          <tbody id="exhub-tbody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 4: REVERSE DUAL-TRIP CALCULATOR -->
    <section id="tab-reverse" class="tab-panel">
      <div class="card-grid">
        <div class="card">
          <h3>🔁 亞洲／長程「相反機票」雙趟嵌套計算機</h3>
          <div style="font-size:12px;color:var(--muted);">
            原理：票 A（長效母票 TPE→外站＋第二趟回程）＋ 票 B（反向子票 第一趟回程＋第二趟去程），拆出兩趟完整出國並降低單趟均價。
          </div>
          <div class="calc-grid">
            <div class="filter-group">
              <label>目的地 / 外站機場</label>
              <input id="c-hub" value="NRT" />
            </div>
            <div class="filter-group">
              <label>票 A：長效母票 (TPE↔HUB, TWD)</label>
              <input id="c-anchor" type="number" value="11500" />
            </div>
            <div class="filter-group">
              <label>票 B：反向子票 (HUB↔TPE, TWD)</label>
              <input id="c-rev" type="number" value="7800" />
            </div>
            <div class="filter-group">
              <label>一般台北直購單趟來回基準價 (TWD)</label>
              <input id="c-std" type="number" value="11800" />
            </div>
            <div class="filter-group">
              <label>第一趟去程 (票A去)</label>
              <input id="c-d1" type="date" value="2027-04-01" />
            </div>
            <div class="filter-group">
              <label>第一趟回程 (票B去)</label>
              <input id="c-d2" type="date" value="2027-04-06" />
            </div>
            <div class="filter-group">
              <label>第二趟去程 (票B回)</label>
              <input id="c-d3" type="date" value="2027-06-10" />
            </div>
            <div class="filter-group">
              <label>第二趟回程 (票A回)</label>
              <input id="c-d4" type="date" value="2027-06-15" />
            </div>
          </div>
          <div class="calc-result" id="calc-output"></div>
        </div>

        <div class="card">
          <h3>🇪🇺 歐洲出發反向白名單 (EUR → TPE → EUR)</h3>
          <div style="font-size:13px;color:var(--muted);margin-bottom:10px;">
            以下歐洲城市出發往台北之商務艙／豪經艙／經濟艙常較台北出發便宜 25%–50%，系統會自動輪巡監控：
          </div>
          <div id="eur-whitelist-badges"></div>
          <div style="margin-top:14px;" id="reverse-offers-mini"></div>
        </div>
      </div>
    </section>

    <!-- TAB 5: PRICE HISTORY SVG CHART -->
    <section id="tab-history" class="tab-panel">
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px;">
          <h3 style="margin:0;">📈 歷史最低價走勢（含 RomeWatch 匯入基準）</h3>
          <select id="h-route" style="padding:6px 10px;border-radius:7px;background:var(--bg);color:var(--text);border:1px solid var(--border);"></select>
        </div>
        <div id="history-chart" style="width:100%;overflow-x:auto;"></div>
      </div>
    </section>

    <footer>
      Flight Concierge 24/7 自動產出 • 更新時間：<span id="gen-time"></span> •
      Discord Webhook 免費無月配額限制（程式已內建速率退避）• SerpAPI 免費額度 250 次/月智慧配額控管
    </footer>
  </div>

  <script id="embedded-data" type="application/json">{embedded_json}</script>
  <script>
  (function() {{
    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m]));
    const fmt = (n) => (n == null || isNaN(n)) ? '-' : 'NT$' + Number(n).toLocaleString('zh-TW');

    let DATA = JSON.parse(document.getElementById('embedded-data').textContent);

    // If served over HTTP(S), try refreshing data.json transparently
    if (location.protocol.startsWith('http')) {{
      fetch('./data.json', {{ cache: 'no-store' }})
        .then(r => r.ok ? r.json() : null)
        .then(fresh => {{ if (fresh && fresh.summary) {{ DATA = fresh; renderAll(); }} }})
        .catch(() => {{}});
    }}

    function cabinBadge(c) {{
      const label = (DATA.labels.cabin || {{}})[c] || c;
      const cls = c === 'business' || c === 'first' ? 'b-biz' : (c === 'premium_economy' ? 'b-pe' : 'b-econ');
      return `<span class="badge ${{cls}}">${{esc(label)}}</span>`;
    }}

    function renderHeaderAndKPI() {{
      const s = DATA.summary || {{}};
      const q = DATA.quota || {{}};
      const pct = q.monthly_limit ? Math.min(100, Math.round((q.monthly_used / q.monthly_limit) * 100)) : 0;
      document.getElementById('quota-box').innerHTML = `
        <div><strong>SerpAPI 月配額</strong>：${{q.monthly_used}} / ${{q.monthly_limit}}（剩餘 <strong>${{q.monthly_remaining}}</strong> 次）</div>
        <div style="color:var(--muted);margin-top:2px;">今日已用：${{q.daily_used}} / ${{q.daily_limit}}｜建議日配額：${{q.recommended_daily_pace}}/天</div>
        <div class="progress-bar"><div class="progress-fill" style="width:${{pct}}%"></div></div>
      `;
      document.getElementById('gen-time').textContent = s.generated_at || '-';

      const kpis = [
        ['有效報價數', s.total_offers ?? 0, `資料庫累計 ${{s.total_db_observations ?? 0}} 筆`],
        ['★ 達入手價', s.total_deals ?? 0, `含 🔥 BUG 候選 ${{s.total_bug_candidates ?? 0}} 筆`],
        ['🔥 外部雷達情報', s.total_external_alerts ?? 0, `商務/豪經情報 ${{s.total_premium_alerts ?? 0}} 則`],
        ['歐洲經濟艙最低', fmt(s.cheapest_eu_economy_twd), '2027-03 起全範圍'],
        ['歐洲商務/豪經最低', fmt(s.cheapest_eu_premium_twd), '商務艙 & 豪經艙監控'],
        ['亞洲經濟艙最低', fmt(s.cheapest_asia_economy_twd), `🇨🇳 陸籍標示 ${{s.total_cn_tagged ?? 0}} 筆`],
      ];
      document.getElementById('kpi-grid').innerHTML = kpis.map(([l, v, sub]) => `
        <div class="kpi-card">
          <div class="kpi-label">${{esc(l)}}</div>
          <div class="kpi-value">${{esc(v)}}</div>
          <div class="kpi-sub">${{esc(sub)}}</div>
        </div>
      `).join('');
    }}

    function populateFilterOptions() {{
      const stratSel = document.getElementById('f-strategy');
      const curS = stratSel.value;
      const strategies = Object.entries(DATA.labels.strategy || {{}});
      stratSel.innerHTML = '<option value="">全部策略</option>' + strategies.map(([k, v]) => `<option value="${{esc(k)}}">${{esc(v)}}</option>`).join('');
      stratSel.value = curS;

      const monthSel = document.getElementById('f-month');
      const curM = monthSel.value;
      const months = Array.from(new Set((DATA.offers || []).map(o => (o.depart_date || '').slice(0, 7)).filter(Boolean))).sort();
      monthSel.innerHTML = '<option value="">全部月份 (2027-03 起)</option>' + months.map(m => `<option value="${{esc(m)}}">${{esc(m)}}</option>`).join('');
      monthSel.value = curM;
    }}

    function renderDealsTable() {{
      const strat = document.getElementById('f-strategy').value;
      const cabin = document.getElementById('f-cabin').value;
      const cnMode = document.getElementById('f-cn').value;
      const region = document.getElementById('f-region').value;
      const month = document.getElementById('f-month').value;
      const maxP = Number(document.getElementById('f-maxprice').value || 0);
      const q = (document.getElementById('f-query').value || '').trim().toLowerCase();
      const sortMode = document.getElementById('f-sort').value;

      let rows = (DATA.offers || []).filter(o => {{
        const isCn = Boolean(o.is_chinese_carrier || o.transits_mainland_china);
        if (strat && o.strategy !== strat) return false;
        if (cabin && o.cabin !== cabin) return false;
        if (cnMode === 'exclude' && isCn) return false;
        if (cnMode === 'only' && !isCn) return false;
        if (region && o.region !== region) return false;
        if (month && !(o.depart_date || '').startsWith(month)) return false;
        if (maxP > 0 && o.effective_price_twd > maxP) return false;
        if (q) {{
          const hay = [o.origin, o.destination, o.outbound_route, o.inbound_route, (o.airlines||[]).join(' '), o.notes, o.cn_badge].join(' ').toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});

      rows.sort((a, b) => {{
        if (sortMode === 'depart_asc') return (a.depart_date || '').localeCompare(b.depart_date || '') || (a.effective_price_twd - b.effective_price_twd);
        if (sortMode === 'bug_first') return (Number(b.is_bug_candidate) - Number(a.is_bug_candidate)) || (Number(b.is_deal) - Number(a.is_deal)) || (a.effective_price_twd - b.effective_price_twd);
        return a.effective_price_twd - b.effective_price_twd;
      }});

      document.getElementById('deals-count').textContent = `顯示 ${{rows.length}} 筆符合條件的票價（共 ${{ (DATA.offers || []).length }} 筆）`;
      const tbody = document.getElementById('deals-tbody');
      if (!rows.length) {{
        tbody.innerHTML = '<tr><td colspan="5" class="empty-state">目前沒有符合篩選條件的票價，可放寬篩選或等待下一次 24/7 自動掃描。</td></tr>';
        return;
      }}

      tbody.innerHTML = rows.map(o => {{
        const badges = [];
        if (o.is_bug_candidate) badges.push('<span class="badge b-bug">🔥 BUG 候選</span>');
        else if (o.is_deal) badges.push('<span class="badge b-deal">★ 達入手價</span>');
        badges.push(cabinBadge(o.cabin));
        badges.push(`<span class="badge b-track">${{esc((DATA.labels.track || {{}})[o.track] || o.track)}}</span>`);
        if (o.is_chinese_carrier || o.transits_mainland_china) {{
          badges.push(`<span class="badge b-cn">${{esc(o.cn_badge || '🇨🇳 陸籍航空')}}</span>`);
        }}
        if (o.is_lcc) {{
          badges.push(`<span class="badge b-lcc">🎒 廉航 +行李 ${{fmt(o.baggage_estimate_twd)}}</span>`);
        }}

        const subPrice = o.positioning_cost_twd > 0
          ? `<div style="font-size:11px;color:var(--muted);">主票 ${{fmt(o.price_twd)}} + 接駁 ${{fmt(o.positioning_cost_twd)}}</div>`
          : (o.baggage_estimate_twd > 0 ? `<div style="font-size:11px;color:var(--muted);">裸票 ${{fmt(o.price_twd)}} + 行李估算</div>` : '');

        const stopTxt = o.stops === 0 ? '直飛' : (o.stops != null ? `${{o.stops}} 轉` : '停靠待確認');
        const layTxt = (o.layover_airports && o.layover_airports.length) ? `<div style="font-size:11px;color:var(--muted);">轉機：${{esc(o.layover_airports.join(', '))}}</div>` : '';
        const btn = o.booking_url ? `<a class="btn-book" href="${{esc(o.booking_url)}}" target="_blank" rel="noopener">前往訂票 ↗</a>` : '-';
        const extraBtns = (o.extra_urls || []).map((u, i) => `<div style="margin-top:4px;"><a style="font-size:11px;" href="${{esc(u)}}" target="_blank" rel="noopener">接駁段連結 #${{i+1}} ↗</a></div>`).join('');

        return `
          <tr>
            <td>
              <div style="font-weight:700;font-size:14px;">${{esc(o.outbound_route || (o.origin+'-'+o.destination))}} ${{o.inbound_route ? ' / ' + esc(o.inbound_route) : ''}}</div>
              <div style="font-size:12px;color:var(--muted);">${{esc((DATA.labels.strategy || {{}})[o.strategy] || o.strategy)}}</div>
              <div style="margin-top:4px;">${{badges.join('')}}</div>
              ${{o.anomaly_reason ? `<div style="font-size:11px;color:#fca5a5;margin-top:3px;">${{esc(o.anomaly_reason)}}</div>` : ''}}
              ${{o.notes ? `<div style="font-size:11px;color:var(--muted);margin-top:3px;">${{esc(o.notes)}}</div>` : ''}}
            </td>
            <td style="white-space:nowrap;">
              <div>${{esc(o.depart_date)}}</div>
              <div style="color:var(--muted);">~ ${{esc(o.return_date || '單程')}}</div>
              <div style="font-size:11px;color:var(--muted);">${{o.trip_days ? o.trip_days + ' 天' : ''}}</div>
            </td>
            <td>
              <div>${{esc((o.airlines || []).join(' / ') || '待確認')}}</div>
              <div style="font-size:11px;color:var(--muted);">${{esc(stopTxt)}}</div>
              ${{layTxt}}
            </td>
            <td style="text-align:right;white-space:nowrap;">
              <div style="font-size:16px;font-weight:700;color:${{o.is_bug_candidate ? '#f87171' : (o.is_deal ? '#4ade80' : 'var(--text)')}};">${{fmt(o.effective_price_twd)}}</div>
              ${{subPrice}}
            </td>
            <td style="text-align:center;">${{btn}}${{extraBtns}}</td>
          </tr>
        `;
      }}).join('');
    }}

    function renderRadar() {{
      const cabin = document.getElementById('r-cabin').value;
      const mode = document.getElementById('r-onlybug').value;
      const cn = document.getElementById('r-cn').value;
      const items = (DATA.bug_alerts || []).filter(a => {{
        if (cabin && a.cabin !== cabin) return false;
        if (mode === 'bug' && !a.is_bug) return false;
        if (mode === 'premium' && !a.is_premium) return false;
        if (cn === 'exclude' && a.is_chinese_carrier) return false;
        return true;
      }});
      const box = document.getElementById('radar-list');
      if (!items.length) {{
        box.innerHTML = '<div class="empty-state">尚無符合條件的 BUG / 商務艙 / 豪經艙雷達情報。GitHub Actions 每 15 分鐘自動巡檢 FlyerTalk 372 &amp; 740 / Secret Flying / PTT。</div>';
        return;
      }}
      box.innerHTML = items.map(a => {{
        const cls = a.is_bug ? 'bug' : (a.is_premium ? 'prem' : '');
        return `
          <div class="alert-item ${{cls}}">
            <div>
              ${{a.is_bug ? '<span class="badge b-bug">🔥 BUG / 異常低價</span>' : ''}}
              ${{cabinBadge(a.cabin)}}
              ${{a.cn_badge ? `<span class="badge b-cn">${{esc(a.cn_badge)}}</span>` : ''}}
              <span class="badge b-track">${{esc(a.source)}}</span>
              <span class="badge b-track">相關度 ${{a.relevance_score}}/100</span>
            </div>
            <div style="font-size:15px;font-weight:700;margin:6px 0 4px;">
              ${{a.url ? `<a href="${{esc(a.url)}}" target="_blank" rel="noopener">${{esc(a.title)}} ↗</a>` : esc(a.title)}}
            </div>
            <div style="font-size:12px;color:var(--muted);">
              價格線索：<strong>${{esc(a.price_hint || '見內文')}}</strong>
              ${{a.price_twd_estimate ? `（估算約 ${{fmt(a.price_twd_estimate)}}）` : ''}}
              ｜ 機場：${{esc((a.matched_airports || []).join(', ') || '-')}}
              ｜ 偵測時間：${{esc(a.discovered_at)}}
            </div>
            ${{a.summary ? `<div style="font-size:12px;margin-top:6px;color:#cbd5e1;">${{esc(a.summary)}}</div>` : ''}}
          </div>
        `;
      }}).join('');
    }}

    function renderExHub() {{
      const rules = (DATA.reference && DATA.reference.br_ci_jx_4leg_rules) || [];
      document.getElementById('exhub-rules-box').innerHTML =
        '<strong>🛫 BR (長榮) / CI (華航) / JX (星宇) 外站 4 段中停台北票規與風險提醒</strong><ul style="margin:6px 0 0 18px;">' +
        rules.map(r => `<li>${{esc(r)}}</li>`).join('') + '</ul>';

      const profiles = (DATA.reference && DATA.reference.ex_hub_profiles) || {{}};
      document.getElementById('exhub-profiles-grid').innerHTML = Object.entries(profiles).map(([code, p]) => `
        <div class="card">
          <h3>${{esc(code)}} ${{esc(p.name)}} ${{p.supports_4leg_tpe_stopover ? '<span class="badge b-deal">支援 4 段中停台北</span>' : ''}}</h3>
          <div style="font-size:13px;">
            單程接駁基準：<strong>${{fmt(p.ow_positioning_twd)}}</strong> ｜ 來回接駁基準：<strong>${{fmt(p.rt_positioning_twd)}}</strong> ｜ 住宿參考：${{fmt(p.hotel_twd)}}
          </div>
          <div style="font-size:12px;color:var(--muted);margin-top:6px;">${{esc(p.visa_note)}}</div>
        </div>
      `).join('');

      const exRows = (DATA.offers || []).filter(o => (o.strategy || '').startsWith('ex_hub'));
      const tb = document.getElementById('exhub-tbody');
      if (!exRows.length) {{
        tb.innerHTML = '<tr><td colspan="5" class="empty-state">尚無外站掃描資料，每日掃描會自動輪巡 HKG / MFM / ICN / BKK / MNL 外站票價。</td></tr>';
        return;
      }}
      tb.innerHTML = exRows.map(o => `
        <tr>
          <td>
            <strong>${{esc(o.outbound_route)}} / ${{esc(o.inbound_route)}}</strong>
            <div style="margin-top:4px;">${{cabinBadge(o.cabin)}} ${{o.cn_badge ? `<span class="badge b-cn">${{esc(o.cn_badge)}}</span>` : ''}}</div>
            <div style="font-size:11px;color:var(--muted);margin-top:3px;">${{esc(o.notes)}}</div>
          </td>
          <td style="white-space:nowrap;">${{esc(o.depart_date)}} ~ ${{esc(o.return_date)}}</td>
          <td style="font-size:12px;">主票 ${{fmt(o.price_twd)}}<br>+ 接駁 ${{fmt(o.positioning_cost_twd)}}</td>
          <td style="text-align:right;font-weight:700;font-size:15px;">${{fmt(o.effective_price_twd)}}</td>
          <td style="text-align:center;">${{o.booking_url ? `<a class="btn-book" href="${{esc(o.booking_url)}}" target="_blank" rel="noopener">訂票 ↗</a>` : '-'}}</td>
        </tr>
      `).join('');
    }}

    function renderReverse() {{
      const whitelist = (DATA.reference && DATA.reference.eur_reverse_origins) || [];
      document.getElementById('eur-whitelist-badges').innerHTML = whitelist.map(c => `<span class="badge b-biz">${{esc(c)}} → TPE</span>`).join('');

      const revOffers = (DATA.offers || []).filter(o => (o.strategy || '').startsWith('reverse_'));
      const box = document.getElementById('reverse-offers-mini');
      if (!revOffers.length) {{
        box.innerHTML = '<div style="font-size:12px;color:var(--muted);">尚無反向票價紀錄，系統將於每日掃描輪巡上述白名單城市。</div>';
      }} else {{
        box.innerHTML = '<strong>最新反向票價：</strong>' + revOffers.slice(0, 6).map(o => `
          <div style="padding:8px 0;border-bottom:1px solid var(--border);font-size:13px;">
            ${{cabinBadge(o.cabin)}} <strong>${{esc(o.origin)}}→${{esc(o.destination)}}</strong> (${{esc(o.depart_date)}}) — <strong>${{fmt(o.effective_price_twd)}}</strong>
            ${{o.cn_badge ? `<span class="badge b-cn">${{esc(o.cn_badge)}}</span>` : ''}}
            ${{o.booking_url ? `<a href="${{esc(o.booking_url)}}" target="_blank" style="margin-left:6px;">查看 ↗</a>` : ''}}
          </div>
        `).join('');
      }}
      recalcNested();
    }}

    function recalcNested() {{
      const hub = (document.getElementById('c-hub').value || 'NRT').toUpperCase();
      const a = Number(document.getElementById('c-anchor').value || 0);
      const r = Number(document.getElementById('c-rev').value || 0);
      const std = Number(document.getElementById('c-std').value || 0);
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
      const dateWarn = validDates
        ? `<div style="font-size:12px;color:#86efac;margin-top:6px;">✅ 嵌套順序正確：票A（${{esc(d1)}} TPE→${{esc(hub)}} / ${{esc(d4)}} ${{esc(hub)}}→TPE）＋ 票B（${{esc(d2)}} ${{esc(hub)}}→TPE / ${{esc(d3)}} TPE→${{esc(hub)}}）</div>`
        : `<div style="font-size:12px;color:#fca5a5;margin-top:6px;">⚠️ 日期順序異常！必須滿足：第一趟去 &lt; 第一趟回 &lt; 第二趟去 &lt; 第二趟回。</div>`;
      document.getElementById('calc-output').innerHTML = `
        <div style="font-size:15px;font-weight:700;">兩趟 ${{esc(hub)}} 總計：${{fmt(total2)}}（平均每趟 ${{fmt(avg1)}}）</div>
        <div style="font-size:13px;margin-top:4px;">
          相比台北直購兩趟（${{fmt(std2)}}）：
          <strong style="color:${{save2 >= 0 ? '#4ade80' : '#f87171'}};">
            ${{save2 >= 0 ? '共省 ' + fmt(save2) + '（每趟省 ' + fmt(save1) + '）' : '反貴 ' + fmt(-save2)}}
          </strong>
        </div>
        ${{dateWarn}}
        <div style="font-size:11px;color:var(--muted);margin-top:6px;">
          建議票 A 與票 B 分開不同航空公司開立，避免同航司嵌套條款風險，並確認票 A 最大停留效期足夠涵蓋兩趟間隔。
        </div>
      `;
    }}

    function renderHistoryChart() {{
      const hist = DATA.history || [];
      const sel = document.getElementById('h-route');
      const routes = Array.from(new Set(hist.map(h => `${{h.route}}|${{h.cabin}}`))).sort();
      if (!routes.length) {{
        sel.innerHTML = '<option value="">無歷史資料</option>';
        document.getElementById('history-chart').innerHTML = '<div class="empty-state">尚無歷史走勢資料。</div>';
        return;
      }}
      const prevVal = sel.value;
      sel.innerHTML = routes.map(rc => {{
        const [rt, cb] = rc.split('|');
        return `<option value="${{esc(rc)}}">${{esc(rt)}} (${{esc((DATA.labels.cabin||{{}})[cb]||cb)}})</option>`;
      }}).join('');
      sel.value = routes.includes(prevVal) ? prevVal : routes[0];
      const chosen = sel.value || routes[0];
      const pts = hist.filter(h => `${{h.route}}|${{h.cabin}}` === chosen);
      if (!pts.length) return;

      const W = 820, H = 260, P = 48;
      const vals = pts.map(p => Number(p.min_price_twd));
      const minV = Math.min(...vals) * 0.92;
      const maxV = Math.max(...vals) * 1.05 || 1;
      const x = (i) => pts.length === 1 ? W / 2 : P + (i / (pts.length - 1)) * (W - 2 * P);
      const y = (v) => H - P - ((v - minV) / Math.max(1, maxV - minV)) * (H - 2 * P);
      const linePath = pts.map((p, i) => `${{i === 0 ? 'M' : 'L'}}${{x(i).toFixed(1)}},${{y(p.min_price_twd).toFixed(1)}}`).join(' ');

      const circles = pts.map((p, i) => `
        <circle cx="${{x(i).toFixed(1)}}" cy="${{y(p.min_price_twd).toFixed(1)}}" r="4" fill="#38bdf8">
          <title>${{esc(p.checked_day)}}: ${{fmt(p.min_price_twd)}} (樣本 ${{p.sample_count}})</title>
        </circle>
      `).join('');

      document.getElementById('history-chart').innerHTML = `
        <svg viewBox="0 0 ${{W}} ${{H}}" style="width:100%;max-width:${{W}}px;height:auto;background:#0f172a;border-radius:8px;">
          <line x1="${{P}}" y1="${{H-P}}" x2="${{W-P}}" y2="${{H-P}}" stroke="#334155" />
          <line x1="${{P}}" y1="${{P}}" x2="${{P}}" y2="${{H-P}}" stroke="#334155" />
          <text x="${{P-6}}" y="${{P+4}}" fill="#94a3b8" font-size="11" text-anchor="end">${{Math.round(maxV).toLocaleString()}}</text>
          <text x="${{P-6}}" y="${{H-P}}" fill="#94a3b8" font-size="11" text-anchor="end">${{Math.round(minV).toLocaleString()}}</text>
          <text x="${{P}}" y="${{H-14}}" fill="#94a3b8" font-size="11">${{esc(pts[0].checked_day)}}</text>
          <text x="${{W-P}}" y="${{H-14}}" fill="#94a3b8" font-size="11" text-anchor="end">${{esc(pts[pts.length-1].checked_day)}}</text>
          <path d="${{linePath}}" fill="none" stroke="#38bdf8" stroke-width="2.5" />
          ${{circles}}
        </svg>
        <div style="font-size:12px;color:var(--muted);margin-top:8px;">
          區間最低：<strong>${{fmt(Math.min(...vals))}}</strong> ｜ 區間最高：<strong>${{fmt(Math.max(...vals))}}</strong> ｜ 資料點：${{pts.length}} 天
        </div>
      `;
    }}

    function renderAll() {{
      renderHeaderAndKPI();
      populateFilterOptions();
      renderDealsTable();
      renderRadar();
      renderExHub();
      renderReverse();
      renderHistoryChart();
    }}

    // Bind tab switching
    document.querySelectorAll('.tab-btn').forEach(btn => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
      }});
    }});

    ['f-strategy','f-cabin','f-cn','f-region','f-month','f-maxprice','f-query','f-sort'].forEach(id => {{
      document.getElementById(id).addEventListener('input', renderDealsTable);
      document.getElementById(id).addEventListener('change', renderDealsTable);
    }});
    ['r-cabin','r-onlybug','r-cn'].forEach(id => document.getElementById(id).addEventListener('change', renderRadar));
    ['c-hub','c-anchor','c-rev','c-std','c-d1','c-d2','c-d3','c-d4'].forEach(id => {{
      document.getElementById(id).addEventListener('input', recalcNested);
      document.getElementById(id).addEventListener('change', recalcNested);
    }});
    document.getElementById('h-route').addEventListener('change', renderHistoryChart);

    renderAll();
  }})();
  </script>
</body>
</html>
"""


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
