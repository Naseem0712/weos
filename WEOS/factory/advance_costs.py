"""Private quote costing and worker payment journal.

Customer advances, invoices and QR records remain independent of this journal.
Amounts are net of recoverable GST. Journal amounts are nonnegative; the kind
determines whether an adjustment reduces or increases internal revenue.
"""
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID
import unicodedata
import re

from WEOS.db import durable_store
from WEOS.factory.ledger_store import CONFIRMED_STATUSES

_KIND = "advance_costs"
_CENT = Decimal("0.01")
_ZERO = Decimal(0)
_MAX = Decimal("999999999999.99")
_KINDS = {"expense", "labour-deal", "labour-payment", "overhead", "extra-income", "revenue-deduction"}


class AdvanceConflict(ValueError):
    """The submitted action does not match a current quote or ledger entry."""


def _money(value, label="Amount", *, signed=False):
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label} is required.")
    raw = str(value).strip()
    if len(raw) > 36 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?", raw):
        raise ValueError(f"Enter a valid {label.lower()}.")
    try:
        number = Decimal(raw)
        if not number.is_finite() or abs(number) > _MAX or (not signed and number < 0):
            raise ValueError(f"Enter a valid {label.lower()}.")
        return number.quantize(_CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"Enter a valid {label.lower()}.") from exc


def _n(value):
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _text(value):
    return " ".join(str(value or "").split())


def _worker(value):
    return unicodedata.normalize("NFKC", _text(value)).casefold()


def quote_id(doc):
    return str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip()


def _check_quote(doc, selected):
    qid = quote_id(doc)
    if not qid or doc.get("offlineUnissued") or qid != str(selected or "").strip():
        raise AdvanceConflict("Select the current saved quote number.")
    return qid


def _prefix(company):
    return f"advance-costs:{company}:"


def _currency(company, doc):
    from WEOS.factory.company_store import load_company_by_gst
    from WEOS.factory.currency import resolve_currency

    # Existing project files may not yet contain an explicit currency.
    if any(doc.get(k) for k in ("currency","currencyCode","currency_code","moneyCurrency")):
        return resolve_currency(doc)
    profile = load_company_by_gst(company, strict=True)
    if not profile:
        raise ConnectionError("Workspace currency unavailable.")
    return resolve_currency(doc, doc.get("lastCalculation"), profile)


def _key(company, doc, qid):
    p = str(doc["projectId"])
    return f"{_prefix(company)}{len(p)}:{p}:{qid}"


def normalize_request(body):
    kind = body["kind"]
    if kind not in _KINDS:
        raise ValueError("Choose an entry type.")
    try:
        rid = str(UUID(str(body["requestId"])))
        date_text = date.fromisoformat(str(body["date"])).isoformat()
        if date_text != str(body["date"]):
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise ValueError("Enter a valid entry date and request ID.") from exc

    name, category = _text(body.get("name")), _text(body.get("category"))
    row = {"id": rid, "date": date_text, "kind": kind, "name": name,
           "category": category, "note": _text(body.get("note"))}
    items = body.get("items") or []
    if items:
        if kind != "expense":
            raise ValueError("Multiple items can only be added to an expense.")
        parts = []
        for item in items:
            item_name, item_category = _text(item.get("name")), _text(item.get("category"))
            amount = _money(item.get("amount"))
            if not item_name or not item_category or amount <= 0:
                raise ValueError("Enter a category, item name and positive amount on every row.")
            parts.append({"name": item_name, "category": item_category, "amount": _n(amount)})
        total = sum((_money(i["amount"]) for i in parts), _ZERO)
        if total > _MAX:
            raise ValueError("Expense batch total is too large.")
        row.update(name=name or "Multiple expenses", category=category or "Multiple",
                   amount=_n(total), items=parts)
    else:
        if kind == "expense" and not category:
            raise ValueError("Choose an expense category.")
        has_area = body.get("area") not in (None, "")
        has_rate = body.get("rate") not in (None, "")
        if has_area or has_rate:
            if kind != "labour-deal" or not has_area or not has_rate:
                raise ValueError("Enter both area and rate for an area-based labour agreement.")
            area = _money(body["area"], "Area")
            rate = _money(body["rate"], "Rate")
            if area <= 0 or rate <= 0:
                raise ValueError("Area and rate must be positive.")
            amount = _money(area * rate)
            row.update(area=_n(area), rate=_n(rate))
        else:
            amount = _money(body.get("amount"))
        if amount <= 0:
            raise ValueError("Enter a positive amount.")
        if kind not in {"labour-deal", "labour-payment"} and not name:
            raise ValueError("Add a name or description for this entry.")
        row["amount"] = _n(amount)
    if kind in {"labour-deal", "labour-payment"}:
        worker = _text(body.get("worker"))
        if not worker:
            raise ValueError("Enter the worker or contractor name.")
        row.update(worker=worker, name=name or worker)
        if kind == "labour-deal":
            scope = body.get("scope")
            if scope not in {"supply", "installation", "both"}:
                raise ValueError("Choose supply, installation, or both.")
            row.update(scope=scope, installer=_text(body.get("installer")))
        else:
            picked = _text(body.get("dealId"))
            if picked:
                row["dealId"] = picked
    return row


