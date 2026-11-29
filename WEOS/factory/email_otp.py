"""Issue and atomically consume short-lived email verification codes."""
import hashlib
import hmac
import os
import re
import secrets
import time

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from WEOS.db.engine import init_db, session_scope
from WEOS.db.models import EmailChallenge, EmailRateWindow
from WEOS.factory.company_mail import smtp_value

LIFETIME = 300
COOLDOWN = 60
MAX_ATTEMPTS = 5


def email_address(value: str | None) -> str:
    address = str(value or "").strip().lower()
    if len(address) > 254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", address):
        raise ValueError("Enter a valid email address.")
    return address


def _challenge(purpose: str, identity: str, email: str, code: str) -> tuple[str, str]:
    secret = os.environ.get("WEOS_OTP_SECRET") or smtp_value("PASS")
    if not secret:
        raise RuntimeError("Email verification is unavailable. Contact the workspace administrator.")
    scope = hmac.new(secret.encode(), f"{purpose}\0{identity}\0{email}".encode(), hashlib.sha256).hexdigest()
    digest = hmac.new(secret.encode(), f"{scope}\0{code}".encode(), hashlib.sha256).hexdigest()
    return scope, digest


def mask_email(email: str) -> str:
    local, domain = email.split("@", 1)
    return f"{local[0]}***@{domain}"


def _take_budget(session, purpose: str, value: str, limit: int, now: int) -> None:
    scope, _ = _challenge("email-rate", purpose, value, "")
    try:
        with session.begin_nested():
            session.add(EmailRateWindow(scope=scope, expires=now + 900, requests=0))
            session.flush()
    except IntegrityError:
        pass
    accepted = session.execute(update(EmailRateWindow).where(
        EmailRateWindow.scope == scope, EmailRateWindow.requests < limit,
    ).values(requests=EmailRateWindow.requests + 1)).rowcount
    if not accepted:
        raise BlockingIOError("Too many email verification attempts. Try again in 15 minutes.")


def issue(purpose: str, identity: str, email: str, *, browser: str = "",
          client: str = "", greeting: str = "", log_identity: str = "") -> None:
    from WEOS.factory.company_mail import send_email

    code = f"{secrets.randbelow(1000000):06d}"
    scope, digest = _challenge(purpose, f"{identity}:{browser}", email, code)
    now = int(time.time())
    init_db()
    try:
        with session_scope() as session:
            session.execute(delete(EmailRateWindow).where(EmailRateWindow.expires <= now))
            _take_budget(session, "recipient", email, 3, now)
            _take_budget(session, "client", client, 12, now)
            session.execute(delete(EmailChallenge).where(EmailChallenge.expires <= now))
            session.execute(delete(EmailChallenge).where(
                EmailChallenge.scope == scope, EmailChallenge.expires <= now + LIFETIME - COOLDOWN,
            ))
            session.add(EmailChallenge(scope=scope, digest=digest, expires=now + LIFETIME, attempts=0))
    except IntegrityError as exc:
        raise BlockingIOError("Wait one minute before requesting another code.") from exc
    subject = ("Verify Your Company Email | AlluKraft CutList" if purpose == "company-signup"
               else "Customer Verification Code | AlluKraft CutList")
    body = (f"Hello {greeting or 'there'},\n\nYour CutList verification code is {code}. "
            "Enter it on the page that requested it within 5 minutes.\n\n"
            "If you did not request this code, ignore this email. Do not share the code.")
    if not send_email(email, subject, body, purpose=purpose, identity=log_identity):
        with session_scope() as session:
            session.execute(delete(EmailChallenge).where(
                EmailChallenge.scope == scope, EmailChallenge.digest == digest,
            ))
        raise RuntimeError("We could not send the code. Please try again later.")


def verify(purpose: str, identity: str, email: str, code: str, *, browser: str = "") -> None:
    if not re.fullmatch(r"[0-9]{6}", code or ""):
        raise PermissionError("Enter the six-digit email code.")
    scope, digest = _challenge(purpose, f"{identity}:{browser}", email, code)
    now = int(time.time())
    active = (EmailChallenge.scope == scope, EmailChallenge.expires > now,
              EmailChallenge.attempts < MAX_ATTEMPTS)
    init_db()
    with session_scope() as session:
        session.execute(delete(EmailRateWindow).where(EmailRateWindow.expires <= now))
        _take_budget(session, "verify", f"{purpose}:{identity}:{email}", MAX_ATTEMPTS, now)
        consumed = session.execute(update(EmailChallenge).where(
            *active, EmailChallenge.digest == digest,
        ).values(attempts=MAX_ATTEMPTS)).rowcount
        if consumed:
            return
        status = session.execute(select(EmailChallenge.expires, EmailChallenge.attempts).where(
            EmailChallenge.scope == scope,
        )).one_or_none()
        session.execute(update(EmailChallenge).where(
            *active,
        ).values(attempts=EmailChallenge.attempts + 1))
    if status is None or status.expires <= now:
        raise PermissionError("The code expired or is unavailable. Request a new code.")
    if status.attempts >= MAX_ATTEMPTS:
        raise PermissionError("The code was already used or has reached its attempt limit.")
    raise PermissionError("The code is incorrect.")
