"""Apply a narrow, idempotent offline draft delta under the durable quote lock."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from typing import Any

_log = logging.getLogger(__name__)
_DRAFT = {"draft", "active", "unused"}
_DESIGN = ("width", "height", "qty", "glass", "colour")
_STALE_PRICE = {
    "preview", "windowUnitWeight", "designCost", "costBreakdown", "sellingRate", "saleRate",
    "amount", "amountManual", "totalPrice", "derivedAmount", "livePrice", "quoteMarkupPct",
    "finalAmount", "commercialTotal", "sellingAmount", "selling", "addonsAmount", "cost", "totalWeight",
    "cutList", "cutlist", "glassCuts", "materialList", "materialsList", "cuttingList", "calculation",
}


class OfflineSyncConflict(ValueError):
    pass


def _item_product(item: dict) -> str:
    return str(item.get("product") or item.get("productId") or "")


def _design(item: dict) -> dict:
    return {name: (item.get(name) or "") if name in {"glass", "colour"} else item.get(name, 1 if name == "qty" else 0)
            for name in _DESIGN}


def _options(rows: Any) -> set[str]:
    return {str((row.get("id") or row.get("value")) if isinstance(row, dict) else row)
            for row in rows or []}


def _family(meta: dict) -> str:
    kind = str(meta.get("productType") or meta.get("system") or meta.get("windowSystem") or "").lower()
    category = str(meta.get("category") or "").lower()
    tag = " ".join((kind, category, str(meta.get("id") or "").lower()))
    if any(t in tag for t in ("shower", "gate", "rail", "ventilat", "louver", "louvre", "pergola",
                              "facade", "cladding", "bifold", "folding", "telescop", "synchro", "partition")):
        return ""
    if any(t in tag for t in ("casement", "openable", "side_hung", "top_hung")):
        return "casement"
    if "fixed" in tag:
        return "fixed"
    if any(t in tag for t in ("sliding", "window", "domal", "section_series")):
        return "sliding"
    return ""


def offline_pricing_pending(doc: dict) -> bool:
    if not doc.get("lastOfflineSyncId"):
        return False
    from WEOS.factory.customer_line_view import unpriced_quote_lines

    lines = doc.get("lines") or []
    return not lines or bool(unpriced_quote_lines(lines))


def _patch_lines(lines: list[dict], changes: list[dict], products: dict[str, dict], finishes: set[str]) -> list[dict]:
    result = list(lines)
    index = {str(item.get("lineId")): pos for pos, item in enumerate(lines) if isinstance(item, dict) and item.get("lineId")}
    seen: set[str] = set()
    for entry in changes:
        lid, product, values = entry["lineId"], entry["product"], entry["values"]
        if lid in seen:
            raise OfflineSyncConflict("An offline item appears more than once.")
        seen.add(lid)
        new = entry["isNew"]
        source = result[index[lid]] if lid in index else None
        if new:
            if source or not lid.startswith("offline-"):
                raise OfflineSyncConflict("This offline item already exists or has no new-item identity.")
        elif source is None or _item_product(source) != product or (
            source.get("cancelled") or source.get("canceled")
            or (source.get("options") or {}).get("cancelled")
        ) or _design(source) != entry["base"]:
            raise OfflineSyncConflict("A draft item changed elsewhere. No offline changes were saved.")
        meta = products.get(product) or {}
        if new and (not _family(meta) or str(meta.get("status") or "").lower() in {"hidden", "archived", "deleted", "inactive"}
                   ):
            raise OfflineSyncConflict("A new item is no longer available in this workspace's window catalogue.")
        old = _design(source or {})
        glass = values["glass"]
        colour = values["colour"]
        if glass and glass != old["glass"] and glass not in _options(meta.get("glassOptions")):
            raise OfflineSyncConflict("A glass option is no longer available for this product.")
        if colour and colour != old["colour"] and colour not in (
            _options(meta.get("colourOptions") or meta.get("colorOptions") or meta.get("colours") or meta.get("colors")) | finishes
        ):
            raise OfflineSyncConflict("A finish option is no longer available for this product.")
        new_line = {**(source or {}), **values, "lineId": lid, "product": product, "productId": product}
        if new:
            new_line.update(
                system=_family(meta), sectionSeries=meta.get("sectionSeries") or (meta.get("catalogue") or {}).get("sectionSeries"),
                displayName=meta.get("displayName") or meta.get("name") or product,
                productType=meta.get("productType"), category=meta.get("category"), saleUnit="sqft",
                quoteGroup="Main",
            )
        if not glass:
            new_line.pop("glass", None)
        if not colour:
            new_line.pop("colour", None)
        if glass != old["glass"]:
            for key in ("glass_snapshot", "glassSnapshot"):
                new_line.pop(key, None)
        for key in ("itemSnapshot", "item_snapshot"):
            if isinstance(new_line.get(key), dict):
                snap = {k: v for k, v in new_line[key].items() if k not in {
                    "calculation_snapshot", "preview_snapshot", "cost_snapshot", "cutlist_snapshot", "pricing_snapshot"
                }}
                if glass != old["glass"]:
                    snap.pop("glass_snapshot", None)
                new_line[key] = snap
        for key in _STALE_PRICE:
            new_line.pop(key, None)
        if isinstance(new_line.get("options"), dict):
            opts = dict(new_line["options"])
            for key in ("railingQuote", "showerQuote", "ventilatorQuote", "pergolaQuote", "gateQuote"):
                if isinstance(opts.get(key), dict):
                    opts[key] = {k: v for k, v in opts[key].items() if k != "sellingTotal"}
            new_line["options"] = opts
        from WEOS.factory.quote_item_snapshot import attach_snapshot

        new_line = attach_snapshot(new_line, overwrite_identity=False)
        if new:
            result.append(new_line)
        else:
            result[index[lid]] = new_line
    return result


def sync_offline_draft(project_id: str, gst: str, base_revision: str, operation_id: str,
                       changes: list[dict], *, products: dict[str, dict], finishes: set[str]) -> dict:
    """Use the same durable transaction for the quote mutation and replay receipt."""
    from sqlalchemy import select
    from WEOS.db.durable_store import insert_json_if_missing, mutate_json
    from WEOS.db.models import DurableRecord
    from WEOS.factory.project_store import _project_db_key

    scope = hashlib.sha256(f"{gst}:{project_id}".encode()).hexdigest()
    receipt_key = f"offline-sync-receipts:{scope}"
    digest = hashlib.sha256(json.dumps([base_revision, changes], separators=(",", ":"), sort_keys=True,
                                      allow_nan=False).encode()).hexdigest()
    outcome: dict = {}

    def edit(current, session):
        if not isinstance(current, dict) or current.get("projectId") != project_id or current.get("companyGst") != gst:
            raise FileNotFoundError("Project not found.")
        insert_json_if_missing(session, receipt_key, "offline_draft_receipts", {})
        existing = session.scalar(select(DurableRecord).where(
            DurableRecord.key == receipt_key, DurableRecord.kind == "offline_draft_receipts").with_for_update())
        if existing is None:
            raise RuntimeError("Offline sync receipt store unavailable.")
        receipts = dict(existing.payload or {})
        if operation_id in receipts:
            receipt = receipts[operation_id]
            if receipt.get("digest") != digest:
                raise OfflineSyncConflict("This sync ID was already used for different edits.")
            outcome.update(projectId=project_id, updatedAt=receipt["revision"], replayed=True)
            return current
        if (str(current.get("status") or "").lower() not in _DRAFT or current.get("approval")
                or current.get("approvedAt") or current.get("rejectedAt") or current.get("approvedVersion")
                or current.get("acceptedCustomerProposalId")
                or current.get("updatedAt") != base_revision):
            raise OfflineSyncConflict("This quote changed online or is no longer a draft. Your device edits were kept.")
        doc = dict(current)
        if not isinstance(doc.get("lines"), list):
            raise OfflineSyncConflict("This quote's saved items could not be verified.")
        doc["lines"] = _patch_lines(doc["lines"], changes, products, finishes)
        for key in ("lastCalculation", "grandTotal", "totalGrand", "totalTaxable", "totalGst"):
            doc.pop(key, None)
        stamp = datetime.now(timezone.utc).isoformat()
        doc.update(updatedAt=stamp, lastOfflineSyncId=operation_id)
        records = list(doc.get("revisionLog") or [])
        doc["revisionLog"] = [*records[-79:], {"at": stamp, "action": "offline_draft_sync", "version": doc.get("version") or 1}]
        receipts[operation_id] = {"digest": digest, "revision": stamp}
        existing.payload = dict(list(receipts.items())[-32:])
        outcome.update(projectId=project_id, updatedAt=stamp, replayed=False)
        return doc

    saved = mutate_json(_project_db_key(project_id), "project", edit)
    if not outcome.get("replayed"):
        _reflect(saved)
    return outcome


def _reflect(doc: dict) -> None:
    """Reconcile local read-cache and project listing after the DB commits."""
    from WEOS.factory.company_index import upsert_project
    from WEOS.factory.project_store import _append_history, project_path, read_project_for_public_share

    project_id = doc["projectId"]
    temp = None
    try:
        live = read_project_for_public_share(project_id)
        if live.get("updatedAt") != doc.get("updatedAt"):
            return
        path = project_path(project_id)
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
            temp = handle.name
            json.dump(live, handle, ensure_ascii=False)
        os.replace(temp, path)
        _append_history(project_id, "offline_draft_sync", int(doc.get("version") or 1))
        upsert_project(live)
    except Exception:
        _log.warning("Offline draft committed, but local cache reflection failed.", exc_info=True)
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
