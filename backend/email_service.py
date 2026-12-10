"""
Face-to-Pay · Brevo Transactional Email Notification Service
============================================================

Sends transactional HTML emails via Brevo's v3 REST API
(``POST https://api.brevo.com/v3/smtp/email``) for:
  - Account opening & biometric consent confirmation
  - Wallet top-ups (Add Money) with updated balance
  - P2P Face-to-Pay transfers (both payer debit & recipient credit) with remaining balance
  - Important security alerts (new sign-in, PIN lockout, risk-blocked transfer, GDPR consent erasure)

Environment variables:
  BREVO_API_KEY       – Brevo v3 API key (xkeysib-...)
  BREVO_SENDER_EMAIL  – Verified sender address in Brevo
  BREVO_SENDER_NAME   – Sender display name (default: "Face-to-Pay")
  EMAIL_ENABLED       – Optional "true"/"false" toggle (defaults to true when key + sender set)
"""

from __future__ import annotations

import html
import logging
import os
import smtplib
from datetime import datetime, timezone
from decimal import Decimal
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

BREVO_EMAIL_ENDPOINT = "https://api.brevo.com/v3/smtp/email"


def _load_env_setting(name: str, default: str = "") -> str:
    val = os.getenv(name, "").strip()
    if not val:
        try:
            from backend.database import _load_dotenv
            _load_dotenv()
            val = os.getenv(name, "").strip()
        except Exception:  # noqa: BLE001
            val = ""
    return val or default


def is_email_configured() -> bool:
    enabled = _load_env_setting("EMAIL_ENABLED", "true").lower()
    if enabled in ("0", "false", "no", "off"):
        return False
    sender = _load_env_setting("BREVO_SENDER_EMAIL")
    if not sender:
        return False
    api_key = _load_env_setting("BREVO_API_KEY")
    smtp_login = _load_env_setting("BREVO_SMTP_LOGIN")
    smtp_key = _load_env_setting("BREVO_SMTP_KEY")
    has_api = bool(api_key and "replace-with" not in api_key)
    has_smtp = bool(smtp_login and smtp_key and "replace-with" not in smtp_key)
    return has_api or has_smtp


def _format_inr(amount: Decimal | float | str) -> str:
    num = Decimal(str(amount or "0"))
    return f"₹{num:,.2f}"


def _format_utc(dt: Optional[datetime] = None) -> str:
    target = dt or datetime.now(tz=timezone.utc)
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    return target.strftime("%d %b %Y, %H:%M UTC")


