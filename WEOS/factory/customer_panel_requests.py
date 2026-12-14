"""Customer follow-ups, never payment/price writes.

The route must authorize a fresh customer session or the owning vendor before
calling this service. Each record is scoped to the exact saved quote.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import secrets
from typing import Any, Mapping

KIND = "verified_customer_requests"
MAX_ITEMS = 100
PAYMENT_MODES = frozenset({"cash", "upi", "bank", "card", "cheque", "other"})


def request_key(doc: Mapping[str, Any]) -> str:
    identity = [str(doc.get("companyGst") or "").strip().upper(),
                str(doc.get("projectId") or "").strip(),
                str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip()]
    if not all(identity):
        raise ValueError("Request requires a saved quote.")
    return "customer-order-requests:" + hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def clean_request(kind: str, *, amount: str = "", paid_on: str = "", mode: str = "",
                  reference: str = "", question: str = "") -> dict[str, Any]:
    reference, question = reference.strip(), question.strip()
    if len(reference) > 96 or len(question) > 1200:
        raise ValueError("Keep the payment reference and message shorter.")
    if any(c in reference + question for c in ("\x00", "\x01", "\x1b")):
        raise ValueError("Remove control characters from the message.")
    if kind == "missing-payment":
        if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?", amount):
            raise ValueError("Enter the paid amount, with up to two decimal places.")
        try:
            value = Decimal(amount)
            day = date.fromisoformat(paid_on)
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("Enter a valid amount and payment date.") from exc
        if value <= 0 or day > date.today() or mode not in PAYMENT_MODES:
            raise ValueError("Enter a positive amount, payment date and mode.")
        return {"kind":kind, "amount":format(value, ".2f"), "paidOn":day.isoformat(),
                "mode":mode, "reference":reference, "question":question}
    if kind == "amount-read":
        return {"kind":kind}
    if kind == "amount-question":
        if not question:
            raise ValueError("Tell the vendor what you want clarified.")
        return {"kind":kind, "question":question}
    raise ValueError("Unsupported customer request.")


def add_pending(doc: Mapping[str, Any], request: dict[str, Any], *, expected_revision: str, notify_vendor: bool = False):
    from WEOS.db.durable_store import mutate_json

    rev = str(doc.get("updatedAt") or "").strip()
    if not rev or rev != expected_revision:
        raise ValueError("The quote changed. Refresh it before submitting.")
    key = request_key(doc)
    item = {**request, "id":secrets.token_hex(16), "revision":rev,
            "createdAt":datetime.now(timezone.utc).isoformat(),
            "status":"seen" if request.get("kind") == "amount-read" else "pending"}
    selected = item
    notice_id = None

    def add(previous, _session):
        nonlocal selected, notice_id
        row = dict(previous or {})
        items = list(row.get("requests", []))
        for existing in items:
            if (existing.get("status") == item["status"] and existing.get("revision") == rev and
                    all(existing.get(k) == v for k,v in request.items())):
                selected = existing
                return row
        if len(items) >= MAX_ITEMS:
            raise ValueError("Request limit reached. Please contact the vendor.")
        row["requests"] = [item, *items]
        if notify_vendor and item["status"] == "pending":
            from WEOS.factory.proposal_notifications import add_notice
            if add_notice(_session, doc, {"id":item["id"], "quoteId":doc.get("quotationId") or doc["quoteNumber"],
                         "submittedAt":item["createdAt"]}, event=item["kind"]):
                notice_id = item["id"]
        return row

    mutate_json(key, KIND, add, create=True)
    return (selected, notice_id) if notify_vendor else selected


def list_requests(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    from WEOS.db.durable_store import get_json
    row = get_json(request_key(doc))
    return list(row.get("requests", [])) if isinstance(row, dict) else []


def resolve_request(doc: Mapping[str, Any], request_id: str, *, status: str, reply: str = "") -> dict[str, Any]:
    from WEOS.db.durable_store import mutate_json

    if status not in {"resolved", "declined"} or not re.fullmatch(r"[0-9a-f]{32}",request_id):
        raise ValueError("Invalid request response.")
    reply = reply.strip()
    if len(reply) > 1200:
        raise ValueError("Keep the reply under 1,200 characters.")
    result = {}

    def resolve(previous, _session):
        nonlocal result
        row = dict(previous or {})
        items = []
        for existing in list(row.get("requests", [])):
            if existing.get("id") == request_id:
                if existing.get("status") != "pending":
                    raise ValueError("This request was already closed.")
                existing = {**existing, "status":status, "vendorReply":reply,
                            "closedAt":datetime.now(timezone.utc).isoformat()}
                result = existing
            items.append(existing)
        if not result:
            raise FileNotFoundError("Request not found on this quote.")
        row["requests"] = items
        return row

    mutate_json(request_key(doc), KIND, resolve)
    return result
