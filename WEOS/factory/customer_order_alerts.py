"""Opt-in email notifications; an alert contact gains no account or quote access."""
from __future__ import annotations

from hashlib import sha256
import json
import logging
import os
import re
from secrets import token_hex
import time

from WEOS.db.durable_store import get_json, mutate_json, put_json

_LOG = logging.getLogger(__name__)
_KIND = "order_alert_settings"
ROLES = {"customer", "architect", "site", "accounts", "other"}
EVENTS = {"extra":"Extra work or a charge has been recorded.",
          "payment":"A payment has been recorded.",
          "request":"Your vendor responded to a request.",
          "proposal":"Your vendor responded to a special-price request.",
          "approved":"The quote has been approved."}


def _hash(txt):
    return sha256(txt.encode()).hexdigest()


def _key(doc):
    from WEOS.factory.quote_share import _customer_phone_for_doc
    parts = [doc.get("companyGst"), doc.get("projectId"), doc.get("quotationId") or doc.get("quoteNumber"),
             str(doc.get("customerEmail") or "").strip().casefold(), _customer_phone_for_doc(doc)]
    if not all(parts):
        raise ValueError("A saved customer email and mobile are required.")
    return "order-alert-options:" + _hash(json.dumps(parts))


def _base():
    from urllib.parse import urlsplit
    candidate = (os.environ.get("WEOS_PUBLIC_BASE_URL") or "https://weos.allukraft.com").strip().rstrip("/")
    parts = urlsplit(candidate)
    if parts.scheme == "https" and parts.hostname and not (parts.username or parts.password or parts.path or parts.query or parts.fragment):
        return candidate
    return "https://weos.allukraft.com"


def _index(token):
    return "order-alert-email:" + _hash(token)


def _read_token(token, purpose):
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("This alert link is invalid or expired.")
    row = get_json(_index(token))
    if not isinstance(row, dict) or row.get("purpose") != purpose or time.time() >= row.get("expiry",0):
        raise ValueError("This alert link is invalid or expired.")
    return row["key"]


def settings(doc):
    value = get_json(_key(doc)) or {}
    contact = value.get("contact") or {}
    return {"enabled": value.get("enabled") is True, "registeredEmail": str(doc.get("customerEmail") or ""),
            "contact": {k:contact[k] for k in ("name","phone","email","role","confirmed","access") if k in contact}}


def save(doc, *, enabled, name, phone, email, role, access=False):
    from WEOS.factory.company_mail import send_email

    key = _key(doc)
    primary = str(doc["customerEmail"]).strip().casefold()
    email, name, phone = email.strip().casefold(), " ".join(name.split()), phone.strip()
    remove = not any((email, name, phone))
    if not remove and (not name or role not in ROLES or not re.fullmatch(r"\+?[0-9][0-9 .()-]{5,23}", phone)
                       or len(re.sub(r"\D", "", phone)) not in range(7,16)
                       or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email)):
        raise ValueError("Enter the alert contact’s name, role, mobile and valid email.")
    needs_invite = False
    token = token_hex(32)
    token_hash = _hash(token)
    now = time.time()

    def edit(previous, _session):
        nonlocal needs_invite
        config = dict(previous or {})
        config["enabled"] = enabled
        if not enabled:
            # Opting out clears additional contact data and tokens.
            config.pop("contact", None)
            return config
        if remove or email == primary:
            config.pop("contact", None)
            return config
        existing = config.get("contact") or {}
        same = email == existing.get("email")
        contact = {"name":name,"phone":phone,"email":email,"role":role,
                   "confirmed": same and existing.get("confirmed") is True, "access":access is True}
        if same and contact["confirmed"]:
            if bool(existing.get("access")) != access or any(existing.get(k) != contact[k] for k in ("phone","name","role")):
                # Change the login binding, without breaking a previously issued opt-out link.
                contact["accessRevision"] = token_hex(16)
            elif existing.get("accessRevision"):
                contact["accessRevision"] = existing["accessRevision"]
            contact["dropHash"] = existing["dropHash"]
            contact["dropToken"] = existing["dropToken"]
        elif same and float(existing.get("sentAt") or 0) > now - 120:
            contact.update({k:existing[k] for k in ("pending","sentAt") if k in existing})
        else:
            contact.update(pending=token_hash,sentAt=now)
            needs_invite = True
        config["contact"] = contact
        return config

    mutate_json(key, _KIND, edit, create=True)
    if needs_invite:
        ok = put_json(_index(token), "order_alert_token", {"key":key,"purpose":"confirm","expiry":now+3600})
        body = ("A CutList customer entered this address for order alerts. This link confirms your email only; quote access requires a separate sign-in and customer permission.\n\n"
                f"Review and confirm here: {_base()}/order-alerts/contact/confirm/{token}\n\n")
        if access:
            from WEOS.factory.quote_share import is_opaque_share_token
            ref=str(doc.get("shareToken") or doc.get("quoteShareToken") or "")
            if is_opaque_share_token(ref):
                body += f"After you confirm, sign in with your own mobile and email code: {_base()}/q/{ref}/delegate\n\n"
        body += "If you were not expecting this, ignore this email. No alerts will be sent unless you confirm."
        ok = ok and send_email(email,"Confirm CutList order alerts",body,purpose="order-alert-contact-confirm")
        if not ok:
            def delivery_failed(previous, _session):
                config = dict(previous or {})
                contact = dict(config.get("contact") or {})
                if contact.get("pending") == token_hash:
                    contact.update(sentAt=0)
                    config["contact"] = contact
                return config
            mutate_json(key, _KIND, delivery_failed)
            return {**settings(doc), "message":"Customer alerts saved, but the extra contact invitation could not be sent. Try again."}
        return {**settings(doc), "message":"Customer alerts saved. The additional email must accept its invitation once."}
    return {**settings(doc), "message":"Alert settings saved."}


