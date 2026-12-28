"""End-to-end offline tests for pipeline orchestration, static dashboard export, and CLI."""

import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

from flight_concierge.cli import main as cli_main
from flight_concierge.config import PROJECT_ROOT, Settings, load_settings
from flight_concierge.models import BugAlert, FareOffer
from flight_concierge.pipeline import run_bug_radar_cycle, run_daily_fare_scan


def test_end_to_end_daily_and_radar_pipeline_and_static_dashboard(tmp_path):
    settings = Settings(
        serpapi_key="fake_key",
        serpapi_monthly_limit=250,
        serpapi_daily_limit=8,
        discord_webhook_url="",
        smtp_user="",
        smtp_password="",
        email_to=[],
        min_depart_date=date(2027, 3, 1),
        db_path=tmp_path / "flights.db",
        dashboard_out_dir=tmp_path / "docs",
        romewatch_history_path=tmp_path / "nonexistent.csv",
    )

    # 1. Mock 24/7 BUG radar cycle
    fake_alert = BugAlert(
        alert_id="bug_abc123",
        discovered_at="2026-12-27T12:00:00+00:00",
        source="flyertalk_740",
        title="HKG-FCO Business Error Fare <script>alert(1)</script> $1,100",
        url="https://example.com/bug",
        cabin="business",
        is_bug=True,
        is_premium=True,
        is_chinese_carrier=True,
        cn_badge="🇨🇳 陸籍 (Air China)",
        matched_airports=["HKG", "FCO"],
        price_hint="$1,100",
        price_twd_estimate=35750,
        relevance_score=96,
    )
    r_res = run_bug_radar_cycle(
        settings,
        notify=False,
        export_dashboard=True,
        radar_fn=lambda: [fake_alert],
    )
    assert r_res["new_alerts"] == 1

    # 2. Mock daily fare scan with SerpAPI + airTRFX
    mock_serp = MagicMock()
    mock_serp.execute_task.side_effect = [
        [
            FareOffer(
                checked_at="2026-12-27T12:05:00+00:00",
                source="serpapi_flights",
                strategy="tpe_europe_rt",
                region="europe",
                origin="TPE",
                destination="FCO",
                depart_date="2027-05-10",
                return_date="2027-05-22",
                trip_days=13,
                outbound_route="TPE-FCO",
                inbound_route="FCO-TPE",
                cabin="economy",
                price_twd=11500,
                effective_price_twd=11500,
                airlines=["China Eastern"],
                airline_codes=["MU"],
                layover_airports=["PVG"],
                stops=1,
                track="cn_carrier",
                is_chinese_carrier=True,
                transits_mainland_china=True,
                cn_badge="🇨🇳 陸籍航空・中國轉機 (PVG)",
                booking_url="https://www.google.com/travel/flights/search?tfs=xyz",
                horizon_window="window_a_0_6m",
            )
        ]
    ] + [[] for _ in range(10)]

    d_res = run_daily_fare_scan(
        settings,
        today=date(2026, 12, 27),
        use_serpapi=True,
        use_airtrfx=True,
        notify_discord=False,
        notify_email=False,
        export_dashboard=True,
        serpapi_client=mock_serp,
        airtrfx_fn=lambda min_depart_date: [],
    )
    assert d_res["offers_collected"] == 1
    assert d_res["internal_bug_alerts"] == 1  # 11,500 <= 12,000 absolute EU economy BUG threshold!

    # 3. Verify static Web Dashboard output & XSS safety
    index_html = (tmp_path / "docs" / "index.html").read_text(encoding="utf-8")
    data_json = json.loads((tmp_path / "docs" / "data.json").read_text(encoding="utf-8"))

    assert data_json["summary"]["total_offers"] == 1
    assert data_json["summary"]["total_cn_tagged"] == 1
    assert data_json["summary"]["total_external_alerts"] == 2  # 1 external + 1 internal anomaly
    assert "</script>alert(1)" not in index_html  # Properly escaped `</` as `<\/`
    assert "陸籍航空" in index_html
    assert "相反機票雙趟計算機" in index_html


