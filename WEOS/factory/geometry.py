"""Pure geometry helpers used by all product generators."""

from __future__ import annotations

from math import sqrt
from typing import Sequence

from WEOS.factory.types import Point, Polyline, Rect, Segment


def rect_polyline(rect: Rect, *, closed: bool = True, layer: str = "0", name: str = "") -> Polyline:
    return Polyline(
        (
            Point(rect.x0, rect.y0),
            Point(rect.x1, rect.y0),
            Point(rect.x1, rect.y1),
            Point(rect.x0, rect.y1),
        ),
        closed=closed,
        layer=layer,
        name=name,
    )


def inset_rect(rect: Rect, left: float, bottom: float, right: float, top: float) -> Rect:
    return rect.inset(left, bottom, right, top)


def frame_miter_segments(
    outer: Rect,
    inner: Rect,
    *,
    layer: str = "0",
    name_prefix: str = "miter",
) -> list[Segment]:
    """
    Draw 45° miters at the four corners between an outer and inner frame rectangle.
    Each miter connects the corresponding outer/inner corner.
    """
    corners = [
        (Point(outer.x0, outer.y0), Point(inner.x0, inner.y0), "bl"),
        (Point(outer.x1, outer.y0), Point(inner.x1, inner.y0), "br"),
        (Point(outer.x1, outer.y1), Point(inner.x1, inner.y1), "tr"),
        (Point(outer.x0, outer.y1), Point(inner.x0, inner.y1), "tl"),
    ]
    return [
        Segment(o, i, layer=layer, name=f"{name_prefix}_{tag}")
        for o, i, tag in corners
    ]


def u_polyline_open_right(rect: Rect, *, layer: str = "0", name: str = "") -> Polyline:
    """Open polyline along top-left-bottom (open on the right) — useful for meeting stiles."""
    return Polyline(
        (
            Point(rect.x1, rect.y1),
            Point(rect.x0, rect.y1),
            Point(rect.x0, rect.y0),
            Point(rect.x1, rect.y0),
        ),
        closed=False,
        layer=layer,
        name=name,
    )


def u_polyline_open_left(rect: Rect, *, layer: str = "0", name: str = "") -> Polyline:
    """Open polyline along bottom-right-top (open on the left)."""
    return Polyline(
        (
            Point(rect.x0, rect.y0),
            Point(rect.x1, rect.y0),
            Point(rect.x1, rect.y1),
            Point(rect.x0, rect.y1),
        ),
        closed=False,
        layer=layer,
        name=name,
    )


def vertical_segment(x: float, y0: float, y1: float, *, layer: str = "0", name: str = "") -> Segment:
    return Segment(Point(x, y0), Point(x, y1), layer=layer, name=name)


def horizontal_segment(y: float, x0: float, x1: float, *, layer: str = "0", name: str = "") -> Segment:
    return Segment(Point(x0, y), Point(x1, y), layer=layer, name=name)


def subtract_intervals(
    start: float,
    end: float,
    cuts: Sequence[tuple[float, float]],
    *,
    min_len: float = 0.6,
) -> list[tuple[float, float]]:
    """Keep [start, end] minus each cut interval — used to hide back edges under overlap."""
    if end <= start:
        return []
    segs: list[tuple[float, float]] = [(float(start), float(end))]
    for raw0, raw1 in cuts or ():
        a, b = (float(raw0), float(raw1)) if raw0 <= raw1 else (float(raw1), float(raw0))
        nxt: list[tuple[float, float]] = []
        for s0, s1 in segs:
            if b <= s0 or a >= s1:
                nxt.append((s0, s1))
                continue
            if a > s0:
                nxt.append((s0, min(a, s1)))
            if b < s1:
                nxt.append((max(b, s0), s1))
        segs = nxt
    return [(a, b) for a, b in segs if (b - a) >= min_len]


def hinge_centers_mm(leaf_h_mm: float, count: int = 3) -> list[float]:
    """Casement hinge cy from top of leaf (mm): 100 from top/bottom; extras stacked then mid-span.

    Shallow leaves (ventilators) keep two hinges inset on the stile. Forcing a
    240 mm span used to drop a third hinge through the middle of the glass.
    """
    count = min(max(int(count), 2), 6)
    h = max(float(leaf_h_mm), 40.0)
    if h < 260.0:
        inset = min(max(h * 0.18, 10.0), h * 0.32)
        if inset * 2.0 >= h - 8.0:
            inset = h * 0.22
        return [inset, h - inset]
    top = 100.0 if h >= 280.0 else min(100.0, h * 0.16)
    bot = (h - 100.0) if h >= 280.0 else max(h - 100.0, h * 0.84)
    if bot <= top + 30.0:
        top, bot = h * 0.18, h * 0.82
    if count == 2:
        return [top, bot]
    if count == 3:
        return [top, (top + bot) / 2.0, bot]
    stack = min(48.0, max(28.0, (bot - top) * 0.08))
    top_b = top + stack
    extra = count - 3
    mids = [top_b + (bot - top_b) * i / (extra + 1) for i in range(1, extra + 1)]
    return [top, top_b, *mids, bot]


def hinge_centers_span_mm(leaf_w_mm: float, count: int = 2) -> list[float]:
    """Top-hung hinge cx from the left of the leaf (mm): 12–22% inset, even extras."""
    count = min(max(int(count), 2), 4)
    w = max(float(leaf_w_mm), 80.0)
    inset = min(max(w * 0.12, 18.0), w * 0.22)
    if count == 2:
        return [inset, w - inset]
    if count == 3:
        return [inset, w / 2.0, w - inset]
    span = w - 2.0 * inset
    return [inset + span * i / (count - 1) for i in range(count)]


