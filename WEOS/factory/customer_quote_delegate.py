"""Delegated quote visibility and transaction-specific dual approval."""
from __future__ import annotations

import hmac
import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select, update

from WEOS.db.durable_store import get_json, mutate_json
from WEOS.db.models import CustomerAdvance, DurableRecord
from WEOS.factory.customer_order_alerts import _base, _key
from WEOS.factory.customer_panel_session import cookie_name, issue_verified_session, verify_session
from WEOS.factory.public_quote_access import _signing_secret


def role_for(doc):
    try:
        settings = get_json(_key(doc)) or {}
    except ValueError:
        return None
    contact = settings.get("contact") or {}
    if settings.get("enabled") and contact.get("confirmed") and contact.get("access") and contact.get("dropHash"):
        return contact
    return None


def _role_binding(role):
    return role.get("accessRevision") or role["dropHash"]


def role_cookie(doc):
    return cookie_name(doc).replace("-customer-", "-delegate-")


def _role_proof_doc(doc, role):
    return {**doc, "customerEmail":role["email"],
            "shareToken":str(doc.get("shareToken") or doc.get("quoteShareToken") or "")+"|delegate|"+_role_binding(role)}


def _role_mobile(role):
    return re.sub(r"\D", "", role["phone"])


def _secret():
    return bytes.fromhex(_signing_secret())


def issue_role_session(doc, role):
    return issue_verified_session(_role_proof_doc(doc,role), _role_mobile(role), _secret())


def has_role_session(doc, proof):
    if not proof:
        return False
    role = role_for(doc)
    return bool(role and verify_session(_role_proof_doc(doc,role),_role_mobile(role),proof,_secret()))


def role_code(doc, provided_digits, otp=None):
    from WEOS.factory.quote_share import _verify_last6
    from WEOS.factory.quote_approval_otp import consume_approval_code, send_approval_code

    role = role_for(doc)
    if not role:
        raise PermissionError("Ask the customer to grant access to your confirmed contact first.")
    verified = _verify_last6(_role_mobile(role), provided_digits, who="contact mobile")
    proof_doc = _role_proof_doc(doc,role)
    if otp is None:
        send_approval_code(proof_doc,verified,purpose="delegate-session")
        return None
    consume_approval_code(proof_doc,verified,otp,purpose="delegate-session")
    return issue_role_session(doc,role)


def _challenge_key(doc):
    return "order-delegate-decision:"+hashlib.sha256(_key(doc).encode()).hexdigest()


def _code_digest(secret, request_id, actor, code):
    return hmac.new(secret,f"dual-decision-v1|{request_id}|{actor}|{code}".encode(),hashlib.sha256).hexdigest()


def _pay_total(session, doc):
    from WEOS.factory.order_account import money

    q = str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip().upper()
    total = session.scalar(select(func.coalesce(func.sum(CustomerAdvance.amount),0)).where(
        CustomerAdvance.project_id == str(doc["projectId"]),
        func.upper(CustomerAdvance.company_gst) == str(doc["companyGst"]).strip().upper(),
        func.upper(func.trim(CustomerAdvance.quote_id)) == q,
    ))
    return money(total)


def lock_payment_project(session, pid):
    """Use the same project row as dual approval while posting/removing money."""
    if not pid:
        return
    from WEOS.factory.project_store import _project_db_key
    key = _project_db_key(str(pid))
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(DurableRecord).where(DurableRecord.key==key).values(key=DurableRecord.key))
    return session.scalar(select(DurableRecord).where(DurableRecord.key==key).with_for_update())