def _bound_payment(row, previous):
    if row["kind"] != "labour-payment":
        return row
    key = _worker(row.get("worker"))
    deals = [d for d in previous if d["kind"] == "labour-deal" and _worker(d["worker"]) == key]
    picked = row.get("dealId")
    if picked and not any(d["id"] == picked for d in deals):
        raise AdvanceConflict("Choose an agreement belonging to this worker and quote.")
    if not picked and len(deals) > 1:
        raise AdvanceConflict("Choose which labour agreement this payment is for.")
    if not picked and len(deals) == 1:
        return dict(row, dealId=deals[0]["id"])
    return row


def _rows(company, doc, qid, currency):
    payload = durable_store.get_json(_key(company, doc, qid), strict=True)
    if payload is None:
        return []
    if not isinstance(payload, dict) or payload.get("company") != company or payload.get("quoteId") != qid or payload.get("projectId") != doc.get("projectId"):
        raise RuntimeError("Stored costing ledger does not match the selected quote.")
    if payload.get("currency") != currency:
        raise AdvanceConflict("The quote currency changed. Reconcile the existing ledger before editing.")
    return payload["entries"]


def record_entry(company, doc, body):
    qid = _check_quote(doc, body["quoteId"])
    currency = _currency(company, doc)
    if body.get("currency") and body["currency"].upper() != currency:
        raise AdvanceConflict("The quote currency changed. Refresh and enter the amount in the current currency.")
    initial = normalize_request(body)
    if str(doc.get("status") or "").lower() in {"archived", "cancelled", "canceled", "superseded", "rejected"}:
        raise AdvanceConflict("This quote is closed. Existing entries can still be viewed.")
    if initial["kind"] in {"extra-income", "revenue-deduction"} and str(doc.get("status") or "").lower() not in CONFIRMED_STATUSES:
        raise AdvanceConflict("Approve the quote before adding a revenue correction.")
    def append(payload, _session):
        key = dict(company=company, projectId=doc["projectId"], quoteId=qid)
        if payload is not None and any(payload.get(k) != v for k, v in key.items()):
            raise RuntimeError("Stored costing ledger does not match the selected quote.")
        if payload is not None and payload.get("currency") != currency:
            raise AdvanceConflict("The quote currency changed. Reconcile the existing ledger before editing.")
        entries = (payload or {}).get("entries") or []
        existing = next((x for x in entries if x["id"] == initial["id"]), None)
        if existing:
            if existing.get("_request") != initial:
                raise AdvanceConflict("That save request was already used for different details.")
            return payload
        if len(entries) >= 10000:
            raise AdvanceConflict("This quote reached the ledger entry limit.")
        row = _bound_payment(initial, entries)
        return dict(key, currency=currency, projectName=_text(doc.get("name")), customer=_text(doc.get("customer")),
                    entries=[*entries, dict(row, _request=initial,
                                          createdAt=datetime.now(timezone.utc).isoformat())])
    result = durable_store.mutate_json(_key(company, doc, qid), _KIND, append, create=True)
    return result["entries"]


