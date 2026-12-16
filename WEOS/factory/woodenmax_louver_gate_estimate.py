"""Public parametric WoodenMax louver gate geometry and budget estimate."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from os import environ
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from WEOS.factory.woodenmax_cnc_louver_estimate import (
    CNCRatesUnavailable,
    _MM_PER_FT,
    _MS_CHANNEL_KG_PER_MM,
    _RAIL_STOCK_MM,
    _SS304_RAIL_KG_PER_MM,
    _price,
    _rounded,
)
from WEOS.factory.woodenmax_swing_estimate import InstallationRegion

_OUTER = 75
_FOLD_SLIDE_OUTER = 50
_TOP_WHEELS_BY_SPLIT = {(1, 1): 1, (1, 2): 1, (1, 3): 2, (1, 4): 2, (2, 2): 2, (2, 3): 2, (3, 3): 2}
_MS_DENSITY_KG_PER_MM3 = Decimal("0.00000785")
# APL Apollo Structural Product Profile, SHS table, exact size/wall matches only.
# https://aplapollo.com/wp-content/uploads/2020/08/Structural%20Product%20Profile.pdf
_CATALOGUE_FRAME_KG_PER_M = {(50, Decimal("3")): Decimal("4.25"),
                            (75, Decimal("3")): Decimal("6.60"),
                            (75, Decimal("4")): Decimal("8.60")}
_INFILL = {
    "uniform": ((25, 50, Decimal("1.5")),),
    "mixed": ((25, 38, Decimal("1.6")), (50, 38, Decimal("1.6")), (100, 38, Decimal("1.6"))),
}


class LouverGeometryUnavailable(ValueError):
    """The requested pattern does not fit an individual leaf."""


class WoodenMaxLouverGateEstimateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    hardwarePolicy: Literal["20261216-heavy"] | None = None
    widthMm: int = Field(ge=900, le=20000, strict=True)
    heightMm: int = Field(ge=900, le=3200, strict=True)
    movement: Literal["swing", "sliding", "combo", "folding", "folding-sliding"]
    slidingWidthMm: int | None = Field(default=None, ge=900, le=20000, strict=True)
    foldingLeft: int | None = Field(default=None, ge=1, le=4, strict=True)
    foldingRight: int | None = Field(default=None, ge=1, le=4, strict=True)
    orientation: Literal["vertical", "horizontal"] = "vertical"
    pattern: Literal["uniform", "mixed"] = "uniform"
    clearGapMm: Literal[25, 38, 50, 63] = 25
    outerWallMm: Literal[2.5, 3, 4] = 3
    handle: Literal["standard", "full-height"] = "standard"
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
        heavy = self.hardwarePolicy == "20261216-heavy"
        if self.widthMm > 6500 and not (heavy and self.movement in ("sliding", "combo")):
            raise ValueError("This configuration supports up to 6500 mm overall width.")
        if heavy and self.movement == "swing" and self.widthMm > 2 * 1524:
            raise ValueError("Conventional swing leaves must each be at most 1524 mm wide.")
        if self.movement == "combo":
            if self.slidingWidthMm is None or self.widthMm - self.slidingWidthMm < 750:
                raise ValueError("Combo needs at least 900 mm for sliding and 750 mm for swing.")
            if heavy and self.widthMm - self.slidingWidthMm > 1524:
                raise ValueError("A combination swing leaf must be at most 1524 mm wide.")
        elif self.slidingWidthMm is not None:
            raise ValueError("Sliding leaf width is only configurable for combo gates.")
        if self.movement in ("folding", "folding-sliding"):
            if (self.foldingLeft is None) != (self.foldingRight is None):
                raise ValueError("Provide both folding groups or neither.")
            left, right = self.foldingLeft or 2, self.foldingRight or 2
            if self.movement == "folding-sliding":
                if self.outerWallMm != 3:
                    raise ValueError("Folding-sliding uses a 50 × 50 × 3 mm outer frame.")
                if tuple(sorted((left, right))) not in _TOP_WHEELS_BY_SPLIT:
                    raise ValueError("Select a supported folding-sliding split.")
            elif left > 3 or right > 3 or left + right < 3:
                raise ValueError("Ordinary folding has three to six leaves and at most three leaves on each side.")
        elif self.foldingLeft is not None or self.foldingRight is not None:
            raise ValueError("Folding group counts are only valid for folding gates.")
        return self


def _louver_amount(suffix: str) -> Decimal:
    try:
        value = Decimal(environ["WM_LOUVER_" + suffix])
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
    outer = _FOLD_SLIDE_OUTER if body.movement == "folding-sliding" else _OUTER
    inner_w, inner_h = width - 2 * outer, height - 2 * outer
    vertical = body.orientation == "vertical"
    span, length = (inner_w, inner_h) if vertical else (inner_h, inner_w)
    profile_sizes, gap = _INFILL[body.pattern], body.clearGapMm
    if span <= 0 or length <= 0:
        raise LouverGeometryUnavailable(f"Each leaf must have space inside its {outer} mm frame.")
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
    frame_length = 2 * (height + inner_w)
    frame_kg_per_m = _CATALOGUE_FRAME_KG_PER_M.get((outer, frame_wall))
    frame_kg = (frame_length * frame_kg_per_m / 1000 if frame_kg_per_m is not None
                else _hollow_kg(frame_length, outer, outer, frame_wall))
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
    fold_slide = body.movement == "folding-sliding"
    is_fold = fold_slide or body.movement == "folding"
    fold_l = (body.foldingLeft or 2) if is_fold else None
    fold_r = (body.foldingRight or 2) if is_fold else None
    if body.movement == "combo":
        slide = body.slidingWidthMm
        plan = (("swing", width - slide), ("sliding", Decimal(slide)))
    elif body.movement == "sliding":
        slide, plan = body.widthMm, (("sliding", width),)
    elif is_fold:
        slide = 0
        count = fold_l + fold_r
        plan = (("folding", width / count),) * count
    else:
        slide, plan = 0, (("swing", width / 2),) * 2

    x = exact_weight = sliding_leaf_steel = Decimal(0)
    leaves = []
    for kind, leaf_width in plan:
        geometry, weight = _leaf_layout(body, kind, x, leaf_width, height)
        leaves.append(geometry)
        exact_weight += weight
        if kind == "sliding":
            sliding_leaf_steel += weight
        x += leaf_width
    handle_height = min(height, 3 * _MM_PER_FT) if body.handle == "standard" else height
    half_handle = handle_height / 2
    handle_centre = (min(max(Decimal(1000), half_handle), height - half_handle)
                     if body.handle == "standard" else height / 2)
    handle_per_leaf = handle_height * Decimal(10) / (4 * _MM_PER_FT)
    # Both faces already included in the specified mass per leaf.
    handle_weight = handle_per_leaf * len(plan)
    gate_weight = _rounded(exact_weight + handle_weight)
    billable_weight = _rounded(gate_weight * Decimal("1.15"))
    gate_amount = _rounded(billable_weight * _louver_amount("GATE_PER_KG"))
    coat_amount = _rounded(gate_weight * _price("POWDER_PER_KG")) if body.coated else Decimal(0)
    hinge_sets = sum(kind != "sliding" for kind, _ in plan)
    heavy_enabled = body.hardwarePolicy == "20261216-heavy"
    heavy_hinges = heavy_enabled and body.movement in ("swing", "combo")
    heavy_wheels = heavy_enabled and bool(slide)
    slide_leaf_weight = _rounded(sliding_leaf_steel + handle_per_leaf) if slide else Decimal(0)
    heavy_set_count = int((min(Decimal(1000), slide_leaf_weight) / 500).to_integral_value(rounding=ROUND_CEILING)) if heavy_wheels else 0
    extra_set_count = int((max(Decimal(0), slide_leaf_weight - 1000) / 200).to_integral_value(rounding=ROUND_CEILING)) if heavy_wheels else 0
    heavy_amount = _rounded(heavy_set_count * _louver_amount("HEAVY_4X4_WHEEL_SET")) if heavy_set_count else Decimal(0)
    extra_rate = _price("HEAVY_2X2_WHEEL_SET", optional=True) if extra_set_count else Decimal(0)
    extra_amount = _rounded(extra_set_count * extra_rate) if extra_rate is not None else None
    wheel_sets = (heavy_set_count + extra_set_count if heavy_wheels else 2) if slide else 0
    hinge_amount = (_rounded(hinge_sets * (_louver_amount("HEAVY_HINGE_PER_LEAF") if heavy_hinges
                                          else _price("HINGE_SET_PER_LEAF"))) if hinge_sets else Decimal(0))
    wheel_count = _TOP_WHEELS_BY_SPLIT[tuple(sorted((fold_l, fold_r)))] if fold_slide else 0
    bolt_count = len(plan) if fold_slide else 0
    top_track_length = body.widthMm if fold_slide else 0
    top_track_billable_ft = ((top_track_length + _RAIL_STOCK_MM - 1) // _RAIL_STOCK_MM) * 10
    top_track_amount = (_rounded(top_track_billable_ft * _louver_amount("TOP_TRACK_PER_RFT"))
                        if fold_slide else Decimal(0))
    bolt_amount = _rounded(bolt_count * _louver_amount("TOWER_BOLT_PER_PIECE")) if bolt_count else Decimal(0)
    if heavy_wheels:
        wheel_amount = heavy_amount + extra_amount if extra_amount is not None else None
    elif wheel_count:
        wheel_amount = _rounded(wheel_count * _louver_amount("TOP_WHEEL_PER_PIECE"))
    else:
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
    subtotal = gate_amount + coat_amount + hinge_amount + wheel_amount + track_amount + top_track_amount + bolt_amount if track_amount is not None and wheel_amount is not None else None
    install_key = {"hyderabad": "INSTALL_HYDERABAD", "telangana": "INSTALL_TELANGANA"}.get(body.installationRegion)
    install_amount = (
        _rounded(len(plan) * _louver_amount("FOLD_SLIDE_INSTALL_PER_LEAF")) if fold_slide and install_key
        else _rounded(_price(install_key)) if install_key else None
    )
    outer = _FOLD_SLIDE_OUTER if fold_slide else _OUTER
    section_basis = ("catalogue-and-nominal" if (outer, Decimal(str(body.outerWallMm))) in _CATALOGUE_FRAME_KG_PER_M
                     else "nominal")

    return {
        **body.model_dump(),
        "foldingLeft": fold_l, "foldingRight": fold_r,
        "slidingWidthMm": slide or None,
        "geometry": {"outerFaceMm": _FOLD_SLIDE_OUTER if fold_slide else _OUTER, "outerWallMm": body.outerWallMm,
                     "clearGapMm": body.clearGapMm, "orientation": body.orientation, "leaves": leaves},
        "gateWeightKg": float(gate_weight),
        **({"billableGateWeightKg": float(billable_weight)} if "handle" not in body.model_fields_set else {}),
        "handleHeightMm": float(handle_height), "handleCentreFromBottomMm": float(handle_centre),
        "handleWeightPerLeafKg": float(_rounded(handle_per_leaf)), "handleWeightKg": float(_rounded(handle_weight)),
        "sectionWeightBasis": section_basis,
        "hingeSetCount": hinge_sets, "wheelSetCount": wheel_sets,
        "trackLengthMm": run, "railBillableLengthFt": stock_units * 10,
        "channelWeightKg": float(channel_weight),
        "railInstalledWeightKg": float(rail_weight), "railBillableWeightKg": float(rail_billed_weight),
        "gateAmount": float(gate_amount), "coatingAmount": float(coat_amount),
        "hingesAmount": float(hinge_amount),
        "wheelsAmount": float(wheel_amount) if wheel_amount is not None else None,
        **({"slidingLeafWeightKg": float(slide_leaf_weight), "heavyWheelSetCount": heavy_set_count,
            "extraWheelSetCount": extra_set_count, "heavyWheelsAmount": float(heavy_amount),
            "extraWheelsAmount": float(extra_amount) if extra_amount is not None else None}
           if heavy_wheels else {}),
        **({"hingeCount": 4 * hinge_sets} if heavy_hinges else {}),
        "railAmount": float(rail_amount),
        "trackRailAmount": float(track_amount) if track_amount is not None else None,
        "supplyTotal": float(subtotal) if subtotal is not None else None,
        "installationAmount": float(install_amount) if install_amount is not None else None,
        "currency": "INR", "gstExtra": True, "concreteByCustomer": True, "lockExcluded": True,
        "foldingGuidesExcluded": is_fold,
        **({"topTrackAmount": float(top_track_amount), "topTrackLengthMm": top_track_length,
            "topTrackBillableLengthFt": top_track_billable_ft,
            "towerBoltAmount": float(bolt_amount), "towerBoltCount": bolt_count,
            "wheelCount": wheel_count} if fold_slide else {}),
        "weightBasis": ("Exact matching APL Apollo frame catalogue mass and nominal infill tube mass plus specified handle weights."
                        if section_basis == "catalogue-and-nominal"
                        else "Nominal hollow MS section mass plus specified handle weights."),
    }
