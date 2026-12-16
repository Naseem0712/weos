"""Public WoodenMax swing-gate budget model; no tenant catalogue or session input."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from os import environ
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SwingPattern = Literal["single-floral", "single-floral-detail", "double-floral", "double-geometric"]
InstallationRegion = Literal["none", "hyderabad", "telangana", "outside"]
_DENSITY = 7.85e-6  # kg/mm³
_PAISE = Decimal("0.01")


class SwingRatesUnavailable(ValueError):
    pass


def _configured_amount(suffix: str) -> Decimal:
    try:
        value = Decimal(environ["WM_SWING_" + suffix])
        if not value.is_finite() or not Decimal(0) < value < Decimal("1000000"):
            raise ValueError("Rate outside bounds")
        return value.quantize(_PAISE, rounding=ROUND_HALF_UP)
    except (KeyError, ValueError, InvalidOperation) as exc:
        raise SwingRatesUnavailable("Swing estimate temporarily unavailable.") from exc


class WoodenMaxSwingEstimateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    widthMm: int = Field(ge=900, le=6500, strict=True)
    heightMm: int = Field(ge=900, le=3200, strict=True)
    pattern: SwingPattern
    coated: bool = Field(default=True, strict=True)
    installationRegion: InstallationRegion = "none"


def _tube_kg(length: float, width: int, depth: int, wall: float) -> float:
    """Theoretical square-corner section weight for early planning."""
    area = width * depth - (width - 2 * wall) * (depth - 2 * wall)
    return length * area * _DENSITY


def _steel_kg(w: int, h: int, pattern: SwingPattern) -> tuple[int, float, str]:
    leaves = 2 if pattern.startswith("double-") else 1
    # Price the jamb/head frame, not posts or a concrete footing.
    leaf_w = (w - 2 * 60 - (leaves + 1) * 8) / leaves
    leaf_h = h - 60 - 30
    inside_w, inside_h = leaf_w - 2 * 40, leaf_h - 2 * 40
    steel = _tube_kg(w + 2 * (h - 60), 60, 40, 2)
    steel += leaves * _tube_kg(2 * leaf_h + 2 * inside_w, 40, 40, 2)
    if pattern == "double-geometric":
        bar_count = max(1, int((inside_w + 60) // 80))
        infill = _tube_kg(bar_count * inside_h, 20, 20, 1)
        # Additional length for the open central geometric outline (both sides).
        infill += _tube_kg(4 * min(inside_w * 0.30, inside_h * 0.22), 20, 20, 1)
        pattern_basis = "20 × 20 × 1 mm vertical bars and a geometric insert"
    else:
        strip_w = inside_w * (0.21 if leaves == 2 else 0.33)
        rail_count = max(1, int((inside_h + 35) // 75))
        infill = _tube_kg(rail_count * (inside_w - strip_w), 40, 20, 1.2)
        infill += _tube_kg(inside_h, 20, 20, 1)
        # Sheet starts full thickness and a planning 25% is removed by cutouts.
        infill += strip_w * inside_h * 2 * 0.75 * _DENSITY
        pattern_basis = "40 × 20 × 1.2 mm horizontal tubes and nominal 2 mm CNC sheet (75% retained)"
    basis = (
        "Planning estimate, not measured weight. Nominal 60 × 40 × 2 mm fixed frame, "
        "40 × 40 × 2 mm leaf frames, and " + pattern_basis
        + ". Includes a 20% allowance on modeled steel; excludes hardware weight, masonry and supports."
    )
    return leaves, steel + leaves * infill, basis


def woodenmax_swing_estimate(body: WoodenMaxSwingEstimateBody) -> dict:
    if body.pattern == "double-geometric":
        n, steel, basis = _steel_kg(body.widthMm, body.heightMm, body.pattern)
        nominal = Decimal(str(steel)) * Decimal("1.20")
    else:
        n = 2 if body.pattern.startswith("double-") else 1
        nominal = Decimal(body.widthMm * body.heightMm) * Decimal("3") / Decimal("304.8") ** 2
        basis = "Planning estimate, not measured weight. Nominal gate weight by opening area; excludes hardware, masonry and supports."
    weight = nominal.quantize(_PAISE, rounding=ROUND_HALF_UP)
    fabrication = (weight * _configured_amount("FABRICATION_PER_KG")).quantize(_PAISE, rounding=ROUND_HALF_UP)
    coating = (weight * _configured_amount("POWDER_PER_KG")).quantize(_PAISE, rounding=ROUND_HALF_UP) if body.coated else Decimal(0)
    hinges = n * _configured_amount("HINGE_SET_PER_LEAF")
    installer = {"hyderabad": "INSTALL_HYDERABAD", "telangana": "INSTALL_TELANGANA"}.get(body.installationRegion)
    installation_amount = float(_configured_amount(installer)) if installer else None
    return {
        "widthMm": body.widthMm, "heightMm": body.heightMm,
        "pattern": body.pattern, "leafCount": n,
        "weightKg": float(weight), "weightPartial": True, "weightBasis": basis,
        "fabricationAmount": float(fabrication), "coatingAmount": float(coating),
        "hingesAmount": float(hinges), "supplyTotal": float(fabrication + coating + hinges),
        "installationRegion": body.installationRegion,
        "installationAmount": installation_amount,
        "currency": "INR", "gstExtra": True, "concreteByCustomer": True,
    }
