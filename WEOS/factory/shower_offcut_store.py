"""Measured shower offcuts. No estimate writes or cross-company inventory."""
from math import isfinite
from hashlib import sha256


def stock_identity(member):
    if not member.get("offcutEligible") or not member.get("cutVerified"):
        return ""
    identity = [str(member.get(k) or "").strip().casefold()
                for k in ("key", "name", "colour", "origin")]
    return sha256("|".join(identity).encode()).hexdigest()


def _key(company):
    return "shower-offcuts:" + str(company)


def load(company, project, revision):
    from WEOS.db.durable_store import get_json
    data = get_json(_key(company), strict=True) or {}
    return [row for row in data.get("items", []) if row["sourceProject"] != project and (
        not row.get("usedProject") or (row["usedProject"] == project and row.get("usedRevision") == revision))]


def mutate(company, project, revision, action, *, piece=None, used_ids=()):
    from sqlalchemy import select
    from WEOS.db.engine import session_scope, init_db
    from WEOS.db.models import DurableRecord
    if not init_db().get("ok"):
        raise ConnectionError("Workspace stock storage unavailable.")
    with session_scope() as session:
        entry = session.scalar(select(DurableRecord).where(DurableRecord.key == _key(company)).with_for_update())
        rows = list((entry.payload or {}).get("items", [])) if entry else []
        if action == "record":
            if not piece or (not isfinite(piece["lengthMm"])) or not 0 < piece["lengthMm"] < 3000:
                raise ValueError("Enter a measured offcut below the 3,000 mm stock length.")
            current = next((r for r in rows if r["id"] == piece["id"]), None)
            if current:
                if all(current.get(k) == v for k, v in piece.items()):
                    return
                raise ValueError("This offcut ID already exists in your stock.")
            if len(rows) >= 2000:
                raise ValueError("Stock list is full. Archive old pieces before adding more.")
            rows.append(piece)
        else:
            by_id = {r["id"]:r for r in rows}
            if not used_ids or len(used_ids) != len(set(used_ids)):
                raise ValueError("No valid offcuts selected.")
            for key in used_ids:
                r = by_id.get(key)
                if not r or r["sourceProject"] == project or (r.get("usedProject") and
                   (r["usedProject"], r.get("usedRevision")) != (project,revision)):
                    raise ValueError("An offcut is no longer available. Reload the workshop report.")
            for key in used_ids:
                by_id[key] = {**by_id[key], "usedProject":project,"usedRevision":revision}
            rows = list(by_id.values())
        if entry:
            entry.payload = {"items": rows}
        else:
            session.add(DurableRecord(key=_key(company),kind="shower_offcuts",payload={"items": rows}))
        session.flush()
