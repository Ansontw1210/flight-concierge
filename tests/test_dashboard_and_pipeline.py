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


def test_static_dashboard_empty_db_and_unicode_xss_escaping(tmp_path):
    from flight_concierge.dashboard_export import export_static_dashboard, render_dashboard_html
    from flight_concierge.db import FlightDatabase

    db = FlightDatabase(tmp_path / "empty.db")
    index_path = export_static_dashboard(db=db, out_dir=tmp_path / "docs_empty")
    html_text = index_path.read_text(encoding="utf-8")
    data_json = json.loads((tmp_path / "docs_empty" / "data.json").read_text(encoding="utf-8"))

    assert data_json["summary"]["total_offers"] == 0
    assert "__EMBEDDED_JSON__" not in html_text
    assert 'id="embedded-data"' in html_text
    assert "theme-toggle" in html_text

    # Verify Unicode line separators and closing script tags are safely escaped
    tricky = {
        "summary": {"generated_at": "2027-01-01T00:00:00+00:00", "note": "a\u2028b\u2029</script>"},
        "quota": {},
        "labels": {"cabin": {}, "strategy": {}, "track": {}},
        "reference": {},
        "offers": [],
        "bug_alerts": [],
        "history": [],
    }
    rendered = render_dashboard_html(tricky)
    assert "</script>\"}" not in rendered
    assert "\u2028" not in rendered
    assert "\u2029" not in rendered


def test_streamlit_dashboard_renders_empty_and_populated_db(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    from flight_concierge.db import FlightDatabase

    dashboard_script = PROJECT_ROOT / "flight_concierge" / "dashboard_app.py"

    # 1. Empty DB
    empty_db_path = tmp_path / "empty_st.db"
    FlightDatabase(empty_db_path)
    monkeypatch.setenv("FLIGHT_DB_PATH", str(empty_db_path))
    at_empty = AppTest.from_file(str(dashboard_script))
    at_empty.run()
    assert not at_empty.exception, list(at_empty.exception)

    # 2. Populated DB with CN-tagged deal, BUG alert, and price history
    pop_db_path = tmp_path / "pop_st.db"
    db = FlightDatabase(pop_db_path)
    db.insert_offers([
        FareOffer(
            checked_at="2026-12-27T10:00:00+00:00",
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
            airlines=["Air China"],
            airline_codes=["CA"],
            layover_airports=["PEK"],
            stops=1,
            track="cn_carrier",
            is_chinese_carrier=True,
            transits_mainland_china=True,
            cn_badge="🇨🇳 陸籍航空・中國轉機 (PEK)",
            booking_url="https://www.google.com/travel/flights/search?tfs=abc",
            is_deal=True,
            is_bug_candidate=True,
        )
    ])
    db.upsert_bug_alerts([
        BugAlert(
            alert_id="st_bug_1",
            discovered_at="2026-12-27T11:00:00+00:00",
            source="flyertalk_740",
            title="TPE-CDG Business Error Fare $1,200",
            url="https://example.com/biz-bug",
            cabin="business",
            is_bug=True,
            is_premium=True,
            price_hint="$1,200",
            price_twd_estimate=39000,
            relevance_score=95,
        )
    ])
    monkeypatch.setenv("FLIGHT_DB_PATH", str(pop_db_path))
    at_pop = AppTest.from_file(str(dashboard_script))
    at_pop.run()
    assert not at_pop.exception, list(at_pop.exception)


def test_static_dashboard_js_syntax_and_spotlight_edge_cases(tmp_path):
    import re
    import shutil
    from flight_concierge.dashboard_app import _safe_http_url, _select_spotlight_offers
    from flight_concierge.dashboard_export import export_static_dashboard
    from flight_concierge.db import FlightDatabase

    # 1. URL sanitizer rejects javascript:/data: protocols
    assert _safe_http_url("https://www.google.com/travel/flights") == "https://www.google.com/travel/flights"
    assert _safe_http_url("javascript:alert(1)") == ""
    assert _safe_http_url("data:text/html,<h1>x</h1>") == ""

    # 2. Spotlight selector handles empty, zero-price, single offer, and duplicate routes
    assert _select_spotlight_offers([]) == []
    zero_only = FareOffer(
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
    assert _select_spotlight_offers([zero_only]) == []

    single = FareOffer(
        checked_at="2026-12-27T00:00:00+00:00",
        source="serpapi_flights",
        strategy="tpe_europe_rt",
        region="europe",
        origin="TPE",
        destination="FCO",
        depart_date="2027-05-01",
        price_twd=25000,
        effective_price_twd=25000,
    )
    picks = _select_spotlight_offers([single, single])
    assert len(picks) == 1

    # 3. Exported HTML embedded script passes `node --check` when Node.js is installed
    db = FlightDatabase(tmp_path / "js_check.db")
    db.insert_offers([single])
    index_path = export_static_dashboard(db=db, out_dir=tmp_path / "docs_js")
    html_text = index_path.read_text(encoding="utf-8")
    scripts = re.findall(r"<script(?:\s+[^>]*)?>([\s\S]*?)</script>", html_text)
    assert len(scripts) == 2
    assert json.loads(scripts[0])["summary"]["total_offers"] == 1

    node_bin = shutil.which("node")
    if node_bin:
        js_file = tmp_path / "dashboard_inline.js"
        js_file.write_text(scripts[1], encoding="utf-8")
        proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, f"JS syntax error:\n{proc.stderr}"

        # 4. Behavioral checks on exported JS helpers (4-leg parseLeg, NaN guard, CN fallback, z-index)
        parse_leg_match = re.search(r"function parseLeg\(routeStr, fallbackOrigin, fallbackDest\)\s*\{[\s\S]*?\n    \}", scripts[1])
        assert parse_leg_match is not None
        check_js = (
            parse_leg_match.group(0)
            + "\n"
            + "const assert = require('assert');\n"
            + "assert.deepStrictEqual(parseLeg('HKG-TPE / TPE-MXP', 'HKG', 'MXP'), ['HKG', 'MXP']);\n"
            + "assert.deepStrictEqual(parseLeg('TPE-FCO', 'TPE', 'FCO'), ['TPE', 'FCO']);\n"
            + "assert.deepStrictEqual(parseLeg('', 'TPE', 'NRT'), ['TPE', 'NRT']);\n"
        )
        proc2 = subprocess.run([node_bin, "-e", check_js], capture_output=True, text=True, timeout=15)
        assert proc2.returncode == 0, f"JS parseLeg behavior error:\n{proc2.stderr}"

    # 5. Structural assertions: modal overlays drawer, CN fallbacks exist in radar & reverse
    modal_z = re.search(r"\.backdrop\s*\{[^}]*z-index:\s*(\d+);", html_text)
    drawer_z = re.search(r"\.drawer-backdrop\s*\{[^}]*z-index:\s*(\d+);", html_text)
    assert modal_z and drawer_z and int(modal_z.group(1)) > int(drawer_z.group(1))
    assert "a.is_chinese_carrier || a.cn_badge" in html_text
    assert "o.is_chinese_carrier || o.transits_mainland_china || o.cn_badge" in html_text
    assert "Number.isFinite(n)" in html_text
