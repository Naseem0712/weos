"""Read-only safety classifier. No storage adapters, timers or delete calls.

The caller must already have reauthenticated the owner and checked every evidence
source. An empty or failed query is not proof of absence. No quote totals are read.
This module is deliberately not registered as a production endpoint.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import re
from typing import Any

# All of these manifest entries must be explicitly verified clear.
QUOTE_CHECKS = frozenset({
    "products_versions_imports", "customer_linkage", "quote_number_uniqueness",
    "approval_order_history", "financials", "packs_drawings_stock",
    "share_export_delivery_history", "external_project_references",
})
CUSTOMER_CHECKS = frozenset({
    "all_projects_including_archived_and_revisions", "financials_orders_and_packs",
    "external_identity_and_activity", "verified_duplicate_identity",
})
QUOTE_PRODUCT_KEYS = {
    "lines", "items", "products", "lineItems", "cutList", "materialsList",
    "packageQuotes", "cartQuoteGroups", "quoteVersions", "_undoStack", "_redoStack",
    "imports", "importMeta", "quoteImport", "lastCalculation", "removedLines",
}
QUOTE_PROTECTED_KEYS = {
    "approval", "approvalHistory", "approvedAt", "approvedVersion", "rejection", "rejectedAt",
    "lastPdfExport", "pdfExports", "sharedAt", "publicAccessGrants", "sentAt", "deliveredAt",
    "orderTerms", "orderAccount", "orderAdditions", "stockReservations", "advances", "payments",
    "receipts", "invoices", "pack", "packItems", "designPhoto", "designPhotos",
    "fabricationRelease", "linkedQuote", "parentProjectId", "sourceProjectId",
}


def _gst(value: Any) -> str:
    text = str(value or "").strip().upper()
    return text if re.fullmatch(r"[0-9A-Z]{15}", text) else ""


def _parse_time(value: Any) -> datetime | None:
    try:
        text = str(value or "").strip()
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.utcoffset() is not None else None


def _age_reasons(row: Mapping[str, Any], now: datetime, fields: tuple[str, ...]) -> list[str]:
    dates = [_parse_time(row.get(field)) for field in fields]
    if any(stamp is None for stamp in dates):
        return ["Missing or ambiguous timestamp"]
    if dates != sorted(dates):
        return ["Inconsistent timestamp order"]
    if max(dates) > now - timedelta(days=7):
        return ["Not inactive for at least seven full days"]
    return []


def _evidence_reasons(required: frozenset[str], evidence: Mapping[str, str] | None) -> list[str]:
    evidence = evidence or {}
    return [reason for key in sorted(required)
            if (reason := (f"{key}: linked or protected" if evidence.get(key) == "present"
                           else f"{key}: not independently verified" if evidence.get(key) != "clear" else ""))]


def _scope_reason(row: Mapping[str, Any], active_gst: str, owner_gst: str) -> list[str]:
    if not _gst(owner_gst) or _gst(active_gst) != _gst(owner_gst) or _gst(row.get("companyGst")) != _gst(owner_gst):
        return ["Record does not have explicit, authenticated owner GST scope"]
    return []


def _result(record_id: str, reasons: list[str]) -> dict[str, Any]:
    return {"id": record_id, "state": "keep" if reasons else "candidate_for_review",
            "reasons": reasons or ["Age and all ownership, history and dependency checks clear"]}


def quote_candidate(
    row: Mapping[str, Any], *, active_gst: str, owner_gst: str,
    evidence: Mapping[str, str] | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    """Only true draft/unused quotes. Any uncertain evidence protects the quote."""
    now = now or datetime.now(timezone.utc)
    reasons = _scope_reason(row, active_gst, owner_gst)
    if reasons:
        return _result("", reasons)
    pid = str(row.get("projectId") or "").strip()
    if not pid or not str(row.get("quotationId") or "").strip():
        reasons.append("Missing stable project or printed quote identity")
    if str(row.get("status") or "").strip().lower() not in {"draft", "unused"}:
        reasons.append("Not an explicit draft or unused record")
    if now.utcoffset() is None:
        raise ValueError("Use a timezone-aware review clock")
    reasons.extend(_age_reasons(row, now, ("createdAt", "updatedAt")))
    # Even non-empty snapshots which appear to contain no products are protected;
    # do not trust superficial summary/amount flags or infer the snapshot schema.
    history = sorted(key for key in QUOTE_PRODUCT_KEYS if row.get(key))
    protection = sorted(key for key in QUOTE_PROTECTED_KEYS if row.get(key))
    if history:
        reasons.append("Saved design, import, calculation or version data: " + ", ".join(history))
    if protection:
        reasons.append("Saved approval, finance, export or project data: " + ", ".join(protection))
    # The token/index alone is auto-minted and cannot prove sharing or lack of it.
    reasons.extend(_evidence_reasons(QUOTE_CHECKS, evidence))
    return _result(pid, reasons)


def _phone(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[2:] if len(digits) == 12 and digits.startswith("91") else digits


def _email(value: Any) -> str:
    return str(value or "").strip().casefold()


def customer_candidate(
    row: Mapping[str, Any], survivor: Mapping[str, Any], *, active_gst: str, owner_gst: str,
    evidence: Mapping[str, str] | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    """Only an independently proven orphan duplicate with a retained same-GST profile."""
    now = now or datetime.now(timezone.utc)
    reasons = _scope_reason(row, active_gst, owner_gst)
    if reasons:
        return _result("", reasons)
    pid = str(row.get("recordId") or "").strip()
    sid = str(survivor.get("recordId") or "").strip()
    if _scope_reason(survivor, active_gst, owner_gst) or not pid or not sid or pid == sid:
        reasons.append("No distinct, retained same-workspace customer record")
    # The durable profile schema historically records updatedAt, not createdAt.
    # A trusted adapter may add independently verified createdAt; never infer it.
    if now.utcoffset() is None:
        raise ValueError("Use a timezone-aware review clock")
    reasons.extend(_age_reasons(row, now, ("createdAt", "updatedAt")))
    phone_a, phone_b = _phone(row.get("phone")), _phone(survivor.get("phone"))
    ga, gb = _gst(row.get("gstNo")), _gst(survivor.get("gstNo"))
    ea, eb = _email(row.get("email")), _email(survivor.get("email"))
    if len(phone_a) < 10 or phone_a != phone_b or not ((ga and ga == gb) or ("@" in ea and ea == eb)):
        reasons.append("Duplicate identity is not clear from matching verified contact identifiers")
    for key in ("name", "address", "gstNo", "phone", "email", "contactPerson", "state", "stateCode", "site", "notes"):
        normalise = _phone if key == "phone" else lambda x: " ".join(str(x or "").casefold().split())
        value = normalise(row.get(key))
        if value and value != normalise(survivor.get(key)):
            reasons.append(f"Candidate has distinct {key} data")
    reasons.extend(_evidence_reasons(CUSTOMER_CHECKS, evidence))
    return _result(pid, reasons)


def workspace_review(active_gst: str, owner_gst: str, *, offset: int = 0) -> dict[str, Any]:
    """Bounded, read-only review of the current owner's indexed records.

    Previously published/printed history is not completely observable. This
    report surfaces possible empty drafts; it never approves deletion.
    """
    from collections import Counter
    from WEOS.factory.company_index import load_index
    from WEOS.factory.project_store import read_project_for_public_share
    from WEOS.factory.quote_line_versions import collect_snapshots, lines_for_commercial_display

    if not _gst(owner_gst) or _gst(active_gst) != _gst(owner_gst):
        raise PermissionError("Owner workspace required")
    index = load_index(owner_gst)
    scope = [p for p in (index.get("projects") or [])
             if isinstance(p, dict) and _gst(p.get("companyGst")) == _gst(owner_gst)]
    # The summary is just a prefilter. Always recheck the authoritative project.
    candidates = [p for p in scope if str(p.get("status") or "").lower() in {"draft", "unused"}
                  and p.get("lineCount") == 0 and p.get("packageQuoteCount", 0) == 0]
    candidates.sort(key=lambda p: str(p.get("projectId") or ""))
    checked, review, kept = 0, [], 0
    now = datetime.now(timezone.utc)
    for row in candidates[offset:offset + 40]:
        checked += 1
        pid = str(row.get("projectId") or "")
        if not re.fullmatch(r"PRJ-[A-Z0-9-]{1,80}", pid):
            kept += 1
            continue
        try:
            doc = read_project_for_public_share(pid)
            basic = quote_candidate(doc, active_gst=active_gst, owner_gst=owner_gst, now=now)
            if (not basic["id"] or _age_reasons(doc, now, ("createdAt", "updatedAt"))
                or str(doc.get("status") or "").lower() not in {"draft", "unused"}
                or any(doc.get(k) for k in QUOTE_PRODUCT_KEYS | QUOTE_PROTECTED_KEYS)
                or collect_snapshots(doc) or lines_for_commercial_display(doc)):
                kept += 1
                continue
            review.append({
                "quoteNumber": str(doc.get("quotationId") or doc.get("projectId") or "")[:80],
                "lastUpdated": str(doc.get("updatedAt") or "")[:10],
                "status": "Possible empty draft — previous sharing and linked records not verified",
            })
        except Exception:
            kept += 1
    # Same phone may be a second project, site alias or real contact; report
    # duplicates only as a signal, never as deletable accounts.
    groups = Counter(_phone(p.get("phone")) for p in (index.get("customers") or [])
                     if isinstance(p, dict) and _gst(p.get("companyGst")) == _gst(owner_gst)
                     and len(_phone(p.get("phone"))) >= 10)
    return {"indexedProjects": len(scope), "possiblyEmptyIndexed": len(candidates),
            "checked": checked, "kept": kept, "review": review, "offset": offset,
            "hasMore": offset + checked < len(candidates),
            "sharedPhoneGroups": sum(count > 1 for count in groups.values()),
            "indexReady": index.get("ready") is True, "deleted": 0}
