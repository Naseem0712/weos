"""Regular 27 mm Domal owner-confirmed cut geometry (22 December 2026).

Two equal glass shutters, same section on each of the four sides.
Do not use for high-end Domal or other panel layouts.
"""
import math


def regular_domal_cuts(width_mm, height_mm):
    """Return whole-mm cuts; halve the width then truncate (989 / 2 = 494)."""
    if not all(math.isfinite(v) for v in (width_mm, height_mm)):
        raise ValueError("Regular Domal opening dimensions must be finite.")
    w, h = math.floor(width_mm - 5), math.floor(height_mm - 5)
    sw, sh = (w - 6) // 2, h - 69
    gw, gh = sw - 110, sh - 110
    if min(gw, gh) <= 0:
        raise ValueError("Regular Domal opening too small for the verified glass deductions.")
    return {"horizontalTrackMm": w, "jambMm": h,
            "sashHorizontalMm": sw, "sashVerticalMm": sh,
            "glassWidthMm": gw, "glassHeightMm": gh,
            "railMm": w, "rule": "regular_domal_27mm_owner_2026_12_22"}
