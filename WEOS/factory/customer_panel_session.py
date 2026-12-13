"""Proof of a fresh email OTP for one customer and one QR quote.

Not a vendor session. Issue only after consuming the email OTP and verifying
the saved mobile. Never exchange a previous mobile-only cookie for this proof.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any, Mapping

SESSION_TTL = 30 * 60


def _scope(doc: Mapping[str, Any], mobile: str) -> bytes:
    quote = str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip()
    share = str(doc.get("shareToken") or doc.get("quoteShareToken") or "").strip()
    email = str(doc.get("customerEmail") or "").strip().casefold()
    project_id = str(doc.get("projectId") or "").strip()
    workspace = str(doc.get("companyGst") or "").strip().upper()
    if not all((quote, share, email, project_id, workspace)) or not re.fullmatch(r"[0-9]{6,20}", mobile):
        raise ValueError("Saved quote and customer verification details are required.")
    return json.dumps([workspace, project_id, quote, share, email, mobile], separators=(",", ":")).encode()


def cookie_name(doc: Mapping[str, Any]) -> str:
    share = str(doc.get("shareToken") or doc.get("quoteShareToken") or "").strip()
    if not share:
        raise ValueError("Quote has no share link.")
    return "__Host-cutlist-customer-" + hashlib.sha256(share.encode()).hexdigest()[:24]


def _tag(key: bytes, scope: bytes, stamp: str, nonce: str) -> str:
    return hmac.new(key, b"cutlist-customer-session-v1|" + scope + b"|" + stamp.encode() + b"." +
                    nonce.encode(), hashlib.sha256).hexdigest()


def issue_verified_session(doc: Mapping[str, Any], mobile: str, key: bytes, *, now: int | None = None) -> str:
    if len(key) < 32:
        raise ValueError("Customer signing key missing.")
    expiry = str(int(time.time() if now is None else now) + SESSION_TTL)
    nonce = secrets.token_hex(16)
    return expiry + "." + nonce + "." + _tag(key, _scope(doc, mobile), expiry, nonce)


def verify_session(doc: Mapping[str, Any], mobile: str, proof: str | None, key: bytes, *, now: int | None = None) -> bool:
    if len(key) < 32 or not proof or len(proof) > 120:
        return False
    match = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{32})\.([0-9a-f]{64})", proof, re.ASCII)
    if not match:
        return False
    expiry, nonce, signature = match.groups()
    now = int(time.time() if now is None else now)
    if not now < int(expiry) <= now + SESSION_TTL:
        return False
    try:
        return hmac.compare_digest(signature, _tag(key, _scope(doc, mobile), expiry, nonce))
    except ValueError:
        return False


def csrf_token(proof: str, key: bytes) -> str:
    return hmac.new(key, b"cutlist-customer-csrf-v1|" + proof.encode("ascii"), hashlib.sha256).hexdigest()
