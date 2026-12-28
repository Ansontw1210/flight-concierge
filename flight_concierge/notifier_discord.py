"""Discord Webhook notifier with strict rate-limit handling & rich embeds.

About Discord Webhook API Limits:
- Completely FREE with NO monthly message quota (unlike LINE Messaging API's 200/month cap).
- Enforces dynamic rate limits (~5 requests / 2s burst, ~30 requests / min per webhook,
  50 requests / sec global) communicated via `X-RateLimit-Remaining`, `X-RateLimit-Reset-After`,
  and HTTP 429 `retry_after`.
- Payload limits: max 10 embeds per POST, max 6,000 combined characters across all embeds.
This client automatically batches embeds, respects rate-limit headers, and retries on 429.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional, Sequence

import requests

from .models import (
    BugAlert,
    CABIN_LABELS_ZH,
    FareOffer,
    STRATEGY_LABELS_ZH,
    TRACK_LABELS_ZH,
)

logger = logging.getLogger(__name__)

# Embed colors (decimal RGB)
COLOR_BUG = 0xE74C3C      # Red: BUG / Error Fare
COLOR_BUSINESS = 0xF1C40F # Gold: Business / First Class
COLOR_PE = 0x9B59B6       # Purple: Premium Economy
COLOR_DEAL = 0x2ECC71     # Green: Deal reached
COLOR_INFO = 0x3498DB     # Blue: Daily digest

MAX_EMBEDS_PER_MESSAGE = 10
MAX_EMBED_CHARS_PER_MESSAGE = 5600  # Safety margin under Discord's 6000-char limit


def _embed_char_count(embed: Dict[str, Any]) -> int:
    total = len(embed.get("title", "")) + len(embed.get("description", ""))
    footer = embed.get("footer") or {}
    total += len(footer.get("text", ""))
    author = embed.get("author") or {}
    total += len(author.get("name", ""))
    for f in embed.get("fields") or []:
        total += len(f.get("name", "")) + len(f.get("value", ""))
    return total


def batch_embeds(embeds: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Pack embeds into batches respecting Discord's 10-embed and 6000-char limits."""
    batches: List[List[Dict[str, Any]]] = []
    cur_batch: List[Dict[str, Any]] = []
    cur_chars = 0

    for emb in embeds:
        chars = _embed_char_count(emb)
        if cur_batch and (
            len(cur_batch) >= MAX_EMBEDS_PER_MESSAGE
            or cur_chars + chars > MAX_EMBED_CHARS_PER_MESSAGE
        ):
            batches.append(cur_batch)
            cur_batch = []
            cur_chars = 0
        cur_batch.append(emb)
        cur_chars += chars

    if cur_batch:
        batches.append(cur_batch)
    return batches


def format_bug_alert_embed(alert: BugAlert) -> Dict[str, Any]:
    cabin_zh = CABIN_LABELS_ZH.get(alert.cabin, alert.cabin)
    if alert.is_bug:
        color = COLOR_BUG
        prefix = "🔥 BUG / 異常低價"
    elif alert.cabin in ("business", "first"):
        color = COLOR_BUSINESS
        prefix = f"💼 {cabin_zh}情報"
    elif alert.cabin == "premium_economy":
        color = COLOR_PE
        prefix = f"✨ {cabin_zh}情報"
    else:
        color = COLOR_DEAL
        prefix = "🎯 特價快訊"

    badges = [f"艙等：{cabin_zh}"]
    if alert.cn_badge:
        badges.append(alert.cn_badge)
    if alert.price_hint:
        price_txt = alert.price_hint
        if alert.price_twd_estimate and "NT$" not in price_txt and "TWD" not in price_txt:
            price_txt += f" (約 NT${alert.price_twd_estimate:,})"
        badges.append(f"價格線索：{price_txt}")

    fields = [
        {"name": "來源", "value": alert.source, "inline": True},
        {"name": "相關度", "value": f"{alert.relevance_score}/100", "inline": True},
    ]
    if alert.matched_airports:
        fields.append(
            {"name": "機場", "value": ", ".join(alert.matched_airports[:8]), "inline": True}
        )
    if alert.cn_badge:
        fields.append(
            {
                "name": "⚠️ 陸籍航空提醒",
                "value": f"{alert.cn_badge}（請確認有效台胞證與轉機規定）",
                "inline": False,
            }
        )

    desc = " ｜ ".join(badges)
    if alert.summary:
        desc += f"\n\n{alert.summary[:350]}"

    embed: Dict[str, Any] = {
        "title": f"[未核實｜{prefix}] {alert.title}"[:250],
        "description": desc[:4000],
        "color": color,
        "fields": fields,
        "footer": {"text": f"Flight Concierge 24/7 Radar • {alert.discovered_at}"},
    }
    if alert.url and alert.url.startswith(("http://", "https://")):
        embed["url"] = alert.url
    return embed


