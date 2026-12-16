"""Public CNC/mixed-louver gate budget estimate; no private workspace data."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from math import pi
from os import environ
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from WEOS.factory.woodenmax_swing_estimate import InstallationRegion
from WEOS.factory.woodenmax_gate_handles import GateHandle, PHOTO_SWING_MAX_LEAF_MM, PhotoHardwarePolicy, photo_gate_handle, photo_heavy_wheel_sets

_PAISE = Decimal("0.01")
_MM_PER_FT = Decimal("304.8")
_RAIL_STOCK_MM = 3048
_MS_CHANNEL_KG_PER_MM = Decimal("0.0066725")  # 850 mm² × 7.85e-6 kg/mm³
_SS304_RAIL_KG_PER_MM = Decimal(str(pi)) * Decimal("100") * Decimal("0.00000793")


class CNCRatesUnavailable(ValueError):
    pass


def _price(suffix: str, *, optional: bool = False) -> Decimal | None:
    raw = environ.get("WM_CNC_" + suffix)
    if optional and (raw is None or not raw.strip()):
        return None
    try:
        value = Decimal(raw or "")
        if not value.is_finite() or not Decimal(0) < value < Decimal("1000000"):
            raise ValueError
        return value
    except (ValueError, InvalidOperation) as exc:
        raise CNCRatesUnavailable("CNC estimate temporarily unavailable.") from exc


def _rounded(value: Decimal) -> Decimal:
    return value.quantize(_PAISE, rounding=ROUND_HALF_UP)


class WoodenMaxCNCLouverEstimateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    widthMm: int = Field(ge=2438, le=20000, strict=True)
    heightMm: int = Field(ge=900, le=3200, strict=True)
    movement: Literal["swing", "sliding", "combo"]
    pattern: Literal["legacy-sliding-reference", "vertical-bands", "horizontal-scroll", "privacy-board", "geometric-panels", "open-vertical-louvers"] | None = None
    slidingWidthMm: int | None = Field(default=None, ge=900, le=20000, strict=True)
    coated: bool = Field(default=True, strict=True)
    installationRegion: InstallationRegion = "none"
    handle: GateHandle | None = None
    hardwarePolicy: PhotoHardwarePolicy | None = None

    @model_validator(mode="after")
    def validate_split(self) -> Self:
        if not self.hardwarePolicy and (self.widthMm > 6096 or (self.slidingWidthMm or 0) > 6096):
            raise ValueError("Legacy estimates are limited to 6096 mm overall width.")
        if self.hardwarePolicy:
            if self.movement == "swing" and self.widthMm > 2 * PHOTO_SWING_MAX_LEAF_MM:
                raise ValueError("Swing leaves cannot exceed 1524 mm width per leaf.")
            if self.movement == "combo" and self.slidingWidthMm is not None and self.widthMm - self.slidingWidthMm > PHOTO_SWING_MAX_LEAF_MM:
                raise ValueError("The hinged leaf cannot exceed 1524 mm width.")
        if self.pattern == "legacy-sliding-reference" and self.movement != "sliding":
            raise ValueError("The legacy pattern is only available for sliding gates.")
        if self.movement == "combo":
            if self.slidingWidthMm is None or self.widthMm - self.slidingWidthMm < 750:
                raise ValueError("Combo needs at least 900 mm for the sliding leaf and 750 mm for the swing leaf.")
        elif self.slidingWidthMm is not None:
            raise ValueError("Separate sliding width is only valid for a combo gate.")
        return self


def woodenmax_cnc_louver_estimate(body: WoodenMaxCNCLouverEstimateBody) -> dict:
    swing_leaves = {"swing": 2, "sliding": 0, "combo": 1}[body.movement]
    sliding_leaves = int(body.movement != "swing")
    slide = body.widthMm if body.movement == "sliding" else body.slidingWidthMm or 0
    run = 2 * slide
    stock_units = (run + _RAIL_STOCK_MM - 1) // _RAIL_STOCK_MM
    billable_run = stock_units * _RAIL_STOCK_MM
    if body.pattern in ("vertical-bands", "horizontal-scroll", "privacy-board", "geometric-panels", "open-vertical-louvers"):
        # These heavy CNC designs use different construction for each leaf movement.
        swing_width = body.widthMm - slide
        sliding_kg_sqft = Decimal("5") if body.pattern == "open-vertical-louvers" else Decimal("7")
        leaf_width_weighted = Decimal(slide) * sliding_kg_sqft + Decimal(swing_width) * (sliding_kg_sqft + Decimal("0.5"))
    else:
        sliding_kg_sqft = Decimal("3") if body.pattern == "legacy-sliding-reference" else Decimal("3.5")
        leaf_width_weighted = Decimal(body.widthMm) * sliding_kg_sqft
    base_gate_kg = _rounded(leaf_width_weighted * body.heightMm / _MM_PER_FT ** 2)
    handle_kg, handle = photo_gate_handle(body.handle, body.heightMm, swing_leaves + sliding_leaves)
    gate_kg = base_gate_kg + handle_kg
    channel_kg = _rounded(run * _MS_CHANNEL_KG_PER_MM)
    rail_installed_kg = _rounded(run * _SS304_RAIL_KG_PER_MM)
    rail_billable_kg = _rounded(billable_run * _SS304_RAIL_KG_PER_MM)
    gate = _rounded(gate_kg * _price("GATE_PER_KG"))
    coating = _rounded(gate_kg * _price("POWDER_PER_KG")) if body.coated else Decimal(0)
    hinges = _rounded(swing_leaves * _price(
        "HEAVY_HINGE_SET_PER_LEAF" if body.hardwarePolicy else "HINGE_SET_PER_LEAF"
    )) if swing_leaves else Decimal(0)
    hardware = {}
    if body.hardwarePolicy:
        leaf_base = _rounded(Decimal(slide) * sliding_kg_sqft * body.heightMm / _MM_PER_FT ** 2)
        leaf_handle_kg, _ = photo_gate_handle(body.handle, body.heightMm, sliding_leaves)
        moving_leaf = _rounded(leaf_base * Decimal("0.70")) if body.pattern == "vertical-bands" else leaf_base
        moving_leaf += leaf_handle_kg
        heavy_sets, extra_sets = photo_heavy_wheel_sets(moving_leaf)
        heavy_amount = _rounded(heavy_sets * _price("HEAVY_4X4_WHEEL_SET")) if heavy_sets else Decimal(0)
        extra_rate = _price("HEAVY_2X2_WHEEL_SET", optional=True) if extra_sets else Decimal(0)
        extra_amount = _rounded(extra_sets * extra_rate) if extra_rate is not None else None
        wheel_sets = heavy_sets + extra_sets
        wheels = heavy_amount + extra_amount if extra_amount is not None else None
        hardware = {
            "hardwarePolicy": body.hardwarePolicy,
            "hingeCount": swing_leaves * 4,
            "slidingLeafWeightKg": float(moving_leaf),
            "heavyWheelSetCount": heavy_sets, "extraWheelSetCount": extra_sets,
            "heavyWheelsAmount": float(heavy_amount),
            "extraWheelsAmount": float(extra_amount) if extra_amount is not None else None,
        }
    else:
        wheel_sets = sliding_leaves * 2
        wheels = _rounded(wheel_sets * _price("WHEEL_SET")) if wheel_sets else Decimal(0)
    rail = _rounded(rail_billable_kg * _price("RAIL_PER_KG")) if run else Decimal(0)
    channel_rate = _price("CHANNEL_PER_KG", optional=True) if run else Decimal(0)
    channel = _rounded(channel_kg * channel_rate) if channel_rate is not None else None
    track_rail = channel + rail if channel is not None else None
    subtotal = gate + coating + hinges + wheels + track_rail if track_rail is not None and wheels is not None else None
    installer = {"hyderabad": "INSTALL_HYDERABAD", "telangana": "INSTALL_TELANGANA"}.get(body.installationRegion)
    installation = _rounded(_price(installer)) if installer else None
    money = lambda v: float(v) if v is not None else None
    return {
        "widthMm": body.widthMm, "heightMm": body.heightMm, "movement": body.movement, "pattern": body.pattern,
        "slidingWidthMm": slide or None, "coated": body.coated, "swingLeafCount": swing_leaves,
        "slidingLeafCount": sliding_leaves, "wheelSetCount": wheel_sets,
        "gateWeightKg": float(gate_kg), "channelWeightKg": float(channel_kg),
        **({
            "estimatedActualGateWeightKg": float(_rounded(base_gate_kg * Decimal("0.70")) + handle_kg),
            "cncWastagePercent": 30,
        } if body.pattern == "vertical-bands" else {}),
        "railInstalledWeightKg": float(rail_installed_kg), "railBillableWeightKg": float(rail_billable_kg),
        "trackLengthMm": run, "railBillableLengthFt": stock_units * 10,
        "gateAmount": money(gate), "coatingAmount": money(coating), "hingesAmount": money(hinges),
        "wheelsAmount": money(wheels), "railAmount": money(rail), "trackRailAmount": money(track_rail),
        "supplyTotal": money(subtotal), "installationRegion": body.installationRegion,
        "installationAmount": money(installation), "currency": "INR", "gstExtra": True,
        "concreteByCustomer": True, "lockExcluded": True,
        "weightBasis": "Nominal gate weight by area. Track and rail weights are theoretical; rail billing uses stock length." + (
            " Includes the selected 25 × 25 × 1.6 mm MS handle allowance for both faces." if handle else ""
        ),
        **handle,
        **hardware,
    }
