"""Customer account ledger — projects totals, advances, balance.

**Totals rule (documented):**
Account billed = sum of *latest* quote grand totals **per quotation number**.
Each project version is retained under ``projects/versions/``; only the live
project row for a given quotation number counts toward billed / project value.
When a quote number is reused, versioning folds into the same project so the
account total stays live (no orphan double-count).

Balance = billed − advances.
Grand totals follow the existing quote calculation (same figure shown on
Projects / Customer account); treat as tax-inclusive when the quote engine
included GST in ``price.total``.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from WEOS.db.engine import db_available, init_db, session_scope

_log = logging.getLogger("weos.ledger")

PAYMENT_MODES = ("cash", "cheque", "upi", "neft", "rtgs", "card", "other")

# Project / quote statuses that count as a confirmed order on the company hub.
CONFIRMED_STATUSES = frozenset(
    {"confirmed", "accepted", "approved", "finalized", "ordered", "order", "won"}
)
RUNNING_STATUSES = frozenset(
    {"active", "draft", "confirmed", "accepted", "finalized", "ordered", "order", "won"}
)

TOTALS_BASIS = "all_quotes_grand_total"
DEFAULT_GST_PERCENT = 18.0
TOTALS_NOTE = (
    "All projects: grand total = every live quote on this customer (with GST). "
    "Year turnover = all Approved projects this calendar year. "
    "Balance = grand total − advances. "
    "Record an advance on a selected project then quote so that job’s balance stays separate."
)
REFUND_ENTRY_TYPES = frozenset({"refund", "reversal", "return"})


def status_counts_toward_turnover(status: Any) -> bool:
    """Year turnover / billed: approved + confirmed/won only — never drafts."""
    st = str(status or "draft").strip().lower() or "draft"
    if st in {"draft", "unused", "active", "archived", "rejected", "cancelled", "canceled"}:
        return False
    return st in CONFIRMED_STATUSES


def quote_money_parts(
    commercial_total: Any,
    *,
    gst_percent: float | None = None,
    includes_gst: bool = False,
) -> dict[str, float]:
    """Split a stored quote commercial total into taxable / GST / grand (PDF parity).

    Customer quote PDFs treat selling amounts as ex-GST by default and add GST@18%.
    When ``includes_gst`` is True, GST is backed out of the commercial figure.
    """
    try:
        basic = float(commercial_total or 0)
    except (TypeError, ValueError):
        basic = 0.0
    pct = float(gst_percent if gst_percent is not None else DEFAULT_GST_PERCENT)
    if pct < 0:
        pct = 0.0
    if includes_gst and pct > 0:
        grand = round(basic, 2)
        gst_amt = round(grand * pct / (100.0 + pct), 2)
        taxable = round(grand - gst_amt, 2)
    else:
        taxable = round(basic, 2)
        gst_amt = round(taxable * pct / 100.0, 2) if pct else 0.0
        grand = round(taxable + gst_amt, 2)
    return {
        "totalTaxable": taxable,
        "totalGst": gst_amt,
        "totalGrand": grand,
        "gstPercent": pct,
    }


def _ensure_advance_schema() -> None:
    """Add quote_version on existing DBs (create_all does not ALTER)."""
    try:
        from sqlalchemy import text

        from WEOS.db.engine import get_engine

        eng = get_engine()
        if eng is None:
            return
        with eng.begin() as conn:
            conn.execute(
                text("ALTER TABLE customer_advances ADD COLUMN IF NOT EXISTS quote_version INTEGER")
            )
            conn.execute(
                text("ALTER TABLE customer_advances ADD COLUMN IF NOT EXISTS entry_type VARCHAR(20)")
            )
            conn.execute(
                text("ALTER TABLE customer_advances ADD COLUMN IF NOT EXISTS company_gst VARCHAR(40)")
            )
    except Exception:
        # SQLite < 3.35 / some drivers lack IF NOT EXISTS on ADD COLUMN — try bare add.
        try:
            from sqlalchemy import text

            from WEOS.db.engine import get_engine

            eng = get_engine()
            if eng is None:
                return
            with eng.begin() as conn:
                conn.execute(text("ALTER TABLE customer_advances ADD COLUMN quote_version INTEGER"))
        except Exception:
            pass
    try:
        from sqlalchemy import text

        from WEOS.db.engine import get_engine

        eng = get_engine()
        if eng is None:
            return
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE customer_advances ADD COLUMN entry_type VARCHAR(20)"))
    except Exception:
        pass
    try:
        from sqlalchemy import text

        from WEOS.db.engine import get_engine

        eng = get_engine()
        if eng is None:
            return
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE customer_advances ADD COLUMN company_gst VARCHAR(40)"))
    except Exception:
        pass


def _slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return s or "customer"


ANY_QUOTE_IDS = frozenset({"any", "all", "*", "customer"})


def is_any_quote_id(quote_id: Any) -> bool:
    return str(quote_id or "").strip().lower() in ANY_QUOTE_IDS


def customer_key(customer: str) -> str:
    return _slug(customer)


def _parse_dt(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        # Allow date-only YYYY-MM-DD
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            text = text + "T00:00:00+00:00"
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _ensure_ready() -> None:
    if not db_available():
        raise RuntimeError(
            "Database unavailable — ledger advances require DATABASE_URL (PostgreSQL)."
        )
    init_db()
    _ensure_advance_schema()


def list_advances(customer: str) -> list[dict[str, Any]]:
    _ensure_ready()
    from sqlalchemy import select

    from WEOS.db.models import CustomerAdvance

    key = customer_key(customer)
    with session_scope() as s:
        rows = (
            s.execute(
                select(CustomerAdvance)
                .where(CustomerAdvance.customer_key == key)
                .order_by(CustomerAdvance.paid_at.desc(), CustomerAdvance.id.desc())
            )
            .scalars()
            .all()
        )
        return [r.to_dict() for r in rows]


def list_advances_for_projects(project_ids: list[str] | tuple[str, ...] | None) -> list[dict[str, Any]]:
    """Advances posted against these project ids only — never another job."""
    ids = [str(x).strip() for x in (project_ids or []) if str(x).strip()]
    if not ids:
        return []
    try:
        _ensure_ready()
    except RuntimeError:
        return []
    from sqlalchemy import select

    from WEOS.db.models import CustomerAdvance

    with session_scope() as s:
        rows = (
            s.execute(
                select(CustomerAdvance)
                .where(CustomerAdvance.project_id.in_(ids))
                .order_by(CustomerAdvance.paid_at.asc(), CustomerAdvance.id.asc())
            )
            .scalars()
            .all()
        )
        return [r.to_dict() for r in rows]


def sum_advances_for_company(gst: str, *, project_ids: list[str] | tuple[str, ...] | None = None) -> float:
    """SQL sum — never loads 10k payment rows into the app."""
    ids = [str(x).strip() for x in (project_ids or []) if str(x).strip()]
    g = str(gst or "").strip().upper()
    if not ids and not g:
        return 0.0
    try:
        _ensure_ready()
    except RuntimeError:
        return 0.0
    from sqlalchemy import func, select

    from WEOS.db.models import CustomerAdvance

    with session_scope() as s:
        q = select(func.coalesce(func.sum(CustomerAdvance.amount), 0.0))
        if ids:
            q = q.where(CustomerAdvance.project_id.in_(ids))
        elif g:
            q = q.where(CustomerAdvance.company_gst == g)
        return round(float(s.execute(q).scalar() or 0), 2)


def list_advances_for_account(
    *,
    names: list[str] | tuple[str, ...] | None = None,
    project_ids: list[str] | tuple[str, ...] | None = None,
    company_gst: str | None = None,
) -> list[dict[str, Any]]:
    """All advances that belong to this customer account.

    Includes project-tagged rows plus untagged / Any advances under any name
    spelling used on those jobs (ADITYA JI vs Aditya ji).
    """
    by_id: dict[int, dict[str, Any]] = {}
    pids = [str(x).strip() for x in (project_ids or []) if str(x).strip()]
    for row in list_advances_for_projects(pids):
        if row.get("id") is not None:
            by_id[int(row["id"])] = row
    keys = {customer_key(n) for n in (names or []) if str(n or "").strip()}
    if not keys:
        return list(by_id.values())
    try:
        _ensure_ready()
    except RuntimeError:
        return list(by_id.values())
    from sqlalchemy import select

    from WEOS.db.models import CustomerAdvance

    pid_set = set(pids)
    with session_scope() as s:
        rows = (
            s.execute(
                select(CustomerAdvance)
                .where(CustomerAdvance.customer_key.in_(list(keys)))
                .order_by(CustomerAdvance.paid_at.asc(), CustomerAdvance.id.asc())
            )
            .scalars()
            .all()
        )
        for r in rows:
            data = r.to_dict()
            pid = str(data.get("projectId") or "").strip()
            if pid and pid not in pid_set and not is_any_quote_id(data.get("quoteId")):
                continue
            if data.get("id") is not None:
                by_id[int(data["id"])] = data
    out = list(by_id.values())
    g = str(company_gst or "").strip().upper()
    if not g:
        return out
    pid_set = set(pids)
    kept = []
    for row in out:
        rg = str(row.get("companyGst") or "").strip().upper()
        pid = str(row.get("projectId") or "").strip()
        if rg == g or (not rg and pid in pid_set):
            kept.append(row)
    return kept


def list_advances_for_quote_ids(quote_ids: list[str] | tuple[str, ...] | None) -> list[dict[str, Any]]:
    """Internal quote ids (pq_… / cart) only — not human quotation numbers."""
    ids = [str(x).strip() for x in (quote_ids or []) if str(x).strip()]
    if not ids:
        return []
    try:
        _ensure_ready()
    except RuntimeError:
        return []
    from sqlalchemy import select

    from WEOS.db.models import CustomerAdvance

    with session_scope() as s:
        rows = (
            s.execute(
                select(CustomerAdvance)
                .where(CustomerAdvance.quote_id.in_(ids))
                .order_by(CustomerAdvance.paid_at.asc(), CustomerAdvance.id.asc())
            )
            .scalars()
            .all()
        )
        return [r.to_dict() for r in rows]


def add_advance(customer: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    _ensure_ready()
    from WEOS.db.models import CustomerAdvance

    name = (payload.get("customerName") or customer or "").strip()
    if not name:
        raise ValueError("Customer name required")
    pid = str(payload.get("projectId") or "").strip()
    qid = str(payload.get("quoteId") or "").strip()
    allow_unscoped = bool(payload.get("allowUnscoped"))
    if not allow_unscoped and (not pid or not qid or qid.lower() in ("any", "all")):
        raise ValueError("Select the customer’s project, then the quote, before recording the advance")
    try:
        amount = float(payload.get("amount"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Advance amount must be a number") from exc
    entry_type = str(payload.get("entryType") or payload.get("kind") or payload.get("type") or "").strip().lower()
    if entry_type in REFUND_ENTRY_TYPES or amount < 0:
        if amount == 0:
            raise ValueError("Refund amount must not be zero")
        amount = -abs(amount)
        entry_type = "refund"
    else:
        if amount <= 0:
            raise ValueError("Advance amount must be greater than zero")
        entry_type = "advance"
    mode = str(payload.get("paymentMode") or payload.get("mode") or "cash").strip().lower()
    if mode not in PAYMENT_MODES:
        mode = "other"
    paid_at = _parse_dt(payload.get("paidAt") or payload.get("date")) or datetime.now(timezone.utc)
    qver = payload.get("quoteVersion")
    try:
        qver_i = int(qver) if qver is not None and str(qver).strip() != "" else None
    except (TypeError, ValueError):
        qver_i = None
    note = str(payload.get("note") or "").strip() or None
    if entry_type == "refund" and not note:
        note = "Refund / reversal (advance returned)"
    with session_scope() as s:
        from WEOS.factory.customer_quote_delegate import lock_payment_project
        lock_payment_project(s,pid)
        row = CustomerAdvance(
            customer_key=customer_key(name),
            customer_name=name,
            amount=round(amount, 2),
            payment_mode=mode,
            reference=(str(payload.get("reference") or "").strip() or None),
            note=note,
            project_id=(str(payload.get("projectId") or "").strip() or None),
            quote_id=(str(payload.get("quoteId") or "").strip() or None),
            quote_version=qver_i,
            entry_type=entry_type,
            paid_at=paid_at,
            company_gst=(str(payload.get("companyGst") or payload.get("gstNo") or "").strip().upper() or None),
        )
        s.add(row)
        s.flush()
        return row.to_dict()


def delete_advance(customer: str, advance_id: int) -> dict[str, Any]:
    _ensure_ready()
    from sqlalchemy import select

    from WEOS.db.models import CustomerAdvance

    key = customer_key(customer)
    with session_scope() as s:
        row = s.execute(
            select(CustomerAdvance).where(
                CustomerAdvance.id == int(advance_id),
                CustomerAdvance.customer_key == key,
            )
        ).scalar_one_or_none()
        if row is None:
            raise FileNotFoundError(f"Advance {advance_id} not found for {customer}")
        from WEOS.factory.customer_quote_delegate import lock_payment_project
        lock_payment_project(s,row.project_id)
        data = row.to_dict()
        s.delete(row)
        return {"deleted": True, "advance": data}


def _money(n: Any) -> float:
    try:
        if n is None or n == "":
            return 0.0
        return float(n)
    except (TypeError, ValueError):
        return 0.0


def _norm_qid(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").strip()).upper()


def _latest_per_quotation(quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one live row per quotation number (most recently updated).

    Projects without a quotation id are each counted separately (keyed by projectId).
    """
    best: dict[str, dict[str, Any]] = {}
    for q in quotes:
        qid = _norm_qid(q.get("quotationId"))
        key = qid or f"PROJECT:{q.get('projectId')}"
        prev = best.get(key)
        if prev is None:
            best[key] = q
            continue
        if str(q.get("updatedAt") or "") >= str(prev.get("updatedAt") or ""):
            best[key] = q
    return list(best.values())


