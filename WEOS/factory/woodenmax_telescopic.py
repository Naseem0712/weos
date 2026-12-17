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
WIDTH_MIN, WIDTH_MAX = 450, 4572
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
    configuration: Literal["1+1", "1+2", "1+3", "1+4", "1+5", "2+2"]
    glass: str = Field(default="8mm_toughened", max_length=36, pattern=r"^[a-z0-9_]+$")
    finish: Literal["matt_black", "brush_gold", "rose_gold"] = "matt_black"
    qty: int = Field(default=1, ge=1, le=QTY_MAX)
    stackSide: Literal["left", "right"] = "right"
    serviceArea: Literal["hyderabad", "outside_hyderabad"] = "hyderabad"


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
    return {
        "profile": "16 × 45 mm",
        "configurations": [
            {"id": key, "label": ("2 fixed + 2 sliding · centre opening" if key == "2+2" else f"{key} · 1 fixed + {basis['kits'][key]['sliding']} sliding"), "fixedPanels": basis["kits"][key]["fixed"], "slidingPanels": basis["kits"][key]["sliding"]}
            for key in LAYOUTS if key in basis["kits"]
        ],
        "glasses": glass,
        "finishes": [{"id": k, "label": label} for k, label in FINISHES.items() if k in basis["finishes"]],
        "serviceAreas": [
            {"id": "hyderabad", "label": "Hyderabad · Supply + installation"},
            {"id": "outside_hyderabad", "label": "Outside Hyderabad · Supply only"},
        ],
        "defaults": {"configuration": "1+2", "glass": "8mm_toughened" if any(g["id"] == "8mm_toughened" for g in glass) else glass[0]["id"], "finish": "matt_black", "qty": 1, "stackSide": "right", "serviceArea": "hyderabad"},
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
    if body.configuration not in basis["kits"] or body.finish not in basis["finishes"]:
        raise ValueError("Unsupported layout or finish")
    glass = _glass_basis().get(body.glass)
    if not glass:
        raise ValueError("Unsupported glass")
    try:
        glass_priced = _positive_glass_rate(glass)
    except (ValueError, FileNotFoundError) as exc:
        raise TelescopicPricingUnavailable() from exc
    if not glass_priced:
        raise TelescopicPricingUnavailable()

    supply_only = body.serviceArea == "outside_hyderabad"
    if not supply_only:
        try:
            install = float(basis["installationPerSet"])
        except (KeyError, ValueError, TypeError) as exc:
            raise TelescopicPricingUnavailable() from exc
        if not math.isfinite(install) or install <= 0:
            raise TelescopicPricingUnavailable()

    quote = compute_partition({
        "partitionConfig": body.configuration,
        "widthMm": body.width,
        "heightMm": body.height,
        "qty": body.qty,
        "glassId": body.glass,
        "glassThicknessMm": glass["thicknessMm"],
        "colour": body.finish,
        "doorSide": "left" if body.stackSide == "right" else "right",  # Engine door side is opposite the stacking bank.
        "partitionSupplyOnly": supply_only,
        "saleUnit": "opening",
        "partitionSetup": {"markupPercent": 100},
    })
    total = Decimal(str(quote["sellingTotal"]))
    if not quote["costComplete"] or not total.is_finite() or total <= 0:
        raise TelescopicPricingUnavailable()

    def money(n):
        return float(n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    try:
        installed_kg = Decimal(str(quote["windowUnitWeight"]["totalKg"]))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        installed_kg = None
    if installed_kg is not None and (not installed_kg.is_finite() or installed_kg <= 0):
        installed_kg = None

    # This allowlist intentionally excludes quote BOM, factory dimensions, input
    # costs, margin metadata, glass cuts and every editable vendor setup field.
    return {
        "status": "budget",
        "svg": _validate_svg(partition_svg(quote)),
        "widthMm": body.width,
        "heightMm": body.height,
        "quantity": body.qty,
        "configuration": body.configuration,
        "glass": body.glass,
        "glassLabel": glass["label"],
        "finish": body.finish,
        "stackSide": body.stackSide,
        "areaSqft": quote["areaSqft"],
        "totalAreaSqft": round(body.width * body.height * body.qty / SQMM_PER_SQFT, 5),
        "unitWeightKg": None if installed_kg is None else money(installed_kg),
        "totalWeightKg": None if installed_kg is None else money(installed_kg * body.qty),
        "trackCount": quote["trackCount"],
        "fixingDepthMm": quote["fixingDepthMm"],
        "fixingNote": quote["fixingNote"],
        "priceBeforeGst": {"unitPrice": money(total / body.qty), "lineTotal": money(total), "currency": "INR"},
        "serviceArea": body.serviceArea,
        "serviceScope": "supply_only" if supply_only else "supply_and_installation",
    }
