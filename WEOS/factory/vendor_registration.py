"""Email-verified signup for vendors without an Indian GST registration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
import secrets

from WEOS.db.durable_store import get_json, mutate_json, put_json
from WEOS.factory.company_store import (
    is_independent_workspace, iter_company_docs, load_company_by_gst, save_company_by_gst, validate_login_pin,
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")
_ACK = {
    "ok": True,
    "message": "Activation requested. Your account is not active until you open the email link and set a PIN. If you already use this mobile and email for the same company, log in or use Forgot PIN.",
}


def _email_key(email: str) -> str:
    return "vendor-email:" + sha256(email.strip().casefold().encode()).hexdigest()


def _activation_key(token: str) -> str:
    return "vendor-activation:" + sha256(token.encode()).hexdigest()


def _signup_pair_key(email: str, mobile: str) -> str:
    identity = f"{email.strip().casefold()}|{mobile}"
    return "vendor-signup-pair:" + sha256(identity.encode()).hexdigest()


def companies_for_email(email: str) -> list[dict]:
    target = email.strip().casefold()
    if not target:
        return []
    return [row for row in iter_company_docs()
            if str(row.get("email") or "").strip().casefold() == target]


def workspace_for_email(email: str) -> str | None:
    """Return a unique verified workspace only, never guess between companies."""
    rows = [row for row in companies_for_email(email) if is_independent_workspace(row.get("gstNo"))]
    return rows[0]["gstNo"] if len(rows) == 1 else None


def request_vendor_signup(*, name: str, phone: str, email: str, tax_id: str, base_url: str) -> dict:
    from WEOS.factory.company_mail import send_email
    from WEOS.factory.company_workspace import recovery_mobile

    name, phone, email, tax_id = name.strip(), phone.strip(), email.strip().casefold(), tax_id.strip()
    if not name or not re.fullmatch(r"[+() .0-9-]{7,25}", phone) or not 7 <= len(recovery_mobile(phone)) <= 15:
        raise ValueError("Enter your name and a valid mobile number.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    if not base_url:
        raise RuntimeError("Email signup is temporarily unavailable.")
    mobile = recovery_mobile(phone)
    siblings = companies_for_email(email)
    if any(recovery_mobile(str(company.get("phone") or "")) == mobile for company in siblings):
        return dict(_ACK)
    pair_key = _signup_pair_key(email, mobile)
    row = mutate_json(
        pair_key, "vendor_signup_pair",
        lambda prior, _session: prior or {"workspace": "CLW" + secrets.token_hex(16).upper()},
        create=True,
    )
    workspace = row["workspace"]
    if load_company_by_gst(workspace):
        return dict(_ACK)
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    profile = {"companyName": name, "phone": phone, "email": email, "taxId": tax_id}
    if not put_json(_activation_key(token), "vendor_signup_activation", {
        "workspace": workspace, "expiresAt": expires, "profile": profile, "registryKey": pair_key,
    }):
        raise RuntimeError("Email signup is temporarily unavailable.")
    shared_email_warning = (
        f"This email is already registered for another CutList company. "
        f"The company for mobile ending {mobile[-4:]} will be a separate workspace.\n\n"
        if siblings else ""
    )
    sent = send_email(email, "Activate your CutList account",
                      f"Set your CutList PIN using this link within one hour:\n\n"
                      f"{base_url.rstrip('/')}/activate-account?token={token}\n\n"
                      f"{shared_email_warning}"
                      "Ignore this email if you did not request an account.",
                      purpose="vendor-activation")
    if not sent:
        # Keep the public response independent of account existence.
        from WEOS.db.durable_store import delete_key
        delete_key(_activation_key(token))
    return dict(_ACK)


def confirm_vendor_signup(token: str, pin: str) -> dict:
    if not _TOKEN_RE.fullmatch(token or ""):
        raise ValueError("This activation link is invalid or expired.")
    pin = validate_login_pin(pin)
    row = get_json(_activation_key(token)) or {}
    if not isinstance(row, dict) or str(row.get("expiresAt") or "") <= datetime.now(timezone.utc).isoformat():
        raise ValueError("This activation link is invalid or expired.")
    workspace = row.get("workspace")
    profile = row.get("profile")
    if not is_independent_workspace(workspace) or not isinstance(profile, dict):
        raise ValueError("This activation link is invalid or expired.")
    from WEOS.factory.company_workspace import recovery_mobile
    email = str(profile.get("email") or "")
    mobile = recovery_mobile(str(profile.get("phone") or ""))
    pair_key = _signup_pair_key(email, mobile)
    # Honour already-issued one-hour links from the previous email-only registry.
    expected = pair_key if row.get("registryKey") else _email_key(email)
    if not mobile or (row.get("registryKey") and row["registryKey"] != expected):
        raise ValueError("This activation link is invalid or expired.")
    identity = get_json(expected) or {}
    if not isinstance(identity, dict) or identity.get("workspace") != workspace:
        raise ValueError("This activation link is invalid or expired.")
    if any(recovery_mobile(str(company.get("phone") or "")) == mobile
           for company in companies_for_email(email)):
        raise ValueError("This company already has an account. Log in or use Forgot PIN.")
    # Creating the unique account is atomic: competing links cannot replace the PIN.
    save_company_by_gst(workspace, {**profile, "loginPin": pin}, create_only=True)
    from WEOS.db.durable_store import delete_key
    delete_key(_activation_key(token))
    return {"ok": True}
