"""Ex-Hub & Reverse Ticket calculators and carrier rule engines.

Covers:
1. Ex-Hub Round-Trip + Positioning Cost
2. Ex-Hub Open-Jaw (HUB->EUR // EUR->TPE) + One-Way Positioning
3. Ex-Hub 4-Leg Taipei Stopover (BR / CI / JX stopover rules, no-show & baggage warnings)
4. Reverse Asia Nested Dual-Trip Calculator (two round trips from 1 anchor + 1 reverse ticket)
5. Reverse Europe (EUR->TPE->EUR) low-fare origin whitelist analysis
"""

from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Sequence

from .config import EUR_REVERSE_ORIGINS, EX_HUB_PROFILES
from .models import ExHubAnalysis, FareOffer, ReverseNestedPlan


BR_CI_JX_4LEG_RULES: List[str] = [
    "BR(長榮)/CI(華航)/JX(星宇) 外站 4 段票（如 HKG-TPE // TPE-EUR // EUR-TPE // TPE-HKG）常允許於台北中停數天至數週（實際免費/付費中停依艙等票規為準）。",
    "⚠️ 第一段（外站→TPE）必須實際飛完，否則整張票後續所有航段會因 No-Show 自動作廢！",
    "⚠️ 第四段（TPE→外站）若計畫改期至未來使用，請開立在數週～數月後（順便當下一趟出國的去程）；若欲棄程，回程在桃園領行李需預留隔夜或較長轉機並確認不直掛，且頻繁棄程有航司條款風險。",
    "⚠️ 台北飛往外站的接駁段屬分開開票，無聯程延誤保護，建議預留至少 4 小時以上轉機或前一日抵達外站。",
]

GENERAL_EXHUB_WARNINGS: List[str] = [
    "分開購買接駁機票（TPE↔外站）若前段延誤導致錯過主行程，航空公司無義務免費改簽。",
    "若外站接駁段搭廉航，行李額度與主行程不同，請確認託運重量與入出境取行李時間。",
]


def analyze_ex_hub_offer(
    offer: FareOffer,
    *,
    live_positioning_twd: Optional[int] = None,
    tpe_direct_benchmark_twd: Optional[int] = None,
    include_hotel: bool = False,
) -> ExHubAnalysis:
    """Calculate true door-to-door Ex-Hub cost and attach BR/CI/JX stopover rules & warnings."""
    hub = offer.origin.upper()
    profile = EX_HUB_PROFILES.get(
        hub,
        {
            "name": hub,
            "rt_positioning_twd": 5500,
            "ow_positioning_twd": 3000,
            "hotel_twd": 2200,
            "visa_note": "請確認該外站機場入境簽證與轉機規定",
            "supports_4leg_tpe_stopover": False,
        },
    )

    sub_strategy = offer.strategy if offer.strategy.startswith("ex_hub") else "ex_hub_rt"
    needs_rt_positioning = sub_strategy == "ex_hub_rt"

    if live_positioning_twd is not None and live_positioning_twd > 0:
        pos_cost = int(live_positioning_twd)
        pos_source = "live_serpapi"
    else:
        pos_cost = int(
            profile["rt_positioning_twd"] if needs_rt_positioning else profile["ow_positioning_twd"]
        )
        pos_source = "baseline_estimate"

    hotel_cost = int(profile["hotel_twd"])
    baggage_cost = int(offer.baggage_estimate_twd)

    total_no_hotel = offer.price_twd + pos_cost + baggage_cost
    total_with_hotel = total_no_hotel + hotel_cost

    effective_cmp = total_with_hotel if include_hotel else total_no_hotel
    savings = (
        int(tpe_direct_benchmark_twd) - effective_cmp
        if tpe_direct_benchmark_twd and tpe_direct_benchmark_twd > 0
        else None
    )

    rule_notes: List[str] = []
    warnings: List[str] = [str(profile["visa_note"])] + list(GENERAL_EXHUB_WARNINGS)

    if sub_strategy == "ex_hub_4leg_stopover":
        rule_notes.extend(BR_CI_JX_4LEG_RULES)
        if not profile.get("supports_4leg_tpe_stopover"):
            warnings.append(f"{hub} 較少見 BR/CI/JX 免費中停台北票規，開票前請核對票規。")
    elif sub_strategy == "ex_hub_open_jaw":
        rule_notes.append(
            f"外站開口（{hub} 出發、回程直接降落 TPE）：只需單程 TPE→{hub} 接駁，回程無須再飛回外站！"
        )
    else:
        rule_notes.append(
            f"外站來回（{hub}↔{offer.destination}）：需來回接駁 TPE↔{hub}（估算 NT${pos_cost:,}）。"
        )

    if offer.is_chinese_carrier or offer.transits_mainland_china:
        warnings.append("此行程含陸籍航空或中國大陸轉機，請務必備妥有效台胞證。")

    urls = [u for u in [offer.booking_url, *offer.extra_urls] if u]

    return ExHubAnalysis(
        hub=hub,
        destination=offer.destination.upper(),
        sub_strategy=sub_strategy,
        cabin=offer.cabin,
        base_ticket_twd=offer.price_twd,
        positioning_twd=pos_cost,
        positioning_source=pos_source,
        hotel_buffer_twd=hotel_cost,
        baggage_estimate_twd=baggage_cost,
        total_without_hotel_twd=total_no_hotel,
        total_with_hotel_twd=total_with_hotel,
        tpe_direct_benchmark_twd=tpe_direct_benchmark_twd,
        savings_vs_tpe_twd=savings,
        carrier_rule_notes=rule_notes,
        warnings=warnings,
        booking_urls=urls,
    )


