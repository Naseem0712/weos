"""Temporary one-shot production check for the authorized test inbox."""
import os
import secrets
import socket
import ssl

from sqlalchemy.exc import IntegrityError

from WEOS.db.durable_store import get_json, put_json
from WEOS.db.engine import session_scope
from WEOS.db.models import DurableRecord
from WEOS.factory.company_mail import send_email, smtp_value

_KEY = "release-check:smtp:2026-11-29:v2"
_ENVIRONMENT = "494146d7-8a86-4c50-8a0f-b118f918475c"


def status() -> str:
    if os.getenv("RAILWAY_ENVIRONMENT_ID") != _ENVIRONMENT:
        return "not-running-in-target-environment"
    row = get_json(_KEY)
    return row.get("status", "pending") if isinstance(row, dict) else "pending"


def run() -> None:
    if os.getenv("RAILWAY_ENVIRONMENT_ID") != _ENVIRONMENT:
        return
    try:
        with session_scope() as session:
            session.add(DurableRecord(key=_KEY, kind="release_check", payload={"status": "running"}))
    except IntegrityError:
        return
    outcome = "configuration-incomplete"
    host = smtp_value("HOST")
    if host == "smtp.gmail.com" and smtp_value("PORT") == "465" and smtp_value("USER") and smtp_value("PASS") and smtp_value("FROM_EMAIL").lower() == "cutlist@allukraft.com":
        try:
            with socket.create_connection((host, int(smtp_value("PORT") or "465")), timeout=8) as raw:
                with ssl.create_default_context().wrap_socket(raw, server_hostname=host):
                    pass
        except TimeoutError:
            outcome = "smtp-connection-timed-out"
        except socket.gaierror:
            outcome = "smtp-dns-failed"
        except ssl.SSLCertVerificationError:
            outcome = "smtp-certificate-verification-failed"
        except ssl.SSLError:
            outcome = "smtp-tls-handshake-failed"
        except OSError as exc:
            import errno

            outcome = f"smtp-connect-{errno.errorcode.get(exc.errno, 'unknown').lower()}"
        except ValueError:
            outcome = "smtp-configuration-invalid"
        else:
            code = f"{secrets.randbelow(1000000):06d}"
            accepted = send_email(
                "info@allukraft.com", "CutList email verification test",
                f"Your CutList test code is {code}. This is a delivery test and does not change any account.",
                purpose="authorized-release-check",
            )
            outcome = "smtp-accepted" if accepted else "smtp-authentication-or-send-failed"
    put_json(_KEY, "release_check", {"status": outcome})
