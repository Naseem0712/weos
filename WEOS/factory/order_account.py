"""Approved quote account, derived milestone balances and scan export appendix."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from io import BytesIO
from typing import Any, Mapping
from threading import Lock
from time import monotonic

from WEOS.factory.ledger_store import CONFIRMED_STATUSES, quote_money_parts

IST = timezone(timedelta(hours=5, minutes=30))
CENT = Decimal("0.01")
STAGES = ("After purchase order / approval", "On material delivery", "After installation")


def money(value: Any) -> Decimal:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or abs(amount) > Decimal("100000000000"):
            raise ValueError("Amount is out of range.")
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Enter a valid amount.") from exc


def order_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value)
    if len(text) == 10:
        return date.fromisoformat(text)
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(IST).date()


def quote_values(doc: Mapping[str, Any]) -> dict[str, float]:
    from WEOS.factory.company_store import workspace_gst_percent
    gst_rate = workspace_gst_percent(doc.get("companyGst"))
    if doc.get("quoteCharges") or doc.get("packageQuotes"):
        # Charges can change on a saved draft before the next calculation.
        # Use the very same commercial value as the saved customer quote.
        from WEOS.factory.project_store import live_quote_money
        return live_quote_money(doc)
    calculation = doc.get("lastCalculation") or {}
    commercial = calculation.get("commercialBreakdown") or (calculation.get("combined") or {}).get("commercialBreakdown")
    if isinstance(commercial, Mapping) and commercial.get("grandTotal") is not None:
        return {"totalGrand": float(commercial["grandTotal"]), "totalGst": float(commercial.get("gstAmount") or 0)}
    total = (calculation.get("price") or {}).get("total")
    if total is None and doc.get("grandTotal") is None and doc.get("lines"):
        from WEOS.factory.quote_commercial import quote_commercial_breakdown

        commercial = quote_commercial_breakdown(doc["lines"], discount=doc.get("quoteDiscount"), quote_charges=doc.get("quoteCharges"), gst_percent=gst_rate)
        return {"totalGrand": float(commercial["grandTotal"]), "totalGst": float(commercial["gstAmount"])}
    return quote_money_parts(total if total is not None else doc.get("grandTotal"), gst_percent=gst_rate)


def prepare_terms(doc: Mapping[str, Any], raw: Mapping[str, Any]) -> dict[str, Any]:
    saved = doc.get("orderTerms") or {}
    quoted = quote_values(doc)
    approved = money(raw.get("approvedAmount", saved.get("approvedAmount", quoted["totalGrand"])))
    tax = money(raw.get("includedGst", saved.get("includedGst", quoted["totalGst"])))
    if approved < 0 or not 0 <= tax <= approved:
        raise ValueError("Included GST must be between zero and the approved total.")
    terms = {"approvedAmount": float(approved), "includedGst": float(tax)}
    percentages = raw.get("percentages", saved.get("percentages"))
    if percentages is not None:
        values = [money(value) for value in percentages]
        if len(values) != 3 or min(values) < 0 or sum(values) != 100:
            raise ValueError("Advance, delivery and installation percentages must total 100.")
        terms["percentages"] = [float(value) for value in values]
        for name in ("deliveryDays", "installationDays"):
            values = raw.get(name, saved.get(name)) or []
            if len(values) != 2 or not 0 <= values[0] <= values[1] <= 3650:
                raise ValueError("Enter a valid minimum and maximum number of days.")
            terms[name] = list(values)
        delivery_timing = raw.get("deliveryPaymentTiming", saved.get("deliveryPaymentTiming", "on_delivery"))
        if delivery_timing not in {"on_delivery", "before_delivery"}:
            raise ValueError("Choose on delivery or before delivery for the delivery payment.")
        anchor = raw.get("deliveryAnchor", saved.get("deliveryAnchor", "manufacturing"))
        if anchor not in {"approval", "manufacturing"}:
            raise ValueError("Choose approval or manufacturing as the delivery timeline start.")
        terms["deliveryPaymentTiming"] = delivery_timing
        terms["deliveryAnchor"] = anchor
    for name in ("manufacturingAt", "deliveredAt", "installedAt", "handoverAt"):
        value = order_date(raw.get(name, saved.get(name)))
        if value is not None:
            terms[name] = value.isoformat()
    if terms.get("handoverAt") and order_date(terms["handoverAt"]) > datetime.now(IST).date():
        raise ValueError("Actual handover cannot be in the future.")
    actuals = [terms[name] for name in ("manufacturingAt", "deliveredAt", "installedAt", "handoverAt") if name in terms]
    if actuals != sorted(actuals):
        raise ValueError("Manufacturing, delivery, installation and handover dates must be in order.")
    return terms


def record_addition(project_id: str, row: dict[str, Any], *, approved_total: Any = None, blob: bytes | None = None,
                    photo_blobs: list[bytes] | None = None) -> None:
    from sqlalchemy import select, update
    from WEOS.db.durable_store import insert_json_if_missing
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    init_db()
    key = f"order-addition:{project_id}:{row['id']}"
    lock_key = f"order-addition-lock:{project_id}"
    with session_scope() as session:
        insert_json_if_missing(session, lock_key, "order_addition_lock", {})
        if session.get_bind().dialect.name == "sqlite":
            session.execute(update(DurableRecord).where(DurableRecord.key == lock_key)
                            .values(key=DurableRecord.key))
        session.execute(select(DurableRecord.key).where(DurableRecord.key == lock_key).with_for_update()).scalar_one()
        existing = session.scalar(select(DurableRecord.payload).where(DurableRecord.key == key))
        if existing is not None:
            if existing != row:
                raise ValueError("This adjustment already exists with different details.")
            return
        if approved_total is not None and money(row["amount"]) < 0:
            rows = session.scalars(select(DurableRecord.payload).where(
                DurableRecord.kind == "order_addition",
                DurableRecord.key.startswith(f"order-addition:{project_id}:", autoescape=True),
            ))
            active_quote = row.get("quoteId")
            net = sum((money(previous["amount"]) for previous in rows
                       if not previous.get("quoteId") or previous.get("quoteId") == active_quote), Decimal(0))
            if money(approved_total) + net + money(row["amount"]) < 0:
                raise ValueError("The deduction cannot make the order total negative.")
        attachment = row.get("attachment") or {}
        entry = DurableRecord(key=key, kind="order_addition", payload=row)
        if blob is not None:
            entry.blob = blob
            entry.blob_content_type = attachment["contentType"]
            entry.blob_filename = attachment["filename"]
        session.add(entry)
        for index, (meta, data) in enumerate(zip(row.get("photos") or [], photo_blobs or [], strict=True), 1):
            session.add(DurableRecord(key=f"order-addition-photo:{project_id}:{row['id']}:{index}",
                        kind="order_addition_photo", payload={}, blob=data,
                        blob_content_type=meta["contentType"], blob_filename=meta["filename"]))
        session.flush()


def additions(project_id: str) -> list[dict[str, Any]]:
    from sqlalchemy import select
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    init_db()
    with session_scope() as session:
        return list(session.scalars(
            select(DurableRecord.payload)
            .where(DurableRecord.kind == "order_addition", DurableRecord.key.startswith(f"order-addition:{project_id}:", autoescape=True))
            .order_by(DurableRecord.id)
        ))


def build_account(doc: Mapping[str, Any], payments: list[dict[str, Any]], *, today: date | None = None) -> dict[str, Any]:
    today = today or datetime.now(IST).date()
    approved = str(doc.get("status") or "").lower() in CONFIRMED_STATUSES
    stored = doc.get("orderTerms") or {}
    terms = prepare_terms(doc, stored)
    rows = additions(str(doc["projectId"])) if approved and doc.get("projectId") else []
    quote_id = str(doc.get("quotationId") or doc.get("quoteNumber") or "")
    rows = [row for row in rows if not row.get("quoteId") or row.get("quoteId") == quote_id]
    base = money(terms["approvedAmount"])
    deal = None
    if approved:
        original = money(quote_values(doc)["totalGrand"])
        delta = original - base
        deal = {"original": float(original), "approved": float(base), "difference": float(abs(delta)),
                "percent": float((abs(delta) * 100 / original).quantize(CENT, rounding=ROUND_HALF_UP)) if original > 0 else None,
                "kind": "discount" if delta > 0 else "increase" if delta < 0 else "unchanged"}
    extra = sum((money(row["amount"]) for row in rows), Decimal(0))
    paid = sum((money(row["amount"]) for row in payments), Decimal(0))
    approved_on = order_date(doc.get("approvedAt") or (doc.get("approval") or {}).get("at")) if approved else None
    start = order_date(terms.get("manufacturingAt")) or approved_on
    delivered = order_date(terms.get("deliveredAt"))
    installed = order_date(terms.get("installedAt"))
    schedule = []
    delivery = installation = None
    if approved_on and terms.get("percentages"):
        delivery_start = approved_on if terms.get("deliveryAnchor") == "approval" else start
        delivery = [delivery_start + timedelta(days=days) for days in terms["deliveryDays"]]
        installation = [anchor + timedelta(days=days) for anchor, days in
                        zip([delivered] * 2 if delivered else delivery, terms["installationDays"])]
        p1, p2, _ = (Decimal(str(pct)) for pct in terms["percentages"])
        first, cumulative = money(base * p1 / 100), money(base * (p1 + p2) / 100)
        portions = [first, cumulative - first, base - cumulative]
        schedule = list(zip(payment_stages(terms), terms["percentages"], portions,
                            [approved_on, delivered or delivery[0], installed or installation[0]],
                            [True, bool(delivered), bool(installed)]))
    elif approved:
        schedule.append(("Approved order balance", None, base, None, False))
    if extra > 0:
        schedule.append(("Site adjustments", None, extra, None, False))
    elif extra < 0:
        # Credits reduce the last unpaid stages first, without a negative due.
        credit = -extra
        for i in range(len(schedule) - 1, -1, -1):
            title, percent, amount, due_on, triggered = schedule[i]
            applied = min(amount, credit)
            schedule[i] = (title, percent, amount - applied, due_on, triggered)
            credit -= applied
            if not credit:
                break
    remaining_paid = max(paid, Decimal(0))
    milestones = []
    for title, percent, amount, due_on, triggered in schedule:
        applied = min(remaining_paid, amount)
        remaining_paid -= applied
        outstanding = amount - applied
        status = "Upcoming"
        if outstanding == 0:
            status = "Paid"
        elif due_on and due_on <= today:
            status = ("Overdue" if due_on < today else "Due now") if triggered else "Expected now"
        milestones.append({"title": title, "percent": percent, "amount": float(amount),
                           "paid": float(applied), "due": float(outstanding),
                           "dueOn": due_on.isoformat() if due_on else None, "estimated": bool(due_on and not triggered),
                           "status": status})
    return {
        "approved": approved, "deal": deal, "terms": terms, "approvedAt": approved_on.isoformat() if approved_on else None,
        "scannedOn": today.isoformat(), "manufacturingAt": start.isoformat() if start else None,
        "manufacturingEstimated": not terms.get("manufacturingAt"),
        "delivery": [day.isoformat() for day in delivery] if delivery else [],
        "deliveryDaysLeft": max(0, (delivery[-1] - today).days) if delivery and not delivered else None,
        "installation": [day.isoformat() for day in installation] if installation else [],
        "additions": rows, "addedTotal": float(extra), "payments": payments, "paid": float(paid),
        "total": float(base + extra), "balance": float(base + extra - paid),
        "milestones": milestones, "nextPayment": next((m for m in milestones if m["due"] > 0), None),
    }


def account_rows(account: Mapping[str, Any]) -> list[tuple[str, str]]:
    from WEOS.factory.pdf_fonts import money_text

    a, terms = account, account["terms"]
    rows = [
        ("Approved amount", money_text(terms["approvedAmount"])),
        ("GST included in approved amount", money_text(terms["includedGst"])),
        ("Net adjustments", money_text(a["addedTotal"])),
        ("Total payable", money_text(a["total"])),
        ("Total received", money_text(a["paid"])),
        ("Balance outstanding", money_text(max(a["balance"], 0))),
    ]
    if deal := a.get("deal"):
        rows.insert(0, ("Original quote (incl. GST)", money_text(deal["original"])))
        if deal["kind"] != "unchanged":
            label = "Negotiated discount" if deal["kind"] == "discount" else "Increase from original quote"
            percent = f" ({deal['percent']:.2f}%)" if deal["percent"] is not None else ""
            rows.insert(2, (label, money_text(deal["difference"]) + percent))
    if a["balance"] < 0:
        rows.append(("Customer credit", money_text(-a["balance"])))
    if a["nextPayment"]:
        next_payment = a["nextPayment"]
        date_label = next_payment["dueOn"] or "Date to be agreed"
        if next_payment["estimated"]:
            date_label = "Estimated from " + date_label
        rows.append(("Next payment", f"{next_payment['title']} · {money_text(next_payment['due'])} · {date_label} · {next_payment['status']}"))
    for key, label in (("approvedAt", "Approved on"), ("scannedOn", "As of"),
                       ("manufacturingAt", "Manufacturing start (planned)" if a["manufacturingEstimated"] else "Manufacturing started")):
        if a[key]:
            rows.append((label, a[key]))
    for key, label, actual in (("delivery", "Delivery", "deliveredAt"), ("installation", "Installation", "installedAt")):
        if a[key]:
            rows.append((f"Expected {label.lower()}", " to ".join(a[key])))
        if terms.get(actual):
            rows.append((f"{label} completed", terms[actual]))
    if a["deliveryDaysLeft"] is not None:
        received_by = date.fromisoformat(a["delivery"][-1])
        late_days = (date.fromisoformat(a["scannedOn"]) - received_by).days
        if late_days > 0:
            rows.append(("Delivery past latest expected date", f"{late_days} days"))
        else:
            rows.append(("Days to latest expected delivery", str(a["deliveryDaysLeft"])))
    for entry in a["milestones"]:
        pct = f" ({entry['percent']:g}%)" if entry["percent"] is not None else ""
        milestone_date = entry["dueOn"] or "Date to be agreed"
        if entry["estimated"]:
            milestone_date = "Estimated from " + milestone_date
        rows.append((entry["title"] + pct,
                     f"{milestone_date} · {money_text(entry['amount'])} · Paid {money_text(entry['paid'])} · Due {money_text(entry['due'])}"))
    for row in a["additions"]:
        if row.get("adjustmentKind"):
            direction = "Deduction" if row["adjustmentKind"] == "deduction" else "Charge"
            parts = [str(row["date"])]
            if "gstAmount" in row:  # Itemized work entered in Master Ledger.
                parts.append(f"Qty {row['qty']:g}")
                if row.get("size"):
                    parts.append(row["size"])
                if row.get("gstAmount"):
                    parts.append(f"GST included {money_text(row['gstAmount'])}")
                if row.get("note"):
                    parts.append(row["note"])
            parts.append(money_text(row["amount"]))
            rows.append((f"{direction}: {row['productType']}", " · ".join(parts)))
        else:
            rows.append((f"Added: {row['productType']}", f"{row['date']} · {row['size']} · Qty {row['qty']:g} × {money_text(row['rate'])} · {money_text(row['amount'])}" + (f" · {row['note']}" if row.get('note') else '')))
    for row in a["payments"]:
        rows.append(("Payment / refund", f"{str(row.get('date') or '')[:10]} · {row['paymentMode']} · {money_text(row['amount'])}"))
    return rows


def append_account_pdf(original: bytes, account: Mapping[str, Any], quote_number: str, company: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from WEOS.factory.pdf_fonts import ensure_rupee_font, set_font
    from reportlab.pdfgen import canvas

    ensure_rupee_font()
    font_probe = canvas.Canvas(BytesIO())
    normal = set_font(font_probe, 9)
    bold = set_font(font_probe, 9, bold=True)
    body = ParagraphStyle("Order account", fontName=normal, fontSize=9, leading=13, spaceAfter=7)
    heading = ParagraphStyle("Order heading", fontName=bold, fontSize=15, leading=19, textColor=colors.HexColor("#16445b"))
    appendix = BytesIO()
    flow = [Paragraph(escape(company), heading), Spacer(1, 10),
            Paragraph(escape(f"Order account · {quote_number}"), heading), Spacer(1, 14)]
    for label, value in account_rows(account):
        style = ParagraphStyle("Next payment", parent=body, backColor=colors.HexColor("#fff2ce")) if label == "Next payment" else body
        flow.append(Paragraph(f'<font name="{bold}">{escape(label)}</font> · {escape(value)}', style))
    SimpleDocTemplate(appendix, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40).build(flow)
    combined = PdfWriter()
    combined.append(PdfReader(BytesIO(original)))
    combined.append(PdfReader(BytesIO(appendix.getvalue())))
    output = BytesIO()
    combined.write(output)
    return output.getvalue()


def verify_customer_mobile(doc: Mapping[str, Any], mobile: str, client: str) -> None:
    """Check the saved full number without putting it into URLs or cookies."""
    from hmac import compare_digest
    from WEOS.factory.quote_share import _clean_phone, _customer_phone_for_doc

    def normalise(value):
        digits = _clean_phone(value)
        return digits[2:] if len(digits) == 12 and digits.startswith("91") else digits

    expected = normalise(_customer_phone_for_doc(doc))
    candidate = normalise(mobile)
    _check_verification_rate(str(doc.get("projectId") or ""), client)
    if len(expected) < 10 or len(candidate) != len(expected) or not compare_digest(expected, candidate):
        raise PermissionError("Enter the full mobile number saved on this quote.")


_verification_lock = Lock()
_verification_attempts: dict[tuple[str, str], tuple[float, int]] = {}


def _check_verification_rate(project_id: str, client: str) -> None:
    now = monotonic()
    key = (project_id, client)
    with _verification_lock:
        if len(_verification_attempts) >= 4096:
            for candidate, (expires, _) in list(_verification_attempts.items()):
                if expires <= now:
                    del _verification_attempts[candidate]
        expires, count = _verification_attempts.get(key, (now + 300, 0))
        if expires <= now:
            expires, count = now + 300, 0
        if count >= 10 or (key not in _verification_attempts and len(_verification_attempts) >= 4096):
            raise PermissionError("Too many verification attempts. Try again in a few minutes.")
        _verification_attempts[key] = (expires, count + 1)


def payment_stages(terms: Mapping[str, Any]) -> tuple[str, str, str]:
    if terms.get("deliveryPaymentTiming") == "before_delivery":
        return (STAGES[0], "Before material delivery", STAGES[2])
    return STAGES


def payment_terms_text(terms: Mapping[str, Any]) -> str:
    if not terms.get("percentages"):
        return ""
    percentages = " · ".join(f"{p:g}% {label.lower()}" for label, p in zip(payment_stages(terms), terms["percentages"]))
    delivery = terms["deliveryDays"]
    installation = terms["installationDays"]
    anchor = "quote approval" if terms.get("deliveryAnchor") == "approval" else "manufacturing start"
    return (f"{percentages}.\n"
            f"Estimated delivery: {delivery[0]}–{delivery[1]} days from {anchor}. "
            f"Estimated installation: {installation[0]}–{installation[1]} days from delivery.")



def offered_terms_text(doc: Mapping[str, Any]) -> str:
    """Tell the customer which negotiated total their approval will accept."""
    terms = doc.get("orderTerms") or {}
    if terms.get("approvedAmount") is None or str(doc.get("status") or "").lower() in CONFIRMED_STATUSES:
        return ""
    from WEOS.factory.pdf_fonts import money_text

    return (f"Order amount upon approval: {money_text(terms['approvedAmount'])} "
            f"(including {money_text(terms['includedGst'])} GST).")
