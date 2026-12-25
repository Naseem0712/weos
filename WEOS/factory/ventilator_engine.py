"""Bathroom ventilator — pricing + unified-canvas SVG (same for PDF).

Gallery product (casement family, not a one-off SKU). Outer frame always.
Split: one side fix glass OR horizontal louvers; remaining fix glass OR top-hung.
Optional exhaust fan opening. Extra mode: full glass + round fan cut-out (Ø mm).
Top-hung: handle at bottom, casement hinges at top. Default glass = frosted.
"""

from __future__ import annotations

import math
from typing import Any, Mapping
from xml.sax.saxutils import escape

from WEOS.factory.fmt import mm_n, money_n
from WEOS.factory.geometry import (
    casement_hinge_svg,
    hinge_capsule_size_mm,
    hinge_centers_mm,
    hinge_centers_span_mm,
    hinge_gap_axis,
)

MM_PER_FT = 304.8
SQMM_PER_SQFT = 92903.04

DEFAULT_COLOURS = ("matt_black", "white", "grey", "wood_finish")
# Current default C40 series; the selected workspace catalogue supplies geometry.
DEFAULT_SERIES = "40mm_casement_standard"
DEFAULT_OUTER = "38.6×40 mm"
DEFAULT_SASH = "40×50.8 mm"
DEFAULT_MULLION = "53.5×40 mm"
DEFAULT_OUTER_FACE_MM = 38.6
DEFAULT_SASH_FACE_MM = 40.0
DEFAULT_MULLION_FACE_MM = 53.5
DEFAULT_HANDLE = "D-type"
DEFAULT_HINGE = "casement"
DEFAULT_GLASS_LABEL = "5mm Frosted tuff"
TOP_HUNG_OVERLAP_MM = 10.0
CASEMENT_WING_MM = 20.0


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _i(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _s(value: Any, default: str = "") -> str:
    if value is None:
        return default
    t = str(value).strip()
    return t if t else default


def _bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y")


def _mode(cfg: Mapping[str, Any]) -> str:
    raw = _s(cfg.get("mode") or cfg.get("layout") or cfg.get("ventMode"), "split").lower()
    if raw in ("full_cutout", "full", "cutout", "cut-out", "round", "fan_cut"):
        return "full_cutout"
    return "split"


def _side(value: Any, default: str = "left") -> str:
    t = _s(value, default).lower()
    if t in ("r", "right"):
        return "right"
    if t in ("c", "centre", "center", "mid"):
        return "center"
    return "left"


def _fill_side(value: Any, *, allowed: tuple[str, ...], default: str) -> str:
    t = _s(value, default).lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "fix": "glass",
        "fixed": "glass",
        "fix_glass": "glass",
        "frosted": "glass",
        "louver": "louvers",
        "louvre": "louvers",
        "horizontal_louvers": "louvers",
        "tophung": "top_hung",
        "top": "top_hung",
        "vent": "top_hung",
        "openable": "top_hung",
        "fan": "fan",
        "exhaust": "fan",
        "opening": "fan",
    }
    t = aliases.get(t, t)
    return t if t in allowed else default


def ensure_ventilator_dims(
    cfg: Mapping[str, Any] | None,
    *,
    width: float | None = None,
    height: float | None = None,
) -> dict[str, Any]:
    out = dict(cfg or {})
    if _f(out.get("widthMm") or out.get("width")) <= 0:
        for cand in (width, out.get("width"), 600):
            v = _f(cand)
            if v > 0:
                out["widthMm"] = v
                break
    if _f(out.get("heightMm") or out.get("height")) <= 0:
        for cand in (height, out.get("height"), 450):
            v = _f(cand)
            if v > 0:
                out["heightMm"] = v
                break
    if not out.get("glassLabel") and not out.get("glassColour"):
        out.setdefault("glassColour", "frosted")
        out.setdefault("glassThicknessMm", 5)
        out.setdefault("glassLabel", DEFAULT_GLASS_LABEL)
        out.setdefault("glassToughened", True)
    from WEOS.factory.ventilator_catalogue import enrich_config
    return enrich_config(out)


