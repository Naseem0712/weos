"""Workspace offcuts and atomic production reservations."""
import hashlib
import json
from collections import Counter
from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from WEOS.db.durable_store import list_keys
from WEOS.db.engine import session_scope
from WEOS.db.models import DurableRecord

RESERVATION_KIND = "fabrication_stock_reserved"
IDENTITY_FIELDS = ("series", "grade", "shape", "widthMm", "heightMm", "depthMm", "thicknessMm")


def _stock_key(gst):
    return f"vendor-catalogue:{gst}:inventory:stock"


def _reservation_key(gst, stock_id):
    return f"fabrication-stock:{gst}:{hashlib.sha256(stock_id.encode()).hexdigest()}"


def reserved_ids(gst):
    return set(list_keys(RESERVATION_KIND, prefix=f"fabrication-stock:{gst}:"))


def without_reservations(stock, gst):
    reserved = reserved_ids(gst)
    if not reserved:
        return stock
    return {**stock, "leftoverStock": [
        piece for piece in stock.get("leftoverStock", [])
        if not isinstance(piece, Mapping) or _reservation_key(gst, str(piece.get("id") or "")) not in reserved
    ]}


def _fingerprint(piece):
    raw = json.dumps(piece, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()


def _value(value):
    return str(value or "").strip().casefold()


def _same_field(a, b):
    if isinstance(a, (int, float)):
        try:
            return abs(float(b) - a) <= 1e-6
        except (ValueError, TypeError):
            return False
    return _value(a) == _value(b)


def compatible_offcuts(warehouse, profile, finish, colour):
    """Use only physically measured stock with a fully matching profile card."""
    from WEOS.factory.remnant_stock import is_reusable_remnant_m

    warehouse = [piece for piece in warehouse if isinstance(piece, Mapping)]
    counts = Counter(str(piece.get("id") or "") for piece in warehouse)
    for piece in warehouse:
        stock_id = str(piece.get("id") or "")
        if not stock_id or counts[stock_id] != 1:
            continue
        if _value(piece.get("sectionId")) != _value(profile.get("sectionId")):
            continue
        if not profile.get("material") or not _same_field(profile["material"], piece.get("material")):
            continue
        if not _same_field(finish, piece.get("finish")) or not _same_field(colour, piece.get("colour")):
            continue
        if not all(_same_field(profile.get(key), piece.get(key)) for key in IDENTITY_FIELDS):
            continue
        try:
            length = float(piece.get("lengthMm") or 0)
        except (ValueError, TypeError):
            continue
        if not is_reusable_remnant_m(length / 1000):
            continue
        yield {"id": stock_id, "lengthMm": length, "fingerprint": _fingerprint(piece)}


def register_offcut(gst, offcut):
    """Record a physical offcut against the vendor's resolved catalogue profile."""
    from WEOS.factory.optimize_engine import load_stock
    from WEOS.factory.structural_catalogue import get_structural_section

    profile = get_structural_section(offcut.profile)
    if not profile or profile.get("sectionId") != offcut.profile:
        raise ValueError("Choose a profile from the material catalogue.")
    piece = {
        **{key: profile.get(key) for key in IDENTITY_FIELDS},
        "id": offcut.stockId, "sectionId": offcut.profile, "section": profile.get("name") or offcut.profile,
        "material": profile.get("material"), "lengthMm": offcut.length,
        "finish": offcut.finish.strip(), "colour": offcut.colour.strip(), "source": "measured workshop stock",
    }
    seed = load_stock(include_reserved=True)
    with session_scope() as session:
        record = session.scalar(select(DurableRecord).where(DurableRecord.key == _stock_key(gst)).with_for_update())
        stock = dict(record.payload) if record else seed
        existing = stock.get("leftoverStock", [])
        if any(isinstance(row, Mapping) and row.get("id") == offcut.stockId for row in existing):
            raise ValueError("This offcut ID is already in the workspace stock.")
        stock = {**stock, "leftoverStock": [*existing, piece]}
        if record:
            record.payload = stock
        else:
            session.add(DurableRecord(key=_stock_key(gst), kind="vendor_catalogue", payload=stock))
        try:
            session.flush()
        except IntegrityError as exc:
            raise ValueError("Stock changed. Retry with the same ID.") from exc


def approve_revision(gst, project_id, revision):
    """Approval plus every stock reservation commits together or fails together."""
    revision_key = f"fabrication:{project_id}:{revision}"
    with session_scope() as session:
        current = session.scalar(select(DurableRecord).where(
            DurableRecord.key == f"measured-fabrication:{project_id}",
        ).with_for_update())
        report = (current.payload or {}).get("report") if current else None
        if not isinstance(report, dict) or report.get("revision") != revision:
            raise ValueError("The measured design has changed. Open the current fabrication report.")
        if report.get("warnings") or not report.get("designs"):
            raise ValueError("Resolve fabrication warnings before approving this revision.")
        if session.scalar(select(DurableRecord.id).where(DurableRecord.key == revision_key)):
            return
        bars = [bar for group in report["stock"] for bar in group["bars"] if bar["source"] == "offcut"]
        if bars:
            inventory = session.scalar(select(DurableRecord).where(
                DurableRecord.key == _stock_key(gst),
            ).with_for_update())
            pieces = (inventory.payload or {}).get("leftoverStock", []) if inventory else []
            current_pieces = {str(piece.get("id") or ""): _fingerprint(piece)
                              for piece in pieces if isinstance(piece, Mapping)}
            for bar in bars:
                stock_id = str(bar["stockId"])
                if not bar.get("stockFingerprint") or current_pieces.get(stock_id) != bar["stockFingerprint"]:
                    raise ValueError("A planned offcut changed. Save the measured design again to replan stock.")
                session.add(DurableRecord(
                    key=_reservation_key(gst, stock_id), kind=RESERVATION_KIND,
                    payload={"stockId": stock_id, "projectId": project_id, "revision": revision},
                ))
        session.add(DurableRecord(key=revision_key, kind="fabrication_revision", payload=report))
        try:
            session.flush()
        except IntegrityError as exc:
            raise ValueError("A planned offcut was reserved by another approval. Save again to replan stock.") from exc
