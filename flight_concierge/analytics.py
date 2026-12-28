"""Internal SQLite P10/median anomaly detection & deal classification."""

from __future__ import annotations

import statistics
from typing import List, Optional, Sequence, Tuple

from .config import PRICE_THRESHOLDS_TWD, bug_threshold
from .db import FlightDatabase
from .models import BugAlert, CABIN_LABELS_ZH, FareOffer, utc_now_iso
from .bug_radar import make_alert_id


def compute_p10_and_median(prices: Sequence[int]) -> Tuple[Optional[int], Optional[int]]:
    """Compute exact 10th percentile and median of positive historical prices."""
    valid = sorted(int(p) for p in prices if p and p > 0)
    if not valid:
        return None, None
    median_val = int(round(statistics.median(valid)))
    if len(valid) == 1:
        return valid[0], median_val
    # Linear interpolation for P10
    pos = 0.10 * (len(valid) - 1)
    lo = int(pos)
    hi = min(len(valid) - 1, lo + 1)
    frac = pos - lo
    p10_val = int(round(valid[lo] + frac * (valid[hi] - valid[lo])))
    return p10_val, median_val


def evaluate_offers_and_detect_anomalies(
    offers: Sequence[FareOffer],
    db: Optional[FlightDatabase] = None,
    *,
    min_samples_for_stats: int = 5,
) -> List[BugAlert]:
    """Evaluate every FareOffer for deal status and internal BUG/anomaly detection.

    Mutates `offer.is_deal`, `offer.is_bug_candidate`, `offer.anomaly_reason` in place,
    and returns generated `BugAlert` objects for any detected internal anomalies.
    """
    internal_alerts: List[BugAlert] = []

    for offer in offers:
        price = offer.effective_price_twd or offer.price_twd
        if price <= 0:
            continue

        thresh = PRICE_THRESHOLDS_TWD.get(
            (offer.region, offer.cabin),
            PRICE_THRESHOLDS_TWD[("other", "economy")],
        )
        deal_limit = thresh["deal"]
        bug_limit = bug_threshold(offer.region, offer.cabin, offer.destination, bool(offer.return_date))

        reasons: List[str] = []

        # 1. Absolute threshold check (cabin + region specific)
        if price <= bug_limit:
            offer.is_bug_candidate = True
            offer.is_deal = True
            reasons.append(f"低於絕對 BUG 門檻 NT${bug_limit:,}")
        elif price <= deal_limit:
            offer.is_deal = True
            reasons.append(f"低於入手價門檻 NT${deal_limit:,}")

        # 2. Historical SQLite P10 / Median statistical anomaly check
        if db is not None:
            hist = db.get_comparable_prices(offer)
            if len(hist) >= min_samples_for_stats:
                p10, median = compute_p10_and_median(hist)
                if median and price <= int(median * 0.65):
                    offer.is_bug_candidate = True
                    offer.is_deal = True
                    pct = int(round((1 - price / median) * 100))
                    reasons.append(f"比歷史中位數 NT${median:,} 低 {pct}%（疑似 BUG 異常低價）")
                elif p10 and price <= int(p10 * 0.85):
                    offer.is_bug_candidate = True
                    offer.is_deal = True
                    reasons.append(f"跌破歷史 P10 (NT${p10:,}) 超過 15%")
                elif p10 and price <= p10:
                    offer.is_deal = True
                    reasons.append(f"達歷史低點 P10（NT${p10:,}）")

        offer.anomaly_reason = "；".join(reasons)

        if offer.is_bug_candidate:
            matches = [x for x in offers if x.source != offer.source
                       and (x.origin, x.destination, x.depart_date, x.return_date, x.cabin, x.airline_codes)
                       == (offer.origin, offer.destination, offer.depart_date, offer.return_date, offer.cabin, offer.airline_codes)
                       and offer.airline_codes and abs(x.effective_price_twd - price) <= price * 0.05]
            offer.warnings.append("同日期、航司與艙等跨來源價差在 5% 內，仍需確認結帳價"
                                  if matches else "尚無其他來源佐證，請確認結帳價")
            cabin_zh = CABIN_LABELS_ZH.get(offer.cabin, offer.cabin)
            airline_str = "/".join(offer.airlines[:2]) if offer.airlines else "多航司"
            title = (
                f"[內部偵測 BUG] {offer.origin}→{offer.destination} {cabin_zh} "
                f"NT${price:,} ({offer.depart_date}~{offer.return_date}) {airline_str}"
            )
            if offer.cn_badge:
                title += f" [{offer.cn_badge}]"
            internal_alerts.append(
                BugAlert(
                    alert_id=make_alert_id(
                        "internal_anomaly",
                        f"{offer.route_key}|{offer.depart_date}|{offer.return_date}|{price}",
                        title,
                    ),
                    discovered_at=utc_now_iso(),
                    source="internal_anomaly",
                    title=title,
                    url=offer.booking_url,
                    cabin=offer.cabin,
                    is_bug=True,
                    is_premium=offer.cabin in ("premium_economy", "business", "first"),
                    is_chinese_carrier=offer.is_chinese_carrier or offer.transits_mainland_china,
                    cn_badge=offer.cn_badge,
                    matched_airports=[offer.origin, offer.destination],
                    matched_regions=[offer.region],
                    price_hint=f"NT${price:,}",
                    price_twd_estimate=price,
                    relevance_score=98,
                    summary="；".join([offer.anomaly_reason or offer.notes, *offer.warnings]),
                    published_at=offer.checked_at,
                )
            )

    return internal_alerts