def labour_breakdown(entries):
    groups = {}
    for row in entries:
        if row["kind"] not in {"labour-deal", "labour-payment"}:
            continue
        key = _worker(row["worker"])
        g = groups.setdefault(key, {"name":row["worker"], "deals":{}, "payments":[]})
        if row["kind"] == "labour-deal":
            g["deals"][row["id"]] = row
        else:
            g["payments"].append(row)
    workers = []
    for worker_key, g in groups.items():
        deal_totals = {deal_id: _ZERO for deal_id in g["deals"]}
        unassigned = _ZERO
        for payment in g["payments"]:
            deal_id = payment.get("dealId")
            if not deal_id and len(deal_totals) == 1:
                deal_id = next(iter(deal_totals))
            if deal_id in deal_totals:
                deal_totals[deal_id] += _money(payment["amount"])
            else:
                unassigned += _money(payment["amount"])
        roles = []
        agreed = paid = due = credit = _ZERO
        for deal_id, deal in g["deals"].items():
            amount = _money(deal["amount"])
            sent = deal_totals[deal_id]
            delta = amount - sent
            agreed += amount
            paid += sent
            due += max(_ZERO, delta)
            credit += max(_ZERO, -delta)
            roles.append({"id":deal_id, "scope":deal["scope"], "installer":deal.get("installer",""),
                          "name":deal["name"], "agreed":_n(amount), "paid":_n(sent),
                          "balance":_n(delta), "due":_n(max(_ZERO,delta)),
                          "overpaid":_n(max(_ZERO,-delta))})
        # Unallocated payments are already made; when there are agreements
        # they are separately identified rather than netted against any deal.
        workers.append({"key":worker_key, "name":g["name"], "agreed":_n(agreed), "paid":_n(paid+unassigned),
                        "balance":_n(agreed-paid-unassigned), "due":_n(due), "overpaid":_n(credit),
                        "unassigned":_n(unassigned), "roles":roles})
    return sorted(workers, key=lambda w: w["key"])


def commercial_revenue(doc):
    from WEOS.factory.order_account import additions, quote_values

    is_approved = str(doc.get("status") or "").lower() in CONFIRMED_STATUSES
    if not is_approved:
        return False, None, _ZERO, "Awaiting approval"
    terms = doc.get("orderTerms") or {}
    gross, gst = terms.get("approvedAmount"), terms.get("includedGst")
    if gross is None or gst is None:
        # Do not assume a custom approved figure has zero GST, or borrow
        # the GST from the undiscounted original quote.
        if gross is not None or gst is not None:
            return True, None, _ZERO, "Approved amount or included GST needs review"
        calc = doc.get("lastCalculation") or {}
        breakdown = calc.get("commercialBreakdown") or (calc.get("combined") or {}).get("commercialBreakdown") or {}
        if breakdown.get("gstAmount") is None and not doc.get("quoteCharges"):
            return True, None, _ZERO, "Approved amount or included GST needs review"
        values = quote_values(doc)
        gross, gst = values["totalGrand"], values["totalGst"]
    approved_total, tax = _money(gross), _money(gst)
    if tax > approved_total:
        return True, None, _ZERO, "Approved amount or included GST needs review"
    adjustments = _ZERO
    qid = quote_id(doc)
    for row in additions(str(doc["projectId"])):
        if row.get("quoteId") and row["quoteId"] != qid:
            continue
        tax_amount = row.get("gstAmount")
        if tax_amount is None:
            return True, None, _ZERO, "GST on a customer order adjustment needs review"
        adjustments += _money(row["amount"], signed=True) - _money(tax_amount, signed=True)
    return True, approved_total - tax, adjustments, None