def contact_token_action(token, purpose):
    key = _read_token(token, purpose)
    new_token = token_hex(32)
    if purpose == "confirm" and not put_json(_index(new_token), "order_alert_token", {
        "key":key,"purpose":"remove","expiry":time.time()+365*24*3600}):
        raise RuntimeError("Alerts temporarily unavailable.")

    def edit(previous, _session):
        config = dict(previous or {})
        contact = dict(config.get("contact") or {})
        if purpose == "confirm" and config.get("enabled") and contact.get("pending") == _hash(token):
            contact.pop("pending",None)
            contact.update(confirmed=True,dropHash=_hash(new_token),dropToken=new_token)
            config["contact"] = contact
        elif purpose == "remove" and contact.get("dropHash") == _hash(token):
            config.pop("contact",None)
        else:
            raise ValueError("This alert link has already been used or replaced.")
        return config
    mutate_json(key, _KIND, edit)


def send_event(doc, kind, event_id):
    """Record an attempt before sending, so retries never send duplicates."""
    from WEOS.factory.company_mail import mail_configured, send_email
    from WEOS.factory.quote_share import is_opaque_share_token

    if kind not in EVENTS or not event_id or not mail_configured():
        return
    try:
        key = _key(doc)
        initial = get_json(key)
        if not initial or initial.get("enabled") is not True:
            return
        token = str(doc.get("shareToken") or doc.get("quoteShareToken") or "")
        to_email = str(doc["customerEmail"]).strip()
        recipients = []
        event = _hash(f"{kind}:{event_id}")

        def claim(previous, _session):
            config = dict(previous or {})
            attempts = list(config.get("attempts") or [])
            if config.get("enabled") is not True or event in attempts:
                return config
            config["attempts"] = [event, *attempts][:250]
            recipients.append((to_email, (_base()+"/q/"+token) if is_opaque_share_token(token) else ""))
            contact = config.get("contact") or {}
            if contact.get("confirmed") and contact.get("email") != to_email.casefold():
                recipients.append((contact["email"], _base()+"/order-alerts/contact/remove/"+contact["dropToken"]))
            return config
        mutate_json(key,_KIND,claim)
        for index,(email,url) in enumerate(recipients):
            message = EVENTS[kind]
            if url:
                message += ("\n\nOpen your verified customer panel: " if index == 0 else
                            "\n\nStop this alert copy: ") + url
            send_email(email, "CutList order update", message, purpose="order-alert-event")
    except Exception:
        _LOG.warning("An opted-in order alert could not be prepared.")