def format_offer_embed(offer: FareOffer) -> Dict[str, Any]:
    cabin_zh = CABIN_LABELS_ZH.get(offer.cabin, offer.cabin)
    strat_zh = STRATEGY_LABELS_ZH.get(offer.strategy, offer.strategy)
    track_zh = TRACK_LABELS_ZH.get(offer.track, offer.track)

    if offer.is_bug_candidate:
        color = COLOR_BUG
        badge = "🔥 BUG 候選"
    elif offer.cabin in ("business", "first"):
        color = COLOR_BUSINESS
        badge = f"💼 {cabin_zh}"
    elif offer.cabin == "premium_economy":
        color = COLOR_PE
        badge = f"✨ {cabin_zh}"
    elif offer.is_deal:
        color = COLOR_DEAL
        badge = "★ 達入手價"
    else:
        color = COLOR_INFO
        badge = "✈️ 追蹤報價"

    airline_str = " / ".join(offer.airlines[:3]) if offer.airlines else "待確認"
    cn_line = f"\n**{offer.cn_badge}**" if offer.cn_badge else ""

    price_detail = f"NT${offer.effective_price_twd:,}"
    if offer.positioning_cost_twd > 0:
        price_detail += f"（主票 NT${offer.price_twd:,} + 接駁 NT${offer.positioning_cost_twd:,}）"
    elif offer.baggage_estimate_twd > 0:
        price_detail += f"（含廉航行李估算 NT${offer.baggage_estimate_twd:,}）"

    fields = [
        {"name": "策略", "value": strat_zh, "inline": True},
        {"name": "軌道 / 艙等", "value": f"{track_zh} / {cabin_zh}", "inline": True},
        {"name": "航空公司", "value": airline_str[:200], "inline": True},
        {"name": "出發 ~ 回程", "value": f"{offer.depart_date} ~ {offer.return_date or '單程'} ({offer.trip_days}天)", "inline": True},
        {"name": "有效總價", "value": price_detail[:200], "inline": True},
    ]
    if offer.layover_airports:
        fields.append(
            {"name": "轉機點", "value": ", ".join(offer.layover_airports), "inline": True}
        )
    if offer.anomaly_reason:
        fields.append({"name": "偵測理由", "value": offer.anomaly_reason[:300], "inline": False})
    if offer.notes:
        fields.append({"name": "備註", "value": offer.notes[:400], "inline": False})

    title = f"[{badge}] {offer.outbound_route} / {offer.inbound_route} NT${offer.effective_price_twd:,}"
    if offer.cn_badge:
        title = f"[🇨🇳 陸籍] {title}"

    embed: Dict[str, Any] = {
        "title": title[:250],
        "description": f"起點：{offer.origin} → 目的地：{offer.destination}{cn_line}",
        "color": color,
        "fields": fields,
        "footer": {"text": f"Flight Concierge • {offer.horizon_window or 'all'} • {offer.checked_at}"},
    }
    if offer.booking_url and offer.booking_url.startswith(("http://", "https://")):
        embed["url"] = offer.booking_url
    return embed


