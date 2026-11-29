"""Best-effort company PIN-reset email (SMTP env, otherwise log-only)."""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

_log = logging.getLogger("weos.company_mail")


def public_base_url() -> str:
    env = (os.environ.get("WEOS_PUBLIC_BASE_URL") or "").strip()
    if env:
        return env.rstrip("/")
    dom = (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip()
    if not dom:
        return ""
    if not dom.startswith("http://") and not dom.startswith("https://"):
        dom = "https://" + dom
    return dom.rstrip("/")


def send_pin_reset_email(*, to_email: str, company_name: str, reset_url: str) -> bool:
    """Send the PIN reset link. Returns True when SMTP accepted the message."""
    name = (company_name or "CutList company").strip() or "CutList company"
    body = (
        f"Hello {name},\n\n"
        "A 4-digit company login PIN reset was requested for this CutList workspace.\n\n"
        f"Set a new PIN here (link expires in 1 hour):\n{reset_url}\n\n"
        "If you did not ask for this, ignore this email — your current PIN stays the same.\n"
    )
    return send_email(to_email, f"CutList PIN reset — {name}", body)


def smtp_value(name: str) -> str:
    return (os.environ.get(f"SMTP_{name}") or os.environ.get(f"WEOS_SMTP_{name}") or "").strip()


def send_email(to_email: str, subject: str, body: str) -> bool:
    host, user, password = (smtp_value(name) for name in ("HOST", "USER", "PASS"))
    from_addr = smtp_value("FROM") or user
    if not host or not from_addr:
        _log.warning("Email delivery unavailable: SMTP is not configured.")
        return False
    try:
        port = int(smtp_value("PORT") or "587")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to_email
        msg.set_content(body)
        context = ssl.create_default_context()
        connection = (smtplib.SMTP_SSL(host, port, timeout=12, context=context)
                      if port == 465 else smtplib.SMTP(host, port, timeout=12))
        with connection as smtp:
            if port != 465:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            if user and password:
                smtp.login(user, password)
            smtp.send_message(msg)
        return True
    except (OSError, ValueError, smtplib.SMTPException) as exc:
        _log.warning("SMTP delivery failed (%s).", type(exc).__name__)
        return False
