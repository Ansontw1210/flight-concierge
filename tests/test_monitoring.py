from unittest.mock import MagicMock

import pytest
import requests

from flight_concierge.analytics import evaluate_offers_and_detect_anomalies
from flight_concierge.db import FlightDatabase
from flight_concierge.models import FareOffer
from flight_concierge.serpapi_client import SerpApiClient, SerpApiQuotaError


@pytest.mark.parametrize("status,body,code", [
    (401, {}, "AccountHTTP401"),
    (429, {}, "AccountHTTP429"),
    (200, {}, "InvalidAccountResponse"),
    (200, dict(plan_monthly_price=0, plan_searches_left=6, searches_per_month=250),
     "AccountReserveReached"),
    (200, dict(plan_monthly_price=5, plan_searches_left=50, searches_per_month=250),
     "OutsideFreePlan"),
])
def test_diagnostic_codes(status, body, code):
    session = MagicMock()
    session.get.return_value.status_code = status
    session.get.return_value.json.return_value = body
    client = SerpApiClient("private", session=session, enforce_account_budget=True)
    with pytest.raises(SerpApiQuotaError) as caught:
        client.check_account_budget()
    assert str(caught.value) == code


def test_account_connection_error_is_redacted():
    session = MagicMock()
    session.get.side_effect = requests.Timeout("secret-url")
    with pytest.raises(SerpApiQuotaError) as caught:
        SerpApiClient("private", session=session, enforce_account_budget=True).check_account_budget()
    assert str(caught.value) == "AccountConnectionFailed"


def test_health_keeps_last_success(tmp_path):
    db = FlightDatabase(tmp_path / "state.db")
    assert db.health_snapshot() == []
    db.update_health([dict(source="SerpAPI", status="ok")])
    stamp = db.health_snapshot()[0]["last_ok"]
    assert stamp
    db.update_health([dict(source="SerpAPI", status="failed", error="AccountHTTP403")])
    db.update_health([])
    current = db.health_snapshot()[0]
    assert current["error"] == "AccountHTTP403" and current["last_ok"] == stamp


def test_bug_evidence_requires_matching_fares():
    def offer(source, price):
        return FareOffer("2026-12-28", source, "standard", "asia", "TPE", "BKK",
                         "2027-03-01", "2027-03-04", price_twd=price,
                         effective_price_twd=price, airline_codes=["CI"])
    fares = [offer("airtrfx", 1000), offer("serpapi_flights", 1040)]
    alerts = evaluate_offers_and_detect_anomalies(fares)
    assert alerts and "5%" in alerts[0].summary
    fares = [offer("airtrfx", 1000), offer("serpapi_flights", 1500)]
    assert "尚無" in evaluate_offers_and_detect_anomalies(fares)[0].summary


def test_failed_api_status_survives_hourly_refresh(tmp_path):
    from datetime import date
    from flight_concierge.config import Settings
    from flight_concierge.pipeline import run_daily_fare_scan

    settings = Settings(serpapi_key="fake", db_path=tmp_path / "state",
                        dashboard_out_dir=tmp_path / "docs", romewatch_history_path=tmp_path / "missing")
    client = MagicMock()
    client.execute_task.side_effect = SerpApiQuotaError("AccountHTTP401")
    options = dict(today=date(2026, 12, 28), use_airtrfx=False, notify_discord=False,
                   notify_email=False, serpapi_client=client)
    result = run_daily_fare_scan(settings, **options)
    assert result["serpapi_failed"] and result["serpapi_tasks_executed"] == 0
    result = run_daily_fare_scan(settings, use_serpapi=False, **options)
    assert not result["serpapi_failed"]
    assert "AccountHTTP401" in (tmp_path / "docs/data.json").read_text(encoding="utf8")


def test_account_check_only_uses_account_endpoint():
    session = MagicMock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.return_value = dict(
        plan_monthly_price=0, plan_searches_left=100, searches_per_month=250)
    client = SerpApiClient("fake", session=session, enforce_account_budget=True)
    assert client.check_account_budget() == 100
    assert session.get.call_count == 1
    assert session.get.call_args.args[0].endswith("/account.json")
