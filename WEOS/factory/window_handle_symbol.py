"""Shared outline geometry from the approved CAD handle reference, not a cutting template."""

CASEMENT_SYSTEMS = frozenset(("casement", "casements", "openable", "opening"))
SLIDING_SYSTEMS = frozenset(("sliding", "telescopic", "synchron", "synchro"))
DEFAULT_HANDLE_REVISION = "lever-100-v1"
TOUCH_HANDLE_REVISION = "touch-110-v2"
DEFAULT_PLATE_WIDTH_MM = 25.0
DEFAULT_VISIBLE_LEVER_MM = 100.0
CASEMENT_PLATE_REVISION = "casement-plate-v2"
GATE_PULL_REVISION = "gate-pull-v3"


def lever_tip_x(symbol, *, casement=False):
    # Draw the visible projection from the edge of the plate, not from its centre.
    width = symbol_dimensions(symbol, casement=casement)[2]
    return -width / 2 - DEFAULT_VISIBLE_LEVER_MM if symbol == "casement-lever" else -66.0


def lever_path_svg(symbol, *, casement=False):
    x = lever_tip_x(symbol, casement=casement)
    return f"M{x:g},-4.8 H-.2 Q2.1,-4.8 2.1,-2.5 V2.5 Q2.1,4.8 -.2,4.8 H{x:g} Z"


TOUCH_POCKET = (-6.5, -37.0, 13.0, 74.0, 2.6)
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
    if system in CASEMENT_SYSTEMS | SLIDING_SYSTEMS:
        return "casement-lever"
    return ""


def symbol_scale(width, height, symbol, *, casement=False):
    if casement or symbol == "casement-lever":
        return 1.0  # actual model mm at every opening size
    if symbol == "touch":
        return max(0.95, min(1.35, max(float(width), float(height)) / 2600.0))
    # Drawing scale only; actual hardware form/dimensions are not changed.
    return max(0.60, min(1.25, max(float(width), float(height)) / 1700.0))


def symbol_dimensions(symbol, *, casement=False):
    if casement:
        if symbol == "mortice":
            return -14.0, -56.0, 28.0, 112.0, 2.6, -11.0
        return -15.0, -57.5, 30.0, 115.0, 7.0, 0.0
    if symbol == "mortice":
        return -9.0, -56.0, 18.0, 112.0, 1.7, -11.0
    if symbol == "touch":
        return -12.0, -55.0, 24.0, 110.0, 4.7, 0.0
    return -DEFAULT_PLATE_WIDTH_MM / 2, -50.0, DEFAULT_PLATE_WIDTH_MM, 100.0, 12.5, 0.0


def symbol_orientation(side):
    """Local lever points left in SVG coordinates. Mirror/rotate into the sash."""
    if side == "left":
        return 0, -1
    if side == "bottom":
        return 90, 1
    if side == "top":
        return -90, 1
    return 0, 1



def is_stale_default_handle_svg(line, svg):
    """Refresh cached window elevations, not stored documents or specialty models."""
    from WEOS.factory.layout_options import line_layout_options
    from WEOS.factory.line_kind import line_world

    if 'data-model-system="gate"' in svg:
        return (
            ('data-role="track_round_bar"' in svg and ('data-gate-track-layout="clearance-v3"' not in svg or
                                                         'data-gate-fixing-section="v2"' not in svg))
            or ('data-role="handle"' in svg and GATE_PULL_REVISION not in svg)
        )
    if 'class="weos-handle"' not in svg:
        return False
    world = line_world(line)
    if world not in ("window", "other"):
        return False
    layout = line_layout_options(line)
    system = layout.get("system")
    if world == "other" and not (line.get("system") or (line.get("options") or {}).get("system")):
        return False
    symbol = resolve_window_handle_symbol(system, layout.get("handleStyle"))
    if str(system or "").lower() in CASEMENT_SYSTEMS or (
        'data-model-system="grid"' in svg and 'data-hinge="1"' in svg
    ):
        return CASEMENT_PLATE_REVISION not in svg
    if symbol == "touch":
        return TOUCH_HANDLE_REVISION not in svg
    return symbol == "casement-lever" and DEFAULT_HANDLE_REVISION not in svg
