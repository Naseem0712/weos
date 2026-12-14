"""Durable public quote share tokens + live scan record.

QR codes encode ``/q/{token}`` (also ``/scan/{token}``). The token is stable
across quote edits; scanning always reads the latest project + ledger from DB,
never a frozen PDF snapshot.

Tokens live on the project document (``shareToken``) and as a durable index
row ``quote_share:{token}`` so lookup survives redeploys.
"""

from __future__ import annotations

import html
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

_log = logging.getLogger("weos.quote_share")

TOKEN_KEY_PREFIX = "quote_share:"
OLD_DRAFT_DAYS = 30
SCANNER_REJECT_DAYS = 7
SCANNER_APPROVE_DAYS = 15
ACCESS_PERMISSION_KEYS = ("design", "rate", "amount", "advances", "pdf")
DEFAULT_ACCESS_PERMISSIONS = {
    "design": True,
    "rate": False,
    "amount": False,
    "advances": True,
    "pdf": False,
}


def _parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def scanner_decision_windows(doc: Mapping[str, Any] | None, *, now: datetime | None = None) -> dict[str, Any]:
    """Public QR scanner: reject ≤ 7 days, approve ≤ 15 days from generate date.

    Company panel approve/reject is unlimited and must not use this helper.
    """
    src = doc if isinstance(doc, Mapping) else {}
    generated = _parse_iso(src.get("createdAt") or src.get("generatedAt") or src.get("updatedAt"))
    stamp = now or datetime.now(timezone.utc)
    if generated is not None and generated.tzinfo is None:
        generated = generated.replace(tzinfo=timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    status = str(src.get("status") or "draft").strip().lower() or "draft"
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES

    already_approved = status in CONFIRMED_STATUSES
    already_rejected = status in {"rejected", "cancelled", "canceled"}
    age_days = None
    if generated is not None:
        age_days = max(0.0, (stamp - generated).total_seconds() / 86400.0)
    can_reject = (not already_rejected) and age_days is not None and age_days <= SCANNER_REJECT_DAYS
    can_approve = (not already_approved) and age_days is not None and age_days <= SCANNER_APPROVE_DAYS
    needs_pricing = False
    if src.get("lastOfflineSyncId"):
        from WEOS.factory.offline_draft_sync import offline_pricing_pending

        needs_pricing = offline_pricing_pending(src)
        can_approve = can_approve and not needs_pricing
    reject_until = (generated + timedelta(days=SCANNER_REJECT_DAYS)).isoformat() if generated else None
    approve_until = (generated + timedelta(days=SCANNER_APPROVE_DAYS)).isoformat() if generated else None
    return {
        "generatedAt": generated.isoformat() if generated else None,
        "ageDays": round(age_days, 2) if age_days is not None else None,
        "canApprove": bool(can_approve),
        "needsPricing": needs_pricing,
        "canReject": bool(can_reject),
        "approveUntil": approve_until,
        "rejectUntil": reject_until,
        "approveDays": SCANNER_APPROVE_DAYS,
        "rejectDays": SCANNER_REJECT_DAYS,
        "alreadyApproved": already_approved,
        "alreadyRejected": already_rejected,
    }


def _clean_phone(value: Any) -> str:
    import re

    return re.sub(r"\D", "", str(value or ""))


def _mask_phone(value: Any, *, prefix: int = 4, suffix: int = 1) -> str:
    digits = _clean_phone(value)
    if not digits:
        return ""
    n = len(digits)
    # Show the beginning for recognition and only one ending digit. The hidden
    # middle must include the last-6 verification digits, so never expose last 4.
    pre = max(1, min(int(prefix or 0), n - 2))
    suf = max(0, min(int(suffix or 0), n - pre - 1))
    if n <= 6:
        pre = 1
        suf = 1 if n > 2 else 0
    hidden = max(1, n - pre - suf)
    return digits[:pre] + ("*" * hidden) + (digits[-suf:] if suf else "")


def _last_digits(value: Any, *, count: int = 6) -> str:
    digits = _clean_phone(value)
    return digits[-count:] if digits and len(digits) >= count else digits


def _customer_phone_for_doc(doc: Mapping[str, Any]) -> str:
    phone = _clean_phone(doc.get("customerMobile"))
    if phone:
        return phone
    customer_name = str(doc.get("customer") or "").strip()
    if customer_name:
        try:
            from WEOS.factory.customer_store import load_customer_profile

            profile = load_customer_profile(customer_name, company_gst=_norm_gst(doc.get("companyGst"))) or {}
            return _clean_phone(profile.get("phone"))
        except Exception:
            return ""
    return ""


def _verify_last6(expected_phone: Any, provided: Any, *, who: str = "mobile") -> str:
    expected = _clean_phone(expected_phone)
    got = _clean_phone(provided)
    if len(expected) < 6:
        raise ValueError(f"{who.title()} number is not saved for verification.")
    if len(got) < 6:
        raise ValueError(f"Enter last 6 digits of the {who} number.")
    if _last_digits(got) != _last_digits(expected):
        raise PermissionError(f"Last 6 digits do not match the {who} number.")
    return expected


def _access_permissions(raw: Mapping[str, Any] | None = None) -> dict[str, bool]:
    src = raw if isinstance(raw, Mapping) else {}
    return {key: bool(src.get(key, DEFAULT_ACCESS_PERMISSIONS[key])) for key in ACCESS_PERMISSION_KEYS}


def _customer_scanner_approved(doc: Mapping[str, Any]) -> bool:
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES

    status = str(doc.get("status") or "").strip().lower()
    if status not in CONFIRMED_STATUSES:
        return False
    approval = doc.get("approval") if isinstance(doc.get("approval"), Mapping) else {}
    source = str(approval.get("source") or doc.get("approvalSource") or "").strip().lower()
    if source != "scanner":
        return False
    customer_mobile = _customer_phone_for_doc(doc)
    approved_mobile = approval.get("byMobile") or doc.get("approvedByMobile")
    return bool(customer_mobile and _last_digits(customer_mobile) == _last_digits(approved_mobile))


def apply_scanner_status(
    ref: str,
    status: str,
    *,
    confirm_reject: bool = False,
    name: Any = None,
    mobile: Any = None,
    verify_last6: Any = None,
    approval_otp: str | None = None,
    verified_customer: bool = False,
    note: Any = None,
    client: str = "",
) -> dict[str, Any]:
    """Approve/reject from the public QR page only — time-windowed."""
    doc = resolve_public_ref(ref)
    if not isinstance(doc, Mapping) or not doc.get("projectId"):
        raise FileNotFoundError("Quote not found")
    from WEOS.factory.order_account import _check_verification_rate

    _check_verification_rate(f"scanner:{doc['projectId']}", client)
    win = scanner_decision_windows(doc)
    want = str(status or "").strip().lower()
    pid = str(doc.get("projectId"))
    from WEOS.factory.project_store import set_project_status

    if want == "approved":
        if win.get("needsPricing"):
            raise PermissionError("This draft changed offline. The vendor must update its prices before approval.")
        if not win.get("canApprove"):
            raise PermissionError("Approve from this scan page is only available for 15 days from the generate date.")
        by_name = (str(doc.get("customer") or "").strip() or "Verified customer") if verified_customer else str(name or "").strip()
        if not by_name:
            raise ValueError("Enter your name to approve this quote.")
        expected_mobile = _customer_phone_for_doc(doc)
        by_mobile = expected_mobile if verified_customer else _verify_last6(expected_mobile, verify_last6 or mobile, who="customer mobile")
        from WEOS.factory.quote_approval_otp import consume_approval_code

        if not verified_customer:
            consume_approval_code(doc, by_mobile, approval_otp)
        return set_project_status(
            pid,
            "approved",
            source="scanner",
            expected_updated_at=str(doc.get("updatedAt") or ""),
            by_name=by_name,
            by_mobile=by_mobile,
            note=note,
        )
    if want in {"rejected", "reject"}:
        if not confirm_reject:
            raise ValueError("Confirm reject to un-approve this quote.")
        if not win.get("canReject"):
            raise PermissionError("Reject from this scan page is only available for 7 days from the generate date.")
        by_name = (str(doc.get("customer") or "").strip() or "Verified customer") if verified_customer else str(name or "").strip()
        if not by_name:
            raise ValueError("Enter your name to reject this quote.")
        expected_mobile = _customer_phone_for_doc(doc)
        by_mobile = expected_mobile if verified_customer else _verify_last6(expected_mobile, verify_last6 or mobile, who="customer mobile")
        return set_project_status(
            pid,
            "rejected",
            source="scanner",
            by_name=by_name,
            by_mobile=by_mobile,
            note=note,
        )
    raise ValueError("Choose approve or reject")


def _public_access_grants(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    grants = doc.get("publicAccessGrants") if isinstance(doc, Mapping) else []
    out: list[dict[str, Any]] = []
    for row in grants or []:
        if not isinstance(row, Mapping):
            continue
        if str(row.get("status") or "active").lower() not in {"active", "approved"}:
            continue
        out.append(
            {
                "role": str(row.get("role") or "").strip(),
                "name": str(row.get("name") or "").strip(),
                "phoneMasked": _mask_phone(row.get("mobile")),
                "createdAt": row.get("createdAt"),
                "grantedByName": row.get("grantedByName") or "",
                "permissions": _access_permissions(row.get("permissions") if isinstance(row.get("permissions"), Mapping) else None),
            }
        )
    return out[-30:]


def add_monitor_access(
    ref: str,
    *,
    role: Any,
    name: Any,
    mobile: Any,
    granted_by_name: Any = None,
    customer_last6: Any = None,
    permissions: Mapping[str, Any] | None = None,
    client: str = "",
) -> dict[str, Any]:
    """Customer-scanner grants a protected monitor link to another stakeholder."""
    doc = resolve_public_ref(ref)
    if not isinstance(doc, dict) or not doc.get("projectId"):
        raise FileNotFoundError("Quote not found")
    if not _customer_scanner_approved(doc):
        raise PermissionError("Monitor access can be given only after the customer approves this quote from the scanner.")
    expected_mobile = _customer_phone_for_doc(doc)
    from WEOS.factory.order_account import _check_verification_rate

    _check_verification_rate(f"scanner:{doc['projectId']}", client)
    _verify_last6(expected_mobile, customer_last6, who="customer mobile")
    role_s = str(role or "").strip()
    name_s = str(name or "").strip()
    mobile_s = _clean_phone(mobile)
    grantor = str(granted_by_name or doc.get("customer") or "").strip()
    if not role_s:
        raise ValueError("Enter role, e.g. Architect / Site incharge / Accounts.")
    if not name_s:
        raise ValueError("Enter access person's name.")
    if len(mobile_s) < 8:
        raise ValueError("Enter a valid mobile number for this access.")
    perms = _access_permissions(permissions)
    if not any(perms.values()):
        raise ValueError("Select at least one thing to show for this access.")
    token = secrets.token_urlsafe(12)
    grant = {
        "token": token,
        "role": role_s[:60],
        "name": name_s[:80],
        "mobile": mobile_s,
        "mobileMasked": _mask_phone(mobile_s),
        "status": "active",
        "permissions": perms,
        "createdAt": _now_iso(),
        "grantedByName": grantor[:80],
        "grantedByMobile": expected_mobile,
    }
    grants = [g for g in (doc.get("publicAccessGrants") or []) if isinstance(g, dict)]
    grants.append(grant)
    doc["publicAccessGrants"] = grants[-30:]
    try:
        from WEOS.factory.project_store import save_project

        save_project(doc, bump_version=False, action="public_access_grant")
    except Exception:
        _log.exception("public access grant save failed for %s", doc.get("projectId"))
        raise
    if not _bind_public_index(f"quote_monitor:{token}", "quote_monitor", {
        "token": token,
        "projectId": doc.get("projectId"),
        "companyGst": _norm_gst(doc.get("companyGst")),
    }):
        raise RuntimeError("Could not reserve monitor link")
    return {
        "ok": True,
        "role": grant["role"],
        "name": grant["name"],
        "phoneMasked": grant["mobileMasked"],
        "permissions": perms,
        "accessToken": token,
        "accessPath": f"/q/monitor/access/{token}",
        "createdAt": grant["createdAt"],
    }


def _monitor_project(ref: str, access_token: str) -> dict[str, Any] | None:
    if ref != "monitor":
        return resolve_public_ref(ref)
    if not re.fullmatch(r"[A-Za-z0-9_-]{16}", access_token):
        return None
    from WEOS.db.durable_store import get_json
    from WEOS.factory.project_store import read_project_for_public_share

    binding = get_json(f"quote_monitor:{access_token}")
    if not isinstance(binding, dict) or binding.get("token") != access_token:
        return None
    try:
        doc = read_project_for_public_share(str(binding.get("projectId") or ""))
    except FileNotFoundError:
        return None
    return doc if _norm_gst(doc.get("companyGst")) == _norm_gst(binding.get("companyGst")) else None


def verify_monitor_access(ref: str, access_token: str, *, last6: Any, client: str = "") -> dict[str, Any]:
    doc = _monitor_project(ref, access_token)
    if not isinstance(doc, Mapping):
        raise FileNotFoundError("Quote not found")
    tok = str(access_token or "").strip()
    for row in doc.get("publicAccessGrants") or []:
        if not isinstance(row, Mapping):
            continue
        if str(row.get("token") or "").strip() != tok:
            continue
        if str(row.get("status") or "active").lower() not in {"active", "approved"}:
            raise PermissionError("This access link is not active.")
        from WEOS.factory.order_account import _check_verification_rate

        _check_verification_rate(f"monitor:{doc.get('projectId')}", client)
        _verify_last6(row.get("mobile"), last6, who="access mobile")
        rec = build_public_quote_record(str(doc.get("shareToken") or doc.get("quoteShareToken") or ""))
        if not rec:
            raise FileNotFoundError("Quote not found")
        rec.update(pack={}, accessGrants=[], shareToken=None, scanPath=None,
                   scanAltPath=None, allPdfUrl=None, customerPdfUrl=None,
                   ledgerPdfUrl=None, ledgerHtmlUrl=None, accessVerified=True)
        rec["accessRole"] = row.get("role") or ""
        rec["accessName"] = row.get("name") or ""
        rec["accessPermissions"] = _access_permissions(
            row.get("permissions") if isinstance(row.get("permissions"), Mapping) else None
        )
        return rec
    raise FileNotFoundError("Access link not found")


def public_monitor_access_meta(ref: str, access_token: str) -> dict[str, Any] | None:
    doc = _monitor_project(ref, access_token)
    if not isinstance(doc, Mapping):
        return None
    tok = str(access_token or "").strip()
    for row in doc.get("publicAccessGrants") or []:
        if not isinstance(row, Mapping):
            continue
        if str(row.get("token") or "").strip() != tok:
            continue
        return {
            "role": row.get("role") or "",
            "name": row.get("name") or "",
            "phoneMasked": _mask_phone(row.get("mobile")),
            "createdAt": row.get("createdAt"),
            "status": row.get("status") or "active",
            "permissions": _access_permissions(row.get("permissions") if isinstance(row.get("permissions"), Mapping) else None),
        }
    return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_share_token() -> str:
    """URL-safe token; stable once stored on the quote/project."""
    return secrets.token_urlsafe(18)


def share_index_key(token: str) -> str:
    return f"{TOKEN_KEY_PREFIX}{(token or '').strip()}"


def _norm_gst(value: Any) -> str:
    try:
        from WEOS.factory.company_store import normalise_gstin

        return normalise_gstin(str(value or ""))
    except Exception:
        import re

        return re.sub(r"[^A-Za-z0-9]", "", str(value or "")).upper()


def ensure_project_share_token(doc: dict[str, Any], *, persist: bool = False) -> str:
    """Guarantee ``shareToken`` on a project dict. Optionally write-through."""
    if doc.get("offlineUnissued"):
        raise ValueError("This offline draft has not been issued.")
    token = str(doc.get("shareToken") or doc.get("quoteShareToken") or "").strip()
    if not is_opaque_share_token(token):
        token = new_share_token()
        doc["shareToken"] = token
        doc["quoteShareToken"] = token
        if persist and doc.get("projectId"):
            try:
                from WEOS.factory.project_store import save_project

                save_project(doc, bump_version=False, action="share_token")
            except Exception:
                _log.exception("persist share token failed for %s", doc.get("projectId"))
    else:
        doc["shareToken"] = token
        doc.setdefault("quoteShareToken", token)
    _index_share_token(token, doc)
    return token


def _index_share_token(token: str, doc: Mapping[str, Any]) -> None:
    """A share URL is permanently reserved for one project/workspace."""
    pid = str(doc.get("projectId") or "").strip()
    if not pid or not is_opaque_share_token(token):
        return
    payload = {
        "token": token, "projectId": pid, "companyGst": _norm_gst(doc.get("companyGst")),
        "updatedAt": _now_iso(),
    }
    try:
        _bind_public_index(share_index_key(token), "quote_share", payload)
    except Exception:
        _log.debug("share token index write skipped", exc_info=True)


def _bind_public_index(key: str, kind: str, payload: dict[str, Any]) -> bool:
    """Atomic insert only; never overwrite a previous public URL assignment."""
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    init_db()
    try:
        with session_scope() as session:
            existing = session.scalar(select(DurableRecord).where(DurableRecord.key == key))
            if existing is None:
                session.add(DurableRecord(key=key, kind=kind, payload=payload))
                return True
            return all(existing.payload.get(field) == payload[field]
                       for field in ("token", "projectId", "companyGst"))
    except IntegrityError:
        with session_scope() as session:
            existing = session.scalar(select(DurableRecord).where(DurableRecord.key == key))
            return bool(existing and all(existing.payload.get(field) == payload[field]
                        for field in ("token", "projectId", "companyGst")))


def lookup_share_index(token: str) -> dict[str, Any] | None:
    token = (token or "").strip()
    if not token:
        return None
    try:
        from WEOS.db.durable_store import get_json

        row = get_json(share_index_key(token))
        return row if isinstance(row, dict) else None
    except Exception:
        return None


def find_project_by_share_token(token: str) -> dict[str, Any] | None:
    """Resolve a live project document from a public share token."""
    token = (token or "").strip()
    if not token:
        return None
    idx = lookup_share_index(token)
    if not idx:
        # Legacy documents without an index must be reissued by the workspace.
        # Do not scan all projects, or resolve an invalid token to another quote.
        return None
    pid = str(idx.get("projectId") or "").strip()
    if not pid or not _norm_gst(idx.get("companyGst")) or str(idx.get("token") or "") != token:
        return None
    try:
        from WEOS.factory.project_store import read_project_for_public_share

        doc = read_project_for_public_share(pid)
        if doc.get("offlineUnissued"):
            return None
        if str(doc.get("shareToken") or doc.get("quoteShareToken") or "") != token:
            return None
        if _norm_gst(doc.get("companyGst")) != _norm_gst(idx.get("companyGst")):
            return None
        return doc
    except FileNotFoundError:
        return None


def clean_public_ref(ref: str) -> str:
    """Decode a public scan ref, including quote numbers that contain slashes.

    QR links quote ``AK-26/00026/A1`` as ``/q/AK-26%2F00026%2FA1``. Uvicorn
    ``unquote``s that into ``/q/AK-26/00026/A1`` before routing. Callers that
    still see a percent-encoded segment must decode here too, or the lookup
    searches for the literal ``%2F`` text and returns nothing.
    """
    from urllib.parse import unquote

    text = str(ref or "").strip()
    for _ in range(2):
        nxt = unquote(text).strip()
        if nxt == text:
            break
        text = nxt
    return text.strip().strip("/")


def is_opaque_share_token(value: Any) -> bool:
    """Recognise server-generated 144-bit tokens (and historical UUID tokens)."""
    import re

    return bool(re.fullmatch(r"(?:[A-Za-z0-9_-]{24}|[0-9a-f]{32})", str(value or "")))


def resolve_public_ref(ref: str) -> dict[str, Any] | None:
    """Resolve only a verified token-to-project binding, never a display identifier."""
    token = clean_public_ref(ref)
    return find_project_by_share_token(token) if is_opaque_share_token(token) else None


def _money(n: Any) -> float:
    try:
        if n is None or n == "":
            return 0.0
        return float(n)
    except (TypeError, ValueError):
        return 0.0


def _customer_safe_products(lines: list[Any] | None, *, doc: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Customer-facing line list — no factory BOM / purchase rates."""
    from WEOS.factory.customer_line_view import public_product_row, public_products_from_doc

    if isinstance(doc, Mapping):
        rows = public_products_from_doc(doc)
        if rows:
            return rows
    out: list[dict[str, Any]] = []
    for i, ln in enumerate(lines or []):
        if not isinstance(ln, dict):
            continue
        out.append(public_product_row(i, ln))
    return out


def _advances_for_project(customer: str, project_id: str | None, quote_id: str | None, *, company_gst: str | None = None, strict_quote: bool = False) -> list[dict[str, Any]]:
    pid = str(project_id or "").strip()
    qid = str(quote_id or "").strip().upper()
    gst = _norm_gst(company_gst)
    if not customer or not pid or not gst or (strict_quote and not qid):
        return []
    try:
        from WEOS.factory.ledger_store import list_advances_for_projects

        rows = list_advances_for_projects([pid])
    except Exception:
        if strict_quote:
            raise
        return []
    matched: list[dict[str, Any]] = []
    for advance in rows:
        if _norm_gst(advance.get("companyGst")) != gst:
            continue
        aq = str(advance.get("quoteId") or "").strip().upper()
        if (aq == qid if strict_quote else not qid or not aq or aq in {qid, pid.upper()}):
            matched.append(advance)
    # Chronological for running total
    matched.sort(key=lambda r: str(r.get("paidAt") or r.get("createdAt") or ""))
    running = 0.0
    out = []
    for i, a in enumerate(matched, 1):
        amt = round(_money(a.get("amount")), 2)
        running = round(running + amt, 2)
        out.append(
            {
                "n": i,
                "id": a.get("id"),
                "amount": amt,
                "paymentMode": a.get("paymentMode") or a.get("mode") or "—",
                "date": a.get("paidAt") or a.get("createdAt"),
                "reference": a.get("reference") or "",
                "quoteVersion": a.get("quoteVersion"),
                "runningTotal": running,
            }
        )
    return out


def build_public_quote_record(ref: str) -> dict[str, Any] | None:
    """Live customer/project record for the public scan page."""
    doc = resolve_public_ref(ref)
    quote_row = None
    if isinstance(doc, dict) and doc.get("_quoteRow"):
        quote_row = doc.get("_quoteRow")
        doc = {k: v for k, v in doc.items() if k != "_quoteRow"}
        if not doc.get("lines") and isinstance(quote_row, dict):
            doc["lines"] = quote_row.get("lines") or []
            doc["quotationId"] = doc.get("quotationId") or quote_row.get("quoteNumber")
            doc["status"] = doc.get("status") or quote_row.get("status")
            doc["version"] = doc.get("version") or quote_row.get("version")
            doc["grandTotal"] = doc.get("grandTotal") or quote_row.get("grandTotal")
            doc["customer"] = doc.get("customer") or (
                (quote_row.get("customer") or {}).get("name")
                if isinstance(quote_row.get("customer"), dict)
                else quote_row.get("customer")
            )
            doc["updatedAt"] = doc.get("updatedAt") or quote_row.get("updatedAt")
    if not doc:
        return None
    try:
        from WEOS.factory.quote_line_versions import presentation_doc

        doc = presentation_doc(doc)
    except Exception:
        _log.exception("public quote version view skipped")

    token = str(doc.get("shareToken") or doc.get("quoteShareToken") or "")
    gst = _norm_gst(doc.get("companyGst"))
    company: dict[str, Any] = {}
    try:
        from WEOS.factory.company_store import load_company, load_company_by_gst

        if gst:
            company = dict(load_company_by_gst(gst) or {})
        if not gst and not company:
            company = dict(load_company() or {})
    except Exception:
        company = {}

    customer_name = str(doc.get("customer") or "").strip()
    customer_profile: dict[str, Any] = {}
    try:
        if customer_name:
            from WEOS.factory.customer_store import load_customer_profile

            customer_profile = dict(load_customer_profile(customer_name, company_gst=_norm_gst(doc.get("companyGst"))) or {})
    except Exception:
        customer_profile = {}

    calc = doc.get("lastCalculation") if isinstance(doc.get("lastCalculation"), dict) else {}
    price = (calc.get("price") or {}) if isinstance(calc, dict) else {}
    commercial = _money(price.get("total") if price.get("total") is not None else doc.get("grandTotal"))
    from WEOS.factory.ledger_store import quote_money_parts

    from WEOS.factory.company_store import displayed_gst, workspace_gst_percent
    money = quote_money_parts(commercial, gst_percent=workspace_gst_percent(gst))
    qid = str(doc.get("quotationId") or doc.get("quoteNumber") or doc.get("quoteId") or "").strip()
    pid = str(doc.get("projectId") or "").strip()
    advances = _advances_for_project(customer_name, pid or None, qid or None, company_gst=gst)
    total_adv = round(sum(_money(a.get("amount")) for a in advances), 2)
    taxable = money["totalTaxable"]
    grand = money["totalGrand"]
    balance = round(taxable - total_adv, 2)
    balance_gst = round(grand - total_adv, 2)

    # Single V1 — do not advertise saved-vN history on the public scan page.
    versions: list[dict[str, Any]] = [{"version": 1, "updatedAt": doc.get("updatedAt"), "grandTotal": commercial}]
    version_count = 1
    edit_dates: dict[str, Any] = {}
    try:
        from WEOS.factory.quote_line_versions import quote_edit_dates

        edit_dates = quote_edit_dates(doc, hours=48)
    except Exception:
        edit_dates = {}

    status = str(doc.get("status") or "draft").strip().lower() or "draft"
    approval = doc.get("approval") if isinstance(doc.get("approval"), Mapping) else {}
    rejection = doc.get("rejection") if isinstance(doc.get("rejection"), Mapping) else {}
    customer_phone_raw = doc.get("customerMobile") or customer_profile.get("phone") or ""
    products = _customer_safe_products(list(doc.get("lines") or []), doc=doc)
    # Never expose revisionLog / importMeta / undo stacks on the public scan page.
    from WEOS.factory.customer_line_view import totals_by_type
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    from WEOS.factory.project_pack import public_pack_payload

    approved = status in CONFIRMED_STATUSES or bool(advances)
    type_totals = totals_by_type(list(doc.get("lines") or []))
    pack = public_pack_payload(doc, share_token=token, approved=approved)
    from WEOS.factory.order_account import offered_terms_text, payment_terms_text
    proposed_offer = offered_terms_text(doc)
    saved_schedule = payment_terms_text(doc.get("orderTerms") or {})
    scan_win = scanner_decision_windows(doc)
    ledger_html = f"/q/{token}/ledger" if token else None
    all_pdf = f"/api/public/quote/{token}/all.pdf" if token else None

    return {
        "ok": True,
        "live": True,
        "shareToken": token,
        "scanPath": f"/q/{token}",
        "scanAltPath": f"/scan/{token}",
        "projectId": pid or None,
        "quoteNumber": qid or pid or token,
        "version": 1,
        "versionCount": version_count,
        "versions": versions,
        "editedAfter48h": bool(edit_dates.get("editedAfter48h")),
        "dateLine": edit_dates.get("dateLine"),
        "status": status,
        "approvalStatus": status,
        "approved": approved,
        "approval": {
            "status": approval.get("status") or status,
            "source": approval.get("source") or doc.get("approvalSource") or "",
            "at": approval.get("at") or doc.get("approvedAt"),
            "byName": approval.get("byName") or doc.get("approvedBy") or "",
            "byMobile": _mask_phone(approval.get("byMobile") or doc.get("approvedByMobile") or ""),
            "note": approval.get("note") or "",
        },
        "rejection": {
            "status": rejection.get("status") or ("rejected" if status in {"rejected", "cancelled", "canceled"} else ""),
            "source": rejection.get("source") or doc.get("rejectionSource") or "",
            "at": rejection.get("at") or doc.get("rejectedAt"),
            "byName": rejection.get("byName") or doc.get("rejectedBy") or "",
            "byMobile": _mask_phone(rejection.get("byMobile") or doc.get("rejectedByMobile") or ""),
            "note": rejection.get("note") or doc.get("rejectNote") or "",
        },
        "approvalHistory": [
            {
                "status": h.get("status"),
                "source": h.get("source"),
                "at": h.get("at"),
                "byName": h.get("byName"),
                "byMobile": _mask_phone(h.get("byMobile")),
                "note": h.get("note"),
            }
            for h in (doc.get("approvalHistory") or [])[-8:]
            if isinstance(h, Mapping)
        ],
        "scanner": scan_win,
        "generatedAt": scan_win.get("generatedAt") or doc.get("createdAt"),
        "customer": {
            "name": customer_name or customer_profile.get("name") or "—",
            "phone": _mask_phone(customer_phone_raw),
            "phoneMasked": _mask_phone(customer_phone_raw),
            "verifyDigits": 6 if len(_clean_phone(customer_phone_raw)) >= 6 else 0,
            "gstNo": doc.get("customerGst") or customer_profile.get("gstNo") or "",
            "address": doc.get("customerAddress") or customer_profile.get("address") or "",
        },
        "company": {
            "name": company.get("companyName") or company.get("name") or "",
            "gstNo": displayed_gst(company.get("gstNo") or gst),
            "taxId": company.get("taxId") or "",
            "phone": company.get("phone") or "",
            "email": company.get("email") or "",
            "address": company.get("address") or "",
            "website": company.get("website") or "",
        },
        "value": {
            "totalTaxable": taxable,
            "totalGst": money["totalGst"],
            "gstPercent": money["gstPercent"],
            "totalGrand": grand,
        },
        "advances": advances,
        "advanceCount": len(advances),
        "totalAdvance": total_adv,
        "balance": balance,
        "balanceWithGst": balance_gst,
        "products": products,
        "productCount": len(products),
        "typeTotals": type_totals,
        "pack": pack,
        "accessGrants": _public_access_grants(doc),
        "canGrantAccess": _customer_scanner_approved(doc),
        "description": doc.get("description") or "",
        "terms": "\n\n".join(filter(None, [str(doc.get("terms") or ""), proposed_offer, saved_schedule])),
        "proposedOrderOffer": proposed_offer,
        "createdAt": doc.get("createdAt"),
        "updatedAt": doc.get("updatedAt") or _now_iso(),
        "customerPdfUrl": f"/api/projects/{pid}/customer-pdf" if pid else None,
        "ledgerPdfUrl": f"/api/customers/{customer_name}/ledger.pdf" if customer_name else None,
        "ledgerHtmlUrl": ledger_html,
        "allPdfUrl": all_pdf,
    }


def public_quote_url(payload: Mapping[str, Any], *, base: str = "") -> str:
    from WEOS.factory.pdf_qr import quote_ref
    from urllib.parse import quote as _urlquote

    token = quote_ref(payload)
    b = (base or "").rstrip("/")
    return f"{b}/q/{_urlquote(token, safe='')}" if token else ""


def render_access_verify_html(
    record: Mapping[str, Any] | None,
    *,
    ref: str,
    access_token: str,
    grant: Mapping[str, Any] | None = None,
    message: str = "",
) -> str:
    co = (record or {}).get("company") if isinstance(record, Mapping) else {}
    cust = (record or {}).get("customer") if isinstance(record, Mapping) else {}
    quote_no = (record or {}).get("quoteNumber") if isinstance(record, Mapping) else ref

    def esc(x: Any) -> str:
        return html.escape("" if x is None else str(x))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<link rel="icon" href="/static/cutlist-icon-32.png"/>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<meta name="robots" content="noindex"/>
<title>Verify access · {esc(quote_no)}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:#e8e3d8;color:#141410}}
.wrap{{max-width:560px;margin:0 auto;padding:1.25rem 1rem 2.5rem}}
.card{{background:#fffdf9;border:1px solid rgba(20,20,16,.12);border-radius:14px;padding:1rem 1.1rem;box-shadow:0 10px 40px rgba(20,20,16,.06)}}
.muted{{color:#5c584f;font-size:.86rem}}h1{{font-size:1.25rem;margin:.15rem 0 .45rem}}
input{{font:inherit;width:100%;padding:.7rem;border:1px solid rgba(20,20,16,.16);border-radius:10px;background:#fffdf9;margin-top:.25rem}}
.btn{{display:inline-block;background:#0a5a48;color:#f4faf7;border:0;border-radius:10px;padding:.58rem .85rem;font-weight:700;font-size:.92rem;margin-top:.75rem;cursor:pointer}}
.err{{color:#9f1239;margin-top:.65rem;font-size:.86rem}}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <div class="muted">Protected monitor link</div>
    <h1>{esc(co.get('name') if isinstance(co, Mapping) else '') or 'CutList'} · Quote {esc(quote_no)}</h1>
    <p class="muted">Customer: {esc(cust.get('name') if isinstance(cust, Mapping) else '')} {(' · ' + esc(cust.get('phoneMasked') or cust.get('phone'))) if isinstance(cust, Mapping) and (cust.get('phoneMasked') or cust.get('phone')) else ''}</p>
    {f"<p class='muted'>Access for: <strong>{esc(grant.get('name'))}</strong> · {esc(grant.get('role'))} · {esc(grant.get('phoneMasked'))}</p>" if isinstance(grant, Mapping) else ""}
    <form method="post" action="/q/{esc(ref)}/access/{esc(access_token)}">
      <label><span class="muted">Assigned mobile ke last 6 digits</span><input name="last6" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="Last 6 digits" autofocus/></label>
      <button class="btn" type="submit">Open monitor page</button>
    </form>
    {f'<div class="err">{esc(message)}</div>' if message else ''}
    <p class="muted" style="margin:.8rem 0 0">Number match hone par hi quote, project, advance aur balance view open hoga.</p>
  </div>
</div>
</body>
</html>"""


def render_scan_html(record: Mapping[str, Any], *, base_url: str = "") -> str:
    """Self-contained public HTML — no login. Always reflects ``record`` (live DB)."""
    co = record.get("company") or {}
    cust = record.get("customer") or {}
    val = record.get("value") or {}
    status = str(record.get("status") or "draft")
    approved = bool(record.get("approved"))
    badge = "Approved" if approved else status.replace("_", " ").title()
    badge_bg = "#0a5a48" if approved else ("#b45324" if status in ("draft", "unused") else "#334155")
    access_restricted = bool(record.get("accessVerified"))
    perms = _access_permissions(record.get("accessPermissions") if access_restricted else {k: True for k in ACCESS_PERMISSION_KEYS})
    show_design = (not access_restricted) or perms.get("design")
    show_rate = (not access_restricted) or perms.get("rate")
    show_amount = (not access_restricted) or perms.get("amount")
    show_advances = not record.get("customerAccountLocked") and ((not access_restricted) or perms.get("advances"))
    show_pdf_links = (not access_restricted) or perms.get("pdf")

    def inr(n: Any) -> str:
        try:
            from WEOS.factory.pdf_fonts import money_text

            return money_text(n)
        except Exception:
            try:
                return f"INR {float(n or 0):,.2f}"
            except (TypeError, ValueError):
                return "INR —"

    def esc(x: Any) -> str:
        return html.escape("" if x is None else str(x))

    def fmt_dt(iso: Any) -> str:
        if not iso:
            return "—"
        text = str(iso)
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.strftime("%d %b %Y, %I:%M %p")
        except Exception:
            return esc(text[:19].replace("T", " "))

    adv_rows = ""
    if show_advances:
        for a in record.get("advances") or []:
            adv_rows += (
                f"<tr><td>{esc(a.get('n'))}</td><td>{inr(a.get('amount'))}</td>"
                f"<td>{esc(a.get('paymentMode'))}</td><td>{fmt_dt(a.get('date'))}</td>"
                f"<td>{inr(a.get('runningTotal'))}</td></tr>"
            )
        if not adv_rows:
            adv_rows = '<tr><td colspan="5" class="muted">No advances recorded yet</td></tr>'

    product_header = "<th>Serial</th><th>Location</th><th>Type</th><th>Size</th><th>Qty</th>"
    if show_rate:
        product_header += "<th>Rate</th>"
    if show_amount:
        product_header += "<th>Amount</th>"
    prod_rows = ""
    if show_design:
        col_count = 5 + (1 if show_rate else 0) + (1 if show_amount else 0)
        for p in record.get("products") or []:
            cancelled = bool(p.get("cancelled") or p.get("canceled"))
            amt = inr(p.get("amount")) if p.get("amount") is not None else "—"
            rate = esc(p.get("rate") or "—")
            loc = p.get("location") or p.get("locationName") or p.get("positionName") or "—"
            extra = " · ".join(
                x
                for x in (
                    "" if not p.get("glass") or str(p.get("glass")) == "—" else str(p.get("glass")),
                    "" if not p.get("colour") or str(p.get("colour")) == "—" else str(p.get("colour")),
                )
                if x
            )
            type_cell = esc(p.get("type"))
            if cancelled:
                type_cell = (
                    '<span class="cancelled-mark">CANCELLED</span> '
                    f'<span class="cancelled-text">{type_cell}</span>'
                )
            if extra:
                type_cell += f'<div class="muted" style="font-size:.72rem">{esc(extra)}</div>'
            addon_labels = [str(x) for x in (p.get("addonLabels") or []) if x]
            if not addon_labels and isinstance(p.get("addons"), list):
                for ad in p.get("addons") or []:
                    if isinstance(ad, Mapping):
                        try:
                            from WEOS.factory.line_addons import addon_label

                            addon_labels.append(addon_label(ad))
                        except Exception:
                            addon_labels.append(str(ad.get("name") or "Add-on"))
                    elif ad:
                        addon_labels.append(str(ad))
            for lab in addon_labels:
                type_cell += f'<div class="addon-under">+ {esc(lab)}</div>'
            tr_cls = ' class="cancelled-row"' if cancelled else ""
            row = (
                f"<tr{tr_cls}><td>{esc(p.get('serial'))}</td><td>{esc(loc)}</td>"
                f"<td>{type_cell}</td><td>{esc(p.get('size'))}</td>"
                f"<td>{esc(p.get('qty'))}</td>"
            )
            if show_rate:
                row += f"<td>{rate}</td>"
            if show_amount:
                amt_html = f'<span class="cancelled-text">{amt}</span>' if cancelled else amt
                row += f"<td>{amt_html}</td>"
            prod_rows += row + "</tr>"
        if not prod_rows:
            prod_rows = f'<tr><td colspan="{col_count}" class="muted">No products on this quote</td></tr>'

    type_tot_html = ""
    if show_amount:
        for trow in record.get("typeTotals") or []:
            type_tot_html += (
                f"<div class='muted' style='margin:.15rem 0'>{esc(trow.get('type'))} × {esc(trow.get('qty'))}"
                f" · {inr(trow.get('amount'))}</div>"
            )

    pack = record.get("pack") or {}
    pack_html = ""
    upd_html = ""
    for u in pack.get("updates") or []:
        upd_html += (
            f"<div class='item'><div class='muted'>{fmt_dt(u.get('date') or u.get('createdAt'))}</div>"
            f"<div>{esc(u.get('text') or u.get('note') or '')}</div></div>"
        )
    if not upd_html:
        upd_html = '<p class="muted">No process updates yet</p>'
    doc_html = ""
    labels = {"bill": "Bill", "warranty": "Warranty card", "challan": "Delivery challan"}
    for d in pack.get("documents") or []:
        href = esc(d.get("url") or "#")
        if base_url and href.startswith("/"):
            href = base_url.rstrip("/") + href
        kind = labels.get(str(d.get("kind") or ""), str(d.get("kind") or "File").title())
        note = esc(d.get("note") or d.get("filename") or kind)
        ct = str(d.get("contentType") or "")
        thumb = ""
        if ct.startswith("image/"):
            thumb = f'<a href="{href}" target="_blank" rel="noopener"><img src="{href}" alt="" style="max-height:72px;max-width:110px;border-radius:8px;border:1px solid var(--line);object-fit:cover"/></a>'
        open_link = f'<a class="btn ghost" href="{href}" target="_blank" rel="noopener">Open / download</a>' if show_pdf_links else ""
        doc_html += (
            f'<div class="item" style="display:flex;gap:.6rem;align-items:center;flex-wrap:wrap">'
            f"{thumb}<div><strong>{esc(kind)}</strong>"
            f'<div class="muted">{fmt_dt(d.get("date") or d.get("createdAt"))} · {note}</div>'
            f"{open_link}</div></div>"
        )
    if not doc_html:
        doc_html = '<p class="muted">No bills, warranty cards, or delivery challans yet</p>'
    photo_html = ""
    for ph in pack.get("photos") or []:
        href = esc(ph.get("url") or "#")
        if base_url and href.startswith("/"):
            href = base_url.rstrip("/") + href
        cap = esc(ph.get("note") or ph.get("filename") or "Photo")
        photo_html += (
            f'<a href="{href}" target="_blank" rel="noopener" style="display:inline-block;margin:.2rem">'
            f'<img src="{href}" alt="{cap}" style="max-height:140px;max-width:180px;border-radius:10px;border:1px solid var(--line);object-fit:cover"/>'
            f'<div class="muted" style="font-size:.72rem">{fmt_dt(ph.get("date") or ph.get("createdAt"))} · {cap}</div></a>'
        )
    for video in pack.get("videos") or []:
        href = esc(video.get("url") or "#")
        cap = esc(video.get("note") or video.get("filename") or "Process video")
        photo_html += (f'<div class="item"><video controls playsinline preload="none" src="{href}" '
                       f'style="max-width:100%;max-height:280px"></video><p>{cap} · '
                       f'<a href="{href}" download>Download video</a></p></div>')
    if not photo_html:
        photo_html = '<p class="muted">No process photos or videos yet</p>'
    pack_html = f"""
  <div class="card">
    <h2>Process updates</h2>
    {upd_html}
  </div>
  <div class="card">
    <h2>Bills / warranty / delivery challan</h2>
    {doc_html}
  </div>
  <div class="card">
    <h2>Process photos and videos</h2>
    {photo_html}
  </div>"""
    if not pack.get("available") or access_restricted:
        pack_html = ""

    date_line = record.get("dateLine") or ""
    if not date_line:
        gen = fmt_dt(record.get("generatedAt") or record.get("createdAt"))
        date_line = f"Generated: {gen}"
        if record.get("editedAfter48h") and record.get("updatedAt"):
            date_line += f" · Updated: {fmt_dt(record.get('updatedAt'))}"
    late_badge = (
        '<span class="badge late">Updated · edited after 48h</span>'
        if record.get("editedAfter48h")
        else ""
    )

    pdf_url = record.get("customerPdfUrl") or ""
    led_url = record.get("ledgerPdfUrl") or ""
    all_url = record.get("allPdfUrl") or ""
    led_html = record.get("ledgerHtmlUrl") or ""
    if base_url:
        b = base_url.rstrip("/")
        if pdf_url and pdf_url.startswith("/"):
            pdf_url = b + pdf_url
        if led_url and led_url.startswith("/"):
            led_url = b + led_url
        if all_url and all_url.startswith("/"):
            all_url = b + all_url
        if led_html and led_html.startswith("/"):
            led_html = b + led_html

    links = []
    if access_restricted and show_pdf_links:
        links.append('<button class="btn ghost" type="button" onclick="window.print()">Print this view</button>')
    if show_pdf_links and all_url:
        links.append(f'<a class="btn" href="{esc(all_url)}" target="_blank" rel="noopener">Download quote PDF</a>')
        links.append(f'<a class="btn ghost" href="{esc(all_url)}" target="_blank" rel="noopener">🖨 Print quote</a>')
    if show_pdf_links and pdf_url and not (record.get("customerAccountLocked") and all_url):
        links.append(f'<a class="btn ghost" href="{esc(pdf_url)}" target="_blank" rel="noopener">Customer PDF</a>')
        links.append(f'<a class="btn ghost" href="{esc(pdf_url)}" target="_blank" rel="noopener">🖨 Print quote</a>')
    if show_pdf_links and show_advances and led_url:
        links.append(f'<a class="btn ghost" href="{esc(led_url)}" target="_blank" rel="noopener">Ledger PDF</a>')
        links.append(f'<a class="btn ghost" href="{esc(led_url)}" target="_blank" rel="noopener">🖨 Print ledger</a>')
    if show_pdf_links and show_advances and led_html:
        links.append(f'<a class="btn ghost" href="{esc(led_html)}" target="_blank" rel="noopener">Ledger</a>')
    links_html = " ".join(links) if links else ""

    scan = record.get("scanner") or {}
    approval_info = record.get("approval") or {}
    rejection_info = record.get("rejection") or {}
    active_decision = approval_info if approved else (rejection_info if status in ("rejected", "cancelled", "canceled") else {})
    source_label = str(active_decision.get("source") or "").replace("_", " ").title() or "Pending"
    by_bits = [x for x in (active_decision.get("byName"), active_decision.get("byMobile")) if x]
    decision_by = " · ".join(esc(x) for x in by_bits) or "—"
    decision_at = fmt_dt(active_decision.get("at")) if active_decision else "—"
    decision_note = active_decision.get("note")
    approval_card = f"""
  <div class="card">
    <h2>Approval status</h2>
    <div class="kpis">
      <div class="kpi"><div class="l">Status</div><div class="v">{esc(badge)}</div></div>
      <div class="kpi"><div class="l">Source</div><div class="v">{esc(source_label)}</div></div>
      <div class="kpi"><div class="l">Approved / decided by</div><div class="v">{decision_by}</div></div>
      <div class="kpi"><div class="l">Date & time</div><div class="v">{esc(decision_at)}</div></div>
    </div>
    {f'<p class="muted" style="margin:.55rem 0 0">Note: {esc(decision_note)}</p>' if decision_note else ''}
  </div>"""
    grants_rows = ""
    for g in record.get("accessGrants") or []:
        grants_rows += (
            f"<tr><td>{esc(g.get('role'))}</td><td>{esc(g.get('name'))}</td>"
            f"<td>{esc(g.get('phoneMasked'))}</td><td>{fmt_dt(g.get('createdAt'))}</td></tr>"
        )
    if not grants_rows:
        grants_rows = '<tr><td colspan="4" class="muted">No monitor access links issued yet</td></tr>'
    access_notice = ""
    if record.get("accessVerified"):
        access_notice = (
            f'<div class="card"><h2>Access verified</h2><p class="muted" style="margin:0">'
            f'Role: {esc(record.get("accessRole"))} · Name: {esc(record.get("accessName"))}. '
            f'This protected link is read-only for quote, project, advance and balance monitoring.</p></div>'
        )
    token = esc(record.get("shareToken") or "")
    customer_verified = record.get("customerSessionVerified") is True and not access_restricted
    delegate_view = bool(record.get("delegateView"))
    customer_confirmation = (
        '<div class="card" role="status" style="border-color:#81baa6"><h2>Quote approved</h2>'
        '<p>Congratulations! Your quote has been approved. You can now view your order and payment details below.</p></div>'
        if customer_verified and record.get("verifiedOrderStatus") == "Approved" else ""
    )
    decide_bits = []
    if not access_restricted and not delegate_view and scan.get("canApprove"):
        decide_bits.append('<button class="btn" type="button" id="scanApprove">Approve quote</button>')
    if not access_restricted and not delegate_view and scan.get("canReject"):
        decide_bits.append('<button class="btn ghost" type="button" id="scanReject">Reject quote</button>')
    if decide_bits:
        decide_html = f"""
  <div class="card" id="scanDecide">
    <h2>Approve / Reject</h2>
    {f'<p><strong>{esc(record["proposedOrderOffer"])}</strong></p>' if record.get("proposedOrderOffer") else ""}
    <p class="muted">From generate date {esc(fmt_dt(scan.get('generatedAt')))}: reject up to {esc(scan.get('rejectDays') or 7)} days, approve up to {esc(scan.get('approveDays') or 15)} days. After that these buttons disappear here — the company panel can still decide any time.</p>
    <div id="scanIdentity" {'hidden' if customer_verified else ''} style="display:{'none' if customer_verified else 'grid'};grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:.5rem;margin:.65rem 0 .35rem">
      <label><span class="muted">Your name</span><input id="scanName" autocomplete="name" value="{esc(cust.get('name') if cust.get('name') != '—' else '')}" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
      <label><span class="muted">Customer mobile last 6 digits</span><input id="scanLast6" autocomplete="off" inputmode="numeric" maxlength="6" placeholder="Last 6 digits" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
    </div>
    {'<div id="scanEmailConfirm" style="display:flex;flex-wrap:wrap;align-items:end;gap:.5rem;margin:.65rem 0"><button class="btn ghost" type="button" id="scanSendCode">Send email code</button><label><span class="muted">Approval code from email</span><input id="scanApprovalCode" autocomplete="one-time-code" inputmode="numeric" maxlength="6" style="display:block;padding:.55rem;border:1px solid var(--line);border-radius:10px" /></label></div>' if scan.get("canApprove") and not customer_verified else ""}
    <div style="margin-top:.45rem">{''.join(decide_bits)}</div>
    <p class="muted" role="status" aria-live="polite" id="scanDecideMsg" style="margin:.45rem 0 0"></p>
  </div>
<script>
(function(){{
    var token = {json.dumps(record.get("shareToken") or "")};
  function go(path, extra){{
    var msg = document.getElementById('scanDecideMsg');
    extra = extra || {{}};
    if (!{json.dumps(customer_verified)}) {{
    extra.name = (document.getElementById('scanName') || {{value:''}}).value.trim();
    extra.verifyLast6 = (document.getElementById('scanLast6') || {{value:''}}).value.trim();
    if (!extra.name || !extra.verifyLast6) {{
      if (msg) msg.textContent = 'Naam aur saved customer mobile ke last 6 digits zaroori hain.';
      return;
    }}
    if (path === 'approve') {{
      extra.approvalOtp = (document.getElementById('scanApprovalCode') || {{value:''}}).value.trim();
      if (!/^[0-9]{{6}}$/.test(extra.approvalOtp)) {{
        if (msg) msg.textContent = 'Request an email code and enter all 6 digits before approving.';
        return;
      }}
    }}
    }}
    fetch('/api/public/quote/' + encodeURIComponent(token) + '/' + path, {{
      method: 'POST',
      headers: {{'Content-Type':'application/json'}},
      body: JSON.stringify(extra)
    }}).then(function(r){{ return r.json().then(function(j){{ return {{ok:r.ok, j:j}}; }}); }})
      .then(function(res){{
        if (!res.ok) {{ if (msg) msg.textContent = (res.j && (res.j.detail||res.j.message)) || 'Could not save'; return; }}
        if (msg && res.j && res.j.decisionMessage) msg.textContent = res.j.decisionMessage;
        location.reload();
      }}).catch(function(e){{ if (msg) msg.textContent = e.message || 'Network error'; }});
  }}
  var send = document.getElementById('scanSendCode');
  if (send) send.onclick = function() {{
    var msg = document.getElementById('scanDecideMsg');
    var last = document.getElementById('scanLast6').value.trim();
    if (!/^[0-9]{{6}}$/.test(last)) {{ msg.textContent = 'Enter the last 6 digits of the saved mobile.'; return; }}
    send.disabled = true;
    msg.textContent = 'Sending the code…';
    fetch('/api/public/quote/' + encodeURIComponent(token) + '/approval-code', {{
      method:'POST', headers:{{'Content-Type':'application/json'}}, body:JSON.stringify({{verifyLast6:last}})
    }}).then(function(r){{ return r.json().then(function(j){{ return {{ok:r.ok,j:j}}; }}); }})
      .then(function(res){{
        msg.textContent = (res.ok ? res.j.message : res.j.detail) || 'Could not request a code.';
        if (res.ok) document.getElementById('scanApprovalCode').focus();
      }}).catch(function(){{ msg.textContent = 'Could not request a code. Check your internet and try again.'; }})
      .finally(function(){{ send.disabled = false; }});
  }};
  var a = document.getElementById('scanApprove');
  if (a) a.onclick = function(){{ if (confirm('Approve this quote?')) go('approve'); }};
  var r = document.getElementById('scanReject');
  if (r) r.onclick = function(){{ if (confirm('Reject this quote? It drops out of turnover.')) go('reject', {{confirm:true}}); }};
}})();
</script>"""
    elif (not access_restricted) and not approved and not scan.get("alreadyRejected"):
        decide_html = """
  <div class="card">
    <h2>Approve / Reject</h2>
    <p class="muted">Scanner window has ended (reject 7 days / approve 15 days from generate date). The company can still approve or reject from WEOS.</p>
  </div>"""
    else:
        decide_html = ""

    monitor_html = ""
    if (not access_restricted) and not delegate_view and bool(record.get("canGrantAccess")):
        monitor_html = f"""
  <div class="card" id="monitorAccess">
    <h2>Monitor access</h2>
    <p class="muted">Customer apna saved mobile last-6 verify karke architect, site incharge, accounts ya kisi trusted person ko read-only project/quote/advance/balance link de sakta hai.</p>
    <div style="overflow:auto;margin:.55rem 0">
      <table><thead><tr><th>Role</th><th>Name</th><th>Mobile</th><th>Issued</th></tr></thead><tbody>{grants_rows}</tbody></table>
    </div>
    <div id="monitorForm" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:.5rem;margin-top:.65rem">
      <label><span class="muted">Your name</span><input id="grantBy" autocomplete="name" value="{esc(cust.get('name') if cust.get('name') != '—' else '')}" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
      <label><span class="muted">Customer mobile last 6</span><input id="grantLast6" inputmode="numeric" maxlength="6" placeholder="Last 6 digits" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
      <label><span class="muted">Role</span><input id="grantRole" placeholder="Architect / Accounts" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
      <label><span class="muted">Person name</span><input id="grantName" autocomplete="name" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
      <label><span class="muted">Person mobile</span><input id="grantMobile" autocomplete="tel" inputmode="tel" style="width:100%;padding:.55rem;border:1px solid var(--line);border-radius:10px;margin-top:.18rem"/></label>
    </div>
    <div style="display:flex;flex-wrap:wrap;gap:.45rem .8rem;margin-top:.7rem">
      <label class="muted"><input id="permDesign" type="checkbox" checked style="width:auto;margin-right:.25rem"/>Design/details</label>
      <label class="muted"><input id="permRate" type="checkbox" style="width:auto;margin-right:.25rem"/>Rate</label>
      <label class="muted"><input id="permAmount" type="checkbox" style="width:auto;margin-right:.25rem"/>Amount/totals</label>
      <label class="muted"><input id="permAdvances" type="checkbox" checked style="width:auto;margin-right:.25rem"/>Advance/balance</label>
      <label class="muted"><input id="permPdf" type="checkbox" style="width:auto;margin-right:.25rem"/>PDF/print/import links</label>
    </div>
    <button class="btn" type="button" id="grantAccessBtn" style="margin-top:.55rem">Generate monitor link</button>
    <p class="muted" id="grantAccessMsg" style="margin:.55rem 0 0"></p>
  </div>
<script>
(function(){{
  var token = {json.dumps(record.get("shareToken") or "")};
  var btn = document.getElementById('grantAccessBtn');
  var msg = document.getElementById('grantAccessMsg');
  if (!btn) return;
  btn.onclick = function(){{
    var payload = {{
      grantedByName: (document.getElementById('grantBy') || {{value:''}}).value.trim(),
      customerLast6: (document.getElementById('grantLast6') || {{value:''}}).value.trim(),
      role: (document.getElementById('grantRole') || {{value:''}}).value.trim(),
      name: (document.getElementById('grantName') || {{value:''}}).value.trim(),
      mobile: (document.getElementById('grantMobile') || {{value:''}}).value.trim(),
      showDesign: !!(document.getElementById('permDesign') || {{checked:false}}).checked,
      showRate: !!(document.getElementById('permRate') || {{checked:false}}).checked,
      showAmount: !!(document.getElementById('permAmount') || {{checked:false}}).checked,
      showAdvances: !!(document.getElementById('permAdvances') || {{checked:false}}).checked,
      allowPdf: !!(document.getElementById('permPdf') || {{checked:false}}).checked
    }};
    if (!payload.customerLast6 || !payload.role || !payload.name || !payload.mobile) {{
      if (msg) msg.textContent = 'Last-6, role, name aur mobile sab required hain.';
      return;
    }}
    if (!payload.showDesign && !payload.showRate && !payload.showAmount && !payload.showAdvances && !payload.allowPdf) {{
      if (msg) msg.textContent = 'Kam se kam ek visibility option select karo.';
      return;
    }}
    btn.disabled = true;
    if (msg) msg.textContent = 'Generating protected link...';
    fetch('/api/public/quote/' + encodeURIComponent(token) + '/access', {{
      method:'POST',
      headers:{{'Content-Type':'application/json'}},
      body:JSON.stringify(payload)
    }}).then(function(r){{ return r.json().then(function(j){{ return {{ok:r.ok,j:j}}; }}); }})
      .then(function(res){{
        btn.disabled = false;
        if (!res.ok) {{ if (msg) msg.textContent = (res.j && (res.j.detail||res.j.message)) || 'Could not generate link'; return; }}
        var url = location.origin + res.j.accessPath;
        if (msg) msg.innerHTML = 'Monitor link: <a href="' + url + '" target="_blank" rel="noopener">' + url + '</a>';
      }}).catch(function(e){{ btn.disabled = false; if (msg) msg.textContent = e.message || 'Network error'; }});
  }};
}})();
</script>"""

    kpis_html = ""
    if show_amount:
        deal = (record.get("orderAccount") or {}).get("deal")
        deal_html = ""
        if deal:
            deal_html = f'<div class="kpi"><div class="l">Approved deal</div><div class="v">{inr(deal["approved"])}</div></div>'
            if deal["kind"] != "unchanged":
                label = "Negotiated discount" if deal["kind"] == "discount" else "Increase from quote"
                pct = f" ({deal['percent']:.2f}%)" if deal["percent"] is not None else ""
                deal_html += f'<div class="kpi"><div class="l">{label}</div><div class="v">{inr(deal["difference"])}{pct}</div></div>'
        kpis_html = f"""
    <div class="kpis" style="margin-top:.7rem">
      <div class="kpi"><div class="l">Taxable</div><div class="v">{inr(val.get('totalTaxable'))}</div></div>
      <div class="kpi"><div class="l">GST {esc(val.get('gstPercent', 18))}%</div><div class="v">{inr(val.get('totalGst'))}</div></div>
      <div class="kpi"><div class="l">Original quote (incl. GST)</div><div class="v">{inr(deal["original"] if deal else val.get('totalGrand'))}</div></div>
      {deal_html}
      {f'<div class="kpi"><div class="l">Advance</div><div class="v">{inr(record.get("totalAdvance"))}</div></div><div class="kpi"><div class="l">Balance outstanding</div><div class="v">{inr(record.get("balanceWithGst"))}</div></div>' if show_advances else ''}
    </div>"""
    elif access_restricted:
        kpis_html = '<p class="muted" style="margin:.65rem 0 0">Commercial value hidden by customer permission.</p>'

    advances_html = ""
    if show_advances:
        advances_html = f"""
  <div class="card section">
    <h2>Advances</h2>
    <div style="overflow:auto">
    <table>
      <thead><tr><th>#</th><th>Amount</th><th>Mode</th><th>Date</th><th>Running total</th></tr></thead>
      <tbody>{adv_rows}</tbody>
    </table>
    </div>
  </div>"""

    account_html = ""
    if record.get("customerAccountLocked") and not access_restricted:
        from urllib.parse import quote
        account = record.get("orderAccount")
        verified_status = record.get("verifiedOrderStatus")
        account_url = f"/q/{quote(str(record.get('shareToken') or ''), safe='')}/order-account"
        if verified_status:
            entries = f'<p><strong>Quote status: {esc(verified_status)}</strong></p>'
            if record.get("cancellationReason"):
                entries += f'<p>Cancellation reason: {esc(record["cancellationReason"])}</p>'
            if account:
                from WEOS.factory.order_account import account_rows

                entries += '<p class="muted">Only payments recorded against this quote are included. Ask your supplier if a payment is missing.</p>'
                entries += "<dl>" + "".join(
                    f'<div style="margin:.4rem 0;{"background:#fff2ce;padding:.45rem" if label == "Next payment" else ""}">'
                    f'<dt><strong>{esc(label)}</strong></dt><dd style="margin:0">{esc(value)}</dd></div>'
                    for label, value in account_rows(account)
                ) + "</dl>"
                receipts = []
                for row in account["payments"]:
                    rid = str(row.get("id") or "")
                    if not rid.isascii() or not rid.isdecimal() or float(row.get("amount") or 0) <= 0 or not row.get("date"):
                        continue
                    receipt = account_url + "/receipts/" + rid + ".pdf"
                    receipts.append(f'<li><a href="{esc(receipt)}">Download receipt {esc(rid)} · {esc(str(row["date"])[:10])}</a></li>')
                if receipts:
                    entries += '<h3>Recorded payment receipts</h3><ul>' + "".join(receipts) + '</ul>'
                supplemental = []
                for addition in account["additions"]:
                    att = addition.get("attachment") or {}
                    aid = str(addition.get("id") or "")
                    if not re.fullmatch(r"[a-f0-9-]{36}", aid):
                        continue
                    url = f"/q/{quote(str(record.get('shareToken') or ''), safe='')}/order-quote-attachments/{aid}"
                    if att:
                        supplemental.append(f'<li><a href="{esc(url)}">{esc(addition.get("productType"))} · {esc(att.get("filename"))}</a></li>')
                    for index, photo in enumerate(addition.get("photos") or [], 1):
                        supplemental.append(f'<li><a href="{esc(url)}?photo={index}">{esc(addition.get("productType"))} · {esc(photo.get("filename"))}</a></li>')
                if supplemental:
                    entries += '<h3>Uploaded quotes and documents</h3><ul>' + "".join(supplemental) + '</ul>'

            else:
                entries += "<p>The payment schedule and statement are available once the order is approved.</p>"
            access = f'<a class="btn ghost" href="{esc(account_url)}">Refresh account</a>'
            if account:
                access += f' <a class="btn ghost" href="{esc(account_url)}/account.pdf">Download quote with account</a>'
        else:
            entries = ""
            access = f"""
        <form method="post" action="{esc(account_url)}">
          <label>Saved customer mobile number
            <input name="mobile" type="tel" inputmode="tel" autocomplete="tel" required maxlength="24"/>
          </label>
          <button type="submit" class="btn" name="action" value="view">Verify and view account</button>
          {('<button type="submit" class="btn ghost" name="action" value="pdf">Download quote with account</button>' if approved else '')}
        </form>"""
        account_html = f'<section class="card section"><h2>Order account</h2>{entries}{access}</section>'

    request_html = ""
    if customer_verified and approved and record.get("orderAccount"):
        from urllib.parse import quote as encode_request_ref
        account = record["orderAccount"]
        endpoint = "/api/public/quote/" + encode_request_ref(str(record["shareToken"]), safe="") + "/customer-requests"
        request_html = f"""
  <section class="card section" id="customerRequests" data-endpoint="{esc(endpoint)}"
    data-revision="{esc(record.get('updatedAt'))}" data-total="{float(account['total']):.2f}"
    data-adjustments="{len(account['additions'])}">
    <h2>Questions about this order</h2>
    <p class="muted">Requests go to your vendor. Only the vendor can change the ledger.</p>
    <form id="missingPayment" class="proposal-form">
      <label>Missing payment amount <input name="amount" type="number" min=".01" step=".01" required></label>
      <label>Date paid <input name="paidOn" type="date" required></label>
      <label>Payment mode <select name="mode"><option value="upi">UPI</option><option value="bank">Bank transfer</option><option value="cash">Cash</option><option value="card">Card</option><option value="cheque">Cheque</option><option value="other">Other</option></select></label>
      <label>Reference (optional) <input name="reference" maxlength="96"></label>
      <button class="btn" type="submit">Report a missing payment</button>
    </form>
    <form id="amountQuestion" class="proposal-form">
      <label>Ask about a charge or deduction <textarea name="question" maxlength="1200" required></textarea></label>
      <button class="btn" type="submit">Send question to vendor</button>
    </form>
    {'<button class="btn ghost" id="amountSeen" type="button">Mark adjustments as seen</button>' if account["additions"] and not delegate_view else ""}
    <p id="customerRequestMsg" role="status"></p>
    <p id="customerReplyStatus" role="status" hidden></p>
    <a class="btn ghost" id="customerOrderRefresh" href="" hidden>Refresh order balance</a>
    <ul id="customerRequestList"></ul>
  </section>
<script>
(function() {{
  const section = document.getElementById('customerRequests');
  const msg = document.getElementById('customerRequestMsg');
  const list = document.getElementById('customerRequestList');
  const labels = {{'missing-payment':'Missing payment','amount-question':'Amount question','amount-read':'Adjustments seen'}};
  let checking = false, lastRequests = '';
  async function reloadRequests() {{
    if (checking || document.hidden) return;
    checking = true;
    try {{
    const r = await fetch(section.dataset.endpoint, {{cache:'no-store'}});
    if (!r.ok) return;
    const data = await r.json();
    const refresh = document.getElementById('customerOrderRefresh');
    if (data.adjustmentCount !== Number(section.dataset.adjustments) || data.orderTotal !== Number(section.dataset.total))
      refresh.hidden = false;
    const next = JSON.stringify(data.requests);
    if (lastRequests === next) return;
    lastRequests = next;
    const replyStatus = document.getElementById('customerReplyStatus');
    const replies = data.requests.filter(item => item.closedAt).length;
    replyStatus.hidden = !replies;
    replyStatus.textContent = replies ? 'Vendor responded to ' + replies + (replies === 1 ? ' request.' : ' requests.') : '';
    list.replaceChildren();
    for (const item of data.requests) {{
      const node = document.createElement('li');
      node.textContent = [labels[item.kind],item.amount ? '₹'+item.amount : null,item.status,
                          item.requestedBy,item.question,item.vendorReply].filter(Boolean).join(' · ');
      list.append(node);
    }}
    }} finally {{ checking = false; }}
  }}
  async function send(kind, details, button) {{
    button.disabled = true;
    try {{
      const r = await fetch(section.dataset.endpoint, {{
        method:'POST', headers:{{'Content-Type':'application/json'}},
        body:JSON.stringify({{...details,kind,reviewedRevision:section.dataset.revision,
          reviewedTotal:section.dataset.total,reviewedAdjustmentCount:Number(section.dataset.adjustments)}})
      }});
      const result = await r.json();
      msg.textContent = r.ok ? result.message : (result.detail || 'Request was not sent.');
      if (r.ok) await reloadRequests();
      return r.ok;
    }} catch (_) {{ msg.textContent = 'Connection lost. Check whether your request appears before retrying.'; }}
    finally {{ button.disabled = false; }}
  }}
  for (const [id,kind] of [['missingPayment','missing-payment'],['amountQuestion','amount-question']]) {{
    const form = document.getElementById(id);
    form.onsubmit = async e => {{
      e.preventDefault();
      if (await send(kind,Object.fromEntries(new FormData(form)),form.querySelector('button'))) form.reset();
    }};
  }}
  const seen = document.getElementById('amountSeen');
  if (seen) seen.onclick = () => send('amount-read',{{}},seen);
  const checkForReplies = () => reloadRequests().catch(() => {{}});
  checkForReplies();
  window.setInterval(checkForReplies,45000);
  document.addEventListener('visibilitychange',checkForReplies);
}})();
</script>"""
    alerts_html = ""
    if customer_verified and not delegate_view and record.get("shareToken"):
        from urllib.parse import quote as encode_alert_ref
        alerts_endpoint = "/api/public/quote/" + encode_alert_ref(str(record["shareToken"]), safe="") + "/order-alerts"
        alerts_html = f"""
  <details class="card section" id="orderEmailAlerts" data-endpoint="{esc(alerts_endpoint)}">
    <summary><strong>Email alerts</strong></summary>
    <p class="muted">Get order updates at your registered email. Optionally add one alert contact. Alert copies alone do not give quote access. Grant it separately below if needed.</p>
    <form class="proposal-form" id="orderEmailAlertForm">
      <p>Registered email: <strong id="orderAlertPrimary"></strong></p>
      <label><span><input type="checkbox" name="enabled" style="width:auto"> Receive email alerts</span></label>
      <fieldset id="orderAlertContact" style="min-width:0;border:1px solid var(--line);border-radius:8px">
        <legend>Additional alert contact (optional)</legend>
        <label>Role <select name="role"><option value="customer">Customer</option><option value="architect">Architect</option><option value="site">Site contact</option><option value="accounts">Accounts</option><option value="other" selected>Other</option></select></label>
        <label>Name <input name="name" maxlength="100" autocomplete="off"></label>
        <label>Mobile <input name="mobile" type="tel" maxlength="24" autocomplete="off"></label>
        <label>Email <input name="email" type="email" maxlength="250" autocomplete="off"></label>
        <label><span><input type="checkbox" name="access" style="width:auto"> Allow this confirmed contact to open this quote and request decisions</span></label>
        <p class="muted" id="orderAlertContactState"></p>
        <a id="orderDelegateLink" href="/q/{esc(encode_alert_ref(str(record["shareToken"]), safe=""))}/delegate" hidden>Authorized contact sign-in link</a>
      </fieldset>
      <label>Last 6 digits of your saved mobile <input name="last6" required pattern="[0-9]{{6}}" inputmode="numeric" maxlength="6" autocomplete="off"></label>
      <button class="btn" type="submit" disabled>Save alert settings</button>
    </form>
    <p id="orderAlertFeedback" role="status" aria-live="polite"></p>
  </details>
  <script>
  (()=>{{
    const box=document.getElementById('orderEmailAlerts'),form=document.getElementById('orderEmailAlertForm');
    const msg=document.getElementById('orderAlertFeedback'), fields=form.elements, button=form.querySelector('button');
    const contact=document.getElementById('orderAlertContact'), indicator=document.getElementById('orderAlertContactState');
    let loaded=false, loading=false;
    function render(data) {{
      document.getElementById('orderAlertPrimary').textContent=data.registeredEmail;
      fields.enabled.checked=data.enabled;
      const extra=data.contact || {{}};
      fields.name.value=extra.name || ''; fields.mobile.value=extra.phone || '';
      fields.email.value=extra.email || ''; fields.role.value=extra.role || 'other';
      fields.access.checked=!!extra.access;
      document.getElementById('orderDelegateLink').hidden=!(extra.confirmed&&extra.access);
      contact.disabled=!fields.enabled.checked;
      indicator.textContent=extra.email ? (extra.confirmed ? 'Alert copy active.' : 'Waiting for the contact to accept the email invitation.') :
        'Leave these fields blank to get alerts only at your registered email.';
    }}
    box.addEventListener('toggle', async()=>{{
      if(!box.open || loading || loaded) return;
      loading=true; msg.textContent='Loading alert settings…';
      try {{
        const r=await fetch(box.dataset.endpoint,{{cache:'no-store'}});
        const data=await r.json(); if(!r.ok) throw new Error(data.detail || 'Could not load settings.');
        render(data); loaded=true; button.disabled=false; msg.textContent='';
      }} catch(e) {{msg.textContent=e.message;}} finally {{loading=false;}}
    }});
    fields.enabled.onchange=()=>{{contact.disabled=!fields.enabled.checked;}};
    form.onsubmit=async event=>{{
      event.preventDefault(); if(button.disabled || !loaded) return;
      const body=Object.fromEntries(new FormData(form));
      body.enabled=fields.enabled.checked;
      body.access=fields.enabled.checked&&fields.access.checked;
      button.disabled=true; msg.textContent='Saving alerts…';
      try {{
        const r=await fetch(box.dataset.endpoint,{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(body)}});
        const data=await r.json();
        if(!r.ok) throw new Error(typeof data.detail==='string'?data.detail:'Check the mobile digits and contact details.');
        render(data); fields.last6.value=''; msg.textContent=data.message;
      }} catch(e) {{msg.textContent=e.message;}} finally {{button.disabled=false;}}
    }};
  }})();
  </script>
"""
    dual_html = ""
    if customer_verified and record.get("dualDecisionEnabled"):
        from urllib.parse import quote as encode_dual_ref
        endpoint = "/api/public/quote/" + encode_dual_ref(str(record["shareToken"]), safe="") + "/delegate-decision"
        dual_html = f"""
<section class="card section" id="dualOrderDecision" data-url="{esc(endpoint)}" data-actor="{'delegate' if delegate_view else 'customer'}">
  <h2>{'Authorized contact' if delegate_view else 'Delegated approval'}</h2>
  <p class="muted">The authorized contact can request a decision. The quote only changes after both people enter their own emailed codes.</p>
  <div id="delegateActions" hidden>
    {'<button class="btn" type="button" data-decision="approve">Request approval</button>' if delegate_view and scan.get("canApprove") else ''}
    {'<button class="btn ghost" type="button" data-decision="reject">Request rejection</button>' if delegate_view and scan.get("canReject") else ''}
  </div>
  <p id="delegateSummary" aria-live="polite"></p>
  <form class="proposal-form" id="dualConfirm" hidden>
    <label>Your own email code <input name="otp" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{{6}}" required></label>
    <button class="btn" type="submit">Confirm with my code</button>
  </form>
  <button class="btn ghost" type="button" id="dualRefresh">Refresh decision status</button>
  <p id="dualStatus" role="status" aria-live="polite"></p>
</section>
<script>
(() => {{
 const section=document.getElementById('dualOrderDecision'), form=document.getElementById('dualConfirm'),
       status=document.getElementById('dualStatus'), summary=document.getElementById('delegateSummary'),
       actions=document.getElementById('delegateActions');
 const actor=section.dataset.actor;
 let current={{}}, busy=false;
 function number(currency, value) {{
   return currency+' '+Number(value).toLocaleString('en-IN',{{minimumFractionDigits:2,maximumFractionDigits:2}});
 }}
 function render(state) {{
   current=state;
   const pending=state.state==='pending', verified=state.verified || [];
   form.hidden=!pending || verified.includes(actor);
   actions.hidden=pending || state.state==='applied';
   const d=state.details;
   const stateLabel=({{pending:'Waiting for both confirmations',applied:'Decision completed',expired:'Codes expired',
      stale:'Quote or balance changed',locked:'Codes locked', 'delivery-failed':'Email delivery did not complete'}})[state.state] || '';
   if(d) {{
     summary.textContent=(state.decision==='approve'?'Approval':'Rejection')+' requested by '+state.requestedBy+' ('+state.requestRole+').' +
       ' Quote amount incl. GST: '+number(d.currency,d.amount)+'. Paid: '+number(d.currency,d.paid)+
       (d.newBalance===null?'. No order will be approved.':'. Balance after approval: '+number(d.currency,d.newBalance)+'.')+' '+stateLabel+
       (pending&&verified.includes(actor)?'. Your code has been confirmed.':'');
   }} else summary.textContent='No delegated decision pending.';
 }}
 async function call(body) {{
   if(busy) return;
   busy=true;
   try {{
     if(body) status.textContent='Working…';
     const resp=await fetch(section.dataset.url,body?{{method:'POST',headers:{{'Content-Type':'application/json'}},
       body:JSON.stringify({{...body,actor}})}}:{{cache:'no-store'}});
     const out=await resp.json();
     if(!resp.ok) throw new Error(typeof out.detail==='string'?out.detail:'Could not complete the decision.');
     render(out);
     status.textContent=body?.action==='request'?'Separate codes sent to the customer and contact.':
       out.state==='applied'?'Both confirmed. Refresh this page to see the updated order.':
       body?.action==='confirm'?'Your code was confirmed. Waiting for the other person.':'';
   }} catch(e) {{status.textContent=e.message;}}
   finally {{busy=false;}}
 }}
 actions.querySelectorAll('[data-decision]').forEach(button=>button.onclick=()=>call({{action:'request',decision:button.dataset.decision}}));
 form.onsubmit=event=>{{event.preventDefault(); const otp=form.elements.otp.value; form.elements.otp.value='';
   void call({{action:'confirm',requestId:current.requestId,otp}});
 }};
 document.getElementById('dualRefresh').onclick=()=>call();
 void call();
}})();
</script>
"""
    products_html = ""
    if show_design:
        products_html = f"""
  <div class="card section">
    <h2>Line items</h2>
    <div style="overflow:auto">
    <table>
      <thead><tr>{product_header}</tr></thead>
      <tbody>{prod_rows}</tbody>
    </table>
    </div>
    {f'<div style="margin-top:.65rem"><div class="muted" style="margin-bottom:.25rem">By type</div>{type_tot_html}</div>' if type_tot_html else ''}
  </div>"""

    proposal_html = ""
    if not access_restricted and not delegate_view and token:
        from urllib.parse import quote as encode_ref

        notice = str(record.get("customerProposalNotice") or "")
        proposal = record.get("customerProposalResult") or {}
        display_status = {
            "pending": "Sent to the vendor for review. Your order is not approved yet.",
            "accepted": "The vendor accepted your request and approved the order.",
            "rejected": "The vendor declined this request. The quote itself was not rejected.",
            "stale": "This request is no longer current. Review the latest quote.",
        }.get(str(proposal.get("status") or ""), "")
        status_notice = ""
        if display_status:
            status_notice = f'<p role="status"><strong>Requested total: {inr(proposal.get("amount"))} incl. GST</strong><br>{esc(display_status)}</p>'
        if notice:
            status_notice += f'<p role="status">{esc(notice)}</p>'
        quote_open = not approved and status.lower() in {"active", "draft", "unused"}
        proposal_input = ""
        if quote_open and not proposal:
            proposal_input = """
      <label>Proposed total including GST (₹)
        <input name="amount" type="number" min="0.01" max="100000000000" step="0.01" inputmode="decimal">
      </label>
      <label>Message for vendor (optional)
        <textarea name="note" maxlength="500" rows="2"></textarea>
      </label>
      <button class="btn" type="submit" name="action" value="submit">Send special price request</button>"""
        if quote_open or approved or status_notice:
            proposal_url = f"/q/{encode_ref(str(record.get('shareToken')), safe='')}/customer-proposal"
            proposal_html = f"""
  <section class="card section" id="customer-proposal">
    <h2>Special price request</h2>
    <p class="muted">You can suggest a total including GST. Sending a request does not approve the quote or take payment.</p>
    {status_notice}
    <form method="post" action="{esc(proposal_url)}#customer-proposal" class="proposal-form">
      <input type="hidden" name="quoteId" value="{esc(record.get('quoteNumber'))}">
      <input type="hidden" name="quoteUpdatedAt" value="{esc(record.get('updatedAt'))}">
      {"" if customer_verified else '<label>Mobile number saved on this quote<input name="mobile" type="tel" inputmode="tel" autocomplete="tel" maxlength="30" required></label>'}
      {proposal_input}
      <button class="btn ghost" type="submit" name="action" value="view" formnovalidate>Check request status</button>
      <p class="muted" data-submit-status role="status" aria-live="polite"></p>
    </form>
  </section>"""
            if customer_verified:
                proposal_html += """
<script>
document.addEventListener('submit', async function(event) {
  const form = event.target;
  if (!form.matches('#customer-proposal form')) return;
  event.preventDefault();
  const buttons = Array.from(form.querySelectorAll('button'));
  const status = form.querySelector('[data-submit-status]');
  if (form.dataset.pending) return;
  const data = new FormData(form);
  const submitter = event.submitter;
  const action = submitter && submitter.value === 'view' ? 'view' : 'submit';
  data.set('action', action);
  form.dataset.pending = '1';
  buttons.forEach(function(b) { b.disabled = true; });
  status.textContent = action === 'view' ? 'Checking request status…' : 'Sending your request…';
  try {
    const response = await fetch(form.action.split('#')[0], {method:'POST', credentials:'same-origin', body:data});
    const html = new DOMParser().parseFromString(await response.text(), 'text/html');
    const next = html.querySelector('#customer-proposal');
    if (!response.ok || !next) {
      const error = next && next.querySelector('p[role=status]:not([data-submit-status])');
      status.textContent = error ? error.textContent : 'Could not confirm the request. Check request status before retrying.';
      return;
    }
    const section = form.closest('#customer-proposal');
    section.replaceChildren(...Array.from(next.childNodes));
    const confirmation = section.querySelector('p[role=status]:not([data-submit-status])');
    if (confirmation) {
      confirmation.tabIndex = -1;
      confirmation.focus({preventScroll:true});
    }
  } catch (_) {
    status.textContent = 'Connection interrupted. Check request status before sending again.';
  } finally {
    delete form.dataset.pending;
    buttons.forEach(function(b) { b.disabled = false; });
  }
});
</script>"""

    pricing_notice = ("""<section class="card section"><h2>Pricing update required</h2>
    <p>This design changed offline. Approval will be available after your supplier updates the price.</p></section>"""
                      if scan.get("needsPricing") and not approved else "")

    co_name = esc(co.get("name") or "CutList")
    try:
        from WEOS.factory.pdf_rich_text import markdown_emphasis_to_html

        description = markdown_emphasis_to_html(record.get("description") or "")
        terms = markdown_emphasis_to_html(record.get("terms") or "")
    except Exception:
        description = esc(record.get("description") or "")
        terms = esc(record.get("terms") or "")
    terms_html = ""
    if description or terms:
        terms_html = f"""
  <div class="card section">
    <h2>Notes &amp; terms</h2>
    {f'<p class="body">{description}</p>' if description else ''}
    {f'<p class="body muted">{terms}</p>' if terms else ''}
  </div>"""
    cust_bits = [
        esc(cust.get("name") or "—"),
        esc(cust.get("phone")) if cust.get("phone") else "",
        f"GSTIN {esc(cust.get('gstNo'))}" if cust.get("gstNo") else "",
    ]
    cust_line = " · ".join(x for x in cust_bits if x)
    addr = esc(cust.get("address") or "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<link rel="icon" href="/static/cutlist-icon-32.png"/>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<meta name="robots" content="noindex"/>
<title>Quote {esc(record.get('quoteNumber'))} · {co_name}</title>
<style>
:root{{--ink:#141410;--muted:#5c584f;--bg:#e8e3d8;--card:#fffdf9;--line:rgba(20,20,16,.12);--green:#0a5a48;--copper:#b45324}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:"Segoe UI",system-ui,-apple-system,sans-serif;color:var(--ink);line-height:1.45;
  background:radial-gradient(ellipse 80% 50% at 0% -10%,#c9e5db,transparent 55%),
             radial-gradient(ellipse 60% 40% at 100% 0%,#efd6c2,transparent 50%),var(--bg)}}
.wrap{{max-width:860px;margin:0 auto;padding:1.25rem 1rem 2.75rem}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:1.05rem 1.15rem;margin-bottom:.9rem;
  box-shadow:0 10px 40px rgba(20,20,16,.06)}}
.proposal-form{{display:grid;gap:.65rem;max-width:520px}}
#dualConfirm[hidden],#orderDelegateLink[hidden]{{display:none!important}}
.proposal-form label{{display:grid;gap:.25rem}}
.proposal-form input,.proposal-form textarea{{font:inherit;width:100%;padding:.55rem;border:1px solid var(--line);border-radius:8px}}
.section h2{{border-bottom:1px solid var(--line);padding-bottom:.4rem;margin-bottom:.7rem}}
h1{{font-size:1.45rem;margin:.2rem 0 .3rem;letter-spacing:-.01em}}
h2{{font-size:.92rem;margin:0 0 .55rem;letter-spacing:.02em;text-transform:uppercase;color:var(--green)}}
.muted{{color:var(--muted);font-size:.82rem}}
.body{{margin:.35rem 0;font-size:.9rem}}
.body strong,.body b{{font-weight:700;color:var(--ink)}}
.addon-under{{font-size:.75rem;color:var(--muted);margin-top:.2rem}}
.cancelled-mark{{color:#b42318;font-weight:700;font-size:.72rem;margin-right:.25rem}}
.cancelled-text{{color:#b42318;text-decoration:line-through}}
.cancelled-row td{{background:#fdecec}}
.badge{{display:inline-block;background:{badge_bg};color:#fff;border-radius:999px;padding:.2rem .7rem;font-size:.75rem;font-weight:600}}
.badge.late{{background:var(--copper);margin-left:.35rem}}
.meta-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:.65rem .9rem;margin-top:.65rem}}
.meta-grid .l{{font-size:.68rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}}
.meta-grid .v{{font-size:.95rem;font-weight:600;margin-top:.12rem}}
.kpis{{display:flex;flex-wrap:wrap;gap:.6rem}}
.kpi{{flex:1;min-width:140px;background:#f7f4ee;border-radius:10px;padding:.55rem .7rem}}
.kpi .l{{font-size:.68rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}}
.kpi .v{{font-size:1.05rem;font-weight:650;margin-top:.15rem}}
table{{width:100%;border-collapse:collapse;font-size:.86rem}}
th,td{{text-align:left;padding:.55rem .4rem;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-size:.68rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);background:#f7f4ee}}
tbody tr:nth-child(even){{background:rgba(10,90,72,.03)}}
.btn{{display:inline-block;background:var(--green);color:#f4faf7;text-decoration:none;border-radius:10px;
  padding:.5rem .8rem;font-weight:600;font-size:.85rem;margin:.15rem .25rem 0 0;border:0;cursor:pointer}}
.btn.ghost{{background:transparent;color:var(--green);border:1px solid var(--green)}}
input{{font:inherit;background:#fffdf9;color:var(--ink)}}
.item{{padding:.5rem 0;border-bottom:1px solid var(--line)}}
.item:last-child{{border-bottom:0}}
.foot{{margin-top:.9rem;font-size:.75rem;color:var(--muted);text-align:center}}
.header-bar{{display:flex;justify-content:space-between;gap:.8rem;flex-wrap:wrap;align-items:flex-start}}
@page{{size:A4 portrait;margin:12mm}}
@media print{{
  html,body{{background:#fff!important}}
  .wrap{{max-width:none;margin:0;padding:0}}
  .card{{box-shadow:none;break-inside:avoid;border-radius:8px}}
  .btn,.proposal-form{{display:none!important}}
}}
</style>
</head>
<body>
<div class="wrap">
  {customer_confirmation}
  <div class="card section">
    <div class="muted">Live quote · powered by CutList</div>
    <div class="header-bar">
      <div>
        <h1>{co_name}</h1>
        <div class="muted">GSTIN {esc(co.get('gstNo') or '—')}
          {(' · ' + esc(co.get('phone'))) if co.get('phone') else ''}
          {(' · ' + esc(co.get('email'))) if co.get('email') else ''}
        </div>
        {f"<div class='muted' style='margin-top:.25rem'>{esc(co.get('address'))}</div>" if co.get('address') else ""}
      </div>
      <div style="text-align:right">
        <span class="badge">{esc(badge)}</span>
        {late_badge}
      </div>
    </div>
  </div>
  <div class="card section">
    <h2>Quote</h2>
    <div class="meta-grid">
      <div><div class="l">Quote number</div><div class="v">{esc(record.get('quoteNumber'))}</div></div>
      <div><div class="l">Dates</div><div class="v" style="font-weight:500;font-size:.88rem">{esc(date_line)}</div></div>
      <div><div class="l">Customer</div><div class="v" style="font-weight:500;font-size:.88rem">{cust_line}</div></div>
      {f'<div><div class="l">Address</div><div class="v" style="font-weight:500;font-size:.88rem">{addr}</div></div>' if addr else ''}
    </div>
    {kpis_html}
    {f'<div style="margin-top:.85rem">{links_html}</div>' if links_html else ''}
  </div>
  {access_notice}
  {account_html}
  {request_html}
  {alerts_html}
  {dual_html}
  {approval_card}
  {products_html}
  {advances_html}
  {terms_html}
  {pack_html}
  {pricing_notice}
  {decide_html}
  {proposal_html}
  {monitor_html}
  <p class="foot">{esc(date_line)}. This page always loads the live project from the company database — not a PDF snapshot.</p>
</div>
</body>
</html>"""
