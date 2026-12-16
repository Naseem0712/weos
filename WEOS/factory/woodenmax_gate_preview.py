"""Read-only gate geometry for WoodenMax. Private rates and factory output stay in CutList."""
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from WEOS.factory.gate_engine import compute_gate, gate_svg
from WEOS.factory.tenant_catalogue import memoize_export_catalogue_reads, vendor_gst

GateType = Literal[
    "sliding_gate", "sliding_swing_gate", "swing_gate",
    "folding_door", "folding_privacy", "fixed_louvers",
]
GateColour = Literal["none", "black", "grey", "anthracite", "champagne", "white"]
FINISHES = {
    "none": ("none", "Uncoated"),
    "black": ("interpon_sn25an__s1", "Jet Black"),
    "grey": ("interpon_sp12an__s1", "Light Grey"),
    "anthracite": ("interpon_sp18an__s1", "Anthracite Grey"),
    "champagne": ("interpon_sda53n__s1", "Champagne"),
    "white": ("interpon_sc18an__s1", "Traffic White"),
}


class WoodenMaxGatePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    type: GateType
    widthMm: float = Field(ge=900, le=6500)
    heightMm: float = Field(ge=900, le=3200)
    colour: GateColour = "black"
    orientation: Literal["vertical", "horizontal"] = "vertical"
    gapMm: float = Field(default=25., ge=4., le=120.)
    foldingLeft: int | None = Field(default=None, ge=0, le=4)
    foldingRight: int | None = Field(default=None, ge=0, le=4)
    infill: Literal["louvers", "grill"] = "louvers"


@lru_cache(maxsize=128)
@memoize_export_catalogue_reads
def _public_gate_preview(body: WoodenMaxGatePreviewBody) -> dict:
    world = body.type
    folding = world in ("folding_door", "folding_privacy")
    if folding:
        left = body.foldingLeft if body.foldingLeft is not None else 2
        right = body.foldingRight if body.foldingRight is not None else 2
        if not 2 <= left + right <= 6 or body.widthMm / (left + right) < 250:
            raise ValueError("Choose two to six folding panels with enough width for each.")
    else:
        left, right = (1, 1) if world == "sliding_swing_gate" else (1, 0)
    finish, label = FINISHES[body.colour]
    cfg = {
        "bayType": world, "qty": 1, "widthMm": body.widthMm, "heightMm": body.heightMm,
        "finish": finish, "foldLeft": left, "foldRight": right,
        "fillType": body.infill, "louverOrientation": body.orientation, "grillOrientation": body.orientation,
        "louverGapMm": body.gapMm, "grillSpacingMm": body.gapMm, "louverSpacingMode": "fixed_gap",
        "frameSectionId": "ms_shs_75x75_3_0", "leafFrameSectionId": "ms_shs_75x75_3_0",
        "trackChannelSectionId": "ms_c_channel_38x100x5_5_0",
    }
    quote = compute_gate(cfg)
    weight = quote.get("weight") or {}
    estimate = weight.get("totalKg") or 0
    return {
        "svg": gate_svg(cfg, quote=quote),
        "widthMm": quote.get("widthMm") or body.widthMm,
        "heightMm": quote.get("heightMm") or body.heightMm,
        "areaSqFt": quote.get("areaSft"),
        "weightKg": round(estimate, 2) if estimate > 0 else None,
        "weightPartial": bool(estimate > 0 and not weight.get("complete")),
        "finishLabel": label,
        "pricingStatus": "quote-only",
        "saleUnit": None,
        "notes": "Design preview only. Final profiles, weight, clearances and fixing are verified for the site.",
    }


def woodenmax_gate_preview(body: WoodenMaxGatePreviewBody) -> dict:
    # Even a signed-in browser cannot blend its private vendor catalogue into
    # the public preview or its process cache.
    token = vendor_gst.set(None)
    try:
        return dict(_public_gate_preview(body))
    finally:
        vendor_gst.reset(token)
