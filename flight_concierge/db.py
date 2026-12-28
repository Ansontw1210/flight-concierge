"""SQLite storage layer for Flight Concierge.

Tables:
- fare_observations: normalized price history across all sources & strategies
- bug_alerts: deduplicated external & internal BUG / Business / PE alerts
- api_usage: SerpAPI call accounting for monthly/daily quota enforcement
- notification_log: tracks sent Discord/Email notifications to prevent spam
"""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .config import infer_region
from .models import BugAlert, FareOffer, utc_now_iso


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fare_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at TEXT NOT NULL,
    source TEXT NOT NULL,
    strategy TEXT NOT NULL,
    region TEXT NOT NULL,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    depart_date TEXT NOT NULL,
    return_date TEXT NOT NULL DEFAULT '',
    trip_days INTEGER NOT NULL DEFAULT 0,
    outbound_route TEXT NOT NULL DEFAULT '',
    inbound_route TEXT NOT NULL DEFAULT '',
    cabin TEXT NOT NULL DEFAULT 'economy',
    price_twd INTEGER NOT NULL,
    baggage_estimate_twd INTEGER NOT NULL DEFAULT 0,
    positioning_cost_twd INTEGER NOT NULL DEFAULT 0,
    effective_price_twd INTEGER NOT NULL,
    stops INTEGER,
    layover_airports_json TEXT NOT NULL DEFAULT '[]',
    max_layover_minutes INTEGER NOT NULL DEFAULT 0,
    total_duration_minutes INTEGER NOT NULL DEFAULT 0,
    airlines_json TEXT NOT NULL DEFAULT '[]',
    airline_codes_json TEXT NOT NULL DEFAULT '[]',
    track TEXT NOT NULL DEFAULT 'unknown',
    is_chinese_carrier INTEGER NOT NULL DEFAULT 0,
    transits_mainland_china INTEGER NOT NULL DEFAULT 0,
    is_lcc INTEGER NOT NULL DEFAULT 0,
    cn_badge TEXT NOT NULL DEFAULT '',
    booking_url TEXT NOT NULL DEFAULT '',
    extra_urls_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    is_deal INTEGER NOT NULL DEFAULT 0,
    is_bug_candidate INTEGER NOT NULL DEFAULT 0,
    anomaly_reason TEXT NOT NULL DEFAULT '',
    vs_baseline_savings_twd INTEGER,
    route_key TEXT NOT NULL DEFAULT '',
    horizon_window TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_fare_route_cabin ON fare_observations(origin, destination, cabin);
CREATE INDEX IF NOT EXISTS idx_fare_depart ON fare_observations(depart_date);
CREATE INDEX IF NOT EXISTS idx_fare_checked ON fare_observations(checked_at);
CREATE INDEX IF NOT EXISTS idx_fare_strategy ON fare_observations(strategy);