class DiscordNotifier:
    """Rate-limit compliant Discord Webhook dispatcher."""

    def __init__(
        self,
        webhook_url: str,
        *,
        session: Optional[requests.Session] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
        timeout: int = 15,
    ) -> None:
        self.webhook_url = (webhook_url or "").strip()
        self.session = session or requests.Session()
        self.sleep_fn = sleep_fn
        self.max_retries = max_retries
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.webhook_url)

    def _post_payload(self, payload: Dict[str, Any]) -> bool:
        if not self.enabled:
            logger.info("Discord webhook URL not configured; skipping send.")
            return False

        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.post(self.webhook_url, json={**payload, "allowed_mentions": {"parse": []}}, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning("Discord transport failed: %s", type(exc).__name__)
                self.sleep_fn(min(10, attempt * 2))
                continue
            if resp.status_code in (200, 204):
                # Proactive rate-limit pacing if bucket is empty
                remaining = resp.headers.get("X-RateLimit-Remaining")
                reset_after = resp.headers.get("X-RateLimit-Reset-After")
                if remaining == "0" and reset_after:
                    try:
                        wait_s = min(10.0, max(0.2, float(reset_after)))
                        self.sleep_fn(wait_s)
                    except ValueError:
                        pass
                return True

            if resp.status_code == 429:
                retry_after = 1.5
                try:
                    body = resp.json()
                    if "retry_after" in body:
                        retry_after = float(body["retry_after"])
                except Exception:
                    hdr = resp.headers.get("Retry-After")
                    if hdr:
                        try:
                            retry_after = float(hdr)
                        except ValueError:
                            pass
                wait_s = min(30.0, max(0.2, retry_after + 0.1))
                logger.warning(
                    "Discord 429 rate limited (attempt %d/%d); sleeping %.2fs",
                    attempt, self.max_retries, wait_s,
                )
                self.sleep_fn(wait_s)
                continue

            logger.error("Discord webhook failed HTTP %s", resp.status_code)
            return False

        logger.error("Discord webhook exhausted %d retries due to 429", self.max_retries)
        return False

    def send_bug_alerts(
        self,
        alerts: Sequence[BugAlert],
        *,
        dashboard_url: str = "",
        sent_alert_ids_out: Optional[List[str]] = None,
    ) -> int:
        """Send new BUG / Business / PE alerts to Discord. Returns count of alerts sent."""
        if not self.enabled or not alerts:
            return 0
        # Pair each alert_id with its embed so partial batch failures never mis-mark unsent alerts
        paired = [(a.alert_id, format_bug_alert_embed(a)) for a in alerts]
        batches: List[List[tuple]] = []
        cur_batch: List[tuple] = []
        cur_chars = 0
        for item in paired:
            chars = _embed_char_count(item[1])
            if cur_batch and (
                len(cur_batch) >= MAX_EMBEDS_PER_MESSAGE
                or cur_chars + chars > MAX_EMBED_CHARS_PER_MESSAGE
            ):
                batches.append(cur_batch)
                cur_batch = []
                cur_chars = 0
            cur_batch.append(item)
            cur_chars += chars
        if cur_batch:
            batches.append(cur_batch)

        sent = 0
        for idx, batch in enumerate(batches):
            content = ""
            if idx == 0:
                bug_cnt = sum(1 for a in alerts if a.is_bug)
                prem_cnt = sum(1 for a in alerts if a.is_premium)
                content = f"🚨 **機票管家 24/7 雷達快報**：發現 **{len(alerts)}** 則新情報（🔥 BUG: {bug_cnt}｜💼 商務/豪經: {prem_cnt}）"
                if dashboard_url:
                    content += f"\n📊 網頁看板：{dashboard_url}"
            payload: Dict[str, Any] = {"username": "機票管家 BUG 雷達", "embeds": [e for _, e in batch]}
            if content:
                payload["content"] = content[:1900]
            if self._post_payload(payload):
                sent += len(batch)
                if sent_alert_ids_out is not None:
                    sent_alert_ids_out.extend(aid for aid, _ in batch)
        return sent

    def send_daily_digest(
        self,
        offers: Sequence[FareOffer],
        *,
        quota_summary: Optional[Dict[str, int]] = None,
        dashboard_url: str = "",
        max_cards: int = 8,
    ) -> int:
        """Send a curated daily summary of top deals & lowest fares across strategies."""
        if not self.enabled:
            return 0

        # Prioritize BUG > Deals > Premium > Cheapest overall
        ranked = sorted(
            offers,
            key=lambda o: (
                not o.is_bug_candidate,
                not o.is_deal,
                o.cabin not in ("business", "premium_economy"),
                o.effective_price_twd,
            ),
        )[:max_cards]

        deals_count = sum(1 for o in offers if o.is_deal)
        bug_count = sum(1 for o in offers if o.is_bug_candidate)
        cn_count = sum(1 for o in offers if o.is_chinese_carrier or o.transits_mainland_china)

        header = (
            f"✈️ **機票管家每日掃描日報**（2027-03 起全範圍）\n"
            f"共彙整 **{len(offers)}** 筆有效報價｜★ 達標 **{deals_count}** 筆｜"
            f"🔥 異常低價 **{bug_count}** 筆｜🇨🇳 陸籍標示 **{cn_count}** 筆"
        )
        if quota_summary:
            header += (
                f"\n🔋 SerpAPI 本月配額：{quota_summary.get('monthly_used', 0)}/"
                f"{quota_summary.get('monthly_limit', 250)}（剩餘 {quota_summary.get('monthly_remaining', 0)} 次）"
            )
        if dashboard_url:
            header += f"\n📊 互動網頁看板：{dashboard_url}"

        if not ranked:
            return 1 if self._post_payload({"username": "機票管家", "content": header + "\n本次掃描無新報價。"}) else 0

        embeds = [format_offer_embed(o) for o in ranked]
        batches = batch_embeds(embeds)
        sent = 0
        for idx, batch in enumerate(batches):
            payload: Dict[str, Any] = {"username": "機票管家", "embeds": batch}
            if idx == 0:
                payload["content"] = header[:1900]
            if self._post_payload(payload):
                sent += len(batch)
        return sent
