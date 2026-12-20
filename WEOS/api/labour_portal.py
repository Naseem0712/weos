"""Worker-only labour ledger, entered from a private payment receipt."""
from __future__ import annotations

import hashlib
import hmac
import io
import logging
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from WEOS.db import durable_store
from WEOS.factory import advance_costs as costs
from WEOS.factory import customer_panel_session as session

router = APIRouter()
log = logging.getLogger(__name__)
COOKIE = "__Host-cutlist-worker-ledger"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
HEADERS = {
    "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow, noarchive", "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
}
INVALID = "The code or registered details do not match, or the code expired."
NEUTRAL = "If the details match the registered record, a code will be sent to that email."
STAGES = {"advance": "Advance", "running": "Running payment", "final": "Final payment"}
LINK_KIND = "labour_ledger_link"
OTP_KIND = "security_labour_otp"
TEMPLATE = Path(__file__).with_name("labour_portal.html")


class Contacts(BaseModel):
    phone: str = Field(max_length=32)
    email: str = Field(max_length=254)


class Verification(Contacts):
    code: str = Field(max_length=16)


def _err(status, detail):
    return HTTPException(status_code=status, detail=detail, headers=HEADERS)


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _worker_key(company, worker):
    return "labour-portal:worker:" + _digest(company + "\0" + worker)


def _token_key(token):
    return "labour-portal:entry:" + _digest(token)


def _new_token():
    return secrets.token_urlsafe(32)


def _issue_link(company, worker):
    key = _worker_key(company, worker)
    def choose(previous, _):
        return previous if previous and previous.get("token") else {"token": _new_token()}
    link = durable_store.mutate_json(key, LINK_KIND, choose, create=True)
    token = link["token"]
    expected = {"company": company, "worker": worker}
    def bind(previous, _):
        if previous and previous != expected:
            raise RuntimeError("Worker ledger link collision")
        return expected
    durable_store.mutate_json(_token_key(token), LINK_KIND, bind, create=True)
    return token


def _account_for_token(token):
    if not TOKEN_PATTERN.fullmatch(token):
        return None
    link = durable_store.get_json(_token_key(token), strict=True)
    if not isinstance(link, dict) or not link.get("company") or not link.get("worker"):
        return None
    active = durable_store.get_json(_worker_key(link["company"], link["worker"]), strict=True)
    if not isinstance(active, dict) or not hmac.compare_digest(str(active.get("token") or ""), token):
        return None
    account = costs.get_labour_account(link["company"], link["worker"])
    if not account or not _phone(account.get("phone")) or not _email(account.get("email")):
        return None
    return link, account


def _phone(value):
    raw = str(value or "").strip()
    if not re.fullmatch(r"[+ 0-9().-]+", raw, re.ASCII):
        return ""
    digits = re.sub(r"[^0-9]", "", raw)
    if digits.startswith("0091") and len(digits) == 14:
        digits = digits[4:]
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return digits if 8 <= len(digits) <= 15 else ""


def _email(value):
    raw = str(value or "").strip()
    return raw.casefold() if re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", raw) else ""


def _matches(account, body):
    phone, email = _phone(body.phone), _email(body.email)
    return bool(phone and email
                and hmac.compare_digest(phone, _phone(account["phone"]))
                and hmac.compare_digest(email.encode(), _email(account["email"]).encode()))


def _scope(link, account, token):
    return {"companyGst": link["company"], "projectId": "labour-worker:" + link["worker"],
            "quotationId": "labour-ledger:" + link["worker"], "shareToken": token,
            "customerEmail": _email(account["email"]) + "|" + str(account.get("updatedAt") or account.get("createdAt") or "")}


def _secret():
    from WEOS.factory.public_quote_access import _signing_secret
    return bytes.fromhex(_signing_secret())


def _otp_key(link):
    return "labour-portal:otp:" + _digest(link["company"] + "\0" + link["worker"])


