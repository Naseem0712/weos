"""HTTPS or encrypted SMTP for CutList transactional email."""

from __future__ import annotations

import json
import re
from base64 import b64encode
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.headerregistry import Address
from email.utils import make_msgid, parseaddr
from html import escape
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_log = logging.getLogger("weos.company_mail")
_unavailable_until = 0.0
_RESEND_URL = "https://api.resend.com/emails"
_MAIL_FOOTER = "ALLUKRAFT™\nENGINEERED ALUMINIUM SYSTEMS"
# A shared public image keeps the header logo out of the attachment list.
_MAIL_LOGO_URL = "https://weos.allukraft.com/static/cutlist-icon-192.png"


def _mail_paragraph_text(paragraph: str) -> str:
    verification = re.fullmatch(
        r"Verify email: (https://weos\.allukraft\.com/signup#verify-email=[A-Za-z0-9_-]{43})",
        paragraph.strip(),
    )
    if verification:
        return (f'<a href="{escape(verification.group(1), quote=True)}" '
                'style="display:inline-block;background:#0a5a48;color:#fff;padding:10px 18px;'
                'border-radius:8px;text-decoration:none;font-weight:bold">Verify email</a>')
    safe = escape(paragraph)
    for label, url in (
        ("How to use CutList", "https://weos.allukraft.com/cutlist/guide"),
        ("CutList login", "https://weos.allukraft.com/login"),
    ):
        safe = safe.replace(f"{label}: {url}", f'<a href="{url}">{label}</a>')
    return safe.replace(chr(10), "<br>")


def _mail_html(subject: str, body: str) -> str:
    mark = (f'<img src="{_MAIL_LOGO_URL}" width="44" height="44" alt="CutList" '
            'style="display:block;border-radius:10px;margin:0 0 12px">')
    paragraphs = "".join(
        ('<p style="margin:0 0 12px"><code style="font-size:24px;padding:6px 12px;background:#eef3f0">'
         + escape(paragraph.strip()) + "</code></p>")
        if re.fullmatch(r"[0-9]{6}", paragraph.strip()) else
        '<p style="margin:0 0 12px">' + _mail_paragraph_text(paragraph) + "</p>"
        for paragraph in body.strip().split("\n\n")
    )
    footer = escape(_MAIL_FOOTER).replace(chr(10), "<br>")
    return ('<!doctype html><html lang="en"><body style="margin:0;background:#eef3f0">'
            '<div style="max-width:530px;margin:20px auto;background:#fff;padding:22px;'
            'border-radius:14px;font:16px/1.5 Arial,sans-serif;color:#172d27">'
            f'{mark}<h1 style="font-size:21px;margin:0 0 15px">{escape(subject)}</h1>'
            f'{paragraphs}<p style="color:#355c4a;border-top:1px solid #d5e1db;padding-top:12px;'
            f'font-size:12px;margin:16px 0 0">{footer}</p></div></body></html>')


def _vendor_label(vendor: str) -> str:
    return re.sub(r'[^\w .&+()/-]', "", str(vendor or ""), flags=re.UNICODE).strip()[:64]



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