def _facts(doc, session, decision):
    from WEOS.factory.order_account import money, prepare_terms
    from WEOS.factory.quote_share import scanner_decision_windows
    from WEOS.factory.currency import resolve_currency

    if str(doc.get("status") or "").lower() not in {"active","draft","unused"}:
        raise ValueError("Only an open quote can receive a delegated decision.")
    scan=scanner_decision_windows(doc)
    if (decision=="approve" and (not scan.get("canApprove") or scan.get("needsPricing"))
            or decision=="reject" and not scan.get("canReject")):
        raise ValueError("The decision window is closed or pricing is incomplete.")
    terms=prepare_terms(doc,doc.get("orderTerms") or {})
    amount=money(terms["approvedAmount"])
    if amount <= Decimal(0):
        raise ValueError("Save a priced quote before requesting approval.")
    paid=_pay_total(session,doc)
    return {"revision":str(doc.get("updatedAt") or ""),"quoteId":str(doc.get("quotationId") or doc["quoteNumber"]),
            "currency":resolve_currency(doc), "amount":str(amount), "gst":str(money(terms["includedGst"])),
            "paid":str(paid), "newBalance":str(amount-paid) if decision=="approve" else None}


def _public(row):
    if not row or not row.get("requestId"):
        return {}
    names=("requestId","decision","state","requestedBy","requestRole","details","approvedBy")
    safe={k:row[k] for k in names if k in row}
    safe["verified"] = sorted(row.get("verified") or [])
    if row.get("state")=="pending" and row.get("expires",0)<=time.time():
        safe["state"]="expired"
    return safe


def current(doc):
    row=get_json(_challenge_key(doc))
    return _public(row)


def request_decision(doc, role, decision):
    from WEOS.db.engine import session_scope
    from WEOS.factory.company_mail import send_email

    if decision not in {"approve","reject"}:
        raise ValueError("Choose approve or reject.")
    with session_scope() as session:
        details=_facts(doc,session,decision)
    secret=_secret()
    request_id=secrets.token_hex(24)
    codes={actor:f"{secrets.randbelow(1000000):06d}" for actor in ("customer","delegate")}
    # Even in the unlikely equal-value case, neither code may be usable by both actors.
    while codes["customer"] == codes["delegate"]:
        codes["delegate"]=f"{secrets.randbelow(1000000):06d}"
    now=time.time()
    row={"requestId":request_id,"decision":decision,"state":"pending","requestedBy":role["name"],"requestRole":role["role"],
         "details":details,"roleHash":_role_binding(role),"sentAt":now,"expires":now+600,
         "verified":[],"tries":{"customer":0,"delegate":0},
         "tags":{a:_code_digest(secret,request_id,a,c) for a,c in codes.items()}}
    def reserve(previous,_session):
        old = previous or {}
        if old.get("state")=="applied":
            raise ValueError("A decision has already been completed for this quote.")
        if now - float(old.get("sentAt") or 0) < 60:
            raise ValueError("A request was just sent. Wait one minute before requesting new codes.")
        history=[v for v in old.get("sendTimes",[]) if v > now-3600]
        if len(history)>=4:
            raise ValueError("Too many requests. Try again later.")
        row["sendTimes"]=[now,*history]
        return row
    qkey=_challenge_key(doc)
    mutate_json(qkey,"delegated_quote_decision",reserve,create=True)
    for actor,email in (("customer",str(doc["customerEmail"]).strip()),("delegate",role["email"])):
        token=str(doc.get("shareToken") or doc["quoteShareToken"])
        entry=_base()+"/q/"+token+("/delegate" if actor=="delegate" else "")
        balance=(f"{details['currency']} {Decimal(details['newBalance']):,.2f}" if details["newBalance"] is not None
                 else "No order will be approved; existing payment records will not change.")
        body=(f"{role['name']} ({role['role']}) requested to {decision} quote {details['quoteId']}.\n"
              f"Quote amount including GST: {details['currency']} {Decimal(details['amount']):,.2f}\n"
              f"Already recorded: {details['currency']} {Decimal(details['paid']):,.2f}\n"
              f"Balance after this decision: {balance}\n\n"
              f"Your own approval code (copy this line):\n\n{codes[actor]}\n\nIt expires in 10 minutes.\n"
              f"Review and enter only your own code: {entry}\n"
              "Both parties must confirm. Do not share your code. If you did not expect this, ignore the email.")
        if not send_email(email,"CutList delegated quote decision",body,purpose="delegate-quote-decision-otp"):
            def stop(previous,_session):
                if previous.get("requestId")==request_id:
                    return {**previous,"state":"delivery-failed","tags":{}}
                return previous
            mutate_json(qkey,"delegated_quote_decision",stop)
            raise RuntimeError("Both codes could not be sent. No decision was made.")
    return _public(row)