def _proof_scope(link, account, token):
    # Bind codes to workspace, stable worker, active share link and current contacts.
    return _digest(repr((link["company"], link["worker"], token,
                         _phone(account["phone"]), _email(account["email"]), account.get("updatedAt"))))


def _tag(secret, binding, salt, code):
    return hmac.new(secret, f"cutlist-worker-otp-v1|{binding}|{salt}|{code}".encode(),
                    hashlib.sha256).hexdigest()


def _reserve(link, account, token):
    key, now = _otp_key(link), time.time()
    binding = _proof_scope(link, account, token)
    code, salt = f"{secrets.randbelow(1_000_000):06d}", secrets.token_hex(16)
    tag = _tag(_secret(), binding, salt, code)
    reserved = False
    def edit(previous, _):
        nonlocal reserved
        recent = [t for t in (previous or {}).get("sends", []) if t > now - 3600]
        if len(recent) >= 4 or (recent and recent[-1] > now - 60):
            return previous
        reserved = True
        return {"sends": recent + [now], "binding": binding, "tag": tag,
                "salt": salt, "tries": 0, "expires": now + 600}
    durable_store.mutate_json(key, OTP_KIND, edit, create=True)
    return (key, salt, code) if reserved else None


def _send_otp(recipient, key, salt, code):
    from WEOS.factory.company_mail import send_email
    try:
        if send_email(recipient, "CutList labour ledger sign-in code",
                      f"Your one-time code is {code}. It expires in 10 minutes. "
                      "Enter it only on the labour ledger opened from your CutList payment receipt. "
                      "If you did not request it, ignore this email.", purpose="labour-ledger-otp"):
            return
    except Exception:
        log.warning("Worker ledger email delivery failed")
    def invalidate(previous, _):
        row = dict(previous or {})
        if row.get("salt") == salt:
            row.pop("tag", None)
        return row
    try:
        durable_store.mutate_json(key, OTP_KIND, invalidate)
    except Exception:
        log.warning("Worker ledger code invalidation unavailable")


def _consume(link, account, token, code):
    key, now, secret = _otp_key(link), time.time(), _secret()
    binding = _proof_scope(link, account, token)
    accepted = False
    def edit(previous, _):
        nonlocal accepted
        row = dict(previous or {})
        if not row.get("tag") or row.get("binding") != binding or row.get("expires", 0) <= now or row.get("tries", 0) >= 5:
            return row
        row["tries"] += 1
        accepted = hmac.compare_digest(row["tag"], _tag(secret, binding, row["salt"], code))
        if accepted or row["tries"] == 5:
            row.pop("tag", None)
        return row
    try:
        durable_store.mutate_json(key, OTP_KIND, edit)
    except FileNotFoundError:
        pass
    return accepted


def _guard(request, mode, token):
    from WEOS.api.server import _limit_pin_attempts
    origin = request.headers.get("origin")
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site not in (None, "same-origin", "none") or (
            origin and urlsplit(origin).netloc != request.url.netloc):
        raise _err(403, "Open the ledger directly from the payment receipt.")
    try:
        _limit_pin_attempts(request, "worker-ledger-" + mode, "all", limit=24, message="Too many attempts. Try again in five minutes.")
        _limit_pin_attempts(request, "worker-ledger-link-" + mode, _digest(token), limit=12,
                            message="Too many attempts. Try again in five minutes.")
    except HTTPException as exc:
        raise _err(exc.status_code, exc.detail) from None


