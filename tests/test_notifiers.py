"""Tests for Discord Webhook (rate limits & batching) and UTF-8 HTML Email notifier."""

import smtplib
from unittest.mock import MagicMock, patch
import pytest

from flight_concierge.models import BugAlert, FareOffer
from flight_concierge.notifier_discord import DiscordNotifier, batch_embeds, format_bug_alert_embed
from flight_concierge.notifier_email import EmailNotifier, build_digest_email


def _sample_bug(idx: int = 1, cn: bool = False) -> BugAlert:
    return BugAlert(
        alert_id=f"id_{idx}",
        discovered_at="2026-12-27T10:00:00+00:00",
        source="flyertalk_740",
        title=f"TPE-MXP Business Class Error Fare #{idx} NT$42,000",
        url=f"https://example.com/deal/{idx}",
        cabin="business",
        is_bug=True,
        is_premium=True,
        is_chinese_carrier=cn,
        cn_badge="🇨🇳 陸籍航空" if cn else "",
        matched_airports=["TPE", "MXP"],
        price_hint="NT$42,000",
        price_twd_estimate=42000,
        relevance_score=95,
    )


def _sample_offer(cn: bool = False) -> FareOffer:
    return FareOffer(
        checked_at="2026-12-27T10:00:00+00:00",
        source="serpapi_flights",
        strategy="tpe_europe_rt",
        region="europe",
        origin="TPE",
        destination="FCO",
        depart_date="2027-04-12",
        return_date="2027-04-24",
        trip_days=13,
        outbound_route="TPE-FCO",
        inbound_route="FCO-TPE",
        cabin="economy",
        price_twd=18500 if cn else 23500,
        effective_price_twd=18500 if cn else 23500,
        airlines=["China Eastern"] if cn else ["EVA Air"],
        track="cn_carrier" if cn else "non_cn_1stop",
        is_chinese_carrier=cn,
        transits_mainland_china=cn,
        cn_badge="🇨🇳 陸籍航空・中國轉機 (PVG)" if cn else "",
        booking_url="https://www.google.com/travel/flights/search?tfs=abc",
        is_deal=True,
    )


def test_discord_embed_batching_respects_10_embed_limit():
    embeds = [format_bug_alert_embed(_sample_bug(i, cn=(i % 2 == 0))) for i in range(15)]
    batches = batch_embeds(embeds)
    assert len(batches) == 2
    assert len(batches[0]) == 10
    assert len(batches[1]) == 5


def test_discord_handles_429_retry_after_and_proactive_rate_limit():
    sess = MagicMock()
    resp_429 = MagicMock(status_code=429, headers={})
    resp_429.json.return_value = {"retry_after": 0.5}
    resp_ok = MagicMock(
        status_code=204,
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "0.3"},
    )
    sess.post.side_effect = [resp_429, resp_ok]

    slept = []
    notifier = DiscordNotifier(
        "https://discord.com/api/webhooks/123/abc",
        session=sess,
        sleep_fn=lambda s: slept.append(s),
    )
    sent = notifier.send_bug_alerts([_sample_bug(1, cn=True)], dashboard_url="https://dash.example.com")
    assert sent == 1
    assert sess.post.call_count == 2
    assert len(slept) == 2  # 1 for 429 retry_after, 1 for proactive remaining==0
    sent_payload = sess.post.call_args.kwargs["json"]
    assert "陸籍" in sent_payload["embeds"][0]["description"]


def test_email_digest_renders_clean_utf8_html_and_cn_badges():
    msg = build_digest_email(
        sender="bot@example.com",
        recipients=["user@example.com"],
        offers=[_sample_offer(cn=True), _sample_offer(cn=False)],
        bug_alerts=[_sample_bug(1, cn=True)],
        quota_summary={"monthly_used": 12, "monthly_limit": 250, "monthly_remaining": 238},
        dashboard_url="https://dash.example.com",
        report_date="2026-12-27",
    )
    assert "機票管家日報" in msg["Subject"]
    assert "BUG" in msg["Subject"]
    assert "???" not in msg["Subject"]

    plain_part = msg.get_body(preferencelist=("plain",)).get_content()
    html_part = msg.get_body(preferencelist=("html",)).get_content()
    assert "🇨🇳 陸籍航空" in plain_part
    assert "🇨🇳 陸籍航空" in html_part
    assert "2027-04-12" in html_part
    assert "https://dash.example.com" in html_part
    assert "???" not in html_part


def test_email_notifier_falls_back_from_465_to_587_and_raises_clear_auth_error():
    emailer = EmailNotifier(
        host="smtp.gmail.com",
        port=465,
        user="user@gmail.com",
        password="abcd efgh ijkl mnop",
        recipients=["user@gmail.com"],
    )
    assert emailer.password == "abcdefghijklmnop"

    msg = build_digest_email(sender="user@gmail.com", recipients=["user@gmail.com"], offers=[])
    mock_smtp_587 = MagicMock()
    with patch("smtplib.SMTP_SSL", side_effect=OSError("port 465 blocked")), patch(
        "smtplib.SMTP", return_value=mock_smtp_587
    ):
        assert emailer.send_message(msg) is True
        mock_smtp_587.starttls.assert_called_once()
        mock_smtp_587.login.assert_called_once_with("user@gmail.com", "abcdefghijklmnop")
        mock_smtp_587.send_message.assert_called_once_with(msg)

    # Auth failure gives clean Traditional Chinese error (no mojibake!)
    bad_ssl = MagicMock()
    bad_ssl.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    with patch("smtplib.SMTP_SSL", return_value=bad_ssl):
        with pytest.raises(RuntimeError, match="應用程式密碼"):
            emailer.send_message(msg)