def _quote_parts(q: Mapping[str, Any]) -> dict[str, float]:
    grand = _money(q.get("totalGrand"))
    if q.get("reconciledOrder"):
        return {"totalTaxable":round(_money(q.get("totalTaxable")),2),
                "totalGst":round(_money(q.get("totalGst")),2),"totalGrand":round(grand,2)}
    taxable = _money(q.get("totalTaxable") if q.get("totalTaxable") is not None else q.get("grandTotal"))
    gst_amt = _money(q.get("totalGst"))
    if grand > 0:
        if taxable <= 0:
            taxable = grand
        if gst_amt <= 0 and grand > taxable:
            gst_amt = round(grand - taxable, 2)
        return {"totalTaxable": round(taxable, 2), "totalGst": round(gst_amt, 2), "totalGrand": round(grand, 2)}
    return quote_money_parts(taxable)


def _status_live(status: Any) -> bool:
    st = str(status or "draft").strip().lower() or "draft"
    return st not in {"rejected", "cancelled", "canceled", "archived", "unused"}


def _ledger_adjustment_totals(projects, totals):
    rows = [dict(entry) for project in projects for entry in project.get("orderAdjustments") or []]
    rows.sort(key=lambda record: (str(record.get("date") or ""),str(record.get("quoteId") or "")))
    extra = round(sum(_money(row.get("amount")) for row in rows),2)
    gst = round(sum(_money(row.get("gstAmount") or 0) for row in rows),2)
    totals.update(baseQuoteTotal=round(_money(totals["totalGrand"])-extra,2),
                  totalAdjustments=extra, adjustmentGst=gst)
    return rows


