"""Master Ledger — one client, many projects.

Customer lookup can find more than one payer; payments belong to an
explicit project. Signed quotes use the same approved amount and later
adjustments as the exact vendor and verified customer order accounts.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from WEOS.factory.package_quote import package_money_for_doc

_log = logging.getLogger("weos.master_ledger")


def _money(n: Any) -> float:
    try:
        if n is None or n == "":
            return 0.0
        return round(float(n), 2)
    except (TypeError, ValueError):
        return 0.0


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _norm_qid(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").strip()).upper()


def _blob(doc: Mapping[str, Any]) -> str:
    bits = [
        doc.get("projectId"),
        doc.get("name"),
        doc.get("customer"),
        doc.get("customerMobile"),
        doc.get("quotationId"),
        doc.get("masterJobId"),
        doc.get("customerAddress"),
    ]
    for q in doc.get("packageQuotes") or []:
        if isinstance(q, Mapping):
            bits.append(q.get("quotationId"))
            bits.append(q.get("id"))
    return " ".join(str(b or "") for b in bits).lower()


def match_master_query(doc: Mapping[str, Any] | None, query: str) -> bool:
    """True when this project belongs to the search (name / mobile / quote no)."""
    if not isinstance(doc, Mapping):
        return False
    q = str(query or "").strip()
    if not q:
        return False
    blob = _blob(doc)
    if q.lower() in blob:
        return True
    digits = _digits(q)
    mob = _digits(doc.get("customerMobile"))
    if digits and len(digits) >= 7 and mob and (digits in mob or mob in digits):
        return True
    want = _norm_qid(q)
    if want and _norm_qid(doc.get("quotationId")) == want:
        return True
    for pq in doc.get("packageQuotes") or []:
        if isinstance(pq, Mapping) and want and _norm_qid(pq.get("quotationId")) == want:
            return True
    return False


def customer_group_key(doc: Mapping[str, Any] | None) -> str:
    """Group by bill-to identity, not an architect's shared phone alone."""
    from WEOS.factory.company_index import mobile_lookup_key

    if not isinstance(doc, Mapping):
        return ""
    name = " ".join(str(doc.get("customer") or "").casefold().split())
    gst = str(doc.get("customerGst") or "").strip().upper()
    if gst:
        return "gst:" + gst
    mobile = mobile_lookup_key(doc.get("customerMobile"))
    if name and mobile:
        return "m:" + mobile + "|n:" + name
    # A name alone or a shared number alone cannot identify a billing party.
    pid = str(doc.get("projectId") or "").strip()
    return "p:" + pid if pid else ""


def same_customer(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None) -> bool:
    ka, kb = customer_group_key(a), customer_group_key(b)
    return bool(ka and kb and ka == kb)


def _company_ok(doc: Mapping[str, Any], company_gst: str | None) -> bool:
    if not company_gst:
        return True
    try:
        from WEOS.factory.project_store import _belongs_to_company, _norm_company_gst

        return _belongs_to_company(doc, _norm_company_gst(company_gst), include_unscoped=False)
    except Exception:
        return False


def _cart_quote_row(doc: Mapping[str, Any]) -> dict[str, Any] | None:
    from WEOS.factory.project_store import cart_quote_money
    from WEOS.factory.quote_line_versions import lines_for_commercial_display

    lines = lines_for_commercial_display(doc)
    pkg = package_money_for_doc(doc)
    money = cart_quote_money(doc)
    cart_grand = _money(money.get("totalGrand"))
    has_lines = len(lines) > 0
    qid = str(doc.get("quotationId") or "").strip() or None
    # A saved quote number is a quote even before lines are priced. Package-only
    # jobs still hide the empty cart row so outside quotes are not double-counted.
    if not has_lines and cart_grand <= 0 and not qid:
        return None
    if not has_lines and cart_grand <= 0 and pkg.get("quoteCount"):
        return None
    pid = str(doc.get("projectId") or "").strip()
    try:
        current_ver = int(doc.get("version") or 1)
        ver = int(doc.get("approvedVersion") or current_ver)
    except (TypeError, ValueError):
        ver = current_ver = 1
    status = str(doc.get("status") or "draft")
    return {
        "id": f"cart:{pid}" if pid else "cart",
        "kind": "weos",
        "projectId": doc.get("projectId"),
        "quotationId": qid,
        "name": doc.get("name"),
        "status": status,
        "version": ver,
        "currentVersion": current_ver,
        "versionLabel": f"v{ver}" + (" · approved" if status.strip().lower() == "approved" else ""),
        "lineCount": len(lines),
        "totalTaxable": _money(money.get("totalTaxable")),
        "gstAmount": _money(money.get("totalGst")),
        "totalGrand": cart_grand,
        "projectValue": cart_grand,
        "gstMode": "exclude",
        "gstPercent": money.get("gstPercent"),
        "items": [],
    }


