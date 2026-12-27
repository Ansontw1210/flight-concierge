"""Tests for dual-window date planning (>= 2027-03-01) and SerpAPI quota management."""

import json
from datetime import date, datetime, timedelta, timezone

from flight_concierge.db import FlightDatabase
from flight_concierge.planner import build_daily_search_plan, compute_date_windows
from flight_concierge.quota import QuotaManager


def test_date_windows_from_2026_12_27_cover_both_0_6m_and_6_11m():
    today = date(2026, 12, 27)
    min_dep = date(2027, 3, 1)
    win = compute_date_windows(today, min_depart_date=min_dep, max_horizon_days=330)

    assert win["start_floor"] == date(2027, 3, 1)
    assert win["window_a"] == (date(2027, 3, 1), date(2027, 6, 25))
    assert win["window_b"] == (date(2027, 6, 26), date(2027, 11, 22))


def test_daily_plan_respects_min_depart_date_and_never_puts_stops_in_multicity():
    min_dep = date(2027, 3, 1)
    seen_strategies = set()
    seen_cabins = set()
    seen_windows = set()

    # Rotate across 14 consecutive days starting 2026-12-27
    for offset in range(14):
        day = date(2026, 12, 27) + timedelta(days=offset)
        tasks = build_daily_search_plan(today=day, min_depart_date=min_dep, max_tasks=8)
        assert len(tasks) == 8

        for t in tasks:
            seen_strategies.add(t.strategy)
            seen_cabins.add(t.cabin)
            seen_windows.add(t.horizon_window)

            if t.depart_date:
                assert date.fromisoformat(t.depart_date) >= min_dep
            if t.return_date:
                assert date.fromisoformat(t.return_date) > date.fromisoformat(t.depart_date)

            # Critical fix over RomeWatch: NEVER send `stops` inside multi_city_json!
            if "multi_city_json" in t.params:
                legs = json.loads(t.params["multi_city_json"])
                for leg in legs:
                    assert "stops" not in leg
                # Ex-Hub 4-leg must have strictly increasing dates (not broken same-day split!)
                if t.strategy == "ex_hub_4leg_stopover":
                    dates = [date.fromisoformat(leg["date"]) for leg in legs]
                    assert len(dates) == 4
                    assert dates[0] < dates[1] < dates[2] < dates[3]

    # Over 2 weeks, every core strategy, cabin, and both horizon windows MUST be covered
    assert {"tpe_europe_rt", "tpe_europe_open_jaw", "tpe_asia_cheap", "reverse_europe", "reverse_asia"}.issubset(
        seen_strategies
    )
    assert any(s.startswith("ex_hub_") for s in seen_strategies)
    assert {"economy", "premium_economy", "business"}.issubset(seen_cabins)
    assert {"window_a_0_6m", "window_b_6_11m"} == seen_windows


def test_quota_manager_enforces_daily_and_monthly_caps(tmp_path):
    db = FlightDatabase(tmp_path / "test.db")
    qm = QuotaManager(db, monthly_limit=20, daily_limit=4, reserve_buffer=2)
    now = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)

    st0 = qm.status(when=now)
    assert st0.monthly_remaining == 20
    assert st0.daily_remaining == 4
    assert st0.effective_run_budget == 4

    for i in range(4):
        assert qm.can_spend(1, when=now)
        qm.record(engine="google_flights", task_id=f"t{i}", when=now)

    # Daily limit reached
    assert not qm.can_spend(1, when=now)

    # Next day, daily resets, monthly continues
    next_day = now + timedelta(days=1)
    assert qm.status(when=next_day).monthly_used == 4
    assert qm.status(when=next_day).daily_used == 0
    assert qm.can_spend(1, when=next_day)

    # Exhaust up to reserve buffer within the same month (4 + 14 = 18 used)
    for i in range(14):
        qm.record(engine="google_flights", task_id=f"m{i}", when=next_day + timedelta(days=i // 4))
    later = next_day + timedelta(days=5)  # 2026-12-16, still Dec 2026
    st_later = qm.status(when=later)
    assert st_later.monthly_remaining == 2
    assert st_later.effective_run_budget == 0
    # Scheduled run blocked by reserve buffer, emergency bypass allowed
    assert not qm.can_spend(1, bypass_reserve=False, when=later)
    assert qm.can_spend(1, bypass_reserve=True, when=later)
    qm.record(engine="google_flights", task_id="r1", when=later)
    qm.record(engine="google_flights", task_id="r2", when=later)
    assert qm.status(when=later).monthly_remaining == 0
    assert not qm.can_spend(1, bypass_reserve=True, when=later)

    # Month rollover resets monthly budget automatically
    jan_1 = datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)
    assert qm.status(when=jan_1).monthly_used == 0
    assert qm.status(when=jan_1).monthly_remaining == 20
    assert qm.can_spend(1, when=jan_1)
