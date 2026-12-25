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


# Versioned per-item workshop setting.  Do not apply to historical lines without
# an explicit snapshot, other series, or anonymous marketing quotations.
GULF_HEIGHT_DEFAULTS = {
    "version": 1, "outerMarginMm": 5.0, "topTrackMm": 30.0,
    "bottomTrackMm": 30.0, "topInsertionMm": 15.0, "railMm": 3.0,
}


def gulf_height_rule(height, raw, *, _deduction_adjustment=0):
    if not isinstance(raw, Mapping) or raw.get("version") != 1:
        raise ValueError("Invalid Gulf height rule version.")
    values = {}
    for key, default in GULF_HEIGHT_DEFAULTS.items():
        if key == "version":
            continue
        value = raw.get(key, default)
        try:
            if isinstance(value, bool):
                raise ValueError()
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Gulf height: invalid {key}.") from None
        if not isfinite(value) or not 0 <= value <= 150:
            raise ValueError(f"Gulf height: invalid {key}.")
        values[key] = value
    if (values["topTrackMm"] <= 0 or values["bottomTrackMm"] <= 0
            or values["topInsertionMm"] > values["topTrackMm"]):
        raise ValueError("Gulf height: track must be positive and insertion cannot exceed top track.")
    outer = height - values["outerMarginMm"]
    deduction = values["topTrackMm"] - values["topInsertionMm"] + values["bottomTrackMm"] + values["railMm"]
    deduction += _deduction_adjustment
    vertical = outer - deduction
    if not isfinite(outer) or deduction < 0 or vertical <= 0:
        raise ValueError("Gulf height: deductions exceed available opening.")
    return {"version": 1, **values, "outerHeightMm": round(outer, 3),
            "shutterDeductionMm": round(deduction, 3), "shutterVerticalMm": round(vertical, 3)}

S35_TRACK_V2_DEFAULTS = {
    "35mm_gulf": {"version": 2, "series": "35mm_gulf", "outerMarginMm": 5,
                  "outerMarginWidthMm": 5, "topTrackMm": 30, "bottomTrackMm": 30,
                  "topInsertionMm": 15, "railMm": 5},
    "35mm_prestige": {"version": 2, "series": "35mm_prestige", "outerMarginMm": 5,
                      "outerMarginWidthMm": 5, "topTrackMm": 48, "bottomTrackMm": 48,
                      "topInsertionMm": 22, "railMm": 5},
}


S35_PRESTIGE_V3_DEFAULTS = {**S35_TRACK_V2_DEFAULTS["35mm_prestige"], "version": 3}
S35_GULF_V4_DEFAULTS = {**S35_TRACK_V2_DEFAULTS["35mm_gulf"], "version": 4}


def s35_track_rule(width, height, raw, series):
    """Confirmed frame and shutter vertical workshop dimensions only.

    v1 is historical Gulf and never silently migrated. v2 preserves the actual
    selected profile rates and all pending configuration-specific shutter widths.
    """
    if not isinstance(raw, Mapping):
        raise ValueError("Invalid S35 workshop rule.")
    if raw.get("version") == 1 and series == "35mm_gulf":
        return gulf_height_rule(height, raw)
    version = raw.get("version")
    if (version not in (2, 3, 4) or raw.get("series") != series or series not in S35_TRACK_V2_DEFAULTS
            or (version == 3 and series != "35mm_prestige")
            or (version == 4 and series != "35mm_gulf")):
        raise ValueError("S35 workshop rule belongs to a different series or version.")
    default = S35_TRACK_V2_DEFAULTS[series]
    for key in ("topInsertionMm", "railMm"):
        if key in raw and raw[key] != default[key]:
            raise ValueError(f"S35 workshop: {key} must match the confirmed series rule.")
    # Track depth and installation margins are the per-item controls; insertion,
    # actual rail (3mm), extra clearance (2mm) and 18mm butt deduction are fixed.
    legacy = {**GULF_HEIGHT_DEFAULTS, **{k: raw.get(k, default[k])
                 for k in ("outerMarginMm", "topTrackMm", "bottomTrackMm")},
              "topInsertionMm": default["topInsertionMm"], "railMm": 5}
    # Prestige v3: owner-confirmed aggregate 70 mm at standard 48/48 mm tracks.
    # The 9 mm correction is not a separate clearance or inferred component.
    # Actual track-depth edits adjust the aggregate by their change from standard.
    # Gulf v4: measured 48 mm aggregate at 30/30 mm track and the
    # confirmed 58 mm shutter face, including the 5 mm rail allowance.
    # The 2 mm calibration is aggregate, not a new physical rail dimension.
    result = gulf_height_rule(height, legacy, _deduction_adjustment={3: -9, 4: -2}.get(version, 0))
    try:
        wm = raw.get("outerMarginWidthMm", default["outerMarginWidthMm"])
        if isinstance(wm, bool): raise ValueError()
        wm = float(wm)
    except (TypeError, ValueError):
        raise ValueError("S35 workshop: invalid width installation margin.") from None
    if not isfinite(wm) or not 0 <= wm <= 150:
        raise ValueError("S35 workshop: invalid width installation margin.")
    outer_width = width - wm
    horizontal = outer_width - 36
    if not isfinite(horizontal) or horizontal <= 0:
        raise ValueError("S35 workshop: horizontal track does not fit opening.")
    return {**result, "version":version, "series":series, "outerMarginWidthMm":wm,
            "outerWidthMm":round(outer_width,3), "horizontalTrackMm":round(horizontal,3),
            "horizontalButtDeductionMm":36, "actualRailMm":3, "railClearanceMm":2}
