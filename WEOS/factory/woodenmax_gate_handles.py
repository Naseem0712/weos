"""Opt-in handle allowance for customer budgets, not a measured hardware weight."""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Literal

GateHandle = Literal["standard", "full-height"]
PhotoHardwarePolicy = Literal["20261216-heavy"]
PHOTO_SWING_MAX_LEAF_MM = 1524
_HUNDREDTH = Decimal("0.01")
_STANDARD_HEIGHT_MM = Decimal("914.4")
_REFERENCE_HEIGHT_MM = Decimal("1219.2")
_REFERENCE_KG_PER_LEAF = Decimal("10")  # includes both faces of each leaf


def photo_gate_handle(handle: GateHandle | None, door_height_mm: int, leaf_count: int) -> tuple[Decimal, dict]:
    if handle is None:
        return Decimal("0"), {}
    door = Decimal(door_height_mm)
    height = min(door, _STANDARD_HEIGHT_MM) if handle == "standard" else door
    half = height / 2
    centre = min(max(Decimal("1000"), half), door - half) if handle == "standard" else half
    per_leaf = height * _REFERENCE_KG_PER_LEAF / _REFERENCE_HEIGHT_MM
    total = (per_leaf * leaf_count).quantize(_HUNDREDTH, rounding=ROUND_HALF_UP)
    return total, {
        "handle": handle,
        "handleHeightMm": float(height),
        "handleCentreFromBottomMm": float(centre.quantize(_HUNDREDTH, rounding=ROUND_HALF_UP)),
        "handleWeightKg": float(total),
        "handleWeightPerLeafKg": float(per_leaf.quantize(_HUNDREDTH, rounding=ROUND_HALF_UP)),
    }

def photo_heavy_wheel_sets(moving_leaf_kg: Decimal) -> tuple[int, int]:
    """Two-stage stock set selection based on the finished sliding leaf, not the assembly."""
    if moving_leaf_kg <= 0:
        return 0, 0
    main_kg = min(moving_leaf_kg, Decimal("1000"))
    extra_kg = max(moving_leaf_kg - Decimal("1000"), Decimal("0"))
    main = int((main_kg / 500).to_integral_value(rounding=ROUND_CEILING))
    extra = int((extra_kg / 200).to_integral_value(rounding=ROUND_CEILING))
    return main, extra
