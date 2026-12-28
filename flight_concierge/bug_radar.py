"""24/7 External BUG & Business / Premium Economy Fare Radar (ZERO SerpAPI quota!).

Monitors external sources every 15 minutes:
- FlyerTalk Forum 372: Mileage Run Deals (Economy / general error fares)
- FlyerTalk Forum 740: Premium Fare Deals (Business / Premium Economy / First BUG & deals!)
- Secret Flying RSS (Asia & Europe error fares)
- Travel-Dealz RSS (Europe & Premium deals)
- PTT Aviation / points board (Taiwan-specific BUG fares, Ex-Hub & error fares)

Every parsed alert automatically detects:
- Cabin class (Business / Premium Economy / First / Economy)
- BUG / Error Fare indicators
- Chinese mainland carrier mentions (`🇨🇳 陸籍航空`)
- Taiwan / East Asia / Ex-Hub / Europe relevance score
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import os
import logging
import re
from urllib.parse import urlsplit
from typing import Dict, List, Optional, Sequence, Tuple

import feedparser
import requests
from bs4 import BeautifulSoup

from .carriers import detect_chinese_carrier_in_text
from .models import BugAlert, utc_now_iso

logger = logging.getLogger(__name__)


DEFAULT_RADAR_SOURCES: List[Dict[str, str]] = [
    {
        "name": "travel_dealz_business",
        "label": "Travel-Dealz (商務艙)",
        "kind": "rss",
        "url": "https://travel-dealz.com/category/flights/business-class/feed/",
        "default_cabin": "business",
    },
    {
        "name": "travel_dealz_pe",
        "label": "Travel-Dealz (豪經艙)",
        "kind": "rss",
        "url": "https://travel-dealz.com/category/flights/premium-economy/feed/",
        "default_cabin": "premium_economy",
    },
    {
        "name": "secretflying_error_fares",
        "label": "Secret Flying (Error Fares)",
        "kind": "secretflying_html",
        "url": "https://www.secretflying.com/error-fares/",
        "default_cabin": "economy",
    },
    {
        "name": "secretflying_euro",
        "label": "Secret Flying (Europe Deals)",
        "kind": "secretflying_html",
        "url": "https://www.secretflying.com/euro-deals/",
        "default_cabin": "economy",
    },
    {
        "name": "fly4free",
        "label": "Fly4Free (全球特價/BUG)",
        "kind": "rss",
        "url": "https://www.fly4free.com/feed/",
        "default_cabin": "economy",
    },
    {
        "name": "flyertalk_740",
        "label": "FlyerTalk 740 (商務/豪經/頭等)",
        "kind": "rss",
        "url": "https://www.flyertalk.com/forum/external.php?type=RSS2&forumids=740",
        "default_cabin": "business",
    },
    {
        "name": "flyertalk_372",
        "label": "FlyerTalk 372 (經濟艙/BUG)",
        "kind": "rss",
        "url": "https://www.flyertalk.com/forum/external.php?type=RSS2&forumids=372",
        "default_cabin": "economy",
    },
    {
        "name": "ptt_aviation",
        "label": "PTT Aviation",
        "kind": "ptt_html",
        "url": "https://www.ptt.cc/bbs/Aviation/index.html",
        "default_cabin": "economy",
    },
    {
        "name": "ptt_points",
        "label": "PTT points",
        "kind": "ptt_html",
        "url": "https://www.ptt.cc/bbs/points/index.html",
        "default_cabin": "economy",
    },
]

# Non-flight editorial noise to exclude (cruises, hotel-only deals, reviews, airline news)
NON_FLIGHT_EXCLUDE_KEYWORDS = (
    "mini cruise", "cruise from", "cruise to", "msc ", "costa ",
    "b&b stay", "hotel stay", "hotel in ", "resort stay", "all-inclusive",
    "lounge review", "trip review", "review:", "cuts fuel surcharges",
    "fuel surcharge", "status match", "credit card bonus", "hotel deal",
)

# Relevant airports & region keywords for Taiwan travelers
TAIWAN_CORE_KEYWORDS = (
    "tpe", "tsa", "khh", "taipei", "taiwan", "台北", "台灣", "桃園", "高雄", "松山",
)
EX_HUB_ASIA_KEYWORDS = (
    "hkg", "mfm", "icn", "gmp", "nrt", "hnd", "kix", "tyo", "osa", "bkk", "dmk",
    "sgn", "han", "mnl", "sin", "kul", "hong kong", "seoul", "tokyo", "osaka",
    "bangkok", "manila", "singapore", "kuala lumpur", "asia", "japan", "korea",
    "香港", "澳門", "首爾", "東京", "大阪", "曼谷", "新加坡", "馬尼拉", "外站", "亞洲", "日本", "韓國",
)
EUROPE_KEYWORDS = (
    "europe", "fco", "mxp", "vce", "cdg", "ams", "fra", "vie", "prg", "lhr",
    "bcn", "mad", "zrh", "ist", "ath", "arn", "osl", "bud", "waw", "muc", "cph",
    "rome", "milan", "paris", "london", "amsterdam", "frankfurt", "vienna", "prague",
    "italy", "spain", "germany", "france", "uk", "switzerland",
    "歐洲", "羅馬", "米蘭", "巴黎", "倫敦", "阿姆斯特丹", "法蘭克福", "維也納", "布拉格", "義大利",
)
BUG_KEYWORDS = (
    "error fare", "mistake fare", "bug fare", "bug票", "bug 票", "錯價", "神票",
    "glitch", "insane", "unbelievable", "flash sale", "特價", "促銷", "超低價",
    "外站", "反向", "開口",
)

AIRPORT_RE = re.compile(
    r"\b(TPE|TSA|KHH|HKG|MFM|ICN|GMP|NRT|HND|KIX|FUK|CTS|OKA|BKK|DMK|SGN|HAN|MNL|SIN|KUL|"
    r"FCO|MXP|VCE|CDG|AMS|FRA|VIE|PRG|LHR|BCN|MAD|ZRH|IST|ATH|ARN|OSL|BUD|WAW|MUC|CPH|DUB|HEL)\b"
)

# Currency -> approximate TWD conversion for rough price estimates
FX_TO_TWD = {
    "TWD": 1.0,
    "NT$": 1.0,
    "NTD": 1.0,
    "USD": 32.5,
    "$": 32.5,
    "EUR": 35.0,
    "€": 35.0,
    "GBP": 41.0,
    "£": 41.0,
    "HKD": 4.2,
    "JPY": 0.22,
    "¥": 0.22,
    "￥": 0.22,
    "KRW": 0.024,
    "SGD": 24.0,
    "CAD": 23.5,
    "AUD": 21.0,
}

PRICE_RE = re.compile(
    r"(NT\$|TWD|NTD|USD|EUR|GBP|HKD|JPY|KRW|SGD|CAD|AUD|\$|€|£|¥|￥)\s*([0-9][0-9,]{1,7})|"
    r"([0-9][0-9,]{1,7})\s*(TWD|NTD|USD|EUR|GBP|HKD|JPY|KRW|元)",
    re.IGNORECASE,
)


def detect_cabin(text: str, default_cabin: str = "economy") -> str:
    low = text.lower()
    if any(k in low for k in ("first class", "頭等艙", "頭等", " f class", "[f]", "(f)")):
        return "first"
    if any(
        k in low
        for k in (
            "business class", "business", "商務艙", "商務", "biz", "lie-flat",
            "j class", "c class", "[j]", "(j)", "polaris", "qsuite", "club world",
        )
    ):
        return "business"
    if any(
        k in low
        for k in (
            "premium economy", "prem econ", "豪經艙", "豪華經濟艙", "豪經",
            "pe class", "py class", "[pe]", "(pe)", "[w]", "(w)",
        )
    ):
        return "premium_economy"
    return default_cabin


def extract_price_hint(text: str) -> Tuple[str, Optional[int]]:
    m = PRICE_RE.search(text or "")
    if not m:
        return "", None
    if m.group(1) and m.group(2):
        curr = m.group(1).upper()
        amount = int(m.group(2).replace(",", ""))
    else:
        amount = int(m.group(3).replace(",", ""))
        curr = m.group(4).upper()
        if curr == "元":
            curr = "TWD"
    rate = FX_TO_TWD.get(curr)
    twd_est = int(round(amount * rate)) if rate else None
    return m.group(0).strip(), twd_est


def make_alert_id(source: str, url: str, title: str) -> str:
    raw = f"{source}|{url.strip() or title.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def classify_external_item(
    *,
    source: str,
    title: str,
    url: str,
    summary: str = "",
    published_at: str = "",
    default_cabin: str = "economy",
) -> Optional[BugAlert]:
    """Evaluate a raw RSS/forum post into a scored BugAlert (returns None if irrelevant)."""
    title = (title or "").strip()
    url = (url or "").strip()
    summary = summary or ""
    if not title:
        return None
    try:
        parsed_url = urlsplit(url)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname:
            return None
    except ValueError:
        return None
    title_low = title.lower()
    if any(excl in title_low for excl in NON_FLIGHT_EXCLUDE_KEYWORDS):
        return None
    combined = f"{title} {summary}".strip()
    low = combined.lower()

    cabin = detect_cabin(combined, default_cabin=default_cabin)
    is_premium = cabin in ("premium_economy", "business", "first") or source in (
        "flyertalk_740",
        "travel_dealz_business",
        "travel_dealz_pe",
    )

    # Match IATA airport codes CASE-SENSITIVELY on original text to avoid prose false positives
    # like lowercase English words "sin", "mad", "dad", "can", "han", "hel".
    matched_airports = sorted(set(AIRPORT_RE.findall(combined)))

    matched_regions: List[str] = []
    score = 0

    if any(k in low for k in TAIWAN_CORE_KEYWORDS):
        matched_regions.append("台灣")
        score += 40
    if any(k in low for k in EX_HUB_ASIA_KEYWORDS):
        matched_regions.append("亞洲/外站")
        score += 25
    if any(k in low for k in EUROPE_KEYWORDS):
        matched_regions.append("歐洲")
        score += 20

    is_bug_kw = any(k in low for k in BUG_KEYWORDS)
    if is_bug_kw:
        score += 25
    if is_premium:
        score += 20

    price_hint, price_twd = extract_price_hint(combined)
    # Detect BUG by unusually low price estimate
    is_bug_price = False
    if price_twd:
        if cabin == "business" and 10000 <= price_twd <= 55000:
            is_bug_price = True
            score += 30
        elif cabin == "premium_economy" and 8000 <= price_twd <= 30000:
            is_bug_price = True
            score += 25
        elif cabin == "economy" and 1500 <= price_twd <= 15000 and "歐洲" in matched_regions:
            is_bug_price = True
            score += 30

    is_bug = is_bug_kw or is_bug_price

    # Relevance filter: keep if Taiwan/Asia/Ex-Hub/Europe relevant OR clear BUG/Premium deal with good score
    if not matched_regions and not (is_bug and is_premium):
        return None
    if source.startswith("ptt_") and not (is_bug or is_premium or any(k in low for k in ("情報", "機票", "特價", "促銷", "外站", "bug", "商務", "豪經"))):
        return None
    if score < 35:
        return None

    is_cn, cn_labels = detect_chinese_carrier_in_text(combined)
    cn_badge = f"🇨🇳 陸籍 ({', '.join(cn_labels[:2])})" if is_cn else ""

    return BugAlert(
        alert_id=make_alert_id(source, url, title),
        discovered_at=utc_now_iso(),
        source=source,
        title=title.strip()[:240],
        url=url.strip(),
        cabin=cabin,
        is_bug=is_bug,
        is_premium=is_premium,
        is_chinese_carrier=is_cn,
        cn_badge=cn_badge,
        matched_airports=matched_airports,
        matched_regions=matched_regions,
        price_hint=price_hint,
        price_twd_estimate=price_twd,
        relevance_score=min(100, score),
        summary=BeautifulSoup(summary or "", "html.parser").get_text(" ", strip=True)[:300],
        published_at=published_at,
    )


def parse_rss_content(
    xml_text: str,
    *,
    source_name: str,
    default_cabin: str = "economy",
) -> List[BugAlert]:
    parsed = feedparser.parse(xml_text)
    alerts: List[BugAlert] = []
    for entry in parsed.entries:
        title = getattr(entry, "title", "") or ""
        link = getattr(entry, "link", "") or ""
        summary = getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
        published = getattr(entry, "published", "") or getattr(entry, "updated", "") or ""
        alert = classify_external_item(
            source=source_name,
            title=title,
            url=link,
            summary=summary,
            published_at=published,
            default_cabin=default_cabin,
        )
        if alert is not None:
            alerts.append(alert)
    return alerts


def parse_secretflying_html(
    html: str,
    *,
    source_name: str,
    default_cabin: str = "economy",
) -> List[BugAlert]:
    """Parse Secret Flying deal listing pages (e.g. /error-fares/, /euro-deals/)."""
    soup = BeautifulSoup(html, "html.parser")
    alerts: List[BugAlert] = []
    seen_urls = set()
    for a in soup.select("article h2 a, .entry-title a"):
        title = a.get_text(" ", strip=True)
        href = (a.get("href") or "").strip()
        if not title or not href or href in seen_urls:
            continue
        seen_urls.add(href)
        alert = classify_external_item(
            source=source_name,
            title=title,
            url=href,
            summary="",
            published_at="",
            default_cabin=default_cabin,
        )
        if alert is not None:
            alerts.append(alert)
    return alerts


def _extract_ptt_prev_page_url(html: str, base_url: str = "https://www.ptt.cc") -> Optional[str]:
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.select("div.btn-group-paging a"):
        if "上頁" in a.get_text(strip=True):
            href = (a.get("href") or "").strip()
            if href:
                return href if href.startswith("http") else f"{base_url}{href}"
    return None


def parse_ptt_board_html(
    html: str,
    *,
    source_name: str,
    base_url: str = "https://www.ptt.cc",
) -> List[BugAlert]:
    soup = BeautifulSoup(html, "html.parser")
    alerts: List[BugAlert] = []
    for ent in soup.select("div.r-ent"):
        a = ent.select_one("div.title a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        href = a.get("href") or ""
        url = href if href.startswith("http") else f"{base_url}{href}"
        date_el = ent.select_one("div.meta div.date")
        pub = date_el.get_text(strip=True) if date_el else ""
        alert = classify_external_item(
            source=source_name,
            title=title,
            url=url,
            summary="",
            published_at=pub,
            default_cabin="economy",
        )
        if alert is not None:
            alerts.append(alert)
    return alerts


def run_external_bug_radar(
    sources: Sequence[Dict[str, str]] = DEFAULT_RADAR_SOURCES,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = 15,
    health: Optional[list] = None,
) -> List[BugAlert]:
    """Poll all configured external BUG / Business / PE radar feeds safely."""
    if sources is DEFAULT_RADAR_SOURCES and os.getenv("RADAR_SOURCES_FILE"):
        extra = json.loads(Path(os.environ["RADAR_SOURCES_FILE"]).read_text(encoding="utf-8"))
        if not isinstance(extra, list) or any(not isinstance(x, dict) or x.get("kind") != "rss" or not x.get("name") or urlsplit(x.get("url", "")).scheme != "https" or not urlsplit(x.get("url", "")).hostname for x in extra):
            raise ValueError("Invalid configured RSS sources")
        sources = [*sources, *extra]
    sess = session or requests.Session()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/rss+xml, application/xml, text/html;q=0.9, */*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,zh-TW;q=0.8",
    }
    all_alerts: List[BugAlert] = []
    seen_ids = set()

    for src in sources:
        try:
            cookies = {"over18": "1"} if src["kind"] == "ptt_html" else None
            resp = sess.get(src["url"], headers=headers, cookies=cookies, timeout=timeout)
            resp.raise_for_status()
            text = resp.content.decode("utf-8", "replace")
            if src["kind"] == "ptt_html":
                items = parse_ptt_board_html(text, source_name=src["name"])
                # PTT index.html often has only 1-5 posts right after rolling over to a new page;
                # fetch 1 previous page as well so recent deals are never missed.
                prev_url = _extract_ptt_prev_page_url(text)
                if prev_url:
                    try:
                        prev_resp = sess.get(prev_url, headers=headers, cookies=cookies, timeout=timeout)
                        if prev_resp.status_code == 200:
                            items.extend(
                                parse_ptt_board_html(
                                    prev_resp.content.decode("utf-8", "replace"),
                                    source_name=src["name"],
                                )
                            )
                    except Exception as prev_exc:
                        logger.debug("PTT prev page fetch failed for %s: %s", prev_url, prev_exc)
            elif src["kind"] == "secretflying_html":
                items = parse_secretflying_html(
                    text,
                    source_name=src["name"],
                    default_cabin=src.get("default_cabin", "economy"),
                )
            else:
                items = parse_rss_content(
                    text,
                    source_name=src["name"],
                    default_cabin=src.get("default_cabin", "economy"),
                )
            if health is not None:
                health.append({"source": src["name"], "status": "ok" if items else "empty", "items": len(items)})
            for item in items:
                if item.alert_id not in seen_ids:
                    seen_ids.add(item.alert_id)
                    all_alerts.append(item)
        except Exception as exc:
            if health is not None:
                health.append({"source": src["name"], "status": "failed", "error": type(exc).__name__})
            logger.warning("BUG radar source %s failed: %s", src["name"], type(exc).__name__)

    all_alerts.sort(key=lambda a: (a.is_bug, a.is_premium, a.relevance_score), reverse=True)
    return all_alerts
