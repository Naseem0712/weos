"""Private quote costing and worker payment journal.

Customer advances, invoices and QR records remain independent of this journal.
Amounts are net of recoverable GST. Journal amounts are nonnegative; the kind
determines whether an adjustment reduces or increases internal revenue.
"""
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID
import unicodedata
import re

from WEOS.db import durable_store
from WEOS.factory.ledger_store import CONFIRMED_STATUSES

_KIND = "advance_costs"
_LABOUR_KIND = "advance_labour_accounts"
_PAYMENT_STAGES = ("advance", "running", "final")
_CENT = Decimal("0.01")
_ZERO = Decimal(0)
_MAX = Decimal("999999999999.99")
_KINDS = {"expense", "labour-deal", "labour-payment", "labour-handover", "overhead", "extra-income", "revenue-deduction", "profit-close"}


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


def _account_key(company):
    return f"advance-labour-accounts:{company}"


def _account_rows(company, payload):
    if payload is None:
        return []
    if (not isinstance(payload, Mapping) or payload.get("company") != company
            or not isinstance(payload.get("accounts"), list)):
        raise RuntimeError("Stored labour accounts do not match the workspace.")
    return payload["accounts"]


def _public_account(row):
    return {k: row.get(k, "") for k in ("id", "name", "phone", "email", "note", "createdAt", "updatedAt")}


def labour_accounts(company):
    payload = durable_store.get_json(_account_key(company), strict=True)
    rows = _account_rows(company, payload)
    return {"accounts": [_public_account(row) for row in sorted(rows, key=lambda row: (_worker(row["name"]), row["id"]))]}


def get_labour_account(company, worker_id):
    payload = durable_store.get_json(_account_key(company), strict=True)
    return next((_public_account(row) for row in _account_rows(company, payload)
                 if row["id"] == worker_id), None)


def _phone_key(value):
    digits = re.sub("[^0-9]", "", value)
    # Match the same Indian mobile entered with or without the country code.
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 14 and digits.startswith("0091"):
        return digits[4:]
    return digits


def _contacts(body, previous=None):
    previous = previous or {}
    phone = _text(body.get("phone", previous.get("phone")))
    email = _text(body.get("email", previous.get("email"))).casefold()
    note = _text(body.get("note", previous.get("note")))
    if phone and (not re.fullmatch(r"\+?[0-9 ()-]+", phone) or not 7 <= len(_phone_key(phone)) <= 16):
        raise ValueError("Enter a valid phone number or leave it blank.")
    if email:
        local, sep, domain = email.rpartition("@")
        if (not sep or len(local) > 64 or len(email) > 254 or not re.fullmatch(
             r"[a-z0-9!#$%&'*+/=?^_{}|~.-]+", local)
             or local.startswith(".") or local.endswith(".") or ".." in local
             or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain)):
            raise ValueError("Enter a valid registered email or leave it blank.")
    return {"phone":phone,"email":email,"note":note}


def _unique_contacts(rows, details, *, exclude=None):
    phone, email = details["phone"], details["email"]
    others = [row for row in rows if row["id"] != exclude]
    if phone and any(_phone_key(row["phone"]) == _phone_key(phone) for row in others if row.get("phone")):
        raise AdvanceConflict("A labour account already uses this phone number.")
    if email and any(row.get("email", "").casefold() == email for row in others):
        raise AdvanceConflict("A labour account already uses this email address.")


def create_labour_account(company, body):
    account_id = str(UUID(str(body["requestId"])))
    name = _text(body.get("name"))
    if not name:
        raise ValueError("Enter a worker or contractor name.")
    details = {"id":account_id, "name":name, **_contacts(body)}

    def append(payload, _session):
        rows = _account_rows(company, payload)
        existing = next((r for r in rows if r["id"] == account_id), None)
        if existing is not None:
            prior = existing.get("_request", existing)
            if any(prior.get(k, "") != v for k,v in details.items()):
                raise AdvanceConflict("That save request was already used for different account details.")
            return payload
        _unique_contacts(rows, details)
        if any(_worker(row["name"]) == _worker(name) and not (row.get("phone") and details["phone"]) for row in rows):
            raise AdvanceConflict("This name already exists. Use the existing account, or use a distinct display name for another worker.")
        if len(rows) >= 5000:
            raise AdvanceConflict("This workspace reached the labour account limit.")
        now = datetime.now(timezone.utc).isoformat()
        return {"company":company, "accounts":[*rows, dict(details, _request=details, createdAt=now, updatedAt=now)]}

    result = durable_store.mutate_json(_account_key(company), _LABOUR_KIND, append, create=True)
    account = next(r for r in _account_rows(company, result) if r["id"] == account_id)
    return {"account":_public_account(account)}


