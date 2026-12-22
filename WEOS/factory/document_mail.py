"""Company-selected copies of saved financial documents, and explicit party email.
Automatic delivery is opt-in and never triggered by a GET, preview or edit.
"""
from hashlib import sha256
from uuid import uuid4
import json
import re
from WEOS.db import durable_store


def _settings_key(company):
    return "document-mail-settings:" + company


def copy_enabled(company):
    row = durable_store.get_json(_settings_key(company), strict=True)
    return bool(isinstance(row, dict) and row.get("company") == company and row.get("enabled"))


def set_enabled(company, enabled):
    def edit(previous, _):
        if previous is not None and previous.get("company") != company:
            raise RuntimeError("Mail preferences do not match this workspace.")
        return {"company":company, "enabled": bool(enabled)}
    durable_store.mutate_json(_settings_key(company), "document-mail-settings", edit, create=True)
    return {"enabled": copy_enabled(company)}


def valid_address(value):
    text = str(value or "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", text) or any(c in text for c in "\r\n<>"):
        return ""
    return text


def draft(company, doc, *, recipient, receipt_id=None, amount=None, currency="INR", final=False, party=False):
    vendor = " ".join(str(company.get("companyName") or "Your company").split())[:90]
    name = " ".join(str(doc.get("customer") or "Customer").split())[:90] if party else vendor
    qid = str(doc.get("quotationId") or doc.get("quoteNumber") or "").strip()
    if receipt_id is None:
        subject = f"Quotation {qid} from {vendor}"
        body = (f"Hello {name},\n\nThank you for considering {vendor}. Please find your quotation attached. "
                "We look forward to helping with your project.") if party else (
                f"Hello {vendor},\n\nYour quotation {qid} is attached for your records and forwarding.")
    elif final:
        subject = f"Final payment receipt {receipt_id} · {qid}"
        body = (f"Hello {name},\n\nThank you for completing your payment of {currency} {amount:,.2f}. "
                f"Your receipt is attached. We appreciate your trust in {vendor} and look forward to serving you again.") if party else (
                f"Hello {vendor},\n\nThe final payment receipt for {currency} {amount:,.2f} on quote {qid} is attached.")
    else:
        subject = f"Payment receipt {receipt_id} · {qid}"
        body = (f"Hello {name},\n\nThank you for your payment of {currency} {amount:,.2f}. "
                "Please find the payment receipt attached for your records.") if party else (
                f"Hello {vendor},\n\nThe payment receipt for {currency} {amount:,.2f} on quote {qid} is attached.")
    contact = "\n".join(str(company.get(k) or "").strip() for k in ("companyName","address","phone","email","website") if company.get(k))
    if contact: body += "\n\n" + contact
    if not party: body += "\n\nThis copy is for your registered company email only."
    return {"recipient":recipient,"subject":subject,"message":body,"vendor":vendor}


def send_once(scope, event, draft, attachment):
    """At-most-once send attempt per saved event and recipient.

    Delivery ambiguity is intentionally not retried automatically. The PDF
    remains independently downloadable and the owner can forward that copy.
    """
    from WEOS.factory.company_mail import mail_configured, send_email
    if not mail_configured():
        return {"sent":False,"message":"Mail unavailable. You can still download this PDF."}
    identity = json.dumps([scope,event,draft["recipient"].casefold()], default=str, sort_keys=True)
    key = "document-delivery:" + sha256(identity.encode()).hexdigest()
    token = str(uuid4())
    reservation = {"scope":scope,"state":"sending","token":token}
    row = durable_store.mutate_json(key,"document-delivery",lambda old,_:old or reservation,create=True)
    if row.get("scope") != scope:
        raise RuntimeError("Delivery belongs to a different workspace.")
    if row.get("token") != token:
        return {"sent":row.get("state")=="sent","message":
                "PDF already sent." if row.get("state")=="sent" else
                "Previous mail attempt is not confirmed. Check the inbox; do not send duplicates."}
    accepted = False
    try:
        accepted = send_email(draft["recipient"],draft["subject"],draft["message"],purpose="financial-document",
                              attachment=attachment,vendor=draft["vendor"])
    finally:
        durable_store.mutate_json(key,"document-delivery",lambda old,_:dict(old,state="sent" if accepted else "uncertain"))
    return {"sent":accepted,"message":"PDF emailed successfully." if accepted else
            "Mail attempt not confirmed. Check the inbox before forwarding or retrying."}