def test_cli_plan_and_status(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FLIGHT_DB_PATH", str(tmp_path / "cli.db"))
    monkeypatch.setenv("DASHBOARD_OUT_DIR", str(tmp_path / "docs"))

    assert cli_main(["plan"]) == 0
    plan_out = json.loads(capsys.readouterr().out)
    assert len(plan_out) == 8

    assert cli_main(["status"]) == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["min_depart_date"] == "2027-03-01"


def test_load_settings_handles_blank_env_vars(monkeypatch, tmp_path):
    monkeypatch.setenv("SMTP_HOST", "")
    monkeypatch.setenv("SMTP_PORT", "  ")
    monkeypatch.setenv("SERPAPI_MONTHLY_LIMIT", "")
    monkeypatch.setenv("SERPAPI_DAILY_LIMIT", "")
    monkeypatch.setenv("MAX_HORIZON_DAYS", "")
    monkeypatch.setenv("FLIGHT_DB_PATH", "")
    monkeypatch.setenv("DASHBOARD_OUT_DIR", "")
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("EMAIL_TO", "")

    settings = load_settings(env_file=tmp_path / "missing.env")
    assert settings.smtp_host == "smtp.gmail.com"
    assert settings.smtp_port == 465
    assert settings.serpapi_monthly_limit == 250
    assert settings.serpapi_daily_limit == 8
    assert settings.max_horizon_days == 330
    assert settings.email_to == ["user@example.com"]
    assert settings.db_path == PROJECT_ROOT / "data" / "flights.db"
    assert settings.dashboard_out_dir == PROJECT_ROOT / "docs"


def test_streamlit_dashboard_app_imports_without_repo_root_on_sys_path(tmp_path):
    """Simulate `streamlit run flight_concierge/dashboard_app.py` where only script dir is on sys.path."""
    dashboard_script = PROJECT_ROOT / "flight_concierge" / "dashboard_app.py"
    code = (
        "import sys; "
        f"sys.path = [p for p in sys.path if p not in ('', {str(PROJECT_ROOT)!r})]; "
        f"sys.path.insert(0, {str(dashboard_script.parent)!r}); "
        "from streamlit.testing.v1 import AppTest; "
        f"at = AppTest.from_file({str(dashboard_script)!r}); "
        "at.run(); "
        "assert not at.exception, list(at.exception)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Streamlit AppTest failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_github_workflows_pages_deploy_and_ci_paths_ignore():
    try:
        import yaml
    except ImportError:  # pragma: no cover
        yaml = None

    wf_dir = Path(PROJECT_ROOT) / ".github" / "workflows"
    workflows = {p.name: p.read_text(encoding="utf-8") for p in sorted(wf_dir.glob("*.yml"))}
    assert {"bug-radar.yml", "daily-fare-scan.yml", "ci-tests.yml", "deploy-pages.yml"} <= set(workflows)

    for name, raw in workflows.items():
        assert "[skip ci]" not in raw, f"{name} must not contain [skip ci]"
        if yaml is not None:
            parsed = yaml.safe_load(raw)
            assert isinstance(parsed, dict) and "jobs" in parsed

    ci_raw = workflows["ci-tests.yml"]
    assert "paths-ignore:" in ci_raw and '"data/**"' in ci_raw and '"docs/**"' in ci_raw
    if yaml is not None:
        ci = yaml.safe_load(ci_raw)
        on_cfg = ci.get("on") or ci.get(True)
        assert "data/**" in on_cfg["push"]["paths-ignore"]
        assert "docs/**" in on_cfg["push"]["paths-ignore"]
        assert "data/**" in on_cfg["pull_request"]["paths-ignore"]
        assert "docs/**" in on_cfg["pull_request"]["paths-ignore"]

    for wf_name in ("bug-radar.yml", "daily-fare-scan.yml"):
        raw = workflows[wf_name]
        assert "actions/upload-pages-artifact@v3" in raw
        assert "actions/deploy-pages@v4" in raw
        assert "secrets.GH_PAT" not in raw
        if yaml is not None:
            parsed = yaml.safe_load(raw)
            assert parsed["permissions"]["contents"] == "read"
            assert parsed["jobs"]["deploy-pages"]["permissions"]["pages"] == "write"
            assert parsed["jobs"]["deploy-pages"]["permissions"]["id-token"] == "write"
            assert "deploy-pages" in parsed["jobs"]
