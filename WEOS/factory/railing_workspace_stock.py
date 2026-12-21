"""Tenant-private railing stock and presets. No shared catalogue writes."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from WEOS.db.durable_store import get_json, mutate_json

_MATERIAL_PREFIX = "wrm_"
_PRESET_PREFIX = "wrp_"
_KIND = "railing_workspace_stock"
_LIMITS = {"materials": 250, "presets": 100}
_QUOTE_SNAPSHOT_FIELD = "_railingStockByLine"
_QUOTE_MATERIAL_FIELDS = (
    "id", "name", "category", "sizeMm", "widthMm", "heightMm", "thicknessMm",
    "diameterMm", "color", "grade", "mountType", "unit", "rate", "weightKgPerUnit",
    "brand", "partNumber", "stockLengthMm", "rateUnit", "weightUnit",
    "billableWidthMm", "anchorsPerPiece", "anchorSpacingMm", "depthMm", "model",
)
_quote_stock: ContextVar[tuple[str, dict[str, dict[str, Any]]] | None] = ContextVar(
    "frozen_railing_stock", default=None,
)

# Bound only after HTTP session authentication; not the temporarily reassigned
# project catalogue context used by public QR/document renderers.
verified_stock_workspace: ContextVar[str | None] = ContextVar(
    "verified_railing_stock_workspace", default=None,
)


class StockRecordMissing(LookupError):
    pass


class StockConflict(ValueError):
    pass


def authenticated_workspace() -> str | None:
    from WEOS.factory.tenant_catalogue import vendor_gst

    verified = verified_stock_workspace.get()
    return verified if verified and verified == vendor_gst.get() else None


def _workspace_key() -> str:
    workspace = authenticated_workspace()
    if not workspace:
        raise PermissionError("Sign in to your company workspace.")
    return f"railing-workspace-stock:{workspace}"


def _payload(value: Any) -> dict[str, dict[str, Any]]:
    if value is None:
        return {"materials": {}, "presets": {}}
    if not isinstance(value, dict) or any(not isinstance(value.get(key), dict) for key in _LIMITS):
        raise ValueError("Invalid saved railing stock.")
    return value


def read_stock() -> dict[str, Any]:
    stored = _payload(get_json(_workspace_key(), strict=True))
    return {
        key: sorted(entries.values(), key=lambda row: (str(row.get("name", "")).casefold(), row["id"]))
        for key, entries in stored.items()
        if key in _LIMITS
    }


def _save(collection: str, values: dict[str, Any]) -> dict[str, Any]:
    key = _workspace_key()
    prefix = _MATERIAL_PREFIX if collection == "materials" else _PRESET_PREFIX
    requested = values.get("id")
    entry_id = requested or prefix + uuid4().hex
    now = datetime.now(timezone.utc).isoformat()

    def edit(value: Any, _session: Any) -> dict[str, Any]:
        stored = _payload(value)
        entries = dict(stored[collection])
        existing = entries.get(entry_id)
        if requested and not existing:
            raise StockRecordMissing()
        if not existing and len(entries) >= _LIMITS[collection]:
            raise StockConflict(f"Save up to {_LIMITS[collection]} railing {collection} per workspace.")
        if collection == "presets" and any(
            other_id != entry_id and row["name"].casefold() == values["name"].casefold()
            for other_id, row in entries.items()
        ):
            raise StockConflict("A preset with this name already exists. Select it to update.")
        if collection == "presets":
            for ref in values["config"].get("materialSelections", {}).values():
                mid = ref.get("id") if isinstance(ref, dict) else ref
                if isinstance(mid, str) and is_private_material_id(mid) and mid not in stored["materials"]:
                    raise StockRecordMissing()
        if collection == "materials":
            # Convert the same material shape consumed by the native quote engine.
            from WEOS.factory.railing_materials import build_material

            item = build_material({**values, "id": entry_id})
            for field in ("partNumber", "availableQty", "stockLengthMm", "unit", "rateUnit", "weightUnit",
                          "billableWidthMm", "anchorsPerPiece", "anchorSpacingMm", "depthMm", "model"):
                if values.get(field) is not None:
                    item[field] = values[field]
        else:
            item = {"id": entry_id, "name": values["name"], "config": values["config"]}
        entries[entry_id] = {
            **item,
            "createdAt": (existing or {}).get("createdAt") or now,
            "updatedAt": now,
        }
        return {**stored, collection: entries}

    try:
        stored = mutate_json(key, _KIND, edit, create=not requested)
    except FileNotFoundError:
        raise StockRecordMissing() from None
    return stored[collection][entry_id]


def save_material(values: dict[str, Any]) -> dict[str, Any]:
    return _save("materials", values)


def save_preset(values: dict[str, Any]) -> dict[str, Any]:
    return _save("presets", values)


def is_private_material_id(material_id: str) -> bool:
    return material_id.startswith(_MATERIAL_PREFIX)


def lookup_private_material(material_id: str) -> dict[str, Any] | None:
    """Resolve private stock for this authenticated quote/workspace only."""
    scope = authenticated_workspace()
    if not scope or not is_private_material_id(material_id):
        return None
    frozen = _quote_stock.get()
    if frozen and frozen[0] == scope and material_id in frozen[1]:
        return dict(frozen[1][material_id])
    from WEOS.factory.tenant_catalogue import calculation_snapshot

    key = _workspace_key()
    stored = calculation_snapshot(
        ("railing-workspace-stock", scope),
        lambda: _payload(get_json(key, strict=True)),
    )
    material = stored["materials"].get(material_id)
    # Inactive stock remains usable for previously saved authenticated quotes.
    return dict(material) if isinstance(material, dict) else None


def _line_key(line: Mapping[str, Any], position: int) -> str:
    identity = line.get("lineId") or line.get("id")
    return f"id:{identity}" if identity else f"position:{position}"


def _private_selections(line: Mapping[str, Any]) -> set[str]:
    opts = line.get("options")
    cfg = opts.get("railing") if isinstance(opts, Mapping) else None
    if not isinstance(cfg, Mapping):
        return set()
    selections = cfg.get("materialSelections") or cfg.get("materials") or {}
    if not isinstance(selections, Mapping):
        return set()
    selected = set()
    for raw in selections.values():
        if isinstance(raw, Mapping):
            raw = raw.get("id") or raw.get("materialId")
        if isinstance(raw, str) and is_private_material_id(raw):
            selected.add(raw)
    return selected


def freeze_project_stock(doc: dict[str, Any], previous: Mapping[str, Any] | None) -> None:
    """Pin selected stock rates/fittings to this saved quote, not live stock.

    Only trusted server-saved previous project data can supply an old snapshot.
    Capture new IDs only in the authenticated owning workspace. Never accept a
    snapshot from imported/client data, including from a different project.
    """
    doc.pop(_QUOTE_SNAPSHOT_FIELD, None)
    workspace = doc.get("companyGst")
    scope = authenticated_workspace()
    previous = previous if previous and previous.get("companyGst") == workspace else {}
    stored = previous.get(_QUOTE_SNAPSHOT_FIELD)
    stored = stored if isinstance(stored, Mapping) else {}
    snapshots = {}
    live_rows = None
    for position, line in enumerate(doc.get("lines") or []):
        if not isinstance(line, Mapping):
            continue
        selected = _private_selections(line)
        if not selected:
            continue
        key = _line_key(line, position)
        prior = stored.get(key)
        prior = prior if isinstance(prior, Mapping) else {}
        rows = {}
        for material_id in selected:
            record = prior.get(material_id)
            if record is None and scope and scope == workspace:
                if live_rows is None:
                    live_rows = _payload(get_json(_workspace_key(), strict=True))["materials"]
                record = live_rows.get(material_id)
            if isinstance(record, Mapping):
                rows[material_id] = {k: record[k] for k in _QUOTE_MATERIAL_FIELDS if k in record}
        if rows:
            snapshots[key] = rows
    if snapshots:
        doc[_QUOTE_SNAPSHOT_FIELD] = snapshots


@contextmanager
def project_line_stock(project: Mapping[str, Any], line: Any, position: int):
    """Use frozen stock during authenticated calculation of this own quote line."""
    scope = authenticated_workspace()
    frozen = project.get(_QUOTE_SNAPSHOT_FIELD)
    rows = {}
    if scope and scope == project.get("companyGst") and isinstance(frozen, Mapping) and isinstance(line, Mapping):
        saved = frozen.get(_line_key(line, position))
        if isinstance(saved, Mapping):
            rows = {key: saved[key] for key in _private_selections(line)
                    if isinstance(saved.get(key), dict)}
    token = _quote_stock.set((scope, rows) if scope and rows else None)
    try:
        yield
    finally:
        _quote_stock.reset(token)