def enrich_ex_hub_offers(
    offers: Sequence[FareOffer],
    *,
    feeder_prices: Optional[Dict[str, int]] = None,
    db_tpe_benchmarks: Optional[Dict[tuple, int]] = None,
) -> List[ExHubAnalysis]:
    """Mutate Ex-Hub offers with automatic positioning costs & savings vs TPE baseline."""
    feeder_prices = feeder_prices or {}

    # Seed TPE benchmark map from DB history, then override/improve with fresh offers from this run
    tpe_benchmarks: Dict[tuple, int] = dict(db_tpe_benchmarks or {})
    for o in offers:
        if o.origin == "TPE" and o.strategy in ("tpe_europe_rt", "tpe_europe_open_jaw", "tpe_asia_cheap", "airline_airtrfx"):
            key = (o.destination, o.cabin)
            cur = tpe_benchmarks.get(key)
            if cur is None or o.effective_price_twd < cur:
                tpe_benchmarks[key] = o.effective_price_twd

    analyses: List[ExHubAnalysis] = []
    for o in offers:
        if not o.strategy.startswith("ex_hub"):
            continue
        bench = tpe_benchmarks.get((o.destination, o.cabin))
        live_pos = feeder_prices.get(o.origin.upper())
        analysis = analyze_ex_hub_offer(
            o,
            live_positioning_twd=live_pos,
            tpe_direct_benchmark_twd=bench,
        )
        o.positioning_cost_twd = analysis.positioning_twd
        o.effective_price_twd = analysis.total_without_hotel_twd
        o.vs_baseline_savings_twd = analysis.savings_vs_tpe_twd
        pos_label = "即時查詢" if analysis.positioning_source == "live_serpapi" else "基準估算"
        summary = (
            f"外站 {analysis.hub} 主票 NT${analysis.base_ticket_twd:,} + "
            f"接駁({pos_label}) NT${analysis.positioning_twd:,} = "
            f"總計 NT${analysis.total_without_hotel_twd:,}（若加住宿約 NT${analysis.total_with_hotel_twd:,}）"
        )
        if analysis.savings_vs_tpe_twd is not None:
            if analysis.savings_vs_tpe_twd > 0:
                summary += f"｜比台北出發省 NT${analysis.savings_vs_tpe_twd:,}"
            else:
                summary += f"｜比台北出發貴 NT${-analysis.savings_vs_tpe_twd:,}"
        o.notes = summary
        for w in analysis.warnings:
            if w not in o.warnings:
                o.warnings.append(w)
        analyses.append(analysis)

    return analyses


