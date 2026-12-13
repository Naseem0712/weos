"""Encrypted SMTP transport and branded transactional messages."""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.headerregistry import Address
from email.utils import make_msgid
from html import escape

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
    return send_email(to_email, "Reset Your CutList PIN | AlluKraft", body, purpose="company-pin-reset")



def send_pin_changed_email(company) -> bool:
    email = str(company.get("email") or "").strip()
    if not email:
        return False
    name = str(company.get("companyName") or "CutList customer").strip()
    return send_email(
        email, "Your CutList PIN was changed",
        f"Hello {name},\n\nThe sign-in PIN for your CutList workspace was changed. "
        "If you did not make this change, contact CutList support immediately.",
        purpose="company-pin-changed",
    )

def smtp_value(name: str) -> str:
    return (os.environ.get(f"SMTP_{name}") or os.environ.get(f"WEOS_SMTP_{name}") or "").strip()



def mail_configured() -> bool:
    return all(smtp_value(name) for name in ("HOST", "USER", "PASS"))

def send_email(to_email: str, subject: str, body: str, *, purpose: str = "transactional", identity: str = "") -> bool:
    host, user, password = (smtp_value(name) for name in ("HOST", "USER", "PASS"))
    from_addr = smtp_value("FROM_EMAIL") or smtp_value("FROM") or user
    from_name = smtp_value("FROM_NAME") or "AlluKraft CutList"
    if not all((host, user, password, from_addr)):
        _log.warning("Email delivery unavailable: SMTP is not configured.")
        return False
    try:
        port = int(smtp_value("PORT") or "587")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = Address(display_name=from_name, addr_spec=from_addr)
        msg["Message-ID"] = make_msgid(domain=from_addr.rsplit("@", 1)[-1])
        msg["To"] = to_email
        footer = "ALLUKRAFT™\nENGINEERED ALUMINIUM SYSTEMS"
        msg.set_content(f"{body}\n\n{footer}")
        paragraphs = "".join(
            f"<p>{escape(paragraph).replace(chr(10), '<br>')}</p>"
            for paragraph in body.strip().split("\n\n")
        )
        msg.add_alternative(
            '<html><body><main style="max-width:540px;margin:auto;padding:24px;font:16px Arial;color:#172d27">'
            f'<h1 style="font-size:21px">AlluKraft CutList</h1>{paragraphs}'
            f'<p style="border-top:1px solid #c6d4cc;padding-top:12px">{escape(footer).replace(chr(10), "<br>")}</p>'
            '</main></body></html>', subtype="html",
        )
        context = ssl.create_default_context()
        implicit_tls = port == 465 or smtp_value("SECURE").lower() in {"true", "1", "yes"}
        connection = (smtplib.SMTP_SSL(host, port, timeout=12, context=context)
                      if implicit_tls else smtplib.SMTP(host, port, timeout=12))
        with connection as smtp:
            if not implicit_tls:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            smtp.login(user, password)
            smtp.send_message(msg)
        _log.info("SMTP accepted purpose=%s identity=%s message_id=%s", purpose, identity, msg["Message-ID"])
        return True
    except (OSError, ValueError, smtplib.SMTPException) as exc:
        _log.warning("SMTP failed purpose=%s identity=%s error=%s", purpose, identity, type(exc).__name__)
        return False
