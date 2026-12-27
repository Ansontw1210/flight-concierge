"""Core data models for Flight Concierge."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


CABIN_LABELS_ZH: Dict[str, str] = {
    "economy": "經濟艙",
    "premium_economy": "豪經艙",
    "business": "商務艙",
    "first": "頭等艙",
}

STRATEGY_LABELS_ZH: Dict[str, str] = {
    "tpe_europe_rt": "台北→歐洲來回",
    "tpe_europe_open_jaw": "台北→歐洲開口",
    "tpe_asia_cheap": "亞洲便宜機票",
    "ex_hub_rt": "外站來回 (Ex-Hub)",
    "ex_hub_open_jaw": "外站開口 (Ex-Hub)",
    "ex_hub_4leg_stopover": "外站4段中停台北",
    "reverse_asia": "亞洲相反機票",
    "reverse_europe": "歐洲相反機票 (EUR→TPE)",
    "airline_airtrfx": "航司官網特價 (airTRFX)",
    "romewatch_legacy": "RomeWatch 歷史紀錄",
}

TRACK_LABELS_ZH: Dict[str, str] = {
    "direct": "✈️ 直飛",
    "non_cn_1stop": "🔄 非陸籍轉機",
    "cn_carrier": "🇨🇳 陸籍／中國轉機",
    "lcc": "🎒 廉航",
    "unknown": "❓ 待確認",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class CarrierClassification:
    """Result of classifying an itinerary's airlines, hubs, and track."""

    track: str  # direct | non_cn_1stop | cn_carrier | lcc | unknown
    is_chinese_carrier: bool
    transits_mainland_china: bool
    is_lcc: bool
    chinese_carriers_found: List[str] = field(default_factory=list)
    mainland_hubs_found: List[str] = field(default_factory=list)
    lcc_carriers_found: List[str] = field(default_factory=list)
    cn_badge: str = ""
    cn_notice: str = ""
    baggage_estimate_twd: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FareOffer:
    """Normalized flight fare offer across all sources and strategies."""

    checked_at: str
    source: str  # serpapi_flights | serpapi_explore | airtrfx | romewatch_legacy
    strategy: str  # see STRATEGY_LABELS_ZH
    region: str  # europe | asia | other
    origin: str
    destination: str
    depart_date: str  # YYYY-MM-DD
    return_date: str = ""  # YYYY-MM-DD or ""
    trip_days: int = 0
    outbound_route: str = ""  # e.g. "TPE-MXP" or "HKG-TPE / TPE-MXP"
    inbound_route: str = ""  # e.g. "FCO-TPE"
    cabin: str = "economy"  # economy | premium_economy | business | first
    price_twd: int = 0
    baggage_estimate_twd: int = 0
    positioning_cost_twd: int = 0
    effective_price_twd: int = 0
    stops: Optional[int] = None
    layover_airports: List[str] = field(default_factory=list)
    max_layover_minutes: int = 0
    total_duration_minutes: int = 0
    airlines: List[str] = field(default_factory=list)
    airline_codes: List[str] = field(default_factory=list)
    track: str = "unknown"  # direct | non_cn_1stop | cn_carrier | lcc | unknown
    is_chinese_carrier: bool = False
    transits_mainland_china: bool = False
    is_lcc: bool = False
    cn_badge: str = ""
    booking_url: str = ""
    extra_urls: List[str] = field(default_factory=list)
    notes: str = ""
    warnings: List[str] = field(default_factory=list)
    is_deal: bool = False
    is_bug_candidate: bool = False
    anomaly_reason: str = ""
    vs_baseline_savings_twd: Optional[int] = None
    route_key: str = ""
    horizon_window: str = ""  # window_a_0_6m | window_b_6_11m

    def __post_init__(self) -> None:
        if not self.route_key:
            self.route_key = f"{self.origin}-{self.destination}:{self.cabin}:{self.strategy}"
        if self.effective_price_twd <= 0 and self.price_twd > 0:
            self.effective_price_twd = (
                self.price_twd + self.baggage_estimate_twd + self.positioning_cost_twd
            )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BugAlert:
    """External or internal BUG / Error / Premium fare alert."""

    alert_id: str
    discovered_at: str
    source: str  # flyertalk_372 | flyertalk_740 | secretflying | ptt_aviation | ptt_points | travel_dealz | internal_anomaly
    title: str
    url: str
    cabin: str = "economy"  # economy | premium_economy | business | first
    is_bug: bool = False
    is_premium: bool = False
    is_chinese_carrier: bool = False
    cn_badge: str = ""
    matched_airports: List[str] = field(default_factory=list)
    matched_regions: List[str] = field(default_factory=list)
    price_hint: str = ""
    price_twd_estimate: Optional[int] = None
    relevance_score: int = 0
    summary: str = ""
    published_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ExHubAnalysis:
    """Breakdown of an Ex-Hub ticket including positioning & rule warnings."""

    hub: str
    destination: str
    sub_strategy: str  # ex_hub_rt | ex_hub_open_jaw | ex_hub_4leg_stopover
    cabin: str
    base_ticket_twd: int
    positioning_twd: int
    positioning_source: str  # live_serpapi | baseline_estimate
    hotel_buffer_twd: int
    baggage_estimate_twd: int
    total_without_hotel_twd: int
    total_with_hotel_twd: int
    tpe_direct_benchmark_twd: Optional[int] = None
    savings_vs_tpe_twd: Optional[int] = None
    carrier_rule_notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    booking_urls: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ReverseNestedPlan:
    """Asia nested dual-trip or EUR->TPE reverse ticket calculation."""

    hub: str
    cabin: str
    anchor_tpe_to_hub_twd: int
    reverse_hub_to_tpe_twd: int
    total_two_trips_twd: int
    avg_per_trip_twd: int
    standard_tpe_rt_twd: int
    standard_two_trips_twd: int
    savings_total_twd: int
    savings_per_trip_twd: int
    trip1_dates: str
    trip2_dates: str
    is_date_sequence_valid: bool
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SearchTask:
    """A single scheduled SerpAPI search query."""

    task_id: str
    engine: str  # google_flights | google_travel_explore
    strategy: str
    region: str
    cabin: str
    horizon_window: str  # window_a_0_6m | window_b_6_11m
    params: Dict[str, Any]
    depart_date: str = ""
    return_date: str = ""
    origin: str = "TPE"
    destination: str = ""
    outbound_route: str = ""
    inbound_route: str = ""
    priority: int = 50
    max_stops: int = 2
    max_layover_minutes: int = 960
    booking_url: str = ""
    extra_urls: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
