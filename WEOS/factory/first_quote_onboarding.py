"""Manual, first-quote and inactivity help for signed-up CutList vendors."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import re

KIND = "cutlist_first_quote_onboarding"
PREFIX = KIND + ":"
WAIT = timedelta(days=7)
SUBJECT = "CutList: Apna pehla quote kaise banaye"
BODY = """Hi {name},

CutList mein apna pehla quote banane ke liye ye steps follow karein. Har step ka app screenshot attached PDF mein hai.

Sabse pehle apne existing CutList account mein login karein: https://weos.allukraft.com/login
Registered mobile, email ya GSTIN aur apna PIN/password use karein. PIN bhool gaye hain to Forgot PIN / password use karein. Naya account banane ki zaroorat nahi hai.

1. Customer Details: Naya customer add karein ya saved customer select karein. Project Title zaroor likhein.
2. Product design aur size set karein. Quantity aur rate check karke Add to Quote dabayein.
3. Product Canvas kholein. Saare products, quantity aur amounts check karein.
4. Customer Details phir se check karein. Quote jis customer ke liye hai, wahi selected hona chahiye.
5. Save Quote dabayein. Jab Saved dikhe, tab quote account mein save ho gaya hai.
6. Quote PDF kholein, settings check karein aur Generate PDF karke download karein.

How to use CutList (screenshots and walkthroughs): https://weos.allukraft.com/cutlist/guide

CutList Team"""
def copy_for(has_quote, doc):
    name = next((" ".join(str(doc.get(key) or "").split())[:120]
                 for key in ("companyName", "displayName", "name")
                 if str(doc.get(key) or "").strip()), "CutList member")
    message = BODY.format(name=name)
    if has_quote:
        return ("CutList: Apna agla quote banayein",
                message.replace("CutList mein apna pehla quote banane ke liye ye steps follow karein.",
                                "CutList mein wapas aakar agar aap naya quote banana chahte hain, ye steps follow karein.", 1))
    return SUBJECT, message


GUIDE_NAME = "CutList-First-Quote-Guide.pdf"
GUIDE_URL = "/static/learn/" + GUIDE_NAME


def email_for(doc):
    value = str(doc.get("email") or "").strip()
    return value if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value) and len(value) <= 254 else ""


def mail_key(email):
    return PREFIX + sha256(email.casefold().encode("utf-8")).hexdigest()


def _time(value):
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def snapshots(workspaces, emails):
    """Read only activity timestamps, quote existence, and guide send status."""
    from sqlalchemy import func, or_, select
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord as Record
    from WEOS.factory.platform_vendor_activity import summaries

    if not init_db().get("ok"):
        raise RuntimeError("Workspace storage is unavailable")
    with session_scope() as session:
        scope = Record.payload["companyGst"].as_string()
        quoted = dict(session.execute(select(
            scope, func.max(Record.payload["updatedAt"].as_string())
        ).where(
            Record.kind.in_(("project", "project_archived")),
            scope.in_(set(workspaces)),
            or_(*(Record.payload[key][0].as_string().is_not(None)
                  for key in ("lines", "packageQuotes", "quoteVersions")),
                Record.payload["approvedAt"].as_string().is_not(None)),
        ).group_by(scope)).all())
        statuses = {key: value for key, value in session.execute(
            select(Record.key, Record.payload).where(
                Record.kind == KIND, Record.key.in_({mail_key(email) for email in emails if email})
            )
        ) if isinstance(value, dict)}
    return quoted, summaries(workspaces), statuses


def eligibility(rows, *, now=None):
    now = now or datetime.now(timezone.utc)
    quoted, usage, statuses = snapshots([key for key, _ in rows], [email for _, email in rows])
    result = {}
    for key, email in rows:
        activity = usage.get(key) or {}
        latest = max(filter(None, map(_time, (
            activity.get("lastUseAt"), activity.get("lastActivityAt"), quoted.get(key)
        ))), default=None)
        if not email or (latest and now - latest < WAIT):
            continue
        # Legacy records with invalid timestamps are not a proven inactive account.
        if not latest and key in quoted:
            continue
        record = statuses.get(mail_key(email)) or {}
        attempt = _time(record.get("attemptAt"))
        finished = _time(record.get("lastSentAt"))
        cooldown = max(filter(None, (attempt, finished)), default=None)
        next_send = cooldown + WAIT if cooldown else None
        result[key] = {
            "kind": "inactive" if latest else "new",
            "hasQuote": key in quoted,
            "lastUseAt": latest.isoformat() if latest else None,
            "lastSentAt": finished.isoformat() if finished else None,
            "lastAttemptAt": attempt.isoformat() if attempt else None,
            "nextSendAt": next_send.isoformat() if next_send else None,
            "status": record.get("status"),
            "canSend": next_send is None or now >= next_send,
            "recipient": mail_key(email)[len(PREFIX):],
        }
    return result


def reserve(owner, target, email, *, now=None):
    """Durable per-address cooldown; racing requests cannot send twice."""
    from WEOS.db.durable_store import mutate_json

    now = now or datetime.now(timezone.utc)

    def edit(previous, _session):
        previous = previous or {}
        stamps = [_time(previous.get(k)) for k in ("attemptAt", "lastSentAt")]
        if any(t and now < t + WAIT for t in stamps):
            raise ValueError("Wait seven days before sending another reminder to this email.")
        return {**previous, "owner": owner, "target": target, "status": "pending",
                "attemptAt": now.isoformat()}

    mutate_json(mail_key(email), KIND, edit, create=True)


def finish(email, accepted):
    from WEOS.db.durable_store import mutate_json

    def edit(row, _session):
        stamp = datetime.now(timezone.utc).isoformat()
        return {**row, "status": "sent" if accepted else "unconfirmed",
                "finishedAt": stamp, **({"lastSentAt": stamp} if accepted else {})}

    mutate_json(mail_key(email), KIND, edit)


def guide_bytes(website: Path):
    raw = (website / "learn" / GUIDE_NAME).read_bytes()
    if len(raw) > 4_000_000 or not raw.startswith(b"%PDF-"):
        raise ValueError("Guide attachment is invalid")
    return raw
