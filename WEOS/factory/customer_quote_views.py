"""Private customer-view timestamps, separate from the quote and approval."""
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Mapping

_KIND = "verified_customer_quote_views"


def _key(doc: Mapping[str, Any]) -> str:
    fields = (doc.get("companyGst"), doc.get("projectId"), doc.get("quotationId") or doc.get("quoteNumber"))
    if not all(fields):
        raise ValueError("Quote identity incomplete.")
    return "verified-quote-view:" + sha256(repr(fields).encode()).hexdigest()


def record_view(doc: Mapping[str, Any], *, now: datetime | None = None) -> None:
    from WEOS.db.durable_store import mutate_json
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    def update(old, _session):
        if not isinstance(old, dict):
            return {"firstVerifiedViewAt": stamp, "lastVerifiedViewAt": stamp}
        last = datetime.fromisoformat(old["lastVerifiedViewAt"])
        if (now - last).total_seconds() < 60:
            return old
        return {**old, "lastVerifiedViewAt": stamp}
    mutate_json(_key(doc), _KIND, update, create=True)


def view_summary(doc: Mapping[str, Any]) -> dict[str, str] | None:
    from WEOS.db.durable_store import get_json
    old = get_json(_key(doc))
    if not isinstance(old, dict):
        return None
    return {k: old[k] for k in ("firstVerifiedViewAt", "lastVerifiedViewAt") if isinstance(old.get(k), str)}