def quote_costs(company, doc, selected, *, entries=None):
    qid = _check_quote(doc, selected)
    currency = _currency(company, doc)
    if entries is None:
        entries = _rows(company, doc, qid, currency)
    approved, base_revenue, customer_adjustments, unavailable = commercial_revenue(doc)
    amounts = {kind:sum((_money(e["amount"]) for e in entries if e["kind"] == kind),_ZERO) for kind in _KINDS}
    workers = labour_breakdown(entries)
    committed = amounts["labour-deal"]
    paid = amounts["labour-payment"]
    labour_cost = committed + sum((_money(w["overpaid"]) + _money(w["unassigned"]) for w in workers),_ZERO)
    internal = amounts["extra-income"] - amounts["revenue-deduction"]
    revenue = base_revenue + customer_adjustments + internal if base_revenue is not None else None
    expenses = amounts["expense"] + amounts["overhead"]
    total_cost = expenses + labour_cost
    uncertain_labour = any(w["unassigned"] and w["roles"] for w in workers)
    profit = revenue - total_cost if revenue is not None and not uncertain_labour else None
    return {"quoteId":qid, "projectId":doc["projectId"], "approved":approved, "basis":"ex-GST", "currency":currency,
            "projectName":_text(doc.get("name")), "customer":_text(doc.get("customer")),
            "revenue":None if revenue is None else _n(revenue),
            "baseRevenue":None if base_revenue is None else _n(base_revenue),
            "adjustments":_n(customer_adjustments+internal), "customerAdjustments":_n(customer_adjustments), "orderAdjustments":_n(customer_adjustments),
            "internalAdjustments":_n(internal), "extraIncome":_n(amounts["extra-income"]),
            "revenueDeductions":_n(amounts["revenue-deduction"]),
            "revenueUnavailableReason":unavailable, "expenses":_n(expenses),
            "overheadCost":_n(amounts["overhead"]), "labourCommitted":_n(committed), "labourPaid":_n(paid),
            "labourCost":_n(labour_cost), "totalCost":_n(total_cost), "labourNeedsAllocation":uncertain_labour,
            "profit":None if profit is None else _n(profit),
            "margin":_n(profit/revenue*100) if profit is not None and revenue > 0 else None,
            "workers":workers, "entries":[{k:v for k,v in e.items() if k != "_request"} for e in reversed(entries)]}


def tenant_workers(company):
    from sqlalchemy import select
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    if not init_db().get("ok"):
        raise ConnectionError("Workspace storage unavailable.")
    prefix = _prefix(company)
    with session_scope() as session:
        journals = list(session.scalars(select(DurableRecord.payload)
                            .where(DurableRecord.kind == _KIND,
                                   DurableRecord.key.startswith(prefix, autoescape=True))))
    return summarize_workers(company, journals)


def summarize_workers(company, journals):
    groups = {}
    columns = ("agreed","paid","balance","due","overpaid","unassigned")
    for j in journals:
        if not isinstance(j, Mapping) or j.get("company") != company:
            continue
        for w in labour_breakdown(j.get("entries") or []):
            currency = j["currency"]
            g = groups.setdefault((w["key"],currency), {"name":w["name"],"currency":currency,"projects":[]})
            g["projects"].append({"projectId":j["projectId"],"quoteId":j["quoteId"],
                                  "projectName":j["projectName"],"customer":j.get("customer",""),"currency":currency,
                                  **{k:w[k] for k in columns},"roles":w["roles"]})
    for g in groups.values():
        for c in columns:
            g[c] = _n(sum((_money(row[c], signed=True) for row in g["projects"]), _ZERO))
        g["projects"].sort(key=lambda p:(p["projectName"].casefold(), p["quoteId"]))
    return {"workers":[groups[k] for k in sorted(groups)]}
