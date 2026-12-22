"""Keep a signed quote separate from subsequent order administration."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from WEOS.factory.ledger_store import CONFIRMED_STATUSES

LOCK_FIELD = "approvedQuoteLocked"
CANCELLED = {"cancelled", "canceled"}
CONTENT_FIELDS = (
    "projectId", "quotationId", "quoteNumber", "quoteId", "companyGst", "masterJobId",
    "customer", "customerMobile", "customerAddress", "customerEmail", "customerGst", "architectContact",
    "name", "description", "terms", "lines", "packageQuotes", "quoteKind", "quoteDiscount", "groupDiscounts",
    "cartQuoteGroups", "activeQuoteGroup", "quoteCharges", "currency", "gstPercent", "gstRate", "taxInclusive",
    "discount", "profitPercent", "totalTaxable", "totalGst", "totalGrand", "amount",
    "approvedAt", "approval", "approvalSource", "approvedBy", "approvedByMobile", "approvedVersion",
)


class ApprovedQuoteConflict(ValueError):
    pass


def _state(doc: Mapping[str, Any]) -> str:
    return str(doc.get("status") or "").strip().lower()


def is_frozen(doc: Mapping[str, Any] | None) -> bool:
    doc = doc or {}
    return (doc.get(LOCK_FIELD) is True or _state(doc) in CONFIRMED_STATUSES
            or bool(doc.get("approvedAt"))
            or any(isinstance(item, Mapping) and _state(item) in CONFIRMED_STATUSES
                   for item in (doc.get("approvalHistory") or [])))


def enforce_write(previous: Mapping[str, Any] | None, incoming: dict[str, Any], *, cancellation: bool = False) -> None:
    if not is_frozen(previous):
        # Lock marker is derived, not accepted as a caller-controlled bit.
        incoming.pop(LOCK_FIELD, None)
        incoming.pop("technicalCorrections", None)
        if _state(incoming) in CONFIRMED_STATUSES:
            incoming[LOCK_FIELD] = True
        return
    assert previous is not None
    before, after = _state(previous), _state(incoming)
    if before != after and not (before in CONFIRMED_STATUSES and after in CANCELLED and cancellation):
        raise ApprovedQuoteConflict("This approved quote is locked. Use Cancel order, then create a new quote.")
    if before in CANCELLED and (incoming.get("cancellation") or {}) != (previous.get("cancellation") or {}):
        raise ApprovedQuoteConflict("The cancellation record cannot be changed.")
    def line_contract(value: Any) -> Any:
        if not isinstance(value, list):
            return value
        return [{k:v for k,v in line.items() if k not in {"changeFlag", "_path"}} if isinstance(line, Mapping)
                else line for line in value]

    for key in CONTENT_FIELDS:
        left, right = incoming.get(key), previous.get(key)
        if key == "quoteCharges":
            from WEOS.factory.quote_charges import normalize_quote_charges
            left, right = normalize_quote_charges(left), normalize_quote_charges(right)
        if key == "lines":
            left, right = line_contract(left), line_contract(right)
        if key == "packageQuotes":
            # Attachments may be added; original approved commercial content may not.
            from WEOS.factory.package_quote import normalize_package_quotes
            pid=str(previous.get("projectId") or "")
            def contract(rows):
                return [{k:v for k,v in q.items() if k not in {"attachments","attachmentName","attachmentKey"}}
                        for q in normalize_package_quotes(rows,project_id=pid)]
            if contract(left)!=contract(right):
                raise ApprovedQuoteConflict("Approved outside quote details are locked. Use verified source enrichment for original item details.")
            continue
        if left != right:
            raise ApprovedQuoteConflict("Approved quote details are locked. Create a new quote for revisions.")
        if key in previous:
            incoming[key] = deepcopy(previous[key])
    old_terms, new_terms = previous.get("orderTerms") or {}, incoming.get("orderTerms") or {}
    for key in ("approvedAmount", "includedGst"):
        if old_terms.get(key) != new_terms.get(key):
            raise ApprovedQuoteConflict("The approved amount is locked. Record an adjustment separately.")
    # Audit history is server-generated; ordinary saves cannot rewrite it.
    if previous.get("technicalCorrections"):
        incoming["technicalCorrections"] = deepcopy(previous["technicalCorrections"])
    else:
        incoming.pop("technicalCorrections", None)
    incoming[LOCK_FIELD] = True
