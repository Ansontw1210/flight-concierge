"""Regression tests covering real bugs discovered during skeptical code review."""

import base64
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from flight_concierge.airtrfx_scraper import scrape_airtrfx_targets
from flight_concierge.bug_radar import (
    classify_external_item,
    extract_price_hint,
    parse_secretflying_html,
    run_external_bug_radar,
)
from flight_concierge.carriers import (
    classify_itinerary,
    detect_chinese_carrier_in_text,
    is_chinese_mainland_airline,
)
from flight_concierge.db import FlightDatabase
from flight_concierge.models import BugAlert, FareOffer, SearchTask
from flight_concierge.notifier_discord import DiscordNotifier
from flight_concierge.notifier_email import build_digest_email
from flight_concierge.planner import build_daily_search_plan
from flight_concierge.serpapi_client import (
    SerpApiClient,
    SerpApiQuotaError,
    parse_explore_response,
)
from flight_concierge.strategies import enrich_ex_hub_offers


def test_carriers_can_word_does_not_false_match_guangzhou_and_real_can_does():
    # English word "can" / "CAN" in prose must NOT be flagged as Guangzhou airport
    for benign in [
        "Cathay Pacific Cuts Fuel Surcharges Again - passengers can save on Europe flights",
        "YOU CAN BOOK TPE-CDG Business Class on EVA Air for $1800",
        "China Airlines nonstop TPE-FCO deal where you can earn miles",
    ]:
        is_cn, labels = detect_chinese_carrier_in_text(benign)
        assert not is_cn, f"False positive on: {benign} -> {labels}"

    # Actual Guangzhou transit / route MUST be flagged
    for real_can in [
        "TPE-CDG Business Class via CAN $1,250 RT",
        "Cheap Europe flight (CAN) transit NT$17,000",
        "TPE-CAN-FCO roundtrip deal",
        "Fly via Guangzhou to Rome NT$18,500",
    ]:
        is_cn, labels = detect_chinese_carrier_in_text(real_can)
        assert is_cn and any("CAN" in x for x in labels), f"Missed CAN on: {real_can}"


def test_carriers_misaligned_codes_and_multi_carrier_strings():
    # Combined carrier name containing non-mainland + mainland carrier
    assert is_chinese_mainland_airline(name="EVA Air / Sichuan Airlines") == "3U"
    assert is_chinese_mainland_airline(name="China Airlines / Air China") == "CA"
    assert is_chinese_mainland_airline(name="China Airlines") is None

    # Misaligned deduplicated lists (e.g. airlines has 2 items, codes only has CI)
    cls = classify_itinerary(
        airlines=["Air China", "China Airlines"],
        airline_codes=["CI"],
        stops=1,
        region="europe",
    )
    assert cls.is_chinese_carrier is True
    assert cls.track == "cn_carrier"
    assert "陸籍" in cls.cn_badge


def test_bug_radar_filters_non_flight_noise_case_sensitive_airports_and_jpy_krw():
    # Cruises, reviews, fuel surcharge news must be excluded
    assert (
        classify_external_item(
            source="travel_dealz_business",
            title="MSC Preziosa: 2-Night Mini Cruise from Hamburg to Southampton in October 2027",
            url="https://example.com/cruise",
            summary="You can book this cruise from €99",
        )
        is None
    )
    assert (
        classify_external_item(
            source="travel_dealz_business",
            title="Review: Starlux Business Class Across Asia (A350)",
            url="https://example.com/review",
            summary="Full trip review from Taipei to Tokyo",
        )
        is None
    )
    assert (
        classify_external_item(
            source="fly4free",
            title="Cathay Pacific Cuts Fuel Surcharges Again From January 1",
            url="https://example.com/surcharge",
            summary="Passengers in Hong Kong can enjoy lower fees",
        )
        is None
    )

    # Lowercase prose words ("mad", "sin", "dad", "can") must NOT pollute matched_airports
    alert = classify_external_item(
        source="travel_dealz_business",
        title="Business Class Error Fare: Taipei to Rome €1,150 RT",
        url="https://example.com/deal",
        summary="You would be mad to miss this deal; dad can book it without a sin.",
        default_cabin="business",
    )
    assert alert is not None
    assert not (set(alert.matched_airports) & {"MAD", "SIN", "DAD", "CAN"})
    assert alert.is_chinese_carrier is False

    # JPY & KRW price parsing
    hint_jpy, twd_jpy = extract_price_hint("Tokyo roundtrip ¥48,000!")
    assert "48,000" in hint_jpy and twd_jpy == int(round(48000 * 0.22))
    hint_krw, twd_krw = extract_price_hint("Seoul to Europe KRW 650,000")
    assert "650,000" in hint_krw and twd_krw == int(round(650000 * 0.024))


