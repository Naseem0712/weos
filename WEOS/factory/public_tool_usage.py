"""Anonymous public tool statistics: bounded daily counters, not request logs."""
from __future__ import annotations

import logging
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic

from WEOS.factory.platform_usage import IST

RETENTION_DAYS = 30
FLUSH_SECONDS = 30
MAX_BUCKETS = 5000
TOOLS = frozenset({"get_products", "get_configurations", "calculate_estimate",
                   "validate_configuration", "compare_products", "marketing_preview", "unknown", "transport"})
PRODUCTS = frozenset({"c40", "c50", "s25", "domal27", "s29", "gulf35", "minimal",
                      "telescopic", "shower16x45", "shower_frameless", "folding", "glass_partition",
                      "railing", "staircase", "aluminium_louver", "iron_gate", "iron_grill",
                      "cladding", "pergola", "skylight", "ventilator", "all"})
OUTCOMES = frozenset({"success", "hold", "error", "rejected", "rate_limited"})
SCOPE = ContextVar("public_tool_usage_scope", default=None)
_log = logging.getLogger(__name__)
_lock = Lock()
_flush_lock = Lock()
_pending = {}
_pruned_day = None


def day(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(IST).date().isoformat()


def cutoff(today):
    return (datetime.fromisoformat(today).date() - timedelta(days=RETENTION_DAYS - 1)).isoformat()


def record(channel, level, tool, product, outcome, elapsed, *, now=None):
    """Only fixed labels, a date and aggregate integer counters enter telemetry."""
    if channel not in ("mcp", "rest") or level not in ("transport", "tool", "product"):
        return
    if tool not in TOOLS or product not in PRODUCTS or outcome not in OUTCOMES:
        return
    key = (day(now), channel, level, tool, product, outcome)
    ms = min(300_000, max(0, round(elapsed * 1000)))
    with _lock:
        if key not in _pending and len(_pending) >= MAX_BUCKETS:
            return
        count, total = _pending.get(key, (0, 0))
        _pending[key] = (count + 1, total + ms)


def result_outcome(result):
    if isinstance(result, tuple) and len(result) == 2:
        result = result[1]
    if not isinstance(result, dict):
        return "success"
    if isinstance(result.get("results"), list):
        statuses = [result_outcome(item) for item in result["results"]]
        return "error" if "error" in statuses else "hold" if "hold" in statuses else "success"
    if result.get("status") == "HOLD":
        return "error" if result.get("reason") in ("Public estimate unavailable. Request review.", "native_engine_error") else "hold"
    return "success"


def product_result(product, outcome, started):
    scope = SCOPE.get()
    if scope and product in PRODUCTS and product != "all":
        record(scope[0], "product", scope[1], product, outcome, monotonic() - started)


def _persist(rows, today, *, prune):
    from sqlalchemy import delete
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolDaily as M

    if not init_db().get("ok"):
        raise RuntimeError("Usage database unavailable")
    earliest = cutoff(today)
    with session_scope() as s:
        dialect = s.get_bind().dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError("Unsupported usage database")
        if prune:
            s.execute(delete(M).where(M.date < earliest))
        # Sort locking order across workers and bound each SQL statement.
        values = [dict(date=k[0], channel=k[1], level=k[2], tool=k[3], product=k[4],
                       outcome=k[5], count=v[0], elapsed_ms=v[1])
                  for k, v in sorted(rows.items()) if earliest <= k[0] <= today]
        for offset in range(0, len(values), 100):
            query = insert(M).values(values[offset:offset + 100])
            s.execute(query.on_conflict_do_update(
                index_elements=["date", "channel", "level", "tool", "product", "outcome"],
                set_={"count": M.count + query.excluded.count,
                      "elapsed_ms": M.elapsed_ms + query.excluded.elapsed_ms}))


def flush(*, now=None):
    """Best-effort bulk flush. No database I/O occurs on a public request."""
    global _pruned_day
    if not _flush_lock.acquire(blocking=False):
        return
    try:
        today = day(now)
        with _lock:
            rows = dict(_pending)
            _pending.clear()
        if not rows and _pruned_day == today:
            return
        try:
            _persist(rows, today, prune=_pruned_day != today)
            _pruned_day = today
        except Exception:
            # Never emit exception payloads or any request data to telemetry logs.
            _log.warning("Public tool daily aggregate flush unavailable.")
            earliest = cutoff(today)
            with _lock:
                for key, (count, total) in rows.items():
                    if key[0] < earliest or (key not in _pending and len(_pending) >= MAX_BUCKETS):
                        continue
                    a, b = _pending.get(key, (0, 0))
                    _pending[key] = (a + count, b + total)
    finally:
        _flush_lock.release()


def summary(*, now=None, days=30):
    from sqlalchemy import select
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import PublicToolDaily as M
    if not init_db().get("ok"):
        raise RuntimeError("Usage database unavailable")
    today = day(now)
    days = max(1, min(RETENTION_DAYS, days))
    start = (datetime.fromisoformat(today).date() - timedelta(days=days - 1)).isoformat()
    with session_scope() as s:
        rows = list(s.scalars(select(M).where(M.date >= start, M.date <= today)
                              .order_by(M.date.desc(), M.channel, M.level, M.tool, M.product, M.outcome)))
        data = [dict(date=r.date, channel=r.channel, level=r.level, tool=r.tool,
                     product=r.product, outcome=r.outcome, calls=r.count,
                     averageMs=round(r.elapsed_ms / r.count) if r.count else None) for r in rows]
    return {"timezone": "Asia/Kolkata", "retentionDays": RETENTION_DAYS, "days": days,
            "startDate": start, "endDate": today, "flushIntervalSeconds": FLUSH_SECONDS,
            "unit": "calls, not unique users", "mode": "best effort; unflushed counts can be lost on abrupt restart",
            "scope": "public MCP and REST v1 only", "rows": data}