def format_ventilator_description(
    q: Mapping[str, Any] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> str:
    q = q if isinstance(q, Mapping) else {}
    cfg = cfg if isinstance(cfg, Mapping) else {}
    w = q.get("widthMm") or cfg.get("widthMm") or 0
    h = q.get("heightMm") or cfg.get("heightMm") or 0
    glass = _s(q.get("glassLabel") or cfg.get("glassLabel"), DEFAULT_GLASS_LABEL)
    colour = _s(q.get("colour") or cfg.get("colour"), "matt_black").replace("_", " ")
    mode = _s(q.get("mode") or cfg.get("mode"), "split")
    bits = ["Bathroom ventilator", f"{mm_n(w)}×{mm_n(h)} mm", glass, colour]
    if q.get("layoutPreset"):
        bits.append(str(q["layoutPreset"]).replace("_"," "))
        if q.get("exhaust"):
            bits.append(f"fan Ø{mm_n(q.get('fanDiameterMm') or 200)} mm")
            if q.get("fanPlacement"):
                bits.append(str(q["fanPlacement"]).replace("_"," "))
    elif mode == "full_cutout":
        bits.append(f"fan cut-out Ø{mm_n(q.get('fanDiameterMm') or cfg.get('fanDiameterMm') or 200)} mm")
    else:
        louvers_side = _s(q.get("louversSide") or cfg.get("louversSide"), "left")
        louvers_fill = _s(q.get("louversFill") or cfg.get("louversFill"), "glass")
        remain_fill = _s(q.get("remainFill") or cfg.get("remainFill"), "top_hung")
        bits.append(f"{louvers_side} {louvers_fill.replace('_', ' ')}")
        bits.append(f"remain {remain_fill.replace('_', ' ')}")
        if q.get("exhaust") or cfg.get("exhaust"):
            bits.append(f"exhaust Ø{mm_n(q.get('fanDiameterMm') or cfg.get('fanDiameterMm') or 200)} mm")
    return " · ".join(str(b) for b in bits if b)


def compute_ventilator(cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = ensure_ventilator_dims(cfg or {})
    width_mm = max(_f(cfg.get("widthMm") or cfg.get("width"), 600), 180.0)
    height_mm = max(_f(cfg.get("heightMm") or cfg.get("height"), 450), 180.0)
    qty = max(_i(cfg.get("qty") or cfg.get("quantity"), 1), 1)
    mode = _mode(cfg)
    colour = _s(cfg.get("colour"), "matt_black")
    louvers_side = _side(cfg.get("louversSide") or cfg.get("oneSide"), "left")
    if louvers_side == "center":
        louvers_side = "left"
    louvers_fill = _fill_side(
        cfg.get("louversFill") or cfg.get("oneSideFill") or cfg.get("leftFill"),
        allowed=("glass", "louvers"),
        default="glass",
    )
    remain_fill = _fill_side(
        cfg.get("remainFill") or cfg.get("rightFill") or cfg.get("remainingFill"),
        allowed=("glass", "top_hung"),
        default="top_hung",
    )
    exhaust = _bool(cfg.get("exhaust") or cfg.get("exhaustFan"), False) or mode == "full_cutout"
    exhaust_side = _side(cfg.get("exhaustSide") or cfg.get("fanSide"), "center" if mode == "full_cutout" else louvers_side)
    if not cfg.get("layoutPreset") and mode=="split" and exhaust and louvers_fill=="louvers" and not cfg.get("_legacyPricing"):
        raise ValueError("Choose a separate fan bay or direct glass cutout from the casement ventilator design presets.")
    fan_d = max(_f(cfg.get("fanDiameterMm") or cfg.get("fanDiaMm") or cfg.get("fanDiameter"), 200.0), 80.0)
    left_w = _f(cfg.get("leftWidthMm") or cfg.get("splitLeftMm"), 0.0)
    if left_w <= 0:
        ratio = min(max(_f(cfg.get("splitRatio"), 0.5), 0.28), 0.72)
        left_w = width_mm * ratio
    left_w = min(max(left_w, 80.0), width_mm - 80.0)
    right_w = width_mm - left_w

    glass_thk = _f(cfg.get("glassThicknessMm") or cfg.get("glassThk"), 5.0) or 5.0
    glass_colour = _s(cfg.get("glassColour") or cfg.get("glassColor"), "frosted").lower()
    if not glass_colour:
        glass_colour = "frosted"
    glass_tough = _bool(cfg.get("glassToughened"), True)
    glass_label = _s(cfg.get("glassLabel") or cfg.get("glassName"), "")
    if not glass_label:
        glass_label = f"{glass_thk:g}mm {glass_colour.title()}{' tuff' if glass_tough else ''}"

    outer_name = _s(cfg.get("outerProfile") or cfg.get("frameProfile"), DEFAULT_OUTER)
    sash_name = _s(cfg.get("sashProfile"), DEFAULT_SASH)
    mullion_name = _s(cfg.get("mullionProfile"), DEFAULT_MULLION)
    handle_on = _bool(cfg.get("handle"), True)
    handle_name = _s(cfg.get("handleName") or cfg.get("handleType"), DEFAULT_HANDLE)
    hinge_count = min(max(_i(cfg.get("hingesPerDoor") or cfg.get("hingeCount"), 2), 2), 4)
    hinge_type = _s(cfg.get("hingeType"), DEFAULT_HINGE)
    hw_brand = _s(cfg.get("hardwareBrand"))
    hw_origin = _s(cfg.get("hardwareOrigin"))
    sale_unit = _s(cfg.get("saleUnit"), "sqft").lower()
    if sale_unit not in ("sqft", "sft", "opening", "nos", "unit"):
        sale_unit = "sqft"
    if sale_unit == "sft":
        sale_unit = "sqft"

    area_sqft = (width_mm * height_mm) / SQMM_PER_SQFT
    minimum = float(cfg["minimumBillingSqft"])
    billable_area_unit = max(area_sqft, minimum)
    billable = billable_area_unit * qty if sale_unit == "sqft" else float(qty)
    rates = cfg.get("rates") if isinstance(cfg.get("rates"), Mapping) else {}
    r_glass = _f(cfg.get("glassRatePerSqft") or (rates or {}).get("glassPerSqft"), 0.0)
    r_outer = _f(rates.get("outerPerRft") or cfg.get("outerRate"), 0.0)
    r_sash = _f(rates.get("sashPerRft") or cfg.get("sashRate"), 0.0)
    r_mull = _f(rates.get("mullionPerRft") or cfg.get("mullionRate"), 0.0)
    r_handle = _f(rates.get("handlePerPc") or cfg.get("handleRate"), 0.0)
    r_hinge = _f(rates.get("hingePerPc") or cfg.get("hingeRate"), 0.0)
    r_louver = _f(rates.get("louverPerSqft") or cfg.get("louverRate"), 0.0)
    r_fan = _f(rates.get("fanOpeningPerPc") or cfg.get("fanRate"), 0.0)

    items: list[dict[str, Any]] = []

    def add(key: str, label: str, qty_v: float, unit: str, rate: float, **extra: Any) -> None:
        if qty_v <= 0:
            return
        row = {
            "key": key,
            "label": label,
            "qty": round(qty_v, 3),
            "unit": unit,
            "rate": money_n(rate),
            "amount": money_n(qty_v * rate),
            "color": colour,
        }
        row.update({k: v for k, v in extra.items() if v not in (None, "")})
        items.append(row)

    if area_sqft > 0:
        add("glass", glass_label, round(area_sqft, 3), "sqft", r_glass, sizeMm=f"{glass_thk:g} mm", glassColour=glass_colour)

    # Outside fix mesh — ₹250/sft on vent area (default on)
    vent_mesh = None
    try:
        from WEOS.factory.mesh_addon import DEFAULT_MESH_RATES, vent_fix_mesh_for_line

        vent_mesh = vent_fix_mesh_for_line({
            **dict(cfg),
            "widthMm": width_mm,
            "heightMm": height_mm,
            "qty": qty,
            "mesh": cfg.get("mesh") if "mesh" in cfg else cfg.get("fixMesh", True),
            "meshRate": cfg.get("meshRate") or cfg.get("fixMeshRate") or (rates or {}).get("meshPerSqft"),
        })
    except Exception:
        vent_mesh = None
    if vent_mesh and float(vent_mesh.get("areaSqft") or 0) > 0:
        add(
            "fix_mesh",
            "Fix mesh (outside)",
            round(float(vent_mesh["areaSqft"]), 3),
            "sqft",
            float(vent_mesh.get("rate") or 250.0),
            placement="outside",
        )
    peri = 2.0 * (width_mm + height_mm)
    add("outer", f"Outer frame · {outer_name}", round(peri / MM_PER_FT, 3), "rft", r_outer, sizeMm=outer_name)
    if mode == "split":
        add("mullion", f"Mullion · {mullion_name}", round(height_mm / MM_PER_FT, 3), "rft", r_mull, sizeMm=mullion_name)
        if remain_fill == "top_hung":
            sash_peri = 2.0 * (right_w if louvers_side == "left" else left_w) + 2.0 * height_mm
            add("sash", f"Top-hung sash · {sash_name}", round(sash_peri / MM_PER_FT, 3), "rft", r_sash, sizeMm=sash_name)
            if handle_on:
                add("handle", f"Handle · {handle_name} (bottom)", 1, "pc", r_handle)
            add("hinge", f"{hinge_type.title()} hinges · {hinge_count} (top)", hinge_count, "pc", r_hinge)
        if louvers_fill == "louvers":
            lw = left_w if louvers_side == "left" else right_w
            add("louvers", "Horizontal louvers", round((lw * height_mm) / SQMM_PER_SQFT, 3), "sqft", r_louver)
    if exhaust:
        add("exhaust", f"Exhaust opening Ø{mm_n(fan_d)} mm", 1, "pc", r_fan, sizeMm=f"Ø{mm_n(fan_d)}")

    # Labour is based on physical area; billing minimum never changes materials,
    # drawings or actual manufacturing quantities. Supply-only excludes fitting.
    if not cfg.get("_legacyPricing"):
        for key, label in (("labourPerSqft", "Fabrication labour"),
                           ("installationPerSqft", "Installation")):
            if key == "installationPerSqft" and cfg.get("supplyOnly"):
                continue
            value = rates.get(key)
            if value is None:
                add(key, label, area_sqft, "sqft", 0)
            elif _f(value) > 0:
                add(key, label, area_sqft, "sqft", _f(value))
    extras = cfg.get("extras") if isinstance(cfg.get("extras"), list) else []
    extras_total = 0.0
    for ex in extras:
        if not isinstance(ex, Mapping):
            continue
        amt = money_n(ex.get("amount") or ex.get("value") or 0)
        extras_total += amt
    bom_total = money_n(sum(_f(it.get("amount")) for it in items) + extras_total)
    selling_per_unit = _f(cfg.get("manualRatePerUnit") or cfg.get("sellingRate") or cfg.get("sellingPerUnit"), 0.0)
    markup = cfg.get("markupPercent")
    if markup not in (None, "") and not cfg.get("layoutPreset"):
        from math import isfinite
        pct = float(markup)
        if not isfinite(pct) or not 0 <= pct <= 10000:
            raise ValueError("Enter a valid markup percentage.")
        if not items or any(not isfinite(float(row["rate"])) or row["rate"] <= 0 for row in items):
            raise ValueError("Ventilator material rates are incomplete. Complete costing before applying markup.")
        if bom_total <= 0 or billable <= 0:
            raise ValueError("Ventilator cost is unavailable.")
        selling_per_unit = money_n(bom_total * qty * (1 + pct / 100) / billable)
    selling_total = (money_n(bom_total * qty * (1 + pct / 100)) if markup not in (None, "") and not cfg.get("layoutPreset")
                     else money_n(selling_per_unit * billable) if selling_per_unit else money_n(0))

    left_role = louvers_fill if louvers_side == "left" else remain_fill
    right_role = remain_fill if louvers_side == "left" else louvers_fill
    panels = []
    if mode == "split":
        panels.append({
            "role": left_role,
            "label": left_role.replace("_", " ").upper(),
            "side": "left",
            "widthMm": mm_n(left_w),
            "heightMm": mm_n(height_mm),
        })
        panels.append({
            "role": right_role,
            "label": right_role.replace("_", " ").upper(),
            "side": "right",
            "widthMm": mm_n(right_w),
            "heightMm": mm_n(height_mm),
        })
    else:
        panels.append({
            "role": "glass",
            "label": "GLASS + FAN CUT",
            "side": "full",
            "widthMm": mm_n(width_mm),
            "heightMm": mm_n(height_mm),
        })

    result = {
        "productType": "bathroom_ventilator",
        "mode": mode,
        "widthMm": mm_n(width_mm),
        "heightMm": mm_n(height_mm),
        "leftWidthMm": mm_n(left_w),
        "rightWidthMm": mm_n(right_w),
        "louversSide": louvers_side,
        "louversFill": louvers_fill,
        "remainFill": remain_fill,
        "leftRole": left_role,
        "rightRole": right_role,
        "exhaust": bool(exhaust),
        "exhaustSide": exhaust_side,
        "fanDiameterMm": mm_n(fan_d),
        "colour": colour,
        "outerProfile": outer_name,
        "sashProfile": sash_name,
        "mullionProfile": mullion_name,
        "glassLabel": glass_label,
        "glassColour": glass_colour,
        "glassThicknessMm": glass_thk,
        "glassToughened": glass_tough,
        "handle": handle_on and remain_fill == "top_hung" and mode == "split",
        "handleName": handle_name,
        "handlePosition": "bottom",
        "hingeType": hinge_type,
        "hingeCount": hinge_count if (remain_fill == "top_hung" and mode == "split") else 0,
        "hingesPerDoor": hinge_count,
        "hingePosition": (
            _s(cfg.get("hingeSide") or cfg.get("hingePosition"), "top").lower()
            if _s(cfg.get("hingeSide") or cfg.get("hingePosition"), "top").lower() in ("left", "right", "top")
            else "top"
        ),
        "hardwareBrand": hw_brand,
        "hardwareOrigin": hw_origin,
        "panels": panels,
        "areaSqft": round(area_sqft, 4),
        "sectionSeries": cfg["sectionSeries"],
        # Private calculator response: persist these effective defaults with
        # the line, so the next catalogue change does not rewrite its settings.
        "pricingConfig": {k: cfg[k] for k in ("sectionSeries", "defaultSeries", "minimumBillingSqft",
                          "rates", "outerProfile", "sashProfile", "mullionProfile",
                          "outerFaceMm", "sashFaceMm", "mullionFaceMm") if k in cfg},
        "minimumBillingSqft": minimum,
        "billableAreaPerOpeningSqft": round(billable_area_unit, 4),
        "saleUnit": sale_unit,
        "billableQty": round(billable, 4),
        "fixMesh": vent_mesh,
        "meshCost": float((vent_mesh or {}).get("amountUnit") or 0.0),
        "items": items,
        "bomDetails": items,
        "extras": extras,
        "extrasTotal": money_n(extras_total),
        "bomTotal": bom_total,
        "manualRatePerUnit": money_n(selling_per_unit) if selling_per_unit else None,
        "sellingPerUnit": money_n(selling_per_unit),
        "sellingTotal": selling_total,
        "qty": qty,
    }
    if cfg.get("layoutPreset"):
        from WEOS.factory.ventilator_presets import apply_preset
        result = apply_preset(cfg, result)
        if markup not in (None, ""):
            pct = float(markup)
            if not math.isfinite(pct) or not 0 <= pct <= 10000:
                raise ValueError("Enter a valid markup percentage.")
            if result.get("missingClip") or any(row["rate"] <= 0 for row in result["items"]):
                raise ValueError("Ventilator material rates are incomplete. Complete costing before applying markup.")
            result["sellingTotal"] = money_n(result["bomTotal"] * qty * (1+pct/100))
            result["sellingPerUnit"] = money_n(result["sellingTotal"] / billable)
            result["manualRatePerUnit"] = result["sellingPerUnit"]
    return result


def _frame_d(x: float, y: float, w: float, h: float, t: float) -> str:
    x1, y1 = x + w, y + h
    xi0, yi0, xi1, yi1 = x + t, y + t, x1 - t, y1 - t
    return (
        f"M {x:.1f},{y:.1f} L {x1:.1f},{y:.1f} L {x1:.1f},{y1:.1f} L {x:.1f},{y1:.1f} Z "
        f"M {xi0:.1f},{yi0:.1f} L {xi0:.1f},{yi1:.1f} L {xi1:.1f},{yi1:.1f} L {xi1:.1f},{yi0:.1f} Z"
    )


def _miter_corners(parts: list[str], x: float, y: float, w: float, h: float, t: float, stroke: str, sw: float) -> None:
    x1, y1 = x + w, y + h
    for x0, y0, xi, yi in (
        (x, y, x + t, y + t),
        (x1, y, x1 - t, y + t),
        (x1, y1, x1 - t, y1 - t),
        (x, y1, x + t, y1 - t),
    ):
        parts.append(
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{xi:.1f}" y2="{yi:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw:.2f}" data-miter="1" data-frame-miter="45"/>'
        )


def _outer_frame(parts: list[str], x: float, y: float, w: float, h: float, t: float, stroke: str, sw: float) -> None:
    t = min(max(t, 2.6), w / 2.6, h / 2.6)
    parts.append(
        f'<path d="{_frame_d(x, y, w, h, t)}" fill="#f2f2f3" fill-rule="evenodd" '
        f'stroke="{stroke}" stroke-width="{sw:.2f}" data-outer-frame="1"/>'
    )
    _miter_corners(parts, x, y, w, h, t, stroke, sw)


def _sash_frame(parts: list[str], x: float, y: float, w: float, h: float, t: float, stroke: str, sw: float) -> None:
    t = min(max(t, 2.2), w / 2.8, h / 2.8)
    parts.append(
        f'<path d="{_frame_d(x, y, w, h, t)}" fill="#efefef" fill-rule="evenodd" '
        f'stroke="{stroke}" stroke-width="{sw:.2f}" data-sash="1" data-sash-miter="45"/>'
    )
    _miter_corners(parts, x, y, w, h, t, stroke, sw)


def _mullion_90(parts: list[str], x: float, y: float, t: float, h: float, stroke: str, sw: float) -> None:
    parts.append(
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{t:.1f}" height="{h:.1f}" fill="#e8e8ea" '
        f'stroke="{stroke}" stroke-width="{sw:.2f}" data-mullion="1" data-mullion-joint="90"/>'
    )


def _louvers(parts: list[str], x: float, y: float, w: float, h: float, stroke: str) -> None:
    gap = max(min(h * 0.08, 10.0), 5.5)
    blade = max(min(h * 0.055, 7.0), 3.2)
    y_cur = y + blade
    while y_cur + blade < y + h - 1.0:
        parts.append(
            f'<rect x="{x:.1f}" y="{y_cur:.1f}" width="{w:.1f}" height="{blade:.1f}" '
            f'fill="#d8d8dc" stroke="{stroke}" stroke-width="0.45" data-louver="1"/>'
        )
        y_cur += blade + gap


def _handle_bottom(parts: list[str], x: float, y_bot: float, w: float, stile_t: float) -> None:
    """Casement-style lever on the bottom-rail / glass meeting (not a centre dot)."""
    cx = x + w / 2.0
    cy = y_bot
    rx = max(min(stile_t * 0.55, 7.2), 3.4)
    ry = max(min(stile_t * 0.90, 11.5), 5.2)
    sw = 0.70
    stroke = "#222"
    parts.append(
        f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
        f'fill="#ffffff" fill-opacity="0.35" stroke="{stroke}" stroke-width="{sw:.2f}" '
        f'data-handle="1" data-handle-pos="bottom" data-handle-kind="casement"/>'
    )
    parts.append(
        f'<circle cx="{cx:.1f}" cy="{cy + ry * 0.32:.1f}" r="{max(rx * 0.28, 1.4):.1f}" '
        f'fill="none" stroke="{stroke}" stroke-width="{sw * 0.8:.2f}"/>'
    )
    arm = max(min(w * 0.22, 28.0), 12.0)
    bar_h = max(min(stile_t * 0.28, 4.8), 2.4)
    ly = cy - ry * 0.35
    parts.append(
        f'<rect x="{cx:.1f}" y="{ly - bar_h / 2:.1f}" width="{arm:.1f}" height="{bar_h:.1f}" '
        f'rx="{bar_h / 2:.1f}" fill="none" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
    )
    parts.append(
        f'<circle cx="{cx:.1f}" cy="{ly:.1f}" r="{bar_h * 0.7:.1f}" '
        f'fill="#ffffff" fill-opacity="0.35" stroke="{stroke}" stroke-width="{sw:.2f}"/>'
    )


def _top_hinges(
    parts: list[str],
    x: float,
    y: float,
    w: float,
    t: float,
    count: int,
    stroke: str,
    *,
    gap_y: float | None = None,
    leaf_w_mm: float | None = None,
    stile_t_mm: float | None = None,
    scale: float = 1.0,
) -> None:
    """Top-hung hinges: horizontal capsule centred on the outer | sash head gap."""
    count = min(max(int(count), 2), 4)
    sc = max(float(scale), 1e-6)
    span_mm = float(leaf_w_mm) if leaf_w_mm and leaf_w_mm > 0 else (w / sc)
    stile_mm = float(stile_t_mm) if stile_t_mm and stile_t_mm > 0 else (t / sc)
    hw_mm, hh_mm = hinge_capsule_size_mm(span_mm, stile_mm, orientation="horizontal")
    hw, hh = max(hw_mm * sc, 2.4), max(hh_mm * sc, 0.9)
    cy = float(gap_y) if gap_y is not None else float(y)
    for x_mm in hinge_centers_span_mm(span_mm, count):
        cx = x + x_mm * sc
        parts.append(
            casement_hinge_svg(
                cx,
                cy,
                w=hw,
                h=hh,
                stroke=stroke,
                stroke_width=0.55,
                extra_attrs='data-hinge-style="casement" data-hinge-pos="top"',
            )
        )


def _stile_hinges(
    parts: list[str],
    y: float,
    h: float,
    count: int,
    stroke: str,
    *,
    gap_x: float,
    leaf_h_mm: float,
    stile_t_mm: float,
    scale: float,
    pos: str,
) -> None:
    """Side-hung ventilator hinges: vertical capsule on the stile | frame gap."""
    count = min(max(int(count), 2), 4)
    sc = max(float(scale), 1e-6)
    span_mm = max(float(leaf_h_mm), 40.0)
    stile_mm = max(float(stile_t_mm), 4.0)
    hw_mm, hh_mm = hinge_capsule_size_mm(span_mm, stile_mm, orientation="vertical")
    hw, hh = max(hw_mm * sc, 0.9), max(hh_mm * sc, 2.4)
    for y_mm in hinge_centers_mm(span_mm, count):
        cy = y + y_mm * sc
        parts.append(
            casement_hinge_svg(
                gap_x,
                cy,
                w=hw,
                h=hh,
                stroke=stroke,
                stroke_width=0.55,
                extra_attrs=f'data-hinge-style="casement" data-hinge-pos="{pos}"',
            )
        )


def _fan_opening(parts: list[str], cx: float, cy: float, d: float, stroke: str) -> None:
    r = max(d / 2.0, 8.0)
    box = r * 1.18
    parts.append(
        f'<rect x="{cx - box:.1f}" y="{cy - box:.1f}" width="{box * 2:.1f}" height="{box * 2:.1f}" '
        f'fill="#fafafa" stroke="{stroke}" stroke-width="0.7" data-fan-box="1"/>'
    )
    parts.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#fff" stroke="{stroke}" '
        f'stroke-width="0.85" data-fan="1" data-fan-dia="{d:.0f}"/>'
    )
    for ang_off in (0.0, 45.0):
        rad = math.radians(ang_off)
        x2 = cx + math.cos(rad) * r * 0.88
        y2 = cy + math.sin(rad) * r * 0.88
        x3 = cx - math.cos(rad) * r * 0.88
        y3 = cy - math.sin(rad) * r * 0.88
        parts.append(
            f'<line x1="{x2:.1f}" y1="{y2:.1f}" x2="{x3:.1f}" y2="{y3:.1f}" '
            f'stroke="#888" stroke-width="0.55" data-fan-blade="1"/>'
        )


def _glass_with_cutout(
    parts: list[str],
    x: float,
    y: float,
    w: float,
    h: float,
    cx: float,
    cy: float,
    d: float,
    fill: str,
    stroke: str,
) -> None:
    r = max(d / 2.0, 6.0)
    d_path = (
        f"M {x:.1f},{y:.1f} L {x + w:.1f},{y:.1f} L {x + w:.1f},{y + h:.1f} L {x:.1f},{y + h:.1f} Z "
        f"M {cx - r:.1f},{cy:.1f} A {r:.1f},{r:.1f} 0 1 0 {cx + r:.1f},{cy:.1f} "
        f"A {r:.1f},{r:.1f} 0 1 0 {cx - r:.1f},{cy:.1f} Z"
    )
    parts.append(
        f'<path d="{d_path}" fill="{fill}" fill-rule="evenodd" stroke="none" data-glass="1" data-fan-cut="1"/>'
    )
    parts.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="{stroke}" '
        f'stroke-width="0.9" data-fan="1" data-fan-dia="{d:.0f}"/>'
    )