def test_bug_radar_secretflying_html_and_ptt_prev_page():
    sf_html = """<html><body>
      <article><h2><a href="https://www.secretflying.com/posts/error-tpe-fco/">
        ⚠️ ERROR FARE ⚠️ Taipei to Rome Business Class on Air China for only $1,120 roundtrip
      </a></h2></article>
      <article><h2><a href="https://www.secretflying.com/posts/domestic/">
        Dallas to Denver for $88 roundtrip
      </a></h2></article>
    </body></html>"""
    sf_alerts = parse_secretflying_html(sf_html, source_name="secretflying_error_fares")
    assert len(sf_alerts) == 1
    assert sf_alerts[0].is_bug is True
    assert sf_alerts[0].cabin == "business"
    assert sf_alerts[0].is_chinese_carrier is True

    # PTT pagination follows 上頁 when index.html has only a pinned notice
    ptt_index = """<html><body>
      <div class="btn-group-paging"><a href="/bbs/Aviation/index4000.html">‹ 上頁</a></div>
      <div class="r-ent"><div class="title"><a href="/bbs/Aviation/M.1.html">[公告] 板規</a></div></div>
    </body></html>"""
    ptt_prev = """<html><body>
      <div class="r-ent">
        <div class="title"><a href="/bbs/Aviation/M.2.html">[情報] 華航台北飛維也納豪經艙特價 NT$26,000</a></div>
        <div class="meta"><div class="date">12/27</div></div>
      </div>
    </body></html>"""
    sess = MagicMock()
    r1 = MagicMock(status_code=200, content=ptt_index.encode("utf-8"))
    r2 = MagicMock(status_code=200, content=ptt_prev.encode("utf-8"))
    sess.get.side_effect = [r1, r2]

    alerts = run_external_bug_radar(
        sources=[{"name": "ptt_aviation", "kind": "ptt_html", "url": "https://www.ptt.cc/bbs/Aviation/index.html"}],
        session=sess,
    )
    assert len(alerts) == 1
    assert alerts[0].cabin == "premium_economy"
    assert alerts[0].is_chinese_carrier is False
    assert sess.get.call_count == 2


def test_planner_exhub_4leg_and_feeder_never_violate_min_depart_or_horizon():
    min_dep = date(2027, 3, 1)
    for offset in range(120):
        today = date(2026, 12, 27) + timedelta(days=offset)
        horizon_end = today + timedelta(days=330)
        tasks = build_daily_search_plan(today=today, min_depart_date=min_dep, max_horizon_days=330, max_tasks=8)
        for t in tasks:
            if t.depart_date:
                assert date.fromisoformat(t.depart_date) >= min_dep
            if t.strategy == "ex_hub_4leg_stopover":
                import json

                legs = json.loads(t.params["multi_city_json"])
                leg_dates = [date.fromisoformat(leg["date"]) for leg in legs]
                assert leg_dates[0] < leg_dates[1] < leg_dates[2] < leg_dates[3]
                assert leg_dates[0] >= min_dep
                assert leg_dates[3] <= horizon_end
            # Check all feeder URLs embedded in extra_urls also respect min_depart_date
            for u in t.extra_urls:
                if "tfs=" in u:
                    tfs = u.split("tfs=", 1)[1].split("&", 1)[0]
                    raw = base64.urlsafe_b64decode(tfs + "=" * ((4 - len(tfs) % 4) % 4))
                    assert b"2027-02-" not in raw, f"Feeder date violated 2027-03-01 floor on {today}: {raw!r}"


def test_airtrfx_preserves_premium_and_business_per_cabin():
    html = """<table>
      <tr><td>經濟艙 來回 2027/05/01 2027/05/12 TWD 31,000</td></tr>
      <tr><td>經濟艙 來回 2027/05/03 2027/05/14 TWD 32,000</td></tr>
      <tr><td>經濟艙 來回 2027/05/05 2027/05/16 TWD 33,000</td></tr>
      <tr><td>豪華經濟艙 來回 2027/05/02 2027/05/13 TWD 52,000</td></tr>
      <tr><td>商務艙 來回 2027/05/04 2027/05/15 TWD 95,000</td></tr>
    </table>"""
    sess = MagicMock()
    sess.get.return_value = MagicMock(status_code=200, content=html.encode("utf-8"))
    offers = scrape_airtrfx_targets(
        targets=[{
            "airline": "China Airlines (中華航空)",
            "airline_code": "CI",
            "origin": "TPE",
            "destination": "FCO",
            "url": "https://example.com/ci",
        }],
        min_depart_date=date(2027, 3, 1),
        session=sess,
        max_per_target=2,
    )
    cabins = [o.cabin for o in offers]
    assert cabins.count("economy") == 2
    assert cabins.count("premium_economy") == 1
    assert cabins.count("business") == 1


