"""Short-lived, session-scoped PDF jobs shared by all web workers."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import BoundedSemaphore
from typing import Callable

from fastapi import HTTPException
from starlette.responses import JSONResponse, Response

from WEOS.db.engine import init_db, session_scope
from WEOS.db.models import DurableRecord

_log = logging.getLogger(__name__)
_KIND = "private_quote_pdf_job"
_TTL = timedelta(minutes=15)
_MAX_ACTIVE = 20
_MAX_RECORDS = 80
_MAX_RESULT_BYTES = 32 * 1024 * 1024
_MAX_STORED_BYTES = 96 * 1024 * 1024
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="quote-pdf")
_slots = BoundedSemaphore(5)


def key_for(workspace: str, token: str, export_id: str) -> str:
    tenant = sha256(workspace.encode()).hexdigest()
    session = sha256(token.encode()).hexdigest()
    return f"quote-pdf-job:{tenant}:{session}:{export_id}"


def _cutoff():
    return datetime.now(timezone.utc) - _TTL


def _serialize_writes(session):
    # Serialize this small bookkeeping transaction, never the actual render.
    # SQLite reserves a write transaction in the DELETE/insertion below.
    if session.bind.dialect.name == "postgresql":
        from sqlalchemy import text
        session.execute(text("SELECT pg_advisory_xact_lock(74903182632214)"))


def _reserve(key, fingerprint):
    from sqlalchemy import delete, func, select
    from WEOS.db.durable_store import insert_json_if_missing

    if not init_db().get("ok"):
        raise ConnectionError("Private export storage unavailable")
    rec = DurableRecord
    workspace = key.rsplit(":", 2)[0] + ":%"
    with session_scope() as db:
        _serialize_writes(db)
        db.execute(delete(rec).where(rec.kind == _KIND, rec.updated_at <= _cutoff()))
        found = db.scalar(select(rec.payload).where(rec.key == key, rec.kind == _KIND))
        if found:
            if found.get("fingerprint") != fingerprint:
                raise HTTPException(409, "These export details changed. Start a new PDF.")
            return False
        pending = (rec.kind == _KIND, rec.payload["state"].as_string() == "pending")
        if db.scalar(select(func.count()).select_from(rec).where(*pending, rec.key.like(workspace))) >= 2:
            raise HTTPException(429, "Two PDFs are already being prepared for this workspace. Wait a moment and retry.")
        if db.scalar(select(func.count()).select_from(rec).where(*pending)) >= _MAX_ACTIVE:
            raise HTTPException(503, "PDF export is busy. Try again in a moment.")
        count = db.scalar(select(func.count()).select_from(rec).where(rec.kind == _KIND))
        if count >= _MAX_RECORDS:
            oldest = db.scalar(select(rec.key).where(rec.kind == _KIND, rec.payload["state"].as_string() != "pending")
                               .order_by(rec.updated_at).limit(1))
            if oldest:
                db.execute(delete(rec).where(rec.key == oldest))
            else:
                raise HTTPException(503, "PDF export is busy. Try again in a moment.")
        insert_json_if_missing(db, key, _KIND, {"state":"pending", "fingerprint":fingerprint})
        return True


def _finish(key, fingerprint, pdf, headers, error):
    from sqlalchemy import delete, func, select

    rec = DurableRecord
    with session_scope() as db:
        _serialize_writes(db)
        if db.bind.dialect.name == "sqlite":
            db.execute(delete(rec).where(rec.kind == _KIND, rec.updated_at <= _cutoff()))
        row = db.scalar(select(rec).where(rec.key == key, rec.kind == _KIND, rec.updated_at > _cutoff()).with_for_update())
        if not row or row.payload.get("fingerprint") != fingerprint:
            return
        if pdf:
            allocated = db.scalar(select(func.sum(func.length(rec.blob))).where(rec.kind == _KIND)) or 0
            if allocated + len(pdf) > _MAX_STORED_BYTES:
                stored = db.execute(select(rec.key, func.length(rec.blob)).where(rec.kind == _KIND, rec.blob.is_not(None))
                                    .order_by(rec.updated_at)).all()
                for old, size in stored:
                    db.execute(delete(rec).where(rec.key == old))
                    allocated -= size or 0
                    if allocated + len(pdf) <= _MAX_STORED_BYTES:
                        break
        row.blob = pdf
        row.payload = {"state":"failed" if error else "ready", "fingerprint":fingerprint,
                       "headers": headers, "error": error}
        row.updated_at = datetime.now(timezone.utc)


def _render(key, fingerprint, render: Callable[[], Response]) -> None:
    pdf = headers = error = None
    try:
        response = render()
        if response.status_code != 200 or not response.body.startswith(b"%PDF-"):
            raise RuntimeError("Invalid quote PDF response")
        if len(response.body) > _MAX_RESULT_BYTES:
            raise HTTPException(413, "This PDF is too large for background download. Try the direct export.")
        pdf = response.body
        headers = dict(response.headers)
    except HTTPException as exc:
        error = (exc.status_code, str(exc.detail))
    except Exception:
        _log.exception("Queued customer PDF failed")
        error = (500, "The PDF could not be prepared. Your quote has not changed.")
    try:
        _finish(key, fingerprint, pdf, headers, error)
    except Exception:
        _log.exception("Could not publish queued PDF result")
    finally:
        _slots.release()


def enqueue(key: str, fingerprint: str, render: Callable[[], Response]) -> None:
    if not _slots.acquire(blocking=False):
        raise HTTPException(503, "PDF export is busy. Try again in a moment.")
    submitted = False
    try:
        if _reserve(key, fingerprint):
            # Preserve this authenticated tenant's catalogue context in the worker.
            ctx = copy_context()
            _executor.submit(ctx.run, _render, key, fingerprint, render)
            submitted = True
    except HTTPException:
        raise
    except Exception as exc:
        _log.exception("Could not start private PDF export")
        raise HTTPException(503, "PDF storage is temporarily unavailable. Retry shortly.") from exc
    finally:
        if not submitted:
            _slots.release()


def result(key: str) -> Response:
    from sqlalchemy import select

    rec = DurableRecord
    try:
        with session_scope() as db:
            meta = db.scalar(select(rec.payload).where(rec.key == key, rec.kind == _KIND, rec.updated_at > _cutoff()))
            if not meta:
                raise HTTPException(404, "This export expired or is no longer available.")
            if meta["state"] == "failed":
                raise HTTPException(*meta["error"])
            if meta["state"] == "ready":
                pdf = db.scalar(select(rec.blob).where(rec.key == key, rec.kind == _KIND))
                if pdf is None:
                    raise HTTPException(404, "This export expired or is no longer available.")
                return Response(pdf, media_type="application/pdf", headers=meta["headers"])
    except HTTPException:
        raise
    except Exception as exc:
        _log.exception("Could not read private PDF job")
        raise HTTPException(503, "PDF storage is temporarily unavailable.") from exc
    return JSONResponse({"status":"pending"}, status_code=202,
                        headers={"Cache-Control":"private, no-store", "Retry-After":"2"})