CREATE TABLE IF NOT EXISTS bug_alerts (
    alert_id TEXT PRIMARY KEY,
    discovered_at TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    cabin TEXT NOT NULL DEFAULT 'economy',
    is_bug INTEGER NOT NULL DEFAULT 0,
    is_premium INTEGER NOT NULL DEFAULT 0,
    is_chinese_carrier INTEGER NOT NULL DEFAULT 0,
    cn_badge TEXT NOT NULL DEFAULT '',
    matched_airports_json TEXT NOT NULL DEFAULT '[]',
    matched_regions_json TEXT NOT NULL DEFAULT '[]',
    price_hint TEXT NOT NULL DEFAULT '',
    price_twd_estimate INTEGER,
    relevance_score INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    notified_discord INTEGER NOT NULL DEFAULT 0,
    notified_email INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_bug_discovered ON bug_alerts(discovered_at);

CREATE TABLE IF NOT EXISTS api_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    called_at TEXT NOT NULL,
    month_key TEXT NOT NULL,
    day_key TEXT NOT NULL,
    engine TEXT NOT NULL,
    task_id TEXT NOT NULL DEFAULT '',
    status_code INTEGER NOT NULL DEFAULT 200,
    success INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_api_month ON api_usage(month_key);
CREATE INDEX IF NOT EXISTS idx_api_day ON api_usage(day_key);

CREATE TABLE IF NOT EXISTS notification_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at TEXT NOT NULL,
    channel TEXT NOT NULL,
    kind TEXT NOT NULL,
    item_count INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL DEFAULT 1,
    detail TEXT NOT NULL DEFAULT ''
);
"""


class FlightDatabase:
    """Thread-safe lightweight SQLite wrapper."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ---- Fare observations ----

    def insert_offers(self, offers: Sequence[FareOffer]) -> int:
        if not offers:
            return 0
        sql = """
        INSERT INTO fare_observations (
            checked_at, source, strategy, region, origin, destination,
            depart_date, return_date, trip_days, outbound_route, inbound_route,
            cabin, price_twd, baggage_estimate_twd, positioning_cost_twd, effective_price_twd,
            stops, layover_airports_json, max_layover_minutes, total_duration_minutes,
            airlines_json, airline_codes_json, track, is_chinese_carrier,
            transits_mainland_china, is_lcc, cn_badge, booking_url, extra_urls_json,
            notes, warnings_json, is_deal, is_bug_candidate, anomaly_reason,
            vs_baseline_savings_twd, route_key, horizon_window
        ) VALUES (
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?
        )
        """
        rows = [
            (
                o.checked_at, o.source, o.strategy, o.region, o.origin, o.destination,
                o.depart_date, o.return_date, o.trip_days, o.outbound_route, o.inbound_route,
                o.cabin, o.price_twd, o.baggage_estimate_twd, o.positioning_cost_twd, o.effective_price_twd,
                o.stops, json.dumps(o.layover_airports, ensure_ascii=False), o.max_layover_minutes,
                o.total_duration_minutes, json.dumps(o.airlines, ensure_ascii=False),
                json.dumps(o.airline_codes, ensure_ascii=False), o.track, int(o.is_chinese_carrier),
                int(o.transits_mainland_china), int(o.is_lcc), o.cn_badge, o.booking_url,
                json.dumps(o.extra_urls, ensure_ascii=False), o.notes,
                json.dumps(o.warnings, ensure_ascii=False), int(o.is_deal), int(o.is_bug_candidate),
                o.anomaly_reason, o.vs_baseline_savings_twd, o.route_key, o.horizon_window,
            )
            for o in offers
        ]
        with self._connect() as conn:
            conn.executemany(sql, rows)
        return len(rows)

    def _row_to_offer(self, row: sqlite3.Row) -> FareOffer:
        return FareOffer(
            checked_at=row["checked_at"],
            source=row["source"],
            strategy=row["strategy"],
            region=row["region"],
            origin=row["origin"],
            destination=row["destination"],
            depart_date=row["depart_date"],
            return_date=row["return_date"],
            trip_days=row["trip_days"],
            outbound_route=row["outbound_route"],
            inbound_route=row["inbound_route"],
            cabin=row["cabin"],
            price_twd=row["price_twd"],
            baggage_estimate_twd=row["baggage_estimate_twd"],
            positioning_cost_twd=row["positioning_cost_twd"],
            effective_price_twd=row["effective_price_twd"],
            stops=row["stops"],
            layover_airports=json.loads(row["layover_airports_json"] or "[]"),
            max_layover_minutes=row["max_layover_minutes"],
            total_duration_minutes=row["total_duration_minutes"],
            airlines=json.loads(row["airlines_json"] or "[]"),
            airline_codes=json.loads(row["airline_codes_json"] or "[]"),
            track=row["track"],
            is_chinese_carrier=bool(row["is_chinese_carrier"]),
            transits_mainland_china=bool(row["transits_mainland_china"]),
            is_lcc=bool(row["is_lcc"]),
            cn_badge=row["cn_badge"],
            booking_url=row["booking_url"],
            extra_urls=json.loads(row["extra_urls_json"] or "[]"),
            notes=row["notes"],
            warnings=json.loads(row["warnings_json"] or "[]"),
            is_deal=bool(row["is_deal"]),
            is_bug_candidate=bool(row["is_bug_candidate"]),
            anomaly_reason=row["anomaly_reason"],
            vs_baseline_savings_twd=row["vs_baseline_savings_twd"],
            route_key=row["route_key"],
            horizon_window=row["horizon_window"],
        )

    def get_comparable_prices(self, offer: FareOffer) -> List[int]:
        """One minimum per observation day, same route, cabin, strategy, source and trip type."""
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT MIN(effective_price_twd) FROM fare_observations
                WHERE origin=? AND destination=? AND cabin=? AND strategy=? AND source=?
                AND (return_date != '') = ? AND effective_price_twd > 0
                AND substr(checked_at,1,10) < substr(?,1,10) AND julianday(checked_at) >= julianday(?) - 90
                GROUP BY substr(checked_at,1,10) ORDER BY substr(checked_at,1,10) DESC LIMIT 90""",
                (offer.origin, offer.destination, offer.cabin, offer.strategy, offer.source, int(bool(offer.return_date)), offer.checked_at, offer.checked_at),
            ).fetchall()
        return [int(row[0]) for row in rows]

    def get_historical_prices(
        self,
        *,
        origin: str,
        destination: str,
        cabin: str,
        region: Optional[str] = None,
        limit: int = 500,
    ) -> List[int]:
        """Return historical effective prices for route+cabin (falls back to region+cabin)."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                SELECT effective_price_twd FROM fare_observations
                WHERE origin = ? AND destination = ? AND cabin = ? AND effective_price_twd > 0
                ORDER BY id DESC LIMIT ?
                """,
                (origin.upper(), destination.upper(), cabin, limit),
            )
            prices = [int(r[0]) for r in cur.fetchall()]
            if len(prices) >= 5 or not region:
                return prices
            cur = conn.execute(
                """
                SELECT effective_price_twd FROM fare_observations
                WHERE region = ? AND cabin = ? AND effective_price_twd > 0
                ORDER BY id DESC LIMIT ?
                """,
                (region, cabin, limit),
            )
            return [int(r[0]) for r in cur.fetchall()]

    def get_latest_offers(
        self,
        *,
        min_depart_date: str = "2027-03-01",
        limit: int = 400,
    ) -> List[FareOffer]:
        """Return deduplicated latest offers ordered by effective price."""
        sql = """
        SELECT f.* FROM fare_observations f
        INNER JOIN (
            SELECT MAX(id) AS max_id
            FROM fare_observations
            WHERE depart_date >= ?
            GROUP BY strategy, origin, destination, depart_date, return_date, cabin, track, airlines_json
        ) latest ON f.id = latest.max_id
        ORDER BY f.effective_price_twd ASC, f.checked_at DESC
        LIMIT ?
        """
        with self._connect() as conn:
            rows = conn.execute(sql, (min_depart_date, limit)).fetchall()
        return [self._row_to_offer(r) for r in rows]

    def update_health(self, rows):
        """Keep the last successful fetch through failures and skipped scans."""
        if not rows:
            return False
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS source_health(
                source TEXT PRIMARY KEY, status TEXT, error TEXT, checked TEXT, last_ok TEXT)""")
            changed = False
            for row in rows:
                name, status, error = row["source"], row["status"], row.get("error", "")
                old = conn.execute("SELECT status,error FROM source_health WHERE source=?", (name,)).fetchone()
                if old is None or tuple(old) != (status,error):
                    changed = True
                conn.execute("""INSERT INTO source_health VALUES(?,?,?,datetime('now'),
                    CASE WHEN ? IN ('ok','empty') THEN datetime('now') END)
                    ON CONFLICT(source) DO UPDATE SET status=excluded.status,error=excluded.error,
                    checked=excluded.checked,last_ok=coalesce(excluded.last_ok,source_health.last_ok)
                    WHERE status!=excluded.status OR error!=excluded.error OR
                    checked<=datetime('now','-1 hour') OR source='SerpAPI'""", (name,status,error,status))
        return changed

    def health_snapshot(self):
        with self._connect() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='source_health'").fetchone():
                return []
            return [dict(r) for r in conn.execute("SELECT * FROM source_health ORDER BY status='failed' DESC,source")]

    def get_price_history_series(self, limit: int = 300) -> List[Dict[str, Any]]:
        """Return compact time-series points (most recent `limit`, ordered chronologically ASC)."""
        sql = """
        SELECT checked_day, route, region, cabin, strategy, min_price_twd, avg_price_twd, sample_count
        FROM (
            SELECT substr(checked_at, 1, 10) AS checked_day,
                   origin || '-' || destination AS route,
                   region,
                   cabin,
                   strategy,
                   MIN(effective_price_twd) AS min_price_twd,
                   ROUND(AVG(effective_price_twd)) AS avg_price_twd,
                   COUNT(*) AS sample_count
            FROM fare_observations
            WHERE effective_price_twd > 0
            GROUP BY checked_day, route, region, cabin, strategy
            ORDER BY checked_day DESC
            LIMIT ?
        ) recent
        ORDER BY checked_day ASC
        """
        with self._connect() as conn:
            rows = conn.execute(sql, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_tpe_benchmarks(self, *, min_depart_date: str = "2027-03-01") -> Dict[tuple, int]:
        """Return cheapest recent TPE-origin effective price per (destination, cabin)."""
        sql = """
        SELECT destination, cabin, MIN(effective_price_twd) AS min_price
        FROM fare_observations
        WHERE origin = 'TPE'
          AND depart_date >= ?
          AND effective_price_twd > 0
          AND strategy IN ('tpe_europe_rt', 'tpe_europe_open_jaw', 'tpe_asia_cheap', 'airline_airtrfx')
        GROUP BY destination, cabin
        """
        with self._connect() as conn:
            rows = conn.execute(sql, (min_depart_date,)).fetchall()
        return {(str(r["destination"]).upper(), str(r["cabin"])): int(r["min_price"]) for r in rows}

    def count_offers(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM fare_observations").fetchone()[0])

    # ---- Bug alerts ----

    def upsert_bug_alerts(self, alerts: Sequence[BugAlert]) -> List[BugAlert]:
        """Insert new bug alerts and return ONLY the newly discovered ones."""
        new_alerts: List[BugAlert] = []
        if not alerts:
            return new_alerts
        with self._connect() as conn:
            for a in alerts:
                exists = conn.execute(
                    "SELECT 1 FROM bug_alerts WHERE alert_id = ?", (a.alert_id,)
                ).fetchone()
                if exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO bug_alerts (
                        alert_id, discovered_at, source, title, url, cabin,
                        is_bug, is_premium, is_chinese_carrier, cn_badge,
                        matched_airports_json, matched_regions_json, price_hint,
                        price_twd_estimate, relevance_score, summary, published_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        a.alert_id, a.discovered_at, a.source, a.title, a.url, a.cabin,
                        int(a.is_bug), int(a.is_premium), int(a.is_chinese_carrier), a.cn_badge,
                        json.dumps(a.matched_airports, ensure_ascii=False),
                        json.dumps(a.matched_regions, ensure_ascii=False),
                        a.price_hint, a.price_twd_estimate, a.relevance_score,
                        a.summary, a.published_at,
                    ),
                )
                new_alerts.append(a)
        return new_alerts

    def mark_bug_alerts_notified(self, alert_ids: Sequence[str], *, channel: str = "discord") -> None:
        if not alert_ids:
            return
        col = "notified_discord" if channel == "discord" else "notified_email"
        placeholders = ",".join("?" for _ in alert_ids)
        with self._connect() as conn:
            conn.execute(f"UPDATE bug_alerts SET {col} = 1 WHERE alert_id IN ({placeholders})", list(alert_ids))

    def get_recent_bug_alerts(self, limit: int = 100, *, pending_discord: bool = False) -> List[BugAlert]:
        with self._connect() as conn:
            where = "WHERE notified_discord = 0 AND julianday(discovered_at) >= julianday('now', '-2 days')" if pending_discord else ""
            rows = conn.execute(
                f"SELECT * FROM bug_alerts {where} ORDER BY discovered_at DESC, relevance_score DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            BugAlert(
                alert_id=r["alert_id"],
                discovered_at=r["discovered_at"],
                source=r["source"],
                title=r["title"],
                url=r["url"],
                cabin=r["cabin"],
                is_bug=bool(r["is_bug"]),
                is_premium=bool(r["is_premium"]),
                is_chinese_carrier=bool(r["is_chinese_carrier"]),
                cn_badge=r["cn_badge"],
                matched_airports=json.loads(r["matched_airports_json"] or "[]"),
                matched_regions=json.loads(r["matched_regions_json"] or "[]"),
                price_hint=r["price_hint"],
                price_twd_estimate=r["price_twd_estimate"],
                relevance_score=r["relevance_score"],
                summary=r["summary"],
                published_at=r["published_at"],
            )
            for r in rows
        ]

    # ---- API usage accounting ----

    def record_api_call(
        self,
        *,
        engine: str,
        task_id: str = "",
        status_code: int = 200,
        success: bool = True,
        notes: str = "",
        when: Optional[datetime] = None,
    ) -> None:
        ts = when or datetime.now(timezone.utc)
        called_at = ts.replace(microsecond=0).isoformat()
        month_key = ts.strftime("%Y-%m")
        day_key = ts.strftime("%Y-%m-%d")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_usage (called_at, month_key, day_key, engine, task_id, status_code, success, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (called_at, month_key, day_key, engine, task_id, status_code, int(success), notes),
            )

    def get_api_usage_counts(self, when: Optional[datetime] = None) -> Dict[str, int]:
        ts = when or datetime.now(timezone.utc)
        month_key = ts.strftime("%Y-%m")
        day_key = ts.strftime("%Y-%m-%d")
        with self._connect() as conn:
            monthly = int(
                conn.execute(
                    "SELECT COUNT(*) FROM api_usage WHERE month_key = ?", (month_key,)
                ).fetchone()[0]
            )
            daily = int(
                conn.execute(
                    "SELECT COUNT(*) FROM api_usage WHERE day_key = ?", (day_key,)
                ).fetchone()[0]
            )
        return {"monthly_used": monthly, "daily_used": daily}

    # ---- Notification log ----

    def record_notification(
        self, *, channel: str, kind: str, item_count: int, success: bool, detail: str = ""
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notification_log (sent_at, channel, kind, item_count, success, detail)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (utc_now_iso(), channel, kind, item_count, int(success), detail),
            )

    # ---- Read-only RomeWatch legacy history import ----

    def import_romewatch_history(self, csv_path: Path) -> int:
        """Read-only import of existing RomeWatch/history.csv to seed baseline history.

        Idempotent: skips if legacy rows are already imported.
        """
        if not csv_path or not csv_path.exists():
            return 0
        with self._connect() as conn:
            existing = int(
                conn.execute(
                    "SELECT COUNT(*) FROM fare_observations WHERE source = 'romewatch_legacy'"
                ).fetchone()[0]
            )
            if existing > 0:
                return 0

        offers: List[FareOffer] = []
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    price = int(row.get("TWD") or 0)
                except ValueError:
                    continue
                if price <= 0:
                    continue
                kind = (row.get("type") or "").strip()
                outbound = (row.get("outbound") or "").strip()
                inbound = (row.get("inbound") or "").strip()
                depart = (row.get("depart") or "").strip()
                ret = (row.get("return") or "").strip()
                days = int(row.get("days") or 0)
                urls = [u for u in (row.get("url") or "").split() if u.startswith("http")]

                strategy = "romewatch_legacy"
                origin = "TPE"
                destination = "FCO"
                airlines: List[str] = []
                airline_codes: List[str] = []
                track = "unknown"
                stops: Optional[int] = None

                if kind == "CI-unverified-stops":
                    strategy = "airline_airtrfx"
                    airlines = ["China Airlines (中華航空)"]
                    airline_codes = ["CI"]
                elif kind == "direct":
                    strategy = "tpe_europe_rt"
                    track = "direct"
                    stops = 0
                elif kind == "round":
                    strategy = "tpe_europe_rt"
                elif kind == "open":
                    if "-" in outbound:
                        first_seg = outbound.split("/")[0].strip()
                        last_seg = outbound.split("/")[-1].strip()
                        parsed_orig = first_seg.split("-")[0][:3].upper()
                        parsed_dest = last_seg.split("-")[-1][:3].upper()
                        if parsed_orig:
                            origin = parsed_orig
                        if parsed_dest:
                            destination = parsed_dest
                    strategy = "ex_hub_open_jaw" if origin != "TPE" else "tpe_europe_open_jaw"
                elif kind == "hongkong":
                    strategy = "ex_hub_open_jaw"
                    origin = "HKG"
                    if "-" in outbound:
                        destination = outbound.split("-")[-1][:3].upper()

                offers.append(
                    FareOffer(
                        checked_at=f"{row.get('checked', '2026-12-17')}T13:00:00+00:00",
                        source="romewatch_legacy",
                        strategy=strategy,
                        region=infer_region(destination),
                        origin=origin,
                        destination=destination,
                        depart_date=depart,
                        return_date=ret,
                        trip_days=days,
                        outbound_route=outbound,
                        inbound_route=inbound,
                        cabin="economy",
                        price_twd=price,
                        effective_price_twd=price,
                        stops=stops,
                        airlines=airlines,
                        airline_codes=airline_codes,
                        track=track,
                        booking_url=urls[0] if urls else "",
                        extra_urls=urls[1:],
                        notes=row.get("extra") or "自 RomeWatch/history.csv 唯讀匯入之歷史基準資料",
                        horizon_window="window_b_6_11m" if depart >= "2027-06-26" else "window_a_0_6m",
                    )
                )
        return self.insert_offers(offers)