def scope_ledger(
    ledger: Mapping[str, Any],
    *,
    project_id: str | None = None,
    quote_id: str | None = None,
    strict_quote: bool = False,
) -> dict[str, Any]:
    """Filter an account ledger to one project and/or quote number.

    Empty filters keep the full customer account (all projects / all quotes).
    """
    led = dict(ledger or {})
    pid = str(project_id or "").strip()
    qid = _norm_qid(quote_id)
    if qid in {"ANY", "ALL"}:
        qid = ""
    projects = [p for p in (led.get("projects") or []) if isinstance(p, Mapping)]
    advances = [a for a in (led.get("advances") or []) if isinstance(a, Mapping)]
    if pid:
        projects = [p for p in projects if str(p.get("projectId") or "") == pid]
        advances = [a for a in advances if str(a.get("projectId") or "") == pid]
    if qid:
        projects = [
            p
            for p in projects
            if _norm_qid(p.get("quotationId")) == qid
            or (not p.get("quotationId") and pid and _norm_qid(p.get("projectId")) == qid)
        ]
        scoped: list[dict[str, Any]] = []
        for a in advances:
            linked = a.get("linkedQuote") if isinstance(a.get("linkedQuote"), Mapping) else {}
            aq = _norm_qid(a.get("recordedQuoteId", a.get("quoteId")) if strict_quote else
                           a.get("quoteId") or linked.get("quotationId"))
            if aq == qid or (not strict_quote and not aq and pid and str(a.get("projectId") or "") == pid):
                scoped.append(a)
        advances = scoped
    total_taxable = round(sum(_money(p.get("totalTaxable")) for p in projects), 2)
    total_gst = round(sum(_money(p.get("totalGst")) for p in projects), 2)
    total_grand = round(sum(_money(p.get("totalGrand") if p.get("totalGrand") is not None else p.get("grandTotal")) for p in projects), 2)
    total_advances = round(sum(_money(a.get("amount")) for a in advances), 2)
    balance = round(total_grand - total_advances, 2)
    note = TOTALS_NOTE
    if pid or qid:
        bits = []
        if projects:
            bits.append(str(projects[0].get("name") or pid or qid))
        if qid:
            bits.append(qid)
        label = " · ".join(x for x in bits if x) or (pid or qid)
        note = (
            f"This slip / ledger is for {label} only — not every project on this customer. "
            "Balance = this project/quote grand total − advances recorded against it."
        )
    totals = dict(led.get("totals") or {})
    totals.update(
        {
            "billed": total_grand,
            "value": total_grand,
            "totalTaxable": total_taxable,
            "totalGst": total_gst,
            "totalGrand": total_grand,
            "totalAdvances": total_advances,
            "advances": total_advances,
            "balance": balance,
            "balanceWithGst": balance,
            "note": note,
            "basis": "scoped_project_quote" if (pid or qid) else TOTALS_BASIS,
        }
    )
    led["projects"] = projects
    led["advances"] = advances
    led["projectCount"] = len(projects)
    led["advanceCount"] = len(advances)
    led["totals"] = totals
    led["totalTaxable"] = total_taxable
    led["totalGst"] = total_gst
    led["totalGrand"] = total_grand
    led["totalAdvances"] = total_advances
    led["balance"] = balance
    led["scope"] = {"projectId": pid, "quoteId": qid or None}
    led["orderAdjustments"] = _ledger_adjustment_totals(projects,totals)
    led["legacyBalanceReview"] = [p["projectId"] for p in projects if p.get("legacyBalanceReview")]
    return led


