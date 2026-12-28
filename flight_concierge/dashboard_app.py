"""Interactive Streamlit Dashboard for Flight Concierge.

Launch locally with:
    streamlit run flight_concierge/dashboard_app.py
"""

from __future__ import annotations

import html
import sys
from datetime import date
from pathlib import Path
from typing import Any, List, Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from flight_concierge.config import EUR_REVERSE_ORIGINS, EX_HUB_PROFILES, load_settings  # noqa: E402
from flight_concierge.db import FlightDatabase  # noqa: E402
from flight_concierge.models import CABIN_LABELS_ZH, STRATEGY_LABELS_ZH, TRACK_LABELS_ZH  # noqa: E402
from flight_concierge.quota import QuotaManager  # noqa: E402
from flight_concierge.strategies import BR_CI_JX_4LEG_RULES, compute_nested_dual_trip  # noqa: E402


_CUSTOM_CSS = """
<style>
  @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;700&family=Noto+Sans+TC:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap');

  html, body, [class*="css"] {
    font-family: "Plus Jakarta Sans", "Noto Sans TC", -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif;
  }
  .block-container {
    max-width: 1380px;
    padding-top: 1.5rem;
    padding-bottom: 3rem;
  }
  .fc-hero {
    background: linear-gradient(135deg, rgba(14, 23, 42, 0.96) 0%, rgba(15, 31, 61, 0.94) 55%, rgba(30, 27, 75, 0.92) 100%);
    border: 1px solid rgba(56, 189, 248, 0.25);
    border-radius: 18px;
    padding: 22px 26px;
    margin-bottom: 18px;
    color: #f8fafc;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    box-shadow: 0 12px 32px -12px rgba(2, 6, 23, 0.55);
  }
  .fc-brand-row {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .fc-logo {
    width: 42px;
    height: 42px;
    border-radius: 12px;
    background: linear-gradient(135deg, #38bdf8, #6366f1);
    display: grid;
    place-items: center;
    font-size: 20px;
    box-shadow: 0 6px 18px rgba(56, 189, 248, 0.35);
    flex-shrink: 0;
  }
  .fc-live-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    background: rgba(16, 185, 129, 0.16);
    color: #34d399;
    border: 1px solid rgba(16, 185, 129, 0.35);
    margin-left: 8px;
    vertical-align: middle;
  }
  .fc-quota-box {
    background: rgba(7, 11, 20, 0.62);
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 12px;
    padding: 11px 15px;
    min-width: 245px;
    font-size: 12px;
    color: #cbd5e1;
  }
  .fc-progress {
    height: 6px;
    border-radius: 99px;
    background: rgba(148, 163, 184, 0.22);
    overflow: hidden;
    margin-top: 7px;
  }
  .fc-progress-fill {
    height: 100%;
    border-radius: 99px;
    background: linear-gradient(90deg, #10b981, #38bdf8);
  }
  .fc-spot-card {
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-top: 3px solid #38bdf8;
    border-radius: 14px;
    padding: 15px 16px;
    background: rgba(148, 163, 184, 0.07);
    margin-bottom: 8px;
  }
  .fc-spot-card.is-bug { border-top-color: #f43f5e; }
  .fc-spot-card.is-deal { border-top-color: #10b981; }
  .fc-badge {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    margin-right: 4px;
    margin-bottom: 4px;
  }
  .fc-b-econ { background: rgba(56, 189, 248, 0.16); color: #0284c7; }
  .fc-b-biz { background: rgba(245, 158, 11, 0.18); color: #b45309; }
  .fc-b-pe { background: rgba(168, 85, 247, 0.18); color: #7c3aed; }
  .fc-b-cn { background: rgba(244, 63, 94, 0.16); color: #e11d48; border: 1px solid rgba(244, 63, 94, 0.35); }
  .fc-b-bug { background: linear-gradient(135deg, #e11d48, #f97316); color: #fff; }
  .fc-b-deal { background: rgba(16, 185, 129, 0.16); color: #059669; }
  .fc-mono {
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-variant-numeric: tabular-nums;
  }
  .fc-flow {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    padding: 12px 14px;
    border-radius: 12px;
    border: 1px solid rgba(148, 163, 184, 0.22);
    margin-bottom: 12px;
    font-size: 13px;
    font-weight: 600;
  }
  .fc-flow-pill {
    padding: 5px 10px;
    border-radius: 8px;
    background: rgba(56, 189, 248, 0.12);
    border: 1px solid rgba(56, 189, 248, 0.25);
  }
  .fc-alert-card {
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-left: 4px solid #38bdf8;
    border-radius: 12px;
    padding: 13px 15px;
    margin-bottom: 10px;
  }
  .fc-alert-card.bug { border-left-color: #f43f5e; }
  .fc-alert-card.prem { border-left-color: #f59e0b; }
</style>
"""