def update_labour_account(company, worker_id, changes):
    def update(payload, _session):
        rows = _account_rows(company, payload)
        index = next((i for i,row in enumerate(rows) if row["id"] == worker_id), None)
        if index is None:
            raise FileNotFoundError("Labour account not found.")
        existing = rows[index]
        details = _contacts(changes, existing)
        _unique_contacts(rows, details, exclude=worker_id)
        if any(existing.get(k, "") != v for k,v in details.items()):
            account = dict(existing, **details)
            account["updatedAt"] = datetime.now(timezone.utc).isoformat()
            rows = [*rows[:index], account, *rows[index+1:]]
        return {"company":company,"accounts":rows}
    result = durable_store.mutate_json(_account_key(company), _LABOUR_KIND, update)
    return {"account":_public_account(next(r for r in _account_rows(company, result) if r["id"] == worker_id))}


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
    if kind == "profit-close":
        if date_text > datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat():
            raise ValueError("The close date cannot be in the future.")
        if not row["note"] or items or any(body.get(k) not in (None, "") for k in ("amount","rate","area","paymentStage","dealId","workerId")):
            raise ValueError("Confirm all project expenses have been recorded; do not enter an amount.")
        return row
    if kind == "labour-handover":
        if date_text > datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat():
            raise ValueError("The actual handover date cannot be in the future.")
        if items or any(body.get(k) not in (None, "") for k in ("amount","rate","area","paymentStage")):
            raise ValueError("Record the actual handover date separately from payment and pricing.")
        deal_id = _text(body.get("dealId"))
        if not deal_id:
            raise ValueError("Select a saved labour agreement.")
        row["dealId"] = str(UUID(deal_id))
        worker_id = _text(body.get("workerId"))
        if worker_id:
            row["workerId"] = str(UUID(worker_id))
        return row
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
        worker_id = _text(body.get("workerId"))
        if worker_id:
            row["workerId"] = str(UUID(worker_id))
        if kind == "labour-deal":
            if not worker_id:
                raise ValueError("Create or select a Labour Account before assigning the agreement.")
            scope = body.get("scope")
            if scope not in {"supply", "installation", "both"}:
                raise ValueError("Choose supply, installation, or both.")
            row.update(scope=scope, installer=_text(body.get("installer")))
        else:
            picked = _text(body.get("dealId"))
            if not picked:
                raise ValueError("Select the saved labour agreement for this payment.")
            stage = body.get("paymentStage")
            if stage not in _PAYMENT_STAGES:
                raise ValueError("Choose Advance, Running, or Final.")
            row.update(dealId=str(UUID(picked)), paymentStage=stage)
    return row


def _bound_agreement_event(row, previous):
    if row["kind"] not in {"labour-payment", "labour-handover"}:
        return row
    deal = next((d for d in previous if d["kind"] == "labour-deal" and d["id"] == row["dealId"]), None)
    if not deal:
        raise AdvanceConflict("Choose a labour agreement on this quote.")
    if row.get("workerId") and row["workerId"] != deal.get("workerId"):
        raise AdvanceConflict("This agreement belongs to a different labour account.")
    worker = deal["worker"]
    result = dict(row, worker=worker, name=row["name"] or worker)
    if deal.get("workerId"):
        result["workerId"] = deal["workerId"]
    return result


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
    account = None
    if initial["kind"] == "labour-deal":
        account = next((r for r in labour_accounts(company)["accounts"] if r["id"] == initial["workerId"]), None)
        if account is None:
            raise AdvanceConflict("Select a Labour Account from this workspace.")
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
        row = _bound_agreement_event(initial, entries)
        if initial["kind"] == "profit-close":
            snapshot = quote_costs(company, doc, qid, entries=entries)
            if not snapshot["canCloseProfit"] or initial["date"] < str(snapshot["projectHandover"])[:10]:
                raise AdvanceConflict("Record customer handover, settle all labour agreements, and resolve unverified costs before closing profit.")
            row = dict(row, closeRevenue=snapshot["revenue"], closeCost=snapshot["totalCost"],
                       closeHandover=snapshot["projectHandover"])
        if account is not None:
            row = dict(initial, worker=account["name"], name=initial["name"] or account["name"])
        return dict(key, currency=currency, projectName=_text(doc.get("name")), customer=_text(doc.get("customer")),
                    entries=[*entries, dict(row, _request=initial,
                                          createdAt=datetime.now(timezone.utc).isoformat())])
    result = durable_store.mutate_json(_key(company, doc, qid), _KIND, append, create=True)
    return result["entries"]