def compute_nested_dual_trip(
    *,
    hub: str,
    anchor_tpe_to_hub_twd: int,
    reverse_hub_to_tpe_twd: int,
    standard_tpe_rt_twd: int,
    trip1_depart: str,
    trip1_return: str,
    trip2_depart: str,
    trip2_return: str,
    cabin: str = "economy",
) -> ReverseNestedPlan:
    """Compute Asia (or Europe) nested dual-trip savings.

    Structure:
      - Ticket A (Anchor):  TPE -> HUB (trip1_depart) + HUB -> TPE (trip2_return)
      - Ticket B (Reverse): HUB -> TPE (trip1_return) + TPE -> HUB (trip2_depart)
    Valid date sequence requires: trip1_depart < trip1_return < trip2_depart < trip2_return.
    """
    hub_u = hub.strip().upper()
    try:
        d1 = date.fromisoformat(trip1_depart)
        d2 = date.fromisoformat(trip1_return)
        d3 = date.fromisoformat(trip2_depart)
        d4 = date.fromisoformat(trip2_return)
        valid_seq = d1 < d2 < d3 < d4
    except ValueError:
        valid_seq = False

    total_two = int(anchor_tpe_to_hub_twd) + int(reverse_hub_to_tpe_twd)
    avg_one = total_two // 2
    std_two = int(standard_tpe_rt_twd) * 2
    savings_total = std_two - total_two
    savings_per = savings_total // 2

    notes = [
        f"票 A（長效母票）：{trip1_depart} TPE→{hub_u} ＋ {trip2_return} {hub_u}→TPE（NT${anchor_tpe_to_hub_twd:,}）",
        f"票 B（反向子票）：{trip1_return} {hub_u}→TPE ＋ {trip2_depart} TPE→{hub_u}（NT${reverse_hub_to_tpe_twd:,}）",
        "請確認票 A 的最大停留效期（Maximum Stay，通常 1~12 個月）足夠涵蓋兩趟間隔。",
        "部分廉航或傳統航空禁止同航司重疊嵌套（Back-to-Back Ticketing），建議票 A 與票 B 分開不同航空公司開立以零風險。",
    ]
    if not valid_seq:
        notes.insert(0, "⚠️ 日期順序異常！嵌套雙趟必須滿足：第一趟去 < 第一趟回 < 第二趟去 < 第二趟回。")

    return ReverseNestedPlan(
        hub=hub_u,
        cabin=cabin,
        anchor_tpe_to_hub_twd=int(anchor_tpe_to_hub_twd),
        reverse_hub_to_tpe_twd=int(reverse_hub_to_tpe_twd),
        total_two_trips_twd=total_two,
        avg_per_trip_twd=avg_one,
        standard_tpe_rt_twd=int(standard_tpe_rt_twd),
        standard_two_trips_twd=std_two,
        savings_total_twd=savings_total,
        savings_per_trip_twd=savings_per,
        trip1_dates=f"{trip1_depart} ~ {trip1_return}",
        trip2_dates=f"{trip2_depart} ~ {trip2_return}",
        is_date_sequence_valid=valid_seq,
        notes=notes,
    )


def evaluate_eur_reverse_whitelist(offer: FareOffer) -> bool:
    """Return True if offer is a Reverse EUR->TPE ticket from our low-fare origin whitelist."""
    is_whitelisted = (
        offer.origin.upper() in EUR_REVERSE_ORIGINS and offer.destination.upper() == "TPE"
    )
    if is_whitelisted and not offer.notes:
        offer.notes = (
            f"歐洲低價出發地白名單 ({offer.origin}→TPE→{offer.origin})，"
            "適合搭配長程雙趟嵌套或高艙等商務/豪經艙促銷！"
        )
    return is_whitelisted
