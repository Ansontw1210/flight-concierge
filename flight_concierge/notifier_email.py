"""Clean UTF-8 HTML + Plain-Text Email Digest Notifier.

Fixes every issue in RomeWatch/mail_report.py:
- Cross-platform: reads SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_TO from .env / GitHub Secrets
- Zero Windows-only `win32cred` dependency, zero blocking GUI `tkinter`/`MessageBox`
- Clean UTF-8 Traditional Chinese HTML + plaintext multipart email (zero mojibake!)
- Prominent Chinese-carrier (`🇨🇳 陸籍`), LCC baggage, cabin, Ex-Hub, and BUG badges
- Supports Gmail SSL (port 465) with automatic fallback to STARTTLS (port 587)
"""

from __future__ import annotations

import html
import logging
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage
from typing import Dict, Optional, Sequence

from .models import (
    BugAlert,
    CABIN_LABELS_ZH,
    FareOffer,
    STRATEGY_LABELS_ZH,
    TRACK_LABELS_ZH,
)

logger = logging.getLogger(__name__)


def build_digest_email(
    *,
    sender: str,
    recipients: Sequence[str],
    offers: Sequence[FareOffer],
    bug_alerts: Sequence[BugAlert] = (),
    quota_summary: Optional[Dict[str, int]] = None,
    dashboard_url: str = "",
    report_date: Optional[str] = None,
) -> EmailMessage:
    """Build a multipart (text/plain + text/html) UTF-8 EmailMessage."""
    day_str = report_date or date.today().isoformat()
    deals = [o for o in offers if o.is_deal]
    bugs = [o for o in offers if o.is_bug_candidate]
    cn_count = sum(1 for o in offers if o.is_chinese_carrier or o.transits_mainland_china)
    prem_offers = [o for o in offers if o.cabin in ("business", "premium_economy", "first")]

    subject_parts = []
    if bugs or any(a.is_bug for a in bug_alerts):
        subject_parts.append("🔥【BUG/異常低價】")
    if deals:
        subject_parts.append(f"【{len(deals)} 筆達標】")
    subject = f"{''.join(subject_parts)}機票管家日報｜{day_str}｜{len(offers)} 筆報價"
    positive_prices = [o.effective_price_twd for o in offers if o.effective_price_twd > 0]
    if positive_prices:
        lowest = min(positive_prices)
        subject += f"｜最低 NT${lowest:,}"

    # ---- Plain-text fallback ----
    txt_lines = [
        f"機票管家每日報表｜{day_str}（出發範圍：2027-03-01 起全範圍）",
        f"總報價：{len(offers)} 筆｜達標：{len(deals)} 筆｜商務/豪經：{len(prem_offers)} 筆｜陸籍標示：{cn_count} 筆｜外部 BUG/商務雷達：{len(bug_alerts)} 則",
    ]
    if quota_summary:
        txt_lines.append(
            f"SerpAPI 本月用量：{quota_summary.get('monthly_used', 0)}/{quota_summary.get('monthly_limit', 250)}（剩餘 {quota_summary.get('monthly_remaining', 0)}）"
        )
    if dashboard_url:
        txt_lines.append(f"互動網頁看板：{dashboard_url}")
    txt_lines.append("")

    if bug_alerts:
        txt_lines.append("=== 🔥 BUG / 商務艙 / 豪經艙雷達 ===")
        for a in bug_alerts[:10]:
            cn_txt = f" [{a.cn_badge}]" if a.cn_badge else ""
            txt_lines.append(f"- [{CABIN_LABELS_ZH.get(a.cabin, a.cabin)}]{cn_txt} {a.title} ({a.source})")
            if a.url:
                txt_lines.append(f"  {a.url}")
        txt_lines.append("")

    txt_lines.append("=== ✈️ 精選票價 ===")
    for o in offers[:25]:
        cn_txt = f" [{o.cn_badge}]" if o.cn_badge else ""
        tag = "🔥BUG " if o.is_bug_candidate else ("★達標 " if o.is_deal else "")
        txt_lines.append(
            f"{tag}{o.depart_date}~{o.return_date} {o.outbound_route}/{o.inbound_route} "
            f"[{CABIN_LABELS_ZH.get(o.cabin, o.cabin)}|{STRATEGY_LABELS_ZH.get(o.strategy, o.strategy)}]{cn_txt} "
            f"NT${o.effective_price_twd:,} ({'/'.join(o.airlines[:2]) or '待確認'})"
        )
        if o.notes:
            txt_lines.append(f"  備註：{o.notes}")
        if o.booking_url:
            txt_lines.append(f"  訂票：{o.booking_url}")

    # ---- HTML Body ----
    esc = html.escape

    def _badge_html(text: str, bg: str, fg: str = "#ffffff") -> str:
        return (
            f'<span style="display:inline-block;padding:2px 7px;border-radius:10px;'
            f'font-size:11px;font-weight:600;background:{bg};color:{fg};margin-right:4px;">'
            f"{esc(text)}</span>"
        )

    bug_rows_html = []
    for a in bug_alerts[:12]:
        badges = _badge_html(CABIN_LABELS_ZH.get(a.cabin, a.cabin), "#8e44ad" if a.is_premium else "#34495e")
        if a.is_bug:
            badges = _badge_html("🔥 BUG", "#c0392b") + badges
        if a.cn_badge:
            badges += _badge_html(a.cn_badge, "#d35400")
        link_html = (
            f'<a href="{esc(a.url)}" style="color:#1a73e8;text-decoration:none;font-weight:600;">{esc(a.title)}</a>'
            if a.url
            else esc(a.title)
        )
        bug_rows_html.append(
            f'<li style="margin-bottom:10px;line-height:1.5;">{badges} {link_html}'
            f'<div style="font-size:12px;color:#555;">來源：{esc(a.source)} ｜ 價格線索：{esc(a.price_hint or "請見內文")}</div></li>'
        )

    offer_rows_html = []
    for o in offers[:35]:
        row_bg = "#fff5f5" if o.is_bug_candidate else ("#f0fff4" if o.is_deal else "#ffffff")
        badges = _badge_html(CABIN_LABELS_ZH.get(o.cabin, o.cabin), "#b7791f" if o.cabin == "business" else ("#6b46c1" if o.cabin == "premium_economy" else "#2b6cb0"))
        badges += _badge_html(TRACK_LABELS_ZH.get(o.track, o.track), "#4a5568")
        if o.is_chinese_carrier or o.transits_mainland_china:
            badges += _badge_html(o.cn_badge or "🇨🇳 陸籍航空", "#c53030")
        if o.is_lcc:
            badges += _badge_html(f"廉航 +行李 NT${o.baggage_estimate_twd:,}", "#dd6b20")
        if o.is_bug_candidate:
            badges = _badge_html("🔥 BUG候選", "#e53e3e") + badges
        elif o.is_deal:
            badges = _badge_html("★ 達入手價", "#2f855a") + badges

        price_sub = ""
        if o.positioning_cost_twd > 0:
            price_sub = f'<div style="font-size:11px;color:#666;">主票 NT${o.price_twd:,} + 接駁 NT${o.positioning_cost_twd:,}</div>'
        elif o.baggage_estimate_twd > 0:
            price_sub = f'<div style="font-size:11px;color:#666;">裸票 NT${o.price_twd:,} + 行李估算</div>'

        btn_html = (
            f'<a href="{esc(o.booking_url)}" style="display:inline-block;padding:5px 10px;'
            f'background:#1a73e8;color:#fff;border-radius:5px;text-decoration:none;font-size:12px;">前往訂票</a>'
            if o.booking_url
            else "-"
        )
        note_html = f'<div style="font-size:11px;color:#555;margin-top:3px;">{esc(o.notes)}</div>' if o.notes else ""
        anomaly_html = f'<div style="font-size:11px;color:#c53030;font-weight:600;">{esc(o.anomaly_reason)}</div>' if o.anomaly_reason else ""

        offer_rows_html.append(
            f"""
            <tr style="background:{row_bg};border-bottom:1px solid #e2e8f0;">
              <td style="padding:10px 8px;vertical-align:top;">
                <div style="font-weight:700;color:#1a202c;">{esc(o.outbound_route)} / {esc(o.inbound_route)}</div>
                <div style="font-size:12px;color:#4a5568;">{esc(STRATEGY_LABELS_ZH.get(o.strategy, o.strategy))}</div>
                <div style="margin-top:4px;">{badges}</div>
                {note_html}{anomaly_html}
              </td>
              <td style="padding:10px 8px;vertical-align:top;font-size:12px;white-space:nowrap;">
                {esc(o.depart_date)}<br>~ {esc(o.return_date or '單程')}<br>({o.trip_days} 天)
              </td>
              <td style="padding:10px 8px;vertical-align:top;font-size:12px;">
                {esc(' / '.join(o.airlines[:2]) or '待確認')}
                {f'<br><span style="color:#718096;">轉機: {esc(", ".join(o.layover_airports))}</span>' if o.layover_airports else ''}
              </td>
              <td style="padding:10px 8px;vertical-align:top;text-align:right;white-space:nowrap;">
                <div style="font-size:15px;font-weight:700;color:#1a202c;">NT${o.effective_price_twd:,}</div>
                {price_sub}
              </td>
              <td style="padding:10px 8px;vertical-align:top;text-align:center;">{btn_html}</td>
            </tr>
            """
        )

    quota_html = ""
    if quota_summary:
        quota_html = (
            f'<div style="font-size:12px;color:#cbd5e0;margin-top:6px;">'
            f'SerpAPI 本月額度：{quota_summary.get("monthly_used", 0)} / {quota_summary.get("monthly_limit", 250)} '
            f'（剩餘 {quota_summary.get("monthly_remaining", 0)} 次）</div>'
        )

    dash_btn = (
        f'<a href="{esc(dashboard_url)}" style="display:inline-block;margin-top:10px;padding:8px 16px;'
        f'background:#38b2ac;color:#fff;border-radius:6px;text-decoration:none;font-weight:600;">開啟 24/7 互動網頁看板 →</a>'
        if dashboard_url
        else ""
    )

    bug_section = ""
    if bug_rows_html:
        bug_section = f"""
        <div style="margin:20px 0;padding:16px;background:#fffaf0;border-left:4px solid #dd6b20;border-radius:6px;">
          <h2 style="margin:0 0 10px 0;font-size:16px;color:#9c4221;">🔥 外部 BUG / 商務艙 / 豪經艙雷達（{len(bug_alerts)} 則）</h2>
          <ul style="margin:0;padding-left:18px;">{''.join(bug_rows_html)}</ul>
        </div>
        """

    html_body = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head><meta charset="utf-8"><title>{esc(subject)}</title></head>
