"""Durable, one-time email confirmation for public QR approvals."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any, Mapping

TTL_SECONDS = 600
RESEND_DELAY = 60
HOURLY_SENDS = 4
MAX_TRIES = 5
_KIND = "security_quote_approval_otp"


class OtpLimited(Exception):
    pass


class OtpDeliveryUnavailable(Exception):
    pass


def _key(doc: Mapping[str, Any], purpose: str) -> str:
    identity = json.dumps([doc.get("companyGst"), doc.get("projectId")], separators=(",", ":"))
    return "quote-" + purpose + "-otp:" + hashlib.sha256(identity.encode()).hexdigest()


def _email(doc: Mapping[str, Any]) -> str:
    recipient = str(doc.get("customerEmail") or "").strip()
    if len(recipient) > 254 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", recipient):
        raise ValueError("No customer email is saved on this quote. Ask the vendor to update it.")
    return recipient


def _binding(doc: Mapping[str, Any], mobile: str) -> str:
    data = [doc.get(k) for k in (
        "companyGst", "projectId", "shareToken", "quoteShareToken", "quotationId",
        "quoteNumber", "version", "updatedAt", "quoteUpdatedAt", "status")]
    data.extend([_email(doc).casefold(), mobile])
    return hashlib.sha256(json.dumps(data, separators=(",", ":"), default=str).encode()).hexdigest()


def _tag(secret: bytes, binding: str, salt: str, code: str) -> str:
    return hmac.new(secret, f"cutlist-approve-v1|{binding}|{salt}|{code}".encode(), hashlib.sha256).hexdigest()


def send_approval_code(doc: Mapping[str, Any], mobile: str, *, purpose: str = "approval") -> None:
    if purpose not in {"approval", "customer-session", "delegate-session"}:
        raise ValueError("Unsupported verification purpose")
    from WEOS.db.durable_store import mutate_json
    from WEOS.factory.company_mail import send_email
    from WEOS.factory.public_quote_access import _signing_secret

    recipient = _email(doc)
    secret = bytes.fromhex(_signing_secret())
    bound = _binding(doc, mobile)
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    now = time.time()

    def reserve(previous, _session):
        row = dict(previous or {})
        recent = [stamp for stamp in row.get("sends", []) if stamp > now - 3600]
        if len(recent) >= HOURLY_SENDS or (recent and now - recent[-1] < RESEND_DELAY):
            raise OtpLimited("A code was requested recently. Please wait before requesting another.")
        return {"sends": recent + [now], "binding": bound, "salt": salt, "tries": 0,
                "tag": _tag(secret, bound, salt, code), "expires": now + TTL_SECONDS}

    key = _key(doc, purpose)
    mutate_json(key, _KIND, reserve, create=True)
    subject = "CutList quote approval code" if purpose == "approval" else "CutList customer quote sign-in code"
    task = "quote approval" if purpose == "approval" else "quote sign-in"
    sent = send_email(recipient, subject,
                      f"Your one-time {task} code is {code}. It expires in 10 minutes. "
                      "Only enter it on the CutList quote page. If you did not request it, ignore this email.",
                      purpose="quote-approval-otp")
    if not sent:
        def invalidate(current, _session):
            row = dict(current or {})
            if row.get("salt") == salt:
                row.pop("tag", None)
            return row
        mutate_json(key, _KIND, invalidate)
        raise OtpDeliveryUnavailable("Could not send the code. Please try again shortly.")


def consume_approval_code(doc: Mapping[str, Any], mobile: str, code: str | None, *, purpose: str = "approval") -> None:
    if purpose not in {"approval", "customer-session", "delegate-session"}:
        raise ValueError("Unsupported verification purpose")
    from WEOS.db.durable_store import mutate_json
    from WEOS.factory.public_quote_access import _signing_secret

    supplied = str(code or "").strip()
    if not re.fullmatch(r"[0-9]{6}", supplied):
        raise PermissionError("Enter the 6-digit code sent to the registered customer email.")
    bound = _binding(doc, mobile)
    secret = bytes.fromhex(_signing_secret())
    now = time.time()
    accepted = False

    def consume(current, _session):
        nonlocal accepted
        row = dict(current or {})
        if (not row.get("tag") or row.get("binding") != bound or row.get("expires", 0) <= now
                or row.get("tries", 0) >= MAX_TRIES):
            return row
        row["tries"] += 1
        match = hmac.compare_digest(row["tag"], _tag(secret, bound, row["salt"], supplied))
        if match or row["tries"] >= MAX_TRIES:
            row.pop("tag", None)
        accepted = match
        return row

    try:
        mutate_json(_key(doc, purpose), _KIND, consume)
    except FileNotFoundError:
        pass
    if not accepted:
        raise PermissionError("This code is invalid, expired, or already used. Request a new code if needed.")
