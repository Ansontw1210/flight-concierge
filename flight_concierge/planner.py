"""Dual-window search planner (starting 2027-03-01, covering ALL horizons 0-6m & 6-11m).

Designed to maximize coverage within SerpAPI's 250 calls/month (~8 calls/day) free tier:
- Window A (0-6 months, filtered >= 2027-03-01):
  Uses high-leverage `google_travel_explore` (1 call covers an entire region!) PLUS exact-date probes.
- Window B (6-11 months, up to +330 days):
  Uses rotated exact-date `google_flights` queries across every month in Window B.
- Daily rotation systematically covers ALL 5 strategies + Economy / Premium Economy / Business cabins:
  1. TPE -> Europe (RT & Open-Jaw, Economy + PE + Business)
  2. Ex-Hub (HKG/ICN/BKK/MNL -> Europe, RT / Open-Jaw / 4-leg TPE stopover with proper staggered dates!)
  3. Reverse Cheap Tickets (EUR -> TPE -> EUR low-fare whitelist + Asia Reverse)
  4. Cheap Asia (Explore + rotated exact dates)
  5. Positioning feeder check (live TPE->HKG/ICN/BKK one-way when Ex-Hub is scheduled)
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import List, Optional, Tuple

from .config import EUR_REVERSE_ORIGINS, EUROPE_DESTINATIONS, ASIA_DESTINATIONS
from .models import SearchTask
from .tfs import (
    build_ex_hub_4leg_url,
    build_one_way_url,
    build_open_jaw_url,
    build_round_trip_url,
)


CABIN_TO_SERPAPI = {
    "economy": 1,
    "premium_economy": 2,
    "business": 3,
    "first": 4,
}


def compute_date_windows(
    today: date,
    min_depart_date: date = date(2027, 3, 1),
    max_horizon_days: int = 330,
) -> dict:
    """Compute Window A (0-6m >= min_depart_date) and Window B (6-11m up to +330d)."""
    start_floor = max(min_depart_date, today + timedelta(days=2))
    horizon_end = today + timedelta(days=max_horizon_days)
    six_month_mark = today + timedelta(days=180)

    window_a_start = start_floor
    window_a_end = min(horizon_end, six_month_mark)
    has_window_a = window_a_start <= window_a_end

    window_b_start = max(start_floor, six_month_mark + timedelta(days=1))
    window_b_end = horizon_end
    has_window_b = window_b_start <= window_b_end

    return {
        "start_floor": start_floor,
        "horizon_end": horizon_end,
        "window_a": (window_a_start, window_a_end) if has_window_a else None,
        "window_b": (window_b_start, window_b_end) if has_window_b else None,
    }


def _pick_date_in_window(
    window: Optional[Tuple[date, date]],
    day_ordinal: int,
    salt: int,
    trip_length: int,
    fallback_start: date,
    horizon_end: date,
    window_label: str = "window_a_0_6m",
    min_start_override: Optional[date] = None,
) -> Tuple[date, date, str]:
    """Deterministically rotate across all dates in a window, ensuring return <= horizon_end."""
    if window is not None:
        w_start, w_end = window
        label = window_label
    else:
        w_start, w_end = fallback_start, horizon_end
        label = window_label

    if min_start_override is not None and min_start_override <= w_end:
        w_start = max(w_start, min_start_override)

    latest_depart = min(w_end, horizon_end - timedelta(days=max(1, trip_length - 1)))
    if latest_depart < w_start:
        depart = w_start
    else:
        span = (latest_depart - w_start).days + 1
        offset = ((day_ordinal * 17) + (salt * 29)) % span
        depart = w_start + timedelta(days=offset)
    ret = min(horizon_end, depart + timedelta(days=max(1, trip_length - 1)))
    if ret <= depart:
        ret = depart + timedelta(days=1)
    return depart, ret, label


def build_daily_search_plan(
    *,
    today: Optional[date] = None,
    min_depart_date: date = date(2027, 3, 1),
    max_horizon_days: int = 330,
    max_tasks: int = 8,
) -> List[SearchTask]:
    """Generate a prioritized list of SerpAPI SearchTasks covering all strategies & horizons.

    Within default budget=8 calls/day:
    1. [Window A] Explore TPE -> Europe (Economy or rotated Business/PE) - 1 call covers ALL Europe!
    2. [Window A] Explore TPE -> Asia (Economy) - 1 call covers ALL Asia!
    3. [Window B] Exact TPE -> Europe Round-Trip (6-11m, rotated cities, Economy)
    4. [Window B] Exact TPE -> Europe Open-Jaw (e.g. MXP/VCE/CDG/AMS in, FCO/FRA/VIE out, Economy)
    5. [Window A/B] TPE -> Europe Business / Premium Economy exact-date monitor!
    6. [Window A/B] Ex-Hub -> Europe (rotates HKG/ICN/BKK/MNL across RT, Open-Jaw, and 4-leg TPE stopover)
    7. [Window A/B] Reverse Cheap Ticket (rotates EUR->TPE Business/Economy whitelist & Asia Reverse)
    8. [Window B] Cheap Asia exact-date (6-11m, rotated TYO/KIX/ICN/BKK/SIN/SGN) OR Ex-Hub feeder
    """
    today = today or date.today()
    n = today.toordinal()
    windows = compute_date_windows(today, min_depart_date=min_depart_date, max_horizon_days=max_horizon_days)
    start_floor = windows["start_floor"]
    horizon_end = windows["horizon_end"]
    win_a = windows["window_a"]
    win_b = windows["window_b"]

    tasks: List[SearchTask] = []

    # --- Task 1: Window A Google Travel Explore: TPE -> Europe (rotates month >= 2027-03 & cabin) ---
    if win_a is not None:
        # Rotate between Economy (5/7 days) and Business/PE (2/7 days) on Explore
        explore_eu_cabin = "business" if n % 7 == 0 else ("premium_economy" if n % 7 == 3 else "economy")
        valid_a_months = sorted({
            (win_a[0] + timedelta(days=d)).month
            for d in range(0, (win_a[1] - win_a[0]).days + 1, 15)
        } | {win_a[0].month, win_a[1].month})
        target_month = valid_a_months[n % len(valid_a_months)]
        tasks.append(
            SearchTask(
                task_id=f"explore_eu_{explore_eu_cabin}_m{target_month}_{today.isoformat()}",
                engine="google_travel_explore",
                strategy="tpe_europe_rt",
                region="europe",
                cabin=explore_eu_cabin,
                horizon_window="window_a_0_6m",
                origin="TPE",
                destination="EUR",
                priority=100,
                params={
                    "engine": "google_travel_explore",
                    "departure_id": "TPE",
                    "arrival_area_id": "/m/02j9z",  # Europe
                    "month": target_month,
                    "travel_duration": 3,  # ~2 weeks
                    "travel_class": CABIN_TO_SERPAPI[explore_eu_cabin],
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
                metadata={"min_depart_date": min_depart_date.isoformat()},
            )
        )

    # --- Task 2: Window A Google Travel Explore: TPE -> Asia ---
    if win_a is not None:
        valid_a_months = sorted({
            (win_a[0] + timedelta(days=d)).month
            for d in range(0, (win_a[1] - win_a[0]).days + 1, 15)
        } | {win_a[0].month, win_a[1].month})
        asia_month = valid_a_months[(n + 1) % len(valid_a_months)]
        tasks.append(
            SearchTask(
                task_id=f"explore_asia_econ_m{asia_month}_{today.isoformat()}",
                engine="google_travel_explore",
                strategy="tpe_asia_cheap",
                region="asia",
                cabin="economy",
                horizon_window="window_a_0_6m",
                origin="TPE",
                destination="ASIA",
                priority=95,
                params={
                    "engine": "google_travel_explore",
                    "departure_id": "TPE",
                    "arrival_area_id": "/m/0j0k",  # Asia
                    "month": asia_month,
                    "travel_duration": 2,  # ~1 week
                    "travel_class": 1,
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
                metadata={"min_depart_date": min_depart_date.isoformat()},
            )
        )

    # --- Task 3: Window B (6-11m) Exact TPE -> Europe Round-Trip (Economy) ---
    eu_city = EUROPE_DESTINATIONS[n % len(EUROPE_DESTINATIONS)]
    eu_days = 11 + (n % 6)  # 11..16 days
    t3_label = "window_b_6_11m" if win_b else "window_a_0_6m"
    dep_b, ret_b, label_b = _pick_date_in_window(
        win_b, n, 1, eu_days, start_floor, horizon_end, window_label=t3_label
    )
    tasks.append(
        SearchTask(
            task_id=f"tpe_eu_rt_{eu_city}_{dep_b.isoformat()}",
            engine="google_flights",
            strategy="tpe_europe_rt",
            region="europe",
            cabin="economy",
            horizon_window="window_b_6_11m" if win_b else label_b,
            origin="TPE",
            destination=eu_city,
            depart_date=dep_b.isoformat(),
            return_date=ret_b.isoformat(),
            outbound_route=f"TPE-{eu_city}",
            inbound_route=f"{eu_city}-TPE",
            priority=90,
            max_stops=2,
            max_layover_minutes=960,
            booking_url=build_round_trip_url("TPE", eu_city, dep_b.isoformat(), ret_b.isoformat(), cabin="economy"),
            params={
                "engine": "google_flights",
                "type": 1,
                "departure_id": "TPE",
                "arrival_id": eu_city,
                "outbound_date": dep_b.isoformat(),
                "return_date": ret_b.isoformat(),
                "travel_class": 1,
                "currency": "TWD",
                "hl": "en",
                "gl": "tw",
            },
        )
    )

    # --- Task 4: Window B/A TPE -> Europe Open-Jaw (NO stops inside multi_city_json!) ---
    open_jaw_pairs = [
        ("MXP", "FCO"),
        ("VCE", "FCO"),
        ("CDG", "AMS"),
        ("PRG", "VIE"),
        ("FRA", "ZRH"),
        ("BCN", "MAD"),
        ("LHR", "CDG"),
    ]
    oj_in, oj_out = open_jaw_pairs[n % len(open_jaw_pairs)]
    oj_win = win_b if (n % 2 == 0 and win_b) else win_a
    dep_oj, ret_oj, _ = _pick_date_in_window(oj_win, n, 2, 13, start_floor, horizon_end)
    oj_legs = [
        {"departure_id": "TPE", "arrival_id": oj_in, "date": dep_oj.isoformat()},
        {"departure_id": oj_out, "arrival_id": "TPE", "date": ret_oj.isoformat()},
    ]
    tasks.append(
        SearchTask(
            task_id=f"tpe_eu_oj_{oj_in}_{oj_out}_{dep_oj.isoformat()}",
            engine="google_flights",
            strategy="tpe_europe_open_jaw",
            region="europe",
            cabin="economy",
            horizon_window="window_b_6_11m" if oj_win == win_b else "window_a_0_6m",
            origin="TPE",
            destination=oj_in,
            depart_date=dep_oj.isoformat(),
            return_date=ret_oj.isoformat(),
            outbound_route=f"TPE-{oj_in}",
            inbound_route=f"{oj_out}-TPE",
            priority=85,
            max_stops=2,
            max_layover_minutes=960,
            booking_url=build_open_jaw_url("TPE", oj_in, oj_out, "TPE", dep_oj.isoformat(), ret_oj.isoformat()),
            params={
                "engine": "google_flights",
                "type": 3,
                "multi_city_json": json.dumps(oj_legs),
                "travel_class": 1,
                "currency": "TWD",
                "hl": "en",
                "gl": "tw",
            },
        )
    )

    # --- Task 5: Dedicated Business / Premium Economy Monitor (TPE -> Europe) ---
    prem_cabin = "business" if n % 2 == 0 else "premium_economy"
    prem_dest = EUROPE_DESTINATIONS[(n + 3) % len(EUROPE_DESTINATIONS)]
    prem_win = win_a if (n % 2 == 0 and win_a) else win_b
    dep_p, ret_p, _ = _pick_date_in_window(prem_win, n, 3, 12, start_floor, horizon_end)
    tasks.append(
        SearchTask(
            task_id=f"tpe_eu_{prem_cabin}_{prem_dest}_{dep_p.isoformat()}",
            engine="google_flights",
            strategy="tpe_europe_rt",
            region="europe",
            cabin=prem_cabin,
            horizon_window="window_a_0_6m" if prem_win == win_a else "window_b_6_11m",
            origin="TPE",
            destination=prem_dest,
            depart_date=dep_p.isoformat(),
            return_date=ret_p.isoformat(),
            outbound_route=f"TPE-{prem_dest}",
            inbound_route=f"{prem_dest}-TPE",
            priority=88,
            max_stops=2,
            max_layover_minutes=960,
            booking_url=build_round_trip_url("TPE", prem_dest, dep_p.isoformat(), ret_p.isoformat(), cabin=prem_cabin),
            params={
                "engine": "google_flights",
                "type": 1,
                "departure_id": "TPE",
                "arrival_id": prem_dest,
                "outbound_date": dep_p.isoformat(),
                "return_date": ret_p.isoformat(),
                "travel_class": CABIN_TO_SERPAPI[prem_cabin],
                "currency": "TWD",
                "hl": "en",
                "gl": "tw",
            },
        )
    )

    # --- Task 6: Ex-Hub Strategy (rotates RT, Open-Jaw, and 4-leg TPE stopover; Economy & Business!) ---
    ex_hubs = ["HKG", "ICN", "BKK", "MNL", "MFM"]
    hub = ex_hubs[n % len(ex_hubs)]
    ex_dest = EUROPE_DESTINATIONS[(n + 5) % len(EUROPE_DESTINATIONS)]
    ex_mode = ["ex_hub_rt", "ex_hub_open_jaw", "ex_hub_4leg_stopover"][n % 3]
    ex_cabin = "business" if n % 3 == 0 else "economy"
    ex_win = win_b if (n % 2 == 1 and win_b) else win_a
    ex_win_label = "window_b_6_11m" if ex_win == win_b else "window_a_0_6m"
    # Ensure T-1 positioning feeder date also respects min_depart_date (>= 2027-03-01)
    ex_min_start = min_depart_date + timedelta(days=1)

    if ex_mode == "ex_hub_4leg_stopover" and hub in ("HKG", "MFM", "BKK", "MNL"):
        # Proper staggered dates! Fixes RomeWatch's broken same-day HKG-TPE + TPE-EUR split.
        # Reserve 22-day total span so leg1 < leg2 < leg3 < leg4 <= horizon_end always holds cleanly.
        # Leg1: HUB->TPE (D), Leg2: TPE->EUR (D+2), Leg3: EUR->TPE (D+14), Leg4: TPE->HUB (D+21)
        dep_ex, _, _ = _pick_date_in_window(
            ex_win, n, 4, 22, start_floor, horizon_end,
            window_label=ex_win_label, min_start_override=ex_min_start,
        )
        leg1_d = dep_ex
        leg2_d = leg1_d + timedelta(days=2)
        leg3_d = min(leg2_d + timedelta(days=12), horizon_end - timedelta(days=7))
        if leg3_d <= leg2_d + timedelta(days=3):
            leg3_d = min(leg2_d + timedelta(days=6), horizon_end - timedelta(days=2))
        leg4_d = min(leg3_d + timedelta(days=7), horizon_end)
        if leg4_d <= leg3_d:
            leg4_d = leg3_d + timedelta(days=1)
        legs_4 = [
            {"departure_id": hub, "arrival_id": "TPE", "date": leg1_d.isoformat()},
            {"departure_id": "TPE", "arrival_id": ex_dest, "date": leg2_d.isoformat()},
            {"departure_id": ex_dest, "arrival_id": "TPE", "date": leg3_d.isoformat()},
            {"departure_id": "TPE", "arrival_id": hub, "date": leg4_d.isoformat()},
        ]
        feeder_date = max(min_depart_date, leg1_d - timedelta(days=1))
        feeder_url = build_one_way_url("TPE", hub, feeder_date.isoformat(), direct_only=True)
        tasks.append(
            SearchTask(
                task_id=f"exhub_4leg_{hub}_{ex_dest}_{ex_cabin}_{leg1_d.isoformat()}",
                engine="google_flights",
                strategy="ex_hub_4leg_stopover",
                region="europe",
                cabin=ex_cabin,
                horizon_window=ex_win_label,
                origin=hub,
                destination=ex_dest,
                depart_date=leg1_d.isoformat(),
                return_date=leg3_d.isoformat(),
                outbound_route=f"{hub}-TPE / TPE-{ex_dest}",
                inbound_route=f"{ex_dest}-TPE / TPE-{hub}",
                priority=82,
                max_stops=2,
                max_layover_minutes=960,
                booking_url=build_ex_hub_4leg_url(
                    hub, ex_dest, leg1_d.isoformat(), leg2_d.isoformat(),
                    leg3_d.isoformat(), leg4_d.isoformat(), cabin=ex_cabin
                ),
                extra_urls=[feeder_url],
                params={
                    "engine": "google_flights",
                    "type": 3,
                    "multi_city_json": json.dumps(legs_4),
                    "travel_class": CABIN_TO_SERPAPI[ex_cabin],
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
                metadata={"hub": hub, "ex_mode": "ex_hub_4leg_stopover"},
            )
        )
    elif ex_mode == "ex_hub_open_jaw":
        dep_ex, ret_ex, _ = _pick_date_in_window(
            ex_win, n, 4, 14, start_floor, horizon_end,
            window_label=ex_win_label, min_start_override=ex_min_start,
        )
        # HUB -> EUR, EUR -> TPE (only needs 1x OW TPE->HUB positioning!)
        oj_ex_legs = [
            {"departure_id": hub, "arrival_id": ex_dest, "date": dep_ex.isoformat()},
            {"departure_id": ex_dest, "arrival_id": "TPE", "date": ret_ex.isoformat()},
        ]
        feeder_date = max(min_depart_date, dep_ex - timedelta(days=1))
        feeder_url = build_one_way_url("TPE", hub, feeder_date.isoformat(), direct_only=True)
        tasks.append(
            SearchTask(
                task_id=f"exhub_oj_{hub}_{ex_dest}_{ex_cabin}_{dep_ex.isoformat()}",
                engine="google_flights",
                strategy="ex_hub_open_jaw",
                region="europe",
                cabin=ex_cabin,
                horizon_window=ex_win_label,
                origin=hub,
                destination=ex_dest,
                depart_date=dep_ex.isoformat(),
                return_date=ret_ex.isoformat(),
                outbound_route=f"{hub}-{ex_dest}",
                inbound_route=f"{ex_dest}-TPE",
                priority=82,
                max_stops=2,
                max_layover_minutes=960,
                booking_url=build_open_jaw_url(hub, ex_dest, ex_dest, "TPE", dep_ex.isoformat(), ret_ex.isoformat(), cabin=ex_cabin),
                extra_urls=[feeder_url],
                params={
                    "engine": "google_flights",
                    "type": 3,
                    "multi_city_json": json.dumps(oj_ex_legs),
                    "travel_class": CABIN_TO_SERPAPI[ex_cabin],
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
                metadata={"hub": hub, "ex_mode": "ex_hub_open_jaw"},
            )
        )
    else:
        dep_ex, ret_ex, _ = _pick_date_in_window(
            ex_win, n, 4, 14, start_floor, horizon_end,
            window_label=ex_win_label, min_start_override=ex_min_start,
        )
        # Ex-Hub Round-Trip: HUB -> EUR -> HUB
        feeder_date = max(min_depart_date, dep_ex - timedelta(days=1))
        feeder_ret = min(horizon_end, ret_ex + timedelta(days=1))
        feeder_url = build_round_trip_url("TPE", hub, feeder_date.isoformat(), feeder_ret.isoformat())
        tasks.append(
            SearchTask(
                task_id=f"exhub_rt_{hub}_{ex_dest}_{ex_cabin}_{dep_ex.isoformat()}",
                engine="google_flights",
                strategy="ex_hub_rt",
                region="europe",
                cabin=ex_cabin,
                horizon_window=ex_win_label,
                origin=hub,
                destination=ex_dest,
                depart_date=dep_ex.isoformat(),
                return_date=ret_ex.isoformat(),
                outbound_route=f"{hub}-{ex_dest}",
                inbound_route=f"{ex_dest}-{hub}",
                priority=82,
                max_stops=2,
                max_layover_minutes=960,
                booking_url=build_round_trip_url(hub, ex_dest, dep_ex.isoformat(), ret_ex.isoformat(), cabin=ex_cabin),
                extra_urls=[feeder_url],
                params={
                    "engine": "google_flights",
                    "type": 1,
                    "departure_id": hub,
                    "arrival_id": ex_dest,
                    "outbound_date": dep_ex.isoformat(),
                    "return_date": ret_ex.isoformat(),
                    "travel_class": CABIN_TO_SERPAPI[ex_cabin],
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
                metadata={"hub": hub, "ex_mode": "ex_hub_rt"},
            )
        )

    # --- Task 7: Reverse Cheap Ticket (alternates EUR->TPE->EUR low-fare whitelist & Asia Reverse) ---
    if n % 2 == 0:
        rev_origin = EUR_REVERSE_ORIGINS[n % len(EUR_REVERSE_ORIGINS)]
        rev_cabin = "business" if (n % 4 == 0) else "economy"
        rev_win = win_b if win_b else win_a
        dep_r, ret_r, _ = _pick_date_in_window(rev_win, n, 5, 14, start_floor, horizon_end)
        tasks.append(
            SearchTask(
                task_id=f"rev_eur_{rev_origin}_TPE_{rev_cabin}_{dep_r.isoformat()}",
                engine="google_flights",
                strategy="reverse_europe",
                region="europe",
                cabin=rev_cabin,
                horizon_window="window_b_6_11m" if rev_win == win_b else "window_a_0_6m",
                origin=rev_origin,
                destination="TPE",
                depart_date=dep_r.isoformat(),
                return_date=ret_r.isoformat(),
                outbound_route=f"{rev_origin}-TPE",
                inbound_route=f"TPE-{rev_origin}",
                priority=78,
                max_stops=2,
                max_layover_minutes=960,
                booking_url=build_round_trip_url(rev_origin, "TPE", dep_r.isoformat(), ret_r.isoformat(), cabin=rev_cabin),
                params={
                    "engine": "google_flights",
                    "type": 1,
                    "departure_id": rev_origin,
                    "arrival_id": "TPE",
                    "outbound_date": dep_r.isoformat(),
                    "return_date": ret_r.isoformat(),
                    "travel_class": CABIN_TO_SERPAPI[rev_cabin],
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
            )
        )
    else:
        rev_asia_hubs = ["NRT", "KIX", "ICN", "BKK", "HKG"]
        rev_hub = rev_asia_hubs[n % len(rev_asia_hubs)]
        rev_win = win_a if win_a else win_b
        dep_r, ret_r, _ = _pick_date_in_window(rev_win, n, 5, 30, start_floor, horizon_end)
        tasks.append(
            SearchTask(
                task_id=f"rev_asia_{rev_hub}_TPE_{dep_r.isoformat()}",
                engine="google_flights",
                strategy="reverse_asia",
                region="asia",
                cabin="economy",
                horizon_window="window_a_0_6m" if rev_win == win_a else "window_b_6_11m",
                origin=rev_hub,
                destination="TPE",
                depart_date=dep_r.isoformat(),
                return_date=ret_r.isoformat(),
                outbound_route=f"{rev_hub}-TPE",
                inbound_route=f"TPE-{rev_hub}",
                priority=78,
                max_stops=1,
                max_layover_minutes=480,
                booking_url=build_round_trip_url(rev_hub, "TPE", dep_r.isoformat(), ret_r.isoformat(), cabin="economy"),
                params={
                    "engine": "google_flights",
                    "type": 1,
                    "departure_id": rev_hub,
                    "arrival_id": "TPE",
                    "outbound_date": dep_r.isoformat(),
                    "return_date": ret_r.isoformat(),
                    "travel_class": 1,
                    "currency": "TWD",
                    "hl": "en",
                    "gl": "tw",
                },
            )
        )

    # --- Task 8: Window B (6-11m) Cheap Asia Exact-Date Probe ---
    asia_dest = ASIA_DESTINATIONS[n % len(ASIA_DESTINATIONS)]
    asia_days = 5 + (n % 4)  # 5..8 days
    dep_ab, ret_ab, _ = _pick_date_in_window(win_b or win_a, n, 6, asia_days, start_floor, horizon_end)
    tasks.append(
        SearchTask(
            task_id=f"tpe_asia_b_{asia_dest}_{dep_ab.isoformat()}",
            engine="google_flights",
            strategy="tpe_asia_cheap",
            region="asia",
            cabin="economy",
            horizon_window="window_b_6_11m" if win_b else "window_a_0_6m",
            origin="TPE",
            destination=asia_dest,
            depart_date=dep_ab.isoformat(),
            return_date=ret_ab.isoformat(),
            outbound_route=f"TPE-{asia_dest}",
            inbound_route=f"{asia_dest}-TPE",
            priority=74,
            max_stops=1,
            max_layover_minutes=480,
            booking_url=build_round_trip_url("TPE", asia_dest, dep_ab.isoformat(), ret_ab.isoformat(), cabin="economy"),
            params={
                "engine": "google_flights",
                "type": 1,
                "departure_id": "TPE",
                "arrival_id": asia_dest,
                "outbound_date": dep_ab.isoformat(),
                "return_date": ret_ab.isoformat(),
                "travel_class": 1,
                "currency": "TWD",
                "hl": "en",
                "gl": "tw",
            },
        )
    )

    tasks.sort(key=lambda t: t.priority, reverse=True)
    return tasks[:max_tasks]
