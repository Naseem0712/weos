"""Owner-only workspace activity. Store timestamps and aggregate usage, never inputs."""
from datetime import datetime, timedelta, timezone

_KIND = "platform_vendor_activity"
_PREFIX = "cutlist:vendor-activity:"
_IST = timezone(timedelta(hours=5, minutes=30))
_WINDOW = 45
_REGULAR_DAYS = 5
_ESTABLISHED_DAYS = 40
_ESTABLISHED_MINUTES = 30 * 60
_DAY_MINUTES = 24 * 60
_OUTPUTS = {"quoteSaves", "quotePdfs"}
_DEVICE_TYPES = ("phone", "tablet", "computer", "other")
_DEVICE_MODES = ("browser", "installed")


def output_kind(method: str, path: str) -> str | None:
    from re import fullmatch
    if (method == "POST" and path == "/api/projects") or (
        method == "PUT" and fullmatch(r"/api/projects/[^/]+", path)
    ):
        return "quoteSaves"
    if (method == "POST" and path == "/api/quote/cart-pdf/customer") or (
        method in {"GET", "POST"} and fullmatch(r"/api/projects/[^/]+/customer-pdf", path)
    ) or (method == "GET" and fullmatch(r"/api/projects/[^/]+/pdf/customer", path)):
        return "quotePdfs"
    return None


def record(gst: str, action: str, *, now: datetime | None = None, output: str | None = None,
           device: str | None = None, installed: bool = False) -> None:
    from WEOS.db.durable_store import mutate_json
    from WEOS.factory.company_store import is_independent_workspace
    from WEOS.factory.platform_usage import GST, owner_gst

    owner = owner_gst()
    if not owner or not (GST.fullmatch(gst) or is_independent_workspace(gst)):
        return
    if action not in {"login", "launch", "work", "interaction"} or (output and (action != "work" or output not in _OUTPUTS)):
        raise ValueError("Unknown activity.")
    device = device if device in _DEVICE_TYPES else None
    if action == "launch" and device is None:
        return
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = now.isoformat()
    local = now.astimezone(_IST)
    day = local.date().isoformat()
    earliest = (local.date() - timedelta(days=_WINDOW - 1)).isoformat()
    minute_bit = 1 << (local.hour * 60 + local.minute)

    def edit(old, _session):
        row = dict(old or {})
        if action in {"launch", "login"}:
            if device:
                # Store only the eight possible device/mode pairs: no UA, IP,
                # device identifiers, browser history or geographic information.
                used = dict(row.get("devicesSeen") or {})
                mode = "installed" if installed else "browser"
                used[device + ":" + mode] = True
                row["devicesSeen"] = used
            if action == "login":
                row["lastLoginAt"] = max(stamp, row.get("lastLoginAt") or "")
            return row
        if action == "work":
            previous = row.get("lastActivityAt")
            if not previous or stamp > previous:
                count = int(row.get("activeSeconds") or 0) if row.get("activityDate") == day else 0
                if previous and row.get("activityDate") == day:
                    gap = (now - datetime.fromisoformat(previous)).total_seconds()
                    if 0 < gap <= 120:
                        count += int(gap)
                row.update(lastActivityAt=stamp, activityDate=day, activeSeconds=count)
        row["lastUseAt"] = max(stamp, row.get("lastUseAt") or "")
        days = {d: v for d, v in (row.get("days") or {}).items() if d >= earliest}
        entry = dict(days.get(day) or {})
        # Dedup a workspace across refreshes, users, tabs, devices and workers.
        # One observed minute is one coarse time bucket, not a measured session duration.
        entry["observed"] = format(int(entry.get("observed") or "0", 16) | minute_bit, "x")
        if action == "work":
            entry["work"] = True
        if output:
            entry[output] = int(entry.get(output) or 0) + 1
        days[day] = entry
        row["days"] = days
        return row

    mutate_json(_PREFIX + gst, _KIND, edit, create=True)


def _summary(payload: dict, today) -> dict:
    def minutes(row):
        return min(_DAY_MINUTES, int(row.get("observed") or "0", 16).bit_count())

    earliest = (today - timedelta(days=_WINDOW - 1)).isoformat()
    date_key = today.isoformat()
    days = {d: v for d, v in (payload.get("days") or {}).items() if earliest <= d <= date_key}
    current = days.get(date_key) or {}
    # A brief visit is shown in the estimate, but only 3 observed minutes or a
    # successful quote/workshop action qualifies as a work day.
    active = {d for d, row in days.items() if row.get("work") or minutes(row) >= 3}
    latest = today if date_key in active else today - timedelta(days=1)
    streak = 0
    while latest.isoformat() in active:
        streak += 1
        latest -= timedelta(days=1)
    total_minutes = sum(minutes(v) for v in days.values())
    established = len(active) >= _ESTABLISHED_DAYS and total_minutes >= _ESTABLISHED_MINUTES
    stage = ("Established" if established else "Regular" if streak >= _REGULAR_DAYS
             else "Getting started" if days else "Not enough data")
    used = payload.get("devicesSeen") or {}
    devices = [{"type": kind, "mode": mode} for kind in _DEVICE_TYPES for mode in _DEVICE_MODES
               if used.get(kind + ":" + mode) is True]
    legacy_today = (int(payload.get("activeSeconds") or 0) // 60
                    if payload.get("activityDate") == date_key else None)
    return {
        "devices": devices,
        "lastLoginAt": payload.get("lastLoginAt"),
        "lastActivityAt": payload.get("lastActivityAt"),
        "lastUseAt": max(payload.get("lastUseAt") or "", payload.get("lastActivityAt") or "") or None,
        "estimatedActiveMinutes": legacy_today,
        "observedActiveMinutesToday": minutes(current) if current else None,
        "activeDays45": len(active),
        "activeMinutes45": total_minutes,
        "currentStreakDays": streak,
        "engagementStage": stage,
        "trackingStarted": bool(days),
        "quoteSavesToday": int(current.get("quoteSaves") or 0),
        "quotePdfsToday": int(current.get("quotePdfs") or 0),
    }


def summaries(keys: list[str], *, now: datetime | None = None) -> dict[str, dict]:
    from sqlalchemy import select
    from WEOS.db.engine import session_scope
    from WEOS.db.models import DurableRecord as Record

    if not keys:
        return {}
    today = (now or datetime.now(timezone.utc)).astimezone(_IST).date()
    with session_scope() as s:
        rows = s.execute(select(Record.key, Record.payload).where(
            Record.kind == _KIND, Record.key.in_([_PREFIX + key for key in keys]),
        )).all()
    return {key[len(_PREFIX):]: _summary(payload, today)
            for key, payload in rows if isinstance(payload, dict)}
