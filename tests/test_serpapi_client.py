"""Tests for SerpAPI client: 4-track extraction, client-side filtering, Explore date guard, quota errors."""

import json
from unittest.mock import MagicMock
import pytest

from flight_concierge.db import FlightDatabase
from flight_concierge.models import SearchTask
from flight_concierge.quota import QuotaManager
from flight_concierge.serpapi_client import (
    SerpApiClient,
    SerpApiQuotaError,
    parse_explore_response,
    parse_flights_response,
)


def test_parse_flights_extracts_all_4_tracks_independently_and_filters_layovers():
    task = SearchTask(
        task_id="t1",
        engine="google_flights",
        strategy="tpe_europe_rt",
        region="europe",
        cabin="economy",
        horizon_window="window_b_6_11m",
        origin="TPE",
        destination="FCO",
        depart_date="2027-09-10",
        return_date="2027-09-22",
        max_stops=1,
        max_layover_minutes=600,
        params={"engine": "google_flights", "type": 1},
    )

    payload = {
        "best_flights": [
            # Track: cn_carrier (cheapest overall — must NOT hide direct or non-CN!)
            {
                "price": 18500,
                "total_duration": 1200,
                "flights": [
                    {"airline": "China Eastern", "flight_number": "MU 5006"},
                    {"airline": "China Eastern", "flight_number": "MU 787"},
                ],
                "layovers": [{"id": "PVG", "duration": 180}],
            },
            # Track: direct (China Airlines - Taiwan!)
            {
                "price": 27500,
                "total_duration": 840,
                "flights": [{"airline": "China Airlines", "flight_number": "CI 75"}],
                "layovers": [],
            },
        ],
        "other_flights": [
            # Track: non_cn_1stop
            {
                "price": 23000,
                "total_duration": 1100,
                "flights": [
                    {"airline": "Cathay Pacific", "flight_number": "CX 495"},
                    {"airline": "Cathay Pacific", "flight_number": "CX 293"},
                ],
                "layovers": [{"id": "HKG", "duration": 150}],
            },
            # Track: lcc (Scoot)
            {
                "price": 19500,
                "total_duration": 1350,
                "flights": [
                    {"airline": "Scoot", "flight_number": "TR 899"},
                    {"airline": "Scoot", "flight_number": "TR 720"},
                ],
                "layovers": [{"id": "SIN", "duration": 210}],
            },
            # Filtered out: excessive layover > 600 min
            {
                "price": 14000,
                "total_duration": 2200,
                "flights": [
                    {"airline": "Air China", "flight_number": "CA 186"},
                    {"airline": "Air China", "flight_number": "CA 939"},
                ],
                "layovers": [{"id": "PEK", "duration": 900}],
            },
            # Filtered out: 2 stops > max_stops=1
            {
                "price": 15000,
                "total_duration": 1600,
                "flights": [
                    {"airline": "EVA Air", "flight_number": "BR 1"},
                    {"airline": "EVA Air", "flight_number": "BR 2"},
                    {"airline": "EVA Air", "flight_number": "BR 3"},
                ],
                "layovers": [{"id": "BKK", "duration": 90}, {"id": "VIE", "duration": 90}],
            },
        ],
    }

    offers = parse_flights_response(payload, task)
    by_track = {o.track: o for o in offers}
    assert set(by_track.keys()) == {"cn_carrier", "non_cn_1stop", "lcc", "direct"}

    # Chinese carrier retained AND explicitly tagged
    assert by_track["cn_carrier"].price_twd == 18500
    assert by_track["cn_carrier"].is_chinese_carrier
    assert by_track["cn_carrier"].transits_mainland_china
    assert "PVG" in by_track["cn_carrier"].cn_badge

    # Direct China Airlines NOT tagged as mainland Chinese
    assert by_track["direct"].price_twd == 27500
    assert not by_track["direct"].is_chinese_carrier
    assert by_track["direct"].cn_badge == ""

    # LCC baggage added to effective price
    assert by_track["lcc"].price_twd == 19500
    assert by_track["lcc"].baggage_estimate_twd == 4800
    assert by_track["lcc"].effective_price_twd == 24300


def test_parse_explore_filters_dates_before_2027_03_01():
    task = SearchTask(
        task_id="exp1",
        engine="google_travel_explore",
        strategy="tpe_europe_rt",
        region="europe",
        cabin="economy",
        horizon_window="window_a_0_6m",
        origin="TPE",
        destination="EUR",
        params={"engine": "google_travel_explore"},
        metadata={"min_depart_date": "2027-03-01"},
    )
    payload = {
        "destinations": [
            {
                "name": "Rome (too early)",
                "destination_airport": {"code": "FCO"},
                "start_date": "2027-02-20",
                "end_date": "2027-03-05",
                "flight_price": 19000,
                "number_of_stops": 1,
                "airline": "Air China",
                "airline_code": "CA",
            },
            {
                "name": "Milan (valid)",
                "destination_airport": {"code": "MXP"},
                "start_date": "2027-03-12",
                "end_date": "2027-03-25",
                "flight_price": 21500,
                "number_of_stops": 1,
                "airline": "Air China",
                "airline_code": "CA",
            },
        ]
    }
    offers = parse_explore_response(payload, task)
    assert len(offers) == 1
    assert offers[0].destination == "MXP"
    assert offers[0].is_chinese_carrier
    assert "陸籍" in offers[0].cn_badge


def test_serpapi_client_strips_multicity_stops_and_handles_429(tmp_path):
    db = FlightDatabase(tmp_path / "q.db")
    qm = QuotaManager(db, monthly_limit=10, daily_limit=5)
    sess = MagicMock()

    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = {"best_flights": []}
    sess.get.return_value = ok_resp

    client = SerpApiClient("fake_key", quota=qm, session=sess)
    task = SearchTask(
        task_id="mc1",
        engine="google_flights",
        strategy="tpe_europe_open_jaw",
        region="europe",
        cabin="economy",
        horizon_window="window_b_6_11m",
        origin="TPE",
        destination="MXP",
        params={
            "engine": "google_flights",
            "type": 3,
            "multi_city_json": json.dumps([
                {"departure_id": "TPE", "arrival_id": "MXP", "date": "2027-08-01", "stops": 1},
                {"departure_id": "FCO", "arrival_id": "TPE", "date": "2027-08-14", "stops": 2},
            ]),
        },
    )
    client.execute_task(task)
    sent_legs = json.loads(sess.get.call_args.kwargs["params"]["multi_city_json"])
    assert all("stops" not in leg for leg in sent_legs)
    assert qm.status().monthly_used == 1

    # HTTP 429 raises SerpApiQuotaError
    rate_resp = MagicMock(status_code=429)
    sess.get.return_value = rate_resp
    with pytest.raises(SerpApiQuotaError):
        client.execute_task(task)
