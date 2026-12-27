"""Tests for P10/median anomaly detection, DB persistence, and read-only RomeWatch import."""

from pathlib import Path

from flight_concierge.analytics import compute_p10_and_median, evaluate_offers_and_detect_anomalies
from flight_concierge.db import FlightDatabase
from flight_concierge.models import FareOffer


def test_compute_p10_and_median_edge_cases():
    assert compute_p10_and_median([]) == (None, None)
    assert compute_p10_and_median([0, -100]) == (None, None)
    assert compute_p10_and_median([25000]) == (25000, 25000)

    p10, med = compute_p10_and_median([10000, 20000, 30000, 40000, 50000, 60000, 70000, 80000, 90000, 100000])
    assert med == 55000
    assert p10 == 19000


def test_statistical_and_absolute_bug_detection(tmp_path):
    db = FlightDatabase(tmp_path / "anomalies.db")

    # Seed 8 historical TPE-FCO economy prices around ~34,000 TWD
    hist_offers = [
        FareOffer(
            checked_at=f"2026-12-{10+i:02d}T00:00:00+00:00",
            source="serpapi_flights",
            strategy="tpe_europe_rt",
            region="europe",
            origin="TPE",
            destination="FCO",
            depart_date="2027-07-01",
            return_date="2027-07-14",
            cabin="economy",
            price_twd=32000 + i * 1000,
            effective_price_twd=32000 + i * 1000,
        )
        for i in range(8)
    ]
    db.insert_offers(hist_offers)

    # New offer at NT$19,500 (~55% of median 35,500 -> statistical BUG!)
    stat_bug = FareOffer(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="tpe_europe_rt",
        region="europe",
        origin="TPE",
        destination="FCO",
        depart_date="2027-07-05",
        return_date="2027-07-18",
        cabin="economy",
        price_twd=19500,
        effective_price_twd=19500,
        airlines=["EVA Air"],
    )
    # Business class absolute BUG (<= 52,000 TWD)
    biz_bug = FareOffer(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="tpe_europe_rt",
        region="europe",
        origin="TPE",
        destination="CDG",
        depart_date="2027-04-10",
        return_date="2027-04-22",
        cabin="business",
        price_twd=47000,
        effective_price_twd=47000,
        airlines=["Air China"],
        is_chinese_carrier=True,
        cn_badge="🇨🇳 陸籍航空",
    )
    # Normal expensive offer
    normal = FareOffer(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="tpe_europe_rt",
        region="europe",
        origin="TPE",
        destination="FCO",
        depart_date="2027-08-01",
        return_date="2027-08-14",
        cabin="economy",
        price_twd=36000,
        effective_price_twd=36000,
    )

    alerts = evaluate_offers_and_detect_anomalies([stat_bug, biz_bug, normal], db=db)
    assert stat_bug.is_bug_candidate and stat_bug.is_deal
    assert "歷史中位數" in stat_bug.anomaly_reason
    assert biz_bug.is_bug_candidate and biz_bug.is_deal
    assert not normal.is_bug_candidate and not normal.is_deal
    assert len(alerts) == 2
    assert any(a.is_chinese_carrier and a.cabin == "business" for a in alerts)


def test_import_romewatch_history_is_idempotent_and_readonly(tmp_path):
    csv_path = Path(__file__).resolve().parent.parent / "RomeWatch" / "history.csv"
    assert csv_path.exists(), "RomeWatch/history.csv must remain intact"
    original_bytes = csv_path.read_bytes()

    db = FlightDatabase(tmp_path / "legacy.db")
    count_first = db.import_romewatch_history(csv_path)
    count_second = db.import_romewatch_history(csv_path)

    assert count_first > 50
    assert count_second == 0  # Idempotent
    assert csv_path.read_bytes() == original_bytes  # Strictly read-only
