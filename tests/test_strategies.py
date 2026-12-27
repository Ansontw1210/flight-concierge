"""Tests for Ex-Hub positioning, BR/CI/JX 4-leg stopover warnings, and Reverse calculators."""

from flight_concierge.models import FareOffer
from flight_concierge.strategies import (
    analyze_ex_hub_offer,
    compute_nested_dual_trip,
    enrich_ex_hub_offers,
    evaluate_eur_reverse_whitelist,
)


def _sample_offer(**kwargs) -> FareOffer:
    base = dict(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="ex_hub_4leg_stopover",
        region="europe",
        origin="HKG",
        destination="MXP",
        depart_date="2027-05-10",
        return_date="2027-05-24",
        trip_days=15,
        outbound_route="HKG-TPE / TPE-MXP",
        inbound_route="MXP-TPE / TPE-HKG",
        cabin="business",
        price_twd=68000,
    )
    base.update(kwargs)
    return FareOffer(**base)


def test_ex_hub_4leg_includes_br_ci_jx_rules_and_positioning_cost():
    offer = _sample_offer()
    analysis = analyze_ex_hub_offer(offer, live_positioning_twd=2100, tpe_direct_benchmark_twd=98000)

    assert analysis.positioning_twd == 2100
    assert analysis.positioning_source == "live_serpapi"
    assert analysis.total_without_hotel_twd == 70100
    assert analysis.total_with_hotel_twd == 70100 + 2800
    assert analysis.savings_vs_tpe_twd == 98000 - 70100
    assert any("No-Show" in r for r in analysis.carrier_rule_notes)
    assert any("BR" in r and "CI" in r and "JX" in r for r in analysis.carrier_rule_notes)


def test_enrich_ex_hub_offers_computes_savings_vs_tpe_offer():
    tpe = _sample_offer(
        strategy="tpe_europe_rt",
        origin="TPE",
        destination="MXP",
        cabin="economy",
        price_twd=28000,
        effective_price_twd=28000,
    )
    ex = _sample_offer(
        strategy="ex_hub_open_jaw",
        origin="HKG",
        destination="MXP",
        cabin="economy",
        price_twd=19500,
        effective_price_twd=19500,
    )
    analyses = enrich_ex_hub_offers([tpe, ex])
    assert len(analyses) == 1
    assert ex.positioning_cost_twd == 2200  # HKG OW baseline
    assert ex.effective_price_twd == 21700
    assert ex.vs_baseline_savings_twd == 28000 - 21700
    assert "省 NT$6,300" in ex.notes


def test_nested_dual_trip_calculator_valid_and_invalid_dates():
    plan = compute_nested_dual_trip(
        hub="NRT",
        anchor_tpe_to_hub_twd=11500,
        reverse_hub_to_tpe_twd=7500,
        standard_tpe_rt_twd=12000,
        trip1_depart="2027-04-01",
        trip1_return="2027-04-06",
        trip2_depart="2027-06-10",
        trip2_return="2027-06-15",
    )
    assert plan.is_date_sequence_valid
    assert plan.total_two_trips_twd == 19000
    assert plan.avg_per_trip_twd == 9500
    assert plan.savings_total_twd == 5000
    assert plan.savings_per_trip_twd == 2500

    bad = compute_nested_dual_trip(
        hub="NRT",
        anchor_tpe_to_hub_twd=11500,
        reverse_hub_to_tpe_twd=7500,
        standard_tpe_rt_twd=12000,
        trip1_depart="2027-04-01",
        trip1_return="2027-06-12",  # overlaps trip2_depart!
        trip2_depart="2027-06-10",
        trip2_return="2027-06-15",
    )
    assert not bad.is_date_sequence_valid
    assert any("日期順序異常" in n for n in bad.notes)


def test_eur_reverse_whitelist():
    rev_arn = _sample_offer(strategy="reverse_europe", origin="ARN", destination="TPE", cabin="business", price_twd=54000)
    assert evaluate_eur_reverse_whitelist(rev_arn) is True
    assert "白名單" in rev_arn.notes

    non_wl = _sample_offer(strategy="reverse_europe", origin="JFK", destination="TPE", cabin="business", price_twd=80000)
    assert evaluate_eur_reverse_whitelist(non_wl) is False