def send_pin_reset_email(*, to_email: str, company_name: str, reset_url: str, assisted: bool = False) -> bool:
    """Send the PIN reset link. Returns True when SMTP accepted the message."""
    name = (company_name or "CutList company").strip() or "CutList company"
    intro = ("CutList support requested PIN recovery for your workspace." if assisted else
             "A company PIN or password reset was requested for this CutList workspace.")
    body = (
        f"Hello {name},\n\n{intro}\n\n"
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



def _resend_config() -> tuple[str, str]:
    return (
        (os.environ.get("RESEND_API_KEY") or "").strip(),
        (os.environ.get("RESEND_FROM_EMAIL") or "").strip(),
    )


def _transport() -> str:
    requested = (os.environ.get("WEOS_MAIL_TRANSPORT") or "").strip().lower()
    key, sender = _resend_config()
    if requested == "resend" or key or sender:
        return "resend" if key and sender else ""
    if requested not in {"", "smtp"}:
        return ""
    return "smtp" if all(smtp_value(name) for name in ("HOST", "USER", "PASS")) else ""


def mail_configured() -> bool:
    return bool(_transport()) and monotonic() >= _unavailable_until


def no_reply_configured() -> bool:
    """Do not substitute a personal or reply-enabled sender for onboarding."""
    transport = _transport()
    configured = (_resend_config()[1] if transport == "resend" else
                  smtp_value("FROM_EMAIL") or smtp_value("FROM") or smtp_value("USER"))
    addr = parseaddr(configured)[1]
    return bool(mail_configured() and re.fullmatch(r"no-?reply", addr.partition("@")[0], re.I))


def _transport_down() -> None:
    global _unavailable_until
    _unavailable_until = monotonic() + 90


def _send_resend(
    to_email: str, subject: str, body: str, *, purpose: str,
    attachment: tuple[str, bytes] | None = None, vendor: str = "",
    media: tuple[tuple[str, bytes, str], ...] = (),
) -> bool:
    key, sender = _resend_config()
    if label := _vendor_label(vendor):
        _, addr = parseaddr(sender)
        if addr:
            sender = f"{label} via CutList <{addr}>"
    payload = {
        "from": sender, "to": [to_email], "subject": subject,
        "text": f"{body}\n\n{_MAIL_FOOTER}",
        "html": _mail_html(subject, body),
    }
    attachments = []
    if attachment:
        filename, raw = attachment
        attachments.append({"filename": filename, "content": b64encode(raw).decode("ascii"),
                            "content_type": "application/pdf"})
    attachments.extend({"filename": name, "content": b64encode(raw).decode("ascii"), "content_type": mime}
                       for name, raw, mime in media)
    if attachments:
        payload["attachments"] = attachments
    req = Request(_RESEND_URL, data=json.dumps(payload).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "User-Agent": "AlluKraft-CutList/1.0",
    })
    try:
        with urlopen(req, timeout=10) as response:
            result = json.loads(response.read(4096))
            if not isinstance(result, dict) or not result.get("id"):
                raise ValueError("Provider did not accept message")
        _log.info("HTTPS mail accepted purpose=%s", purpose)
        return True
    except HTTPError as exc:
        if exc.code in {401, 403, 429} or exc.code >= 500:
            _transport_down()
        _log.warning("HTTPS mail rejected purpose=%s status=%d", purpose, exc.code)
        return False
    except (URLError, OSError, ValueError) as exc:
        _transport_down()
        _log.warning("HTTPS mail failed purpose=%s error=%s", purpose, type(exc).__name__)
        return False


def send_email(
    to_email: str, subject: str, body: str, *, purpose: str = "transactional", identity: str = "",
    attachment: tuple[str, bytes] | None = None, vendor: str = "",
    media: tuple[tuple[str, bytes, str], ...] = (),
) -> bool:
    transport = _transport()
    if not transport or monotonic() < _unavailable_until:
        _log.warning("Email delivery unavailable purpose=%s", purpose)
        return False
    if transport == "resend":
        return _send_resend(to_email, subject, body, purpose=purpose, attachment=attachment, vendor=vendor, media=media)
    host, user, password = (smtp_value(name) for name in ("HOST", "USER", "PASS"))
    from_addr = smtp_value("FROM_EMAIL") or smtp_value("FROM") or user
    label = _vendor_label(vendor)
    from_name = f"{label} via CutList" if label else (smtp_value("FROM_NAME") or "AlluKraft CutList")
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
        msg.set_content(f"{body}\n\n{_MAIL_FOOTER}")
        msg.add_alternative(_mail_html(subject, body), subtype="html")
        if attachment:
            filename, pdf_bytes = attachment
            msg.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename=filename)
        for filename, raw, mime in media:
            main, subtype = mime.split("/", 1)
            msg.add_attachment(raw, maintype=main, subtype=subtype, filename=filename)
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
        if not isinstance(exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)):
            _transport_down()
        _log.warning("SMTP failed purpose=%s error=%s", purpose, type(exc).__name__)
        return False