def _fmt_twd(value: Optional[int]) -> str:
    if value is None or value <= 0:
        return "—"
    return f"NT${int(value):,}"


def _safe_http_url(url: str) -> str:
    s = (url or "").strip()
    return s if s.startswith(("https://", "http://")) else ""


def _cabin_badge_html(cabin: str) -> str:
    label = html.escape(CABIN_LABELS_ZH.get(cabin, cabin))
    cls = "fc-b-biz" if cabin in ("business", "first") else ("fc-b-pe" if cabin == "premium_economy" else "fc-b-econ")
    return f'<span class="fc-badge {cls}">{label}</span>'


def _select_spotlight_offers(offers: List[Any]) -> List[tuple[str, Any]]:
    valid = sorted([o for o in offers if o.effective_price_twd > 0], key=lambda o: o.effective_price_twd)
    if not valid:
        return []
    picks: List[tuple[str, Any]] = []
    seen = set()
    seen_routes = set()

    def _add(tag: str, item: Any, distinct_route: bool = False) -> None:
        if item is None:
            return
        k = (item.origin, item.destination, item.depart_date, item.return_date, item.strategy, item.cabin, item.effective_price_twd)
        rt = (item.origin, item.destination, item.strategy)
        if k in seen or (distinct_route and rt in seen_routes):
            return
        seen.add(k)
        seen_routes.add(rt)
        picks.append((tag, item))

    _add("🏆 全站最低有效總價", valid[0])
    _add("🔥 BUG / 達標首選", next((o for o in valid if o.is_bug_candidate or o.is_deal), None))
    _add("💼 商務 / 豪經最低", next((o for o in valid if o.cabin in ("business", "premium_economy")), None))
    _add("🛫 精選外站報價", next((o for o in valid if (o.strategy or "").startswith("ex_hub")), None), distinct_route=True)
    for o in valid:
        if len(picks) >= 3:
            break
        _add("✨ 精選推薦", o, distinct_route=True)
    for o in valid:
        if len(picks) >= 3:
            break
        _add("✨ 精選推薦", o, distinct_route=False)
    return picks[:3]


