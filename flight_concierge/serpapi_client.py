"""SerpAPI client for `google_flights` and `google_travel_explore`.

Key architectural improvements over RomeWatch:
1. NEVER passes `stops` inside `multi_city_json` legs (client-side filtering instead).
2. Extracts the cheapest valid offer PER TRACK (`direct`, `non_cn_1stop`, `cn_carrier`, `lcc`)
   from a SINGLE SerpAPI response so a cheap Chinese mainland airline NEVER hides the best
   non-Chinese or nonstop fare — while still retaining and clearly tagging Chinese carriers!
3. Enforces `depart_date >= min_depart_date` (2027-03-01) on Explore responses.
4. Enforces quota limits via QuotaManager and handles 401/403/429 gracefully.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Optional

import requests

from .carriers import classify_itinerary, extract_airline_code_from_flight_number
from .config import infer_region
from .models import FareOffer, SearchTask, utc_now_iso
from .quota import QuotaManager
from .tfs import build_one_way_url, build_round_trip_url

logger = logging.getLogger(__name__)

SERPAPI_ENDPOINT = "https://serpapi.com/search.json"


class SerpApiQuotaError(RuntimeError):
    """Raised when SerpAPI returns 401/403/429 or local quota is exhausted."""


class SerpApiClient:
    """Quota-aware SerpAPI client with client-side itinerary filtering and 4-track extraction."""

    def __init__(
        self,
        api_key: str,
        quota: Optional[QuotaManager] = None,
        session: Optional[requests.Session] = None,
        timeout: int = 60,
        enforce_account_budget: bool = False,
        verify_candidates: bool = False,
    ) -> None:
        self.api_key = api_key.strip()
        self.quota = quota
        self.session = session or requests.Session()
        self.timeout = timeout
        self.enforce_account_budget = enforce_account_budget
        self.verify_candidates = verify_candidates
        self.verification_calls = 0
        self.verification_limit = 2
        self.last_balance = None

    def check_account_budget(self):
        """Account endpoint is free; fail closed if quota cannot be established."""
        if not self.enforce_account_budget:
            return
        try:
            response = self.session.get("https://serpapi.com/account.json",
                                        params={"api_key": self.api_key}, timeout=15)
        except requests.RequestException:
            raise SerpApiQuotaError("AccountConnectionFailed") from None
        if response.status_code != 200:
            raise SerpApiQuotaError(f"AccountHTTP{response.status_code}")
        try:
            account = response.json()
            remaining = int(account["plan_searches_left"])
            limit = int(account["searches_per_month"])
            price = float(account["plan_monthly_price"])
        except (ValueError, KeyError, TypeError, OverflowError):
            raise SerpApiQuotaError("InvalidAccountResponse") from None
        if price != 0 or not 0 < limit <= 250:
            raise SerpApiQuotaError("OutsideFreePlan")
        if remaining <= 6:
            raise SerpApiQuotaError("AccountReserveReached")
        self.last_balance = remaining
        return remaining

    def _request(self, task, params, bypass_reserve=False):
        if self.quota is not None and not self.quota.can_spend(1, bypass_reserve=bypass_reserve):
            raise SerpApiQuotaError("Local quota exhausted")
        self.check_account_budget()
        try:
            response = self.session.get(SERPAPI_ENDPOINT, params=params, timeout=self.timeout)
        except requests.RequestException:
            if self.quota is not None:
                self.quota.record(engine=task.engine, task_id=task.task_id, status_code=0, success=False)
            raise RuntimeError("SerpAPI transport failure") from None
        if self.quota is not None:
            self.quota.record(engine=task.engine, task_id=task.task_id,
                              status_code=response.status_code, success=response.status_code == 200)
        return response

    def _verify_round_trip(self, task, params, payload, offers):
        """Best-effort evidence; never claim actual checkout/availability."""
        from .config import bug_threshold
        if task.params.get("type", 1) != 1 or not offers or self.verification_calls >= self.verification_limit:
            return
        threshold = bug_threshold(task.region, task.cabin, task.destination, bool(task.return_date))
        candidate = min(offers, key=lambda x: x.effective_price_twd)
        if candidate.effective_price_twd > threshold:
            return
        choices = list(payload.get("best_flights") or []) + list(payload.get("other_flights") or [])
        outbound = next((x for x in choices if x.get("price") == candidate.price_twd and x.get("departure_token") and parse_flights_response({"best_flights": [x]}, task) and parse_flights_response({"best_flights": [x]}, task)[0].track == candidate.track), None)
        if not outbound:
            return
        try:
            self.verification_calls += 1
            r = self._request(task, {**params, "departure_token": outbound["departure_token"]})
            if r.status_code != 200:
                return
            data = r.json()
            returns = list(data.get("best_flights") or []) + list(data.get("other_flights") or [])
            valid = [x for x in returns if isinstance(x.get("price"), (int, float)) and x["price"] > 0 and x.get("booking_token")]
            if not valid:
                return
            selected = min(valid, key=lambda x: x["price"])
            candidate.warnings.append(f"回程候選選項已取得：API 報價 NT$ {selected['price']:.0f}；尚未核對完整航程及必要費用")
            if self.verification_calls >= self.verification_limit:
                return
            self.verification_calls += 1
            booked = self._request(task, {**params, "booking_token": selected["booking_token"]})
            if booked.status_code == 200 and booked.json().get("booking_options"):
                candidate.warnings.append("訂票選項已取得；未驗證實際結帳或庫存，仍屬候選票價")
        except (SerpApiQuotaError, RuntimeError, ValueError, TypeError):
            return

    def execute_task(self, task: SearchTask, *, bypass_reserve: bool = False) -> List[FareOffer]:
        if not self.api_key:
            logger.warning("SERPAPI_KEY not configured; skipping task %s", task.task_id)
            return []

        if self.quota is not None and not self.quota.can_spend(1, bypass_reserve=bypass_reserve):
            logger.warning("SerpAPI quota budget reached; skipping task %s", task.task_id)
            raise SerpApiQuotaError("Local SerpAPI quota budget exhausted")

        params = dict(task.params)
        params["api_key"] = self.api_key

        # Defensive safeguard: never allow `stops` inside multi_city_json legs
        if "multi_city_json" in params and isinstance(params["multi_city_json"], str):
            import json

            legs = json.loads(params["multi_city_json"])
            cleaned_legs = [{k: v for k, v in leg.items() if k != "stops"} for leg in legs]
            params["multi_city_json"] = json.dumps(cleaned_legs)

        resp = self._request(task, params, bypass_reserve=bypass_reserve)
        status = resp.status_code

        if status in (401, 403, 429):
            raise SerpApiQuotaError(f"SearchHTTP{status}")
        if status != 200:
            raise SerpApiQuotaError(f"SearchHTTP{status}")

        payload = resp.json()
        if isinstance(payload, dict) and payload.get("error"):
            err_msg = str(payload["error"])
            low_err = err_msg.lower()
            if any(k in low_err for k in ("run out of searches", "invalid api key", "account has run out", "rate limit")):
                raise SerpApiQuotaError("InvalidKey" if "invalid api key" in low_err else "RateOrQuotaLimit")
            raise SerpApiQuotaError("SearchRejected")
        if task.engine == "google_travel_explore":
            return parse_explore_response(payload, task)
        offers = parse_flights_response(payload, task)
        if self.verify_candidates:
            self._verify_round_trip(task, params, payload, offers)
        return offers


def _compute_trip_days(depart: str, ret: str) -> int:
    if not depart or not ret:
        return 0
    try:
        return (date.fromisoformat(ret) - date.fromisoformat(depart)).days + 1
    except ValueError:
        return 0


def parse_flights_response(payload: Dict[str, Any], task: SearchTask) -> List[FareOffer]:
    """Parse SerpAPI `google_flights` JSON into best-per-track FareOffers."""
    checked_at = utc_now_iso()
    options = list(payload.get("best_flights") or []) + list(payload.get("other_flights") or [])
    if not options:
        return []

    is_round_trip = task.params.get("type", 1) != 2
    trip_days = _compute_trip_days(task.depart_date, task.return_date)

    best_by_track: Dict[str, FareOffer] = {}

    for item in options:
        price = item.get("price")
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        price_int = int(round(price))

        flights = item.get("flights") or []
        layovers = item.get("layovers") or []

        # Client-side stops & layover filtering
        if layovers:
            stops = len(layovers)
        elif flights:
            stops = max(0, len(flights) - 1)
        else:
            stops = None

        if stops is not None and stops > task.max_stops:
            continue

        layover_airports: List[str] = []
        max_layover_min = 0
        for lv in layovers:
            ap = (lv.get("id") or "").strip().upper()
            if ap:
                layover_airports.append(ap)
            dur = int(lv.get("duration") or 0)
            if dur > max_layover_min:
                max_layover_min = dur

        if task.max_layover_minutes and max_layover_min > task.max_layover_minutes:
            continue

        airlines: List[str] = []
        airline_codes: List[str] = []
        for leg in flights:
            al = (leg.get("airline") or "").strip()
            if al and al not in airlines:
                airlines.append(al)
            code = extract_airline_code_from_flight_number(leg.get("flight_number") or "")
            if code and code not in airline_codes:
                airline_codes.append(code)

        cls = classify_itinerary(
            airlines=airlines,
            airline_codes=airline_codes,
            layover_airports=layover_airports,
            stops=stops,
            region=task.region,
            is_round_trip=is_round_trip,
        )

        effective_price = price_int + cls.baggage_estimate_twd
        warnings: List[str] = ["L1 搜尋候選價格：未核實完整去回程或結帳價"]
        if cls.cn_notice:
            warnings.append(cls.cn_notice)
        if cls.is_lcc and cls.baggage_estimate_twd > 0:
            warnings.append(f"廉航基礎票價不含託運行李，已自動加計約 NT${cls.baggage_estimate_twd:,} 託運估算。")

        offer = FareOffer(
            checked_at=checked_at,
            source="serpapi_flights",
            strategy=task.strategy,
            region=task.region,
            origin=task.origin,
            destination=task.destination,
            depart_date=task.depart_date,
            return_date=task.return_date,
            trip_days=trip_days,
            outbound_route=task.outbound_route or f"{task.origin}-{task.destination}",
            inbound_route=task.inbound_route or (f"{task.destination}-{task.origin}" if is_round_trip else ""),
            cabin=task.cabin,
            price_twd=price_int,
            baggage_estimate_twd=cls.baggage_estimate_twd,
            effective_price_twd=effective_price,
            stops=stops,
            layover_airports=layover_airports,
            max_layover_minutes=max_layover_min,
            total_duration_minutes=int(item.get("total_duration") or 0),
            airlines=airlines,
            airline_codes=airline_codes,
            track=cls.track,
            is_chinese_carrier=cls.is_chinese_carrier,
            transits_mainland_china=cls.transits_mainland_china,
            is_lcc=cls.is_lcc,
            cn_badge=cls.cn_badge,
            booking_url=task.booking_url,
            extra_urls=list(task.extra_urls),
            warnings=warnings,
            horizon_window=task.horizon_window,
        )

        # Retain cheapest offer for EACH track independently!
        prev = best_by_track.get(cls.track)
        if prev is None or offer.effective_price_twd < prev.effective_price_twd:
            best_by_track[cls.track] = offer

    return sorted(best_by_track.values(), key=lambda o: o.effective_price_twd)


def parse_explore_response(payload: Dict[str, Any], task: SearchTask) -> List[FareOffer]:
    """Parse SerpAPI `google_travel_explore` JSON into normalized FareOffers.

    Strictly filters `start_date >= min_depart_date` (2027-03-01).
    """
    checked_at = utc_now_iso()
    min_dep_str = str(task.metadata.get("min_depart_date") or "2027-03-01")
    destinations = payload.get("destinations") or []
    offers: List[FareOffer] = []

    for dest in destinations:
        price = dest.get("flight_price")
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        price_int = int(round(price))

        start_date = (dest.get("start_date") or "").strip()
        end_date = (dest.get("end_date") or "").strip()
        if not start_date or start_date < min_dep_str:
            continue

        airport_info = dest.get("destination_airport") or {}
        dest_code = (airport_info.get("code") or "").strip().upper()
        if not dest_code or len(dest_code) != 3:
            continue

        stops = dest.get("number_of_stops")
        if stops is not None:
            stops = int(stops)
            if stops > task.max_stops:
                continue

        airline = (dest.get("airline") or "").strip()
        airline_code = (dest.get("airline_code") or "").strip().upper()
        region = infer_region(dest_code) if task.region == "other" else task.region

        cls = classify_itinerary(
            airlines=[airline] if airline else [],
            airline_codes=[airline_code] if airline_code else [],
            layover_airports=[],
            stops=stops,
            region=region,
            is_round_trip=bool(end_date),
        )

        effective_price = price_int + cls.baggage_estimate_twd
        warnings: List[str] = []
        if cls.cn_notice:
            warnings.append(cls.cn_notice)
        if cls.is_lcc and cls.baggage_estimate_twd > 0:
            warnings.append(f"廉航基礎票價不含託運行李，已自動加計約 NT${cls.baggage_estimate_twd:,} 託運估算。")

        city_name = (dest.get("name") or dest_code).strip()
        booking_url = (
            build_round_trip_url(task.origin, dest_code, start_date, end_date, cabin=task.cabin)
            if end_date
            else build_one_way_url(task.origin, dest_code, start_date, cabin=task.cabin)
        )

        offers.append(
            FareOffer(
                checked_at=checked_at,
                source="serpapi_explore",
                strategy=task.strategy,
                region=region,
                origin=task.origin,
                destination=dest_code,
                depart_date=start_date,
                return_date=end_date,
                trip_days=_compute_trip_days(start_date, end_date),
                outbound_route=f"{task.origin}-{dest_code}",
                inbound_route=f"{dest_code}-{task.origin}" if end_date else "",
                cabin=task.cabin,
                price_twd=price_int,
                baggage_estimate_twd=cls.baggage_estimate_twd,
                effective_price_twd=effective_price,
                stops=stops,
                total_duration_minutes=int(dest.get("flight_duration") or 0),
                airlines=[airline] if airline else [],
                airline_codes=[airline_code] if airline_code else [],
                track=cls.track,
                is_chinese_carrier=cls.is_chinese_carrier,
                transits_mainland_china=cls.transits_mainland_china,
                is_lcc=cls.is_lcc,
                cn_badge=cls.cn_badge,
                booking_url=booking_url,
                notes=f"Explore 探索：{city_name}",
                warnings=warnings,
                horizon_window="window_a_0_6m",
            )
        )

    offers.sort(key=lambda o: o.effective_price_twd)
    return offers