def ventilator_svg(cfg: Mapping[str, Any], quote: Mapping[str, Any] | None = None) -> str:
    """Elevation SVG used by live canvas and customer PDF (identical)."""
    from WEOS.factory.svg_export import CAD_DIMENSION_REVISION, _dim_line_h, _dim_line_v

    q = quote if isinstance(quote, Mapping) and quote else compute_ventilator(cfg)
    if q.get("presetPlan"):
        from WEOS.factory.ventilator_presets import preset_svg
        return preset_svg(cfg,q)
    width = _f(q.get("widthMm"), 600)
    height = _f(q.get("heightMm"), 450)
    if width <= 0 or height <= 0:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="140">'
            '<text x="16" y="80" font-size="14">Ventilator — set width / height</text></svg>'
        )
    mode = _s(q.get("mode"), "split")
    colour = _s(q.get("colour"), "matt_black")
    glass_col = _s(q.get("glassColour"), "frosted").lower()
    frost = "frost" in glass_col
    glass_fill = "rgba(210, 212, 218, 0.55)" if frost else "rgba(170, 205, 230, 0.28)"
    stroke = "#1a1a1a"
    sw = 0.55
    margin = 18.0
    elev_h = 210.0
    scale = elev_h / max(height, 1.0)
    elev_w = max(width * scale, 140.0)
    # Face sizes from 50mm_casement_prestige (elevation = face, not depth).
    outer_face = _f(cfg.get("outerFaceMm") or q.get("outerFaceMm"), DEFAULT_OUTER_FACE_MM) or DEFAULT_OUTER_FACE_MM
    sash_face = _f(cfg.get("sashFaceMm") or q.get("sashFaceMm"), DEFAULT_SASH_FACE_MM) or DEFAULT_SASH_FACE_MM
    mull_face = _f(cfg.get("mullionFaceMm") or q.get("mullionFaceMm"), DEFAULT_MULLION_FACE_MM) or DEFAULT_MULLION_FACE_MM
    frame_t = max(outer_face * scale, 5.0)
    sash_t = max(sash_face * scale * 0.55, 4.2)
    # Visible mullion body between bays = face − 2×20 mm wings
    mull_body = max(mull_face - 2.0 * CASEMENT_WING_MM, DEFAULT_MULLION_FACE_MM - 40.0)
    mull_t = max(mull_body * scale, 4.0)
    fan_d_mm = _f(q.get("fanDiameterMm"), 200)
    fan_d_px = max(fan_d_mm * scale, 18.0)
    svg_w = elev_w + margin * 2 + 36
    svg_h = elev_h + margin + 52
    left_w_mm = _f(q.get("leftWidthMm"), width / 2)
    left_w = left_w_mm * scale
    right_w = elev_w - left_w
    left_role = _s(q.get("leftRole"), "glass")
    right_role = _s(q.get("rightRole"), "top_hung")
    exhaust = bool(q.get("exhaust"))
    exhaust_side = _s(q.get("exhaustSide"), "center")
    if mode=="split" and exhaust and "louvers" in (left_role,right_role):
        return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="110"><text x="10" y="30" font-size="11">HOLD: legacy fan/louver layout requires a separate bay.</text><text x="10" y="52" font-size="11">Edit with the casement ventilator presets.</text></svg>'
    hinge_n = _i(q.get("hingeCount") or q.get("hingesPerDoor"), 2)
    handle_on = bool(q.get("handle"))
    hinge_pos = _s(q.get("hingePosition") or q.get("hingeSide"), "top").lower()
    if hinge_pos not in ("top", "left", "right"):
        hinge_pos = "top"

    # Outside fix mesh pattern (drawn slightly oversized so it reads outside the frame)
    mesh_cell = 7.0
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w:.1f}" height="{svg_h:.1f}" '
        f'viewBox="0 0 {svg_w:.1f} {svg_h:.1f}" data-model-system="ventilator" data-weos-dimension-style="{CAD_DIMENSION_REVISION}" '
        f'data-product-type="bathroom_ventilator" data-mode="{escape(mode)}" '
        f'data-corner-markers="0" data-outer-miter="45" data-mullion-joint="90" '
        f'data-fan-dia="{mm_n(fan_d_mm)}">',
        f"<title>Bathroom ventilator {mm_n(width)}×{mm_n(height)}</title>",
        '<defs>'
        f'<pattern id="ventFixMesh" patternUnits="userSpaceOnUse" width="{mesh_cell:.1f}" height="{mesh_cell:.1f}">'
        f'<path d="M0,0 L{mesh_cell:.1f},{mesh_cell:.1f} M{mesh_cell:.1f},0 L0,{mesh_cell:.1f}" '
        f'stroke="#2a2a2a" stroke-width="0.55" stroke-opacity="0.5"/></pattern>'
        '</defs>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{margin}" y="16" font-size="11" font-family="sans-serif" fill="#222">'
        f'Bathroom ventilator · {mm_n(width)}×{mm_n(height)} mm · {escape(colour.replace("_", " "))}'
        f' · {escape(_s(q.get("glassLabel"), DEFAULT_GLASS_LABEL))}</text>',
    ]
    x0 = margin
    y0 = 26.0
    pivot_rows = []
    # Outside fix mesh — overhang the outer frame so it reads as external
    if q.get("fixMesh") or q.get("meshCost"):
        out_pad = max(frame_t * 0.55, 3.5)
        parts.append(
            f'<rect x="{x0 - out_pad:.1f}" y="{y0 - out_pad:.1f}" '
            f'width="{elev_w + 2 * out_pad:.1f}" height="{elev_h + 2 * out_pad:.1f}" '
            f'fill="url(#ventFixMesh)" stroke="#2b2b2b" stroke-width="0.7" stroke-dasharray="3 2" '
            f'data-mesh="vent_fix" data-mesh-outside="1"/>'
        )

    if mode == "full_cutout":
        gx, gy, gw, gh = x0 + frame_t, y0 + frame_t, elev_w - 2 * frame_t, elev_h - 2 * frame_t
        cx, cy = x0 + elev_w / 2.0, y0 + elev_h * 0.46
        _glass_with_cutout(parts, gx, gy, gw, gh, cx, cy, fan_d_px, glass_fill, stroke)
        _outer_frame(parts, x0, y0, elev_w, elev_h, frame_t, stroke, sw)
        parts.append(
            f'<text x="{x0 + elev_w / 2:.1f}" y="{y0 + elev_h / 2 + fan_d_px * 0.7:.1f}" text-anchor="middle" '
            f'font-size="9" font-family="sans-serif" fill="#555">FAN Ø{mm_n(fan_d_mm)}</text>'
        )
    else:
        # Fix/louvers first, outer + 90° mullion, then top-hung sash on top so
        # 10 mm overlap hides back members only in the overlap zone.
        lx, rx = x0 + frame_t, x0 + left_w + mull_t / 2.0
        inner_y = y0 + frame_t
        inner_h = elev_h - 2 * frame_t
        left_inner_w = max(left_w - frame_t - mull_t / 2.0, 8.0)
        right_inner_w = max(elev_w - left_w - frame_t - mull_t / 2.0, 8.0)
        ov_px = TOP_HUNG_OVERLAP_MM * scale
        hung: list[tuple[str, float, float, str]] = []

        def _fix_bay(role: str, bx: float, bw: float, side: str) -> None:
            if role == "top_hung":
                hung.append((role, bx, bw, side))
                return
            parts.append(
                f'<rect x="{bx:.1f}" y="{inner_y:.1f}" width="{bw:.1f}" height="{inner_h:.1f}" '
                f'fill="{glass_fill}" stroke="none" data-glass="1" data-bay="{side}"/>'
            )
            if role == "louvers":
                _louvers(parts, bx + 1.5, inner_y + 1.5, bw - 3.0, inner_h - 3.0, stroke)

        def _top_hung_sash(bx: float, bw: float, side: str) -> tuple[float, float, float, float]:
            sx = max(bx - ov_px, x0)
            sy = max(inner_y - ov_px, y0)
            swd = bw + ov_px * 2.0
            sh = inner_h + ov_px * 2.0
            if sx + swd > x0 + elev_w:
                swd = x0 + elev_w - sx
            if sy + sh > y0 + elev_h:
                sh = y0 + elev_h - sy
            pivot_rows.append((f"v{side}", sx, sx+swd, sy, sy+sh, hinge_pos))
            parts.append(f'<g data-motion-part="v{side}">')
            parts.append(
                f'<rect x="{sx + sash_t:.1f}" y="{sy + sash_t:.1f}" '
                f'width="{max(swd - 2 * sash_t, 4):.1f}" height="{max(sh - 2 * sash_t, 4):.1f}" '
                f'fill="{glass_fill}" stroke="none" data-glass="1" data-bay="{side}" '
                f'data-sash-overlap-mm="{TOP_HUNG_OVERLAP_MM:g}"/>'
            )
            _sash_frame(parts, sx, sy, swd, sh, sash_t, stroke, sw)
            if handle_on:
                _handle_bottom(parts, sx + sash_t, sy + sh - sash_t, max(swd - 2 * sash_t, 8), sash_t)
            parts.append("</g>")
            # Hinges on the configured stile/rail. No centre stroke through the glass.
            leaf_h_mm = sh / max(scale, 1e-6)
            stile_mm = 50.0 * 0.85
            if hinge_pos in ("left", "right"):
                frame_face = (x0 + elev_w - frame_t) if hinge_pos == "right" else (x0 + frame_t)
                sash_face = (sx + swd) if hinge_pos == "right" else sx
                if abs(sash_face - frame_face) > frame_t * 2.5:
                    gap_x = sash_face
                else:
                    gap_x = hinge_gap_axis(
                        sash_face, frame_face,
                        toward_frame=1.0 if hinge_pos == "right" else -1.0,
                    )
                _stile_hinges(
                    parts, sy, sh, hinge_n, stroke,
                    gap_x=gap_x,
                    leaf_h_mm=leaf_h_mm,
                    stile_t_mm=stile_mm,
                    scale=scale,
                    pos=hinge_pos,
                )
            else:
                # SVG y-down: sash top vs outer-frame inner head.
                _top_hinges(
                    parts, sx, sy, swd, sash_t, hinge_n, stroke,
                    gap_y=hinge_gap_axis(sy, y0 + frame_t, toward_frame=-1.0),
                    leaf_w_mm=swd / max(scale, 1e-6),
                    stile_t_mm=stile_mm,
                    scale=scale,
                )
            return sx, sy, swd, sh

        _fix_bay(left_role, lx, left_inner_w, "left")
        _fix_bay(right_role, rx, right_inner_w, "right")

        fan_on_hung = False
        fcx = fcy = fan_draw = 0.0
        if exhaust and exhaust_side != "":
            if exhaust_side == "left":
                fcx = lx + left_inner_w / 2.0
                fan_on_hung = left_role == "top_hung"
            elif exhaust_side == "right":
                fcx = rx + right_inner_w / 2.0
                fan_on_hung = right_role == "top_hung"
            else:
                fcx = x0 + elev_w / 2.0
                fan_on_hung = left_role == "top_hung" or right_role == "top_hung"
            fcy = inner_y + min(max(fan_d_px * 0.70, 18.0), inner_h * 0.38)
            fan_draw = min(fan_d_px, min(left_inner_w, right_inner_w, inner_h) * 0.72)
            if not fan_on_hung:
                _fan_opening(parts, fcx, fcy, fan_draw, stroke)

        _outer_frame(parts, x0, y0, elev_w, elev_h, frame_t, stroke, sw)
        _mullion_90(parts, x0 + left_w - mull_t / 2.0, y0 + frame_t, mull_t, elev_h - 2 * frame_t, stroke, sw)
        mx0 = x0 + left_w - mull_t / 2.0
        mx1 = mx0 + mull_t
        parts.append(
            f'<line x1="{mx0:.1f}" y1="{y0 + frame_t:.1f}" x2="{mx1:.1f}" y2="{y0 + frame_t:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw:.2f}" data-mullion-t="1"/>'
        )
        parts.append(
            f'<line x1="{mx0:.1f}" y1="{y0 + elev_h - frame_t:.1f}" x2="{mx1:.1f}" y2="{y0 + elev_h - frame_t:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw:.2f}" data-mullion-t="1"/>'
        )

        for _role, bx, bw, side in hung:
            _top_hung_sash(bx, bw, side)
        if exhaust and fan_on_hung:
            owner = next((row[0] for row in pivot_rows if row[1] <= fcx <= row[2]), "")
            if owner:
                parts.append(f'<g data-motion-part="{owner}">')
            _fan_opening(parts, fcx, fcy, fan_draw, stroke)
            if owner:
                parts.append("</g>")

        parts.append(
            f'<text x="{lx + left_inner_w / 2:.1f}" y="{y0 + elev_h / 2:.1f}" text-anchor="middle" '
            f'font-size="11" font-family="sans-serif" font-weight="700" fill="#0b3d7a">'
            f'{escape(left_role.replace("_", " ").upper())}</text>'
        )
        parts.append(
            f'<text x="{rx + right_inner_w / 2:.1f}" y="{y0 + elev_h / 2:.1f}" text-anchor="middle" '
            f'font-size="11" font-family="sans-serif" font-weight="700" fill="#0b3d7a">'
            f'{escape(right_role.replace("_", " ").upper())}</text>'
        )
        # Draw from the actual clear edges; the mullion's width stays unmarked.
        for left, span in ((lx, left_inner_w), (rx, right_inner_w)):
            _dim_line_h(parts, tx=float, ty=float, x0=left, x1=left + span, y=y0 + elev_h + 9,
                        text=str(mm_n(span * width / elev_w)), text_y=y0 + elev_h + 17, font=10)
    _dim_line_h(parts, tx=float, ty=float, x0=x0, x1=x0 + elev_w, y=y0 + elev_h + 23,
                text=f"{mm_n(width)} mm", text_y=y0 + elev_h + 31, font=10)
    _dim_line_v(parts, tx=float, ty=float, y0=y0, y1=y0 + elev_h, x=x0 + elev_w + 15,
                text=f"{mm_n(height)} mm", text_x=x0 + elev_w + 24, font=10)
    from WEOS.factory.operable_preview import pivot_preview, named_section_pair
    meta = pivot_preview(pivot_rows, x_scale=elev_w/width, y_scale=scale, baseline=svg_h-15)
    if meta:
        _, depth = named_section_pair(cfg.get("sashProfile") or q.get("sashProfile") or DEFAULT_SASH)
        if depth > 0:
            rows = "|".join(f"{key} {depth*(elev_w/width):.5f} {top:.5f} {bottom:.5f}"
                            for key, _, _, top, bottom, _ in pivot_rows)
            meta += f' data-motion-profiles="{rows}"'
        parts[0] = parts[0][:-1] + meta + ">"
    parts.append("</svg>")
    from WEOS.factory.powder_finishes import colour_structure
    return colour_structure("\n".join(parts), None if cfg.get("cadPreview") or str(cfg.get("frameMaterial")).lower() == "upvc" else cfg.get("colour"), "ventilator")