def confirm(doc, actor, request_id, code):
    """Consume each actor's code once; lock exact quote, role and payments to finalize."""
    from WEOS.factory.approved_quote_guard import enforce_write
    from WEOS.factory.project_store import _project_db_key, apply_project_status

    secret=_secret()
    key=_challenge_key(doc)
    answer={}
    failure=None
    def consume(previous, session):
        nonlocal answer,failure
        row=dict(previous or {})
        if row.get("state")!="pending" or row.get("requestId")!=request_id or row.get("expires",0)<=time.time():
            failure="This approval request is no longer active. Ask for new codes."
            return row
        project=session.scalar(select(DurableRecord).where(DurableRecord.key==_project_db_key(str(doc["projectId"]))).with_for_update())
        if not project:
            failure="The saved quote is no longer available."
            return {**row,"state":"stale","tags":{}}
        live=dict(project.payload or {})
        if str(live.get("companyGst") or "")!=str(doc.get("companyGst") or "") or _key(live)!=_key(doc):
            failure="The quote account changed. Ask for a fresh request."
            return {**row,"state":"stale","tags":{}}
        config=session.scalar(select(DurableRecord).where(DurableRecord.key==_key(live)).with_for_update())
        options=config.payload if config else {}
        role=(options or {}).get("contact") or {}
        if (not (options or {}).get("enabled") or not role.get("confirmed") or not role.get("access")
                or _role_binding(role)!=row["roleHash"]):
            failure="The customer changed delegated access. No decision was made."
            return {**row,"state":"stale","tags":{}}
        try:
            if _facts(live,session,row["decision"])!=row["details"]:
                raise ValueError
        except ValueError:
            failure="The amount, payment or quote changed. Ask for a fresh request."
            return {**row,"state":"stale","tags":{}}
        verified=list(row.get("verified") or [])
        if actor in verified:
            answer=_public(row)
            return row
        tries=dict(row["tries"])
        tries[actor]+=1
        row["tries"]=tries
        if not hmac.compare_digest(row["tags"].get(actor,""),_code_digest(secret,request_id,actor,code)):
            failure="That code is not valid for your role."
            if tries[actor]>=5:
                row.update(state="locked",tags={})
            return row
        verified.append(actor)
        row["verified"]=verified
        row["tags"]={k:v for k,v in row["tags"].items() if k!=actor}
        if len(verified)==2:
            from WEOS.factory.order_account import prepare_terms
            before=dict(live)
            decision=row["decision"]
            actor_label=str(live.get("customer") or "Verified customer")
            note=f"Requested by {row['requestedBy']} ({row['requestRole']}); independently confirmed by the contact and customer."
            terms=prepare_terms(live,live.get("orderTerms") or {}) if decision=="approve" else None
            apply_project_status(live,"approved" if decision=="approve" else "rejected",
                source="scanner",by_name=actor_label,note=note,order_terms=terms,sync_customer_profile=False)
            live["updatedAt"]=datetime.now(timezone.utc).isoformat()
            live["delegatedDecisionId"]=request_id
            enforce_write(before,live)
            project.payload=live
            row.update(state="applied",approvedBy=actor_label)
        answer=_public(row)
        return row
    mutate_json(key,"delegated_quote_decision",consume,create=True)
    if failure:
        raise ValueError(failure)
    return answer
