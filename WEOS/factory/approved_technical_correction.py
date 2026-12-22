"""Owner-confirmed technical corrections of an approved, regular Domal order.

This is deliberately not a general approved-line edit. The original approved
snapshot, order terms, money, identity, QR, receipts, and existing stock
allocations stay unchanged. Only selected technical fields can change.
"""
from copy import deepcopy
from datetime import datetime, timezone
import logging

from sqlalchemy import select, update

from WEOS.db.engine import init_db, session_scope
from WEOS.db.models import DurableRecord
from WEOS.factory.approved_identity_correction import CorrectionConflict, _atomic_cache
from WEOS.factory.company_index import index_key
from WEOS.factory.customer_line_view import customer_line_amount
from WEOS.factory.ledger_store import CONFIRMED_STATUSES
from WEOS.factory.line_addons import is_line_cancelled
from WEOS.factory.project_store import _belongs_to_company, _project_db_key, project_path
from WEOS.factory.quote_line_versions import line_signature

log = logging.getLogger(__name__)
ALLOWED_FINISHES = {"matt_black": "Matt Black", "black_texture": "Black Texture"}
TECH_FIELDS = ("description", "note", "notes", "glass", "handleName", "lockType",
               "locking", "wheelId", "colour", "color", "powderCoatName", "handleFinish")


def _value(row, key):
    return row.get(key) or (row.get("options") or {}).get(key)


def _regular_domal(row):
    if not isinstance(row, dict) or is_line_cancelled(row):
        return False
    series = _value(row, "sectionSeries") or _value(row, "product") or _value(row, "productId")
    return series == "27mm_domal" and str(_value(row, "system") or "sliding").lower() == "sliding"


def _correct_lines(old, indices, finish, description):
    """Pure operation, fail closed for an unselected glass or other series."""
    lines = deepcopy(old.get("lines") or [])
    if not indices or len(set(indices)) != len(indices) or any(i < 0 or i >= len(lines) for i in indices):
        raise CorrectionConflict("Select valid, distinct line numbers.")
    if finish not in ALLOWED_FINISHES or not description or len(description) > 1200:
        raise CorrectionConflict("Choose the confirmed finish and enter the approved specification.")
    if any(not _regular_domal(lines[i]) for i in indices):
        raise CorrectionConflict("This correction supports regular 27mm Domal sliding lines only.")
    if any(_value(lines[i], "glass") != "5mm_clear_toughened" for i in indices):
        raise CorrectionConflict("These lines must already have 5mm clear toughened glass selected. A different glass specification needs a separate approved amendment.")
    before_amounts = [customer_line_amount(x) for x in lines]
    sig = line_signature(lines)
    audit = []
    for i in indices:
        row = lines[i]
        prior = {k:deepcopy(row.get(k)) for k in TECH_FIELDS if k in row}
        prior["options"] = {k:deepcopy((row.get("options") or {}).get(k)) for k in TECH_FIELDS if k in (row.get("options") or {})}
        values = dict(description=description, glass="5mm_clear_toughened",
                      handleName="Concealed single-point lock / handle", lockType="single_point",
                      locking="single_point", wheelId="hw_workshop_domal_wheel",
                      colour=finish, powderCoatName=ALLOWED_FINISHES[finish], handleFinish="black")
        # Clear stale duplicate description aliases only where they exist.
        for key in ("note", "notes"):
            if key in row:
                values[key] = description
        if "color" in row:
            values["color"] = finish
        row.update(values)
        opts = dict(row.get("options") or {})
        for key in TECH_FIELDS:
            if key in opts and key in ("note", "notes"):
                opts[key] = description
            elif key in opts and key == "color":
                opts[key] = finish
            elif key in opts and key in values:
                opts[key] = values[key]
        row["options"] = opts
        audit.append({"lineIndex":i, "lineId":row.get("lineId"), "previous":prior,
                      "corrected":{k:deepcopy(row.get(k)) for k in TECH_FIELDS if k in row}})
    if before_amounts != [customer_line_amount(x) for x in lines] or sig != line_signature(lines):
        raise CorrectionConflict("Technical correction would change the approved dimensions or commercial amount; nothing was saved.")
    return lines, audit, before_amounts


def correct_approved_domal(project_id, *, company_gst, expected_revision, expected_quote_id,
                           indices, finish, description, reason, confirm):
    gst = str(company_gst or "").strip().upper()
    pid = str(project_id or "").strip()
    if not gst or not pid or confirm != "CORRECT TECHNICAL SPECS":
        raise PermissionError("Confirm the technical correction in the selected company.")
    if not reason or len(reason) > 500 or not expected_revision or not expected_quote_id:
        raise CorrectionConflict("Current quote revision and reason are required.")
    if not init_db().get("ok"):
        raise RuntimeError("Durable storage unavailable; nothing was changed.")
    key = _project_db_key(pid)
    with session_scope() as s:
        if s.get_bind().dialect.name == "sqlite":
            s.execute(update(DurableRecord).where(DurableRecord.key == key).values(key=DurableRecord.key))
        record = s.scalar(select(DurableRecord).where(DurableRecord.key == key).with_for_update())
        old = deepcopy(record.payload) if record is not None and isinstance(record.payload, dict) else None
        if not old or not _belongs_to_company(old, gst, include_unscoped=False) or old.get("projectId") != pid:
            raise FileNotFoundError("Project not found")
        if str(old.get("status") or "").lower() not in CONFIRMED_STATUSES:
            raise CorrectionConflict("Only an approved, non-cancelled order may use this correction.")
        if old.get("updatedAt") != expected_revision or old.get("quotationId") != expected_quote_id:
            raise CorrectionConflict("Order changed; reopen it before correcting specifications.")
        lines, audit, amounts = _correct_lines(old, indices, finish, description.strip())
        if lines == old.get("lines"):
            raise CorrectionConflict("The technical specification is unchanged.")
        doc = deepcopy(old)
        now = datetime.now(timezone.utc).isoformat()
        doc["lines"] = lines
        doc["updatedAt"] = now
        doc["technicalCorrections"] = [*(old.get("technicalCorrections") or []),
            {"at":now,"reason":reason,"quoteId":expected_quote_id,
             "version":old.get("version"),"actor":"authenticated company workspace","lines":audit}]
        # Change only a timestamp in the index; do not recompute approved money.
        index = s.scalar(select(DurableRecord).where(DurableRecord.key == index_key(gst)).with_for_update())
        data = deepcopy(index.payload) if index is not None and isinstance(index.payload, dict) else None
        if not data or data.get("gstNo") != gst:
            raise CorrectionConflict("Company project index unavailable; refresh before correcting.")
        rows = [r for r in data.get("projects") or [] if r.get("projectId") == pid]
        if len(rows) != 1 or rows[0].get("companyGst") != gst or rows[0].get("quotationId") != expected_quote_id:
            raise CorrectionConflict("Company project index needs reconciliation.")
        rows[0]["updatedAt"] = now
        data["updatedAt"] = now
        index.payload = data
        record.payload = doc
        s.flush()
    try:
        _atomic_cache(project_path(pid), doc)
    except Exception:
        log.exception("Technical correction committed; cache refresh failed")
    return dict(ok=True, projectId=pid, quotationId=expected_quote_id, updatedAt=now,
                correctedLines=len(indices), lineAmounts=amounts, commercialChanged=False)
