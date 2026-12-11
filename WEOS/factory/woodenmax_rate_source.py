"""Read-only rate source for the WoodenMax website.

Only the published seller's WEOS catalogue can drive prices. No browser header,
quote/customer rate, or currently active WEOS workspace determines the seller.
"""
from copy import deepcopy
from math import isfinite

from WEOS.factory import tenant_catalogue as catalogue

# The seller GSTIN published by woodenmax.in under Contact / in its quote PDF.
WOODENMAX_CATALOGUE_GST = "36ARWPA9740L1Z3"


def _number(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) and value >= 0 else None


def service_rates(product, base, *, market):
    family = "casement" if "casement" in str(product.get("productType") or "").lower() else "sliding"
    costing = ((product.get("setup") or {}).get(family) or {}).get("costing") or {}
    rates = dict(base)
    for key in ("labourPerSft", "installationPerSft"):
        value = _number(costing.get(key, costing.get("installPerSft") if key == "installationPerSft" else None))
        if value is not None:
            rates[key] = value
    if market != "IN":
        rates["installationPerSft"] = 0
    return rates


# These are explicit associations with the existing WEOS catalogue IDs, not
# fuzzy names. A different brand/unit must be priced directly in Series Setup.
_SLIDING_PACK_RATES = {
    "trackConnectors": ("hw_connector_outer_connecters_40", "rate", "PC"),
    "shutterConnectors": ("hw_connector_shutter_connecter_30", "rate", "PC"),
    "epdm": ("hw_gasket_epdm_19", "ratePerM", "RM"),
    "brush": ("hw_brush_brush_4_4_4_8_9", "ratePerM", "RM"),
    "wings": ("hw_connector_wings_angle_5", "rate", "PC"),
    "lock": ("hw_lock_single_point_lock_450", "rate", "PC"),
    "interlockCaps": ("hw_lock_interlock_cap_22", "rate", "PC"),
    "lockGuides": ("hw_lock_lock_guid_20", "rate", "PC"),
}


def apply_linked_hardware_rates(product, shared_product):
    """Update known library associations, unless the series sets its own rate."""
    if product.get("productType") != "sliding":
        return product
    result = deepcopy(product)
    sl = (result.get("setup") or {}).get("sliding") or {}
    pack = sl.get("hardwarePack") or {}
    orig_sl = (shared_product.get("setup") or {}).get("sliding") or {}
    orig_pack = orig_sl.get("hardwarePack") or {}
    pid = result["id"]

    def updated_item(item_id, brand, unit):
        row = catalogue.read("hardware", item_id)
        if not row or row.get("_hidden") or row.get("status") == "inactive":
            return None
        if str(row.get("brand") or "").casefold() != str(brand or "HIVIC").casefold():
            return None
        if str(row.get("unit") or "").upper() != unit:
            return None
        for field in ("compatibleSeries", "compatibleProducts"):
            if row.get(field) and pid not in row[field]:
                return None
        rate = _number(row.get("rate"))
        return rate if rate is not None and rate > 0 else None

    for key, (item_id, field, unit) in _SLIDING_PACK_RATES.items():
        block = pack.get(key)
        if not isinstance(block, dict) or (key == "lock" and block.get("type") not in (None, "single_point")):
            continue
        if _number(block.get(field)) != _number((orig_pack.get(key) or {}).get(field)):
            continue
        rate = updated_item(item_id, block.get("brand"), unit)
        if rate is not None:
            block[field] = rate

    # Rails live in structural section rows (RFT), not in the wheel/lock pack.
    rail_ids = {
        "track rail aluminium": "hw_accessory_track_rail_aluminium_270",
        "track rail ss": "hw_accessory_track_rail_ss_350",
    }
    def candidates(node):
        if isinstance(node, dict):
            name = str(node.get("name") or "").strip().casefold()
            if name in rail_ids:
                yield name, node
            for child in node.values():
                yield from candidates(child)
        elif isinstance(node, list):
            for child in node:
                yield from candidates(child)
    originals = {name:_number(row.get("rate")) for name,row in candidates(orig_sl)}
    for name, row in candidates(sl):
        if str(row.get("rateUnit") or row.get("unit") or "").lower() not in {"rft", "ft"}:
            continue
        if _number(row.get("rate")) != originals.get(name):
            continue
        rate = updated_item(rail_ids[name], row.get("brand"), "RFT")
        if rate is not None:
            row["rate"] = rate
    return result
