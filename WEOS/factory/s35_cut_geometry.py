"""Input-driven S35 split-frame 90° rules. No catalogue dimensions are inferred."""
from math import isfinite
from collections.abc import Mapping


def two_track_two_glass(width, height, config, *, glazing):
    if not isinstance(config, Mapping):
        raise ValueError("S35 cut geometry is not configured.")
    glass = config.get("glass")
    glass = glass.get(glazing) if isinstance(glass, Mapping) else None

    def mm(source, key):
        try:
            value = float(source[key])
        except (TypeError, ValueError, KeyError):
            raise ValueError(f"Missing S35 {key} ({glazing} if glass-specific).") from None
        if not isfinite(value) or value < 0:
            raise ValueError(f"Invalid S35 {key}.")
        return value

    w = width - mm(config, "openingMarginWidthMm")
    h = height - mm(config, "openingMarginHeightMm")
    inner = w - mm(config, "leftTrackTakeupMm") - mm(config, "rightTrackTakeupMm")
    head = inner + mm(config, "leftTrackCollarMm") + mm(config, "rightTrackCollarMm")
    leaf_h = h - mm(config, "topGuideTakeupMm") - mm(config, "railProjectionMm")
    leaf_w = (head + mm(config, "interlockOverlapMm") - mm(config, "closingGapMm")) / 2
    sash_rail = leaf_w - mm(config, "handleFaceMm") - mm(config, "interlockFaceMm")
    sash_rail += mm(config, "handleCollarMm") + mm(config, "interlockCollarMm")
    # Practice can call for rounding down to a chosen shop increment.
    step = mm(config, "horizontalCutIncrementMm")
    if step:
        sash_rail = int((sash_rail + 1e-9) / step) * step
    glass_w = sash_rail + mm(glass, "handleBiteMm") + mm(glass, "interlockBiteMm") - mm(glass, "glassMarginWidthMm")
    glass_h = leaf_h - mm(config, "topSashFaceMm") - mm(config, "bottomSashFaceMm")
    glass_h += mm(glass, "topBiteMm") + mm(glass, "bottomBiteMm") - mm(glass, "glassMarginHeightMm")
    rail = inner + mm(config, "railSeatAdjustmentMm")
    if not all(isfinite(v) and v > 0 for v in (w,h,inner,head,leaf_h,leaf_w,sash_rail,glass_w,glass_h,rail)):
        raise ValueError("S35 cuts do not fit these dimensions.")
    return dict(jambMm=h, horizontalTrackMm=head, sashVerticalMm=leaf_h,
                sashHorizontalMm=sash_rail, railMm=rail, glassWidthMm=glass_w,
                glassHeightMm=glass_h)
