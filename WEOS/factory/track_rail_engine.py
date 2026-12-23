"""Track Rail Engine — quantity/length from profile trackRail rules."""

from __future__ import annotations

from math import isfinite
import re
from typing import Any, Mapping

from WEOS.factory.formula import eval_formula
from WEOS.factory.job_types import LineItem


_TRACK_RAIL_LIBRARY = {
    "aluminium": ("Aluminium", "hw_accessory_track_rail_aluminium_270"),
    "ss": ("Stainless steel (SS)", "hw_accessory_track_rail_ss_350"),
}


def track_rail_material(value: Any) -> str:
    text = str(value or "").strip().casefold().replace("_", " ").replace("-", " ")
    if not text or text == "auto":
        return ""
    if "stainless" in text or "steel" in text or re.search(r"\bss(?:\s*\d+)?\b", text):
        return "ss"
    if "alum" in text or text in {"al", "almi"}:
        return "aluminium"
    return ""


def track_rail_rate(material: str) -> dict[str, Any]:
    """Existing Hardware Library IDs preserve workspace-specific rate edits."""
    from WEOS.factory.hardware_catalogue import get_hardware

    label, hw_id = _TRACK_RAIL_LIBRARY[material]
    rate, weight_per_m = None, None
    stock_ft = None
    try:
        row = get_hardware(hw_id)
        stock_ft = row.get('standardLengthFt')
        if (str(row.get("unit") or "").upper() in {"FT", "RFT"}
                and str(row.get("status") or "").lower() not in {"inactive", "hidden", "archived", "deleted"}):
            try:
                value = float(row.get("rate") or 0)
                if isfinite(value) and value > 0:
                    rate = value
            except (TypeError, ValueError, OverflowError):
                pass
            # The Hardware Library records physical mass per catalogue unit.
            weight = float(row.get("weightKg") or 0)
            if isfinite(weight) and weight > 0:
                weight_per_m = weight / .3048
    except (FileNotFoundError, KeyError, TypeError, ValueError, OverflowError):
        pass
    # Older workspace overrides can omit stock length. Inherit the shared
    # catalogue field without replacing custom rates.
    if stock_ft is None:
        try:
            from WEOS.factory.hardware_catalogue import catalogue_dir
            import json
            stock_ft = json.loads((catalogue_dir() / (hw_id + ".json")).read_text(encoding="utf-8")).get("standardLengthFt")
        except (OSError, ValueError, TypeError):
            pass
    try:
        stock_ft = float(stock_ft)
        stock_mm = stock_ft * 304.8 if isfinite(stock_ft) and stock_ft > 0 else None
    except (TypeError, ValueError, OverflowError):
        stock_mm = None
    return {"material": material, "label": label, "ratePerFt": rate, "stockLengthMm": stock_mm, "weightKgPerM": weight_per_m}


def separate_track_rail_applies(series_id: Any, system: Any = None) -> bool:
    """Domal track extrusion and casement frames need no standalone rail."""
    series = str(series_id or "").strip().lower().replace("-", "_")
    kind = str(system or "").strip().lower().replace("-", "_")
    if kind in {"casement", "openable", "opening", "fixed", "top_hung", "tophung"}:
        return False
    return series not in {"minimul", "27mm_domal", "27mm_high_end_domal", "40mm_casement_standard", "50mm_casement_prestige"}


def compute_track_rail(rules: Mapping[str, Any], ctx: Mapping[str, float]) -> list[LineItem]:
    if not rules:
        return []
    qty = eval_formula(rules.get("quantityFormula", "trackCount"), ctx)
    length = eval_formula(rules.get("lengthFormula", "width"), ctx)
    return [
        LineItem(
            category="track_rail",
            description="Track rail",
            quantity=qty,
            unit=str(rules.get("unit", "mm")),
            length_mm=length,
            remarks=str(rules.get("remarks", "")),
        )
    ]