def _payment_row(payment, deal_id):
    # Older entries retain their original date and value; no invented stage.
    return {k:payment.get(k) for k in ("id","date","paymentStage","name","note","amount")} | {"dealId":deal_id}


def _stages(history):
    keys = (*_PAYMENT_STAGES, "legacy")
    sums = {stage:_ZERO for stage in keys}
    for p in history:
        stage = p["paymentStage"] if p["paymentStage"] in _PAYMENT_STAGES else "legacy"
        sums[stage] += _money(p["amount"])
    return {k:_n(v) for k,v in sums.items()}


def _payment_totals(history):
    paid = _stages(history)
    return {"paidByStage":paid, "totalAdvance":paid["advance"], "totalRunning":paid["running"],
            "totalFinal":paid["final"]}


def labour_breakdown(entries):
    groups = {}
    for row in entries:
        if row["kind"] not in {"labour-deal", "labour-payment", "labour-handover"}:
            continue
        worker_id = row.get("workerId")
        key = f"account:{worker_id}" if worker_id else f"legacy:{_worker(row['worker'])}"
        g = groups.setdefault(key, {"workerId":worker_id, "name":row["worker"], "deals":{}, "payments":[], "handovers":{}})
        if row["kind"] == "labour-deal":
            g["deals"][row["id"]] = row
        elif row["kind"] == "labour-handover":
            # Newest recorded correction wins; earlier entries remain in journal.
            g["handovers"][row["dealId"]] = row["date"]
        else:
            g["payments"].append(row)
    workers = []
    for worker_key, g in groups.items():
        deal_payments = {deal_id: [] for deal_id in g["deals"]}
        unassigned = _ZERO
        unassigned_history = []
        for payment in g["payments"]:
            deal_id = payment.get("dealId")
            # Preserve the original allocation rule only for a historical
            # name-based payment and its one legacy agreement on this quote.
            if not deal_id and not g["workerId"] and len(deal_payments) == 1:
                deal_id = next(iter(deal_payments))
            if deal_id in deal_payments:
                deal_payments[deal_id].append(_payment_row(payment, deal_id))
            else:
                unassigned += _money(payment["amount"])
                unassigned_history.append(_payment_row(payment, None))
        roles = []
        agreed = paid = due = credit = handed_over_due = _ZERO
        for deal_id, deal in g["deals"].items():
            amount = _money(deal["amount"])
            history = sorted(deal_payments[deal_id], key=lambda p: p["date"] or "", reverse=True)
            sent = sum((_money(p["amount"]) for p in history), _ZERO)
            delta = amount - sent
            agreed += amount
            paid += sent
            due += max(_ZERO, delta)
            credit += max(_ZERO, -delta)
            handover = g["handovers"].get(deal_id)
            handover_due = max(_ZERO, delta) if handover else _ZERO
            handed_over_due += handover_due
            area, rate = deal.get("area"), deal.get("rate")
            roles.append({"id":deal_id, "scope":deal["scope"], "installer":deal.get("installer",""),
                          "name":deal["name"], "date":deal.get("date"),
                          "pricingMode":"area-rate" if area is not None and rate is not None else "fixed",
                          "area":area, "rate":rate, "agreed":_n(amount), "paid":_n(sent),
                          "balance":_n(delta), "due":_n(max(_ZERO,delta)),
                          "overpaid":_n(max(_ZERO,-delta)), "handoverDate":handover,
                          "handedOverDue":_n(handover_due), "payments":history, **_payment_totals(history)})
        history = sorted([*unassigned_history, *(p for role in roles for p in role["payments"])],
                         key=lambda p:p["date"] or "", reverse=True)
        workers.append({"key":worker_key, "workerId":g["workerId"], "legacy":not bool(g["workerId"]),
                        "name":g["name"], "agreed":_n(agreed), "paid":_n(paid+unassigned),
                        "balance":_n(agreed-paid-unassigned), "due":_n(due), "overpaid":_n(credit),
                        "unassigned":_n(unassigned), "roles":roles, "paymentHistory":history,
                        "handedOverDue":_n(handed_over_due), **_payment_totals(history)})
    return sorted(workers, key=lambda w:(_worker(w["name"]), w["key"]))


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