<body style="margin:0;padding:0;background:#f7fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft JhengHei',sans-serif;color:#1a202c;">
  <div style="max-width:860px;margin:20px auto;background:#ffffff;border-radius:10px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.08);">
    <div style="background:linear-gradient(135deg,#1a365d,#2b6cb0);color:#ffffff;padding:22px 24px;">
      <h1 style="margin:0;font-size:20px;">✈️ 機票管家每日掃描日報｜{esc(day_str)}</h1>
      <div style="font-size:13px;color:#e2e8f0;margin-top:6px;">
        出發範圍：2027-03-01 起（涵蓋 0–6 個月 & 6–11 個月全範圍）｜陸籍航空已清楚標示 🇨🇳
      </div>
      {quota_html}
      {dash_btn}
    </div>
    <div style="padding:18px 24px;">
      <table style="width:100%;border-collapse:collapse;margin-bottom:16px;">
        <tr>
          <td style="padding:10px;background:#edf2f7;border-radius:6px;text-align:center;">
            <div style="font-size:11px;color:#4a5568;">有效報價</div>
            <div style="font-size:20px;font-weight:700;">{len(offers)}</div>
          </td>
          <td style="width:10px;"></td>
          <td style="padding:10px;background:#f0fff4;border-radius:6px;text-align:center;">
            <div style="font-size:11px;color:#2f855a;">達入手價</div>
            <div style="font-size:20px;font-weight:700;color:#2f855a;">{len(deals)}</div>
          </td>
          <td style="width:10px;"></td>
          <td style="padding:10px;background:#faf5ff;border-radius:6px;text-align:center;">
            <div style="font-size:11px;color:#6b46c1;">商務 / 豪經</div>
            <div style="font-size:20px;font-weight:700;color:#6b46c1;">{len(prem_offers)}</div>
          </td>
          <td style="width:10px;"></td>
          <td style="padding:10px;background:#fff5f5;border-radius:6px;text-align:center;">
            <div style="font-size:11px;color:#c53030;">🇨🇳 陸籍標示</div>
            <div style="font-size:20px;font-weight:700;color:#c53030;">{cn_count}</div>
          </td>
        </tr>
      </table>

      {bug_section}

      <h2 style="font-size:16px;margin:16px 0 10px 0;color:#2d3748;">✈️ 各策略最新精選票價（依有效總價排序）</h2>
      <table style="width:100%;border-collapse:collapse;font-size:13px;">
        <thead>
          <tr style="background:#edf2f7;text-align:left;color:#4a5568;font-size:12px;">
            <th style="padding:8px;">航線 / 策略 / 標籤</th>
            <th style="padding:8px;">日期</th>
            <th style="padding:8px;">航空 / 轉機</th>
            <th style="padding:8px;text-align:right;">有效總價</th>
            <th style="padding:8px;text-align:center;">連結</th>
          </tr>
        </thead>
        <tbody>
          {''.join(offer_rows_html) if offer_rows_html else '<tr><td colspan="5" style="padding:16px;text-align:center;color:#718096;">本次掃描尚無新報價，請確認配額與搜尋日誌。</td></tr>'}
        </tbody>
      </table>

      <div style="margin-top:20px;padding:12px;background:#f7fafc;border-radius:6px;font-size:11px;color:#718096;line-height:1.6;">
        提醒：1. 標示 <strong>🇨🇳 陸籍航空 / 中國轉機</strong> 之行程請務必備妥有效台胞證。
        2. 標示 <strong>廉航</strong> 之價格已加計約略託運行李估算，實際行李費以官網為準。
        3. 外站與分票行程存在延誤無保護風險，BR/CI/JX 4段票第一段須實際搭乘且棄程須留意行李直掛規定。
      </div>
    </div>
  </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg.set_content("\n".join(txt_lines), subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")
    return msg


class EmailNotifier:
    """Cross-platform SMTP email dispatcher (works on GitHub Actions Linux & Windows)."""

    def __init__(
        self,
        *,
        host: str = "smtp.gmail.com",
        port: int = 465,
        user: str = "",
        password: str = "",
        recipients: Sequence[str] = (),
        timeout: int = 25,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.user = user.strip()
        self.password = "".join((password or "").split())
        self.recipients = [r.strip() for r in recipients if r.strip()]
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.user and self.password and self.recipients)

    def send_message(self, message: EmailMessage) -> bool:
        if not self.enabled:
            logger.info("SMTP credentials not configured; skipping email digest.")
            return False

        ports_to_try = [self.port]
        if self.host == "smtp.gmail.com" and self.port == 465:
            ports_to_try.append(587)

        context = ssl.create_default_context()
        last_error: Optional[Exception] = None

        for port in ports_to_try:
            client = None
            try:
                if port == 465:
                    client = smtplib.SMTP_SSL(self.host, port, context=context, timeout=self.timeout)
                else:
                    client = smtplib.SMTP(self.host, port, timeout=self.timeout)
                    client.ehlo()
                    client.starttls(context=context)
                client.ehlo()
                client.login(self.user, self.password)
                client.send_message(message)
                logger.info("Email digest sent via %s:%d to %s", self.host, port, self.recipients)
                return True
            except smtplib.SMTPAuthenticationError as exc:
                logger.error("SMTP authentication failed on %s:%d (%s)", self.host, port, exc)
                raise RuntimeError(
                    f"SMTP 驗證失敗（{self.host}:{port}），請確認已啟用兩步驟驗證並使用 16 碼 Gmail 應用程式密碼。"
                ) from exc
            except OSError as exc:
                last_error = exc
                logger.warning("SMTP connection failed on %s:%d: %s", self.host, port, exc)
                continue
            finally:
                if client is not None:
                    try:
                        client.quit()
                    except Exception:
                        pass

        if last_error:
            raise RuntimeError(f"無法連線至 SMTP 伺服器 {self.host}: {last_error}") from last_error
        return False

    def send_digest(
        self,
        *,
        offers: Sequence[FareOffer],
        bug_alerts: Sequence[BugAlert] = (),
        quota_summary: Optional[Dict[str, int]] = None,
        dashboard_url: str = "",
    ) -> bool:
        if not self.enabled:
            return False
        msg = build_digest_email(
            sender=self.user,
            recipients=self.recipients,
            offers=offers,
            bug_alerts=bug_alerts,
            quota_summary=quota_summary,
            dashboard_url=dashboard_url,
        )
        return self.send_message(msg)
