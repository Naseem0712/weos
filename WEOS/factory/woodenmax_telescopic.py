"""Customer-safe budget and CAD for the WoodenMax 16×45 telescopic calculator."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import math
import re
from typing import Literal
from xml.etree import ElementTree

from pydantic import BaseModel, ConfigDict, Field

from WEOS.factory.glass_partition_engine import (
    SQMM_PER_SQFT,
    compute_partition,
    partition_catalogue,
    partition_glass_library_item,
    partition_library_rate,
    partition_svg,
)

LAYOUTS = ("1+1", "1+2", "1+3", "1+4", "1+5", "2+2")
FINISHES = {"matt_black": "Matt Black", "brush_gold": "Brushed Gold", "rose_gold": "Rose Gold"}
CLEAR_GLASS = {
    "4mm_toughened": (4, "4 mm Clear Toughened"),
    "5mm_clear_toughened": (5, "5 mm Clear Toughened"),
    "6mm_toughened": (6, "6 mm Clear Toughened"),
    "8mm_toughened": (8, "8 mm Clear Toughened"),
    "10mm_toughened": (10, "10 mm Clear Toughened"),
}
API_VERSION = 2
PANEL_PREFERRED_MIN, PANEL_PREFERRED_MAX, PANEL_MAX = 762.0, 1066.8, 1219.2
ONE_PLUS_ONE_MAX = 1828.8
DEFAULT_GLASS = "fluted_8_clear"
DEFAULT_FINISH = "brush_gold"
FIT_PER_OPENING = {"hyderabad": Decimal("4000"), "telangana": Decimal("6000")}
PUBLIC_SERVICE_AREAS = (
    ("hyderabad", "Hyderabad · Supply + fitting"),
    ("telangana", "Rest of Telangana · Supply + fitting"),
    ("outside_telangana", "Outside Telangana · Delivery only"),
)
PRESET_LABELS = {
    "plain": "Clean full-panel glass",
    "double-divider": "Double divider · brown fluted middle band",
    "mixed-fluted": "Alternate clear and brown fluted panels",
}
PRESET_GLASS = ("fluted_8_clear", "8mm_toughened")
# Indicative display only; these are not powder catalogue or supplier codes.
FINISH_INK = {"matt_black": "#32363b", "brush_gold": "#b69557", "rose_gold": "#b77e72"}
WIDTH_MIN, WIDTH_MAX, PUBLIC_STOCK_CAP = 450, 7000, 4572
HEIGHT_MIN, HEIGHT_MAX = 600, 2500
QTY_MAX = 20

SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_TAGS = {"svg", "title", "defs", "marker", "path", "g", "rect", "circle", "line", "text", "polygon", "polyline", "ellipse", "tspan"}
LOCAL_PAINT = re.compile(r"url\(#[A-Za-z][A-Za-z0-9_-]*\)")


class TelescopicPricingUnavailable(RuntimeError):
    """Budget cannot be returned without complete approved WEOS pricing."""


class WoodenMaxTelescopicPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    width: float = Field(ge=WIDTH_MIN, le=WIDTH_MAX)
    height: float = Field(ge=HEIGHT_MIN, le=HEIGHT_MAX)
    configuration: Literal["auto", "1+1", "1+2", "1+3", "1+4", "1+5", "2+2"]
    glass: str = Field(default=DEFAULT_GLASS, max_length=36, pattern=r"^[a-z0-9_]+$")
    finish: Literal["matt_black", "brush_gold", "rose_gold"] = DEFAULT_FINISH
    qty: int = Field(default=1, ge=1, le=QTY_MAX)
    stackSide: Literal["left", "right"] = "right"
    serviceArea: Literal["hyderabad", "telangana", "outside_telangana", "outside_hyderabad"] = "hyderabad"
    designPreset: Literal["plain", "double-divider", "mixed-fluted"] = "plain"


def _glass_basis():
    options = {key: {"id": key, "thicknessMm": mm, "label": label} for key, (mm, label) in CLEAR_GLASS.items()}
    for mm, colors in partition_catalogue()["flutedRates"].items():
        # Stable, controlled client identifiers, not arbitrary library paths.
        if mm not in ("6", "8"):
            continue
        for color in ("clear", "grey", "black", "brown"):
            if color in colors:
                key = f"fluted_{mm}_{color}"
                options[key] = {"id": key, "thicknessMm": int(mm), "label": f"{mm} mm {color.title()} Fluted"}
    return options


def _positive_glass_rate(spec):
    key = spec["id"]
    if key in CLEAR_GLASS:
        item = partition_glass_library_item(key, spec["thicknessMm"])
        if not item.get("toughened"):
            return False
        rate = partition_library_rate(item)
    else:
        _, thick, color = key.split("_")
        rate = partition_catalogue()["flutedRates"][thick].get(color)
    return rate is not None and math.isfinite(rate) and rate > 0


def _preset_available(preset, glass_ids):
    if preset == "plain":
        return list(glass_ids)
    if "fluted_8_brown" not in glass_ids or (preset == "mixed-fluted" and "8mm_toughened" not in glass_ids):
        return []
    return [key for key in PRESET_GLASS if key in glass_ids]


def _native_design(preset, kit):
    """Only server-authored inputs cross into the custom fabrication engine."""
    n = kit["fixed"] + kit["sliding"]
    brown = {"type": "fluted", "thickness": 8, "colour": "brown"}
    clear = {"type": "plain", "thickness": 8, "colour": "clear"}
    panels = {}
    for i in range(1, n + 1):
        if preset == "double-divider":
            # 35% from the top; split the lower zone again at ~65% overall.
            panels[f"P{i}"] = {
                "dividers": [
                    {"zone": "1", "axis": "horizontal", "start": 35, "end": 35},
                    {"zone": "1B", "axis": "horizontal", "start": 46.15, "end": 46.15},
                ],
                "glass": {"1BA": brown},
            }
        elif preset == "mixed-fluted":
            panels[f"P{i}"] = {"glass": {"1": clear if i % 2 else brown}}
        else:
            # Inherited zone goes through the native clipped fluted-glass hatch.
            panels[f"P{i}"] = {"glass": {"1": {"type": "inherit"}}}
    return {"panels": panels}


def _finish_svg(svg, finish):
    # Update only generated structural fills and the inner divider linework;
    # never tint glazing, dimensions, the white background or quote metadata.
    ink = FINISH_INK[finish]
    def tint(match):
        tag = match[0]
        if any(a in tag for a in ('data-profile-coat=', 'data-track="cover"', 'data-track="top"', 'data-collar-angle=')):
            return re.sub(r'\bfill="(?!none\b)[^"]*"', f'fill="{ink}"', tag, count=1)
        if tag.startswith("<path ") and 'stroke="#ececef"' in tag:
            return tag.replace('stroke="#ececef"', f'stroke="{ink}"', 1)
        return tag
    return re.sub(r"<(?:rect|path)\b[^>]*>", tint, svg)


def _public_fabrication(quote):
    zones = {}
    for p in quote.get("glassCuts", ()):
        zones.setdefault(p["panel"], []).append({
            "label": p["zone"], "glassLabel": p["name"], "widthMm": p["widthMm"],
            "heightMm": p["heightMm"], "quantity": p["qty"],
        })
    panels = [{
        "label": p["label"], "role": p["role"], "xMm": p["xMm"],
        "widthMm": p["widthMm"], "heightMm": p["heightMm"], "zones": zones.get(p["label"], []),
    } for p in quote.get("panels", ())]
    cuts = [{
        "label": p["profile"], "panel": p["panel"], "lengthMm": p["length_mm"],
        "quantity": p["quantity"], "angle": p["angle"], "templateRequired": bool(p.get("templateRequired")),
    } for p in quote.get("cuts", ())]
    return {"panels": panels, "profileCuts": cuts, "surveyRequired": True}


def _stock_opening_limit(basis):
    return min(PUBLIC_STOCK_CAP, max(float(ft) for ft in basis["trackStockFt"]) * 304.8)


def _nominal_panel_width(width, kit, basis):
    overlap = float(basis["overlapMm"])
    clear_opening = width - float(basis["movementGapMm"])
    if kit.get("centre"):
        return (clear_opening / 2 + overlap) / 2
    return (clear_opening + overlap * kit["sliding"]) / (kit["fixed"] + kit["sliding"])


def _select_layout(width, requested, basis):
    candidates = LAYOUTS[:-1] if requested == "auto" else (requested,)
    for key in candidates:
        kit = basis["kits"].get(key)
        if not kit or (key == "1+1" and width > ONE_PLUS_ONE_MAX + 1e-6):
            continue
        panel_width = _nominal_panel_width(width, kit, basis)
        # 2.5 ft is a planning target, not a minimum: small openings and
        # deliberately chosen multi-panel designs can still be priced.
        ceiling = PANEL_MAX if key == "1+5" else PANEL_PREFERRED_MAX
        if panel_width <= ceiling:
            return key
    raise ValueError("This layout does not fit the opening width; select Auto layout or request a measured quote.")


def telescopic_public_options():
    basis = partition_catalogue()
    glass = []
    for spec in _glass_basis().values():
        try:
            if _positive_glass_rate(spec):
                glass.append(spec)
        except (ValueError, FileNotFoundError):
            continue
    if not glass:
        raise TelescopicPricingUnavailable()
    ids = [g["id"] for g in glass]
    return {
        "apiVersion": API_VERSION,
        "profile": "16 × 45 mm",
        "layoutSizing": {"autoConfiguration": "auto", "maxStockOpeningWidthMm": _stock_opening_limit(basis),
                         "maxOpeningWidthMm": WIDTH_MAX,
                         "preferredPanelWidthMinMm": PANEL_PREFERRED_MIN,
                         "preferredPanelWidthMaxMm": PANEL_PREFERRED_MAX, "maxPanelWidthMm": PANEL_MAX,
                         "onePlusOneMaxOpeningWidthMm": ONE_PLUS_ONE_MAX},
        "configurations": [
            {"id": key, "label": ("2 fixed + 2 sliding · centre opening" if key == "2+2" else f"{key} · 1 fixed + {basis['kits'][key]['sliding']} sliding"), "fixedPanels": basis["kits"][key]["fixed"], "slidingPanels": basis["kits"][key]["sliding"]}
            for key in LAYOUTS if key in basis["kits"]
        ],
        "glasses": glass,
        "finishes": [{"id": k, "label": label} for k, label in FINISHES.items() if k in basis["finishes"]],
        "serviceAreas": [{"id": key, "label": label} for key, label in PUBLIC_SERVICE_AREAS],
        "designPresets": [
            {"id": key, "label": label, "allowedGlasses": usable}
            for key, label in PRESET_LABELS.items() if (usable := _preset_available(key, ids))
        ],
        "defaults": {"configuration": "1+2", "glass": DEFAULT_GLASS if DEFAULT_GLASS in ids else ids[0],
                     "finish": DEFAULT_FINISH, "qty": 1, "stackSide": "right", "serviceArea": "hyderabad",
                     "designPreset": "plain"},
        "limits": {"widthMinMm": WIDTH_MIN, "widthMaxMm": WIDTH_MAX, "heightMinMm": HEIGHT_MIN, "heightMaxMm": HEIGHT_MAX, "qtyMax": QTY_MAX},
    }


def _validate_svg(svg: str):
    """Fail closed rather than serving richer future/vendor drawings publicly."""
    if len(svg.encode("utf-8")) > 200_000 or "<!" in svg or "<?" in svg:
        raise TelescopicPricingUnavailable()
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        raise TelescopicPricingUnavailable() from exc
    if root.tag != SVG_NS + "svg":
        raise TelescopicPricingUnavailable()
    for node in root.iter():
        if not node.tag.startswith(SVG_NS) or node.tag[len(SVG_NS):] not in SVG_TAGS:
            raise TelescopicPricingUnavailable()
        for name, value in node.attrib.items():
            if name.startswith("{") or name.lower().startswith("on") or name.lower() in {"style", "href", "src"}:
                raise TelescopicPricingUnavailable()
            if "url(" in value.lower() and not LOCAL_PAINT.fullmatch(value):
                raise TelescopicPricingUnavailable()
    return svg


def telescopic_public_preview(body: WoodenMaxTelescopicPreviewBody):
    basis = partition_catalogue()
    configuration = _select_layout(body.width, body.configuration, basis)
    measured = body.width > _stock_opening_limit(basis)
    if body.finish not in basis["finishes"]:
        raise ValueError("Unsupported finish")
    glass = _glass_basis().get(body.glass)
    if not glass:
        raise ValueError("Unsupported glass")
    try:
        glass_priced = _positive_glass_rate(glass)
    except (ValueError, FileNotFoundError) as exc:
        raise TelescopicPricingUnavailable() from exc
    if not glass_priced:
        raise TelescopicPricingUnavailable()

    if body.designPreset != "plain":
        if body.glass not in PRESET_GLASS:
            raise ValueError("This design requires compatible clear 8 mm glass")
        options = _glass_basis()
        required = ["fluted_8_brown"]
        if body.designPreset == "mixed-fluted":
            required.append("8mm_toughened")
        try:
            if not all(key in options and _positive_glass_rate(options[key]) for key in required):
                raise TelescopicPricingUnavailable()
        except (ValueError, FileNotFoundError) as exc:
            raise TelescopicPricingUnavailable() from exc

    fitting_per_set = FIT_PER_OPENING.get(body.serviceArea, Decimal("0"))
    fitting_amount = fitting_per_set * body.qty
    supply_only = fitting_per_set == 0
    cfg = {
        "partitionConfig": configuration,
        "widthMm": body.width,
        "heightMm": body.height,
        "qty": body.qty,
        "glassId": body.glass,
        "glassThicknessMm": glass["thicknessMm"],
        "colour": body.finish,
        "doorSide": "left" if body.stackSide == "right" else "right",  # Engine door side is opposite the stacking bank.
        "partitionSupplyOnly": True,  # Public fitting is a separate final selling add-on.
        "partitionDesign": _native_design(body.designPreset, basis["kits"][configuration]),
        "saleUnit": "opening",
        "partitionSetup": {"markupPercent": 100},
    }
    quote = compute_partition(cfg, geometry_only=True) if measured else compute_partition(cfg)
    supply = None if measured else Decimal(str(quote["sellingTotal"]))
    if not measured and (not quote["costComplete"] or not supply.is_finite() or supply <= 0):
        raise TelescopicPricingUnavailable()
    panel_width = quote["panelWidthMm"]
    ceiling = PANEL_MAX if configuration == "1+5" else PANEL_PREFERRED_MAX
    if panel_width > ceiling:
        raise ValueError("This layout exceeds the supported panel width; request a measured quote.")
    total = None if measured else supply + fitting_amount

    def money(n):
        return float(n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    try:
        installed_kg = Decimal(str(quote["windowUnitWeight"]["totalKg"]))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        installed_kg = None
    if measured or (installed_kg is not None and (not installed_kg.is_finite() or installed_kg <= 0)):
        installed_kg = None

    glass_label = glass["label"]
    if body.designPreset == "double-divider":
        glass_label += " + 8 mm brown fluted middle bands"
    elif body.designPreset == "mixed-fluted":
        glass_label = "8 mm clear toughened + 8 mm brown fluted (alternating)"
    quote_note = ("Concept only. Each lane must span the full opening. Track stock, support, fitting and price require a measured quote. Do not fabricate from this drawing."
                  if measured else None)
    svg = partition_svg(quote)
    if measured:
        svg = svg.replace("· Fixing depth ", "· Indicative depth ").replace(
            "Panel width:", "Concept only · Track and fixing unverified · Panel width:")
    # No internal BOM, cost, margin metadata, or editable vendor setup fields.
    return {
        "apiVersion": API_VERSION,
        "status": "measured_quote" if measured else "budget",
        "svg": _validate_svg(_finish_svg(svg, body.finish)),
        "requiredTrackSpanMm": body.width,
        "trackVerified": not measured,
        "installationVerified": False if measured else not supply_only,
        "quoteNote": quote_note,
        "widthMm": body.width,
        "heightMm": body.height,
        "quantity": body.qty,
        "configuration": configuration,
        "layoutDecision": {"requested": body.configuration, "resolved": configuration,
                           "panelCount": len(quote["panels"]), "panelWidthMm": panel_width,
                           "wideFallback": panel_width > PANEL_PREFERRED_MAX},
        "glass": body.glass,
        "glassLabel": glass_label,
        "designPreset": body.designPreset,
        "fabrication": _public_fabrication(quote),
        "finish": body.finish,
        "stackSide": body.stackSide,
        "areaSqft": quote["areaSqft"],
        "totalAreaSqft": round(body.width * body.height * body.qty / SQMM_PER_SQFT, 5),
        "unitWeightKg": None if installed_kg is None else money(installed_kg),
        "totalWeightKg": None if installed_kg is None else money(installed_kg * body.qty),
        "trackCount": quote["trackCount"],
        "fixingDepthMm": quote["fixingDepthMm"],
        "fixingNote": quote_note if measured else quote["fixingNote"],
        "priceBeforeGst": None if measured else {"unitPrice": money(total / body.qty), "lineTotal": money(total), "currency": "INR"},
        "fittingPerSet": None if measured else money(fitting_per_set),
        "fittingAmount": None if measured else money(fitting_amount),
        "supplyAmount": None if measured else money(supply),
        "serviceNote": quote_note if measured else ("Delivery only; delivery cost is confirmed separately. Includes setup guide, video and call guidance. No on-site fitting."
                        if supply_only else "Quoted fitting is included as a separate line."),
        "serviceArea": body.serviceArea,
        "serviceScope": "supply_only" if supply_only else "supply_and_installation",
    }
