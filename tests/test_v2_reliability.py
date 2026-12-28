from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import requests

from flight_concierge.config import Settings, bug_threshold
from flight_concierge.db import FlightDatabase
from flight_concierge.models import BugAlert, SearchTask
from flight_concierge.pipeline import run_bug_radar_cycle
from flight_concierge.serpapi_client import SerpApiClient, SerpApiQuotaError
from flight_concierge.quota import QuotaManager
from flight_concierge.bug_radar import run_external_bug_radar, classify_external_item


def task():
    return SearchTask(task_id="test", engine="google_flights", strategy="tpe_asia_cheap",
                      region="asia", cabin="economy", horizon_window="window_a_0_6m",
                      origin="TPE", destination="OKA", depart_date="2027-06-01",
                      return_date="2027-06-05", params={"engine":"google_flights", "type":1})


@pytest.mark.parametrize("account", [
    {"plan_searches_left": 5, "searches_per_month": 250, "plan_monthly_price": 0},
    {"plan_searches_left": 200, "searches_per_month": 250, "plan_monthly_price": 5},
    {},
])
def test_free_quota_guard_blocks_search(tmp_path, account):
    session = MagicMock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.return_value = account
    client = SerpApiClient("fake", session=session, quota=QuotaManager(FlightDatabase(tmp_path/"db")),
                           enforce_account_budget=True)
    with pytest.raises(SerpApiQuotaError):
        client.execute_task(task())
    assert session.get.call_count == 1
    assert "account.json" in session.get.call_args.args[0]


def test_timeout_conservatively_counts_attempt(tmp_path):
    session = MagicMock()
    session.get.side_effect = requests.Timeout("sensitive request URL")
    quota = QuotaManager(FlightDatabase(tmp_path/"db"))
    client = SerpApiClient("fake", session=session, quota=quota)
    with pytest.raises(RuntimeError, match="transport failure"):
        client.execute_task(task())
    assert quota.status().daily_used == 1


def test_pending_notifications_retry_and_no_dashboard_churn(tmp_path, monkeypatch):
    import flight_concierge.pipeline as pipe
    alert = BugAlert("new", datetime.now(timezone.utc).isoformat(), "test", "TPE OKA error fare", "https://example.org")
    settings = Settings(db_path=tmp_path/"db", dashboard_out_dir=tmp_path/"docs",
                        romewatch_history_path=tmp_path/"missing", discord_webhook_url="fake")
    notifier = MagicMock()
    notifier.enabled = True
    notifier.send_bug_alerts.return_value = 0
    monkeypatch.setattr(pipe, "DiscordNotifier", lambda _: notifier)
    first = run_bug_radar_cycle(settings, radar_fn=lambda:[alert])
    assert first["pending_discord"] == 1
    original = (tmp_path/"docs/index.html").read_bytes()
    def deliver(alerts, **kw):
        kw["sent_alert_ids_out"].extend(a.alert_id for a in alerts)
        return len(alerts)
    notifier.send_bug_alerts.side_effect = deliver
    second = run_bug_radar_cycle(settings, radar_fn=lambda:[alert])
    assert second["new_alerts"] == 0 and second["discord_sent"] == 1
    assert second["pending_discord"] == 0
    assert (tmp_path/"docs/index.html").read_bytes() == original


def test_source_failure_is_visible_and_unsafe_url_is_rejected():
    session = MagicMock()
    session.get.side_effect = requests.ConnectionError("blocked")
    health = []
    assert run_external_bug_radar([{"name":"test","kind":"rss","url":"https://example.org"}],
                                  session=session, health=health) == []
    assert health[0]["status"] == "failed"
    assert classify_external_item(source="test", title="Taiwan error fare", url="javascript:alert(1)") is None


def test_route_thresholds_and_secret_template():
    assert bug_threshold("asia","economy","OKA",True) == 1500
    assert bug_threshold("europe","economy","FCO",True) == 12000
    assert bug_threshold("asia","economy","NRT",False) == 0
    template = (Path(__file__).resolve().parents[1]/".env.example").read_text()
    values = dict(line.split("=",1) for line in template.splitlines() if "=" in line and not line.startswith("#"))
    for key in ("SERPAPI_KEY","DISCORD_WEBHOOK_URL","DISCORD_BUG_WEBHOOK_URL","SMTP_PASSWORD","SMTP_USER","EMAIL_TO"):
        assert values[key] == ""


def test_candidate_verification_respects_two_extra_requests(tmp_path):
    session = MagicMock()
    first = MagicMock(status_code=200)
    first.json.return_value = {"best_flights":[{"price":1000,"flights":[{"airline":"EVA Air","flight_number":"BR 1"}],"departure_token":"out"}]}
    second = MagicMock(status_code=200)
    second.json.return_value = {"best_flights":[{"price":1900,"booking_token":"book"}]}
    third = MagicMock(status_code=200)
    third.json.return_value = {"booking_options":[{"price":1900}]}
    session.get.side_effect = [first, second, third]
    quota = QuotaManager(FlightDatabase(tmp_path/"db"))
    client = SerpApiClient("fake", session=session, quota=quota, verify_candidates=True)
    offers = client.execute_task(task())
    assert session.get.call_count == 3 and quota.status().daily_used == 3
    assert offers[0].price_twd == 1000
    assert any("尚未核對" in w for w in offers[0].warnings)
    assert any("未驗證實際結帳" in w for w in offers[0].warnings)
