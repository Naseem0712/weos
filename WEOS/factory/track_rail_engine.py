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
    rate = None
    try:
        row = get_hardware(hw_id)
        if (str(row.get("unit") or "").upper() in {"FT", "RFT"}
                and str(row.get("status") or "").lower() not in {"inactive", "hidden", "archived", "deleted"}):
            value = float(row["rate"])
            if isfinite(value) and value > 0:
                rate = value
    except (FileNotFoundError, KeyError, TypeError, ValueError, OverflowError):
        pass
    return {"material": material, "label": label, "ratePerFt": rate}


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

