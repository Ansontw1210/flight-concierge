"""Interactive Streamlit Dashboard for Flight Concierge.

Launch locally with:
    streamlit run flight_concierge/dashboard_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from flight_concierge.config import EUR_REVERSE_ORIGINS, EX_HUB_PROFILES, load_settings  # noqa: E402
from flight_concierge.db import FlightDatabase  # noqa: E402
from flight_concierge.models import CABIN_LABELS_ZH, STRATEGY_LABELS_ZH, TRACK_LABELS_ZH  # noqa: E402
from flight_concierge.quota import QuotaManager  # noqa: E402
from flight_concierge.strategies import BR_CI_JX_4LEG_RULES, compute_nested_dual_trip  # noqa: E402


def run_streamlit_app() -> None:
    st.set_page_config(
        page_title="✈️ 台灣機票管家 24/7 看板",
        page_icon="✈️",
        layout="wide",
    )

    settings = load_settings()
    db = FlightDatabase(settings.db_path)
    quota = QuotaManager(
        db,
        monthly_limit=settings.serpapi_monthly_limit,
        daily_limit=settings.serpapi_daily_limit,
    ).status()

    st.title("✈️ 台灣機票管家 24/7 互動看板")
    st.caption(
        f"出發範圍：{settings.min_depart_date.isoformat()} 起全範圍（0–6 個月 & 6–11 個月）｜"
        "接受陸籍航空但清楚標示 🇨🇳｜同步監控商務艙／豪經艙／BUG 票"
    )

    offers = db.get_latest_offers(min_depart_date=settings.min_depart_date.isoformat(), limit=500)
    alerts = db.get_recent_bug_alerts(limit=120)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("有效報價", len(offers))
    c2.metric("★ 達標 / 🔥 BUG", f"{sum(1 for o in offers if o.is_deal)} / {sum(1 for o in offers if o.is_bug_candidate)}")
    c3.metric("外部雷達情報", len(alerts))
    c4.metric("🇨🇳 陸籍標示", sum(1 for o in offers if o.is_chinese_carrier or o.transits_mainland_china))
    c5.metric("SerpAPI 剩餘配額", f"{quota.monthly_remaining} / {quota.monthly_limit}")

    tab_deals, tab_radar, tab_exhub, tab_reverse, tab_hist = st.tabs(
        ["✈️ 票價總覽", "🔥 BUG / 商務 / 豪經雷達", "🛫 外站 & 4段票規則", "🔁 相反機票雙趟計算機", "📈 歷史走勢"]
    )

    with tab_deals:
        if not offers:
            st.info("資料庫尚無符合日期的報價，請先執行 `python -m flight_concierge daily` 或 `import-romewatch`。")
        else:
            df = pd.DataFrame([o.to_dict() for o in offers])
            df["strategy_zh"] = df["strategy"].map(lambda x: STRATEGY_LABELS_ZH.get(x, x))
            df["cabin_zh"] = df["cabin"].map(lambda x: CABIN_LABELS_ZH.get(x, x))
            df["track_zh"] = df["track"].map(lambda x: TRACK_LABELS_ZH.get(x, x))
            df["is_cn"] = df["is_chinese_carrier"] | df["transits_mainland_china"]
            df["depart_month"] = df["depart_date"].str.slice(0, 7)

            f1, f2, f3, f4 = st.columns(4)
            sel_strat = f1.multiselect("策略", sorted(df["strategy_zh"].unique()))
            sel_cabin = f2.multiselect("艙等", sorted(df["cabin_zh"].unique()))
            cn_filter = f3.selectbox("🇨🇳 陸籍航空", ["全部（含標示）", "僅看非陸籍", "僅看陸籍/中國轉機"])
            sel_month = f4.multiselect("出發月份", sorted(df["depart_month"].unique()))

            filtered = df.copy()
            if sel_strat:
                filtered = filtered[filtered["strategy_zh"].isin(sel_strat)]
            if sel_cabin:
                filtered = filtered[filtered["cabin_zh"].isin(sel_cabin)]
            if cn_filter == "僅看非陸籍":
                filtered = filtered[~filtered["is_cn"]]
            elif cn_filter == "僅看陸籍/中國轉機":
                filtered = filtered[filtered["is_cn"]]
            if sel_month:
                filtered = filtered[filtered["depart_month"].isin(sel_month)]

            show_cols = [
                "depart_date", "return_date", "outbound_route", "inbound_route",
                "strategy_zh", "cabin_zh", "track_zh", "cn_badge",
                "effective_price_twd", "price_twd", "airlines", "notes", "booking_url",
            ]
            st.dataframe(
                filtered[show_cols],
                use_container_width=True,
                column_config={"booking_url": st.column_config.LinkColumn("Google Flights 訂票")},
            )

    with tab_radar:
        if not alerts:
            st.info("尚無外部雷達情報，請執行 `python -m flight_concierge bug-radar`。")
        else:
            adf = pd.DataFrame([a.to_dict() for a in alerts])
            adf["cabin_zh"] = adf["cabin"].map(lambda x: CABIN_LABELS_ZH.get(x, x))
            st.dataframe(
                adf[["discovered_at", "source", "cabin_zh", "is_bug", "cn_badge", "title", "price_hint", "relevance_score", "url"]],
                use_container_width=True,
                column_config={"url": st.column_config.LinkColumn("原文連結")},
            )

    with tab_exhub:
        st.warning("\n\n".join(BR_CI_JX_4LEG_RULES))
        st.dataframe(pd.DataFrame.from_dict(EX_HUB_PROFILES, orient="index"), use_container_width=True)

    with tab_reverse:
        st.subheader("亞洲／長程嵌套雙趟試算")
        r1, r2, r3, r4 = st.columns(4)
        hub = r1.text_input("目的地機場", value="NRT")
        anchor_p = r2.number_input("票 A 長效母票 (TWD)", min_value=1000, value=11500, step=500)
        rev_p = r3.number_input("票 B 反向子票 (TWD)", min_value=1000, value=7800, step=500)
        std_p = r4.number_input("台北直購單趟來回基準 (TWD)", min_value=1000, value=11800, step=500)
        plan = compute_nested_dual_trip(
            hub=hub,
            anchor_tpe_to_hub_twd=int(anchor_p),
            reverse_hub_to_tpe_twd=int(rev_p),
            standard_tpe_rt_twd=int(std_p),
            trip1_depart="2027-04-01",
            trip1_return="2027-04-06",
            trip2_depart="2027-06-10",
            trip2_return="2027-06-15",
        )
        st.success(
            f"兩趟總計 NT${plan.total_two_trips_twd:,}（平均每趟 NT${plan.avg_per_trip_twd:,}）｜"
            f"對比台北直購兩趟省下 NT${plan.savings_total_twd:,}（每趟省 NT${plan.savings_per_trip_twd:,}）"
        )
        st.write("歐洲反向低價白名單：", ", ".join(EUR_REVERSE_ORIGINS))

    with tab_hist:
        hist = db.get_price_history_series(limit=500)
        if not hist:
            st.info("尚無歷史價格走勢。")
        else:
            hdf = pd.DataFrame(hist)
            fig = px.line(
                hdf,
                x="checked_day",
                y="min_price_twd",
                color="route",
                markers=True,
                title="各航線歷史最低有效票價走勢 (TWD)",
            )
            st.plotly_chart(fig, use_container_width=True)


if __name__ == "__main__":
    run_streamlit_app()