def job_quote_rows(docs: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for doc in docs:
        cart = _cart_quote_row(doc)
        if cart:
            rows.append(cart)
        try:
            from WEOS.factory.project_store import cart_quote_money
            from WEOS.factory.quote_line_versions import version_quote_rows

            pid = str(doc.get("projectId") or "").strip()
            for snap in version_quote_rows(doc):
                shadow = {
                    "lines": snap.get("lines") or [],
                    "status": "draft",
                    "quoteDiscount": doc.get("quoteDiscount"),
                    "projectId": pid,
                }
                money = cart_quote_money(shadow)
                grand = _money(money.get("totalGrand"))
                ver = int(snap.get("version") or 0)
                rows.append(
                    {
                        "id": f"cart:{pid}::v{ver}" if pid else f"ver:{ver}",
                        "kind": "version",
                        "projectId": doc.get("projectId"),
                        "quotationId": snap.get("quotationId") or doc.get("quotationId"),
                        "name": doc.get("name"),
                        "status": snap.get("status") or "version",
                        "version": ver,
                        "versionLabel": f"v{ver}" + (" · approved" if snap.get("status") == "approved" else ""),
                        "lineCount": len(snap.get("lines") or []),
                        "totalTaxable": _money(money.get("totalTaxable")),
                        "gstAmount": _money(money.get("totalGst")),
                        "totalGrand": grand,
                        "projectValue": grand,
                        "gstMode": "exclude",
                        "gstPercent": money.get("gstPercent"),
                        "items": [],
                    }
                )
        except Exception:
            pass
        pkg = package_money_for_doc(doc)
        for q in pkg.get("quotes") or []:
            rows.append(
                {
                    "id": q.get("id"),
                    "kind": "package",
                    "projectId": doc.get("projectId"),
                    "quotationId": q.get("quotationId"),
                    "name": doc.get("name"),
                    "status": doc.get("status"),
                    "note": q.get("note"),
                    "items": q.get("items") or [],
                    "totalTaxable": _money(q.get("totalTaxable")),
                    "gstAmount": _money(q.get("gstAmount")),
                    "totalGrand": _money(q.get("projectValue")),
                    "projectValue": _money(q.get("projectValue")),
                    "gstMode": q.get("gstMode"),
                    "gstPercent": q.get("gstPercent"),
                    "attachmentName": q.get("attachmentName"),
                    "attachmentKey": q.get("attachmentKey"),
                    "attachments": q.get("attachments") or [],
                }
            )
    return rows


def _internal_quote_ids(quotes: list[Mapping[str, Any]]) -> list[str]:
    out: list[str] = []
    for q in quotes:
        qid = str(q.get("id") or "").strip()
        if qid:
            out.append(qid)
        # Bind advances to this project+internal id only.
        pid = str(q.get("projectId") or "").strip()
        if pid and qid:
            out.append(f"{pid}:{qid}")
        if qid == "cart" and pid:
            out.append("cart")
            out.append(f"cart:{pid}")
    return out


def _advances_for_job(
    project_ids: list[str],
    quotes: list[Mapping[str, Any]],
    *,
    company_gst: str | None = None,
) -> list[dict[str, Any]]:
    from WEOS.factory.ledger_store import list_advances_for_projects, list_advances_for_quote_ids

    pids = set(project_ids)
    # A legacy advance with no project can only be attributed if it has one
    # unambiguous project-qualified quote ID. Never resolve by payer name.
    qualified = {
        qid for qid in _internal_quote_ids(quotes)
        if any(qid.startswith((pid + ":", "cart:" + pid + "::")) or qid == "cart:" + pid for pid in pids)
    }
    scope = str(company_gst or "").strip().upper()
    by_id: dict[int, dict[str, Any]] = {}

    def include(row: dict[str, Any]) -> None:
        pid = str(row.get("projectId") or "").strip()
        gst = str(row.get("companyGst") or "").strip().upper()
        if scope and gst and gst != scope:
            return
        if pid:
            if pid not in pids:
                return
        elif str(row.get("quoteId") or "").strip() not in qualified or (scope and gst != scope):
            return
        if row.get("id") is not None:
            by_id[int(row["id"])] = row

    for row in list_advances_for_projects(project_ids):
        include(row)
    for row in list_advances_for_quote_ids(sorted(qualified)):
        include(row)
    return sorted(by_id.values(), key=lambda a: (str(a.get("paidAt") or ""), int(a["id"])))


def _load_job_docs(
    seed: Mapping[str, Any],
    *,
    company_gst: str | None,
    include_siblings: bool = True,
) -> list[dict[str, Any]]:
    """Load this project, or every job for the same mobile (one client)."""
    from WEOS.factory.project_store import list_projects, load_project

    seed_id = str(seed.get("projectId") or "").strip()
    key = customer_group_key(seed)
    ids = {seed_id} if seed_id else set()
    if include_siblings:
        try:
            rows = list_projects(
                include_archived=True,
                company_gst=company_gst,
                include_unscoped=False,
            )
        except Exception:
            rows = []
        for row in rows:
            rid = str(row.get("projectId") or "").strip()
            if key and customer_group_key(row) == key:
                ids.add(rid)
            elif same_customer(seed, row):
                ids.add(rid)
    docs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pid in ids:
        if not pid or pid in seen:
            continue
        seen.add(pid)
        try:
            doc = load_project(pid)
        except FileNotFoundError:
            if pid == seed_id and isinstance(seed, dict):
                doc = dict(seed)
            else:
                continue
        if not _company_ok(doc, company_gst):
            continue
        if include_siblings and key and customer_group_key(doc) not in {key, ""} and not same_customer(seed, doc):
            if pid != seed_id:
                continue
        docs.append(doc)
    if not docs and isinstance(seed, dict):
        docs = [dict(seed)]
    docs.sort(key=lambda d: str(d.get("createdAt") or d.get("updatedAt") or ""))
    return docs


def _running_advances(advances: list[dict[str, Any]], project_value: float) -> list[dict[str, Any]]:
    running = 0.0
    out: list[dict[str, Any]] = []
    for a in advances:
        amt = _money(a.get("amount"))
        running = round(running + amt, 2)
        row = dict(a)
        row["runningAdvance"] = running
        row["balanceAfter"] = round(project_value - running, 2)
        out.append(row)
    return out


def _project_summary(doc: Mapping[str, Any], *, company_gst: str | None = None) -> dict[str, Any]:
    one = ledger_from_docs([doc], company_gst=company_gst)
    t = one.get("totals") or {}
    disc = doc.get("quoteDiscount") if isinstance(doc.get("quoteDiscount"), Mapping) else {}
    return {
        "projectId": doc.get("projectId"),
        "quotationId": doc.get("quotationId") or doc.get("projectId"),
        "name": doc.get("name"),
        "status": doc.get("status"),
        "quoteCount": one.get("quoteCount"),
        "projectValue": t.get("projectValue"),
        "totalAdvances": t.get("totalAdvances"),
        "runningBalance": t.get("runningBalance"),
        "closingBalance": t.get("closingBalance"),
        "balance": t.get("balance"),
        "discountMode": (disc or {}).get("mode") or "off",
        "discountAmount": t.get("discountAmount"),
    }


def _signed_ledger_value(doc: Mapping[str, Any]) -> dict[str, Any] | None:
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    from WEOS.factory.order_account import build_account

    terms = doc.get("orderTerms")
    if (str(doc.get("status") or "").strip().lower() not in CONFIRMED_STATUSES
            or not isinstance(terms, Mapping) or terms.get("approvedAmount") is None):
        return None
    return build_account(doc, [])


def ledger_from_docs(docs: list[Mapping[str, Any]], *, company_gst: str | None = None) -> dict[str, Any]:
    from WEOS.factory.project_store import live_quote_money

    quotes = job_quote_rows(list(docs))
    pids = [str(d.get("projectId") or "") for d in docs if d.get("projectId")]
    taxable = 0.0
    gst_amt = 0.0
    value = 0.0
    disc_cut = 0.0
    net_adjustments = 0.0
    adjustment_gst = 0.0
    signed_amount = 0.0
    legacy_review: list[str] = []
    order_adjustments = []
    for d in docs:
        account = _signed_ledger_value(d)
        if account is not None and len(docs) == 1:
            order_adjustments = account["additions"]
        if account is not None and package_money_for_doc(d).get("quoteCount"):
            # Old external quotes lack an explicit included-in-deal marker.
            # Never silently drop those amounts or add them to a signed deal twice.
            legacy_review.append(str(d.get("projectId") or ""))
            account = None
        if account is not None:
            terms = account["terms"]
            signed = _money(terms["approvedAmount"])
            signed_gst = _money(terms["includedGst"])
            signed_amount += signed
            value += _money(account["total"])
            net_adjustments += _money(account["addedTotal"])
            adjustment_gst += sum(_money(row.get("gstAmount")) for row in account["additions"])
            taxable += round(signed - signed_gst, 2)
            gst_amt += signed_gst
            deal = account.get("deal") or {}
            if deal.get("kind") == "discount":
                disc_cut += _money(deal.get("difference"))
            pid = str(d.get("projectId") or "")
            for quote in quotes:
                if str(quote.get("projectId") or "") != pid:
                    continue
                if quote["kind"] == "weos":
                    quote.update(
                        originalQuote=deal.get("original"), approvedAmount=signed,
                        netAdjustments=account["addedTotal"], totalGrand=account["total"],
                        projectValue=account["total"], totalTaxable=round(signed - signed_gst, 2),
                        gstAmount=signed_gst, status=d.get("status"),
                    )
            continue
        parts = live_quote_money(d)
        taxable += _money(parts.get("totalTaxable"))
        gst_amt += _money(parts.get("totalGst") if parts.get("totalGst") is not None else parts.get("gstAmount"))
        value += _money(parts.get("totalGrand") if parts.get("totalGrand") is not None else parts.get("projectValue"))
        disc_cut += _money(parts.get("discountAmount"))
    taxable = round(taxable, 2)
    gst_amt = round(gst_amt, 2)
    value = round(value, 2)
    advances = _running_advances(
        _advances_for_job(pids, quotes, company_gst=company_gst or (docs[0].get("companyGst") if docs else None)),
        value,
    )
    adv_total = round(sum(_money(a.get("amount")) for a in advances), 2)
    closing = round(value - adv_total, 2)
    running = closing
    if advances:
        running = _money(advances[-1].get("balanceAfter"))
    seed = docs[0] if docs else {}
    return {
        "kind": "master",
        "masterJobId": str(seed.get("masterJobId") or seed.get("projectId") or ""),
        "customerGroupKey": customer_group_key(seed),
        "projectId": seed.get("projectId"),
        "quotationId": seed.get("quotationId") or seed.get("projectId"),
        "projectIds": pids,
        "name": seed.get("name"),
        "customer": seed.get("customer"),
        "customerMobile": seed.get("customerMobile"),
        "customerAddress": seed.get("customerAddress"),
        "customerGst": seed.get("customerGst"),
        "companyGst": seed.get("companyGst") or company_gst,
        "quotes": quotes,
        "quoteCount": len(quotes),
        "advances": advances,
        "advanceCount": len(advances),
        "legacyBalanceReview": legacy_review,
        "orderAdjustments": order_adjustments,
        "quoteDiscount": seed.get("quoteDiscount") if isinstance(seed.get("quoteDiscount"), Mapping) else {"mode": "off"},
        "totals": {
            "totalTaxable": taxable,
            "totalGst": gst_amt,
            "gstAmount": gst_amt,
            "totalGrand": value,
            "projectValue": value,
            "totalAdvances": adv_total,
            "runningBalance": running,
            "closingBalance": closing,
            "balance": closing,
            "discountAmount": round(disc_cut, 2),
            "approvedAmount": round(signed_amount, 2),
            "netAdjustments": round(net_adjustments, 2),
            "adjustmentGst": round(adjustment_gst, 2),
            "currency": "INR",
        },
        "asOf": datetime.now(timezone.utc).isoformat(),
    }


def _stamp_scope(led: dict[str, Any], docs: list[Mapping[str, Any]], *, scope: str, company_gst: str | None) -> dict[str, Any]:
    led["scope"] = scope
    led["projects"] = [_project_summary(d, company_gst=company_gst) for d in docs]
    return led


def build_master_ledger(
    *,
    q: str | None = None,
    project_id: str | None = None,
    company_gst: str | None = None,
) -> dict[str, Any]:
    """Search by mobile = one client (all projects). Open a project id = that job only."""
    from WEOS.factory.project_store import list_projects, load_project

    gst = (company_gst or "").strip() or None
    if project_id:
        doc = load_project(str(project_id).strip())
        if not _company_ok(doc, gst):
            raise PermissionError("Project is not in this company workspace")
        project_docs = _load_job_docs(doc, company_gst=gst, include_siblings=False)
        client_docs = _load_job_docs(doc, company_gst=gst, include_siblings=True)
        led = ledger_from_docs(project_docs, company_gst=gst)
        _stamp_scope(led, client_docs, scope="project", company_gst=gst)
        client_led = ledger_from_docs(client_docs, company_gst=gst)
        led["clientTotals"] = client_led.get("totals")
        led["clientQuoteCount"] = client_led.get("quoteCount")
        return {"matches": [_match_row(doc, client_led)], "ledger": led}

    query = str(q or "").strip()
    if not query:
        return {"matches": [], "ledger": None, "needQuery": True}

    rows = list_projects(
        q=None,
        include_archived=True,
        company_gst=gst,
        include_unscoped=False,
    )
    hits: list[dict[str, Any]] = []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        pid = str(row.get("projectId") or "").strip()
        if not pid:
            continue
        try:
            doc = load_project(pid)
        except FileNotFoundError:
            continue
        if not _company_ok(doc, gst):
            continue
        if not match_master_query(doc, query):
            continue
        grouped.setdefault(customer_group_key(doc) or pid, []).append(doc)

    for docs in grouped.values():
        led = ledger_from_docs(docs, company_gst=gst)
        _stamp_scope(led, docs, scope="client", company_gst=gst)
        hits.append(_match_row(docs[0], led))

    hits.sort(key=lambda r: str(r.get("updatedAt") or ""), reverse=True)
    ledger = None
    if len(hits) == 1:
        key = hits[0].get("customerGroupKey") or customer_group_key(hits[0])
        docs = grouped.get(key) or grouped.get(hits[0].get("projectId") or "")
        if docs:
            ledger = ledger_from_docs(docs, company_gst=gst)
            _stamp_scope(ledger, docs, scope="client", company_gst=gst)
        else:
            try:
                one = load_project(hits[0]["projectId"])
                docs = _load_job_docs(one, company_gst=gst, include_siblings=True)
                ledger = ledger_from_docs(docs, company_gst=gst)
                _stamp_scope(ledger, docs, scope="client", company_gst=gst)
            except FileNotFoundError:
                ledger = None
    return {"matches": hits, "ledger": ledger, "query": query}


def _match_row(doc: Mapping[str, Any], ledger: Mapping[str, Any] | None) -> dict[str, Any]:
    t = (ledger or {}).get("totals") or {}
    return {
        "projectId": doc.get("projectId"),
        "masterJobId": doc.get("masterJobId") or doc.get("projectId"),
        "name": doc.get("name"),
        "customer": doc.get("customer"),
        "customerMobile": doc.get("customerMobile"),
        "quotationId": doc.get("quotationId"),
        "updatedAt": doc.get("updatedAt"),
        "quoteCount": (ledger or {}).get("quoteCount"),
        "projectIds": (ledger or {}).get("projectIds") or [doc.get("projectId")],
        "customerGroupKey": (ledger or {}).get("customerGroupKey") or customer_group_key(doc),
        "projectValue": t.get("projectValue"),
        "totalAdvances": t.get("totalAdvances"),
        "balance": t.get("balance"),
    }
