"""One verified customer GST-inclusive counteroffer per saved quote revision.

Submitting or declining a request does not change the quote. Acceptance atomically
approves the order at the agreed total, preserving the quoted price, saved lines
and version. Edited drafts make pending requests stale. This flow does not collect payments.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Any, Callable, Mapping
from uuid import uuid4

from WEOS.factory.order_account import money

_KIND = "customer_quote_proposal"
_OPEN = {"active", "draft", "unused"}


class ProposalConflict(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _identity(doc: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(doc.get("projectId") or "").strip(), str(doc.get("companyGst") or "").strip().upper(),
        str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip(),
        str(doc.get("updatedAt") or "").strip(),
    )


def is_open(doc: Mapping[str, Any]) -> bool:
    return all(_identity(doc)) and str(doc.get("status") or "").strip().lower() in _OPEN


def _prefix(doc: Mapping[str, Any]) -> str:
    project, gst, _, _ = _identity(doc)
    item = sha256(repr((project, gst)).encode()).hexdigest()
    return f"customer-proposal:{item}:"


def _key(doc: Mapping[str, Any]) -> str:
    _, _, number, revision = _identity(doc)
    return _prefix(doc) + sha256(repr((number, revision)).encode()).hexdigest()


def _view(row: Mapping[str, Any], doc: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(row)
    _, _, number, revision = _identity(doc)
    if result.get("status") == "pending" and (
        not is_open(doc) or result.get("quoteId") != number or result.get("quoteUpdatedAt") != revision
    ):
        result["status"] = "stale"
    return result


def _locked_project(session: Any, doc: Mapping[str, Any]) -> Any:
    from sqlalchemy import select
    from WEOS.db.models import DurableRecord
    from WEOS.factory.project_store import _project_db_key

    project, gst, _, _ = _identity(doc)
    row = session.scalar(select(DurableRecord).where(
        DurableRecord.key == _project_db_key(project, archived=False)
    ).with_for_update())
    if row is None or not isinstance(row.payload, dict) or _identity(row.payload)[:2] != (project, gst):
        raise ProposalConflict("The quote changed or is no longer open. Refresh it before continuing.")
    return row


def _require_live_draft(session: Any, doc: Mapping[str, Any], row: Any = None) -> Any:
    from WEOS.factory.quote_share import _customer_phone_for_doc

    row = row if row is not None else _locked_project(session, doc)
    current = row.payload
    if not is_open(current) or _identity(current) != _identity(doc):
        raise ProposalConflict("The quote changed or is no longer open. Refresh it before continuing.")
    if (_customer_phone_for_doc(current) != _customer_phone_for_doc(doc)
            or str(current.get("customer") or "").strip() != str(doc.get("customer") or "").strip()):
        raise ProposalConflict("The customer details changed. Reopen the latest quote.")
    return row


def latest_proposal(doc: Mapping[str, Any]) -> dict[str, Any] | None:
    from sqlalchemy import select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord

    if not all(_identity(doc)):
        return None
    with session_scope() as session:
        row = session.scalar(select(DurableRecord.payload).where(
            DurableRecord.key == _key(doc), DurableRecord.kind == _KIND,
        ))
        if not isinstance(row, dict):
            row = session.scalars(select(DurableRecord.payload).where(
                DurableRecord.key.startswith(_prefix(doc)), DurableRecord.kind == _KIND,
            ).order_by(DurableRecord.id.desc()).limit(1)).first()
    return _view(row, doc) if isinstance(row, dict) else None


def submit_proposal(doc: Mapping[str, Any], *, quote_id: str, quote_updated_at: str,
                    amount: Any, note: str | None = None,
                    after_commit: Callable[[str, str], None] | None = None) -> dict[str, Any]:
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord

    _, _, number, revision = _identity(doc)
    if quote_id != number or quote_updated_at != revision or not is_open(doc):
        raise ProposalConflict("The quote changed or is no longer open. Refresh it before continuing.")
    value = money(amount)
    if value < Decimal("0.01"):
        raise ValueError("Enter a GST-inclusive amount greater than zero.")
    clean_note = str(note or "").strip()
    if len(clean_note) > 500:
        raise ValueError("Keep your message within 500 characters.")
    key = _key(doc)
    proposal = {
        "id": uuid4().hex, "status": "pending", "quoteId": number, "quoteUpdatedAt": revision,
        "amount": float(value), "note": clean_note, "submittedAt": _now(), "decidedAt": None,
    }

    def read_existing(session: Any) -> dict[str, Any] | None:
        existing = session.scalar(select(DurableRecord.payload).where(DurableRecord.key == key))
        if not isinstance(existing, dict):
            return None
        if existing["amount"] == float(value) and existing.get("note") == clean_note:
            return dict(existing)  # Retry remains idempotent even if the vendor already decided.
        raise ProposalConflict("A proposal already exists for this quote revision.")

    try:
        with session_scope() as session:
            _require_live_draft(session, doc)
            existing = read_existing(session)
            if existing is not None:
                return existing
            from WEOS.factory.proposal_notifications import add_notice

            session.add(DurableRecord(key=key, kind=_KIND, payload=proposal))
            add_notice(session, doc, proposal)
    except IntegrityError:
        with session_scope() as session:
            _require_live_draft(session, doc)
            existing = read_existing(session)
            if existing is None:
                raise ProposalConflict("Could not save the proposal. Reopen the quote and try again.")
            return existing
    if after_commit is not None:
        try:
            after_commit(_identity(doc)[1], proposal["id"])
        except Exception:
            import logging

            logging.getLogger("weos.customer_proposal").warning("Could not schedule proposal push.")
    return proposal


def decide_proposal(doc: Mapping[str, Any], *, proposal_id: str, decision: str,
                    included_gst: Any = None) -> dict[str, Any]:
    from sqlalchemy import select, update
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord

    if decision not in {"accepted", "rejected"}:
        raise ValueError("Choose accepted or rejected.")
    gst = money(included_gst) if decision == "accepted" else None
    accepted_doc = None
    with session_scope() as session:
        project_row = _locked_project(session, doc)
        current = project_row.payload
        already_accepted = current.get("acceptedCustomerProposalId") == proposal_id
        if already_accepted:
            if decision != "accepted":
                raise ProposalConflict("This proposal has already been accepted.")
            requested_key = str(current.get("acceptedCustomerProposalKey") or "")
        else:
            _require_live_draft(session, doc, project_row)
            requested_key = _key(doc)
        row = session.scalar(select(DurableRecord).where(
            DurableRecord.key == requested_key, DurableRecord.kind == _KIND,
        ).with_for_update())
        if not row or not isinstance(row.payload, dict) or row.payload.get("id") != proposal_id:
            raise ProposalConflict("This proposal no longer belongs to the current quote revision.")
        proposal = dict(row.payload)
        if proposal.get("status") == decision:
            if decision == "accepted" and gst != money(proposal.get("includedGst")):
                raise ProposalConflict("This proposal was already accepted with a different GST amount.")
            return proposal
        if proposal.get("status") != "pending":
            raise ProposalConflict("This proposal has already been decided.")
        proposal.update(status=decision, decidedAt=_now())
        if decision == "accepted":
            from WEOS.factory.customer_line_view import unpriced_quote_lines
            from WEOS.factory.order_account import prepare_terms
            from WEOS.factory.project_store import apply_project_status

            if not current.get("lines") or unpriced_quote_lines(current.get("lines")):
                raise ProposalConflict("Price all saved quote items before accepting the order.")
            if gst is None or not Decimal(0) <= gst <= money(proposal["amount"]):
                raise ValueError("Included GST must be between zero and the proposed total.")
            proposal["includedGst"] = float(gst)
            accepted_doc = dict(current)
            order_terms = prepare_terms(accepted_doc, {
                "approvedAmount": proposal["amount"], "includedGst": float(gst),
            })
            apply_project_status(accepted_doc, "approved", source="customer_proposal", by_name="Vendor",
                                 note="Approved at the customer-proposed GST-inclusive total.",
                                 approved_version=int(current.get("version") or 1), order_terms=order_terms)
            accepted_doc.update(
                acceptedCustomerProposalId=proposal_id, acceptedCustomerProposalKey=requested_key,
                updatedAt=proposal["decidedAt"],
            )
            # Project and proposal commit together. The timestamp predicates also
            # protect SQLite, where SELECT .. FOR UPDATE is not supported.
            result = session.execute(update(DurableRecord).where(
                DurableRecord.id == project_row.id, DurableRecord.updated_at == project_row.updated_at,
            ).values(payload=accepted_doc, updated_at=datetime.now(timezone.utc)))
            if result.rowcount != 1:
                raise ProposalConflict("The quote changed. Refresh it before accepting the order.")
        result = session.execute(update(DurableRecord).where(
            DurableRecord.id == row.id, DurableRecord.updated_at == row.updated_at,
        ).values(payload=proposal, updated_at=datetime.now(timezone.utc)))
        if result.rowcount != 1:
            raise ProposalConflict("This proposal changed. Refresh it before trying again.")
    if accepted_doc is not None:
        _reflect_approval(accepted_doc)
    return proposal


def _reflect_approval(doc: Mapping[str, Any]) -> None:
    """Best-effort cache/index reflection after the two records have committed."""
    import json
    import logging
    import os
    import tempfile
    from WEOS.factory.company_index import upsert_project
    from WEOS.factory.project_store import _append_history, project_path, read_project_for_public_share

    pid = str(doc["projectId"])
    log = logging.getLogger("weos.customer_proposal")
    try:
        current = read_project_for_public_share(pid)
        if current.get("updatedAt") != doc.get("updatedAt"):
            return
        path = project_path(pid)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
                temp = f.name
                json.dump(current, f, ensure_ascii=False, indent=2)
            os.replace(temp, path)
        finally:
            if temp and os.path.exists(temp):
                os.unlink(temp)
        _append_history(pid, "status_approved_customer_proposal", int(doc.get("version") or 1))
        upsert_project(dict(current))
    except Exception:
        log.exception("Customer proposal approval is committed; project cache refresh failed")


def pending_project_ids(rows: list[Mapping[str, Any]], *, company_gst: str) -> set[str]:
    """Check only the scoped current page, with one bounded query."""
    from sqlalchemy import select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord

    gst = str(company_gst or "").strip().upper()
    by_key = {_key(row): str(row["projectId"]) for row in rows
              if gst and is_open(row) and _identity(row)[1] == gst}
    if not by_key:
        return set()
    with session_scope() as session:
        keys = session.execute(select(DurableRecord.key, DurableRecord.payload).where(
            DurableRecord.kind == _KIND, DurableRecord.key.in_(tuple(by_key)),
        )).all()
    return {by_key[key] for key, document in keys if isinstance(document, dict) and document.get("status") == "pending"}
