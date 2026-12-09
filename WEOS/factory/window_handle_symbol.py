"""Shared outline geometry from the approved CAD handle reference, not a cutting template."""

CASEMENT_SYSTEMS = frozenset(("casement", "casements", "openable", "opening"))
SLIDING_SYSTEMS = frozenset(("sliding", "telescopic", "synchron", "synchro"))
LEVER_PATH_SVG = "M-66,-4.8 H-.2 Q2.1,-4.8 2.1,-2.5 V2.5 Q2.1,4.8 -.2,4.8 H-66 Z"


TOUCH_POCKET = (-4.5, -24.0, 9.0, 48.0, 2.0)
WINDOW_HANDLE_STYLES = frozenset(("standard", "mortice", "premium", "touch"))


def normalize_window_handle_style(style):
    style = str(style or "").strip().lower()
    return style if style in WINDOW_HANDLE_STYLES else "standard"


def resolve_window_handle_symbol(system, style):
    system = str(system or "").strip().lower()
    style = normalize_window_handle_style(style)
    if system in CASEMENT_SYSTEMS | SLIDING_SYSTEMS and style == "mortice":
        return "mortice"
    if system in SLIDING_SYSTEMS and style == "touch":
        return "touch"
    if system in CASEMENT_SYSTEMS or (system in SLIDING_SYSTEMS and style == "premium"):
        return "casement-lever"
    return ""


def symbol_scale(width, height):
    # Drawing scale only; actual hardware form/dimensions are not changed.
    return max(0.60, min(1.25, max(float(width), float(height)) / 1700.0))


def symbol_dimensions(symbol):
    if symbol == "mortice":
        return -9.0, -56.0, 18.0, 112.0, 1.7, -11.0
    if symbol == "touch":
        return -8.0, -38.0, 16.0, 76.0, 3.8, 0.0
    return -5.2, -14.5, 10.4, 29.0, 5.2, 0.0


def symbol_orientation(side):
    """Local lever points left in SVG coordinates. Mirror/rotate into the sash."""
    if side == "left":
        return 0, -1
    if side == "bottom":
        return 90, 1
    if side == "top":
        return -90, 1
    return 0, 1
