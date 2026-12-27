"""Tests for 24/7 external BUG & Business / Premium Economy radar."""

from flight_concierge.bug_radar import (
    detect_cabin,
    extract_price_hint,
    parse_ptt_board_html,
    parse_rss_content,
)
from flight_concierge.db import FlightDatabase


SAMPLE_FT740_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>FlyerTalk Premium Fare Deals</title>
  <item>
    <title>TPE-FCO Business Class Error Fare on Air China via PEK $1,150 RT</title>
    <link>https://www.flyertalk.com/forum/premium-fare-deals/111111.html</link>
    <description>Lie-flat Business Class round-trip from Taipei to Rome via Beijing.</description>
    <pubDate>Sun, 27 Dec 2026 10:00:00 GMT</pubDate>
  </item>
  <item>
    <title>HKG-CDG Premium Economy China Airlines NT$24,500</title>
    <link>https://www.flyertalk.com/forum/premium-fare-deals/222222.html</link>
    <description>Great PE deal from Hong Kong to Paris on China Airlines via Taipei.</description>
  </item>
  <item>
    <title>BOS-MIA domestic weekend trip $180</title>
    <link>https://www.flyertalk.com/forum/premium-fare-deals/333333.html</link>
    <description>US domestic only.</description>
  </item>
</channel></rss>
"""

SAMPLE_PTT_HTML = """<html><body>
  <div class="r-ent">
    <div class="title"><a href="/bbs/Aviation/M.1735.A.001.html">[情報] 長榮香港外站商務艙飛米蘭 BUG票 NT$45,000</a></div>
    <div class="meta"><div class="date">12/27</div></div>
  </div>
  <div class="r-ent">
    <div class="title"><a href="/bbs/Aviation/M.1735.A.002.html">[閒聊] 今天機場餐盒不錯吃</a></div>
    <div class="meta"><div class="date">12/27</div></div>
  </div>
</body></html>"""


def test_cabin_and_price_extraction():
    assert detect_cabin("TPE-CDG Business Class J fare") == "business"
    assert detect_cabin("長榮豪經艙促銷 TPE-VIE") == "premium_economy"
    assert detect_cabin("First Class mistake fare") == "first"
    assert detect_cabin("TPE-NRT economy sale") == "economy"

    hint, twd = extract_price_hint("Only $1,150 RT!")
    assert "$1,150" in hint and twd == int(round(1150 * 32.5))

    hint2, twd2 = extract_price_hint("NT$24,500 來回")
    assert "24,500" in hint2 and twd2 == 24500


def test_parse_rss_flyertalk_740_tags_cn_and_excludes_irrelevant():
    alerts = parse_rss_content(SAMPLE_FT740_RSS, source_name="flyertalk_740", default_cabin="business")
    assert len(alerts) == 2

    a_cn = next(a for a in alerts if "Air China" in a.title)
    assert a_cn.cabin == "business"
    assert a_cn.is_bug is True
    assert a_cn.is_premium is True
    assert a_cn.is_chinese_carrier is True
    assert "陸籍" in a_cn.cn_badge
    assert "TPE" in a_cn.matched_airports and "FCO" in a_cn.matched_airports

    a_ci = next(a for a in alerts if "China Airlines" in a.title)
    assert a_ci.cabin == "premium_economy"
    assert a_ci.is_chinese_carrier is False
    assert a_ci.cn_badge == ""


def test_parse_ptt_and_db_dedup(tmp_path):
    alerts = parse_ptt_board_html(SAMPLE_PTT_HTML, source_name="ptt_aviation")
    assert len(alerts) == 1
    assert alerts[0].cabin == "business"
    assert alerts[0].is_bug is True
    assert alerts[0].url.startswith("https://www.ptt.cc/bbs/Aviation/")

    db = FlightDatabase(tmp_path / "radar.db")
    inserted_1 = db.upsert_bug_alerts(alerts)
    inserted_2 = db.upsert_bug_alerts(alerts)
    assert len(inserted_1) == 1
    assert len(inserted_2) == 0  # Deduplicated!
