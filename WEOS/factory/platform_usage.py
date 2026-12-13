"""CutList owner-only activity. Counts workspaces, never requests or visitors."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import logging
import os
import re
from threading import Lock

IST = timezone(timedelta(hours=5, minutes=30))
PREFIX = "cutlist:usage:day:"
KIND = "platform_workspace_day"
MARKER = "cutlist:usage:tracking-start"
THRESHOLD = 1000
GST = re.compile(r"^[A-Z0-9]{15}$")
PROJECT = r"/api/projects/[^/]+"
_LOG = logging.getLogger("uvicorn.error")
_SEEN: set[str] = set()
_SEEN_DAY = ""
_LOCK = Lock()


def _day(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()


def owner_gst() -> str:
    g = os.environ.get("WEOS_PLATFORM_OWNER_GST", "").strip().upper()
    return g if GST.fullmatch(g) else ""


def is_meaningful_use(method: str, path: str) -> bool:
    if method == "POST" and path in {
        "/api/projects", "/api/quote/cart-pdf/customer", "/api/quote/cart-pdf/factory",
        "/api/quote/materials-list",
    }:
        return True
    if method == "PUT" and re.fullmatch(PROJECT + r"(?:/fabrication/design)?", path):
        return True
    return bool(method in {"GET", "POST"} and re.fullmatch(
        PROJECT + r"/(?:customer-pdf|factory-pdf|workshop/(?:order|cuts))", path))


def _insert(s, model, **values) -> bool:
    engine = s.get_bind().dialect.name
    if engine == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif engine == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise RuntimeError("Unsupported usage database")
    query = insert(model).values(**values).on_conflict_do_nothing(index_elements=["key"])
    return s.execute(query).rowcount == 1


def record_workspace_day(gst: str, *, now=None, threshold: int = THRESHOLD) -> None:
    """Idempotent across tabs, refreshes, workers and deploys."""
    from sqlalchemy import func, select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord as Record

    if not owner_gst() or not GST.fullmatch(gst):
        return
    date = _day(now)
    day = date.isoformat()
    prefix = PREFIX + day + ":"
    key = prefix + gst
    global _SEEN_DAY
    with _LOCK:
        if _SEEN_DAY != day:
            _SEEN.clear()
            _SEEN_DAY = day
        if key in _SEEN:
            return

    reached = False
    with session_scope() as s:
        added = _insert(s, Record, key=key, kind=KIND, payload=None)
        if added:
            _insert(s, Record, key=MARKER, kind="platform_usage_meta", payload={"day": day})
    if added:
        # Count after the activity commits, so simultaneous first events cannot
        # both overlook the workspace that crosses the threshold.
        with session_scope() as s:
            marker_key = "cutlist:usage:milestone:" + day
            milestone = s.execute(select(Record.key).where(Record.key == marker_key)).first()
            if not milestone:
                n = s.scalar(select(func.count()).select_from(Record).where(
                    Record.kind == KIND, Record.key >= prefix,
                    Record.key < PREFIX + (date + timedelta(days=1)).isoformat()))
                if (n or 0) >= threshold:
                    reached = _insert(s, Record, key=marker_key,
                                      kind="platform_usage_meta", payload={"day": day, "count": n})
    if reached:
        _LOG.warning("CUTLIST_USAGE_MILESTONE_1000 IST_DATE=%s", day)
    with _LOCK:
        if _SEEN_DAY == day:
            _SEEN.add(key)


def usage_summary(*, now=None) -> dict:
    from sqlalchemy import func, select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord as Record

    today = _day(now)
    start = today - timedelta(days=29)
    company = "company:gst:"
    bands = Counter()
    by_workspace = {}
    with session_scope() as s:
        marker = s.scalar(select(Record.payload).where(Record.key == MARKER)) or {}
        registered = s.scalar(select(func.count()).select_from(Record).where(
            Record.kind == "company", Record.key.startswith(company))) or 0
        q = select(Record.key).where(Record.kind == KIND, Record.key >= PREFIX + start.isoformat(),
                                    Record.key < PREFIX + (today + timedelta(days=1)).isoformat())
        for key in s.scalars(q):
            day, gst = key[len(PREFIX):].split(":", 1)
            bands[day] += 1
            stats = by_workspace.setdefault(gst, [0, ""])
            stats[0] += 1
            stats[1] = max(stats[1], day)
        leading = sorted(by_workspace, key=lambda gst: (*by_workspace[gst], gst), reverse=True)[:250]
        names = dict(s.execute(select(Record.key, Record.payload["companyName"].as_string()).where(
            Record.kind == "company", Record.key.in_([company + gst for gst in leading]))).all()) if leading else {}
    tracking = marker.get("day")
    days = [(start + timedelta(days=i)).isoformat() for i in range(30)]
    return {
        "timezone": "Asia/Kolkata", "threshold": THRESHOLD, "trackingFrom": tracking,
        "registeredWorkspaces": registered,
        "activeToday": bands[today.isoformat()],
        "activeYesterday": bands[days[-2]] if tracking and days[-2] >= tracking else None,
        "activeLast30Days": len(by_workspace),
        "history": [{"date": day, "active": bands[day] if tracking and day >= tracking else None}
                    for day in days],
        "workspaces": [{"name": names.get(company + gst) or "Unnamed workspace",
                        "ref": "…" + gst[-5:], "activeDays": by_workspace[gst][0],
                        "lastActiveDate": by_workspace[gst][1]} for gst in leading],
    }
