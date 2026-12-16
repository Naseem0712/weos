"""Public WoodenMax swing-gate budget model; no tenant catalogue or session input."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from os import environ
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from WEOS.factory.woodenmax_gate_handles import GateHandle, PHOTO_SWING_MAX_LEAF_MM, PhotoHardwarePolicy, photo_gate_handle

SwingPattern = Literal[
    "single-floral", "single-floral-detail", "double-floral",
    "double-geometric", "double-open-vertical-louvers",
]
InstallationRegion = Literal["none", "hyderabad", "telangana", "outside"]
_MM_PER_FOOT = Decimal("304.8")
_STANDARD_KG_PER_SQ_FT = Decimal("7.5")
_OPEN_LOUVER_KG_PER_SQ_FT = Decimal("5.5")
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
    handle: GateHandle | None = None
    hardwarePolicy: PhotoHardwarePolicy | None = None

    @model_validator(mode="after")
    def validate_swing_leaf_width(self):
        leaves = 2 if self.pattern.startswith("double-") else 1
        if self.hardwarePolicy and self.widthMm > PHOTO_SWING_MAX_LEAF_MM * leaves:
            raise ValueError("Swing leaves cannot exceed 1524 mm width per leaf.")
        return self


def woodenmax_swing_estimate(body: WoodenMaxSwingEstimateBody) -> dict:
    n = 2 if body.pattern.startswith("double-") else 1
    open_louvers = body.pattern in ("double-geometric", "double-open-vertical-louvers")
    kg_per_sq_ft = _OPEN_LOUVER_KG_PER_SQ_FT if open_louvers else _STANDARD_KG_PER_SQ_FT
    nominal = Decimal(body.widthMm * body.heightMm) * kg_per_sq_ft / _MM_PER_FOOT ** 2
    basis = (
        f"Planning estimate, not measured weight: {kg_per_sq_ft} kg/sq ft of opening, without uplift. "
        "Excludes hardware, masonry and supports."
    )
    handle_kg, handle = photo_gate_handle(body.handle, body.heightMm, n)
    weight = nominal.quantize(_PAISE, rounding=ROUND_HALF_UP) + handle_kg
    if handle:
        basis += " Includes the selected 25 × 25 × 1.6 mm MS handle allowance for both faces."
    fabrication = (weight * _configured_amount("FABRICATION_PER_KG")).quantize(_PAISE, rounding=ROUND_HALF_UP)
    coating = (weight * _configured_amount("POWDER_PER_KG")).quantize(_PAISE, rounding=ROUND_HALF_UP) if body.coated else Decimal(0)
    hinges = n * _configured_amount("HEAVY_HINGE_SET_PER_LEAF" if body.hardwarePolicy else "HINGE_SET_PER_LEAF")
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
        **handle,
        **({"hardwarePolicy": body.hardwarePolicy, "hingeCount": n * 4} if body.hardwarePolicy else {}),
    }
