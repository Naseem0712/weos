"""Tenant-only labour/vendor defaults and independent (unallocated) cash payments.

An independent payment is not an extra project expense or a project payment.
Project labour accounts still use the existing agreement/payment journal.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID
from collections.abc import Mapping
from WEOS.db import durable_store
from WEOS.factory.advance_costs import _money, _n, _text, get_labour_account, AdvanceConflict

CATEGORIES = ("iron", "aluminium", "glass")
_KIND = "counterparty-settings"


def _key(company):
    return f"counterparty-settings:{company}"


def _read(company, payload):
    if payload is None:
        return {"company": company, "defaults": {}, "payments": []}
    if not isinstance(payload, Mapping) or payload.get("company") != company:
        raise RuntimeError("Counterparty accounts do not match this workspace.")
    return dict(payload)


def settings(company):
    row = _read(company, durable_store.get_json(_key(company), strict=True))
    payments = row.get("payments", [])
    totals = {}
    for payment in payments:
        worker = totals.setdefault(payment["workerId"], {})
        curr = payment["currency"]
        worker[curr] = worker.get(curr, Decimal(0)) + _money(payment["amount"])
    return {"defaults": row.get("defaults", {}),
            "independentPayments": list(reversed(payments)),
            "independentTotals": {w: {c: _n(v) for c, v in currencies.items()}
                                  for w, currencies in totals.items()}}


def save_defaults(company, defaults):
    if set(defaults) != set(CATEGORIES):
        raise ValueError("Choose iron, aluminium and glass defaults (or None).")
    cleaned = {}
    for category, worker in defaults.items():
        if worker is not None:
            worker = str(UUID(worker))
            if not get_labour_account(company, worker):
                raise AdvanceConflict("Choose an account from this workspace.")
            cleaned[category] = worker
    def edit(previous, _):
        return dict(_read(company, previous), defaults=cleaned)
    durable_store.mutate_json(_key(company), _KIND, edit, create=True)
    return settings(company)


def add_independent_payment(company, body):
    from WEOS.factory.company_store import load_company_by_gst
    from WEOS.factory.currency import resolve_currency
    worker_id = str(UUID(body["workerId"]))
    worker = get_labour_account(company, worker_id)
    if worker is None:
        raise AdvanceConflict("Choose a saved account in this workspace.")
    amount = _money(body["amount"])
    if amount <= 0:
        raise ValueError("Enter a positive payment.")
    day = date.fromisoformat(body["date"]).isoformat()
    if day != body["date"]:
        raise ValueError("Enter a valid date.")
    profile = load_company_by_gst(company, strict=True)
    if not profile:
        raise RuntimeError("Company currency unavailable.")
    currency = resolve_currency(profile)
    if currency != body["currency"].upper():
        raise AdvanceConflict("Company currency changed. Refresh before recording.")
    row = {"id": str(UUID(body["requestId"])), "workerId": worker_id,
           "worker": worker["name"], "amount": _n(amount), "currency": currency,
           "date": day, "note": _text(body["note"]), "mode": body["mode"]}
    if not row["note"]:
        raise ValueError("Add the payment reference or reason.")
    def edit(previous, _):
        payload = _read(company, previous)
        payments = payload.get("payments", [])
        same = next((x for x in payments if x["id"] == row["id"]), None)
        if same:
            if any(same.get(k) != v for k, v in row.items() if k != "worker"):
                raise AdvanceConflict("That payment reference was already used for different details.")
            return payload
        if len(payments) >= 10000:
            raise AdvanceConflict("Counterparty account journal limit reached.")
        return dict(payload, payments=[*payments, dict(row, createdAt=datetime.now(timezone.utc).isoformat())])
    durable_store.mutate_json(_key(company), _KIND, edit, create=True)
    return settings(company)