def _quote_area(doc):
    """A starting width × height area, only for identifiable native products."""
    from WEOS.factory.line_addons import is_line_cancelled
    from WEOS.factory.line_kind import normalize_product_type

    area = _ZERO
    rect = {"windows","door","casements","telescopic","synchron","fold","sliding","style"}
    for line in doc.get("lines") or []:
        if not isinstance(line, Mapping):
            return None
        if is_line_cancelled(line):
            continue
        opts = line.get("options") or {}
        if not isinstance(opts, Mapping):
            return None
        shower = opts.get("showerQuote") or line.get("shower") or {}
        try:
            raw_qty = line.get("qty", line.get("quantity",1))
            qty = _money(raw_qty, "Quantity")
            if not 1 <= qty <= 10000 or Decimal(str(raw_qty)) != int(qty):
                return None
            if isinstance(shower, Mapping) and shower.get("showerDesigner"):
                per = _money(shower.get("areaSqft"), "Area")
            else:
                kind = normalize_product_type(line.get("productType") or opts.get("productType") or
                                              line.get("system") or opts.get("system") or line.get("product"))
                if kind not in rect:
                    return None
                width = _money(line.get("width"), "Width")
                height = _money(line.get("height"), "Height")
                per = width*height/Decimal("92903.04")
            if per <= 0:
                return None
            area += per*qty
        except ValueError:
            return None
    result = _n(area)
    return result if 0 < result <= float(_MAX) else None


def suggested_counterparty_category(doc):
    """Suggest only obvious homogeneous jobs. Mixed/ambiguous materials need selection."""
    categories = set()
    for line in doc.get("lines") or []:
        if not isinstance(line, Mapping) or line.get("cancelled"):
            continue
        raw = line.get("options")
        opts = raw if isinstance(raw, Mapping) else {}
        product = str(line.get("productType") or opts.get("productType") or line.get("product") or "").casefold()
        material = str(line.get("frameMaterial") or opts.get("frameMaterial") or "").casefold()
        if product == "iron_fabrication" or material in {"iron","ms","mild steel","mild_steel"}:
            categories.add("iron")
        elif material in {"aluminium","aluminum"} or any(k in product for k in ("casement","sliding","telescopic","window","minimul","domal")):
            categories.add("aluminium")
        else:
            categories.add("")
    return next(iter(categories)) if len(categories)==1 else ""