# Sleek 2D hinge — stadium capsule + horizontal barrel split (not slash / X / pin).
HINGE_FILL = "#f3f2ee"
HINGE_FILL_RGB = (0.953, 0.949, 0.933)
HINGE_STROKE = "#1a1a1a"
HINGE_NOMINAL_THICK_MM = 30.0
HINGE_NOMINAL_LEN_MM = 120.0
HINGE_MAX_LEN_MM = 140.0


def hinge_gap_axis(
    sash_face: float,
    frame_face: float | None = None,
    *,
    toward_frame: float = -1.0,
) -> float:
    """Drawing-mm centre of the outer-frame | leaf stile gap.

    Place the capsule on this axis so half sits on the outer (or mullion) and
    half on the door. ``toward_frame`` is the sign from sash toward the outer
    frame: -1 for left jamb / top head (SVG y-down), +1 for right jamb.

    Overlap or flush → sash outer face (visible meeting line). Inset clearance
    → midpoint of the two faces.
    """
    sf = float(sash_face)
    if frame_face is None:
        return sf
    ff = float(frame_face)
    if (sf - ff) * float(toward_frame) >= -0.05:
        return sf
    return (sf + ff) / 2.0


def hinge_capsule_size_mm(
    leaf_span_mm: float,
    stile_t_mm: float,
    *,
    orientation: str = "vertical",
) -> tuple[float, float]:
    """Drawing-mm (width, height) for a thin stadium hinge.

    Target ~30 × 120 mm (2× prior thickness, ~+40% length). Length ≤ min(140,
    16% of leaf span); thickness ≤ 0.72× stile. Tiny leaves shrink both axes
    to keep a capsule (not a blob). ``orientation='horizontal'`` rotates it
    (top-hung head hinges).
    """
    span = max(float(leaf_span_mm), 1.0)
    stile = max(float(stile_t_mm), 1.0)
    max_len = min(HINGE_MAX_LEN_MM, max(span * 0.16, 20.0))
    max_thick = max(stile * 0.72, 4.0)

    length = min(HINGE_NOMINAL_LEN_MM, max_len)
    thick = min(HINGE_NOMINAL_THICK_MM, max_thick)
    # Capsule aspect ~1:3.5–1:5.5 (30×105–140). Tiny leaves slim the thickness.
    if length > thick * 5.5:
        length = min(length, thick * 5.5)
    if length < thick * 3.5:
        thick = min(max(length / 4.0, 4.0), max_thick)
    length = min(max(length, 20.0), max_len)
    thick = min(max(thick, 4.0), max_thick)
    if length < thick * 3.5:
        thick = max(length / 4.0, 4.0)

    if str(orientation or "vertical").lower().startswith("h"):
        return (length, thick)
    return (thick, length)


def hinge_capsule_geom(
    cx: float,
    cy: float,
    w: float,
    h: float,
) -> dict[str, float]:
    """Stadium box + horizontal barrel-split line through the capsule centre."""
    ww = max(float(w), 0.8)
    hh = max(float(h), 0.8)
    return {
        "x": float(cx) - ww / 2.0,
        "y": float(cy) - hh / 2.0,
        "w": ww,
        "h": hh,
        "rx": min(ww, hh) * 0.49,
        "cx": float(cx),
        "cy": float(cy),
        "x1": float(cx) - ww / 2.0,
        "y1": float(cy),
        "x2": float(cx) + ww / 2.0,
        "y2": float(cy),
    }


def casement_hinge_svg(
    cx: float,
    cy: float,
    *,
    w: float,
    h: float,
    stroke: str = HINGE_STROKE,
    stroke_width: float = 0.55,
    extra_attrs: str = "",
    fill: str | None = None,
    segments: int = 3,
) -> str:
    """2D stadium hinge: round heads + horizontal barrel splits (shared SVG glyph).

    ``(cx, cy)`` is the hinge centre in the same SVG space as ``w`` / ``h``.
    Place that centre with ``hinge_gap_axis`` (sash outer / stile gap).

    Default ``segments=3`` → two divider lines between knuckle bars (casement
    look: ~33 mm bars in a 100 mm hinge). Set ``fill="none"`` for line-only.
    """
    g = hinge_capsule_geom(cx, cy, w, h)
    extra = f" {extra_attrs.strip()}" if extra_attrs and extra_attrs.strip() else ""
    sw = max(float(stroke_width), 0.35)
    fill_v = HINGE_FILL if fill is None else str(fill)
    segs = max(int(segments), 2)
    parts = [
        f'<rect x="{g["x"]:.2f}" y="{g["y"]:.2f}" width="{g["w"]:.2f}" height="{g["h"]:.2f}" '
        f'rx="{g["rx"]:.2f}" fill="{fill_v}" stroke="{stroke}" stroke-width="{sw:.2f}" '
        f'data-hinge="1" data-hinge-split="h" data-hinge-segments="{segs}"{extra}/>'
    ]
    # Divider lines between knuckle bars (segments=3 → 2 mid lines)
    for i in range(1, segs):
        yy = g["y"] + g["h"] * (i / segs)
        # Meet the real outline at both ends, including on rotated/wide hinges.
        r = g["rx"]
        curve = max(0.0, r - min(yy - g["y"], g["y"] + g["h"] - yy))
        inset = r - sqrt(max(0.0, r * r - curve * curve))
        parts.append(
            f'<line x1="{g["x1"] + inset:.2f}" y1="{yy:.2f}" x2="{g["x2"] - inset:.2f}" y2="{yy:.2f}" '
            f'stroke="{stroke}" stroke-width="{max(sw * 0.7, 0.35):.2f}" data-hinge-split="h" '
            f'data-hinge-bar="{i}"/>'
        )
    return "".join(parts)

