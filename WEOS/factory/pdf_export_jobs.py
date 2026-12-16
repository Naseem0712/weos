"""Short-lived private quote-export jobs. No output is saved to the quote."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from time import monotonic
from typing import Callable

from fastapi import HTTPException
from starlette.responses import Response

_TTL = 15 * 60
_MAX_JOBS = 20
_MAX_BYTES = 64 * 1024 * 1024
_per_workspace = 2
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="quote-pdf")
_lock = Lock()


@dataclass
class _Job:
    fingerprint: str
    state: str = "queued"
    completed: float = 0
    pdf: bytes | None = None
    headers: dict[str, str] | None = None
    error: tuple[int, str] | None = None


_jobs: dict[tuple[str, bytes, str], _Job] = {}


def key_for(workspace: str, token: str, export_id: str) -> tuple[str, bytes, str]:
    return workspace, sha256(token.encode()).digest(), export_id


def _prune() -> None:
    now = monotonic()
    for key, job in list(_jobs.items()):
        if job.completed and now - job.completed >= _TTL:
            del _jobs[key]


def _render(job: _Job, render: Callable[[], Response]) -> None:
    with _lock:
        job.state = "rendering"
    pdf = headers = error = None
    try:
        response = render()
        pdf = response.body
        if response.status_code != 200 or not pdf.startswith(b"%PDF-"):
            raise RuntimeError("Invalid quote PDF response")
        headers = dict(response.headers)
    except HTTPException as exc:
        error = (exc.status_code, str(exc.detail))
    except Exception:
        from logging import getLogger
        getLogger(__name__).exception("Queued customer PDF failed")
        error = (500, "The PDF could not be prepared. Your quote has not changed.")
    with _lock:
        if error:
            pdf = headers = None
        if pdf and len(pdf) > _MAX_BYTES:
            pdf = headers = None
            error = (413, "This PDF is too large for background download. Try the direct export.")
        used = sum(len(other.pdf or b"") for other in _jobs.values())
        if pdf and used + len(pdf) > _MAX_BYTES:
            for key, other in sorted(_jobs.items(), key=lambda entry: entry[1].completed):
                if not other.pdf or other is job:
                    continue
                used -= len(other.pdf)
                del _jobs[key]
                if used + len(pdf) <= _MAX_BYTES:
                    break
        job.pdf, job.headers, job.error = pdf, headers, error
        job.state = "failed" if error else "ready"
        job.completed = monotonic()


def enqueue(key: tuple[str, bytes, str], fingerprint: str, render: Callable[[], Response]) -> None:
    with _lock:
        _prune()
        found = _jobs.get(key)
        if found:
            if found.fingerprint != fingerprint:
                raise HTTPException(409, "These export details changed. Start a new PDF.")
            return
        active = sum(not j.completed for k, j in _jobs.items() if k[0] == key[0])
        if active >= _per_workspace:
            raise HTTPException(429, "Two PDFs are already being prepared for this workspace. Wait a moment and retry.")
        if len(_jobs) >= _MAX_JOBS:
            oldest_done = min((k for k in _jobs if _jobs[k].completed),
                              key=lambda k: _jobs[k].completed, default=None)
            if oldest_done is None:
                raise HTTPException(503, "PDF export is busy. Try again in a moment.")
            del _jobs[oldest_done]
        job = _jobs[key] = _Job(fingerprint)
        # Authorization has already bound the tenant to this request. Preserve
        # that ContextVar in the worker without copying it between customers.
        ctx = copy_context()
        _executor.submit(ctx.run, _render, job, render)


def result(key: tuple[str, bytes, str]) -> Response:
    from starlette.responses import JSONResponse

    with _lock:
        _prune()
        job = _jobs.get(key)
        if not job:
            raise HTTPException(404, "This export expired or is no longer available. Retry to start a new PDF.")
        if job.error:
            raise HTTPException(*job.error)
        if job.pdf is not None:
            return Response(job.pdf, media_type="application/pdf", headers=job.headers)
        return JSONResponse({"status": job.state}, status_code=202,
                            headers={"Cache-Control": "private, no-store", "Retry-After": "2"})