def test_db_romewatch_sgn_origin_and_recent_history_ordering(tmp_path):
    csv_file = tmp_path / "history.csv"
    csv_file.write_text(
        "checked,depart,return,days,outbound,inbound,extra,TWD,type,url\n"
        "2026-12-17,2027-06-06,2027-06-21,16,SGN-FCO,FCO-TPE,TPE-SGN,34849,open,https://example.com\n"
        "2026-12-19,2027-08-23,2027-09-02,11,TPE-MXP,FCO-TPE,,31085,open,https://example.com\n",
        encoding="utf-8",
    )
    db = FlightDatabase(tmp_path / "test.db")
    assert db.import_romewatch_history(csv_file) == 2
    offers = db.get_latest_offers(min_depart_date="2027-03-01")
    sgn = next(o for o in offers if o.outbound_route == "SGN-FCO")
    assert sgn.origin == "SGN"
    assert sgn.destination == "FCO"
    assert sgn.strategy == "ex_hub_open_jaw"

    # Insert 5 days of history and verify limit=3 returns the MOST RECENT 3 days in ASC order
    for day_idx in range(1, 6):
        db.insert_offers([
            FareOffer(
                checked_at=f"2027-01-0{day_idx}T00:00:00+00:00",
                source="serpapi_flights",
                strategy="tpe_europe_rt",
                region="europe",
                origin="TPE",
                destination="CDG",
                depart_date="2027-07-01",
                return_date="2027-07-14",
                cabin="economy",
                price_twd=30000 - day_idx * 500,
                effective_price_twd=30000 - day_idx * 500,
            )
        ])
    series = db.get_price_history_series(limit=3)
    days = [p["checked_day"] for p in series]
    assert days == ["2027-01-03", "2027-01-04", "2027-01-05"]


def test_ex_hub_enrichment_uses_db_tpe_benchmarks():
    ex_offer = FareOffer(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="ex_hub_open_jaw",
        region="europe",
        origin="HKG",
        destination="CDG",
        depart_date="2027-07-10",
        return_date="2027-07-24",
        cabin="business",
        price_twd=65000,
        effective_price_twd=65000,
    )
    enrich_ex_hub_offers([ex_offer], db_tpe_benchmarks={("CDG", "business"): 95000})
    # 65,000 + 2,200 HKG OW = 67,200 -> saves 27,800 vs 95,000 TPE benchmark
    assert ex_offer.effective_price_twd == 67200
    assert ex_offer.vs_baseline_savings_twd == 27800
    assert "比台北出發省 NT$27,800" in ex_offer.notes


def test_serpapi_payload_error_and_oneway_explore():
    sess = MagicMock()
    err_resp = MagicMock(status_code=200)
    err_resp.json.return_value = {"error": "Your account has run out of searches."}
    sess.get.return_value = err_resp

    client = SerpApiClient("fake_key", session=sess)
    task = SearchTask(
        task_id="e1",
        engine="google_flights",
        strategy="tpe_europe_rt",
        region="europe",
        cabin="economy",
        horizon_window="window_b_6_11m",
        origin="TPE",
        destination="FCO",
        params={"engine": "google_flights", "type": 1},
    )
    with pytest.raises(SerpApiQuotaError):
        client.execute_task(task)

    exp_task = SearchTask(
        task_id="ow_exp",
        engine="google_travel_explore",
        strategy="tpe_asia_cheap",
        region="asia",
        cabin="economy",
        horizon_window="window_a_0_6m",
        origin="TPE",
        destination="ASIA",
        params={"engine": "google_travel_explore"},
        metadata={"min_depart_date": "2027-03-01"},
    )
    offers = parse_explore_response(
        {
            "destinations": [{
                "name": "Tokyo",
                "destination_airport": {"code": "NRT"},
                "start_date": "2027-04-05",
                "end_date": "",
                "flight_price": 4500,
                "number_of_stops": 0,
                "airline": "EVA Air",
                "airline_code": "BR",
            }]
        },
        exp_task,
    )
    assert len(offers) == 1
    assert "google.com/travel/flights/search?" in offers[0].booking_url


def test_email_zero_price_guard_and_discord_partial_batch_tracking():
    zero_offer = FareOffer(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="tpe_europe_rt",
        region="europe",
        origin="TPE",
        destination="FCO",
        depart_date="2027-05-01",
        price_twd=0,
        effective_price_twd=0,
    )
    msg = build_digest_email(
        sender="bot@example.com",
        recipients=["u@example.com"],
        offers=[zero_offer],
    )
    assert "機票管家日報" in msg["Subject"]

    # Discord partial failure: 12 alerts -> batch 1 (10 alerts) succeeds, batch 2 (2 alerts) fails HTTP 500
    alerts = [
        BugAlert(
            alert_id=f"a_{i}",
            discovered_at="2026-12-27T00:00:00+00:00",
            source="flyertalk_740",
            title=f"Deal #{i}",
            url=f"https://example.com/{i}",
            cabin="business",
            is_bug=True,
            is_premium=True,
        )
        for i in range(12)
    ]
    sess = MagicMock()
    sess.post.side_effect = [
        MagicMock(status_code=204, headers={}),
        MagicMock(status_code=500, text="server error", headers={}),
    ]
    notifier = DiscordNotifier("https://discord.com/api/webhooks/1/x", session=sess, sleep_fn=lambda _: None)
    sent_ids = []
    sent_count = notifier.send_bug_alerts(alerts, sent_alert_ids_out=sent_ids)
    assert sent_count == 10
    assert sent_ids == [f"a_{i}" for i in range(10)]
