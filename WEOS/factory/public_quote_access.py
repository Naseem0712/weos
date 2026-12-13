"""Short-lived proof that a customer verified their quote's saved mobile."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Mapping

COOKIE_NAME = "cutlist_quote_verified"
COOKIE_TTL = 15 * 60
ORDER_COOKIE_NAME = "cutlist_order_verified"
_KEY_ID = "security:public-quote-pack-signing-v1"


def _signing_secret() -> str:
    # Keep verification working if the next request hits a different replica.
    # Insert only, so simultaneous first use cannot replace an active key.
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    init_db()
    with session_scope() as session:
        row = session.scalar(select(DurableRecord).where(DurableRecord.key == _KEY_ID))
        if row:
            return str(row.payload["key"])
    try:
        key = secrets.token_hex(32)
        with session_scope() as session:
            session.add(DurableRecord(key=_KEY_ID, kind="security", payload={"key": key}))
        return key
    except IntegrityError:
        with session_scope() as session:
            return str(session.scalar(select(DurableRecord).where(DurableRecord.key == _KEY_ID)).payload["key"])


def _tag(doc: Mapping[str, Any], expiry: int, *, account: bool = False) -> str:
    from WEOS.factory.quote_share import _customer_phone_for_doc, _norm_gst

    context = json.dumps([
        "customer-order" if account else "customer-pack", str(doc.get("projectId") or ""), _norm_gst(doc.get("companyGst")),
        str(doc.get("shareToken") or doc.get("quoteShareToken") or ""),
        str(_customer_phone_for_doc(doc) or ""), expiry,
    ], separators=(",", ":")).encode()
    if account:
        # Track future edits of this quote, not a different quote number on
        # the same project. The mobile is also bound, so reassignment revokes.
        quote = str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip().upper()
        context += b"\0" + quote.encode("utf-8")
    return hmac.new(bytes.fromhex(_signing_secret()), context, hashlib.sha256).hexdigest()


def verified_pack_cookie(doc: Mapping[str, Any]) -> str:
    expiry = int(time.time()) + COOKIE_TTL
    return f"{expiry}.{_tag(doc, expiry)}"


def verified_order_cookie(doc: Mapping[str, Any]) -> str:
    expiry = int(time.time()) + COOKIE_TTL
    return f"{expiry}.{_tag(doc, expiry, account=True)}"


def has_verified_pack_cookie(doc: Mapping[str, Any], proof: str | None, *, account: bool = False) -> bool:
    if not proof or len(proof) > 90:
        return False
    stamp, sep, signature = proof.partition(".")
    if not sep or not stamp.isascii() or not stamp.isdigit() or len(signature) != 64 or not signature.isascii():
        return False
    expiry = int(stamp)
    now = int(time.time())
    if not now < expiry <= now + COOKIE_TTL:
        return False
    return hmac.compare_digest(signature, _tag(doc, expiry, account=account))
