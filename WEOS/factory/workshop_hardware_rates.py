"""Editable workshop rates. Shared DB rows seed once; workspace edits win."""
from functools import lru_cache
import json
from math import isfinite
from pathlib import Path

ID_PREFIX = "hw_workshop_"
DB_PREFIX = "workshop-hardware-default:"
DB_KIND = "workshop_hardware_default"


@lru_cache(maxsize=1)
def _fixtures():
    path = Path(__file__).resolve().parents[1] / "seed_data" / "workshop_hardware_defaults.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {ID_PREFIX + row["key"]: dict(
        {"id": ID_PREFIX + row["key"], "editableRate": True, "status": "active"},
        **{k: v for k, v in row.items() if k != "key"},
    ) for row in rows}


def _database_defaults():
    from WEOS.db.durable_store import list_payloads

    items = dict(_fixtures())
    for record in list_payloads(DB_KIND, prefix=DB_PREFIX):
        row = record["payload"]
        if isinstance(row, dict) and row.get("id") in items:
            items[row["id"]] = row
    return items


@lru_cache(maxsize=1)
def _defaults_for_costing():
    # Global defaults are inserted at boot and not edited through the UI.
    # Tenant price writes are read normally, never cached across requests.
    return _database_defaults()


def list_shared_workshop_hardware():
    return [dict(row) for row in _defaults_for_costing().values()]


def shared_workshop_hardware(hardware_id):
    row = _defaults_for_costing().get(hardware_id)
    return dict(row) if row is not None else None


def workshop_rate(key, fallback=None):
    from WEOS.factory.hardware_catalogue import get_hardware

    try:
        row = get_hardware(ID_PREFIX + key)
        if str(row.get("status") or "").lower() in {"hidden", "archived", "deleted", "inactive"}:
            return fallback
        rate = float(row["rate"])
        return rate if isfinite(rate) and rate >= 0 else fallback
    except (FileNotFoundError, KeyError, TypeError, ValueError, OverflowError):
        return fallback


def seed_workshop_hardware_defaults():
    """Idempotent insert, never touch legacy library rows or vendor overrides."""
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from WEOS.db.engine import init_db, session_scope
    from WEOS.db.models import DurableRecord

    state = init_db()
    if not state.get("ok"):
        return
    with session_scope() as session:
        existing = set(session.scalars(select(DurableRecord.key).where(DurableRecord.kind == DB_KIND)))
        for hid, row in _fixtures().items():
            key = DB_PREFIX + hid
            if key in existing:
                continue
            try:
                with session.begin_nested():
                    session.add(DurableRecord(key=key, kind=DB_KIND, payload=row))
                    session.flush()
            except IntegrityError:
                # Another replica won the insert; a later read sees that row.
                continue
    _defaults_for_costing.cache_clear()
