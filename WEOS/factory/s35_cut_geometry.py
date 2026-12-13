"""Input-driven S35 split-frame 90° rules. No catalogue dimensions are inferred."""
from math import isfinite
from collections.abc import Mapping


def sliding_glass_cuts(width, height, config, *, glazing, shutter_count):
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
    for key, sign in (("bottomGuideTakeupMm", -1), ("topGuideCollarMm", 1), ("bottomGuideCollarMm", 1)):
        if key in config:
            leaf_h += sign * mm(config, key)

    def down(value, step):
        return int((value + 1e-9) / step) * step if step and value > 0 else value

    leaf_step = mm(config, "leafSizingIncrementMm") if "leafSizingIncrementMm" in config else 0
    usable = head - mm(config, "closingGapMm")
    overlap = mm(config, "interlockOverlapMm")
    if usable <= 0:
        raise ValueError("S35 closing gap exceeds the available track span.")
    if shutter_count == 2:
        leaf_w = (usable + overlap) / 2
    elif shutter_count == 3:
        leaf_w = (usable + 2 * overlap) / 3
    elif shutter_count == 4:
        # Two equal centre-closing groups; subtract the overall gap once.
        leaf_w = (usable / 2 + overlap) / 2
    else:
        raise ValueError("S35 geometry requires two, three or four glass shutters.")
    inner_sash_w = down(leaf_w, leaf_step) - mm(config, "handleFaceMm") - mm(config, "interlockFaceMm")
    inner_sash_h = leaf_h - mm(config, "topSashFaceMm") - mm(config, "bottomSashFaceMm")
    sash_rail = inner_sash_w + mm(config, "handleCollarMm") + mm(config, "interlockCollarMm")
    # Practice can call for rounding down to a chosen shop increment.
    step = mm(config, "horizontalCutIncrementMm")
    sash_rail = down(sash_rail, step)
    glass_w = sash_rail + mm(glass, "handleBiteMm") + mm(glass, "interlockBiteMm") - mm(glass, "glassMarginWidthMm")
    glass_h = down(leaf_h, leaf_step) - mm(config, "topSashFaceMm") - mm(config, "bottomSashFaceMm")
    glass_h += mm(glass, "topBiteMm") + mm(glass, "bottomBiteMm") - mm(glass, "glassMarginHeightMm")
    glass_step = mm(config, "glassCutIncrementMm") if "glassCutIncrementMm" in config else 0
    glass_w, glass_h = down(glass_w, glass_step), down(glass_h, glass_step)
    rail = inner + mm(config, "railSeatAdjustmentMm")
    if not all(isfinite(v) and v > 0 for v in (w,h,inner,head,leaf_h,leaf_w,inner_sash_w,inner_sash_h,sash_rail,glass_w,glass_h,rail)):
        raise ValueError("S35 cuts do not fit these dimensions.")
    return dict(jambMm=h, horizontalTrackMm=head, sashVerticalMm=round(leaf_h, 6),
                sashHorizontalMm=sash_rail, railMm=rail, glassWidthMm=glass_w,
                glassHeightMm=glass_h, innerSashWidthMm=round(inner_sash_w, 6),
                innerSashHeightMm=round(inner_sash_h, 6))


def two_track_two_glass(width, height, config, *, glazing):
    """Backwards-compatible two-shutter geometry for other S35 products."""
    return sliding_glass_cuts(width, height, config, glazing=glazing, shutter_count=2)
