"""
Geometry Engine — sliding layout from named profile geometry rules.

Supports optional fix partitions (top/bottom/left/right) and mesh track count.
Coordinates are never hardcoded; every inset/width comes from profile JSON geometry.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

from WEOS.factory.dimensioning import (
    DimStyleParams,
    dim_offset_above,
    dim_offset_below,
    dim_offset_left,
    dim_offset_right,
    horizontal_dim,
    vertical_dim,
)
from WEOS.factory.geometry import (
    frame_miter_segments,
    hinge_capsule_size_mm,
    hinge_centers_mm,
    hinge_centers_span_mm,
    hinge_gap_axis,
    horizontal_segment,
    rect_polyline,
    subtract_intervals,
    u_polyline_open_left,
    u_polyline_open_right,
    vertical_segment,
)
from WEOS.factory.layout_options import (
    casement_cell_count,
    normalize_casement_bands,
    casement_panel_subdivision,
    external_fixed_modules,
)
from WEOS.factory.types import DrawingModel, Point, Rect, Segment

# Fold & Sliding size envelope (feet → mm)
MM_PER_FOOT = 304.8
BIFOLD_MAX_WIDTH_MM = 25.0 * MM_PER_FOOT   # 7620 mm
BIFOLD_MAX_HEIGHT_MM = 12.0 * MM_PER_FOOT  # 3657.6 mm
# Casement seating: outer + mullion wings are always 20 mm each side.
# Catalogue mullion face = overall (wings + body); body = face − 40.
CASEMENT_WING_MM = 20.0
DEFAULT_SASH_OVERLAP_MM = CASEMENT_WING_MM
DEFAULT_MULLION_BODY_MM = 20.0  # visible face between closed doors when face unknown
DEFAULT_MULLION_FACE_MM = DEFAULT_MULLION_BODY_MM + 2.0 * CASEMENT_WING_MM  # 60
DEFAULT_MULLION_GAP_MM = DEFAULT_MULLION_FACE_MM  # layout gap = full face
DEFAULT_TOP_HUNG_OVERLAP_MM = 10.0
_TOP_HUNG_ROLES = frozenset({"top_hung", "tophung", "top-hung", "top hung", "top"})
_FIX_ROLES = frozenset({"fix", "fixed"})
_DOOR_ROLES = frozenset({"openable", "door", "top_hung"})


def _clamp_mm(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = default
    if v <= 0:
        v = default
    return min(max(v, lo), hi)


def resolve_casement_mullion_seating(
    mullion_gap_mm: Any = None,
    sash_overlap_mm: Any = None,
    *,
    section_sizes: Mapping[str, Any] | None = None,
) -> tuple[float, float, float]:
    """Return ``(face_mm, wing_mm, body_mm)`` for casement mullion / door seating.

    * ``wing`` — door overlap onto outer frame and mullion wings (default 20).
    * ``face`` — catalogue overall mullion face (wings + body).
    * ``body`` — visible elevation face between closed doors (= face − 2×wing).

    Legacy callers that passed a small ``mullionGapMm`` (10–40) meant the visible
    body; those values are expanded to ``body + 2×wing`` so doors no longer cover
    the entire mullion.
    """
    wing = _clamp_mm(sash_overlap_mm, 10.0, 30.0, CASEMENT_WING_MM)
    face: float | None = None
    try:
        gap_v = float(mullion_gap_mm) if mullion_gap_mm is not None else 0.0
    except (TypeError, ValueError):
        gap_v = 0.0
    # Explicit full-face gap wins over series sectionSizes.
    if gap_v > (2.0 * wing) + 5.0:
        face = gap_v
    elif gap_v > 0:
        # Legacy visible-gap / body value — expand to full face including wings.
        body_legacy = max(gap_v, DEFAULT_MULLION_BODY_MM)
        face = body_legacy + 2.0 * wing
    if face is None and section_sizes:
        raw = section_sizes.get("mullion")
        try:
            if raw is not None and float(raw) > 0:
                face = float(raw)
        except (TypeError, ValueError):
            face = None
    if face is None:
        face = DEFAULT_MULLION_FACE_MM
    face = max(float(face), 2.0 * wing + 1.0)
    body = max(face - 2.0 * wing, 1.0)
    return face, wing, body


def _casement_cell_role(raw: Any, *, is_fixed: bool = False) -> str:
    t = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    # A mixed slider can be in the legacy non-hinged/fixed bitset.
    # Its explicit role still owns the bay and must survive into the drawing.
    if t in ("sliding", "slider", "slide"):
        return "sliding"
    if is_fixed or t in _FIX_ROLES:
        return "fix"
    if t in _TOP_HUNG_ROLES:
        return "top_hung"
    if t in ("door", "doors", "side_hung_door", "casement_door"):
        return "door"
    return "openable"


def _hinge_knuckle_rects(
    hx: float,
    y0: float,
    leaf_h: float,
    stile_t: float,
    count: int = 3,
) -> list[Rect]:
    """Stadium hinge boxes centred on ``hx`` (stile gap via ``hinge_gap_axis``)."""
    kw, kh = hinge_capsule_size_mm(leaf_h, stile_t)
    out: list[Rect] = []
    for y_mm in hinge_centers_mm(leaf_h, count):
        ky = y0 + y_mm
        out.append(Rect(hx - kw / 2.0, ky - kh / 2.0, hx + kw / 2.0, ky + kh / 2.0))
    return out


def _top_hinge_knuckle_rects(
    hy: float,
    x0: float,
    leaf_w: float,
    stile_t: float,
    count: int = 2,
) -> list[Rect]:
    """Horizontal stadium hinges centred on ``hy`` (head gap via ``hinge_gap_axis``)."""
    kw, kh = hinge_capsule_size_mm(leaf_w, stile_t, orientation="horizontal")
    out: list[Rect] = []
    for x_mm in hinge_centers_span_mm(leaf_w, count):
        cx = x0 + x_mm
        out.append(Rect(cx - kw / 2.0, hy - kh / 2.0, cx + kw / 2.0, hy + kh / 2.0))
    return out


def _bottom_rail_handle(outer: Rect, glass: Rect, stile_t: float) -> Rect:
    """Casement-style handle sitting on the bottom-rail / glass meeting line."""
    fw = max(float(stile_t), 8.0)
    hw = max(fw * 0.55, 14.0)
    hh = max(min(fw * 1.35, 70.0), 28.0)
    xc = (outer.x0 + outer.x1) / 2.0
    yc = glass.y0
    return Rect(xc - hw / 2.0, yc - hh / 2.0, xc + hw / 2.0, yc + hh / 2.0)


@dataclass(frozen=True, slots=True)
class FixPanel:
    side: str
    size_mm: float
    role: str
    outer: Rect
    glass: Rect
    profile_series: str | None = None


@dataclass(frozen=True, slots=True)
class ShutterPanel:
    """One sliding sash (glass or mesh) inside the sliding band.

    depth: 0 = frontmost (inner / room side); larger = further back (outer track).
    track_label: friendly track name ('front' / 'back' / 'mesh' / 'fix').
    open_dir: -1 slides left, +1 slides right, 0 = fixed / non-operable.
    handle_side: which vertical stile carries the handle ('left' / 'right' / None).
    """

    index: int
    role: str
    operable: bool
    outer: Rect
    glass: Rect
    depth: int
    track_label: str
    open_dir: int
    handle_side: str | None = None
    handle: Rect | None = None
    nom_x0: float = 0.0
    nom_x1: float = 0.0
    nom_y0: float = 0.0
    nom_y1: float = 0.0
    pack: str = ""
    hinge_side: str | None = None
    band_index: int = 0

    @property
    def nominal_width(self) -> float:
        return self.nom_x1 - self.nom_x0

    @property
    def nominal_height(self) -> float:
        return self.nom_y1 - self.nom_y0


SLIDING_HANDLE_CHOICE_MIN_SHUTTERS = 4


def _sanitize_sliding_handle_overrides(
    overrides: Mapping[int, Mapping[str, Any]], glass_count: int
) -> dict[int, Mapping[str, Any]]:
    """Keep only what a sliding window may legitimately override.

    * 2 / 3 shutters: no per-shutter choice at all — handles sit on the outer
      stiles (A1 right stile, A-last left stile) and never on the interlock.
    * 4+ shutters: the user may pick, per shutter, ``left`` / ``right`` / ``none``.
      ``role`` / ``x`` / ``y`` (casement free-positioning) are always dropped.
    """
    if int(glass_count) < SLIDING_HANDLE_CHOICE_MIN_SHUTTERS:
        return {}
    out: dict[int, Mapping[str, Any]] = {}
    for idx, cfg in dict(overrides or {}).items():
        if not isinstance(cfg, Mapping) or "side" not in cfg:
            continue
        side = str(cfg.get("side") or "").strip().lower()
        if side not in ("left", "right", "none"):
            continue
        out[int(idx)] = {"side": side}
    return out


def supports_three_track_fixed_stack(setup: Mapping[str, Any] | None) -> bool:
    """A series must actually supply two distinct slim/reinforced profiles."""
    sliding = (setup or {}).get("sliding") or {}
    sh = sliding.get("shutters") or {}
    slim = sh.get("interlockSlim") or sh.get("interlockSide") or {}
    renf = sh.get("interlockRenf") or {}
    def identity(sec):
        return str(sec.get("sectionId") or sec.get("name") or "").strip().lower()
    return bool(identity(slim) and identity(renf) and identity(slim) != identity(renf))


def _build_shutters(
    area: Rect,
    *,
    frame_width: float,
    glass_clip: float,
    interlock_width: float,
    glass_count: int,
    mesh_count: int,
    opening: str,
    fixed_set: set[int],
    handle_length: float | None,
    system: str = "sliding",
    handle_level: float = 0.5,
    handle_overrides: Mapping[Any, Any] | None = None,
    opening_side: str = "right",
    track_count: float | None = None,
    equal_lapped_sashes: bool = False,
    stack_fixed_end: bool = False,
) -> tuple[list[ShutterPanel], list[Rect], list[Rect]]:
    """Divide the band into exactly-equal glass sashes (+ mesh sashes).

    Each sash gets an identical nominal share of the usable width
    (``band_width / glass_count``) so widths sum back to the usable width with no
    leftover mm.

    ``system`` selects behaviour:
      * ``sliding`` — back-track sashes lap the front-track neighbour by the
        interlock (front/back stagger); 2-sash windows carry handles on the
        OUTER vertical stiles (real slider look), others meet at the centre.
      * ``casement`` — coplanar openable sashes with handles on the centre-meeting
        stile and hinges on the OPPOSITE (outer) stile.

    Handle vertical position is a shared level (``handle_level`` as a 0..1 fraction
    of the sash height) so sliding handles line up. ``handle_overrides`` maps a
    panel index → ``{"side": left|right|none, "x": 0..1, "y": 0..1}`` to move a
    handle anywhere (casement) or remove/add it on any panel.

    Returns ``(panels, handles, hinges)``.
    """
    fw = float(frame_width)
    iw = float(interlock_width)
    G = max(int(glass_count), 1)
    x0, y0, x1, y1 = area.x0, area.y0, area.x1, area.y1
    band_w = x1 - x0
    band_h = y1 - y0
    casement = str(system).strip().lower() in ("casement", "openable", "opening")
    # Exact equal nominal boundaries (last boundary pinned to x1 → no rounding drift)
    bounds = [x0 + (band_w * k) / G for k in range(G + 1)]
    bounds[0] = x0
    bounds[-1] = x1

    hlen = float(handle_length) if handle_length and handle_length > 0 else max(min(band_h * 0.16, 300.0), 120.0)
    hlen = min(hlen, band_h * 0.9)
    hw = max(fw * 0.5, 12.0)
    # Interlock lap: the front sash laps a FULL stile over the back sash so the two
    # meeting stiles nest into a single tight interlock band (no mullion-like gap).
    overlap = min(max(fw, iw), (band_w / G) * 0.45)
    hlevel = min(max(float(handle_level), 0.04), 0.96)

    overrides: dict[int, Mapping[str, Any]] = {}
    for k, v in dict(handle_overrides or {}).items():
        try:
            overrides[int(k)] = v if isinstance(v, Mapping) else {}
        except (TypeError, ValueError):
            continue
    if not casement:
        # Sliding handles/locks live on the OUTER vertical stiles by rule. Casement
        # leftovers (role / x / centre-meeting sides) must never move them onto an
        # interlock. Only a 4+ shutter window offers a handle-position choice, and
        # even then only the stile side (left / right / none) is user-selectable.
        overrides = _sanitize_sliding_handle_overrides(overrides, G)

    center_l = (G - 1) // 2
    center_r = G // 2
    mode = "center" if str(opening or "").strip().lower() in ("center", "centre") else "telescopic"
    slide_side = str(opening_side or "right").strip().lower()
    if slide_side not in ("left", "right"):
        slide_side = "right"

    # Glass tracks available for sashes (mesh rides its own front track on
    # 2.5 / 3 / 4-track). A 4-track frame gives 4 sliding sashes one track each.
    try:
        tc_glass = int(float(track_count)) if track_count is not None else 0
    except (TypeError, ValueError):
        tc_glass = 0
    own_track_each = (not casement) and tc_glass >= 4 and G >= 4

    def depth_for(i: int) -> int:
        if casement:
            return 1  # coplanar openable sashes
        if stack_fixed_end:
            # Fixed sash occupies the outside track, moving sashes the two
            # inner tracks. Mirror the track order when the fixed jamb is right.
            return G-i if slide_side == "left" else i+1
        if own_track_each:
            # 4-track: every sash on its own track. Center opening keeps the two
            # inner (meeting) sashes frontmost, outer sashes behind them.
            if mode == "center":
                order = [0] * G
                rank = 0
                for k in range(G):
                    # alternate from the centre outwards: center_r, center_l, center_r+1, center_l-1 …
                    idx = center_r + (k + 1) // 2 if k % 2 == 0 else center_l - k // 2
                    if 0 <= idx < G and order[idx] == 0:
                        rank += 1
                        order[idx] = rank
                for k in range(G):
                    if order[k] == 0:
                        rank += 1
                        order[k] = rank
                return order[i]
            return G - i
        if mode == "center":
            if G == 2:
                return 2 if i == 0 else 1
            return min(abs(i - center_l), abs(i - center_r)) + 1
        return G - i  # telescopic: leftmost deepest, rightmost frontmost

    depths = [(G + 1) if i in fixed_set and not stack_fixed_end else depth_for(i) for i in range(G)]

    def default_handle_side(i: int, operable: bool) -> str | None:
        # Fixed panels NEVER carry a handle (applies to every system).
        if not operable:
            return None
        if casement:
            # Handle on the centre-meeting stile (hinge ends up on the outer stile)
            return "right" if i <= center_l else "left"
        # --- Sliding handle / lock placement ---
        # Center opening (4 glass): centre meeting stiles + outer track-side stiles.
        # Side opening (2 / 3 / 4+ override): outer track-side verticals only —
        # never a handle on every interlock / middle meeting stile.
        if mode == "center" and G >= 4:
            if i == 0:
                return "left"
            if i == G - 1:
                return "right"
            return "right" if i <= center_l else "left"
        if i == 0:
            return "left"
        if i == G - 1:
            return "right"
        return None

    def make_handle(nom_a: float, nom_b: float, side: str | None, x_frac: float | None, y_frac: float) -> Rect | None:
        if side == "none":
            return None
        yc = y0 + band_h * y_frac
        if x_frac is not None:
            xc = nom_a + (nom_b - nom_a) * min(max(x_frac, 0.0), 1.0)
        elif side == "right":
            xc = nom_b - fw / 2.0
        elif side == "left":
            xc = nom_a + fw / 2.0
        else:
            return None
        return Rect(xc - hw / 2.0, yc - hlen / 2.0, xc + hw / 2.0, yc + hlen / 2.0)

    panels: list[ShutterPanel] = []
    handles: list[Rect] = []
    hinges: list[Rect] = []

    for i in range(G):
        nom_x0 = bounds[i]
        nom_x1 = bounds[i + 1]
        # Front sash (smaller depth) laps OVER a differing-depth neighbour by the
        # interlock; the back sash keeps its nominal edge (hidden behind front).
        xa, xb = nom_x0, nom_x1
        if not casement and equal_lapped_sashes:
            # Divide the physical interlock lap between the equal sashes.
            # A same-track centre meeting does not overlap.
            if i > 0 and depths[i] != depths[i - 1]:
                xa -= overlap / 2
            if i < G - 1 and depths[i] != depths[i + 1]:
                xb += overlap / 2
        elif not casement:
            if i > 0 and depths[i] != depths[i - 1] and depths[i] < depths[i - 1]:
                xa = nom_x0 - overlap
            if i < G - 1 and depths[i] != depths[i + 1] and depths[i] < depths[i + 1]:
                xb = nom_x1 + overlap
        outer = Rect(xa, y0, xb, y1)
        glass = outer.inset(fw, fw, fw, fw)
        ov_cfg = overrides.get(i) or {}
        role = str(ov_cfg.get("role") or "").strip().lower()
        is_fixed = i in fixed_set
        if role in ("fix", "fixed"):
            is_fixed = True
        elif role in ("openable", "open", "casement", "hinged"):
            is_fixed = False
        operable = not is_fixed
        handle_side = ov_cfg.get("side") if "side" in ov_cfg else default_handle_side(i, operable)
        x_frac = ov_cfg.get("x")
        try:
            x_frac = float(x_frac) if x_frac is not None else None
        except (TypeError, ValueError):
            x_frac = None
        try:
            y_frac = float(ov_cfg["y"]) if "y" in ov_cfg else hlevel
        except (TypeError, ValueError):
            y_frac = hlevel
        # Sliding handles share the common vertical level (equal on every sash)
        if not casement:
            y_frac = hlevel

        handle_rect = make_handle(nom_x0, nom_x1, handle_side, x_frac, y_frac) if handle_side else None
        if handle_rect is not None:
            handles.append(handle_rect)

        # Open direction: 2-panel sashes slide past each other; 4-panel center
        # middle pair slide apart (outward); side opening all toward L/R side.
        if operable:
            if casement:
                open_dir = 1 if (i <= center_l) else -1
            elif G == 2:
                open_dir = 1 if i == 0 else -1
            elif mode == "center":
                open_dir = -1 if i <= center_l else 1
            else:
                open_dir = -1 if slide_side == "left" else 1
        else:
            open_dir = 0

        # Casement hinge is on the OPPOSITE stile from the handle
        hinge_side: str | None = None
        if casement and handle_rect is not None:
            handle_cx = (handle_rect.x0 + handle_rect.x1) / 2.0
            on_right = handle_cx > (nom_x0 + nom_x1) / 2.0
            hinge_side = "left" if on_right else "right"
            hx = hinge_gap_axis(
                outer.x0 if hinge_side == "left" else outer.x1,
                nom_x0 if hinge_side == "left" else nom_x1,
                toward_frame=-1.0 if hinge_side == "left" else 1.0,
            )
            hinges.extend(_hinge_knuckle_rects(hx, y0, band_h, fw, 3))  # legacy path; banded uses hinges_per_door

        depth = depths[i]
        if is_fixed:
            track_label = "fix"
        elif casement:
            track_label = "sash"
        else:
            track_label = "front" if depth == 1 else "back"

        panels.append(
            ShutterPanel(
                index=i,
                role="glass",
                operable=operable,
                outer=outer,
                glass=glass,
                depth=depth,
                track_label=track_label,
                open_dir=open_dir,
                handle_side=handle_side if handle_side != "none" else None,
                handle=handle_rect,
                nom_x0=nom_x0,
                nom_x1=nom_x1,
                hinge_side=hinge_side,
            )
        )

    if mesh_count and mesh_count > 0 and not casement:
        # Mesh rule: each mesh sash is EXACTLY one sliding-panel wide (band_w / G),
        # never the full opening, and it always parks at a SIDE of the window:
        # 1 mesh → left jamb, 2 mesh → one at each jamb (left + right), further
        # meshes alternate inward (left+1, right-1, …).
        panel_w = band_w / G
        slots: list[int] = []
        lo_slot, hi_slot = 0, G - 1
        for j in range(int(mesh_count)):
            if j % 2 == 0:
                slot = lo_slot
                lo_slot += 1
            else:
                slot = hi_slot
                hi_slot -= 1
            slots.append(min(max(slot, 0), G - 1))
        for j, slot in enumerate(slots):
            mx0 = x0 + panel_w * slot
            mx1 = min(mx0 + panel_w, x1)
            mouter = Rect(mx0, y0, mx1, y1)
            # Same sash-profile inset as glass lites so the wire net sits inside
            # the inner opening (hatch must never paint the mesh frame / jamb).
            mglass = mouter.inset(fw, fw, fw, fw)
            panels.append(
                ShutterPanel(
                    index=G + j,
                    role="mesh",
                    operable=True,
                    outer=mouter,
                    glass=mglass,
                    depth=0,
                    track_label="mesh",
                    open_dir=0,
                    handle_side=None,
                    handle=None,
                    nom_x0=mx0,
                    nom_x1=mx1,
                )
            )
    return panels, handles, hinges


def _resolve_band_sizes(raw: Sequence[float | None], usable: float, min_size: float) -> list[float]:
    """Absolute mm sizes summing to ``usable`` (equal fill for missing entries)."""
    n = max(len(raw), 1)
    vals: list[float | None] = list(raw) if raw else [None]
    while len(vals) < n:
        vals.append(None)
    vals = vals[:n]
    known = [float(v) for v in vals if v is not None and v > 0]
    miss = [i for i, v in enumerate(vals) if v is None or v <= 0]
    if miss:
        remain = max(usable - sum(known), min_size * len(miss))
        fill = remain / len(miss)
        for i in miss:
            vals[i] = fill
    widths = [float(v or min_size) for v in vals]
    total = sum(widths) or 1.0
    return [usable * (w / total) for w in widths]


def _build_casement_leaves(
    inner: Rect,
    *,
    frame_width: float,
    outer_w: float,
    outer_h: float,
    glass_count: int,
    sash_overlap: float,
    mullion_gap: float,
    handle_overrides: Mapping[Any, Any] | None,
    handle_level: float,
    handle_length: float | None,
    fixed_set: set[int],
    index_offset: int = 0,
    band_index: int = 0,
    hinges_per_door: int = 3,
) -> tuple[list[ShutterPanel], list[Rect], list[Rect], list[Rect]]:
    """Casement partitions: mullions + sashes that overlap frame/mullion by sash_overlap.

    Vertical mullions live only inside ``inner`` (one horizontal band after any
    top/bottom/left/right fix partitions, or one height-split row), so a top
    full-width fix / upper band is never cut by a lower-band vertical split.

    ``mullion_gap`` is the **full catalogue face** (wings + body). Doors overlap
    only the wing seats (``sash_overlap``, typically 20 mm), so the body
    ``face − 2×wing`` stays visible between closed doors. Door+door always
    inserts a vertical mullion when G ≥ 2.
    """
    fw = float(frame_width)
    G = max(int(glass_count), 1)
    ov = float(sash_overlap) if sash_overlap > 0 else CASEMENT_WING_MM
    # Always reserve a mullion face between panels (door+door / divides).
    mull_w = float(mullion_gap) if G >= 2 else 0.0
    if G >= 2 and mull_w <= 0:
        mull_w = DEFAULT_MULLION_FACE_MM
    x0, y0, x1, y1 = inner.x0, inner.y0, inner.x1, inner.y1
    inner_w = max(x1 - x0, fw * 2 * G + mull_w * max(G - 1, 0))
    usable = max(inner_w - mull_w * (G - 1), fw * 2.2 * G)

    overrides: dict[int, Mapping[str, Any]] = {}
    for k, v in dict(handle_overrides or {}).items():
        try:
            overrides[int(k)] = v if isinstance(v, Mapping) else {}
        except (TypeError, ValueError):
            continue

    roles: list[str] = []
    for i in range(G):
        ov_cfg = overrides.get(i) or {}
        roles.append(_casement_cell_role(ov_cfg.get("role"), is_fixed=(index_offset + i) in fixed_set or i in fixed_set))

    # Equal widths by default; optional per-cell widthMm from overrides (vertical split).
    raw_widths: list[float | None] = []
    for i in range(G):
        ov_cfg = overrides.get(i) or {}
        w_raw = ov_cfg.get("widthMm", ov_cfg.get("width_mm"))
        try:
            w_val = float(w_raw) if w_raw is not None and str(w_raw).strip() != "" else None
        except (TypeError, ValueError):
            w_val = None
        raw_widths.append(w_val if w_val and w_val > 0 else None)
    widths = _resolve_band_sizes(raw_widths, usable, fw * 2.2)

    mullions: list[Rect] = []
    cell_bounds: list[tuple[float, float]] = []
    cursor = x0
    for i in range(G):
        cx0, cx1 = cursor, cursor + widths[i]
        cell_bounds.append((cx0, cx1))
        cursor = cx1
        if i < G - 1:
            mullions.append(Rect(cursor, y0, cursor + mull_w, y1))
            cursor += mull_w

    band_h = y1 - y0
    hlen = float(handle_length) if handle_length and handle_length > 0 else max(min(band_h * 0.16, 300.0), 120.0)
    hlen = min(hlen, max(band_h * 0.9, 40.0))
    hw = max(fw * 0.5, 12.0)
    hlevel = min(max(float(handle_level), 0.04), 0.96)
    n_open = sum(1 for r in roles if r in ("openable", "door"))
    center_l = max(n_open - 1, 0) // 2

    panels: list[ShutterPanel] = []
    handles: list[Rect] = []
    hinges: list[Rect] = []
    open_seen = 0

    for i, (cx0, cx1) in enumerate(cell_bounds):
        cell_role = roles[i]
        is_fixed = cell_role in ("fix", "sliding")
        ov_cfg = overrides.get(i) or {}
        if is_fixed:
            outer = Rect(cx0, y0, cx1, y1)
            glass = outer.inset(fw * 0.55, fw * 0.55, fw * 0.55, fw * 0.55)
            depth = G + 2  # always behind openable leaves
            handle_side = None
            handle_rect = None
            hinge_side = None
            open_dir = 0
        elif cell_role == "top_hung":
            ov_th = DEFAULT_TOP_HUNG_OVERLAP_MM
            xa = max(cx0 - ov_th, 0.4)
            xb = min(cx1 + ov_th, outer_w - 0.4)
            ya = max(y0 - ov_th, 0.4)
            yb = min(y1 + ov_th, outer_h - 0.4)
            outer = Rect(xa, ya, xb, yb)
            glass = outer.inset(fw, fw, fw, fw)
            # Coplanar with side-hung leaves — mullion/transom separates cells (no interlock lap).
            depth = 1
            handle_side = "bottom"
            handle_rect = _bottom_rail_handle(outer, glass, fw)
            handles.append(handle_rect)
            hinge_side = "top"
            # Model y-up: sash head vs opening inner — half capsule on frame, half on sash.
            hy = hinge_gap_axis(outer.y1, y1, toward_frame=1.0)
            hinges.extend(_top_hinge_knuckle_rects(hy, outer.x0, outer.width, fw, 2))
            open_dir = 0
        else:
            # openable or door — side-hung operable leaf
            xa = max(cx0 - ov, 0.4)
            xb = min(cx1 + ov, outer_w - 0.4)
            ya = max(y0 - ov, 0.4)
            yb = min(y1 + ov, outer_h - 0.4)
            outer = Rect(xa, ya, xb, yb)
            glass = outer.inset(fw, fw, fw, fw)
            # Coplanar leaves seat on mullion wings — not sliding interlock lap.
            # Equal depth so every operable leaf keeps full outer + 45° mitres
            # (including left door right/handle edge). Fixed lites stay behind.
            depth = 1
            default_side = "right" if open_seen <= center_l else "left"
            raw_side = ov_cfg.get("side") if "side" in ov_cfg else default_side
            handle_side = None if raw_side in (None, "none", "bottom") else ("left" if str(raw_side).lower() == "left" else "right")
            y_frac = hlevel
            try:
                y_frac = float(ov_cfg["y"]) if "y" in ov_cfg else hlevel
            except (TypeError, ValueError):
                y_frac = hlevel
            x_frac = ov_cfg.get("x")
            try:
                x_frac = float(x_frac) if x_frac is not None else None
            except (TypeError, ValueError):
                x_frac = None
            yc = outer.y0 + outer.height * y_frac
            if handle_side and x_frac is not None:
                xc = outer.x0 + outer.width * min(max(x_frac, 0.0), 1.0)
            elif handle_side == "right":
                xc = outer.x1 - fw / 2.0
            elif handle_side == "left":
                xc = outer.x0 + fw / 2.0
            else:
                xc = None
            handle_rect = (
                Rect(xc - hw / 2.0, yc - hlen / 2.0, xc + hw / 2.0, yc + hlen / 2.0)
                if xc is not None and handle_side
                else None
            )
            if handle_rect is not None:
                handles.append(handle_rect)
            hinge_side = ("left" if handle_side == "right" else "right") if handle_side else None
            if hinge_side:
                # Sash outer vs frame/mullion inner — half capsule each side.
                hx = hinge_gap_axis(
                    outer.x0 if hinge_side == "left" else outer.x1,
                    cx0 if hinge_side == "left" else cx1,
                    toward_frame=-1.0 if hinge_side == "left" else 1.0,
                )
                # 0 = stay / floor-spring path (no knuckle glyphs)
                try:
                    hq = int(hinges_per_door) if hinges_per_door is not None else 3
                except (TypeError, ValueError):
                    hq = 3
                if hq > 0:
                    hq = max(2, min(8, hq))
                    hinges.extend(_hinge_knuckle_rects(hx, outer.y0, outer.height, fw, hq))
            open_dir = 1 if handle_side != "left" else -1
            open_seen += 1

        pack = ""
        if cell_role == "top_hung":
            pack = "top_hung"
        elif cell_role == "door":
            pack = "door"
        elif cell_role == "sliding":
            pack = "sliding"

        panels.append(
            ShutterPanel(
                index=index_offset + i,
                role="glass",
                operable=not is_fixed,
                outer=outer,
                glass=glass,
                depth=depth,
                track_label="fix" if is_fixed else "sash",
                open_dir=open_dir,
                handle_side=handle_side,
                handle=handle_rect,
                nom_x0=cx0,
                nom_x1=cx1,
                nom_y0=y0,
                nom_y1=y1,
                hinge_side=hinge_side,
                pack=pack,
                band_index=band_index,
            )
        )

    return panels, handles, hinges, mullions


def _build_casement_banded(
    inner: Rect,
    *,
    frame_width: float,
    outer_w: float,
    outer_h: float,
    bands: Sequence[Mapping[str, Any]],
    sash_overlap: float,
    mullion_gap: float,
    handle_level: float,
    handle_length: float | None,
    fixed_set: set[int],
    hinges_per_door: int = 3,
) -> tuple[list[ShutterPanel], list[Rect], list[Rect], list[Rect]]:
    """Stack horizontal casement bands (top→bottom) with horizontal mullions / transoms.

    Vertical splits apply only inside each band — a mullion never cuts through an
    upper full-width fix into a lower door|fix pair.
    """
    fw = float(frame_width)
    band_list = [b for b in bands if isinstance(b, Mapping)][:4] or [{"panels": [{"role": "openable"}]}]
    if any(casement_panel_subdivision(p) for b in band_list for p in (b.get("panels") or [])):
        # The editor mirrors fixed leaf indexes in a legacy flat string.
        # With local children, explicit nested roles are authoritative.
        fixed_set = set()
    n_bands = len(band_list)
    mull_h = float(mullion_gap) if n_bands >= 2 else 0.0
    x0, y0, x1, y1 = inner.x0, inner.y0, inner.x1, inner.y1
    inner_h = max(y1 - y0, fw * 2.2 * n_bands + mull_h * max(n_bands - 1, 0))
    usable_h = max(inner_h - mull_h * (n_bands - 1), fw * 2.2 * n_bands)

    raw_heights: list[float | None] = []
    for b in band_list:
        h_raw = b.get("heightMm", b.get("height_mm"))
        try:
            h_val = float(h_raw) if h_raw is not None and str(h_raw).strip() != "" else None
        except (TypeError, ValueError):
            h_val = None
        raw_heights.append(h_val if h_val and h_val > 0 else None)
    heights = _resolve_band_sizes(raw_heights, usable_h, fw * 2.2)

    all_panels: list[ShutterPanel] = []
    all_handles: list[Rect] = []
    all_hinges: list[Rect] = []
    all_mullions: list[Rect] = []
    cursor_y1 = y1
    global_i = 0

    for bi, (band, bh) in enumerate(zip(band_list, heights)):
        by1 = cursor_y1
        by0 = by1 - bh
        panels_in = band.get("panels") or []
        if not isinstance(panels_in, (list, tuple)) or not panels_in:
            panels_in = [{"role": "openable"}]
        panels_in = list(panels_in)[:4]
        G = max(len(panels_in), 1)
        band_overrides: dict[int, dict[str, Any]] = {}
        for i, p in enumerate(panels_in):
            if not isinstance(p, Mapping):
                p = {"role": p}
            side = p.get("side") if "side" in p else p.get("handleSide")
            band_overrides[i] = {
                "role": p.get("role"),
                "side": side,
                "widthMm": p.get("widthMm", p.get("width_mm")),
                "x": p.get("x"),
                "y": p.get("y"),
            }
        band_rect = Rect(x0, by0, x1, by1)
        leaves, handles, hinges, vmulls = _build_casement_leaves(
            band_rect,
            frame_width=fw,
            outer_w=outer_w,
            outer_h=outer_h,
            glass_count=G,
            sash_overlap=sash_overlap,
            mullion_gap=mullion_gap,
            handle_overrides=band_overrides,
            handle_level=handle_level,
            handle_length=handle_length,
            fixed_set=fixed_set,
            index_offset=global_i,
            band_index=bi,
            hinges_per_door=hinges_per_door,
        )
        if any(casement_panel_subdivision(p) for p in panels_in):
            # Parent rectangles locate the split. Regenerate each child's own
            # sash/hinge/handle inside its clear rectangle, without crossing
            # neighbouring panels with a full-width transom.
            for parent, raw in zip(leaves, panels_in):
                parent_rect = Rect(parent.nom_x0, parent.nom_y0, parent.nom_x1, parent.nom_y1)
                split = casement_panel_subdivision(raw)
                cells = [parent_rect]
                configs = [raw] if isinstance(raw, Mapping) else [{"role": raw}]
                if split:
                    configs = split["children"]
                    gap = float(mullion_gap)
                    if split["axis"] == "vertical":
                        if parent_rect.width - gap < 4.4 * fw:
                            raise ValueError("Selected casement panel is too narrow for a local vertical division.")
                        middle = parent_rect.x0 + (parent_rect.width-gap)*split.get("firstRatio",.5) + gap/2
                        divider = Rect(middle - gap / 2, by0, middle + gap / 2, by1)
                        cells = [Rect(parent_rect.x0, by0, divider.x0, by1),
                                 Rect(divider.x1, by0, parent_rect.x1, by1)]
                    else:
                        if parent_rect.height - gap < 4.4 * fw:
                            raise ValueError("Selected casement panel is too short for a local horizontal division.")
                        middle = by1 - (parent_rect.height-gap)*split.get("firstRatio",.5) - gap/2
                        divider = Rect(parent_rect.x0, middle - gap / 2, parent_rect.x1, middle + gap / 2)
                        cells = [Rect(parent_rect.x0, divider.y1, parent_rect.x1, by1),
                                 Rect(parent_rect.x0, by0, parent_rect.x1, divider.y0)]
                    if "firstRatio" in split and any(min(cell.width,cell.height) < fw*2.2 for cell in cells):
                        raise ValueError("Local split leaves insufficient clear room for the selected section.")
                    all_mullions.append(divider)
                for cell, cfg in zip(cells, configs):
                    child, child_handles, child_hinges, _ = _build_casement_leaves(
                        cell, frame_width=fw, outer_w=outer_w, outer_h=outer_h,
                        glass_count=1, sash_overlap=sash_overlap, mullion_gap=mullion_gap,
                        handle_overrides={0: {**cfg, "side": cfg.get("side") or cfg.get("handleSide")}},
                        handle_level=handle_level, handle_length=handle_length,
                        fixed_set=set(), index_offset=global_i, band_index=bi, hinges_per_door=hinges_per_door,
                    )
                    all_panels.extend(child)
                    all_handles.extend(child_handles)
                    all_hinges.extend(child_hinges)
                    global_i += 1
        else:
            all_panels.extend(leaves)
            all_handles.extend(handles)
            all_hinges.extend(hinges)
            global_i += G
        all_mullions.extend(vmulls)
        if bi < n_bands - 1:
            # Horizontal mullion / transom under this band (toward sill).
            all_mullions.append(Rect(x0, by0 - mull_h, x1, by0))
            cursor_y1 = by0 - mull_h
        else:
            cursor_y1 = by0

    return all_panels, all_handles, all_hinges, all_mullions


def _build_bifold_leaves(
    area: Rect,
    *,
    frame_width: float,
    fold_left: int,
    fold_right: int,
    handle_length: float | None,
) -> tuple[list[ShutterPanel], list[Rect], list[Rect]]:
    """Fold & Sliding: equal-width leaves split into a left pack + right pack.

    All leaves share an identical width (usable width / total leaves). Leaves in
    the left pack fold to the left, the right pack folds to the right; the two
    innermost leaves meet at the centre and carry the handles. Returns
    (leaves, handles, hinges).
    """
    fw = float(frame_width)
    L = max(int(fold_left), 0)
    R = max(int(fold_right), 0)
    total = max(L + R, 1)
    x0, y0, x1, y1 = area.x0, area.y0, area.x1, area.y1
    band_w = x1 - x0
    band_h = y1 - y0
    bounds = [x0 + (band_w * k) / total for k in range(total + 1)]
    bounds[0] = x0
    bounds[-1] = x1
    cy = (y0 + y1) / 2.0

    hlen = float(handle_length) if handle_length and handle_length > 0 else max(min(band_h * 0.16, 300.0), 120.0)
    hlen = min(hlen, band_h * 0.9)
    hw = max(fw * 0.5, 12.0)

    meeting = L  # boundary index between the two packs
    leaves: list[ShutterPanel] = []
    handles: list[Rect] = []

    for i in range(total):
        nx0, nx1 = bounds[i], bounds[i + 1]
        outer = Rect(nx0, y0, nx1, y1)
        glass = outer.inset(fw, fw, fw, fw)
        pack = "L" if i < meeting else "R"
        # Distance from the central meeting line → stacking depth when folded
        depth = (meeting - i) if pack == "L" else (i - meeting + 1)
        depth = max(depth, 1)
        open_dir = -1 if pack == "L" else 1

        # Hinge sides: leaves hinge to their pack neighbours; the lead (meeting)
        # leaf of each pack carries the handle on its centre-facing stile.
        handle_side: str | None = None
        if pack == "L" and i == meeting - 1:
            handle_side = "right"
        elif pack == "R" and i == meeting:
            handle_side = "left"

        handle_rect: Rect | None = None
        if handle_side:
            xc = nx1 - fw / 2.0 if handle_side == "right" else nx0 + fw / 2.0
            handle_rect = Rect(xc - hw / 2.0, cy - hlen / 2.0, xc + hw / 2.0, cy + hlen / 2.0)
            handles.append(handle_rect)

        # hinge_side marks the stile shared with the outward pack neighbour
        hinge_side = None
        if pack == "L" and i > 0:
            hinge_side = "left"
        elif pack == "R" and i < total - 1:
            hinge_side = "right"

        leaves.append(
            ShutterPanel(
                index=i,
                role="glass",
                operable=True,
                outer=outer,
                glass=glass,
                depth=depth,
                track_label=f"fold_{pack.lower()}",
                open_dir=open_dir,
                handle_side=handle_side,
                handle=handle_rect,
                nom_x0=nx0,
                nom_x1=nx1,
                pack=pack,
                hinge_side=hinge_side,
            )
        )

    # Hinge knuckles: at every internal boundary WITHIN a pack (not the centre),
    # plus a pivot at each pack's outer jamb edge.
    hinges: list[Rect] = []

    def add_hinges_at(xc: float) -> None:
        hinges.extend(_hinge_knuckle_rects(xc, y0, band_h, fw, 3))

    for i in range(1, total):
        if i == meeting:
            continue  # centre meeting = opening, not a hinge
        add_hinges_at(bounds[i])
    # Outer pivots (frame jambs)
    if L > 0:
        add_hinges_at(bounds[0])
    if R > 0:
        add_hinges_at(bounds[total])

    return leaves, handles, hinges


@dataclass(frozen=True, slots=True)
class SlidingLayout:
    W: float
    H: float
    track_width: float
    frame_width: float
    interlock_width: float
    overlap: float
    glass_clip: float
    track: Rect
    interlock_left: float
    interlock_right: float
    shutter_inset: float
    left_shutter: Rect
    right_shutter: Rect
    left_glass: Rect
    right_glass: Rect
    left_clip: Rect
    right_clip: Rect
    fix_panels: tuple[FixPanel, ...] = ()
    mullions: tuple[Rect, ...] = ()
    mesh: bool = False
    track_count: float = 2.0
    sliding_area: Rect | None = None
    shutters: tuple[ShutterPanel, ...] = ()
    glass_count: int = 2
    mesh_count: int = 0
    opening: str = "center"
    system: str = "sliding"
    fold_left: int = 0
    fold_right: int = 0
    hinges: tuple[Rect, ...] = ()
    section_sizes: Mapping[str, float] | None = None
    notes: tuple[str, ...] = ()
    grid_spec: Mapping[str, Any] | None = None
    sash_overlap_mm: float = 0.0
    mullion_gap_mm: float = 0.0  # full catalogue face (wings + body)
    mullion_body_mm: float = 0.0  # visible face between closed doors
    mullion_wing_mm: float = 0.0  # wing seat each side (= sash overlap)
    main_outer: Rect | None = None
    external_connectors: tuple[Rect, ...] = ()

    @property
    def module_outer(self) -> Rect:
        return self.main_outer or Rect(0.0, 0.0, self.W, self.H)

    @property
    def left_shutter_width(self) -> float:
        return self.left_shutter.width

    @property
    def right_shutter_width(self) -> float:
        return self.right_shutter.width

    @property
    def left_glass_width(self) -> float:
        return self.left_glass.width

    @property
    def right_glass_width(self) -> float:
        return self.right_glass.width

    @property
    def glass_height(self) -> float:
        return self.left_glass.height

    def meta(self) -> dict[str, Any]:
        sliding = self.sliding_area or Rect(
            self.left_shutter.x0,
            self.left_shutter.y0,
            self.right_shutter.x1,
            self.left_shutter.y1,
        )
        return {
            "left_shutter_width": self.left_shutter_width,
            "right_shutter_width": self.right_shutter_width,
            "left_glass_width": self.left_glass_width,
            "right_glass_width": self.right_glass_width,
            "glass_height": self.glass_height,
            "interlock_left": self.interlock_left,
            "interlock_right": self.interlock_right,
            "shutter_inset": self.shutter_inset,
            "clear_opening_left": self.interlock_left - self.track.x0,
            "clear_opening_right": self.track.x1 - self.interlock_right,
            "mesh": self.mesh,
            "track_count": float(self.track_count),
            "glass_count": int(self.glass_count),
            "mesh_count": int(self.mesh_count),
            "opening": str(self.opening),
            "system": str(self.system),
            "sashOverlapMm": round(float(self.sash_overlap_mm), 1) if self.sash_overlap_mm else None,
            "mullionGapMm": round(float(self.mullion_gap_mm), 1) if self.mullion_gap_mm else None,
            "mullionFaceMm": round(float(self.mullion_gap_mm), 1) if self.mullion_gap_mm else None,
            "mullionBodyMm": round(float(self.mullion_body_mm), 1) if self.mullion_body_mm else None,
            "mullionWingMm": round(float(self.mullion_wing_mm), 1) if self.mullion_wing_mm else None,
            "fold_left": int(self.fold_left),
            "fold_right": int(self.fold_right),
            "hinges": [
                {"x0": round(h.x0, 2), "y0": round(h.y0, 2), "x1": round(h.x1, 2), "y1": round(h.y1, 2)}
                for h in self.hinges
            ],
            "sectionSizes": dict(self.section_sizes) if self.section_sizes else None,
            "notes": list(self.notes),
            "grid": dict(self.grid_spec) if self.grid_spec else None,
            "sliding_width": sliding.width,
            "sliding_height": sliding.height,
            "sliding_x0": sliding.x0,
            "sliding_y0": sliding.y0,
            "sliding_x1": sliding.x1,
            "sliding_y1": sliding.y1,
            "shutters": [
                {
                    "index": sp.index,
                    "role": sp.role,
                    "operable": sp.operable,
                    "depth": sp.depth,
                    "track": sp.track_label,
                    "openDir": sp.open_dir,
                    "handleSide": sp.handle_side,
                    "pack": sp.pack,
                    "hingeSide": sp.hinge_side,
                    "x0": round(sp.outer.x0, 2),
                    "x1": round(sp.outer.x1, 2),
                    "y0": round(sp.outer.y0, 2),
                    "y1": round(sp.outer.y1, 2),
                    "nomX0": round(sp.nom_x0, 2),
                    "nomX1": round(sp.nom_x1, 2),
                    "nomY0": round(sp.nom_y0, 2),
                    "nomY1": round(sp.nom_y1, 2),
                    "widthMm": round(sp.nominal_width, 1),
                    "heightMm": round(sp.nominal_height, 1) if sp.nominal_height > 0 else round(sp.outer.height, 1),
                    "bandIndex": int(sp.band_index),
                    "glassWidthMm": round(sp.glass.width, 1),
                    "glassHeightMm": round(sp.glass.height, 1),
                    "handle": (
                        {
                            "x0": round(sp.handle.x0, 2),
                            "y0": round(sp.handle.y0, 2),
                            "x1": round(sp.handle.x1, 2),
                            "y1": round(sp.handle.y1, 2),
                        }
                        if sp.handle
                        else None
                    ),
                }
                for sp in self.shutters
            ],
            **({"mainModule": {
                "x0": self.main_outer.x0, "x1": self.main_outer.x1,
                "y0": self.main_outer.y0, "y1": self.main_outer.y1,
                "widthMm": self.main_outer.width, "heightMm": self.main_outer.height,
            }} if self.main_outer else {}),
            "partitions": [
                {
                    "side": fp.side,
                    "sizeMm": fp.size_mm,
                    "role": fp.role,
                    "profileSeries": fp.profile_series,
                    "x0": fp.outer.x0, "x1": fp.outer.x1,
                    "y0": fp.outer.y0, "y1": fp.outer.y1,
                    "widthMm": round(fp.outer.width, 1),
                    "heightMm": round(fp.outer.height, 1),
                    "glassWidthMm": round(fp.glass.width, 1),
                    "glassHeightMm": round(fp.glass.height, 1),
                }
                for fp in self.fix_panels
            ],
        }


def dim_style_from_profile(dimensioning: Mapping[str, Any]) -> DimStyleParams:
    """Dimension presentation — all values from profile JSON dimensioning section."""
    d = dimensioning or {}
    required = ("arrowSize", "textHeight", "offsetOuter", "offsetInner", "offsetDetail", "stackGap")
    missing = [k for k in required if k not in d]
    if missing:
        raise KeyError(f"profile.dimensioning missing keys: {', '.join(missing)}")
    return DimStyleParams(
        arrow_size=float(d["arrowSize"]),
        text_height=float(d["textHeight"]),
        offset_outer=float(d["offsetOuter"]),
        offset_inner=float(d["offsetInner"]),
        offset_detail=float(d["offsetDetail"]),
        stack_gap=float(d["stackGap"]),
    )


def compute_two_track_layout(
    width: float,
    height: float,
    geometry: Mapping[str, Any],
    *,
    partitions: Sequence[Mapping[str, Any]] | None = None,
    mesh: bool = False,
    track_count: float | None = None,
    glass_count: int | None = None,
    mesh_count: int | None = None,
    opening: str | None = None,
    opening_side: str | None = None,
    fixed_shutters: Sequence[int] | None = None,
    system: str | None = None,
    fold_left: int | None = None,
    fold_right: int | None = None,
    section_sizes: Mapping[str, Any] | None = None,
    handle_level: float | None = None,
    handle_overrides: Mapping[Any, Any] | None = None,
    grid: Mapping[str, Any] | None = None,
    sash_overlap_mm: float | None = None,
    mullion_gap_mm: float | None = None,
    casement_layout: Mapping[str, Any] | None = None,
    casement_panels: Sequence[Mapping[str, Any]] | None = None,
    hinges_per_door: int | None = None,
    fixed_profile_faces: Mapping[str, Mapping[str, float]] | None = None,
) -> SlidingLayout:
    """Core sliding formulas from profile geometry + optional fix partitions / mesh.

    Supports a flexible number of equal-width glass sashes (``glass_count``) plus
    mesh sashes (``mesh_count``), center-opening handle placement, per-sash FIX
    locking (``fixed_shutters``) and front/back track stacking. ``system`` may be
    ``sliding`` (default), ``casement`` (openable, hinges opposite the handle) or
    ``bifold`` (Fold & Sliding leaves with per-side section sizes).
    """
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")

    sys_kind = str(system or "sliding").strip().lower()
    if sys_kind in ("bifold", "fold", "fold_sliding", "fold_and_sliding"):
        return _compute_bifold_layout(
            width,
            height,
            geometry,
            fold_left=fold_left,
            fold_right=fold_right,
            section_sizes=section_sizes,
        )
    if sys_kind == "grid":
        return _compute_grid_layout(width, height, geometry, grid=grid, handle_level=handle_level)

    tw = float(geometry["trackWidth"])
    fw = float(geometry["frameWidth"])
    iw = float(geometry["interlockWidth"])
    ov = float(geometry["overlap"])
    gc = float(geometry["glassClip"])

    if tw <= 0 or fw <= 0 or iw <= 0:
        raise ValueError("profile widths must be positive")
    if ov < 0 or ov >= tw:
        raise ValueError("overlap must be in [0, trackWidth)")
    if gc < 0:
        raise ValueError("glassClip must be >= 0")

    overall_W, overall_H = float(width), float(height)
    modules = external_fixed_modules(overall_W, overall_H, partitions)
    main = modules["main"]
    W, H = main["widthMm"], main["heightMm"]
    dx, dy = main["x0"], main["y0"]
    shutter_inset = tw - ov
    # Solve sash and hinge geometry in the independently framed main opening.
    # Origin is translated back into the assembly after sizing.
    track = Rect(tw, tw, W - tw, H - tw)
    if track.width < fw * 2 or track.height < fw * 2:
        raise ValueError("partition sizes leave too little room for the main module")
    sliding_area = track
    slide_x0, slide_x1 = track.x0, track.x1
    cx = (slide_x0 + slide_x1) / 2.0
    il = cx - iw / 2.0
    ir = cx + iw / 2.0

    # Flexible shutter model — equal-width glass sashes + mesh sashes
    g_count = int(glass_count) if glass_count else int(float(geometry.get("shutterCount") or 2))
    g_count = max(g_count, 1)
    m_count = int(mesh_count) if mesh_count is not None else (1 if mesh else 0)
    if mesh and m_count <= 0:
        m_count = 1
    from WEOS.factory.layout_options import resolve_sliding_opening

    mode, slide_side = resolve_sliding_opening(opening, g_count, explicit=True)
    side_in = str(opening_side or slide_side or "right").strip().lower()
    if side_in not in ("left", "right"):
        side_in = "right"
    fixed_set = {int(i) for i in (fixed_shutters or []) if 0 <= int(i) < g_count}
    tc = float(track_count) if track_count is not None else float(geometry.get("trackCount") or 2)
    stack_fixed_end = (
        sys_kind == "sliding" and tc == 3 and g_count == 3 and m_count == 0
        and fixed_set in ({0}, {2}) and bool(geometry.get("threeTrackFixedStack"))
    )
    if stack_fixed_end:
        mode, side_in = "side", "left" if fixed_set == {0} else "right"
    handle_length = float(geometry["handleLengthMm"]) if geometry.get("handleLengthMm") else None
    is_casement = sys_kind in ("casement", "openable", "opening")
    h_level = float(handle_level) if handle_level is not None else 0.5
    if is_casement:
        mull_face, sash_ov, mull_body = resolve_casement_mullion_seating(
            mullion_gap_mm,
            sash_overlap_mm,
            section_sizes=section_sizes,
        )
        # A verified mixed host uses the exact clear-bay geometry shared with
        # its workshop plan, rather than the ordinary schematic wing expansion.
        workshop_face = (section_sizes or {}).get("workshopMullionFace")
        mull_gap = float(workshop_face) if workshop_face else mull_face
        mull_wing = sash_ov
        if workshop_face:
            mull_body = max(mull_gap - 2 * mull_wing, 1.0)
    else:
        sash_ov = 0.0
        mull_gap = 0.0
        mull_body = 0.0
        mull_wing = 0.0

    if is_casement:
        # Casement daylight = inner opening minus any fix partitions (top / bottom /
        # left / right carve a fixed lite + a mullion, exactly like sliding).
        # Height-split bands stack with horizontal mullions; vertical splits stay
        # inside each band so a top full-width fix is never cut by a lower door.
        # Door+door / divides always insert a mullion (slim/big face from series).
        bands = normalize_casement_bands(
            casement_layout,
            casement_panels,
            handle_overrides,
            glass_count=g_count,
        )
        cell_n = casement_cell_count(bands)
        if cell_n > 0:
            g_count = cell_n
        hq = 3
        try:
            hq = int(hinges_per_door) if hinges_per_door is not None else 3
        except (TypeError, ValueError):
            hq = 3
        # 0 = stay path (no glyphs); otherwise clamp 2–8 for BOM/drawing parity
        if hq > 0:
            hq = max(2, min(8, hq))
        else:
            hq = 0
        shutters, handles, hinges, casement_mullions = _build_casement_banded(
            sliding_area,
            frame_width=fw,
            outer_w=W,
            outer_h=H,
            bands=bands,
            sash_overlap=sash_ov,
            mullion_gap=mull_gap,
            handle_level=h_level,
            handle_length=handle_length,
            fixed_set=set() if (casement_layout or casement_panels) else fixed_set,
            hinges_per_door=hq,
        )
    else:
        shutters, handles, hinges = _build_shutters(
            sliding_area,
            frame_width=fw,
            glass_clip=gc,
            interlock_width=iw,
            glass_count=g_count,
            mesh_count=m_count,
            opening=mode,
            fixed_set=fixed_set,
            handle_length=handle_length,
            system="sliding",
            handle_level=h_level,
            handle_overrides=handle_overrides,
            opening_side=side_in,
            # A standard two-glass slider is two equal manufactured leaves:
            # share the one overlap before deriving either glass opening.
            # Keep fixed/sliding pairs and telescopic layouts on their own rules.
            equal_lapped_sashes=not fixed_set and (
                (sys_kind == "sliding" and g_count == 2)
                or (bool(geometry.get("equalLappedSashes"))
                    and (g_count == 2 or (g_count == 4 and mode == "center")))
            ),
            track_count=tc,
            stack_fixed_end=stack_fixed_end,
        )
        casement_mullions = []

    glass_panels = [sp for sp in shutters if sp.role == "glass"]
    first = glass_panels[0]
    last = glass_panels[-1]
    left_shutter = first.outer
    right_shutter = last.outer
    left_glass = first.glass
    right_glass = last.glass
    left_clip = Rect(
        left_glass.x0 - gc,
        left_glass.y0 - gc,
        left_glass.x1,
        left_glass.y1 + gc,
    )
    right_clip = Rect(
        right_glass.x0,
        right_glass.y0 - gc,
        right_glass.x1 + gc,
        right_glass.y1 + gc,
    )

    fix_panels: list[FixPanel] = []
    connectors: list[Rect] = []
    for fixed in modules["fixed"]:
        outer = Rect(fixed["x0"], fixed["y0"], fixed["x1"], fixed["y1"])
        profile = fixed.get("profileSeries")
        faces = (fixed_profile_faces or {}).get(profile or "", {})
        fallback = min(fw * 0.55, min(outer.width, outer.height) * 0.18)
        left, right, bottom, top = (float(faces.get(k) or fallback) for k in
                                    ("leftJamb", "rightJamb", "bottomRail", "topRail"))
        if left + right >= outer.width or bottom + top >= outer.height:
            raise ValueError("External fixed panel is too small for its selected frame.")
        glass = Rect(outer.x0 + left, outer.y0 + bottom, outer.x1 - right, outer.y1 - top)
        fix_panels.append(FixPanel(fixed["side"], fixed["sizeMm"], "fix", outer, glass, profile))
        connector = fixed.get("connector") or {}
        if connector.get("lengthMm"):
            connectors.append(Rect(connector["x0"], connector["y0"], connector["x1"], connector["y1"]))

    def shifted(rect: Rect) -> Rect:
        return Rect(rect.x0 + dx, rect.y0 + dy, rect.x1 + dx, rect.y1 + dy)

    if dx or dy:
        shutters = [
            replace(sp, outer=shifted(sp.outer), glass=shifted(sp.glass),
                    handle=shifted(sp.handle) if sp.handle else None,
                    nom_x0=sp.nom_x0+dx, nom_x1=sp.nom_x1+dx, nom_y0=sp.nom_y0+dy, nom_y1=sp.nom_y1+dy)
            for sp in shutters
        ]

    tc = float(track_count) if track_count is not None else float(geometry.get("trackCount") or 2)
    if mesh and tc < 2.5:
        tc = 3.0

    return SlidingLayout(
        W=overall_W,
        H=overall_H,
        track_width=tw,
        frame_width=fw,
        interlock_width=iw,
        overlap=ov,
        glass_clip=gc,
        track=shifted(track),
        interlock_left=il+dx,
        interlock_right=ir+dx,
        shutter_inset=shutter_inset,
        left_shutter=shifted(left_shutter),
        right_shutter=shifted(right_shutter),
        left_glass=shifted(left_glass),
        right_glass=shifted(right_glass),
        left_clip=shifted(left_clip),
        right_clip=shifted(right_clip),
        fix_panels=tuple(fix_panels),
        mullions=tuple(shifted(m) for m in casement_mullions),
        mesh=bool(mesh) or m_count > 0,
        track_count=tc,
        sliding_area=shifted(sliding_area),
        shutters=tuple(shutters),
        glass_count=g_count,
        mesh_count=m_count,
        opening=mode,
        system="casement" if is_casement else "sliding",
        hinges=tuple(shifted(h) for h in hinges),
        sash_overlap_mm=sash_ov,
        mullion_gap_mm=mull_gap,
        mullion_body_mm=mull_body if is_casement else 0.0,
        mullion_wing_mm=mull_wing if is_casement else 0.0,
        section_sizes=dict(section_sizes) if section_sizes else None,
        main_outer=Rect(main["x0"], main["y0"], main["x1"], main["y1"]) if fix_panels else None,
        external_connectors=tuple(connectors),
    )


def _section_size(sizes: Mapping[str, Any] | None, keys: Sequence[str], default: float) -> float:
    if sizes:
        for k in keys:
            if k in sizes and sizes[k] not in (None, ""):
                try:
                    v = float(sizes[k])
                    if v > 0:
                        return v
                except (TypeError, ValueError):
                    continue
    return float(default)


def _compute_bifold_layout(
    width: float,
    height: float,
    geometry: Mapping[str, Any],
    *,
    fold_left: int | None,
    fold_right: int | None,
    section_sizes: Mapping[str, Any] | None = None,
) -> SlidingLayout:
    """Fold & Sliding layout — equal leaves, per-side section sizes, size clamp."""
    tw = float(geometry["trackWidth"])
    fw = float(geometry["frameWidth"])
    iw = float(geometry["interlockWidth"])
    ov = float(geometry["overlap"])
    gc = float(geometry["glassClip"])

    notes: list[str] = []
    W, H = float(width), float(height)
    # Soft envelope only — never shrink the drawing/PDF dims (canvas must match quote).
    if W > BIFOLD_MAX_WIDTH_MM:
        notes.append(
            f"Width {W:g} mm exceeds recommended max 25 ft ({BIFOLD_MAX_WIDTH_MM:.0f} mm) for Fold & Sliding"
        )
    if H > BIFOLD_MAX_HEIGHT_MM:
        notes.append(
            f"Height {H:g} mm exceeds recommended max 12 ft ({BIFOLD_MAX_HEIGHT_MM:.0f} mm) for Fold & Sliding"
        )

    # Per-side section sizes (each editable; default to profile track/frame widths)
    top = _section_size(section_sizes, ("topRail", "top", "topTrack"), tw)
    bottom = _section_size(section_sizes, ("bottomRail", "bottom", "bottomTrack"), tw)
    left_j = _section_size(section_sizes, ("leftJamb", "left", "verticalTrack", "vertical"), tw)
    right_j = _section_size(section_sizes, ("rightJamb", "right", "verticalTrack", "vertical"), tw)
    leaf_stile = _section_size(section_sizes, ("leafStile", "verticalMember", "leafFrame"), fw)

    resolved_sizes = {
        "topRail": round(top, 1),
        "bottomRail": round(bottom, 1),
        "leftJamb": round(left_j, 1),
        "rightJamb": round(right_j, 1),
        "leafStile": round(leaf_stile, 1),
    }

    track = Rect(left_j, bottom, W - right_j, H - top)
    if track.width < fw * 2 or track.height < fw * 2:
        raise ValueError("section sizes leave too little room for fold leaves")
    from WEOS.factory.folding_policy import resolve_fold_counts
    L, R = resolve_fold_counts(track.width, fold_left, fold_right)
    if track.width / (L + R) <= leaf_stile * 2:
        raise ValueError("Section sizes leave too little room for folding glazing.")

    handle_length = float(geometry["handleLengthMm"]) if geometry.get("handleLengthMm") else None
    leaves, handles, hinges = _build_bifold_leaves(
        track,
        frame_width=leaf_stile,
        fold_left=L,
        fold_right=R,
        handle_length=handle_length,
    )

    first = leaves[0]
    last = leaves[-1]
    left_clip = Rect(first.glass.x0 - gc, first.glass.y0 - gc, first.glass.x1, first.glass.y1 + gc)
    right_clip = Rect(last.glass.x0, last.glass.y0 - gc, last.glass.x1 + gc, last.glass.y1 + gc)
    cx = track.cx

    return SlidingLayout(
        W=W,
        H=H,
        track_width=tw,
        frame_width=leaf_stile,
        interlock_width=iw,
        overlap=ov,
        glass_clip=gc,
        track=track,
        interlock_left=cx - iw / 2.0,
        interlock_right=cx + iw / 2.0,
        shutter_inset=min(left_j, right_j),
        left_shutter=first.outer,
        right_shutter=last.outer,
        left_glass=first.glass,
        right_glass=last.glass,
        left_clip=left_clip,
        right_clip=right_clip,
        fix_panels=(),
        mullions=(),
        mesh=False,
        # Fold systems are not multi-track sliders — 0 avoids false "2-track" specs.
        track_count=0.0,
        sliding_area=track,
        shutters=tuple(leaves),
        glass_count=L + R,
        mesh_count=0,
        opening="center",
        system="bifold",
        fold_left=L,
        fold_right=R,
        hinges=tuple(hinges),
        section_sizes=resolved_sizes,
        notes=tuple(notes),
    )


def _norm_sizes(raw: Any, total: float, default_n: int) -> list[float]:
    """Turn a list of relative/absolute sizes into absolute mm summing to ``total``."""
    vals: list[float] = []
    if isinstance(raw, (list, tuple)):
        for v in raw:
            try:
                f = float(v)
            except (TypeError, ValueError):
                f = 0.0
            vals.append(max(f, 0.0))
    vals = [v for v in vals if v > 0]
    if not vals:
        vals = [1.0] * max(int(default_n), 1)
    s = sum(vals)
    if s <= 0:
        vals = [1.0] * len(vals)
        s = float(len(vals))
    return [total * v / s for v in vals]


def _compute_grid_layout(
    width: float,
    height: float,
    geometry: Mapping[str, Any],
    *,
    grid: Mapping[str, Any] | None,
    handle_level: float | None = None,
) -> SlidingLayout:
    """Partition/grid designer — a non-uniform grid of FIX / SLIDING / OPENABLE cells.

    ``grid`` = ``{"cols": [..], "rows": [..], "cells": [{"r","c","role","glass","mesh","hinge"}]}``.
    ``cols`` / ``rows`` may be relative ratios or mm (scaled to fill the frame).
    Every cell is framed, dimensioned and labelled; each renders its role in clean
    2D (fix lite, sliding sashes + arrows, openable sash + hinges opposite handle).
    """
    fw = float(geometry["frameWidth"])
    gc = float(geometry.get("glassClip") or 0)
    iw = float(geometry.get("interlockWidth") or fw)
    W, H = float(width), float(height)
    grid = grid or {}

    cols = _norm_sizes(grid.get("cols"), W - 2 * fw, 2)
    rows = _norm_sizes(grid.get("rows"), H - 2 * fw, 1)
    nc, nr = len(cols), len(rows)

    # Column x-edges (left→right) and row y-edges (top→bottom, model y from bottom)
    colX = [fw]
    for w in cols:
        colX.append(colX[-1] + w)
    rowTop = [H - fw]
    for h in rows:
        rowTop.append(rowTop[-1] - h)

    # Role lookup keyed by (r, c)
    role_by = {}
    extra_by = {}
    for cell in (grid.get("cells") or []):
        if not isinstance(cell, Mapping):
            continue
        try:
            r, c = int(cell.get("r")), int(cell.get("c"))
        except (TypeError, ValueError):
            continue
        role_by[(r, c)] = str(cell.get("role") or "fix").strip().lower()
        extra_by[(r, c)] = cell

    hlevel = min(max(float(handle_level) if handle_level is not None else 0.5, 0.08), 0.92)
    hw = max(fw * 0.5, 12.0)

    cells_render: list[dict[str, Any]] = []
    shutters: list[ShutterPanel] = []
    hinges: list[Rect] = []
    counters = {"fix": 0, "sliding": 0, "openable": 0, "top_hung": 0}
    prefix = {"fix": "F", "sliding": "S", "openable": "O", "top_hung": "T"}
    sidx = 0

    for r in range(nr):
        for c in range(nc):
            role = str(role_by.get((r, c), "fix") or "fix").strip().lower().replace("-", "_").replace(" ", "_")
            if role in ("open", "opening", "casement"):
                role = "openable"
            elif role in _TOP_HUNG_ROLES:
                role = "top_hung"
            if role not in ("fix", "sliding", "openable", "top_hung"):
                role = "fix"
            x0, x1 = colX[c], colX[c + 1]
            y1, y0 = rowTop[r], rowTop[r + 1]
            cell_rect = Rect(x0, y0, x1, y1)
            glass_rect = cell_rect.inset(fw, fw, fw, fw)
            cw, ch = (x1 - x0), (y1 - y0)
            counters[role] += 1
            label = f"{prefix[role]}{counters[role]}"
            cy = (y0 + y1) / 2.0
            hlen = min(max(ch * 0.18, 90.0), 320.0)
            extra = extra_by.get((r, c), {})

            cell: dict[str, Any] = {
                "r": r, "c": c, "role": role, "label": label,
                "x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x1, 1), "y1": round(y1, 1),
                "wmm": round(cw, 1), "hmm": round(ch, 1),
                "glass": [], "sashLines": [], "arrows": [], "hinges": [],
                "handle": None, "mesh": None, "diagonals": [],
            }

            if role == "fix":
                cell["glass"].append({"x0": round(glass_rect.x0, 1), "y0": round(glass_rect.y0, 1), "x1": round(glass_rect.x1, 1), "y1": round(glass_rect.y1, 1)})
                shutters.append(ShutterPanel(index=sidx, role="glass", operable=False, outer=cell_rect, glass=glass_rect, depth=1, track_label="fix", open_dir=0, nom_x0=x0, nom_x1=x1))
                sidx += 1
            elif role == "sliding":
                g = max(int(extra.get("glass") or 2), 1)
                bounds = [x0 + (x1 - x0) * k / g for k in range(g + 1)]
                for i in range(g):
                    sx0, sx1 = bounds[i], bounds[i + 1]
                    sash = Rect(sx0, y0, sx1, y1)
                    sg = sash.inset(fw, fw, fw, fw)
                    cell["glass"].append({"x0": round(sg.x0, 1), "y0": round(sg.y0, 1), "x1": round(sg.x1, 1), "y1": round(sg.y1, 1)})
                    shutters.append(ShutterPanel(index=sidx, role="glass", operable=True, outer=sash, glass=sg, depth=1 if i % 2 else 2, track_label="front" if i % 2 else "back", open_dir=1 if i < g / 2 else -1, nom_x0=sx0, nom_x1=sx1))
                    sidx += 1
                    if i > 0:
                        cell["sashLines"].append(round(sx0, 1))
                    # Arrow toward centre
                    amid = (sx0 + sx1) / 2.0
                    if i < g / 2:
                        cell["arrows"].append({"x0": round(amid - cw / (g * 2) * 0.5, 1), "y0": round(cy, 1), "x1": round(amid + cw / (g * 2) * 0.5, 1), "y1": round(cy, 1)})
                    else:
                        cell["arrows"].append({"x0": round(amid + cw / (g * 2) * 0.5, 1), "y0": round(cy, 1), "x1": round(amid - cw / (g * 2) * 0.5, 1), "y1": round(cy, 1)})
                # Handles on the outer stiles of the two end sashes
                yc = y0 + ch * hlevel
                cell["handles"] = [
                    {"x0": round(x0 + fw / 2.0 - hw / 2, 1), "y0": round(yc - hlen / 2, 1), "x1": round(x0 + fw / 2.0 + hw / 2, 1), "y1": round(yc + hlen / 2, 1), "side": "left"},
                    {"x0": round(x1 - fw / 2.0 - hw / 2, 1), "y0": round(yc - hlen / 2, 1), "x1": round(x1 - fw / 2.0 + hw / 2, 1), "y1": round(yc + hlen / 2, 1), "side": "right"},
                ]
                if int(extra.get("mesh") or 0) > 0:
                    mw = (x1 - x0) / g  # one sliding-panel width
                    cell["mesh"] = {"x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x0 + mw, 1), "y1": round(y1, 1)}
            elif role == "top_hung":
                ov_th = DEFAULT_TOP_HUNG_OVERLAP_MM
                xa = max(x0 - ov_th, 0.4)
                xb = min(x1 + ov_th, W - 0.4)
                ya = max(y0 - ov_th, 0.4)
                yb = min(y1 + ov_th, H - 0.4)
                sash = Rect(xa, ya, xb, yb)
                sg = sash.inset(fw, fw, fw, fw)
                cell["glass"].append({"x0": round(sg.x0, 1), "y0": round(sg.y0, 1), "x1": round(sg.x1, 1), "y1": round(sg.y1, 1)})
                handle_rect = _bottom_rail_handle(sash, sg, fw)
                shutters.append(ShutterPanel(
                    index=sidx, role="glass", operable=True, outer=sash, glass=sg, depth=1,
                    track_label="sash", open_dir=0, handle_side="bottom", handle=handle_rect,
                    hinge_side="top", nom_x0=x0, nom_x1=x1, pack="top_hung",
                ))
                sidx += 1
                cell["handles"] = [{
                    "x0": round(handle_rect.x0, 1), "y0": round(handle_rect.y0, 1),
                    "x1": round(handle_rect.x1, 1), "y1": round(handle_rect.y1, 1),
                    "side": "bottom",
                }]
                hy = hinge_gap_axis(sash.y1, y1, toward_frame=1.0)
                for hr in _top_hinge_knuckle_rects(hy, sash.x0, sash.width, fw, 2):
                    hinges.append(hr)
                    cell["hinges"].append({"x0": round(hr.x0, 1), "y0": round(hr.y0, 1), "x1": round(hr.x1, 1), "y1": round(hr.y1, 1)})
            else:  # openable
                hinge = str(extra.get("hinge") or "left").strip().lower()
                if hinge not in ("left", "right"):
                    hinge = "left"
                handle_side = "right" if hinge == "left" else "left"
                sash = cell_rect
                cell["glass"].append({"x0": round(glass_rect.x0, 1), "y0": round(glass_rect.y0, 1), "x1": round(glass_rect.x1, 1), "y1": round(glass_rect.y1, 1)})
                shutters.append(ShutterPanel(index=sidx, role="glass", operable=True, outer=sash, glass=glass_rect, depth=1, track_label="sash", open_dir=1, handle_side=handle_side, hinge_side=hinge, nom_x0=x0, nom_x1=x1))
                sidx += 1
                yc = y0 + ch * hlevel
                hx = (x1 - fw / 2.0) if handle_side == "right" else (x0 + fw / 2.0)
                cell["handles"] = [{"x0": round(hx - hw / 2, 1), "y0": round(yc - hlen / 2, 1), "x1": round(hx + hw / 2, 1), "y1": round(yc + hlen / 2, 1), "side": handle_side}]
                # Hinge knuckles centred on the outer | sash gap (cell / sash outer).
                khx = hinge_gap_axis(
                    x0 if hinge == "left" else x1,
                    x0 if hinge == "left" else x1,
                    toward_frame=-1.0 if hinge == "left" else 1.0,
                )
                for hr in _hinge_knuckle_rects(khx, y0, ch, fw, 3):
                    hinges.append(hr)
                    cell["hinges"].append({"x0": round(hr.x0, 1), "y0": round(hr.y0, 1), "x1": round(hr.x1, 1), "y1": round(hr.y1, 1)})
                # Openable symbol: two diagonals meeting at the handle-side mid
                hxm = glass_rect.x1 if handle_side == "right" else glass_rect.x0
                oxm = glass_rect.x0 if handle_side == "right" else glass_rect.x1
                cell["diagonals"] = [
                    [round(oxm, 1), round(glass_rect.y0, 1), round(hxm, 1), round((glass_rect.y0 + glass_rect.y1) / 2, 1)],
                    [round(oxm, 1), round(glass_rect.y1, 1), round(hxm, 1), round((glass_rect.y0 + glass_rect.y1) / 2, 1)],
                ]

            cells_render.append(cell)

    grid_spec = {
        "cols": [round(w, 1) for w in cols],
        "rows": [round(h, 1) for h in rows],
        "colX": [round(x, 1) for x in colX],
        "rowTop": [round(y, 1) for y in rowTop],
        "cells": cells_render,
        "frameWidth": round(fw, 1),
    }

    track = Rect(fw, fw, W - fw, H - fw)
    first = shutters[0] if shutters else ShutterPanel(index=0, role="glass", operable=False, outer=track, glass=track, depth=1, track_label="fix", open_dir=0)
    return SlidingLayout(
        W=W, H=H, track_width=fw, frame_width=fw, interlock_width=iw, overlap=0.0, glass_clip=gc,
        track=track, interlock_left=track.cx, interlock_right=track.cx, shutter_inset=fw,
        left_shutter=first.outer, right_shutter=shutters[-1].outer if shutters else track,
        left_glass=first.glass, right_glass=shutters[-1].glass if shutters else track,
        left_clip=first.glass, right_clip=shutters[-1].glass if shutters else track,
        fix_panels=(), mullions=(), mesh=False, track_count=2.0, sliding_area=track,
        shutters=tuple(shutters), glass_count=sum(1 for s in shutters if s.role == "glass"),
        mesh_count=0, opening="center", system="grid", hinges=tuple(hinges), grid_spec=grid_spec,
    )


def _equal_pair_elevation(layout: SlidingLayout, interlock_cards: Mapping[str, Any] | None, *, all_miter_joinery: bool = False):
    """Symmetric two-sash *drawing* with the lap shared by both shutters.

    The previous elevation added a whole lap to the front door only. Keep the
    engineering layout (used by cut/glass/cost rules) untouched. An overlapping
    portion is masked in elevation, but both nominal and drawn sash widths
    are identical and the plan shows the full two-track overlap.
    """
    if interlock_cards is None or layout.system not in ("sliding", "telescopic", "synchron") or (layout.mesh and layout.system != "sliding"):
        return layout, None
    glass = [sp for sp in layout.shutters if sp.role == "glass"]
    if len(glass) != 2:
        return layout, None
    left, right = sorted(glass, key=lambda sp: sp.nom_x0)
    if not (left.operable and right.operable) or left.depth == right.depth:
        return layout, None
    if abs(left.nominal_width - right.nominal_width) > 0.01 or abs(left.nom_x1 - right.nom_x0) > 0.01:
        return layout, None
    def face(kind: str) -> float:
        card = interlock_cards.get(kind) or {}
        return float((card.get("section") or {}).get("wMm") or 0)
    upper = left if left.depth < right.depth else right
    # For the visible width use the slim face where there is one. A reinforced
    # section's extra body is depth; it is displayed separately in the plan.
    # Regular Domal has a full-width structural shutter on both sides.
    # The separately billed L-patti does not replace or thin that stile.
    width = (left.glass.y0 - left.outer.y0) if all_miter_joinery else (
        face("slim") or face("renf") or layout.interlock_width)
    width = min(width, left.nominal_width * 0.2)
    if width <= 0:
        return layout, None
    c = (left.nom_x1 + right.nom_x0) / 2
    # A thin visible rebate on both sides is needed to read two different tracks.
    half_lap = width * 0.31
    lap_left, lap_right = c - half_lap, c + half_lap
    l_out = Rect(left.outer.x0, left.outer.y0, lap_right, left.outer.y1)
    r_out = Rect(lap_left, right.outer.y0, right.outer.x1, right.outer.y1)
    l_glass = Rect(left.glass.x0, left.glass.y0, lap_right - width, left.glass.y1)
    r_glass = Rect(lap_left + width, right.glass.y0, right.glass.x1, right.glass.y1)
    if l_glass.width <= 0 or r_glass.width <= 0:
        return layout, None
    mapped = {left.index: replace(left, outer=l_out, glass=l_glass),
              right.index: replace(right, outer=r_out, glass=r_glass)}
    updated = replace(layout, shutters=tuple(mapped.get(sp.index, sp) for sp in layout.shutters))
    front_edge = lap_right if upper.index == left.index else lap_left
    rear_edge = lap_left if upper.index == left.index else lap_right
    return updated, {"frontIndex": upper.index, "frontEdge": front_edge, "rearEdge": rear_edge,
                     "left": lap_left, "right": lap_right}


def _four_shutter_elevation(layout: SlidingLayout, interlock_cards: Mapping[str, Any] | None, *,
                            additional: bool = False, all_miter_joinery: bool = False):
    """Use the reference two-shutter visual rebate at staggered slim joints.

    The original four-sash behavior is kept intact. Other counts (and a
    mixed fixed/sliding pair) opt in only where a real slim member is selected.
    This is a drawing transform, not workshop sizing.
    """
    if layout.system != "sliding" or interlock_cards is None:
        return layout, []
    glass = sorted((p for p in layout.shutters if p.role == "glass"), key=lambda p: p.nom_x0)
    if (not additional and len(glass) != 4) or (additional and len(glass) == 4):
        return layout, []
    slim_card = interlock_cards.get("slim") or {}
    slim = (slim_card.get("section") or {}).get("wMm")
    renf = ((interlock_cards.get("renf") or {}).get("section") or {}).get("wMm")
    # A regular Domal separate L-patti isn't a substitute slim sash stile.
    slim_identity = " ".join(str(slim_card.get(k) or "") for k in ("name", "remarks", "label")).lower()
    if additional and not all_miter_joinery and (not slim or not slim_card.get("qty") or "patti" in slim_identity):
        return layout, []
    front_slim = set()
    if additional:
        ends = [(p, side) for left, right in zip(glass, glass[1:]) if left.depth != right.depth
                for p, side in ((left, "right"), (right, "left"))]
        ends.sort(key=lambda item: -item[0].depth)
        renf_qty = int((interlock_cards.get("renf") or {}).get("qty") or 0)
        slim_qty = int(slim_card.get("qty") or 0)
        if len(glass) == 3 and layout.track_count == 3 and len({p.depth for p in glass}) == 3 and renf_qty == 2 and slim_qty == 2:
            # Pairwise exterior/interior assignment from the 3-track recipe.
            for left, right in zip(glass, glass[1:]):
                front_slim.add((left.index, "right") if left.depth < right.depth else (right.index, "left"))
        else:
            front_slim = {(p.index, side) for p, side in ends[renf_qty:renf_qty + slim_qty]}
    face = float(slim or renf or layout.interlock_width)
    mapped = {p.index: p for p in glass}
    laps = []
    for original_left, original_right in zip(glass, glass[1:]):
        left, right = mapped[original_left.index], mapped[original_right.index]
        if left.depth == right.depth or abs(left.nom_x1 - right.nom_x0) > 0.01:
            continue  # Same-track meeting stile is not an interlock overlap.
        front_key = (left.index, "right") if left.depth < right.depth else (right.index, "left")
        if additional and not all_miter_joinery and front_key not in front_slim:
            continue
        width = min((left.glass.y0 - left.outer.y0) if all_miter_joinery else face,
                    min(left.nominal_width, right.nominal_width) * 0.2)
        if width <= 0:
            continue
        center = (left.nom_x1 + right.nom_x0) / 2
        lap_left, lap_right = center - width * 0.31, center + width * 0.31
        if lap_right - width <= left.glass.x0 or lap_left + width >= right.glass.x1:
            continue
        mapped[left.index] = replace(
            left, outer=replace(left.outer, x1=lap_right), glass=replace(left.glass, x1=lap_right - width))
        mapped[right.index] = replace(
            right, outer=replace(right.outer, x0=lap_left), glass=replace(right.glass, x0=lap_left + width))
        left_front = left.depth < right.depth
        front, back = (left, right) if left_front else (right, left)
        laps.append({
            "frontIndex": front.index, "frontSide": "right" if left_front else "left",
            "rearIndex": back.index, "rearSide": "left" if left_front else "right",
            "frontEdge": lap_right if left_front else lap_left,
        })
    return replace(layout, shutters=tuple(mapped.get(p.index, p) for p in layout.shutters)), laps


def build_drawing(
    layout: SlidingLayout,
    *,
    product_name: str,
    parameters: dict[str, float],
    style: DimStyleParams,
    interlock_cards: Mapping[str, Any] | None = None,
    square_joinery: bool = False,
    interlock_square_joinery: bool = False,
    all_miter_joinery: bool = False,
) -> DrawingModel:
    """Geometry + Dimension engines → DrawingModel."""
    # Keep legacy helper call shape for unaffected series.
    if all_miter_joinery:
        L, pair_lap = _equal_pair_elevation(layout, interlock_cards, all_miter_joinery=True)
        L, four_laps = _four_shutter_elevation(L, interlock_cards, all_miter_joinery=True)
    else:
        L, pair_lap = _equal_pair_elevation(layout, interlock_cards)
        L, four_laps = _four_shutter_elevation(L, interlock_cards)
    slim_laps = []
    physical_lap_layout = L
    if not pair_lap and L.glass_count != 4:
        if all_miter_joinery:
            L, slim_laps = _four_shutter_elevation(L, interlock_cards, additional=True, all_miter_joinery=True)
        else:
            L, slim_laps = _four_shutter_elevation(L, interlock_cards, additional=True)
    model = DrawingModel(
        product_type=product_name,
        width=L.W,
        height=L.H,
        parameters=parameters,
        metadata=L.meta(),
    )
    if pair_lap:
        model.metadata["balancedSlidingLap"] = pair_lap
    if L.system == "sliding" and (pair_lap or L.mesh or slim_laps):
        model.metadata["motionFullGlass"] = {
            sp.index: (sp.glass.x0, sp.glass.y0, sp.glass.x1, sp.glass.y1)
            for sp in L.shutters if sp.role == "glass"
        }
    if L.system == "sliding" and L.glass_count == 4 and interlock_cards is not None:
        model.metadata["fourShutterLaps"] = four_laps
    if slim_laps:
        model.metadata["slimInterlockLaps"] = slim_laps
    if L.system == "grid":
        # Grid is rendered from metadata['grid'] by dedicated 2D routines in the
        # SVG/PDF exporters; emit just the outer frame so bbox sizing is correct.
        model.add_polyline(rect_polyline(Rect(0.0, 0.0, L.W, L.H), closed=True, layer="PROFILES", name="outer_frame"))
        return model
    if L.system == "sliding":
        model.metadata["motionSquareJoinery"] = bool(square_joinery)
        model.metadata["motionInterlockSquareJoinery"] = bool(interlock_square_joinery)
        model.metadata["motionAllMiterJoinery"] = bool(all_miter_joinery)
    _build_profiles(model, L, interlock_cards=interlock_cards, square_joinery=square_joinery,
                    interlock_square_joinery=interlock_square_joinery, all_miter_joinery=all_miter_joinery)
    if slim_laps:
        # The reference-style closed elevation is schematic. Keep the
        # previously calculated as-built track spans for animation, plan,
        # and the numeric clear-opening measurement.
        model.metadata["motionPhysicalShutters"] = physical_lap_layout.meta()["shutters"]
        ends = {(d["index"], d["side"]): d for d in model.metadata.get("slidingInterlockEnds", [])}
        full = {}
        for sp in physical_lap_layout.shutters:
            if sp.role != "glass":
                continue
            def edge(side, current, outer):
                detail = ends.get((sp.index, side))
                if all_miter_joinery or not detail or (detail["kind"] != "slim" and not model.metadata.get("threeTrackStack")):
                    return current
                inset = float(detail.get("faceMm") or abs(current - outer))
                return outer + inset if side == "left" else outer - inset
            gx0 = edge("left", sp.glass.x0, sp.outer.x0)
            gx1 = edge("right", sp.glass.x1, sp.outer.x1)
            if gx0 >= gx1:
                gx0, gx1 = sp.glass.x0, sp.glass.x1
            full[sp.index] = (gx0, sp.glass.y0, gx1, sp.glass.y1)
        model.metadata["motionFullGlass"] = full
    _build_dimensions(model, L, style)
    return model


def _emit_fixed_glazing_butts(model: DrawingModel, outer: Rect, glass: Rect, prefix: str) -> None:
    # The fixed glass clip is visible. Vertical clips run through, with head
    # and sill square-butted at their inside faces. No clip line on door leaves.
    for side, x in (("left", glass.x0), ("right", glass.x1)):
        if not outer.x0 < x < outer.x1:
            continue
        for end, a, b in (("bottom", outer.y0, glass.y0), ("top", glass.y1, outer.y1)):
            if b > a:
                model.add_segment(vertical_segment(x, a, b, layer="PROFILES",
                    name=f"{prefix}_clip_butt_{side}_{end}"))


def _build_casement_profiles(model: DrawingModel, L: SlidingLayout) -> None:
    """Outer frame 45° miters, mullions 90° T-joints, sashes overlap + hide back edges."""
    outer = L.module_outer
    inner = L.track
    ov = float(L.sash_overlap_mm or 0.0)
    model.add_polyline(rect_polyline(outer, closed=True, layer="PROFILES", name="outer_frame"))
    # 45° outer-frame joints (never 45° on mullions)
    model.extend_segments(frame_miter_segments(outer, inner, layer="PROFILES", name_prefix="frame_miter"))

    glass_panels = [sp for sp in L.shutters if sp.role == "glass"]
    openables = [sp for sp in glass_panels if sp.operable]
    model.metadata["casementFrameReveal"] = (inner.x0, inner.y0, inner.x1, inner.y1)
    # Inner frame edges: hide only the side a sash actually overlaps (kills stray head line on A1).
    cuts_top: list[tuple[float, float]] = []
    cuts_bot: list[tuple[float, float]] = []
    cuts_left: list[tuple[float, float]] = []
    cuts_right: list[tuple[float, float]] = []
    for sp in openables:
        if sp.outer.y1 > inner.y1 - 0.3:
            cuts_top.append((sp.outer.x0 + 0.2, sp.outer.x1 - 0.2))
        if sp.outer.y0 < inner.y0 + 0.3:
            cuts_bot.append((sp.outer.x0 + 0.2, sp.outer.x1 - 0.2))
        if sp.outer.x0 < inner.x0 + 0.3:
            cuts_left.append((sp.outer.y0 + 0.2, sp.outer.y1 - 0.2))
        if sp.outer.x1 > inner.x1 - 0.3:
            cuts_right.append((sp.outer.y0 + 0.2, sp.outer.y1 - 0.2))
    for i, (a, b) in enumerate(subtract_intervals(inner.x0, inner.x1, cuts_top)):
        model.add_segment(horizontal_segment(inner.y1, a, b, layer="PROFILES", name=f"frame_inner_top_{i}"))
    for i, (a, b) in enumerate(subtract_intervals(inner.x0, inner.x1, cuts_bot)):
        model.add_segment(horizontal_segment(inner.y0, a, b, layer="PROFILES", name=f"frame_inner_bot_{i}"))
    for i, (a, b) in enumerate(subtract_intervals(inner.y0, inner.y1, cuts_left)):
        model.add_segment(vertical_segment(inner.x0, a, b, layer="PROFILES", name=f"frame_inner_left_{i}"))
    for i, (a, b) in enumerate(subtract_intervals(inner.y0, inner.y1, cuts_right)):
        model.add_segment(vertical_segment(inner.x1, a, b, layer="PROFILES", name=f"frame_inner_right_{i}"))

    # Fix partitions (top / bottom / left / right) — framed fixed lites.
    _emit_fix_partitions(model, L, square_clips=True)

    # Mullions: 90° T into outer frame (no 45°, no end caps).
    # Catalogue face includes 20 mm wings each side; doors sit on the wings so
    # the body (face − 40) stays visible. Draw outer edges (often hidden under
    # sash overlap) plus body seat edges that remain between closed doors.
    wing = float(L.mullion_wing_mm or L.sash_overlap_mm or 0.0)
    # Drawing-only fills for the shared coating renderer. The visible seams
    # are already emitted below, with the same sash-over-wing clipping.
    model.metadata["coatingMullionFaces"] = [(m.x0,m.y0,m.x1,m.y1) for m in L.mullions]
    for mi, m in enumerate(L.mullions):
        horizontal = m.width > m.height
        if horizontal:
            hide_b: list[tuple[float, float]] = []
            hide_t: list[tuple[float, float]] = []
            for sp in openables:
                if sp.outer.y0 < m.y0 + 0.4 and sp.outer.y1 > m.y0 - 0.2:
                    hide_b.append((max(sp.outer.x0, m.x0), min(sp.outer.x1, m.x1)))
                if sp.outer.y1 > m.y1 - 0.4 and sp.outer.y0 < m.y1 + 0.2:
                    hide_t.append((max(sp.outer.x0, m.x0), min(sp.outer.x1, m.x1)))
            for j, (a, b) in enumerate(subtract_intervals(m.x0, m.x1, hide_b)):
                model.add_segment(horizontal_segment(m.y0, a, b, layer="PROFILES", name=f"mullion_{mi+1}_B_{j}"))
            for j, (a, b) in enumerate(subtract_intervals(m.x0, m.x1, hide_t)):
                model.add_segment(horizontal_segment(m.y1, a, b, layer="PROFILES", name=f"mullion_{mi+1}_T_{j}"))
            # Body seats (wing inset) — visible band between overlapping sashes.
            if wing > 0.5 and m.height > 2.0 * wing + 1.0:
                by0, by1 = m.y0 + wing, m.y1 - wing
                for side, y, clipped in (("B", by0, hide_b), ("T", by1, hide_t)):
                    for j, (a, b) in enumerate(subtract_intervals(m.x0, m.x1, subtract_intervals(m.x0, m.x1, clipped))):
                        model.add_segment(horizontal_segment(y, a, b, layer="PROFILES", name=f"mullion_{mi+1}_body_{side}_{j}"))
            continue
        hide_l: list[tuple[float, float]] = []
        hide_r: list[tuple[float, float]] = []
        for sp in openables:
            if sp.outer.x0 < m.x0 + 0.4 and sp.outer.x1 > m.x0 - 0.2:
                hide_l.append((max(sp.outer.y0, m.y0), min(sp.outer.y1, m.y1)))
            if sp.outer.x1 > m.x1 - 0.4 and sp.outer.x0 < m.x1 + 0.2:
                hide_r.append((max(sp.outer.y0, m.y0), min(sp.outer.y1, m.y1)))
        for j, (a, b) in enumerate(subtract_intervals(m.y0, m.y1, hide_l)):
            model.add_segment(vertical_segment(m.x0, a, b, layer="PROFILES", name=f"mullion_{mi+1}_L_{j}"))
        for j, (a, b) in enumerate(subtract_intervals(m.y0, m.y1, hide_r)):
            model.add_segment(vertical_segment(m.x1, a, b, layer="PROFILES", name=f"mullion_{mi+1}_R_{j}"))
        # Body seats — the visible vertical face between door+door / divides.
        if wing > 0.5 and m.width > 2.0 * wing + 1.0:
            bx0, bx1 = m.x0 + wing, m.x1 - wing
            for side, x, clipped in (("L", bx0, hide_l), ("R", bx1, hide_r)):
                for j, (a, b) in enumerate(subtract_intervals(m.y0, m.y1, subtract_intervals(m.y0, m.y1, clipped))):
                    model.add_segment(vertical_segment(x, a, b, layer="PROFILES", name=f"mullion_{mi+1}_body_{side}_{j}"))

    # Neighbours are only within the same height band (vertical mullion peers).
    by_band: dict[int, list[ShutterPanel]] = {}
    for sp in glass_panels:
        by_band.setdefault(int(sp.band_index), []).append(sp)
    for bi in by_band:
        by_band[bi] = sorted(by_band[bi], key=lambda p: p.nom_x0)
    pos_of: dict[int, tuple[int, int]] = {}
    for bi, row in by_band.items():
        for k, sp in enumerate(row):
            pos_of[id(sp)] = (bi, k)

    def neighbour_front_left(sp: ShutterPanel) -> bool:
        bi, k = pos_of[id(sp)]
        row = by_band.get(bi) or []
        return k > 0 and row[k - 1].operable and row[k - 1].depth < sp.depth

    def neighbour_front_right(sp: ShutterPanel) -> bool:
        bi, k = pos_of[id(sp)]
        row = by_band.get(bi) or []
        return k < len(row) - 1 and row[k + 1].operable and row[k + 1].depth < sp.depth

    # Back leaves first so front sash + 45° miters cover the overlap.
    for sp in sorted(glass_panels, key=lambda p: -p.depth):
        o, g = sp.outer, sp.glass
        fixed = not sp.operable
        prefix = "fix_shutter" if fixed else "shutter"
        oname = f"{prefix}_{sp.index}_outer"
        ol = neighbour_front_left(sp)
        orr = neighbour_front_right(sp)
        if fixed:
            # The fixed glazing bead is a metal face, not glass. Keep its exact
            # outer/glass bounds for the finish renderer without changing cuts.
            model.metadata.setdefault("coatingFixedFaces", []).append((
                (o.x0,o.y0,o.x1,o.y1), (g.x0,g.y0,g.x1,g.y1)))
            # Fix lite: glass + rebate. Omit edges coincident with outer-frame inner.
            model.add_polyline(rect_polyline(g, closed=True, layer="GLASS", name=f"{prefix}_{sp.index}_glass"))
            if sp.pack != "sliding":
                _emit_fixed_glazing_butts(model, o, g, prefix=f"{prefix}_{sp.index}")
            bi, k = pos_of[id(sp)]
            row = by_band.get(bi) or []
            # Mullion-adjacent stiles only (90°). Hide if a front openable covers that edge.
            if k > 0 and not neighbour_front_left(sp):
                model.add_segment(vertical_segment(o.x0, o.y0 + ov * 0.25, o.y1 - ov * 0.25, layer="PROFILES", name=f"{oname}_meet_l"))
            if k < len(row) - 1 and not neighbour_front_right(sp):
                model.add_segment(vertical_segment(o.x1, o.y0 + ov * 0.25, o.y1 - ov * 0.25, layer="PROFILES", name=f"{oname}_meet_r"))
            continue
        # Operable casement leaves sit on mullion wings — always full sash + 45° on
        # every corner (left door right/handle edge included). Sliding interlock
        # open-U / back-lap skip does not apply here.
        model.add_polyline(rect_polyline(o, closed=True, layer="PROFILES", name=oname))
        model.add_polyline(rect_polyline(g, closed=True, layer="GLASS", name=f"{prefix}_{sp.index}_glass"))
        miters = (
            ("bl", Point(o.x0, o.y0), Point(g.x0, g.y0)),
            ("br", Point(o.x1, o.y0), Point(g.x1, g.y0)),
            ("tr", Point(o.x1, o.y1), Point(g.x1, g.y1)),
            ("tl", Point(o.x0, o.y1), Point(g.x0, g.y1)),
        )
        for tag, p0, p1 in miters:
            model.add_segment(Segment(p0, p1, layer="PROFILES", name=f"{prefix}_{sp.index}_miter_{tag}"))

    for sp in glass_panels:
        if sp.handle is None:
            continue
        model.add_polyline(rect_polyline(sp.handle, closed=True, layer="HARDWARE", name=f"handle_{sp.index}"))


def _build_profiles(model: DrawingModel, L: SlidingLayout, *,
                    interlock_cards: Mapping[str, Any] | None = None, square_joinery: bool = False,
                    interlock_square_joinery: bool = False, all_miter_joinery: bool = False) -> None:
    if L.system in ("casement", "openable", "opening"):
        _build_casement_profiles(model, L)
        return
    outer = L.module_outer
    model.add_polyline(rect_polyline(outer, closed=True, layer="PROFILES", name="outer_frame"))
    model.add_polyline(rect_polyline(L.track, closed=True, layer="Defpoints", name="track_inner"))

    # Fix panels + mullions (clear linework, no fills)
    _emit_fix_partitions(model, L)

    for i, m in enumerate(L.mullions):
        model.add_polyline(rect_polyline(m, closed=True, layer="PROFILES", name=f"mullion_{i+1}"))

    if square_joinery:
        for x in (L.track.x0, L.track.x1):
            for edge, inner in ((outer.y0, L.track.y0), (outer.y1, L.track.y1)):
                model.add_segment(vertical_segment(x, min(edge, inner), max(edge, inner),
                                                   layer="PROFILES", name="track_square_joint"))
    else:
        model.extend_segments(frame_miter_segments(outer, L.track, layer="PROFILES", name_prefix="track_miter"))

    glass_panels = [sp for sp in L.shutters if sp.role == "glass"]
    if L.system == "bifold" and glass_panels:
        _build_bifold_profiles(model, L, glass_panels)
    elif glass_panels:
        _build_shutter_profiles(model, L, glass_panels, interlock_cards=interlock_cards,
                                square_joinery=square_joinery,
                                interlock_square_joinery=interlock_square_joinery,
                                all_miter_joinery=all_miter_joinery)
    else:  # pragma: no cover — legacy fallback
        model.add_polyline(rect_polyline(L.left_shutter, closed=True, layer="PROFILES", name="left_shutter_outer"))
        model.add_polyline(rect_polyline(L.right_shutter, closed=True, layer="PROFILES", name="right_shutter_outer"))
        model.add_polyline(rect_polyline(L.left_glass, closed=True, layer="GLASS", name="left_glass"))
        model.add_polyline(rect_polyline(L.right_glass, closed=True, layer="GLASS", name="right_glass"))

    # Mesh sashes (wire mesh on the front / inner track) — drawn last so they sit
    # over the glass sash they park against. Frame on PROFILES, net on MESH.
    _emit_mesh_sashes(model, L, square_joinery=square_joinery)


def _emit_fix_partitions(model: DrawingModel, L: SlidingLayout, *, square_clips: bool = False) -> None:
    """Framed fixed lites for top / bottom / left / right partitions."""
    for index, coupling in enumerate(L.external_connectors, 1):
        model.add_polyline(rect_polyline(coupling, closed=True, layer="PROFILES", name=f"fixed_interface_{index}"))
    for fp in L.fix_panels:
        model.add_polyline(rect_polyline(fp.outer, closed=True, layer="PROFILES", name=f"fix_{fp.side}_outer"))
        model.add_polyline(rect_polyline(fp.glass, closed=True, layer="GLASS", name=f"fix_{fp.side}_glass"))
        # Corner ticks so fix reads as framed lite
        g, o = fp.glass, fp.outer
        if square_clips:
            _emit_fixed_glazing_butts(model, o, g, f"fix_{fp.side}")
            continue
        for name, p0, p1 in (
            (f"fix_{fp.side}_miter_bl", Point(o.x0, o.y0), Point(g.x0, g.y0)),
            (f"fix_{fp.side}_miter_br", Point(o.x1, o.y0), Point(g.x1, g.y0)),
            (f"fix_{fp.side}_miter_tr", Point(o.x1, o.y1), Point(g.x1, g.y1)),
            (f"fix_{fp.side}_miter_tl", Point(o.x0, o.y1), Point(g.x0, g.y1)),
        ):
            model.add_segment(Segment(p0, p1, layer="PROFILES", name=name))


def _emit_mesh_sashes(model: DrawingModel, L: SlidingLayout, *, square_joinery: bool = False) -> None:
    """Mesh sash frame + wire net — fabrication-identical to a glass sash corner.

    Emits ``mesh_N_outer`` + ``mesh_N_inner`` on PROFILES (same outer/inner + 45°
    miters as glass) and ``mesh_N_net`` on MESH for the hatch fill only.
    """
    for sp in L.shutters:
        if sp.role != "mesh":
            continue
        o, g = sp.outer, sp.glass
        model.add_polyline(rect_polyline(o, closed=True, layer="PROFILES", name=f"mesh_{sp.index}_outer"))
        # Inner profile stroke (matches glass lite edge) — separate from MESH hatch.
        model.add_polyline(rect_polyline(g, closed=True, layer="PROFILES", name=f"mesh_{sp.index}_inner"))
        model.add_polyline(rect_polyline(g, closed=True, layer="MESH", name=f"mesh_{sp.index}_net"))
        for tag, p0, p1 in (
            ("bl", Point(o.x0, o.y0), Point(g.x0, g.y0)),
            ("br", Point(o.x1, o.y0), Point(g.x1, g.y0)),
            ("tr", Point(o.x1, o.y1), Point(g.x1, g.y1)),
            ("tl", Point(o.x0, o.y1), Point(g.x0, g.y1)),
        ):
            if square_joinery:
                model.add_segment(vertical_segment(p1.x, min(p0.y, p1.y), max(p0.y, p1.y),
                                                   layer="PROFILES", name=f"mesh_{sp.index}_square_butt_{tag}"))
            else:
                model.add_segment(Segment(p0, p1, layer="PROFILES", name=f"mesh_{sp.index}_miter_{tag}"))


def _build_shutter_profiles(model: DrawingModel, L: SlidingLayout, glass_panels: list[ShutterPanel], *,
                            interlock_cards: Mapping[str, Any] | None = None, square_joinery: bool = False,
                            interlock_square_joinery: bool = False, all_miter_joinery: bool = False) -> None:
    """Emit sash frames, glass lites, meeting interlocks and handles for N shutters.

    Back-track sashes are drawn first so front-track sashes lap over them at the
    interlock (front/back stagger). A single clean interlock line is drawn only
    where two same-track sashes meet (e.g. the centre of a center-opening pair).
    """
    n = len(glass_panels)
    # Determine meeting (interlock) sides from nominal adjacency + depth difference.
    # FRONT sash meeting-stile corners get 45° miters (visible interlock stile).
    # BACK sash meeting corners stay square (avoids double center line / cap stubs).
    by_pos = sorted(glass_panels, key=lambda p: p.nom_x0)
    pos_of = {id(p): k for k, p in enumerate(by_pos)}
    # Use the selected section's face in elevation and its depth in plan.
    # Put reinforcement on the exterior members first, as in the track layout.
    ends = []
    for left, right in zip(by_pos, by_pos[1:]):
        if left.depth != right.depth:
            ends.extend(((left, "right"), (right, "left")))
    ends.sort(key=lambda item: -item[0].depth)
    renf_count = int(((interlock_cards or {}).get("renf") or {}).get("qty") or 0)
    slim_count = int(((interlock_cards or {}).get("slim") or {}).get("qty") or 0)
    # On exactly three separate glass tracks, each adjacent pair has its own
    # exterior reinforced and interior slim interlock. Global depth sorting
    # alone previously made the middle sash's LEFT side reinforced and RIGHT
    # side slim (the opposite of the physical pair assignments).
    three_track_interlocks = (
        L.system == "sliding" and L.track_count == 3 and n == 3
        and not L.mesh and len({p.depth for p in by_pos}) == 3
        and renf_count == 2 and slim_count == 2
    )
    # Four individual tracks likewise have three real adjacent mating pairs.
    # Only opt in when the series actually supplies all six distinct members.
    four_track_interlocks = (
        L.system == "sliding" and L.track_count == 4 and n == 4
        and not L.mesh and len({p.depth for p in by_pos}) == 4
        and renf_count == 3 and slim_count == 3
    )
    pair_kinds = {}
    if three_track_interlocks or four_track_interlocks:
        for left, right in zip(by_pos, by_pos[1:]):
            pair_kinds[id(left), "right"] = "renf" if left.depth > right.depth else "slim"
            pair_kinds[id(right), "left"] = "renf" if right.depth > left.depth else "slim"
    if three_track_interlocks:
        # All operable sashes, or exactly one fixed sash on the stacking jamb.
        fixed = [p for p in by_pos if not p.operable]
        dirs = {p.open_dir for p in by_pos if p.operable}
        fixed_at_stack = (len(fixed) == 1 and ((fixed[0] is by_pos[0] and dirs == {-1}) or
                                             (fixed[0] is by_pos[-1] and dirs == {1})))
        if len(dirs) == 1 and (not fixed or fixed_at_stack):
            model.metadata["threeTrackStack"] = True
    kinds: dict[tuple[int, str], tuple[str, float, float]] = {}
    if interlock_cards is not None:
        for i, (panel, side) in enumerate(ends):
            kind = pair_kinds.get((id(panel), side), "renf" if i < renf_count else "slim")
            card = interlock_cards.get(kind) or {}
            section = card.get("section") or {}
            if not card:
                continue
            face, depth = float(section.get("wMm") or 0), float(section.get("hMm") or 0)
            kinds[id(panel), side] = (kind, face, depth)
        model.metadata["slidingInterlockEnds"] = [
            {"index": panel.index, "side": side, "kind": kind, "faceMm": face, "depthMm": depth}
            for panel, side in ends if (entry := kinds.get((id(panel), side)))
            for kind, face, depth in (entry,)
        ]
    # Mesh covers a glass bay (own track). Any glass outer/inner/45° that lands
    # under a mesh sash must be omitted — otherwise glass square corners + mesh
    # diagonals read as "XX" / inverted cuts / leftover inner stubs.
    mesh_outers = [sp.outer for sp in L.shutters if sp.role == "mesh"]

    def corner_under_mesh(x: float, y: float, *, eps: float = 0.75) -> bool:
        for mo in mesh_outers:
            if (mo.x0 - eps) <= x <= (mo.x1 + eps) and (mo.y0 - eps) <= y <= (mo.y1 + eps):
                return True
        return False

    def panel_under_mesh(sp: ShutterPanel, *, eps: float = 0.75) -> bool:
        """True when this glass sash's nominal bay is covered by a mesh sash.

        Match on nominal shares (not the lapped outer): a front-track glass can
        extend past the mesh bay by the interlock lap, but the mesh still owns
        that bay's visible corners.
        """
        for mo in mesh_outers:
            if sp.nom_x0 >= mo.x0 - eps and sp.nom_x1 <= mo.x1 + eps:
                return True
            # Exact footprint containment (back sashes with no lap extension).
            o = sp.outer
            if (
                o.x0 >= mo.x0 - eps
                and o.x1 <= mo.x1 + eps
                and o.y0 >= mo.y0 - eps
                and o.y1 <= mo.y1 + eps
            ):
                return True
        return False

    def meeting_sides(sp: ShutterPanel) -> tuple[bool, bool]:
        k = pos_of[id(sp)]
        left_m = k > 0 and by_pos[k - 1].depth != sp.depth
        right_m = k < len(by_pos) - 1 and by_pos[k + 1].depth != sp.depth
        return left_m, right_m

    def overlapped_sides(sp: ShutterPanel) -> tuple[bool, bool]:
        """True on a side where a FRONT (smaller-depth) neighbour laps over this
        sash. That neighbour's continuous outline already reads the interlock, so
        this (back) sash must NOT draw its own meeting-side stile — doing so creates
        the double center line + top/bottom cap stubs the user flagged."""
        k = pos_of[id(sp)]
        ol = k > 0 and by_pos[k - 1].depth < sp.depth
        orr = k < len(by_pos) - 1 and by_pos[k + 1].depth < sp.depth
        return ol, orr

    def mesh_clip_x(x: float, *, side: str) -> float | None:
        """If vertical stile at ``x`` lies under a mesh outer, return the mesh
        edge the remaining sash should stop at (right edge for left stile, etc.).
        """
        for mo in mesh_outers:
            if (mo.x0 - 0.75) <= x <= (mo.x1 + 0.75):
                return mo.x1 if side == "left" else mo.x0
        return None

    # Both tracks share the rail edge; the rear sash cannot draw through the
    # face of the sash in front. The front glass edge owns the interlock line.
    laps = (model.metadata.get("fourShutterLaps") or []) + (model.metadata.get("slimInterlockLaps") or [])
    front_edges = {(l["frontIndex"], l["frontSide"]) for l in laps}
    rear_edges = {(l["rearIndex"], l["rearSide"]): l["frontEdge"] for l in laps}
    if three_track_interlocks:
        for left, right in zip(by_pos, by_pos[1:]):
            # Rear rail stops at the exposed front stile, rather than running
            # through it; the slim member retains its own square butt at each end.
            if left.depth > right.depth:
                rear_edges[(left.index, "right")] = right.outer.x0
            elif right.depth > left.depth:
                rear_edges[(right.index, "left")] = left.outer.x1
    # Back (larger depth) first so front sashes overlap on top.
    for sp in sorted(glass_panels, key=lambda p: -p.depth):
        o, g = sp.outer, sp.glass
        fixed = not sp.operable
        prefix = "fix_shutter" if fixed else "shutter"
        left_m, right_m = meeting_sides(sp)
        ol, orr = overlapped_sides(sp)
        # Mesh bay: keep glass lite (labels / tint under hatch) but skip outer +
        # mitres — mesh sash owns the visible frame (same clean 45° corners).
        if panel_under_mesh(sp):
            glass_name = f"fix_shutter_{sp.index}_glass" if fixed else f"shutter_{sp.index}_glass"
            model.add_polyline(rect_polyline(g, closed=True, layer="GLASS", name=glass_name))
            continue
        oname = f"{prefix}_{sp.index}_outer"
        # Neighbour lap stile under a mesh sash (e.g. middle glass lapping into a
        # left mesh bay) must not paint through the mesh frame band.
        clip_l = mesh_clip_x(o.x0, side="left")
        clip_r = mesh_clip_x(o.x1, side="right")
        hide_l = ol or clip_l is not None
        hide_r = orr or clip_r is not None
        x_left = float(clip_l) if clip_l is not None else o.x0
        x_right = float(clip_r) if clip_r is not None else o.x1
        pair = model.metadata.get("balancedSlidingLap")
        if pair and sp.index != pair["frontIndex"]:
            if ol:
                x_left = max(x_left, pair["frontEdge"])
            if orr:
                x_right = min(x_right, pair["frontEdge"])

        four_front_l = (sp.index, "left") in front_edges
        four_front_r = (sp.index, "right") in front_edges
        if ol:
            x_left = max(x_left, rear_edges.get((sp.index, "left"), x_left))
        if orr:
            x_right = min(x_right, rear_edges.get((sp.index, "right"), x_right))
        hide_l = hide_l or four_front_l
        hide_r = hide_r or four_front_r

        if x_right <= x_left + 0.5:
            # Entirely swallowed by mesh clip — nothing left to stroke.
            continue
        front_pair = bool(pair and sp.index == pair["frontIndex"])
        if front_pair:
            # Show only the exposed interlock edge beside the glass. The marked
            # vertical strokes through the head/sill rail are not gasket joins:
            # the rail meets the *inner* face, and the other track sits behind.
            edge = pair["frontEdge"]
            jamb = o.x1 if left_m else o.x0
            for label, y in (("top", o.y1), ("bottom", o.y0)):
                model.add_segment(Segment(Point(jamb, y), Point(edge, y),
                                          layer="PROFILES", name=f"{oname}_{label}"))
            model.add_segment(vertical_segment(jamb, o.y0, o.y1, layer="PROFILES", name=f"{oname}_jamb"))
            if all_miter_joinery or (L.mesh and (clip_l is not None or clip_r is not None)):
                model.add_segment(vertical_segment(edge, o.y0, o.y1, layer="PROFILES",
                                                  name=f"{oname}_shared_stile"))
            # The closed view only shows the shared (front) stile.
        elif hide_l and hide_r:
            model.add_segment(Segment(Point(x_left, o.y1), Point(x_right, o.y1), layer="PROFILES", name=f"{oname}_top"))
            model.add_segment(Segment(Point(x_left, o.y0), Point(x_right, o.y0), layer="PROFILES", name=f"{oname}_bot"))
        elif hide_r and not hide_l:
            # Open on right (back-lap and/or mesh): left stile + clipped rails.
            model.add_segment(Segment(Point(x_right, o.y1), Point(o.x0, o.y1), layer="PROFILES", name=f"{oname}_top"))
            model.add_segment(vertical_segment(o.x0, o.y0, o.y1, layer="PROFILES", name=f"{oname}_L"))
            model.add_segment(Segment(Point(o.x0, o.y0), Point(x_right, o.y0), layer="PROFILES", name=f"{oname}_bot"))
        elif hide_l and not hide_r:
            model.add_segment(Segment(Point(x_left, o.y0), Point(o.x1, o.y0), layer="PROFILES", name=f"{oname}_bot"))
            model.add_segment(vertical_segment(o.x1, o.y0, o.y1, layer="PROFILES", name=f"{oname}_R"))
            model.add_segment(Segment(Point(o.x1, o.y1), Point(x_left, o.y1), layer="PROFILES", name=f"{oname}_top"))
        else:
            model.add_polyline(rect_polyline(o, closed=True, layer="PROFILES", name=oname))
        def slim_inner(side: str, hidden: bool, outer_x: float, inner_x: float) -> float:
            detail = kinds.get((id(sp), side))
            if all_miter_joinery or not detail or (detail[0] != "slim" and not three_track_interlocks) or hidden:
                return inner_x
            generic = abs(inner_x - outer_x)
            inset = (detail[1] or generic) if three_track_interlocks else min(detail[1] or generic, generic)
            return outer_x + inset if side == "left" else outer_x - inset

        # Move the *drawn* glazing edge onto the slim stile's inner edge.
        # Drawing a second stub back to the generic sash width made the rail
        # overshoot the stile. The cut/glass size still comes from the layout.
        if not pair:
            gx0 = slim_inner("left", hide_l, o.x0, g.x0)
            gx1 = slim_inner("right", hide_r, o.x1, g.x1)
            if gx1 > gx0:
                g = Rect(gx0, g.y0, gx1, g.y1)
        if model.metadata.get("threeTrackStack"):
            # Complete independent frames for the moving preview; the closed
            # elevation continues to hide rear overlaps. No cut-size changes.
            gx0 = slim_inner("left", False, o.x0, sp.glass.x0)
            gx1 = slim_inner("right", False, o.x1, sp.glass.x1)
            if gx1 <= gx0:
                gx0, gx1 = sp.glass.x0, sp.glass.x1
            model.metadata.setdefault("motionFullGlass", {})[sp.index] = (gx0, g.y0, gx1, g.y1)

        glass_name = f"fix_shutter_{sp.index}_glass" if fixed else f"shutter_{sp.index}_glass"
        model.add_polyline(rect_polyline(g, closed=True, layer="GLASS", name=glass_name))
        miters = (
            ("bl", Point(o.x0, o.y0), Point(g.x0, g.y0), left_m, hide_l),
            ("br", Point(o.x1, o.y0), Point(g.x1, g.y0), right_m, hide_r),
            ("tr", Point(o.x1, o.y1), Point(g.x1, g.y1), right_m, hide_r),
            ("tl", Point(o.x0, o.y1), Point(g.x0, g.y1), left_m, hide_l),
        )
        for tag, p0, p1, is_meeting, is_hidden in miters:
            side = "left" if tag in ("bl", "tl") else "right"
            four_front = (sp.index, side) in front_edges
            # 29mm two-glass + mesh: the mesh may cover the outer corner
            # but the slim butt at the exposed inner edge is still visible.
            # Do not change the already-correct four-shutter design.
            exposed_29_slim_butt = (interlock_square_joinery and n == 2 and
                                    L.mesh and front_pair and is_meeting and
                                    not corner_under_mesh(p1.x, p0.y))
            # On a Domal front sash next to mesh, clip just the hidden
            # part of the mitre; preserve the visible 45-degree slope.
            if all_miter_joinery and is_meeting and L.mesh and front_pair:
                edge = clip_l if side == "left" else clip_r
                if edge is not None and min(p0.x, p1.x) < edge < max(p0.x, p1.x):
                    frac = (edge - p0.x) / (p1.x - p0.x)
                    visible = Point(edge, p0.y + frac * (p1.y - p0.y))
                    model.add_segment(Segment(visible, p1, layer="PROFILES",
                                              name=f"{prefix}_{sp.index}_miter_{tag}"))
                    continue
            if is_meeting and is_hidden and not four_front and not exposed_29_slim_butt:
                continue
            if corner_under_mesh(p0.x, p0.y) and not exposed_29_slim_butt:
                continue  # under mesh — mesh miter is the visible cut
            # Mesh-clipped stile: skip that side's corner miters (mesh owns the cut).
            if not exposed_29_slim_butt and ((tag in ("bl", "tl") and clip_l is not None) or (tag in ("br", "tr") and clip_r is not None)):
                continue
            detail = kinds.get((id(sp), side)) if is_meeting else None
            if (not all_miter_joinery and ((detail and detail[0] == "slim") or square_joinery
                    or (interlock_square_joinery and is_meeting)
                    or four_front or (front_pair and is_meeting))):
                model.add_segment(vertical_segment(p1.x, min(p0.y, p1.y), max(p0.y, p1.y),
                                                  layer="PROFILES", name=f"{prefix}_{sp.index}_slim_butt_{tag}"))
                continue
            model.add_segment(Segment(p0, p1, layer="PROFILES", name=f"{prefix}_{sp.index}_miter_{tag}"))

    # Draw a meeting line ONLY where two same-track sashes butt together (no stray
    # duplicate at staggered interlocks — the front sash edge reads the meeting).
    for b in range(1, n):
        left, right = glass_panels[b - 1], glass_panels[b]
        if left.depth == right.depth:
            x = right.nom_x0
            name = "interlock_center" if b == n // 2 else f"interlock_{b}"
            model.add_segment(vertical_segment(x, right.outer.y0, right.outer.y1, layer="PROFILES", name=name))

    # Handles — drawn last on the HARDWARE layer at the centre of the handle section
    for sp in glass_panels:
        if sp.handle is None:
            continue
        model.add_polyline(rect_polyline(sp.handle, closed=True, layer="HARDWARE", name=f"handle_{sp.index}"))


def _build_bifold_profiles(model: DrawingModel, L: SlidingLayout, leaves: list[ShutterPanel]) -> None:
    """Emit Fold & Sliding leaves: framed leaf panels, division lines, hinges, handles."""
    for sp in leaves:
        o, g = sp.outer, sp.glass
        model.add_polyline(rect_polyline(o, closed=True, layer="PROFILES", name=f"leaf_{sp.index}_outer"))
        model.add_polyline(rect_polyline(g, closed=True, layer="GLASS", name=f"leaf_{sp.index}_glass"))
        for tag, p0, p1 in (
            ("bl", Point(o.x0, o.y0), Point(g.x0, g.y0)),
            ("br", Point(o.x1, o.y0), Point(g.x1, g.y0)),
            ("tr", Point(o.x1, o.y1), Point(g.x1, g.y1)),
            ("tl", Point(o.x0, o.y1), Point(g.x0, g.y1)),
        ):
            model.add_segment(Segment(p0, p1, layer="PROFILES", name=f"leaf_{sp.index}_miter_{tag}"))

    # Centre meeting line between the two packs
    meeting = L.fold_left
    if 0 < meeting < len(leaves):
        x = leaves[meeting].nom_x0
        model.add_segment(vertical_segment(x, L.track.y0, L.track.y1, layer="PROFILES", name="interlock_center"))

    # Hinge knuckles
    for i, h in enumerate(L.hinges):
        model.add_polyline(rect_polyline(h, closed=True, layer="HARDWARE", name=f"hinge_{i}"))

    # Handles on the meeting leaves
    for sp in leaves:
        if sp.handle is None:
            continue
        model.add_polyline(rect_polyline(sp.handle, closed=True, layer="HARDWARE", name=f"handle_{sp.index}"))


def _build_dimensions(model: DrawingModel, L: SlidingLayout, style: DimStyleParams) -> None:
    W, H = L.W, L.H
    glass_panels = [sp for sp in L.shutters if sp.role == "glass"]
    top_y = glass_panels[0].outer.y1 if glass_panels else L.left_shutter.y1
    mid_y = (L.left_shutter.y0 + L.left_shutter.y1) / 2.0

    model.add_dimension(horizontal_dim(0.0, W, 0.0, text_y=dim_offset_below(0.0, style, 0), name="overall_width", layer="DIMS"))
    model.add_dimension(vertical_dim(0.0, H, 0.0, text_x=dim_offset_left(0.0, style, 0), name="overall_height", layer="DIMS"))
    # Per-shutter equal-division widths along the top (nominal equal shares)
    for sp in glass_panels:
        model.add_dimension(
            horizontal_dim(
                sp.nom_x0, sp.nom_x1, top_y,
                text_y=dim_offset_above(H, style, 0),
                name=f"shutter_{sp.index}_width", layer="DIMS",
            )
        )
    model.add_dimension(
        vertical_dim(L.left_glass.y0, L.left_glass.y1, L.right_shutter.x1, text_x=dim_offset_right(W, style, 0), name="glass_height", layer="DIMS")
    )
    # Fix partition height/width callouts
    for fp in L.fix_panels:
        if fp.side in ("top", "bottom"):
            model.add_dimension(
                vertical_dim(
                    fp.outer.y0, fp.outer.y1, W,
                    text_x=dim_offset_right(W, style, 1),
                    name=f"fix_{fp.side}_height",
                    layer="DIMS",
                )
            )
        else:
            model.add_dimension(
                horizontal_dim(
                    fp.outer.x0, fp.outer.x1, fp.outer.y0,
                    text_y=dim_offset_below(fp.outer.y0, style, 0),
                    name=f"fix_{fp.side}_width",
                    layer="DIMS",
                )
            )
    model.add_dimension(
        horizontal_dim(
            L.left_glass.x0, L.left_glass.x1, L.left_glass.y0,
            text_y=dim_offset_below(L.left_glass.y0, style, 0), name="left_glass_width", layer="DIMS",
        )
    )
    detail_y = dim_offset_below(0.0, style, 1)
    outer = L.module_outer
    model.add_dimension(horizontal_dim(outer.x0, L.track.x0, outer.y0, text_y=detail_y, name="track_width", layer="DIMS"))
    model.add_dimension(
        horizontal_dim(L.left_shutter.x0, L.track.x0, 0.0, text_y=dim_offset_below(0.0, style, 2), name="overlap", layer="DIMS")
    )
    model.add_dimension(
        horizontal_dim(L.interlock_left, L.interlock_right, mid_y, text_y=mid_y - style.offset_detail, name="interlock_width", layer="DIMS")
    )
    model.add_dimension(
        horizontal_dim(
            L.left_shutter.x0, L.left_glass.x0, L.left_glass.y0,
            text_y=L.left_glass.y0 - style.offset_detail, name="shutter_frame_width", layer="DIMS",
        )
    )
    model.add_dimension(horizontal_dim(L.track.x1, outer.x1, outer.y0, text_y=detail_y, name="outer_frame_width", layer="DIMS"))
