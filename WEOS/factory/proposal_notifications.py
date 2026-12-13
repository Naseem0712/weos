"""Private, durable proposal inbox. Notifications never contain phone or OTP data."""
from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

_KIND = "proposal_notifications"
MAX_NOTIFICATIONS = 200
_ID = re.compile(r"[0-9a-f]{32}")


def _key(company_gst: str) -> str:
    gst = str(company_gst or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{15}", gst):
        raise ValueError("A valid company workspace is required.")
    return f"proposal-notifications:{gst}"


def _items(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("notifications"), list):
        return []
    unique = {}
    for row in payload["notifications"][:MAX_NOTIFICATIONS]:
        if not isinstance(row, dict) or not _ID.fullmatch(str(row.get("id") or "")):
            continue
        item_id = row["id"]
        if item_id not in unique:
            # Explicit allowlist prevents internal fields from leaking in future responses.
            unique[item_id] = {
                "id": item_id, "projectId": row.get("projectId"), "quoteId": row.get("quoteId"),
                "customer": row.get("customer"), "amount": row.get("amount"),
                "submittedAt": row.get("submittedAt"), "read": row.get("read") is True,
            }
    return list(unique.values())


def _summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"unreadCount": sum(not row["read"] for row in items), "notifications": items}


def add_notice(session: Any, doc: Mapping[str, Any], proposal: Mapping[str, Any]) -> None:
    """Called only in the transaction that first stores the verified proposal."""
    from sqlalchemy import select
    from WEOS.db.durable_store import insert_json_if_missing
    from WEOS.db.models import DurableRecord

    key = _key(str(doc.get("companyGst") or ""))
    item_id = str(proposal.get("id") or "")
    if not _ID.fullmatch(item_id):
        raise ValueError("Invalid proposal ID.")
    insert_json_if_missing(session, key, _KIND, {"notifications": []})
    row = session.scalar(select(DurableRecord).where(
        DurableRecord.key == key, DurableRecord.kind == _KIND,
    ).with_for_update())
    if row is None:
        raise RuntimeError("The proposal inbox is unavailable.")
    items = _items(row.payload)
    if any(item["id"] == item_id for item in items):
        return
    # Never use the customer's phone as the display name. Existing projects
    # can have an empty name or a name field populated with a phone number.
    name = str(doc.get("customer") or "").strip()
    name = re.sub(r"(?:[+() .-]*\d){7,}", "", name).strip(" /(),.-") or "Customer"
    item = {
        "id": item_id, "projectId": str(doc["projectId"]), "quoteId": str(proposal["quoteId"]),
        "customer": name[:160], "amount": float(proposal["amount"]),
        "submittedAt": str(proposal["submittedAt"]), "read": False,
    }
    row.payload = {"notifications": [item, *items][:MAX_NOTIFICATIONS]}


def list_notices(company_gst: str) -> dict[str, Any]:
    from sqlalchemy import select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord

    with session_scope() as session:
        payload = session.scalar(select(DurableRecord.payload).where(
            DurableRecord.key == _key(company_gst), DurableRecord.kind == _KIND,
        ))
    return _summary(_items(payload))


def unread_count(company_gst: str) -> int:
    return int(list_notices(company_gst)["unreadCount"])


def get_notice(company_gst: str, notification_id: str) -> dict[str, Any] | None:
    if not _ID.fullmatch(str(notification_id or "")):
        return None
    return next((row for row in list_notices(company_gst)["notifications"]
                 if row["id"] == notification_id), None)


def mark_read(company_gst: str, notification_id: str | None = None) -> dict[str, Any]:
    """Idempotent. Missing or other-workspace ID is indistinguishable."""
    from sqlalchemy import select, update
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord

    if notification_id is not None and not _ID.fullmatch(notification_id):
        raise FileNotFoundError("Proposal notification not found.")
    key = _key(company_gst)
    with session_scope() as session:
        if session.get_bind().dialect.name == "sqlite":
            session.execute(update(DurableRecord).where(
                DurableRecord.key == key, DurableRecord.kind == _KIND,
            ).values(key=DurableRecord.key))  # lock before read/modify/write in SQLite
        row = session.scalar(select(DurableRecord).where(
            DurableRecord.key == key, DurableRecord.kind == _KIND,
        ).with_for_update())
        items = _items(row.payload) if row is not None else []
        if notification_id is not None and not any(item["id"] == notification_id for item in items):
            raise FileNotFoundError("Proposal notification not found.")
        changed = False
        for item in items:
            if (notification_id is None or item["id"] == notification_id) and not item["read"]:
                item["read"] = True
                changed = True
        if changed:
            row.payload = {"notifications": items}
        return _summary(items)
