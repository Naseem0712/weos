"""Durable JSON/blob mirror — survives Railway redeploys.

Company setup, customer profiles, and project documents historically lived under
``data_dir()`` / ``projects_dir()``. Those paths are ephemeral on Railway, so
saves looked successful until the next refresh/redeploy wiped the container.

This module is the write-through / rehydrate layer (same idea as
``product_store``): DB is source of truth when available; filesystem is a cache.
"""

from __future__ import annotations

import logging
from typing import Any

from WEOS.db.engine import db_available, init_db, session_scope

_log = logging.getLogger("weos.durable_store")


def db_ready() -> bool:
    try:
        return bool(db_available())
    except Exception:
        return False


def put_json(key: str, kind: str, payload: dict[str, Any] | list[Any] | None) -> bool:
    """Upsert a JSON payload under ``key``. Returns False if DB unavailable."""
    if not (key or "").strip() or not init_db().get("ok"):
        return False
    from sqlalchemy import select

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            row = s.execute(
                select(DurableRecord).where(DurableRecord.key == key)
            ).scalar_one_or_none()
            if row is None:
                row = DurableRecord(key=key)
                s.add(row)
            row.kind = kind or "json"
            row.payload = payload
        return True
    except Exception:
        _log.exception("durable put_json failed for %s", key)
        return False


def get_json(key: str, *, strict: bool = False) -> dict[str, Any] | list[Any] | None:
    if not (key or "").strip():
        return None
    if not init_db().get("ok"):
        if strict:
            raise ConnectionError("Workspace storage unavailable")
        return None
    from sqlalchemy import select

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            row = s.execute(
                select(DurableRecord).where(DurableRecord.key == key)
            ).scalar_one_or_none()
            if row is None:
                return None
            return row.payload
    except Exception:
        _log.exception("durable get_json failed for %s", key)
        if strict:
            raise
        return None


def get_json_many(keys: list[str]) -> dict[str, Any] | None:
    """Load a bounded set of exact keys using one checkout and query.

    None means storage was unavailable; {} means the query succeeded but no
    matching record exists. Callers must not treat those cases as equivalent.
    """
    clean = list(dict.fromkeys(key for key in keys if key and key.strip()))
    if not clean:
        return {}
    if len(clean) > 32:
        raise ValueError("Too many durable keys for a bounded read")
    if not init_db().get("ok"):
        return None

    from sqlalchemy import select
    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as session:
            rows = session.execute(
                select(DurableRecord.key, DurableRecord.payload).where(DurableRecord.key.in_(clean))
            ).all()
            return {key: payload for key, payload in rows}
    except Exception:
        _log.exception("durable get_json_many failed")
        return None


def put_blob(
    key: str,
    *,
    kind: str = "blob",
    raw: bytes,
    content_type: str | None = None,
    filename: str | None = None,
    payload: dict[str, Any] | None = None,
) -> bool:
    if not (key or "").strip() or not init_db().get("ok"):
        return False
    from sqlalchemy import select

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            row = s.execute(
                select(DurableRecord).where(DurableRecord.key == key)
            ).scalar_one_or_none()
            if row is None:
                row = DurableRecord(key=key)
                s.add(row)
            row.kind = kind or "blob"
            row.blob = raw
            row.blob_content_type = content_type
            row.blob_filename = filename
            if payload is not None:
                row.payload = payload
        return True
    except Exception:
        _log.exception("durable put_blob failed for %s", key)
        return False


def get_blob(key: str) -> tuple[bytes | None, str | None, str | None]:
    """Return ``(bytes, content_type, filename)`` or ``(None, None, None)``."""
    if not (key or "").strip() or not init_db().get("ok"):
        return None, None, None
    from sqlalchemy import select

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            row = s.execute(
                select(DurableRecord).where(DurableRecord.key == key)
            ).scalar_one_or_none()
            if row is None or row.blob is None:
                return None, None, None
            return bytes(row.blob), row.blob_content_type, row.blob_filename
    except Exception:
        _log.exception("durable get_blob failed for %s", key)
        return None, None, None


def delete_key(key: str) -> bool:
    if not (key or "").strip() or not init_db().get("ok"):
        return False
    from sqlalchemy import delete

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            s.execute(delete(DurableRecord).where(DurableRecord.key == key))
        return True
    except Exception:
        _log.exception("durable delete failed for %s", key)
        return False


def list_keys(kind: str | None = None, *, prefix: str | None = None) -> list[str]:
    if not init_db().get("ok"):
        return []
    from sqlalchemy import select

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            q = select(DurableRecord.key)
            if kind:
                q = q.where(DurableRecord.kind == kind)
            if prefix:
                q = q.where(DurableRecord.key.like(prefix + "%"))
            return [str(r[0]) for r in s.execute(q).all()]
    except Exception:
        _log.exception("durable list_keys failed")
        return []


def list_payloads(kind: str | None = None, *, prefix: str | None = None, strict: bool = False) -> list[dict[str, Any]]:
    """Return ``[{key, kind, payload, updatedAt}, ...]``."""
    if not init_db().get("ok"):
        if strict:
            raise ConnectionError("Workspace storage unavailable")
        return []
    from sqlalchemy import select

    from WEOS.db.models import DurableRecord

    try:
        with session_scope() as s:
            q = select(DurableRecord)
            if kind:
                q = q.where(DurableRecord.kind == kind)
            if prefix:
                q = q.where(DurableRecord.key.like(prefix + "%"))
            rows = s.execute(q).scalars().all()
            return [
                {
                    "key": r.key,
                    "kind": r.kind,
                    "payload": r.payload,
                    "updatedAt": r.to_dict().get("updatedAt"),
                }
                for r in rows
            ]
    except Exception:
        _log.exception("durable list_payloads failed")
        if strict:
            raise
        return []


def insert_json_if_missing(session, key: str, kind: str, payload) -> None:
    """Concurrent-safe insert, also acquiring the SQLite write lock."""
    from WEOS.db.models import DurableRecord

    if session.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif session.bind.dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise RuntimeError("Unsupported workspace database")
    session.execute(insert(DurableRecord).values(key=key, kind=kind, payload=payload)
                    .on_conflict_do_nothing(index_elements=[DurableRecord.key]))


def mutate_json(key: str, kind: str, edit, *, create: bool = False):
    """Apply a transactional edit to the latest JSON, not a caller's snapshot."""
    from sqlalchemy import select
    from WEOS.db.models import DurableRecord

    if not init_db().get("ok"):
        raise RuntimeError("Workspace database is unavailable")
    with session_scope() as session:
        # On SQLite, SELECT FOR UPDATE is not supported. Inserting (including on
        # conflict) before selecting starts a write transaction and serializes edits.
        if create or session.bind.dialect.name == "sqlite":
            if create:
                insert_json_if_missing(session, key, kind, None)
            else:
                from sqlalchemy import update
                session.execute(update(DurableRecord).where(DurableRecord.key == key)
                                .values(key=DurableRecord.key))
        row = session.execute(select(DurableRecord).where(DurableRecord.key == key)
                              .with_for_update()).scalar_one_or_none()
        if row is None:
            raise FileNotFoundError("No company workspace")
        row.payload = edit(row.payload, session)
        return row.payload