def quote_costs(company, doc, selected, *, entries=None):
    qid = _check_quote(doc, selected)
    currency = _currency(company, doc)
    if entries is None:
        entries = _rows(company, doc, qid, currency)
    approved, base_revenue, customer_adjustments, unavailable = commercial_revenue(doc)
    amounts = {kind:sum((_money(e["amount"]) for e in entries if e["kind"] == kind),_ZERO)
               for kind in _KINDS if kind not in {"labour-handover","profit-close"}}
    workers = labour_breakdown(entries)
    history = [p for w in workers for p in w["paymentHistory"]]
    handover_due = _n(sum((_money(w["handedOverDue"]) for w in workers),_ZERO))
    committed = amounts["labour-deal"]
    paid = amounts["labour-payment"]
    labour_cost = committed + sum((_money(w["overpaid"]) + _money(w["unassigned"]) for w in workers),_ZERO)
    internal = amounts["extra-income"] - amounts["revenue-deduction"]
    revenue = base_revenue + customer_adjustments + internal if base_revenue is not None else None
    expenses = amounts["expense"] + amounts["overhead"]
    total_cost = expenses + labour_cost
    uncertain_labour = any(w["unassigned"] and w["roles"] for w in workers)
    profit = revenue - total_cost if revenue is not None and not uncertain_labour else None
    labour_due = sum((_money(w["due"]) for w in workers), _ZERO)
    cash_cost = expenses + paid
    running_profit = revenue - cash_cost if revenue is not None else None
    project_handover = (doc.get("orderTerms") or {}).get("handoverAt") or (doc.get("orderTerms") or {}).get("installedAt")
    # Installation alone cannot prove all bills are in. The owner explicitly
    # closes the private cost account after settling the known commitments.
    roles = [r for w in workers for r in w["roles"]]
    all_roles_handed_over = all(r.get("handoverDate") for r in roles)
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    can_close = bool(approved and profit is not None and project_handover and str(project_handover)[:10] <= today and labour_due == 0 and
                     all_roles_handed_over and not any(w["unassigned"] for w in workers))
    last = entries[-1] if entries else {}
    closed = bool(can_close and last.get("kind") == "profit-close" and
                  last.get("closeRevenue") == _n(revenue) and last.get("closeCost") == _n(total_cost) and
                  last.get("closeHandover") == project_handover)
    return {"quoteId":qid, "projectId":doc["projectId"], "approved":approved, "basis":"ex-GST", "currency":currency,
            "projectName":_text(doc.get("name")), "customer":_text(doc.get("customer")),
            "quoteArea":_quote_area(doc), "suggestedCounterpartyCategory":suggested_counterparty_category(doc), "handedOverDue":handover_due, **_payment_totals(history),
            "revenue":None if revenue is None else _n(revenue),
            "baseRevenue":None if base_revenue is None else _n(base_revenue),
            "adjustments":_n(customer_adjustments+internal), "customerAdjustments":_n(customer_adjustments), "orderAdjustments":_n(customer_adjustments),
            "internalAdjustments":_n(internal), "extraIncome":_n(amounts["extra-income"]),
            "revenueDeductions":_n(amounts["revenue-deduction"]),
            "revenueUnavailableReason":unavailable, "expenses":_n(expenses),
            "overheadCost":_n(amounts["overhead"]), "labourCommitted":_n(committed), "labourPaid":_n(paid),
            "labourCost":_n(labour_cost), "totalCost":_n(total_cost), "labourNeedsAllocation":uncertain_labour,
            "labourDue":_n(labour_due), "cashCost":_n(cash_cost),
            "runningProfit":None if running_profit is None else _n(running_profit),
            "projectHandover":project_handover, "profitState":"matured" if closed else ("provisional" if approved else "not-approved"),
            "profitClosedDate":last.get("date") if closed else None, "canCloseProfit":can_close and not closed,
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
    columns = ("agreed","paid","balance","due","overpaid","unassigned","handedOverDue")
    for j in journals:
        if not isinstance(j, Mapping) or j.get("company") != company:
            continue
        for w in labour_breakdown(j.get("entries") or []):
            currency = j["currency"]
            # Stable accounts aggregate across quotes. Legacy display names are
            # scoped to their original quote to avoid joining unrelated people.
            key = (w["key"],currency) if w["workerId"] else (w["key"],currency,j["projectId"],j["quoteId"])
            g = groups.setdefault(key, {"name":w["name"],"workerId":w["workerId"],
                                         "legacy":w["legacy"],"currency":currency,"projects":[]})
            g["projects"].append({"projectId":j["projectId"],"quoteId":j["quoteId"],
                                  "projectName":j["projectName"],"customer":j.get("customer",""),"currency":currency,
                                  **{k:w[k] for k in columns},"roles":w["roles"],"paymentHistory":w["paymentHistory"],
                                  **_payment_totals(w["paymentHistory"])})
    for g in groups.values():
        for c in columns:
            g[c] = _n(sum((_money(row[c], signed=True) for row in g["projects"]), _ZERO))
        g["projects"].sort(key=lambda p:(p["projectName"].casefold(), p["quoteId"]))
        g.update(_payment_totals([p for project in g["projects"] for p in project["paymentHistory"]]))
    return {"workers": sorted(groups.values(), key=lambda g: (_worker(g["name"]), g["currency"], g["workerId"] or ""))}
