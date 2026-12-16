"""Public parametric WoodenMax louver gate geometry and budget estimate."""
from decimal import Decimal, InvalidOperation
from os import environ
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from WEOS.factory.woodenmax_cnc_louver_estimate import (
    CNCRatesUnavailable,
    _MS_CHANNEL_KG_PER_MM,
    _RAIL_STOCK_MM,
    _SS304_RAIL_KG_PER_MM,
    _price,
    _rounded,
)
from WEOS.factory.woodenmax_swing_estimate import InstallationRegion

_OUTER = 75
_MS_DENSITY_KG_PER_MM3 = Decimal("0.00000785")
_INFILL = {
    "uniform": ((25, 50, Decimal("1.5")),),
    "mixed": ((25, 38, Decimal("1.6")), (50, 38, Decimal("1.6")), (100, 38, Decimal("1.6"))),
}


class LouverGeometryUnavailable(ValueError):
    """The requested pattern does not fit an individual leaf."""


class WoodenMaxLouverGateEstimateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    widthMm: int = Field(ge=900, le=6500, strict=True)
    heightMm: int = Field(ge=900, le=3200, strict=True)
    movement: Literal["swing", "sliding", "combo", "folding"]
    slidingWidthMm: int | None = Field(default=None, ge=900, le=6500, strict=True)
    foldingLeft: int | None = Field(default=None, ge=1, le=3, strict=True)
    foldingRight: int | None = Field(default=None, ge=1, le=3, strict=True)
    orientation: Literal["vertical", "horizontal"] = "vertical"
    pattern: Literal["uniform", "mixed"] = "uniform"
    clearGapMm: Literal[25, 38, 50, 63] = 25
    outerWallMm: Literal[2.5, 3, 4] = 3
    coated: bool = Field(default=True, strict=True)
    installationRegion: InstallationRegion = "none"

    @field_validator("clearGapMm", "outerWallMm", mode="before")
    @classmethod
    def validate_section_options(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Section options must be numeric.")
        return value

    @model_validator(mode="after")
    def validate_movement(self) -> Self:
        if self.movement == "combo":
            if self.slidingWidthMm is None or self.widthMm - self.slidingWidthMm < 750:
                raise ValueError("Combo needs at least 900 mm for sliding and 750 mm for swing.")
        elif self.slidingWidthMm is not None:
            raise ValueError("Sliding leaf width is only configurable for combo gates.")
        if self.movement == "folding":
            if (self.foldingLeft is None) != (self.foldingRight is None):
                raise ValueError("Provide both folding groups or neither.")
            if self.foldingLeft is not None and self.foldingLeft + self.foldingRight < 3:
                raise ValueError("A folding gate must have at least three leaves.")
        elif self.foldingLeft is not None or self.foldingRight is not None:
            raise ValueError("Folding group counts are only valid for folding gates.")
        return self


def _gate_rate() -> Decimal:
    try:
        value = Decimal(environ["WM_LOUVER_GATE_PER_KG"])
        if not value.is_finite() or not Decimal(0) < value < Decimal("1000000"):
            raise ValueError
        return value
    except (KeyError, ValueError, InvalidOperation) as exc:
        raise CNCRatesUnavailable("Louver estimate temporarily unavailable.") from exc


def _hollow_kg(length: Decimal, face: int, depth: int, wall: Decimal) -> Decimal:
    net_section = face * depth - (face - 2 * wall) * (depth - 2 * wall)
    return length * net_section * _MS_DENSITY_KG_PER_MM3


def _leaf_layout(
    body: WoodenMaxLouverGateEstimateBody,
    kind: str,
    x: Decimal,
    width: Decimal,
    height: Decimal,
) -> tuple[dict, Decimal]:
    inner_w, inner_h = width - 2 * _OUTER, height - 2 * _OUTER
    vertical = body.orientation == "vertical"
    span, length = (inner_w, inner_h) if vertical else (inner_h, inner_w)
    profile_sizes, gap = _INFILL[body.pattern], body.clearGapMm
    if span <= 0 or length <= 0:
        raise LouverGeometryUnavailable("Each leaf must have space inside its 75 mm frame.")
    used = Decimal(0)
    stock = []
    while True:
        size = profile_sizes[len(stock) % len(profile_sizes)]
        next_offset = used + (gap if stock else 0)
        if next_offset + size[0] > span:
            break
        stock.append((next_offset, size))
        used = next_offset + size[0]
    if not stock:
        raise LouverGeometryUnavailable("A louver does not fit inside one of the selected leaves.")
    edge_gap = (span - used) / 2
    frame_wall = Decimal(str(body.outerWallMm))
    # Full-height stiles and rails between them. No overlap is counted at the joints.
    frame_kg = _hollow_kg(2 * (height + inner_w), _OUTER, _OUTER, frame_wall)
    bar_kg = sum((_hollow_kg(length, *size) for _, size in stock), Decimal(0))
    geometry = {
        "kind": kind, "xMm": float(x), "widthMm": float(width), "heightMm": float(height),
        "innerWidthMm": float(inner_w), "innerHeightMm": float(inner_h), "edgeGapMm": float(edge_gap),
        "bars": [{"offsetMm": float(offset + edge_gap), "faceMm": face, "depthMm": depth,
                  "wallMm": float(wall), "lengthMm": float(length)}
                 for offset, (face, depth, wall) in stock],
    }
    return geometry, frame_kg + bar_kg


def woodenmax_louver_gate_estimate(body: WoodenMaxLouverGateEstimateBody) -> dict:
    width, height = Decimal(body.widthMm), Decimal(body.heightMm)
    fold_l = (body.foldingLeft or 2) if body.movement == "folding" else None
    fold_r = (body.foldingRight or 2) if body.movement == "folding" else None
    if body.movement == "combo":
        slide = body.slidingWidthMm
        plan = (("swing", width - slide), ("sliding", Decimal(slide)))
    elif body.movement == "sliding":
        slide, plan = body.widthMm, (("sliding", width),)
    elif body.movement == "folding":
        slide = 0
        count = fold_l + fold_r
        plan = (("folding", width / count),) * count
    else:
        slide, plan = 0, (("swing", width / 2),) * 2

    x = exact_weight = Decimal(0)
    leaves = []
    for kind, leaf_width in plan:
        geometry, weight = _leaf_layout(body, kind, x, leaf_width, height)
        leaves.append(geometry)
        exact_weight += weight
        x += leaf_width
    gate_weight = _rounded(exact_weight)
    billable_weight = _rounded(gate_weight * Decimal("1.15"))
    gate_amount = _rounded(billable_weight * _gate_rate())
    coat_amount = _rounded(gate_weight * _price("POWDER_PER_KG")) if body.coated else Decimal(0)
    hinge_sets = sum(kind != "sliding" for kind, _ in plan)
    wheel_sets = 2 if slide else 0
    hinge_amount = _rounded(hinge_sets * _price("HINGE_SET_PER_LEAF")) if hinge_sets else Decimal(0)
    wheel_amount = _rounded(wheel_sets * _price("WHEEL_SET")) if wheel_sets else Decimal(0)
    run = 2 * slide
    stock_units = (run + _RAIL_STOCK_MM - 1) // _RAIL_STOCK_MM
    channel_weight = _rounded(run * _MS_CHANNEL_KG_PER_MM)
    rail_weight = _rounded(run * _SS304_RAIL_KG_PER_MM)
    rail_billed_weight = _rounded(stock_units * _RAIL_STOCK_MM * _SS304_RAIL_KG_PER_MM)
    channel_rate = _price("CHANNEL_PER_KG", optional=True) if run else Decimal(0)
    channel_amount = _rounded(channel_weight * channel_rate) if channel_rate is not None else None
    rail_amount = _rounded(rail_billed_weight * _price("RAIL_PER_KG")) if run else Decimal(0)
    track_amount = channel_amount + rail_amount if channel_amount is not None else None
    subtotal = gate_amount + coat_amount + hinge_amount + wheel_amount + track_amount if track_amount is not None else None
    install_key = {"hyderabad": "INSTALL_HYDERABAD", "telangana": "INSTALL_TELANGANA"}.get(body.installationRegion)
    install_amount = _rounded(_price(install_key)) if install_key else None

    return {
        **body.model_dump(),
        "foldingLeft": fold_l, "foldingRight": fold_r,
        "slidingWidthMm": slide or None,
        "geometry": {"outerFaceMm": _OUTER, "outerWallMm": body.outerWallMm,
                     "clearGapMm": body.clearGapMm, "orientation": body.orientation, "leaves": leaves},
        "gateWeightKg": float(gate_weight), "billableGateWeightKg": float(billable_weight),
        "hingeSetCount": hinge_sets, "wheelSetCount": wheel_sets,
        "trackLengthMm": run, "railBillableLengthFt": stock_units * 10,
        "channelWeightKg": float(channel_weight),
        "railInstalledWeightKg": float(rail_weight), "railBillableWeightKg": float(rail_billed_weight),
        "gateAmount": float(gate_amount), "coatingAmount": float(coat_amount),
        "hingesAmount": float(hinge_amount), "wheelsAmount": float(wheel_amount),
        "railAmount": float(rail_amount),
        "trackRailAmount": float(track_amount) if track_amount is not None else None,
        "supplyTotal": float(subtotal) if subtotal is not None else None,
        "installationAmount": float(install_amount) if install_amount is not None else None,
        "currency": "INR", "gstExtra": True, "concreteByCustomer": True, "lockExcluded": True,
        "foldingGuidesExcluded": body.movement == "folding",
        "weightBasis": "Nominal hollow MS sections, frame and louvers only; measured dimensions and hardware are verified before fabrication.",
    }
