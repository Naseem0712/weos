"""GST-based company workspace — seller login + multi-tenant hub.

Seller companies are keyed by normalised GSTIN (unique). Opening a workspace
loads the company profile plus customers, projects, and ledger aggregates
scoped to that GST. Legacy unassigned records require operator review.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from WEOS.factory.company_store import (
    _FIELDS,
    _session_matches,
    WorkspaceSessionEnded,
    WorkspaceSessionUnavailable,
    clear_active_gst,
    company_has_login_pin,
    consume_pin_reset_token,
    is_independent_workspace,
    iter_company_docs,
    load_company,
    load_company_by_gst,
    gst_for_session_token,
    mint_pin_reset_token,
    mint_workspace_session,
    renew_workspace_session,
    normalise_gstin,
    public_company_profile,
    revoke_workspace_session,
    save_company_by_gst,
    set_active_gst,
    validate_login_pin,
    verify_login_pin,
    workspace_access_paused,
)

_log = logging.getLogger("weos.company_workspace")

# Documented ledger / account total rule (also returned in API payloads):
TOTALS_RULE = (
    "Grand total = all live quotes on a customer (with GST). "
    "Year turnover = every Approved project this calendar year. "
    "Balance = grand total − advances. Any advance reduces that customer’s full balance."
)


def find_companies_for_login(query: str) -> list[dict[str, Any]]:
    """Match GSTIN, company name, or registered mobile (last 10 digits)."""
    raw = str(query or "").strip()
    if not raw:
        return []
    if "@" in raw:
        from WEOS.factory.vendor_registration import companies_for_email
        return [row for row in companies_for_email(raw) if is_independent_workspace(row.get("gstNo"))]
    gst_q = normalise_gstin(raw)
    digits = re.sub(r"\D", "", raw)
    name_q = re.sub(r"[^a-z0-9]+", "", raw.lower())
    hits: list[dict[str, Any]] = []
    for doc in iter_company_docs():
        g = normalise_gstin(doc.get("gstNo"))
        if not g:
            continue
        if is_independent_workspace(g):
            if gst_q == g or (re.fullmatch(r"[+() .0-9-]{7,25}", raw) and
                              recovery_mobile(raw) == recovery_mobile(str(doc.get("phone") or ""))):
                hits.append(doc)
            continue
        phone = re.sub(r"\D", "", str(doc.get("phone") or ""))
        name = re.sub(r"[^a-z0-9]+", "", str(doc.get("companyName") or "").lower())
        ok = False
        if gst_q and g == gst_q:
            ok = True
        if digits and len(digits) >= 7 and phone:
            if digits[-10:] == phone[-10:] or digits in phone or phone.endswith(digits):
                ok = True
        if name_q and len(name_q) >= 3 and name and (name_q == name or name_q in name or name in name_q):
            ok = True
        if ok:
            hits.append(doc)
    # Prefer exact GST / exact 10-digit mobile.
    def _rank(d: Mapping[str, Any]) -> tuple[int, str]:
        g = normalise_gstin(d.get("gstNo"))
        phone = re.sub(r"\D", "", str(d.get("phone") or ""))
        if gst_q and g == gst_q:
            return (0, g)
        if digits and len(digits) >= 10 and phone[-10:] == digits[-10:]:
            return (1, g)
        return (2, g)

    hits.sort(key=_rank)
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for d in hits:
        g = normalise_gstin(d.get("gstNo"))
        if g in seen:
            continue
        seen.add(g)
        uniq.append(d)
    return uniq


def _login_match_row(doc: Mapping[str, Any]) -> dict[str, Any]:
    phone = re.sub(r"\D", "", str(doc.get("phone") or ""))
    masked = (("******" + phone[-4:]) if len(phone) >= 4 else "") 
    return {
        "gstNo": doc.get("gstNo"),
        "companyName": doc.get("companyName") or "",
        "phoneMasked": masked,
        "hasLoginPin": bool(str(doc.get("loginPinHash") or "").strip()),
        "hasEmail": bool(str(doc.get("email") or "").strip()),
    }


def open_workspace(
    gst_no: str | None = None,
    *,
    profile: Mapping[str, Any] | None = None,
    create: bool = False,
    pin: str | None = None,
    session_token: str | None = None,
    login: str | None = None,
    include_summary: bool = True,
    installed_app: bool = False,
) -> dict[str, Any]:
    """Login / open seller company workspace by GSTIN, name, or mobile + PIN.

    First-time create requires an explicit ``create=True`` plus a valid login PIN or password.
    Returning companies with a login PIN need that PIN, or a valid session token
    with no PIN typed. A typed PIN that does not match is always rejected — a
    leftover session must never override a wrong PIN.
    """
    prof = dict(profile or {})
    gst = normalise_gstin(gst_no or prof.get("gstNo") or "")
    login_q = str(login or "").strip()
    matches: list[dict[str, Any]] = []
    if not gst and login_q:
        matches = find_companies_for_login(login_q)
        if len(matches) > 1:
            if "@" in login_q or any(is_independent_workspace(m.get("gstNo")) for m in matches):
                return {"ok": False, "needPick": True,
                        "message": "Use the mobile number or GSTIN for the company you want to open."}
            return {
                "ok": False,
                "needPick": True,
                "matches": [_login_match_row(m) for m in matches],
                "message": "More than one company matched. Pick GSTIN, then enter the PIN.",
            }
        if len(matches) == 1:
            gst = normalise_gstin(matches[0].get("gstNo"))
        elif not create:
            raise FileNotFoundError("No company workspace matches that GST / name / mobile.")
        else:
            gst = normalise_gstin(login_q)
            if len(gst) != 15:
                raise FileNotFoundError(
                    "No company matched. For a new company enter the 15-character GSTIN, name, mobile, PIN and email."
                )

    if not gst:
        raise ValueError("Enter company GSTIN, registered name, or mobile to log in.")

    pin_raw = str(pin or "")
    pin_provided = bool(pin_raw)
    pin_digits: str | None = None
    if pin_provided:
        try:
            pin_digits = validate_login_pin(pin_raw)
        except ValueError as exc:
            raise PermissionError(str(exc)) from exc

    restoring = bool(session_token and not pin_provided and not create)
    existing = load_company_by_gst(gst, strict=True) if restoring else load_company_by_gst(gst)
    if workspace_access_paused(existing):
        error = WorkspaceSessionEnded if restoring else PermissionError
        raise error("Workspace access is disabled. Contact CutList support.")
    created = False
    session_ok = bool(restoring and existing and _session_matches(
        existing.get("loginSessions"), gst, str(session_token).strip()))
    if restoring and not session_ok:
        raise WorkspaceSessionEnded("Workspace session ended. Log in with your PIN or password.")

    if existing is None:
        if not create or is_independent_workspace(gst):
            raise FileNotFoundError("No company workspace matches that login.")
        if not pin_digits:
            raise PermissionError("Choose a PIN or password to create this company workspace.")
        payload = dict(prof)
        payload["gstNo"] = gst
        if not (payload.get("companyName") or "").strip():
            payload.setdefault("companyName", f"Company {gst[-4:]}")
        payload["loginPin"] = pin_digits
        company = save_company_by_gst(gst, payload, create_only=True)
        created = True
    else:
        has_pin = company_has_login_pin(gst, existing)
        if has_pin:
            # Typed PIN always wins: wrong PIN must never open via stale session.
            if pin_provided:
                if not verify_login_pin(gst, pin_digits):
                    raise PermissionError("Incorrect PIN or password.")
            elif not session_ok:
                raise PermissionError("Enter your PIN or password to open this workspace.")
        else:
            raise PermissionError("Use Forgot PIN to verify Company Setup and set a PIN.")
        if pin_provided or session_ok:
            patch = {k: prof[k] for k in _FIELDS if k in prof and prof[k] is not None}
            # Never let profile PATCH rewrite login credentials through this path.
            if is_independent_workspace(gst):
                patch.pop("email", None)
                patch.pop("taxId", None)
            if patch:
                existing = save_company_by_gst(gst, patch)
        company = existing

    if restoring:
        try:
            token = renew_workspace_session(gst, session_token, installed_app=installed_app)
        except PermissionError as exc:
            raise WorkspaceSessionEnded(str(exc)) from exc
        except Exception as exc:
            raise WorkspaceSessionUnavailable("Workspace storage temporarily unavailable.") from exc
    else:
        token = mint_workspace_session(gst, login_pin=pin_digits, installed_app=installed_app)
    # A refresh must not rewrite the global legacy company pointer/file.
    from WEOS.factory.tenant_catalogue import http_request
    if not restoring or not http_request.get():
        set_active_gst(gst)
    summary = build_workspace_summary(gst) if include_summary else {}
    return {
        "ok": True,
        "created": created,
        "enrolledPin": False,
        "gstNo": gst,
        "sessionToken": token,
        "company": public_company_profile(company),
        "totalsRule": TOTALS_RULE,
        **summary,
    }


def require_company_gst(request: Any, gst: str | None = None) -> str:
    """GST of the logged-in workspace. Query GST alone is never enough."""
    from fastapi import HTTPException

    token = ""
    if request is not None:
        try:
            token = str(request.headers.get("X-WEOS-Session") or "").strip()
            if not token and request.method in {"GET", "HEAD"}:
                token = str(request.cookies.get("weos_workspace") or "").strip()
        except Exception:
            token = ""
    # The HTTP middleware has already verified this request's credential.
    from WEOS.factory.tenant_catalogue import http_request, vendor_gst

    session_gst = (vendor_gst.get() if http_request.get() else gst_for_session_token(token)) if token else None
    if not session_gst:
        raise HTTPException(status_code=401, detail="Log in to a company workspace first.")
    q = normalise_gstin(gst) if gst else ""
    if q and q != session_gst:
        raise HTTPException(
            status_code=401,
            detail="Log in with GST / name / mobile and your PIN or password.",
        )
    return session_gst


def logout_workspace(gst_no: str | None = None, session_token: str | None = None) -> dict[str, Any]:
    gst = normalise_gstin(gst_no or "")
    if not gst and session_token:
        gst = gst_for_session_token(session_token) or ""
    if gst:
        revoke_workspace_session(gst, session_token)
        clear_active_gst(gst)
    else:
        clear_active_gst()
    return {"ok": True, "loggedOut": True}


def recovery_mobile(value: str) -> str:
    digits = re.sub(r"[^0-9]", "", str(value or ""))
    return digits[2:] if len(digits) == 12 and digits.startswith("91") else digits


def request_pin_reset(query: str, *, email_address: str, phone: str | None = None,
                      base_url: str = "") -> dict[str, Any]:
    """Recovery may match one registered identifier; do not disclose matching publicly."""
    from WEOS.factory.company_mail import public_base_url, send_pin_reset_email

    ident = str(query or "").strip()
    email = email_address.strip().casefold()
    gst = normalise_gstin(ident) if re.fullmatch(r"[0-9]{2}[A-Za-z0-9]{13}", ident) else ""
    digits = recovery_mobile(ident) if re.fullmatch(r"[+() .0-9-]{7,25}", ident) else ""
    ack = {
        "ok": True,
        "message": "Request submitted. If the details match, a reset link will go to your registered email. Check Inbox or Spam.",
    }
    if not email or "@" not in email:
        return ack
    if gst:
        doc = load_company_by_gst(gst)
        candidates = [doc] if doc else []
    elif 7 <= len(digits) <= 15:
        candidates = [row for row in iter_company_docs()
                      if recovery_mobile(str(row.get("phone") or "")) == digits]
    else:
        return ack
    matches = [row for row in candidates
               if str(row.get("email") or "").strip().casefold() == email
               and (phone is None or (recovery_mobile(phone) and
                     recovery_mobile(phone) == recovery_mobile(str(row.get("phone") or ""))))]
    if len(matches) != 1:
        return ack
    doc = matches[0]
    if workspace_access_paused(doc):
        return ack
    gst = normalise_gstin(doc.get("gstNo"))
    base = (base_url or public_base_url()).rstrip("/")
    if not base or not gst:
        return ack
    try:
        token = mint_pin_reset_token(gst)
    except ValueError:
        return ack
    send_pin_reset_email(
        to_email=str(doc["email"]).strip(),
        company_name=str(doc.get("companyName") or "CutList workspace"),
        reset_url=f"{base}/pin-reset?token={token}",
    )
    return ack


def confirm_pin_reset(token: str, new_pin: str) -> dict[str, Any]:
    row = consume_pin_reset_token(token, new_pin)
    gst = row.get("gstNo")
    session = mint_workspace_session(str(gst), login_pin=validate_login_pin(new_pin)) if gst else None
    if gst:
        set_active_gst(str(gst))
    from WEOS.factory.company_mail import send_pin_changed_email
    notified = send_pin_changed_email(row)
    return {"ok": True, "gstNo": gst, "sessionToken": session,
            "companyName": row.get("companyName"), "notificationSent": notified}


def build_workspace_summary(gst_no: str | None = None, *, lists: bool = False) -> dict[str, Any]:
    """KPI hub for one GST. Lists are empty until a tab is opened (lazy fetch)."""
    gst = normalise_gstin(gst_no) if gst_no else normalise_gstin((load_company() or {}).get("gstNo") or "")
    if not gst:
        active = load_company()
        gst = normalise_gstin(active.get("gstNo") or "")

    from WEOS.factory.company_index import all_project_rows, hub_customer_rows, query_customers, query_projects
    from WEOS.factory.fy import current_fy
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES, status_counts_toward_turnover

    this_fy = current_fy()
    rows = [p for p in all_project_rows(gst) if normalise_gstin(p.get("companyGst") or gst) == gst]
    hot = [p for p in rows if str(p.get("fy") or "") == this_fy and str(p.get("status") or "") != "archived"]
    projects_running = len(hot)
    orders_confirmed = sum(1 for p in hot if status_counts_toward_turnover(p.get("status")))
    total_taxable = round(sum(float(p.get("totalTaxable") or 0) for p in hot), 2)
    total_gst_amt = round(sum(float(p.get("totalGst") or 0) for p in hot), 2)
    total_grand = round(sum(float(p.get("totalGrand") or 0) for p in hot), 2)
    year_taxable = round(
        sum(float(p.get("totalTaxable") or 0) for p in hot if status_counts_toward_turnover(p.get("status"))),
        2,
    )
    year_gst_amt = round(
        sum(float(p.get("totalGst") or 0) for p in hot if status_counts_toward_turnover(p.get("status"))),
        2,
    )
    year_grand = round(
        sum(float(p.get("totalGrand") or 0) for p in hot if status_counts_toward_turnover(p.get("status"))),
        2,
    )
    pids = [str(p.get("projectId") or "") for p in rows if p.get("projectId")]
    total_advances = 0.0
    try:
        from WEOS.factory.ledger_store import sum_advances_for_company

        total_advances = float(sum_advances_for_company(gst, project_ids=pids) or 0)
    except Exception:
        try:
            from WEOS.factory.ledger_store import list_advances_for_projects

            total_advances = round(sum(float(a.get("amount") or 0) for a in list_advances_for_projects(pids)), 2)
        except Exception:
            total_advances = 0.0
    balance_gst = round(total_grand - total_advances, 2)
    cust_pack = query_customers(gst, limit=40 if lists else 0)
    proj_pack = query_projects(gst, fy="current", limit=40 if lists else 0)
    customer_rows = list(hub_customer_rows(gst, fy="current", limit=40).get("items") or []) if lists else []
    project_rows = list(proj_pack.get("items") or []) if lists else []

    dashboard = {
        "projectsRunning": projects_running,
        "ordersConfirmed": orders_confirmed,
        "totalAdvances": round(total_advances, 2),
        "yearValueGenerated": year_taxable,
        "yearTaxable": year_taxable,
        "yearGst": year_gst_amt,
        "yearGrand": year_grand,
        "totalTaxable": total_taxable,
        "totalGst": total_gst_amt,
        "totalGrand": total_grand,
        "balanceOutstanding": balance_gst,
        "balanceWithGst": balance_gst,
        "yearBasis": "financial",
        "fy": this_fy,
        "year": int(str(this_fy).split("-", 1)[0]),
        "lazy": True,
        "ordersConfirmedDefinition": (
            "Orders confirmed = projects/quotes with status in "
            f"{sorted(CONFIRMED_STATUSES)}."
        ),
        "projectsRunningDefinition": "Projects running = this financial year's non-archived jobs.",
        "yearValueDefinition": (
            "FY turnover = approved/confirmed jobs in the current financial year (1 Apr–31 Mar). "
            "Closed years stay stored and are fetched only when you open that year."
        ),
        "balanceDefinition": "Balance with GST = this-FY grand total − advances on this company's jobs.",
    }
    return {
        "customers": customer_rows,
        "customerCount": int(cust_pack.get("total") or 0),
        "projects": project_rows,
        "projectCount": int(proj_pack.get("total") or 0),
        "accounts": customer_rows,
        "accountCount": int(cust_pack.get("total") or 0),
        "dashboard": dashboard,
        "fy": this_fy,
        "availableFy": proj_pack.get("availableFy") or [],
        "lazy": True,
        "totals": {
            "billed": total_taxable,
            "totalTaxable": total_taxable,
            "totalGst": total_gst_amt,
            "totalGrand": total_grand,
            "advances": round(total_advances, 2),
            "totalAdvances": round(total_advances, 2),
            "balance": balance_gst,
            "balanceWithGst": balance_gst,
            "quoteVersions": 0,
            "yearValue": year_taxable,
            "yearTaxable": year_taxable,
            "yearGst": year_gst_amt,
            "yearGrand": year_grand,
            "ordersConfirmed": orders_confirmed,
            "projectsRunning": projects_running,
            "currency": "INR",
            "basis": "company_index_current_fy",
            "turnoverStatuses": "approved+confirmed/won",
            "note": TOTALS_RULE,
        },
    }


def _migrate_legacy_into(gst: str) -> None:

    from WEOS.factory.customer_store import customer_quotes, list_customer_profiles
    from WEOS.factory.ledger_store import build_ledger, quote_money_parts
    from WEOS.factory.project_store import list_projects

    customers_raw = list_customer_profiles(company_gst=gst or None)
    projects_raw = list_projects(include_archived=False, company_gst=gst or None)

    customer_rows: list[dict[str, Any]] = []
    total_taxable = 0.0
    total_gst = 0.0
    total_grand = 0.0
    total_advances = 0.0
    total_balance = 0.0
    total_balance_gst = 0.0
    total_quote_versions = 0
    year_taxable = 0.0
    year_gst = 0.0
    year_grand = 0.0
    calendar_year = datetime.now(timezone.utc).year
    seen_pids: set[str] = set()

    for c in customers_raw:
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        quotes_info = customer_quotes(name, company_gst=gst or None)
        quotes = list(quotes_info.get("quotes") or [])
        version_count = sum(int(q.get("versionCount") or 1) for q in quotes)
        total_quote_versions += version_count
        led: dict[str, Any] = {}
        try:
            led = build_ledger(name, company_gst=gst or None)
        except Exception:
            _log.exception("workspace ledger failed for %s", name)
            led = {
                "totals": {
                    "billed": 0,
                    "totalTaxable": 0,
                    "totalGst": 0,
                    "totalGrand": 0,
                    "advances": 0,
                    "balance": 0,
                    "balanceWithGst": 0,
                    "yearTaxable": 0,
                    "yearGst": 0,
                    "yearGrand": 0,
                },
                "projects": quotes,
            }
        t = led.get("totals") or {}
        pids = [str(p.get("projectId") or "") for p in (led.get("projects") or quotes) if p.get("projectId")]
        already = bool(pids) and all(pid in seen_pids for pid in pids)
        for pid in pids:
            seen_pids.add(pid)
        taxable = float(t.get("totalTaxable") if t.get("totalTaxable") is not None else t.get("billed") or 0)
        gst_amt = float(t.get("totalGst") or 0)
        grand = float(t.get("totalGrand") or 0)
        if not grand and taxable:
            parts = quote_money_parts(taxable)
            gst_amt = parts["totalGst"]
            grand = parts["totalGrand"]
        adv = float(t.get("advances") or t.get("totalAdvances") or 0)
        bal = float(t.get("balance") or 0)
        bal_gst = float(t.get("balanceWithGst") if t.get("balanceWithGst") is not None else (grand - adv))
        if not already:
            total_taxable += taxable
            total_gst += gst_amt
            total_grand += grand
            total_advances += adv
            total_balance += bal
            total_balance_gst += bal_gst
            year_taxable += float(t.get("yearTaxable") or 0)
            year_gst += float(t.get("yearGst") or 0)
            year_grand += float(t.get("yearGrand") or 0)
        customer_rows.append(
            {
                "name": name,
                "slug": c.get("slug"),
                "gstNo": c.get("gstNo"),
                "phone": c.get("phone"),
                "email": c.get("email"),
                "companyGst": c.get("companyGst") or gst,
                "projectCount": len(quotes),
                "quoteVersionCount": version_count,
                "totalBilled": round(taxable, 2),
                "totalTaxable": round(taxable, 2),
                "totalGst": round(gst_amt, 2),
                "totalGrand": round(grand, 2),
                "totalAdvances": round(adv, 2),
                "balance": round(bal, 2),
                "balanceWithGst": round(bal_gst, 2),
                "ledgerUrl": f"/api/customers/{name}/ledger",
                "ledgerPdfUrl": f"/api/customers/{name}/ledger.pdf",
                "updatedAt": c.get("updatedAt"),
            }
        )

    project_rows = []
    orders_confirmed = 0
    projects_running = 0

    from WEOS.factory.ledger_store import CONFIRMED_STATUSES

    for p in projects_raw:
        st = str(p.get("status") or "draft").strip().lower()
        # list_projects(include_archived=False) already excludes archived.
        projects_running += 1
        if st in CONFIRMED_STATUSES:
            orders_confirmed += 1
        parts = quote_money_parts(p.get("grandTotal"))
        project_rows.append(
            {
                "projectId": p.get("projectId"),
                "name": p.get("name"),
                "customer": p.get("customer"),
                "quotationId": p.get("quotationId"),
                "version": p.get("version"),
                "status": p.get("status"),
                "grandTotal": p.get("grandTotal"),
                "totalTaxable": parts["totalTaxable"],
                "totalGst": parts["totalGst"],
                "totalGrand": parts["totalGrand"],
                "lineCount": p.get("lineCount"),
                "updatedAt": p.get("updatedAt"),
                "createdAt": p.get("createdAt"),
                "tenure": p.get("tenure") or "",
                "companyGst": p.get("companyGst") or gst,
            }
        )

    accounts = [
        {
            "customer": r["name"],
            "billed": r["totalTaxable"],
            "totalTaxable": r["totalTaxable"],
            "totalGst": r["totalGst"],
            "totalGrand": r["totalGrand"],
            "advances": r["totalAdvances"],
            "balance": r["balance"],
            "balanceWithGst": r["balanceWithGst"],
            "projectCount": r["projectCount"],
            "quoteVersionCount": r["quoteVersionCount"],
            "ledgerPdfUrl": r["ledgerPdfUrl"],
        }
        for r in customer_rows
    ]

    dashboard = {
        "projectsRunning": projects_running,
        "ordersConfirmed": orders_confirmed,
        "totalAdvances": round(total_advances, 2),
        "yearValueGenerated": round(year_taxable, 2),
        "yearTaxable": round(year_taxable, 2),
        "yearGst": round(year_gst, 2),
        "yearGrand": round(year_grand, 2),
        "totalTaxable": round(total_taxable, 2),
        "totalGst": round(total_gst, 2),
        "totalGrand": round(total_grand, 2),
        "balanceOutstanding": round(total_balance, 2),
        "balanceWithGst": round(total_balance_gst, 2),
        "yearBasis": "calendar",
        "year": calendar_year,
        "ordersConfirmedDefinition": (
            "Orders confirmed = projects/quotes with status in "
            f"{sorted(CONFIRMED_STATUSES)} (default status is draft/active — mark confirmed explicitly)."
        ),
        "projectsRunningDefinition": (
            "Projects running = non-archived projects in the company workspace."
        ),
        "yearValueDefinition": (
            "Year taxable / year turnover = sum of live (latest-per-quotation-number) commercial "
            "totals for Approved (or confirmed/won) quotes whose updatedAt falls in the current "
            "calendar year. Drafts and rejected quotes are excluded. Year with GST adds GST@18%."
        ),
        "balanceDefinition": (
            "Balance outstanding = total taxable − total advances. "
            "Balance with GST = totalGrand − advances."
        ),
    }

    return {
        "customers": customer_rows,
        "customerCount": len(customer_rows),
        "projects": project_rows,
        "projectCount": len(project_rows),
        "accounts": accounts,
        "accountCount": len(accounts),
        "dashboard": dashboard,
        "totals": {
            "billed": round(total_taxable, 2),
            "totalTaxable": round(total_taxable, 2),
            "totalGst": round(total_gst, 2),
            "totalGrand": round(total_grand, 2),
            "advances": round(total_advances, 2),
            "totalAdvances": round(total_advances, 2),
            "balance": round(total_balance, 2),
            "balanceWithGst": round(total_balance_gst, 2),
            "quoteVersions": total_quote_versions,
            "yearValue": round(year_taxable, 2),
            "yearTaxable": round(year_taxable, 2),
            "yearGst": round(year_gst, 2),
            "yearGrand": round(year_grand, 2),
            "ordersConfirmed": orders_confirmed,
            "projectsRunning": projects_running,
            "currency": "INR",
            "basis": "latest_per_quotation_number",
            "turnoverStatuses": "approved+confirmed/won",
            "note": TOTALS_RULE,
        },
    }


def _migrate_legacy_into(gst: str) -> None:
    """Attach unscoped customers/projects to this GST when none are scoped yet."""
    from WEOS.factory.customer_store import list_customer_profiles, save_customer_profile
    from WEOS.factory.project_store import list_projects, load_project, save_project

    gst_n = normalise_gstin(gst)
    if not gst_n:
        return

    # Only migrate when this would be the sole company home for orphan rows.
    try:
        from WEOS.db.durable_store import list_keys

        gst_keys = list_keys(kind="company", prefix="company:gst:")
        # If other GST companies already exist, leave orphans alone (operator choice).
        if len(gst_keys) > 1:
            return
    except Exception:
        pass

    for c in list_customer_profiles(company_gst=None, include_unscoped=True):
        if c.get("companyGst"):
            continue
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        try:
            save_customer_profile(name, {"companyGst": gst_n})
        except Exception:
            _log.exception("migrate customer %s failed", name)

    for row in list_projects(include_archived=True, company_gst=None, include_unscoped=True):
        if row.get("companyGst"):
            continue
        pid = row.get("projectId")
        if not pid:
            continue
        try:
            doc = load_project(str(pid))
            if doc.get("companyGst"):
                continue
            doc["companyGst"] = gst_n
            save_project(doc, bump_version=False, action="migrate_company_gst")
        except Exception:
            _log.exception("migrate project %s failed", pid)


_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{10}[A-Z0-9]{3}$")


def validate_gstin_format(gst: str) -> bool:
    """Soft GSTIN shape check (15 chars). Does not verify checksum."""
    g = normalise_gstin(gst)
    return bool(g) and len(g) == 15 and bool(_GSTIN_RE.match(g))