def _render_email_html(
    *,
    badge_text: str,
    badge_bg: str,
    badge_fg: str,
    title: str,
    subtitle: str,
    highlight_label: str,
    highlight_value: str,
    rows: List[tuple[str, str]],
    footer_note: str,
) -> str:
    esc = html.escape
    row_html = "".join(
        f"""
        <tr>
          <td style="padding:10px 0;border-bottom:1px solid #2e3033;color:#c4c7c5;font-size:13px;">{esc(k)}</td>
          <td style="padding:10px 0;border-bottom:1px solid #2e3033;color:#e3e3e3;font-size:13px;font-weight:600;text-align:right;">{esc(v)}</td>
        </tr>
        """
        for k, v in rows
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>{esc(title)}</title></head>
<body style="margin:0;padding:24px;background-color:#131314;font-family:'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#e3e3e3;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;margin:0 auto;background-color:#1e1f20;border:1px solid #444746;border-radius:20px;overflow:hidden;">
    <tr>
      <td style="padding:28px 28px 18px 28px;">
        <div style="font-size:14px;font-weight:700;color:#a8c7fa;letter-spacing:0.2px;">Face-to-Pay</div>
        <div style="margin-top:14px;display:inline-block;padding:6px 12px;border-radius:999px;background-color:{badge_bg};color:{badge_fg};font-size:12px;font-weight:600;">
          {esc(badge_text)}
        </div>
        <h1 style="margin:14px 0 6px 0;font-size:22px;line-height:28px;color:#e3e3e3;">{esc(title)}</h1>
        <p style="margin:0;font-size:14px;line-height:20px;color:#c4c7c5;">{esc(subtitle)}</p>
      </td>
    </tr>
    <tr>
      <td style="padding:0 28px 20px 28px;">
        <div style="background-color:#282a2c;border:1px solid #444746;border-radius:14px;padding:18px;text-align:center;">
          <div style="font-size:12px;color:#c4c7c5;text-transform:uppercase;letter-spacing:0.5px;">{esc(highlight_label)}</div>
          <div style="margin-top:6px;font-size:28px;font-weight:700;color:#ffffff;">{esc(highlight_value)}</div>
        </div>
      </td>
    </tr>
    <tr>
      <td style="padding:0 28px 22px 28px;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
          {row_html}
        </table>
      </td>
    </tr>
    <tr>
      <td style="padding:16px 28px 26px 28px;background-color:#18191a;border-top:1px solid #2e3033;">
        <p style="margin:0;font-size:12px;line-height:18px;color:#8e918f;">{esc(footer_note)}</p>
      </td>
    </tr>
  </table>
</body>
</html>"""


def _send_via_smtp(
    *,
    sender_name: str,
    sender_email: str,
    to_email: str,
    to_name: str,
    subject: str,
    html_content: str,
    text_content: str,
) -> bool:
    host = _load_env_setting("BREVO_SMTP_HOST", "smtp-relay.brevo.com")
    port = int(_load_env_setting("BREVO_SMTP_PORT", "587"))
    login = _load_env_setting("BREVO_SMTP_LOGIN")
    smtp_key = _load_env_setting("BREVO_SMTP_KEY")
    if not (login and smtp_key):
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{sender_email}>"
    msg["To"] = f"{to_name} <{to_email}>" if to_name else to_email
    msg.set_content(text_content)
    msg.add_alternative(html_content, subtype="html")

    with smtplib.SMTP(host, port, timeout=12) as server:
        server.starttls()
        server.login(login, smtp_key)
        server.send_message(msg)
    logger.info("Brevo SMTP email sent: to=%s subject=%r", to_email, subject)
    return True


def send_brevo_email(
    *,
    to_email: Optional[str],
    to_name: str,
    subject: str,
    html_content: str,
    text_content: str,
    tags: Optional[List[str]] = None,
) -> bool:
    """Send a transactional email via Brevo v3 REST API with SMTP relay fallback.

    Returns ``True`` if delivered, ``False`` if skipped or failed.
    Never raises so background tasks cannot crash payment requests.
    """
    if not to_email:
        return False

    if not is_email_configured():
        logger.info(
            "Brevo email skipped (credentials not configured): to=%s subject=%r",
            to_email,
            subject,
        )
        return False

    api_key = _load_env_setting("BREVO_API_KEY")
    sender_email = _load_env_setting("BREVO_SENDER_EMAIL")
    sender_name = _load_env_setting("BREVO_SENDER_NAME", "FACE2PAY")

    if api_key and "replace-with" not in api_key:
        payload: Dict[str, Any] = {
            "sender": {"name": sender_name, "email": sender_email},
            "to": [{"email": to_email, "name": to_name or to_email}],
            "subject": subject,
            "htmlContent": html_content,
            "textContent": text_content,
        }
        if tags:
            payload["tags"] = tags

        try:
            resp = httpx.post(
                BREVO_EMAIL_ENDPOINT,
                headers={
                    "api-key": api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=payload,
                timeout=10.0,
            )
            if 200 <= resp.status_code < 300:
                logger.info("Brevo API email sent: to=%s subject=%r status=%s", to_email, subject, resp.status_code)
                return True
            logger.warning(
                "Brevo email API error: status=%s body=%s to=%s subject=%r",
                resp.status_code,
                resp.text[:300],
                to_email,
                subject,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Brevo API request failed, trying SMTP fallback: %s", exc)

    try:
        return _send_via_smtp(
            sender_name=sender_name,
            sender_email=sender_email,
            to_email=to_email,
            to_name=to_name or to_email,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Brevo SMTP send failed: %s (to=%s subject=%r)", exc, to_email, subject)
        return False


# ────────────────────────────────────────────────────────────
# Domain-specific notification builders
# ────────────────────────────────────────────────────────────

def send_account_opened_email(
    *,
    to_email: Optional[str],
    full_name: str,
    handle: str,
    masked_id: str,
    opening_balance: Decimal,
    created_at: Optional[datetime] = None,
) -> bool:
    bal_str = _format_inr(opening_balance)
    when = _format_utc(created_at)
    subject = "Welcome to Face-to-Pay — Your Biometric Account is Active"
    html_body = _render_email_html(
        badge_text="Account Opened & Biometrics Enrolled",
        badge_bg="#0f5223",
        badge_fg="#c4eed0",
        title=f"Welcome, {full_name}",
        subtitle="Your individual Face-to-Pay account, 4-digit PIN protection, and encrypted 512-D facial template are now active.",
        highlight_label="Opening Wallet Balance",
        highlight_value=bal_str,
        rows=[
            ("Account Holder", full_name),
            ("Face-to-Pay Handle", handle),
            ("Wallet ID", masked_id),
            ("Biometric Consent", "Active & Timestamped"),
            ("Opened On", when),
        ],
        footer_note="You can add funds via UPI, Card, or Net Banking in the Money tab, and manage or revoke your biometric consent anytime in Privacy.",
    )
    text_body = (
        f"Welcome to Face-to-Pay, {full_name}!\n"
        f"Handle: {handle} ({masked_id})\n"
        f"Opening Wallet Balance: {bal_str}\n"
        f"Biometric Consent: Active ({when})"
    )
    return send_brevo_email(
        to_email=to_email,
        to_name=full_name,
        subject=subject,
        html_content=html_body,
        text_content=text_body,
        tags=["account-opened"],
    )


def send_topup_email(
    *,
    to_email: Optional[str],
    full_name: str,
    amount: Decimal,
    balance_after: Decimal,
    method_label: str,
    txn_id: str,
    created_at: Optional[datetime] = None,
) -> bool:
    amt_str = _format_inr(amount)
    bal_str = _format_inr(balance_after)
    when = _format_utc(created_at)
    subject = f"Face-to-Pay: {amt_str} added to your wallet (Balance: {bal_str})"
    html_body = _render_email_html(
        badge_text="Wallet Credited",
        badge_bg="#0f5223",
        badge_fg="#c4eed0",
        title=f"+{amt_str} Added",
        subtitle="Your wallet top-up was processed and credited to your Face-to-Pay balance.",
        highlight_label="Remaining Wallet Balance",
        highlight_value=bal_str,
        rows=[
            ("Credited Amount", f"+{amt_str}"),
            ("Funding Source", method_label),
            ("Transaction ID", txn_id),
            ("Date & Time", when),
        ],
        footer_note="If you did not authorize this top-up, please sign out and review your audit trail in the Privacy tab immediately.",
    )
    text_body = (
        f"Hi {full_name}, +{amt_str} was added to your Face-to-Pay wallet via {method_label}.\n"
        f"Remaining Wallet Balance: {bal_str}\nTransaction ID: {txn_id}\nTime: {when}"
    )
    return send_brevo_email(
        to_email=to_email,
        to_name=full_name,
        subject=subject,
        html_content=html_body,
        text_content=text_body,
        tags=["wallet-topup"],
    )


def send_transfer_debit_email(
    *,
    to_email: Optional[str],
    sender_name: str,
    recipient_name: str,
    recipient_handle: str,
    amount: Decimal,
    remaining_balance: Decimal,
    txn_id: str,
    risk_warnings: Optional[List[str]] = None,
    created_at: Optional[datetime] = None,
) -> bool:
    amt_str = _format_inr(amount)
    bal_str = _format_inr(remaining_balance)
    when = _format_utc(created_at)
    subject = f"Face-to-Pay Debit Alert: {amt_str} sent to {recipient_name} (Remaining: {bal_str})"
    rows: List[tuple[str, str]] = [
        ("Amount Sent", f"-{amt_str}"),
        ("Paid To", f"{recipient_name} ({recipient_handle})"),
        ("Remaining Balance", bal_str),
        ("Verification", "Live Face Scan + 4-Digit PIN + Risk Engine"),
        ("Transaction ID", txn_id),
        ("Date & Time", when),
    ]
    if risk_warnings:
        rows.append(("Risk Advisory", "; ".join(risk_warnings)))

    html_body = _render_email_html(
        badge_text="Payment Sent",
        badge_bg="#004a77",
        badge_fg="#c2e7ff",
        title=f"{amt_str} Paid to {recipient_name}",
        subtitle="Your biometric payment has been completed and settled on the atomic ledger.",
        highlight_label="Remaining Wallet Balance",
        highlight_value=bal_str,
        rows=rows,
        footer_note="Security note: Every payment requires a single-use live face scan token and your personal 4-digit PIN.",
    )
    text_body = (
        f"Hi {sender_name}, you sent {amt_str} to {recipient_name} ({recipient_handle}).\n"
        f"Remaining Balance: {bal_str}\nTransaction ID: {txn_id}\nTime: {when}"
    )
    return send_brevo_email(
        to_email=to_email,
        to_name=sender_name,
        subject=subject,
        html_content=html_body,
        text_content=text_body,
        tags=["transfer-debit"],
    )


def send_transfer_credit_email(
    *,
    to_email: Optional[str],
    recipient_name: str,
    sender_name: str,
    sender_handle: str,
    amount: Decimal,
    remaining_balance: Decimal,
    txn_id: str,
    created_at: Optional[datetime] = None,
) -> bool:
    amt_str = _format_inr(amount)
    bal_str = _format_inr(remaining_balance)
    when = _format_utc(created_at)
    subject = f"Face-to-Pay Credit Alert: {amt_str} received from {sender_name} (Balance: {bal_str})"
    html_body = _render_email_html(
        badge_text="Payment Received",
        badge_bg="#0f5223",
        badge_fg="#c4eed0",
        title=f"+{amt_str} Received",
        subtitle=f"{sender_name} verified your face and transferred funds to your Face-to-Pay wallet.",
        highlight_label="Updated Wallet Balance",
        highlight_value=bal_str,
        rows=[
            ("Amount Received", f"+{amt_str}"),
            ("Received From", f"{sender_name} ({sender_handle})"),
            ("Remaining Balance", bal_str),
            ("Transaction ID", txn_id),
            ("Date & Time", when),
        ],
        footer_note="Thank you for using Face-to-Pay.",
    )
    text_body = (
        f"Hi {recipient_name}, you received +{amt_str} from {sender_name} ({sender_handle}).\n"
        f"Updated Balance: {bal_str}\nTransaction ID: {txn_id}\nTime: {when}"
    )
    return send_brevo_email(
        to_email=to_email,
        to_name=recipient_name,
        subject=subject,
        html_content=html_body,
        text_content=text_body,
        tags=["transfer-credit"],
    )


def send_security_alert_email(
    *,
    to_email: Optional[str],
    full_name: str,
    alert_title: str,
    alert_subtitle: str,
    badge_text: str,
    highlight_label: str,
    highlight_value: str,
    details: List[tuple[str, str]],
    is_critical: bool = False,
) -> bool:
    badge_bg = "#601410" if is_critical else "#3b2500"
    badge_fg = "#f2b8b5" if is_critical else "#fcd34d"
    html_body = _render_email_html(
        badge_text=badge_text,
        badge_bg=badge_bg,
        badge_fg=badge_fg,
        title=alert_title,
        subtitle=alert_subtitle,
        highlight_label=highlight_label,
        highlight_value=highlight_value,
        rows=details,
        footer_note="If you did not trigger this activity, review your security audit trail in the Privacy tab immediately.",
    )
    text_body = (
        f"Face-to-Pay Security Alert for {full_name}: {alert_title}\n"
        f"{alert_subtitle}\n"
        + "\n".join(f"{k}: {v}" for k, v in details)
    )
    return send_brevo_email(
        to_email=to_email,
        to_name=full_name,
        subject=f"Face-to-Pay Security Alert: {alert_title}",
        html_content=html_body,
        text_content=text_body,
        tags=["security-alert"],
    )
