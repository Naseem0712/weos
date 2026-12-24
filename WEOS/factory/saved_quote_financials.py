"""Bounded read for the Saved Quotes ledger; no project recovery or mutations."""
from collections import defaultdict
from decimal import Decimal
from sqlalchemy import select, or_, func
from WEOS.db.engine import init_db, session_scope
from WEOS.db.models import DurableRecord, CustomerAdvance
from WEOS.factory.order_account import money
from WEOS.factory.ledger_store import CONFIRMED_STATUSES, is_any_quote_id, _norm_qid, _ensure_ready
from WEOS.factory.currency import resolve_currency

def _summarize(row, doc, payments, additions, company, *, timeline=False):
    pid = str(row["projectId"])
    qid = _norm_qid(row.get("quotationId"))
    if not isinstance(doc, dict) or str(doc.get("companyGst") or "").upper() != company or doc.get("projectId") != pid:
        return {"state":"unverified"}
    if _norm_qid(doc.get("quotationId") or doc.get("quoteNumber")) != qid:
        return {"state":"unverified"}
    if str(doc.get("status") or "").lower() != str(row.get("status") or "").lower():
        return {"state":"unverified"}
    if row.get("packageQuoteCount") or doc.get("packageQuotes"):
        return {"state":"review"}
    approved = str(doc["status"]).lower() in CONFIRMED_STATUSES
    currency = resolve_currency(doc)
    paid = sum((money(p[1]) for p in payments if _norm_qid(p[0]) == qid or not p[0] or is_any_quote_id(p[0])), Decimal(0))
    if not approved:
        return {"state":"not-approved","received":float(paid),"currency":currency}
    terms = doc.get("orderTerms") or {}
    # Older approvals with no authoritative deal value must be reviewed rather than
    # showing the original quotation value as the amount due.
    if terms.get("approvedAmount") is None or terms.get("includedGst") is None:
        return {"state":"review","received":float(paid),"currency":currency}
    base = money(terms["approvedAmount"])
    tax = money(terms["includedGst"])
    if not 0 <= tax <= base:
        return {"state":"review"}
    changes = sum((money(a["amount"]) for a in additions if not a.get("quoteId") or _norm_qid(a["quoteId"]) == qid), Decimal(0))
    total = base + changes
    result = {"state":"approved","approved":float(base),"adjustments":float(changes),"payable":float(total),
            "received":float(paid),"balance":float(total-paid),"currency":currency,
            "handedOver":terms.get("handoverAt") or terms.get("installedAt")}
    if timeline:
        result["approvedAt"] = doc.get("approvedAt") or ((doc.get("approval") or {}).get("at"))
        result["adjustmentEvents"] = [{"date":a.get("date"), "amount":float(money(a["amount"]))}
            for a in additions if not a.get("quoteId") or _norm_qid(a["quoteId"])==qid]
    return result

def saved_quote_financials(company, rows, *, timeline=False):
    """Read only current page's project metadata, payment sums and adjustments, in three queries."""
    c = str(company).upper()
    ids = [str(r["projectId"]) for r in rows if r.get("projectId")]
    if not ids:
        return {}
    if not init_db().get("ok"):
        raise RuntimeError("Saved Quote ledger unavailable")
    _ensure_ready()
    fields = ("projectId","companyGst","status","quotationId","quoteNumber","currency","currencyCode","currency_code","moneyCurrency","approvedAt")
    payload = DurableRecord.payload
    keys = ["project:"+p for p in ids] + ["project_archived:"+p for p in ids]
    docs = {}
    totals = defaultdict(list)
    adjustments = defaultdict(list)
    with session_scope() as session:
        for record in session.execute(select(DurableRecord.key, *[payload[k].as_string() for k in fields], payload["orderTerms"], payload["approval"]).where(DurableRecord.key.in_(keys))):
            data = dict(zip(fields, record[1:-2]))
            data["orderTerms"], data["approval"] = record[-2:]
            # Exact tenant and storage scope separately verified below.
            if data.get("projectId") in ids and str(data.get("companyGst") or "").upper()==c:
                docs[data["projectId"]] = data
        safe = list(docs)
        if not safe:
            return {}
        for pid, qid, amount in session.execute(select(CustomerAdvance.project_id, CustomerAdvance.quote_id, func.sum(CustomerAdvance.amount)).where(
                CustomerAdvance.project_id.in_(safe), or_(CustomerAdvance.company_gst==c, CustomerAdvance.company_gst.is_(None), CustomerAdvance.company_gst=="")
                ).group_by(CustomerAdvance.project_id, CustomerAdvance.quote_id)):
            totals[pid].append((qid, amount))
        for key, data in session.execute(select(DurableRecord.key,payload).where(
                DurableRecord.kind=="order_addition", or_(*[DurableRecord.key.startswith("order-addition:"+p+":",autoescape=True) for p in safe]))):
            pid=key.split(":",2)[1]
            if isinstance(data,dict):
                adjustments[pid].append(data)
    result={}
    for row in rows:
        pid=str(row["projectId"])
        try:
            result[pid]=_summarize(row,docs.get(pid),totals[pid],adjustments[pid],c,timeline=timeline)
        except (TypeError, ValueError, KeyError):
            result[pid]={"state":"review"}
    return result