def run_streamlit_app() -> None:
    st.set_page_config(
        page_title="台灣機票管家 · Flight Concierge 24/7",
        page_icon="✈️",
        layout="wide",
    )
    st.markdown(_CUSTOM_CSS, unsafe_allow_html=True)

    settings = load_settings()
    db = FlightDatabase(settings.db_path)
    quota = QuotaManager(
        db,
        monthly_limit=settings.serpapi_monthly_limit,
        daily_limit=settings.serpapi_daily_limit,
    ).status()

    offers = db.get_latest_offers(min_depart_date=settings.min_depart_date.isoformat(), limit=500)
    alerts = db.get_recent_bug_alerts(limit=120)

    quota_rem_pct = (
        max(0, min(100, round((quota.monthly_remaining / quota.monthly_limit) * 100)))
        if quota.monthly_limit
        else 0
    )
    st.markdown(
        f"""
        <div class="fc-hero">
          <div class="fc-brand-row">
            <div class="fc-logo">✈️</div>
            <div>
              <div style="font-size:21px;font-weight:800;letter-spacing:-0.01em;">
                台灣機票管家 · Flight Concierge
                <span class="fc-live-pill">● 24/7 LIVE</span>
              </div>
              <div style="font-size:13px;color:#cbd5e1;margin-top:3px;">
                出發範圍：{html.escape(settings.min_depart_date.isoformat())} 起全範圍（0–6 個月 &amp; 6–11 個月）｜
                歐洲・亞洲・外站・相反・商務/豪經・BUG 雷達｜🇨🇳 陸籍航空清楚標示
              </div>
            </div>
          </div>
          <div class="fc-quota-box">
            <div><strong>SerpAPI 月配額</strong>：<span class="fc-mono">{quota.monthly_used} / {quota.monthly_limit}</span>（剩餘 <strong>{quota.monthly_remaining}</strong>）</div>
            <div style="color:#94a3b8;margin-top:2px;">今日已用：{quota.daily_used} / {quota.daily_limit} · 建議節奏：{quota.recommended_daily_pace}/天</div>
            <div class="fc-progress"><div class="fc-progress-fill" style="width:{quota_rem_pct}%"></div></div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    eu_econ = [o.effective_price_twd for o in offers if o.region == "europe" and o.cabin == "economy" and o.effective_price_twd > 0]
    eu_prem = [o.effective_price_twd for o in offers if o.region == "europe" and o.cabin in ("business", "premium_economy") and o.effective_price_twd > 0]
    asia_econ = [o.effective_price_twd for o in offers if o.region == "asia" and o.cabin == "economy" and o.effective_price_twd > 0]
    cn_count = sum(1 for o in offers if o.is_chinese_carrier or o.transits_mainland_china)

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("有效報價", f"{len(offers):,}", f"累計 {db.count_offers():,} 筆")
    c2.metric("★ 達標 / 🔥 BUG", f"{sum(1 for o in offers if o.is_deal)} / {sum(1 for o in offers if o.is_bug_candidate)}")
    c3.metric("外部雷達情報", f"{len(alerts):,}", f"商務/豪經 {sum(1 for a in alerts if a.is_premium)}")
    c4.metric("歐洲經濟最低", _fmt_twd(min(eu_econ) if eu_econ else None))
    c5.metric("歐洲商務 / 豪經", _fmt_twd(min(eu_prem) if eu_prem else None))
    c6.metric("亞洲經濟最低", _fmt_twd(min(asia_econ) if asia_econ else None), f"🇨🇳 陸籍標示 {cn_count}")

    tab_deals, tab_radar, tab_exhub, tab_reverse, tab_hist = st.tabs(
        [
            f"✈️ 票價探索 ({len(offers)})",
            f"🔥 BUG / 商務雷達 ({len(alerts)})",
            "🛫 外站 & 4段票規則",
            "🔁 相反機票雙趟計算機",
            "📈 歷史走勢",
        ]
    )

    with tab_deals:
        if not offers:
            st.info("資料庫尚無符合日期的報價，請先執行 `python -m flight_concierge daily` 或 `import-romewatch`。")
        else:
            spotlights = _select_spotlight_offers(offers)
            if spotlights:
                st.markdown("##### ✨ 精選焦點報價")
                scols = st.columns(len(spotlights))
                for col, (tag, item) in zip(scols, spotlights):
                    with col:
                        card_cls = "is-bug" if item.is_bug_candidate else ("is-deal" if item.is_deal else "")
                        cn_html = (
                            f'<span class="fc-badge fc-b-cn">{html.escape(item.cn_badge or "🇨🇳 陸籍航空")}</span>'
                            if (item.is_chinese_carrier or item.transits_mainland_china)
                            else ""
                        )
                        route_txt = html.escape(item.outbound_route or f"{item.origin}-{item.destination}")
                        if item.inbound_route:
                            route_txt += f" / {html.escape(item.inbound_route)}"
                        strat_zh = html.escape(STRATEGY_LABELS_ZH.get(item.strategy, item.strategy))
                        st.markdown(
                            f"""
                            <div class="fc-spot-card {card_cls}">
                              <div style="font-size:11px;font-weight:700;color:#0284c7;margin-bottom:6px;">{html.escape(tag)}</div>
                              <div>{_cabin_badge_html(item.cabin)}{cn_html}</div>
                              <div class="fc-mono" style="font-size:17px;font-weight:800;margin:6px 0 2px;">{route_txt}</div>
                              <div class="fc-mono" style="font-size:12px;opacity:0.75;">{html.escape(item.depart_date)} → {html.escape(item.return_date or "單程")} {f"({item.trip_days}天)" if item.trip_days else ""}</div>
                              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:10px;">
                                <span style="font-size:11.5px;opacity:0.72;">{strat_zh}</span>
                                <span class="fc-mono" style="font-size:20px;font-weight:800;">{_fmt_twd(item.effective_price_twd)}</span>
                              </div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )
                        booking_url = _safe_http_url(item.booking_url)
                        if booking_url:
                            st.link_button("前往訂票 ↗", booking_url, use_container_width=True)

            df = pd.DataFrame([o.to_dict() for o in offers])
            df["strategy_zh"] = df["strategy"].map(lambda x: STRATEGY_LABELS_ZH.get(x, x))
            df["cabin_zh"] = df["cabin"].map(lambda x: CABIN_LABELS_ZH.get(x, x))
            df["track_zh"] = df["track"].map(lambda x: TRACK_LABELS_ZH.get(x, x))
            df["is_cn"] = df["is_chinese_carrier"] | df["transits_mainland_china"]
            df["cn_badge_display"] = df.apply(
                lambda r: (
                    str(r["cn_badge"]).strip()
                    if pd.notna(r["cn_badge"]) and str(r["cn_badge"]).strip()
                    else ("🇨🇳 陸籍航空" if r["is_cn"] else "")
                ),
                axis=1,
            )
            df["depart_month"] = df["depart_date"].str.slice(0, 7)
            df["airlines_str"] = df["airlines"].apply(lambda x: " / ".join(x) if isinstance(x, list) and x else "依訂票頁")

            st.markdown("##### 篩選與排序")
            f1, f2, f3, f4 = st.columns(4)
            query = f1.text_input("關鍵字（機場 / 航司 / 備註）", placeholder="FCO, MXP, HKG, EVA...")
            sel_strat = f2.multiselect("策略類型", sorted(df["strategy_zh"].unique()))
            sel_cabin = f3.multiselect("艙等", sorted(df["cabin_zh"].unique()))
            cn_filter = f4.selectbox("🇨🇳 陸籍航空", ["接受陸籍（清楚標示 🇨🇳）", "僅看非陸籍", "僅看陸籍/中國轉機"])

            f5, f6, f7, f8 = st.columns(4)
            sel_region = f5.multiselect("區域", sorted(df["region"].unique()))
            sel_month = f6.multiselect("出發月份", sorted(df["depart_month"].unique()))
            max_price = f7.number_input("最高預算 (TWD，0 表示不限)", min_value=0, value=0, step=1000)
            sort_mode = f8.selectbox("排序", ["有效總價（低→高）", "出發日期（近→遠）", "BUG / 達標優先"])

            filtered = df.copy()
            if query.strip():
                q_low = query.strip().lower()
                hay = (
                    filtered["origin"].fillna("")
                    + " "
                    + filtered["destination"].fillna("")
                    + " "
                    + filtered["outbound_route"].fillna("")
                    + " "
                    + filtered["inbound_route"].fillna("")
                    + " "
                    + filtered["airlines_str"].fillna("")
                    + " "
                    + filtered["notes"].fillna("")
                    + " "
                    + filtered["cn_badge"].fillna("")
                ).str.lower()
                filtered = filtered[hay.str.contains(q_low, regex=False)]
            if sel_strat:
                filtered = filtered[filtered["strategy_zh"].isin(sel_strat)]
            if sel_cabin:
                filtered = filtered[filtered["cabin_zh"].isin(sel_cabin)]
            if cn_filter == "僅看非陸籍":
                filtered = filtered[~filtered["is_cn"]]
            elif cn_filter == "僅看陸籍/中國轉機":
                filtered = filtered[filtered["is_cn"]]
            if sel_region:
                filtered = filtered[filtered["region"].isin(sel_region)]
            if sel_month:
                filtered = filtered[filtered["depart_month"].isin(sel_month)]
            if max_price > 0:
                filtered = filtered[filtered["effective_price_twd"] <= max_price]

            if sort_mode == "出發日期（近→遠）":
                filtered = filtered.sort_values(["depart_date", "effective_price_twd"], ascending=[True, True])
            elif sort_mode == "BUG / 達標優先":
                filtered = filtered.sort_values(
                    ["is_bug_candidate", "is_deal", "effective_price_twd"],
                    ascending=[False, False, True],
                )
            else:
                filtered = filtered.sort_values("effective_price_twd", ascending=True)

            st.caption(f"符合條件：**{len(filtered)}** 筆（共 {len(df)} 筆）")
            if filtered.empty:
                st.info("目前沒有符合篩選條件的票價，請放寬篩選條件。")
            else:
                show_cols = [
                    "depart_date",
                    "return_date",
                    "trip_days",
                    "outbound_route",
                    "inbound_route",
                    "strategy_zh",
                    "cabin_zh",
                    "track_zh",
                    "cn_badge_display",
                    "effective_price_twd",
                    "price_twd",
                    "airlines_str",
                    "notes",
                    "booking_url",
                ]
                st.dataframe(
                    filtered[show_cols],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "depart_date": st.column_config.TextColumn("出發"),
                        "return_date": st.column_config.TextColumn("回程"),
                        "trip_days": st.column_config.NumberColumn("天數", format="%d天"),
                        "outbound_route": st.column_config.TextColumn("去程航段"),
                        "inbound_route": st.column_config.TextColumn("回程航段"),
                        "strategy_zh": st.column_config.TextColumn("策略"),
                        "cabin_zh": st.column_config.TextColumn("艙等"),
                        "track_zh": st.column_config.TextColumn("分軌"),
                        "cn_badge_display": st.column_config.TextColumn("🇨🇳 陸籍標示"),
                        "effective_price_twd": st.column_config.NumberColumn("有效總價", format="NT$%d"),
                        "price_twd": st.column_config.NumberColumn("裸票價", format="NT$%d"),
                        "airlines_str": st.column_config.TextColumn("航空公司"),
                        "notes": st.column_config.TextColumn("備註"),
                        "booking_url": st.column_config.LinkColumn("Google Flights", display_text="訂票 ↗"),
                    },
                )

    with tab_radar:
        st.caption("每 15 分鐘 0 API 配額巡檢：FlyerTalk 372 / 740 · Secret Flying · Travel-Dealz · PTT Aviation & Points")
        if not alerts:
            st.info("雷達持續 24/7 待命巡檢中，尚無外部雷達情報。可執行 `python -m flight_concierge bug-radar` 立即掃描。")
        else:
            adf = pd.DataFrame([a.to_dict() for a in alerts])
            adf["cabin_zh"] = adf["cabin"].map(lambda x: CABIN_LABELS_ZH.get(x, x))
            rc1, rc2, rc3 = st.columns(3)
            r_cabin = rc1.multiselect("雷達艙等", sorted(adf["cabin_zh"].unique()))
            r_type = rc2.selectbox("情報類型", ["全部", "僅 🔥 BUG / 異常低價", "僅 💼 商務/豪經/頭等"])
            r_cn = rc3.selectbox("雷達陸籍篩選", ["全部（含標示）", "排除陸籍"])

            r_filt = adf.copy()
            if r_cabin:
                r_filt = r_filt[r_filt["cabin_zh"].isin(r_cabin)]
            if r_type == "僅 🔥 BUG / 異常低價":
                r_filt = r_filt[r_filt["is_bug"]]
            elif r_type == "僅 💼 商務/豪經/頭等":
                r_filt = r_filt[r_filt["is_premium"]]
            if r_cn == "排除陸籍":
                r_filt = r_filt[~(r_filt["is_chinese_carrier"] | r_filt["cn_badge"].fillna("").astype(bool))]

            if r_filt.empty:
                st.info("目前沒有符合篩選條件的雷達情報。")
            else:
                for _, row in r_filt.head(20).iterrows():
                    cls = "bug" if row["is_bug"] else ("prem" if row["is_premium"] else "")
                    bug_b = '<span class="fc-badge fc-b-bug">🔥 BUG</span>' if row["is_bug"] else ""
                    cn_raw = "" if pd.isna(row["cn_badge"]) else str(row["cn_badge"]).strip()
                    cn_label = cn_raw or ("🇨🇳 陸籍航空" if row["is_chinese_carrier"] else "")
                    cn_b = f'<span class="fc-badge fc-b-cn">{html.escape(cn_label)}</span>' if cn_label else ""
                    title_esc = html.escape(str(row["title"]))
                    url_safe = _safe_http_url(str(row["url"]))
                    title_html = f'<a href="{html.escape(url_safe)}" target="_blank" rel="noopener noreferrer">{title_esc} ↗</a>' if url_safe else title_esc
                    st.markdown(
                        f"""
                        <div class="fc-alert-card {cls}">
                          <div>{bug_b}{_cabin_badge_html(str(row["cabin"]))}{cn_b}<span class="fc-badge fc-b-econ">{html.escape(str(row["source"]))}</span> · 相關度 <strong>{int(row["relevance_score"])}/100</strong></div>
                          <div style="font-size:15px;font-weight:700;margin:6px 0 4px;">{title_html}</div>
                          <div style="font-size:12px;opacity:0.78;">價格線索：<strong>{html.escape(str(row["price_hint"] or "見原文"))}</strong> ｜ 偵測時間：{html.escape(str(row["discovered_at"]))}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

    with tab_exhub:
        st.markdown(
            """
            <div class="fc-flow">
              <span class="fc-flow-pill">接駁 TPE → 外站</span> →
              <span class="fc-flow-pill">第1段 外站 → TPE (中停)</span> →
              <span class="fc-flow-pill">第2段 TPE → 歐洲</span> →
              <span class="fc-flow-pill">第3段 歐洲 → TPE</span> →
              <span class="fc-flow-pill">第4段 TPE → 外站</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.warning("\n\n".join(f"• {rule}" for rule in BR_CI_JX_4LEG_RULES))

        hub_df = pd.DataFrame.from_dict(EX_HUB_PROFILES, orient="index").reset_index().rename(
            columns={
                "index": "機場",
                "name": "城市",
                "ow_positioning_twd": "單程接駁基準",
                "rt_positioning_twd": "來回接駁基準",
                "hotel_twd": "住宿參考",
                "supports_4leg_tpe_stopover": "支援4段中停台北",
                "visa_note": "簽證與轉機提醒",
            }
        )
        st.dataframe(
            hub_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "單程接駁基準": st.column_config.NumberColumn(format="NT$%d"),
                "來回接駁基準": st.column_config.NumberColumn(format="NT$%d"),
                "住宿參考": st.column_config.NumberColumn(format="NT$%d"),
            },
        )

    with tab_reverse:
        st.subheader("🔁 亞洲／長程相反機票雙趟嵌套試算")
        r1, r2, r3, r4 = st.columns(4)
        hub = r1.text_input("目的地 / 外站機場", value="NRT").strip().upper() or "NRT"
        anchor_p = r2.number_input("票 A 長效母票 (TWD)", min_value=1000, value=11500, step=500)
        rev_p = r3.number_input("票 B 反向子票 (TWD)", min_value=1000, value=7800, step=500)
        std_p = r4.number_input("台北直購單趟來回基準 (TWD)", min_value=1000, value=11800, step=500)

        d1_col, d2_col, d3_col, d4_col = st.columns(4)
        d1 = d1_col.date_input("第一趟去程（票A去）", value=date(2027, 4, 1))
        d2 = d2_col.date_input("第一趟回程（票B去）", value=date(2027, 4, 6))
        d3 = d3_col.date_input("第二趟去程（票B回）", value=date(2027, 6, 10))
        d4 = d4_col.date_input("第二趟回程（票A回）", value=date(2027, 6, 15))

        plan = compute_nested_dual_trip(
            hub=hub,
            anchor_tpe_to_hub_twd=int(anchor_p),
            reverse_hub_to_tpe_twd=int(rev_p),
            standard_tpe_rt_twd=int(std_p),
            trip1_depart=d1.isoformat(),
            trip1_return=d2.isoformat(),
            trip2_depart=d3.isoformat(),
            trip2_return=d4.isoformat(),
        )
        m1, m2, m3 = st.columns(3)
        m1.metric("兩趟嵌套總計", f"NT${plan.total_two_trips_twd:,}", f"平均每趟 NT${plan.avg_per_trip_twd:,}")
        m2.metric("台北直購兩趟基準", f"NT${plan.standard_two_trips_twd:,}")
        m3.metric(
            "嵌套總省下",
            f"NT${plan.savings_total_twd:,}",
            f"每趟省 NT${plan.savings_per_trip_twd:,}",
        )
        if plan.is_date_sequence_valid:
            st.success(f"✅ 嵌套日期順序有效｜第 1 趟：{plan.trip1_dates}｜第 2 趟：{plan.trip2_dates}")
        else:
            st.error("⚠️ 日期順序異常！必須滿足：第一趟去 < 第一趟回 < 第二趟去 < 第二趟回。")

        st.markdown("##### 🇪🇺 歐洲出發反向白名單 (EUR → TPE → EUR)")
        st.markdown(
            " ".join(f'<span class="fc-badge fc-b-biz fc-mono">{html.escape(c)} → TPE</span>' for c in EUR_REVERSE_ORIGINS),
            unsafe_allow_html=True,
        )

    with tab_hist:
        hist = db.get_price_history_series(limit=500)
        if not hist:
            st.info("尚無歷史價格走勢，累積多次掃描後將自動繪製走勢曲線。")
        else:
            hdf = pd.DataFrame(hist)
            hdf["route_cabin"] = hdf["route"] + " · " + hdf["cabin"].map(lambda c: CABIN_LABELS_ZH.get(c, c))
            day_counts = hdf.groupby("route_cabin")["checked_day"].nunique().to_dict()
            routes = sorted(
                hdf["route_cabin"].unique(),
                key=lambda rc: (0 if rc.startswith("TPE-") else 1, -day_counts.get(rc, 0), rc),
            )
            selected_rc = st.selectbox("選擇航線與艙等", routes)
            sub = (
                hdf[hdf["route_cabin"] == selected_rc]
                .groupby("checked_day", as_index=False)
                .agg(min_price_twd=("min_price_twd", "min"), avg_price_twd=("avg_price_twd", "mean"), sample_count=("sample_count", "sum"))
                .sort_values("checked_day")
            )
            hc1, hc2, hc3, hc4 = st.columns(4)
            hc1.metric("區間最低", _fmt_twd(int(sub["min_price_twd"].min())))
            hc2.metric("區間平均", _fmt_twd(int(round(sub["min_price_twd"].mean()))))
            hc3.metric("區間最高", _fmt_twd(int(sub["min_price_twd"].max())))
            hc4.metric("觀測天數", f"{len(sub)} 天")

            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=sub["checked_day"],
                    y=sub["min_price_twd"],
                    mode="lines+markers",
                    name="最低有效票價",
                    line=dict(color="#38bdf8", width=3),
                    marker=dict(size=8, color="#38bdf8", line=dict(width=2, color="#0f172a")),
                    fill="tozeroy",
                    fillcolor="rgba(56, 189, 248, 0.14)",
                    hovertemplate="<b>%{x}</b><br>最低價：NT$%{y:,.0f}<extra></extra>",
                )
            )
            min_val = int(sub["min_price_twd"].min())
            fig.add_hline(
                y=min_val,
                line_dash="dash",
                line_color="#10b981",
                annotation_text=f"區間最低 NT${min_val:,}",
                annotation_position="top right",
            )
            fig.update_layout(
                title=f"{selected_rc} 歷史最低有效票價走勢 (TWD)",
                xaxis_title="觀測日期",
                yaxis_title="有效票價 (TWD)",
                yaxis_tickprefix="NT$",
                yaxis_tickformat=",",
                hovermode="x unified",
                margin=dict(l=20, r=20, t=50, b=20),
                height=380,
            )
            st.plotly_chart(fig, use_container_width=True)


if __name__ == "__main__":
    run_streamlit_app()
