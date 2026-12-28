"""Zero-cost airline airTRFX fare calendar scraper (China Airlines, EVA Air, etc.).

Covers 0-11 month fare tables directly from official airline EveryMundo airTRFX pages
with zero SerpAPI quota consumption. Fault-tolerant against network/anti-bot errors.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence

import requests
from bs4 import BeautifulSoup

from .carriers import classify_itinerary
from .config import infer_region
from .models import FareOffer, utc_now_iso

logger = logging.getLogger(__name__)


DEFAULT_AIRTRFX_TARGETS: List[Dict[str, str]] = [
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "FCO",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-rome",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "AMS",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-amsterdam",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "VIE",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-vienna",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "PRG",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-prague",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "FRA",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-frankfurt",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "LHR",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-london",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "NRT",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-tokyo",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "KIX",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-osaka",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "ICN",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-seoul",
    },
    {
        "airline": "China Airlines (中華航空)",
        "airline_code": "CI",
        "origin": "TPE",
        "destination": "BKK",
        "url": "https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-bangkok",
    },
    {
        "airline": "EVA Air (長榮航空)",
        "airline_code": "BR",
        "origin": "TPE",
        "destination": "MXP",
        "url": "https://flights.evaair.com/zh-tw/flights-from-taipei-to-milan",
    },
    {
        "airline": "EVA Air (長榮航空)",
        "airline_code": "BR",
        "origin": "TPE",
        "destination": "CDG",
        "url": "https://flights.evaair.com/zh-tw/flights-from-taipei-to-paris",
    },
    {
        "airline": "EVA Air (長榮航空)",
        "airline_code": "BR",
        "origin": "TPE",
        "destination": "VIE",
        "url": "https://flights.evaair.com/zh-tw/flights-from-taipei-to-vienna",
    },
]

_DATE_RE = re.compile(r"(20\d\d)[/-](\d{1,2})[/-](\d{1,2})")
_PRICE_TWD_RE = re.compile(r"(?:TWD|NT\$)\s*([\d,]+)", re.IGNORECASE)


def _detect_cabin_from_row_text(text: str) -> str:
    low = text.lower()
    if "頭等" in text or "first" in low:
        return "first"
    if "商務" in text or "business" in low:
        return "business"
    if "豪華經濟" in text or "豪經" in text or "premium economy" in low:
        return "premium_economy"
    return "economy"


def parse_airtrfx_html(
    html: str,
    *,
    airline: str,
    airline_code: str,
    origin: str,
    destination: str,
    url: str,
    min_depart_date: date = date(2027, 3, 1),
    today: Optional[date] = None,
) -> List[FareOffer]:
    """Parse fare rows from an airline airTRFX HTML page (supports Economy, PE, Business)."""
    today = today or date.today()
    checked_at = utc_now_iso()
    six_month_mark = today + timedelta(days=180)
    region = infer_region(destination)

    soup = BeautifulSoup(html, "html.parser")
    offers: List[FareOffer] = []

    for tr in soup.select("tr"):
        s = " ".join(tr.stripped_strings)
        if not s:
            continue
        date_matches = _DATE_RE.findall(s)
        price_match = _PRICE_TWD_RE.search(s)
        if len(date_matches) < 2 or not price_match:
            continue
        if "來回" not in s and "round" not in s.lower():
            continue

        try:
            d1 = date(int(date_matches[0][0]), int(date_matches[0][1]), int(date_matches[0][2]))
            d2 = date(int(date_matches[1][0]), int(date_matches[1][1]), int(date_matches[1][2]))
        except ValueError:
            continue

        if d1 < max(min_depart_date, today) or d2 < d1 or d2 > today + timedelta(days=330):
            continue
        trip_days = (d2 - d1).days + 1
        if not (3 <= trip_days <= 45):
            continue

        price = int(price_match.group(1).replace(",", ""))
        if price <= 0:
            continue

        cabin = _detect_cabin_from_row_text(s)
        cls = classify_itinerary(
            airlines=[airline],
            airline_codes=[airline_code],
            stops=None,
            region=region,
            is_round_trip=True,
        )

        offers.append(
            FareOffer(
                checked_at=checked_at,
                source="airtrfx",
                strategy="airline_airtrfx",
                region=region,
                origin=origin.upper(),
                destination=destination.upper(),
                depart_date=d1.isoformat(),
                return_date=d2.isoformat(),
                trip_days=trip_days,
                outbound_route=f"{origin.upper()}-{destination.upper()}",
                inbound_route=f"{destination.upper()}-{origin.upper()}",
                cabin=cabin,
                price_twd=price,
                baggage_estimate_twd=cls.baggage_estimate_twd,
                effective_price_twd=price + cls.baggage_estimate_twd,
                stops=None,
                airlines=[airline],
                airline_codes=[airline_code],
                track=cls.track,
                is_chinese_carrier=cls.is_chinese_carrier,
                transits_mainland_china=cls.transits_mainland_china,
                is_lcc=cls.is_lcc,
                cn_badge=cls.cn_badge,
                booking_url=url,
                notes=f"{airline} 官網 airTRFX 參考價（停靠站與即時餘位請點擊官網確認）",
                horizon_window="window_a_0_6m" if d1 <= six_month_mark else "window_b_6_11m",
            )
        )

    offers.sort(key=lambda o: o.effective_price_twd)
    return offers


def scrape_airtrfx_targets(
    targets: Sequence[Dict[str, str]] = DEFAULT_AIRTRFX_TARGETS,
    *,
    min_depart_date: date = date(2027, 3, 1),
    session: Optional[requests.Session] = None,
    timeout: int = 15,
    max_per_target: int = 5,
    health: Optional[list] = None,
) -> List[FareOffer]:
    """Fetch and parse multiple airTRFX airline pages safely."""
    sess = session or requests.Session()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    }
    all_offers: List[FareOffer] = []
    for target in targets:
        try:
            resp = sess.get(target["url"], headers=headers, timeout=timeout)
            resp.raise_for_status()
            html = resp.content.decode("utf-8", "replace")
            parsed = parse_airtrfx_html(
                html,
                airline=target["airline"],
                airline_code=target["airline_code"],
                origin=target["origin"],
                destination=target["destination"],
                url=target["url"],
                min_depart_date=min_depart_date,
            )
            if health is not None:
                health.append({"source": target["url"], "status": "ok" if parsed else "empty", "items": len(parsed)})
            # Keep up to max_per_target PER CABIN so cheap Economy rows never slice off PE/Business!
            per_cabin_counts: Dict[str, int] = {}
            for offer in parsed:
                c = offer.cabin
                cnt = per_cabin_counts.get(c, 0)
                if cnt < max_per_target:
                    all_offers.append(offer)
                    per_cabin_counts[c] = cnt + 1
        except Exception as exc:
            if health is not None:
                health.append({"source": target["url"], "status": "failed", "error": type(exc).__name__})
            logger.warning("airTRFX fetch failed for %s: %s", target["url"], type(exc).__name__)
    return all_offers