def _public_data(link, account):
    # Allowlist every nested field. These are the worker's own remuneration
    # terms, not customer details, customer rates, internal notes or vendor revenue.
    def amounts(row):
        return {k: row.get(k, 0) for k in ("agreed", "paid", "due", "overpaid", "unassigned", "handedOverDue")}

    def stages(row):
        by_stage = row.get("paidByStage") or {}
        return {stage: by_stage.get(stage, 0) for stage in ("advance", "running", "final", "legacy")}

    def pay(row):
        return {"date": row.get("date"), "stage": STAGES.get(row.get("paymentStage"), "Earlier payment"),
                "amount": row.get("amount")}

    def agreement(row):
        area_based = row.get("pricingMode") == "area-rate" and row.get("area") is not None and row.get("rate") is not None
        return {**amounts(row), "scope": row.get("scope"),
                "pricingMode":"area-rate" if area_based else "fixed",
                "area": row.get("area") if area_based else None,
                "rate": row.get("rate") if area_based else None,
                "date": row.get("date"), "handoverDate": row.get("handoverDate")}

    records = []
    for worker in costs.tenant_workers(link["company"]).get("workers", []):
        if worker.get("workerId") != link["worker"]:
            continue
        projects = []
        for project in worker.get("projects", []):
            agreements = [agreement(row) for row in project.get("roles", [])]
            projects.append({**amounts(project), "quote": project.get("quoteId"),
                             "project": project.get("projectName"), "agreements": agreements,
                             "handedOverCount": sum(bool(row["handoverDate"]) for row in agreements),
                             "paidByStage": stages(project),
                             "payments": [pay(p) for p in project.get("paymentHistory", [])]})
        records.append({**amounts(worker), "currency": worker.get("currency"), "projects": projects,
                        "paidByStage": stages(worker),
                        "handedOverCount": sum(project["handedOverCount"] for project in projects)})
    return {"name": account["name"], "ledgers": records}


@router.get("/labour-ledger/{token}", include_in_schema=False)
def entry(token: str):
    # Render the same form even for invalid or revoked tokens; never reveal account metadata.
    headers = {**HEADERS, "Content-Security-Policy":
               "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
               "connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"}
    return HTMLResponse(TEMPLATE.read_text("utf-8"), headers=headers)


@router.post("/labour-ledger/{token}/code", include_in_schema=False)
def request_code(token: str, body: Contacts, request: Request, tasks: BackgroundTasks):
    _guard(request, "send", token)
    try:
        found = _account_for_token(token)
        if found and _matches(found[1], body):
            reservation = _reserve(*found, token)
            if reservation:
                tasks.add_task(_send_otp, found[1]["email"], *reservation)
    except Exception:
        # Neutral response for wrong details, retired links, throttled delivery, or transient mail failures.
        log.warning("Worker ledger code unavailable")
    return JSONResponse({"message": NEUTRAL}, headers=HEADERS)


@router.post("/labour-ledger/{token}/verify", include_in_schema=False)
def verify(token: str, body: Verification, request: Request):
    _guard(request, "verify", token)
    supplied = body.code.strip()
    try:
        found = _account_for_token(token)
        if found and _matches(found[1], body) and re.fullmatch(r"[0-9]{6}", supplied) and _consume(*found, token, supplied):
            binding, account = found
            proof = session.issue_verified_session(_scope(binding, account, token), _phone(account["phone"]), _secret())
            response = JSONResponse({"ok": True}, headers=HEADERS)
            response.set_cookie(COOKIE, proof, max_age=session.SESSION_TTL, httponly=True,
                                secure=True, samesite="strict", path="/")
            return response
    except Exception:
        log.warning("Worker ledger verification unavailable")
    raise _err(403, INVALID)


@router.get("/labour-ledger/{token}/data", include_in_schema=False)
def read_data(token: str, request: Request):
    proof = request.cookies.get(COOKIE)
    if not proof:
        raise _err(401, "Verify your registered details and email code first.")
    try:
        found = _account_for_token(token)
        if found and session.verify_session(_scope(*found, token), _phone(found[1]["phone"]), proof, _secret()):
            return JSONResponse(_public_data(*found), headers=HEADERS)
    except Exception as exc:
        log.warning("Worker ledger data unavailable: %s", type(exc).__name__)
        raise _err(503, "Ledger temporarily unavailable. Try again.") from None
    raise _err(401, "Verify your registered details and email code first.")