def build_ledger(customer: str, *, company_gst: str | None = None, include_order_accounts: bool = False) -> dict[str, Any]:
    """Full account view: profile, projects, advances, totals, balance."""
    from WEOS.factory.customer_store import customer_quotes, load_customer_profile

    cust = (customer or "").strip()
    if not cust:
        raise ValueError("Customer name required")

    account = customer_quotes(cust, company_gst=company_gst)
    profile = account.get("profile") or load_customer_profile(cust, company_gst=company_gst)
    quotes = list(account.get("quotes") or [])
    if include_order_accounts:
        from WEOS.factory.order_account import build_account, money
        from WEOS.factory.master_ledger import package_money_for_doc
        from WEOS.factory.project_store import _belongs_to_company, load_project

        for quote in quotes:
            pid = quote.get("projectId")
            if not pid or not status_counts_toward_turnover(quote.get("status")):
                continue
            try:
                doc = load_project(pid)
            except FileNotFoundError:
                continue
            qid = str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip()
            if (company_gst and not _belongs_to_company(doc,company_gst,include_unscoped=False)
                    or not status_counts_toward_turnover(doc.get("status"))
                    or _norm_qid(qid) != _norm_qid(quote.get("quotationId"))):
                continue
            order = build_account(doc, [])
            if package_money_for_doc(doc).get("quoteCount"):
                # Historical external quotes have no recorded relationship to
                # the signed deal; don't silently drop or double-charge them.
                quote["legacyBalanceReview"] = True
                continue
            terms = order["terms"]
            gst = money(terms["includedGst"]) + sum(
                (money(row.get("gstAmount") or 0) for row in order["additions"]), money(0))
            gross = money(order["total"])
            corrections = [{
                "projectId":pid, "quoteId":qid, "project":quote.get("name"),
                "date":str(row.get("date") or "")[:10],
                "title":str(row.get("productType") or "Order adjustment"),
                "note":str(row.get("note") or ""),
                "amount":float(money(row.get("amount"))),
                "gstAmount":float(money(row.get("gstAmount") or 0)),
            } for row in order["additions"]]
            quote.update(reconciledOrder=True, totalGrand=float(gross), totalGst=float(gst),
                         totalTaxable=float(gross-gst), approvedAmount=float(money(terms["approvedAmount"])),
                         totalAdjustments=order["addedTotal"],orderAdjustments=corrections)
    live = [q for q in quotes if _status_live(q.get("status"))]
    billed_live = [q for q in live if status_counts_toward_turnover(q.get("status"))]

    projects = []
    total_taxable = 0.0
    total_gst = 0.0
    total_grand = 0.0
    year_taxable = 0.0
    year_gst = 0.0
    year_grand = 0.0
    calendar_year = datetime.now(timezone.utc).year
    by_pid: dict[str, dict[str, Any]] = {}
    for q in live:
        parts = _quote_parts(q)
        total_taxable += parts["totalTaxable"]
        total_gst += parts["totalGst"]
        total_grand += parts["totalGrand"]
    for q in billed_live:
        parts = _quote_parts(q)
        ysrc = str(q.get("updatedAt") or q.get("createdAt") or "")
        try:
            y = int(ysrc[:4]) if len(ysrc) >= 4 else 0
        except ValueError:
            y = 0
        if y == calendar_year:
            year_taxable += parts["totalTaxable"]
            year_gst += parts["totalGst"]
            year_grand += parts["totalGrand"]
    for q in live:
        parts = _quote_parts(q)
        counts = status_counts_toward_turnover(q.get("status"))
        amt = _money(q.get("grandTotal"))
        row = {
            "projectId": q.get("projectId"),
            "name": q.get("name"),
            "quotationId": q.get("quotationId"),
            "status": q.get("status"),
            "version": q.get("version"),
            "updatedAt": q.get("updatedAt"),
            "createdAt": q.get("createdAt"),
            "grandTotal": amt if q.get("grandTotal") is not None else None,
            "totalTaxable": parts["totalTaxable"],
            "totalGst": parts["totalGst"],
            "totalGrand": parts["totalGrand"],
            "lineCount": q.get("lineCount"),
            "versionCount": q.get("versionCount"),
            "versions": q.get("versions") or [],
            "countsTowardTurnover": counts,
            **{k:q[k] for k in ("approvedAmount","totalAdjustments","orderAdjustments","legacyBalanceReview") if k in q},
        }
        projects.append(row)
        if row.get("projectId"):
            by_pid[str(row["projectId"])] = row

    # Full version history for UI / PDF (every saved version + live row).
    all_versions: list[dict[str, Any]] = []
    for q in quotes:
        live_amt = _money(q.get("grandTotal"))
        all_versions.append(
            {
                "projectId": q.get("projectId"),
                "quotationId": q.get("quotationId"),
                "name": q.get("name"),
                "version": q.get("version"),
                "status": q.get("status"),
                "grandTotal": live_amt if q.get("grandTotal") is not None else None,
                "updatedAt": q.get("updatedAt"),
                "live": True,
            }
        )
        for v in q.get("versions") or []:
            all_versions.append(
                {
                    "projectId": q.get("projectId"),
                    "quotationId": q.get("quotationId"),
                    "name": q.get("name"),
                    "version": v.get("version"),
                    "status": "history",
                    "grandTotal": v.get("grandTotal"),
                    "updatedAt": v.get("updatedAt") or v.get("createdAt"),
                    "live": False,
                }
            )

    payment_data_unavailable = False
    advances: list[dict[str, Any]] = []
    try:
        names = [cust]
        for q in quotes:
            n = str(q.get("customer") or "").strip()
            if n:
                names.append(n)
        pids = [str(q.get("projectId") or "").strip() for q in quotes if q.get("projectId")]
        advances = list_advances_for_account(names=names, project_ids=pids, company_gst=company_gst)
        advances.sort(key=lambda a: (str(a.get("paidAt") or ""), int(a.get("id") or 0)), reverse=True)
    except RuntimeError:
        payment_data_unavailable = True
        advances = []
    except Exception:
        payment_data_unavailable = True
        _log.exception("list advances failed for %s", cust)
        advances = []

    # Enrich advances with linked quote number / version when project is known.
    for a in advances:
        a["recordedQuoteId"] = a.get("quoteId")
        pid = str(a.get("projectId") or "").strip()
        linked = by_pid.get(pid) if pid else None
        if linked:
            if not a.get("quoteId"):
                a["quoteId"] = linked.get("quotationId")
            if a.get("quoteVersion") is None:
                a["quoteVersion"] = linked.get("version")
            a["linkedQuote"] = {
                "projectId": linked.get("projectId"),
                "quotationId": linked.get("quotationId"),
                "version": linked.get("version"),
                "name": linked.get("name"),
                "grandTotal": linked.get("grandTotal"),
                "status": linked.get("status"),
            }
            a["quoteStatus"] = linked.get("status")
            st = str(linked.get("status") or "").strip().lower()
            if st in {"rejected", "cancelled", "canceled"}:
                a["quoteRejected"] = True
                note = str(a.get("note") or "").strip()
                tag = "Quote rejected — advance retained on account"
                if tag.lower() not in note.lower():
                    a["note"] = (note + (" · " if note else "") + tag)
        else:
            a["linkedQuote"] = None
        et = str(a.get("entryType") or "").strip().lower()
        if not et:
            a["entryType"] = "refund" if _money(a.get("amount")) < 0 else "advance"

    total_advances = round(sum(_money(a.get("amount")) for a in advances), 2)
    total_taxable = round(total_taxable, 2)
    total_gst = round(total_gst, 2)
    total_grand = round(total_grand, 2)
    year_taxable = round(year_taxable, 2)
    year_gst = round(year_gst, 2)
    year_grand = round(year_grand, 2)
    # Balance is GST-inclusive grand of all quotes minus advances (Any or against a quote).
    balance_with_gst = round(total_grand - total_advances, 2)
    balance = balance_with_gst
    as_of = datetime.now(timezone.utc).isoformat()

    totals = {
        "billed": total_grand,
        "value": total_grand,
        "totalTaxable": total_taxable,
        "totalGst": total_gst,
        "totalGrand": total_grand,
        "totalAdvances": total_advances,
        "advances": total_advances,
        "balance": balance,
        "balanceWithGst": balance_with_gst,
        "yearTaxable": year_taxable,
        "yearGst": year_gst,
        "yearGrand": year_grand,
        "year": calendar_year,
        "gstPercent": DEFAULT_GST_PERCENT,
        "currency": "INR",
        "basis": TOTALS_BASIS,
        "turnoverStatuses": sorted(CONFIRMED_STATUSES),
        "note": TOTALS_NOTE,
    }
    order_adjustments = _ledger_adjustment_totals(projects,totals)
    return {
        "paymentDataUnavailable": payment_data_unavailable,
        "customer": cust,
        "customerKey": customer_key(cust),
        "profile": profile,
        "projects": projects,
        "projectCount": len(projects),
        "allQuoteRows": len(quotes),
        "allVersions": all_versions,
        "orderAdjustments": order_adjustments,
        "legacyBalanceReview": [p["projectId"] for p in projects if p.get("legacyBalanceReview")],
        "advances": advances,
        "advanceCount": len(advances),
        "totals": totals,
        # Top-level aliases for aggregate clients / workspace open payload.
        "totalTaxable": total_taxable,
        "totalGst": total_gst,
        "totalGrand": total_grand,
        "totalAdvances": total_advances,
        "balance": balance,
        "asOf": as_of,
        "paymentModes": list(PAYMENT_MODES),
    }
