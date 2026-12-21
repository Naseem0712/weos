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


# Shared signup for GST and non-GST accounts. Existing activation links retain
# their original handler. A pending signup never stores the chosen credential.
_SIGNUP_OTP_TYPE = "vendor_signup_code"
_SIGNUP_OTP_ERROR = "The code is invalid or expired. Request a new code and try again."


def _code_key(challenge: str) -> str:
    return "vendor-code:" + sha256(challenge.encode()).hexdigest()


def _code_digest(challenge: str, code: str) -> str:
    from hmac import digest
    return digest(challenge.encode(), code.encode(), "sha256").hex()


def request_signup_code(*, name: str, phone: str, email: str, gst: str = "") -> dict:
    from WEOS.db.durable_store import delete_key
    from WEOS.factory.company_mail import send_email
    from WEOS.factory.company_workspace import recovery_mobile, validate_gstin_format

    name, phone, email, gst = name.strip(), phone.strip(), email.strip().casefold(), gst.strip().upper()
    if not name or not re.fullmatch(r"[+() .0-9-]{7,25}", phone) or not 7 <= len(recovery_mobile(phone)) <= 15:
        raise ValueError("Enter your company name and a valid mobile number.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    if gst and not validate_gstin_format(gst):
        raise ValueError("Enter a valid GSTIN or choose Without GSTIN.")
    challenge = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    key = _code_key(challenge)
    if not put_json(key, _SIGNUP_OTP_TYPE, {
        "expiresAt": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
        "digest": _code_digest(challenge, code),
        "attempts": 0,
        "gst": gst,
        "profile": {"companyName": name, "phone": phone, "email": email},
    }):
        raise RuntimeError("Email signup is temporarily unavailable.")
    try:
        sent = send_email(email, "Your CutList verification code",
                          f"Your CutList verification code is {code}. Enter it on the same signup screen within 10 minutes.\n\n"
                          "Ignore this email if you did not request an account.",
                          purpose="vendor-activation")
    except Exception:
        sent = False
    if not sent:
        delete_key(key)
        raise RuntimeError("Email signup is temporarily unavailable.")
    return {"ok": True, "challenge": challenge}


def confirm_signup_code(challenge: str, code: str, pin: str) -> dict:
    from WEOS.factory.company_workspace import recovery_mobile

    if not _TOKEN_RE.fullmatch(challenge or "") or not re.fullmatch(r"[0-9]{6}", code or ""):
        raise ValueError(_SIGNUP_OTP_ERROR)
    credential = validate_login_pin(pin)
    key = _code_key(challenge)
    verified = None

    def consume(row, _session):
        nonlocal verified
        if (not isinstance(row, dict) or not row.get("digest") or
                row.get("expiresAt", "") <= datetime.now(timezone.utc).isoformat() or
                int(row.get("attempts", 0)) >= 5):
            return row
        if not secrets.compare_digest(row["digest"], _code_digest(challenge, code)):
            return {**row, "attempts": int(row.get("attempts", 0)) + 1}
        verified = row
        return {"expiresAt": row["expiresAt"], "used": True}

    try:
        mutate_json(key, _SIGNUP_OTP_TYPE, consume)
    except FileNotFoundError:
        raise ValueError(_SIGNUP_OTP_ERROR) from None
    if not verified:
        raise ValueError(_SIGNUP_OTP_ERROR)
    _create_verified_workspace(verified, credential)
    return {"ok": True}


def _create_verified_workspace(verified: dict, credential: str) -> str:
    from WEOS.factory.company_workspace import recovery_mobile

    gst = verified["gst"]
    profile = verified["profile"]
    email = profile["email"]
    mobile = recovery_mobile(profile["phone"])
    if any(recovery_mobile(str(doc.get("phone") or "")) == mobile for doc in companies_for_email(email)):
        raise ValueError("This company already has an account. Sign in or use Forgot PIN or password.")
    if gst:
        from WEOS.factory.platform_usage import owner_gst
        if gst == owner_gst():
            raise ValueError("This workspace must be set up by the operator.")
        workspace = gst
    else:
        pair = mutate_json(_signup_pair_key(email, mobile), "vendor_signup_pair",
                           lambda row, _session: row or {"workspace": "CLW" + secrets.token_hex(16).upper()},
                           create=True)
        workspace = pair["workspace"]
        if not is_independent_workspace(workspace):
            raise ValueError("This account could not be created. Please contact CutList support.")
    save_company_by_gst(workspace, {**profile, "loginPin": credential}, create_only=True)
    return gst or email


_SIGNUP_LINK_TYPE = "vendor_signup_verify_link"
_SIGNUP_LINK_ERROR = "This verification link is invalid, expired, or already used. Open Create account to request a new link, or sign in if your account is ready."


def _signup_link_key(token: str) -> str:
    return "vendor-signup-link:" + sha256(token.encode()).hexdigest()


def request_signup_link(*, name: str, phone: str, email: str, gst: str = "") -> dict:
    from WEOS.db.durable_store import delete_key
    from WEOS.factory.company_mail import send_email
    from WEOS.factory.company_workspace import recovery_mobile, validate_gstin_format

    name, phone, email, gst = name.strip(), phone.strip(), email.strip().casefold(), gst.strip().upper()
    if not name or not re.fullmatch(r"[+() .0-9-]{7,25}", phone) or not 7 <= len(recovery_mobile(phone)) <= 15:
        raise ValueError("Enter your company name and a valid mobile number.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    if gst and not validate_gstin_format(gst):
        raise ValueError("Enter a valid GSTIN or choose Without GSTIN.")
    token = secrets.token_urlsafe(32)
    key = _signup_link_key(token)
    if not put_json(key, _SIGNUP_LINK_TYPE, {
        "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        "gst": gst,
        "profile": {"companyName": name, "phone": phone, "email": email},
    }):
        raise RuntimeError("Email signup is temporarily unavailable.")
    # Only the verified mailbox can choose the credential. Opening or
    # previewing a link must never activate anything: confirmation is a POST.
    link = f"https://weos.allukraft.com/signup#verify-email={token}"
    try:
        sent = send_email(email, "Verify your email for CutList",
                          "You entered this email address when creating a CutList account. "
                          "Select Verify email to continue. This link expires in one hour.\n\n"
                          f"Verify email: {link}\n\n"
                          "If you didn’t request this, ignore this email. "
                          "Your account won’t be activated unless you confirm.",
                          purpose="vendor-activation")
    except Exception:
        sent = False
    if not sent:
        delete_key(key)
        raise RuntimeError("Email signup is temporarily unavailable.")
    return {"ok": True}


def confirm_signup_link(token: str, pin: str) -> dict:
    if not _TOKEN_RE.fullmatch(token or ""):
        raise ValueError(_SIGNUP_LINK_ERROR)
    credential = validate_login_pin(pin)
    verified = None

    def consume(row, _session):
        nonlocal verified
        if (not isinstance(row, dict) or not isinstance(row.get("profile"), dict)
                or row.get("expiresAt", "") <= datetime.now(timezone.utc).isoformat()):
            return row
        verified = row
        return {"expiresAt": row["expiresAt"], "used": True}

    try:
        mutate_json(_signup_link_key(token), _SIGNUP_LINK_TYPE, consume)
    except FileNotFoundError:
        raise ValueError(_SIGNUP_LINK_ERROR) from None
    if not verified:
        raise ValueError(_SIGNUP_LINK_ERROR)
    return {"ok": True, "identifier": _create_verified_workspace(verified, credential)}