@router.post("/api/advance-costs/labour-ledger/revoke/{worker_id}")
def revoke(worker_id: str, request: Request):
    from WEOS.factory.company_workspace import require_company_gst
    company = require_company_gst(request)
    if not costs.get_labour_account(company, worker_id):
        raise _err(404, "Labour account not found.")
    durable_store.mutate_json(_worker_key(company, worker_id), LINK_KIND, lambda *_: {}, create=True)
    return JSONResponse({"ok": True}, headers=HEADERS)


def _pdf(reg, row, project, quote, currency, url):
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import simpleSplit
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(420, 410))
    pdf.setTitle("CutList labour payment receipt")
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(32, 374, "Labour payment receipt")
    entries = [("Worker", reg["name"]), ("Project", project), ("Quote", quote),
               ("Payment reference", row["id"]), ("Date", row["date"]),
               ("Stage", STAGES.get(row.get("paymentStage"), "Payment")),
               ("Amount", f"{currency} {row['amount']:,.2f}")]
    y = 344
    for k, v in entries:
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(32, y, k)
        pdf.setFont("Helvetica", 10)
        for val in simpleSplit(str(v), "Helvetica", 10, 250)[:2]:
            pdf.drawString(141, y, val)
            y -= 12
        y -= 8
    if url:
        from reportlab.graphics import renderPDF
        from reportlab.graphics.barcode.qr import QrCodeWidget
        from reportlab.graphics.shapes import Drawing
        qr = QrCodeWidget(url, barWidth=105, barHeight=105, barBorder=4)
        vector = Drawing(105, 105)
        vector.add(qr)
        renderPDF.draw(vector, pdf, 31, 39)
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(149, 124, "Scan to view your labour ledger")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(149, 105, "Verify your registered mobile and email.")
        pdf.drawString(149, 88, "Then enter the code sent to your email.")
        pdf.drawString(149, 68, "Open labour ledger")
        pdf.linkURL(url, (147, 63, 264, 80), relative=0)
    else:
        pdf.setFont("Helvetica", 10)
        pdf.drawString(32, 90, "Ask the workspace to add your mobile and email for ledger access.")
    pdf.save()
    return buf.getvalue()


@router.get("/api/advance-costs/labour-receipts/{project_id}/{payment_id}")
def receipt(project_id: str, payment_id: str, request: Request,
            quote_id: str = Query(alias="quoteId", min_length=1, max_length=120)):
    from WEOS.api.server import _public_base_url, _require_owned_project
    company, doc = _require_owned_project(project_id, request)
    if costs.quote_id(doc) != quote_id:
        raise _err(409, "Select the saved quote for this receipt.")
    try:
        # Inspect only the selected project's identity-bound payment journal.
        ledger = costs.quote_costs(company, doc, quote_id)
        row = next((p for p in ledger.get("entries", []) if p.get("id") == payment_id
                    and p.get("kind") == "labour-payment" and p.get("workerId")), None)
        if not row:
            raise _err(404, "Labour payment receipt not found.")
        reg = costs.get_labour_account(company, row["workerId"])
        if not reg:
            raise _err(404, "Labour account not found.")
        url = ""
        if _phone(reg.get("phone")) and _email(reg.get("email")):
            base = _public_base_url(request)
            parsed = urlsplit(base)
            if (parsed.hostname or "").endswith(".up.railway.app"):
                # Domain middleware does not allow generated Railway hostnames.
                base = "https://weos.allukraft.com"
                parsed = urlsplit(base)
            if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
                url = base + "/labour-ledger/" + _issue_link(company, row["workerId"])
        binary = _pdf(reg, row, ledger.get("projectName") or project_id, quote_id, ledger.get("currency") or "INR", url)
        return Response(binary, media_type="application/pdf", headers={
            **HEADERS, "Content-Disposition": 'inline; filename="labour-payment-receipt.pdf"'})
    except HTTPException:
        raise
    except Exception as exc:
        log.warning("Worker payment receipt unavailable: %s", type(exc).__name__)
        raise _err(503, "Labour receipt temporarily unavailable. Try again.") from None
