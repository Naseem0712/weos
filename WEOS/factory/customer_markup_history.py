"""Read-only, tenant-scoped markup suggestions from actual saved quotation lines."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping

from WEOS.factory.company_index import mobile_lookup_key
from WEOS.factory.company_store import normalise_gstin
from WEOS.factory.currency import resolve_currency
from WEOS.factory.line_addons import is_line_cancelled

EXCLUDED = {"archived", "cancelled", "canceled", "rejected", "superseded", "lost", "expired", "unused"}


def _s(value):
    return str(value or "").strip().casefold()


def _name(value):
    return " ".join(_s(value).split())


def _identity(row):
    return (normalise_gstin(str(row.get("customerGst") or "")),
            mobile_lookup_key(row.get("customerMobile")), _name(row.get("customer")))


def _matches(row, identity):
    gst, phone, name = identity
    old_gst, old_phone, old_name = _identity(row)
    if gst and old_gst:
        return gst == old_gst
    if phone and old_phone:
        return phone == old_phone
    return bool(not gst and not phone and name and name == old_name)


def _skip(doc):
    label = str(doc.get("name") or "") + " " + str(doc.get("customer") or "")
    return (_s(doc.get("status")) in EXCLUDED or doc.get("isTest") is True
            or bool(re.search(r"\b(?:TEST|BENCHMARK)\b", label, re.I)))


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _number(value, limit=None):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) and n >= 0 and (limit is None or n <= limit) else None


def product_key(line):
    options = _mapping(line.get("options"))
    snap = _mapping(line.get("itemSnapshot") or line.get("item_snapshot"))
    pid = _s(line.get("productId") or line.get("product") or snap.get("product_id"))
    series = _s(line.get("sectionSeries") or options.get("sectionSeries"))
    variant = ""
    gate = _mapping(options.get("gate"))
    sh = _mapping(options.get("shower") or line.get("shower"))
    if pid == "gates_privacy":
        variant = "shared_privacy" if gate.get("sharedPrivacyScreen") else _s(gate.get("bayType"))
        # Generic fabrication engine spans materially different products.
        if variant in {"fixed_grill", "fixed_louvers"}:
            sec = _s(gate.get("frameSectionId"))
            if sec.startswith(("al_", "aluminium", "aluminum")):
                variant += ":al"
            elif sec.startswith(("ms_", "iron", "steel")):
                variant += ":ms"
            else:
                variant += ":unknown"
    elif sh:
        variant = "partition" if sh.get("partitionConfig") else _s(sh.get("frameKind") or ("frameless" if sh.get("frameless") else "profile"))
    return pid, series, variant


def _markup(line):
    explicit = _number(line.get("quoteMarkupPct"), 10000)
    if "quoteMarkupPct" in line:
        return explicit
    # Older native specialty lines store markup in their calculator config.
    # Manual-price lines must never be inferred to have a historical markup.
    opts = _mapping(line.get("options"))
    for kind in ("gate", "shower", "railing", "ventilator"):
        cfg = _mapping(opts.get(kind))
        if not cfg:
            continue
        if any(cfg.get(k) not in (None, "") for k in ("manualRatePerUnit", "sellingRate")):
            return None
        return _number(cfg.get("markupPercent"), 10000)
    return None


def suggestions(documents, identity, *, exclude_project=""):
    docs = [d for d in documents if isinstance(d, Mapping) and not _skip(d) and _matches(d, identity)]
    if not identity[0] and not identity[1]:
        # Name-only is safe only when history has a single customer identity.
        identities = {(g, p) for g, p, _ in map(_identity, docs) if g or p}
        if len(identities) > 1:
            return {"ok": True, "ambiguous": True, "items": []}
    docs.sort(key=lambda d: str(d.get("createdAt") or d.get("updatedAt") or ""), reverse=True)
    found = {}
    for doc in docs:
        if str(doc.get("projectId")) == exclude_project:
            continue
        for line in doc.get("lines") or []:
            if not isinstance(line, Mapping) or is_line_cancelled(line):
                continue
            key = product_key(line)
            if not key[0]:
                continue
            markup = _markup(line)
            rate = _number(line.get("sellingRate"))
            if markup is None and rate is None:
                continue
            rows = found.setdefault(key, [])
            # Latest quote only; display differing rates/markups rather than
            # silently choosing a particular item when several were quoted.
            qid = str(doc.get("quotationId") or doc.get("projectId") or "")
            if rows and rows[0]["quoteId"] != qid and (markup is None or any(r["markup"] is not None for r in rows)):
                continue
            row = {"product": key[0], "series": key[1], "variant": key[2],
                   "markup": markup, "rate": rate, "saleUnit": str(line.get("saleUnit") or ""),
                   "currency": resolve_currency(line, doc),
                   "quoteId": qid, "date": str(doc.get("createdAt") or "")[:10]}
            if row not in rows and len(rows) < 8:
                rows.append(row)
    return {"ok": True, "ambiguous": False, "items": [r for rows in found.values() for r in rows]}


def customer_markup_history(company, customer, mobile, customer_gst, exclude_project=""):
    from WEOS.db.durable_store import get_json_many
    from WEOS.factory.company_index import query_projects
    from WEOS.factory.project_store import _belongs_to_company, _project_db_key, project_path
    import json

    identity = _identity({"customer": customer, "customerMobile": mobile, "customerGst": customer_gst})
    if not any(identity):
        return {"ok": True, "items": [], "ambiguous": False}
    indexed = query_projects(company, limit=None, fy="all")["items"]
    ids = []
    for row in indexed:
        g, p, n = _identity(row)
        if _skip(row):
            continue
        if ((identity[0] and g == identity[0]) or (identity[1] and p == identity[1])
                or (identity[2] and n == identity[2])):
            pid = str(row.get("projectId") or "")
            if pid:
                ids.append(pid)
    docs = []
    for offset in range(0, len(ids), 25):
        batch = ids[offset:offset + 25]
        records = get_json_many([_project_db_key(pid) for pid in batch])
        unavailable = records is None
        records = records or {}
        for pid in batch:
            doc = records.get(_project_db_key(pid))
            if not isinstance(doc, Mapping):
                try:
                    doc = json.loads(project_path(pid).read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    if unavailable:
                        raise RuntimeError("Previous quote history temporarily unavailable.")
                    continue
            if isinstance(doc, Mapping) and _belongs_to_company(doc, company, include_unscoped=False):
                docs.append(doc)
    return suggestions(docs, identity, exclude_project=exclude_project)
