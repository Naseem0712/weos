"""Owner-only workspace sign-in and quote activity, without device tracking."""
from datetime import datetime, timedelta, timezone

_KIND = "platform_vendor_activity"
_PREFIX = "cutlist:vendor-activity:"
_IST = timezone(timedelta(hours=5, minutes=30))


def record(gst: str, action: str, *, now: datetime | None = None) -> None:
    from WEOS.db.durable_store import mutate_json
    from WEOS.factory.company_store import is_independent_workspace
    from WEOS.factory.platform_usage import GST, owner_gst

    if not owner_gst() or not (GST.fullmatch(gst) or is_independent_workspace(gst)):
        return
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    day = now.astimezone(_IST).date().isoformat()

    def edit(old, _session):
        row = dict(old or {})
        if action == "login":
            row["lastLoginAt"] = max(stamp, row.get("lastLoginAt") or "")
            return row
        if action != "work":
            raise ValueError("Unknown activity.")
        previous = row.get("lastActivityAt")
        if previous and previous >= stamp:
            return row
        count = 0 if row.get("activityDate") != day else int(row.get("activeSeconds") or 0)
        if previous and row.get("activityDate") == day:
            gap = (now - datetime.fromisoformat(previous)).total_seconds()
            if gap <= 120:  # do not count idle gaps as time worked
                count += max(0, int(gap))
        row.update(lastActivityAt=stamp, activityDate=day, activeSeconds=count)
        return row

    mutate_json(_PREFIX + gst, _KIND, edit, create=True)


def summaries(keys: list[str], *, now: datetime | None = None) -> dict[str, dict]:
    from sqlalchemy import select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord as Record

    if not keys:
        return {}
    today = (now or datetime.now(timezone.utc)).astimezone(_IST).date().isoformat()
    with session_scope() as s:
        rows = s.execute(select(Record.key, Record.payload).where(
            Record.kind == _KIND, Record.key.in_([_PREFIX + key for key in keys]),
        )).all()
    return {key[len(_PREFIX):]: {"lastLoginAt": payload.get("lastLoginAt"),
                                "lastActivityAt": payload.get("lastActivityAt"),
                                "estimatedActiveMinutes": int(payload.get("activeSeconds") or 0) // 60
                                  if payload.get("activityDate") == today else None}
            for key, payload in rows if isinstance(payload, dict)}
