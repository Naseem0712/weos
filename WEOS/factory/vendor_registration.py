"""Email-verified signup for vendors without an Indian GST registration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
import secrets

from WEOS.db.durable_store import get_json, mutate_json, put_json
from WEOS.factory.company_store import (
    is_independent_workspace, load_company_by_gst, save_company_by_gst, validate_login_pin,
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")
_ACK = {
    "ok": True,
    "message": "Check your email for an activation link. If you already have an account with this email, log in or use Forgot PIN.",
}


def _email_key(email: str) -> str:
    return "vendor-email:" + sha256(email.strip().casefold().encode()).hexdigest()


def _activation_key(token: str) -> str:
    return "vendor-activation:" + sha256(token.encode()).hexdigest()


def workspace_for_email(email: str) -> str | None:
    row = get_json(_email_key(email)) or {}
    workspace = row.get("workspace", "") if isinstance(row, dict) else ""
    return workspace if is_independent_workspace(workspace) else None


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
    row = mutate_json(
        _email_key(email), "vendor_signup_email",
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
        "workspace": workspace, "expiresAt": expires, "profile": profile,
    }):
        raise RuntimeError("Email signup is temporarily unavailable.")
    sent = send_email(email, "Activate your CutList account",
                      f"Set your CutList PIN using this link within one hour:\n\n"
                      f"{base_url.rstrip('/')}/activate-account?token={token}\n\n"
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
    if workspace_for_email(str(profile.get("email") or "")) != workspace:
        raise ValueError("This activation link is invalid or expired.")
    # Creating the unique account is atomic: competing links cannot replace the PIN.
    save_company_by_gst(workspace, {**profile, "loginPin": pin}, create_only=True)
    from WEOS.db.durable_store import delete_key
    delete_key(_activation_key(token))
    return {"ok": True}
