"""Railing product — pricing calculator + 2D designer geometry / SVG.

Supports straight, L, U, multi-segment polyline, arch, and staircase layouts
with fabricator hardware rules:

* turns → modular bends
* short handrail joins → 180° connectors
* free ends (no wall) → end caps
* blocks / SS pillars: 100 mm clear from both edges, remainder equal-spaced;
  continuous rail where no pillar/block
* staircase: every 3 steps → side-mounted pillar/block; opposite the 3rd step →
  dual 38/50 mm SS studs with 1 anchor each
* staircase glass: trapezoid/parallelogram panels (100 mm edge inset, 12 mm gaps),
  dual cut-angle display, Level-2 sheet nesting wastage (Level-1 % fallback),
  full internal cost cascade vs customer commercial rate only
* normal (non-stair) railings: SAME cost cascade, but wastage = 0 / nesting OFF
  (purchased glass area = net glass area); materials pulled from railing gallery

Glass panels keep the classic 12 mm gap / wall-gap model on each run segment.
Per-RFT / per-RMT selling rate is preserved.
"""

from __future__ import annotations

import math
from typing import Any, Mapping
from xml.sax.saxutils import escape

MM_PER_FT = 304.8
MM_PER_IN = 25.4
MM_PER_M = 1000.0
# Explicit conversion used by fabricator costing (304.8²).
SQMM_PER_SQFT = 92903.04
SQMM_PER_SQM = MM_PER_M * MM_PER_M
RFT_PER_RMT = 3.28084

# Handrail sold/cut from 12' or 16' bars (default 16') → 180° join each bar.
FT_12_MM = 12.0 * MM_PER_FT  # 3657.6
FT_16_MM = 16.0 * MM_PER_FT  # 4876.8
DEFAULT_HANDRAIL_BAR_FT = 16.0
DEFAULT_HANDRAIL_MAX_MM = FT_16_MM
PILLAR_EDGE_MM = 100.0
ANCHOR_INSET_MM = 100.0  # first/last continuous-rail anchor inset
DEFAULT_ANCHOR_SPACING_FT = 2.0
GLASS_EDGE_INSET_MM = 100.0
DEFAULT_GLASS_GAP_MM = 12.0
DEFAULT_SHEET_W_MM = 3660.0
DEFAULT_SHEET_H_MM = 2440.0
FLOOR_RISE_TOL_MM = 1.0
BEAM_OVERLAP_MIN_MM = 150.0
BEAM_OVERLAP_MAX_MM = 450.0
BEAM_OVERLAP_DEFAULT_MM = 200.0


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _i(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


# Bottom system → default mount (all railing types: normal + stairs).
# Studs → side_mount; SS pillars / continuous rail / aluminium block → top_mount.
_BOTTOM_KIND_ALIAS = {
    "continuous_rail": "continuous",
    "rail": "continuous",
    "u_channel": "continuous",
    "aluminium_block": "block",
    "alu_block": "block",
    "ss": "ss_pillar",
    "pillar": "ss_pillar",
    "sspillar": "ss_pillar",
    "topiller": "ss_pillar",
    "stud": "studs",
    "ss_stud": "studs",
    "ss_studs": "studs",
}


def normalize_bottom_kind(raw: Any) -> str:
    k = str(raw or "").strip().lower().replace(" ", "_").replace("-", "_")
    return _BOTTOM_KIND_ALIAS.get(k, k)


def _normalize_mount_token(raw: Any) -> str:
    m = str(raw or "").strip().lower().replace(" ", "_").replace("-", "_")
    if m in ("side", "side_mount", "sidemount"):
        return "side_mount"
    if m in ("top", "top_mount", "topmount"):
        return "top_mount"
    if m in ("step", "step_mount", "stepmount"):
        return "step_mount"
    if m in ("base_channel", "u_channel", "uchannel"):
        return "base_channel"
    return m or "top_mount"


def infer_railing_mount(
    *,
    bottom_kind: str = "",
    shape: str = "straight",
    stair_bottom_type: str = "",
    stair_mount_type: str = "",
    mount_explicit: bool = False,
    explicit_mount: str = "",
) -> str:
    """Default mount from bottom system.

    | Bottom                 | Mount      |
    | studs                  | side_mount |
    | SS pillars / pillars   | top_mount  |
    | continuous bottom rail | top_mount  |
    | aluminium block        | top_mount  |

    Stairs exception: ``step_mount`` only when stairs + explicit step mode is
    selected (studs on treads). Otherwise follow the table. Honour a stored
    ``mountType`` only when ``mountExplicit`` / ``mountTypeLocked`` is set.
    """
    if mount_explicit and explicit_mount:
        return _normalize_mount_token(explicit_mount)

    shape_l = str(shape or "straight").strip().lower()
    sm = str(stair_mount_type or "").strip().lower().replace(" ", "_").replace("-", "_")
    kind = normalize_bottom_kind(bottom_kind)

    if shape_l in ("staircase", "stairs", "stair"):
        sbt = normalize_bottom_kind(stair_bottom_type)
        if sbt in ("studs", "ss_pillar", "block", "continuous"):
            kind = sbt
        # Explicit step-mounted stairs (studs on treads) — only exception.
        if sm in ("step", "step_mount", "stepmounted"):
            return "step_mount"
        # Explicit side-mounted stairs (studs on slab / beam edge).
        if sm in ("side", "side_mount", "sidemounted"):
            return "side_mount"
        if kind == "studs":
            return "side_mount"
        return "top_mount"

    if kind == "studs":
        return "side_mount"
    return "top_mount"


def railing_mount_label(mount: Any) -> str:
    m = _normalize_mount_token(mount)
    return {
        "side_mount": "SIDE MOUNTED",
        "top_mount": "TOP MOUNTED",
        "step_mount": "STEP MOUNTED",
        "base_channel": "U-CHANNEL",
    }.get(m, (m or "top_mount").replace("_", " ").upper())


def clamp_beam_overlap_mm(value: Any, *, default: float = BEAM_OVERLAP_DEFAULT_MM) -> float:
    """Studs + beam overlap: 150–450 mm (default 200)."""
    v = _f(value, default)
    if v <= 0:
        v = default
    return max(BEAM_OVERLAP_MIN_MM, min(BEAM_OVERLAP_MAX_MM, v))


def beam_overlap_applies(
    *,
    bottom_kind: str = "",
    shape: str = "straight",
    stair_mount_type: str = "",
    mount_type: str = "",
) -> bool:
    """True when side-mounted studs overlap the beam/slab edge."""
    shape_l = str(shape or "").lower()
    sm = str(stair_mount_type or "").lower()
    mt = _normalize_mount_token(mount_type)
    if shape_l in ("staircase", "stairs", "stair"):
        if "step" in sm or mt == "step_mount":
            return False
        return "side" in sm or mt == "side_mount"
    return normalize_bottom_kind(bottom_kind) == "studs" or mt == "side_mount"


STUD_FACE_INSET_MM = 100.0
STUD_ROW1_FROM_BOTTOM_MM = 25.0


def side_stud_second_y_mm(overlap_mm: float) -> float:
    """Second stud row from glass bottom. Overlap 150 → 100; ``secondY = overlap − 50``."""
    ov = clamp_beam_overlap_mm(overlap_mm) if _f(overlap_mm) > 0 else BEAM_OVERLAP_DEFAULT_MM
    second = ov - 50.0
    return max(STUD_ROW1_FROM_BOTTOM_MM + 0.01, min(ov - 0.01, second))


def side_stud_row_offsets_mm(
    count: int,
    *,
    overlap_mm: float,
    glass_height_from_bottom_mm: float,
) -> list[float]:
    """Vertical offsets from glass bottom for one column (2/4/6/8 → 1/2/3/4 rows).

    Row 1 = 25 mm. Row 2 = overlap − 50 (in the beam-overlap zone). Extra rows
    (6/8 pc) are evenly spaced in the remaining height *above* the overlap zone.
    """
    n = max(int(count or 0), 0)
    if n <= 0:
        return []
    if n <= 2:
        rows = 1
    elif n <= 4:
        rows = 2
    elif n <= 6:
        rows = 3
    else:
        rows = 4
    y1 = STUD_ROW1_FROM_BOTTOM_MM
    offsets = [y1]
    ov = _f(overlap_mm)
    if rows >= 2:
        offsets.append(side_stud_second_y_mm(ov) if ov > 25 else y1 + 75.0)
    extra = rows - 2
    if extra > 0:
        remaining_start = ov if ov > 0 else offsets[-1]
        remaining_h = max(_f(glass_height_from_bottom_mm) - remaining_start, 0.0)
        if remaining_h > 1:
            for k in range(1, extra + 1):
                offsets.append(remaining_start + remaining_h * k / (extra + 1))
        else:
            last = offsets[-1]
            for k in range(1, extra + 1):
                offsets.append(last + 80.0 * k)
    return offsets[:rows]


def side_stud_column_xs(
    gx0: float,
    gx1: float,
    *,
    inset: float = STUD_FACE_INSET_MM,
) -> tuple[float, float]:
    """Left/right columns: 100 mm inset from both glass edges."""
    w = gx1 - gx0
    if w <= 0:
        mid = (gx0 + gx1) / 2.0
        return mid, mid
    inset_eff = float(inset)
    if w < 2 * inset_eff + 8:
        inset_eff = max(w * 0.22, 4.0)
    return gx0 + inset_eff, gx1 - inset_eff


def _parse_section_mm(raw: Any, default: float = 50.0) -> float:
    """First millimetre figure from sizes like ``50×50``, ``Ø38``, ``100x45``."""
    s = str(raw or "").replace("×", "x").replace("*", "x").replace("Ø", " ").replace("ø", " ")
    num = ""
    for ch in s:
        if ch.isdigit() or ch == ".":
            num += ch
        elif num:
            break
    v = _f(num, 0.0)
    return v if v >= 8.0 else default


def _spigot_dims(*, section_mm: float = 50.0) -> dict[str, float]:
    """Floor-spigot elevation: square base plate + slotted post. Glass sits in the slot."""
    post_w = max(min(_f(section_mm, 50.0), 72.0), 36.0)
    plate_w = max(post_w * 1.75, 72.0)
    plate_h = max(plate_w * 0.48, 36.0)  # foreshortened square (simple 3/4)
    post_h = max(post_w * 2.15, 100.0)
    slot_w = min(max(post_w * 0.30, 14.0), 22.0)
    slot_d = max(post_h * 0.40, 42.0)
    return {
        "plate_w": plate_w,
        "plate_h": plate_h,
        "post_w": post_w,
        "post_h": post_h,
        "slot_w": slot_w,
        "slot_d": slot_d,
        "glass_y0": plate_h + post_h - slot_d,
    }


def _solid_sw(sw: float) -> str:
    return (
        f'stroke-width="{max(float(sw), 1.15):.2f}" stroke-dasharray="none" '
        f'stroke-linecap="square" stroke-linejoin="miter"'
    )


def _draw_floor_spigot(
    p: list[str],
    *,
    cx: float,
    X,
    Y,
    floor_y: float = 0.0,
    dims: Mapping[str, float] | None = None,
    sw: float = 1.4,
    stroke: str = "#14181c",
) -> None:
    """2D elevation of a floor spigot: square base + 4 bolt holes + U-slot post."""
    d = dims or _spigot_dims()
    plate_w = float(d["plate_w"])
    plate_h = float(d["plate_h"])
    post_w = float(d["post_w"])
    post_h = float(d["post_h"])
    slot_w = float(d["slot_w"])
    slot_d = float(d["slot_d"])
    solid = f'stroke="{stroke}" {_solid_sw(sw)}'
    px0 = cx - plate_w / 2.0
    p.append(
        f'<rect x="{X(px0):.1f}" y="{Y(floor_y + plate_h):.1f}" width="{plate_w:.1f}" height="{plate_h:.1f}" '
        f'fill="#f2f3f5" {solid} data-spigot="1" data-spigot-plate="1"/>'
    )
    inset_x = max(plate_w * 0.18, 8.0)
    inset_y = max(plate_h * 0.22, 6.0)
    r_hole = max(min(plate_w, plate_h) * 0.10, 3.4)
    for sx in (-1.0, 1.0):
        for sy in (inset_y, plate_h - inset_y):
            hx = cx + sx * (plate_w / 2.0 - inset_x)
            hy = floor_y + sy
            p.append(
                f'<circle cx="{X(hx):.1f}" cy="{Y(hy):.1f}" r="{r_hole:.1f}" fill="#ffffff" {solid} '
                f'data-spigot-bolt="1"/>'
            )
    post_y0 = floor_y + plate_h
    post_y1 = post_y0 + post_h
    slot_y0 = post_y1 - slot_d
    leg_w = max((post_w - slot_w) / 2.0, 6.0)
    web_h = max(post_h - slot_d, 8.0)
    p.append(
        f'<rect x="{X(cx - post_w / 2.0):.1f}" y="{Y(post_y1):.1f}" width="{leg_w:.1f}" height="{post_h:.1f}" '
        f'fill="#ececee" {solid} data-spigot-post="1"/>'
    )
    p.append(
        f'<rect x="{X(cx + post_w / 2.0 - leg_w):.1f}" y="{Y(post_y1):.1f}" width="{leg_w:.1f}" height="{post_h:.1f}" '
        f'fill="#ececee" {solid} data-spigot-post="1"/>'
    )
    p.append(
        f'<rect x="{X(cx - post_w / 2.0):.1f}" y="{Y(slot_y0):.1f}" width="{post_w:.1f}" height="{web_h:.1f}" '
        f'fill="#ececee" {solid} data-spigot-web="1"/>'
    )


def _draw_side_stud_plate(
    p: list[str],
    *,
    cx: float,
    cy: float,
    size_mm: float,
    sw: float,
    stroke: str = "#2a2f36",
    fill: str = "#ececec",
) -> None:
    """Face-on side-mount disc/plate on the glass — not a bullet on a pole."""
    plate = max(min(_f(size_mm, 38.0) * 0.55, 28.0), 10.0)
    h = plate / 2.0
    r_bolt = max(plate * 0.22, 2.4)
    r_washer = max(plate * 0.34, 3.2)
    p.append(
        f'<rect x="{cx - h:.1f}" y="{cy - h:.1f}" width="{plate:.1f}" height="{plate:.1f}" '
        f'rx="{plate * 0.12:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{max(sw * 0.7, 0.55):.2f}" '
        f'data-side-stud="1"/>'
    )
    p.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_washer:.1f}" fill="none" '
        f'stroke="{stroke}" stroke-width="{max(sw * 0.55, 0.45):.2f}"/>'
    )
    p.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_bolt:.1f}" fill="#cfd3d8" '
        f'stroke="{stroke}" stroke-width="{max(sw * 0.5, 0.4):.2f}"/>'
    )


def _length_mm(cfg: Mapping[str, Any]) -> float:
    """Run length in mm. Accepts designer ``lengthMm`` and cart aliases ``width`` / ``widthMm``."""
    for key in ("lengthMm", "widthMm", "width"):
        if cfg.get(key) not in (None, ""):
            v = _f(cfg.get(key))
            if v > 0:
                return v
    if cfg.get("lengthFt") not in (None, ""):
        v = _f(cfg.get("lengthFt")) * MM_PER_FT
        if v > 0:
            return v
    if cfg.get("lengthIn") not in (None, ""):
        v = _f(cfg.get("lengthIn")) * MM_PER_IN
        if v > 0:
            return v
    if cfg.get("lengthM") not in (None, ""):
        v = _f(cfg.get("lengthM")) * MM_PER_M
        if v > 0:
            return v
    return 0.0


def _height_mm(cfg: Mapping[str, Any]) -> float:
    for key in ("heightMm", "height", "glassHeightMm"):
        if cfg.get(key) not in (None, ""):
            v = _f(cfg.get(key))
            if v > 0:
                return v
    if cfg.get("heightFt") not in (None, ""):
        v = _f(cfg.get("heightFt")) * MM_PER_FT
        if v > 0:
            return v
    if cfg.get("heightIn") not in (None, ""):
        v = _f(cfg.get("heightIn")) * MM_PER_IN
        if v > 0:
            return v
    return 0.0


def ensure_railing_dims(
    cfg: Mapping[str, Any] | None,
    *,
    width: float | None = None,
    height: float | None = None,
) -> dict[str, Any]:
    """Copy cfg and fill missing length/height from cart ``width`` / ``height`` (mm).

    Catalogue / PDF paths often have line.width set but an empty ``options.railing``.
    Without this seed, SVG used to draw a collapsed 1 mm stub.
    """
    out = dict(cfg or {})
    if _length_mm(out) <= 0:
        for cand in (width, out.get("widthMm"), out.get("width")):
            v = _f(cand)
            if v > 0:
                out["lengthMm"] = v
                break
    if _height_mm(out) <= 0:
        for cand in (height, out.get("height"), out.get("glassHeightMm")):
            v = _f(cand)
            if v > 0:
                out["heightMm"] = v
                break
    return out


def format_railing_description(
    q: Mapping[str, Any] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> str:
    """Single source of truth for cart / PDF line titles from compute quote + cfg."""
    q = q if isinstance(q, Mapping) else {}
    cfg = cfg if isinstance(cfg, Mapping) else {}
    shape = str(q.get("shape") or cfg.get("shape") or "straight").strip() or "straight"
    length = q.get("lengthMm")
    if length in (None, ""):
        length = cfg.get("lengthMm") or 0
    panels = q.get("panelCount")
    if panels in (None, ""):
        panels = cfg.get("panels") or cfg.get("glassPanels") or 0
    glass_mm = q.get("glassThicknessMm") or cfg.get("glassThicknessMm") or 12
    glass_type = str(q.get("glassType") or cfg.get("glassType") or "").strip()
    bits = [
        "Railing",
        shape,
        f"{length} mm",
        f"{panels} panels",
        f"{glass_mm}mm",
    ]
    if glass_type:
        bits.append(glass_type)
    return " · ".join(str(b) for b in bits if b not in (None, ""))


def _explicit_railing_fitting_config(cfg):
    out = {key: cfg[key] for key in ("supportSystem", "blocksPerGlass", "extraBlocksAbove4Ft", "fittingQuantities", "bottomRailStockLengthMm", "handrailStockLengthMm", "handrailEnds")
           if key in cfg and cfg.get(key) not in (None, "")}
    install = cfg.get("installComponents") or {}
    if "handrail" in install or "handrail" in cfg:
        out["handrail"] = bool(install.get("handrail", cfg.get("handrail")))
    rates = cfg.get("rates") or {}
    for key in ("endCapPerPc", "modularBendPerPc", "connector90PerPc", "connector180PerPc", "wallConnectorPerPc"):
        if rates.get(key) not in (None, ""):
            out[key] = rates[key]
    return out


def railing_quote_matches_cfg(q: Mapping[str, Any] | None, cfg: Mapping[str, Any] | None) -> bool:
    """True when a stored ``railingQuote`` still matches the designer cfg."""
    if not isinstance(q, Mapping) or not q:
        return False
    cfg = cfg if isinstance(cfg, Mapping) else {}
    q_shape = _shape(q)
    c_shape = _shape(cfg) if cfg else q_shape
    if q_shape != c_shape:
        return False
    if any(key in cfg for key in ("supportSystem", "fittingQuantities", "extraBlocksAbove4Ft", "bottomRailStockLengthMm", "handrailStockLengthMm", "handrailEnds")):
        if q.get("explicitFittingConfig") != _explicit_railing_fitting_config(cfg):
            return False
    cfg_len = _length_mm(cfg) if cfg else 0.0
    q_len = _f(q.get("lengthMm"))
    if cfg_len > 1.0 and q_len <= 1.0:
        return False
    if cfg_len > 1.0 and q_len > 1.0 and abs(cfg_len - q_len) > max(2.0, cfg_len * 0.02):
        return False
    cfg_panels = cfg.get("panels") if cfg else None
    if cfg_panels in (None, "") and cfg:
        cfg_panels = cfg.get("glassPanels")
    if cfg_panels not in (None, "") and c_shape != "staircase":
        try:
            if int(cfg_panels) != int(q.get("panelCount") or 0):
                return False
        except (TypeError, ValueError):
            pass
    return True


def _svg_missing_size_error(*, kind: str = "length") -> str:
    """Clear SVG error instead of a collapsed 1 mm railing stub."""
    msg = (
        "Railing length missing — enter length (mm or ft) in the designer"
        if kind == "length"
        else "Railing height missing — enter height (mm) in the designer"
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 160" '
        'font-family="Segoe UI, Arial, sans-serif">'
        '<rect x="0" y="0" width="640" height="160" fill="#fff8f6"/>'
        '<rect x="12" y="12" width="616" height="136" fill="none" stroke="#8c1f18" stroke-width="2"/>'
        f'<text x="320" y="88" text-anchor="middle" font-size="18" fill="#8c1f18">{escape(msg)}</text>'
        "</svg>"
    )


def _shape(cfg: Mapping[str, Any]) -> str:
    s = str(cfg.get("shape") or "straight").strip().lower()
    aliases = {
        "l-shape": "L", "l_shape": "L", "ell": "L",
        "u-shape": "U", "u_shape": "U",
        "poly": "polyline", "multi": "polyline", "path": "polyline",
        "round": "arch", "arc": "arch", "curve": "arch",
        "stairs": "staircase", "stair": "staircase",
        "straight": "straight", "l": "L", "u": "U",
        "polyline": "polyline", "arch": "arch", "staircase": "staircase",
    }
    return aliases.get(s, s if s in ("straight", "L", "U", "polyline", "arch", "staircase") else "straight")


def _preset_segments(shape: str, cfg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Build segment list (lengthMm + turnDeg after segment) from shape + cfg."""
    raw = cfg.get("segments")
    # Explicit segment lists are for polyline (and named presets); L/U use leg fields.
    from WEOS.factory.railing_runs import normalize_railing_runs, segments_from_runs

    # Multi-span design rows (cfg.runs) win over L/U presets. Do not treat
    # L/U `spans` panel-overrides as polyline runs.
    if shape != "staircase" and (cfg.get("runs") or cfg.get("flights")):
        runs = normalize_railing_runs(cfg, stairs=False)
        segs = segments_from_runs(runs)
        if segs:
            return segs

    if shape == "polyline" and isinstance(raw, (list, tuple)) and raw:
        segs: list[dict[str, Any]] = []
        for i, s in enumerate(raw):
            if isinstance(s, Mapping):
                L = _f(s.get("lengthMm") or s.get("length") or s.get("len"))
                if L <= 0 and s.get("lengthFt") not in (None, ""):
                    L = _f(s.get("lengthFt")) * MM_PER_FT
                turn = _f(s.get("turnDeg"), 90.0 if i < len(raw) - 1 else 0.0)
            else:
                L = _f(s)
                turn = 90.0 if i < len(raw) - 1 else 0.0
            if L > 0:
                segs.append({"lengthMm": L, "turnDeg": turn if i < len(list(raw)) - 1 else 0.0})
        if segs:
            segs[-1]["turnDeg"] = 0.0
            return segs

    # Named presets from the attached sketches
    preset = str(cfg.get("preset") or "").strip().lower()
    if preset in ("wall_jog", "jog", "sketch1"):
        return [
            {"lengthMm": 6694, "turnDeg": 90},
            {"lengthMm": 6585, "turnDeg": 90},
            {"lengthMm": 1900, "turnDeg": 90},
            {"lengthMm": 4567, "turnDeg": 90},
            {"lengthMm": 6835, "turnDeg": 0},
        ]
    if preset in ("stepped", "step_u", "sketch2"):
        return [
            {"lengthMm": 6865, "turnDeg": 90},
            {"lengthMm": 11500, "turnDeg": 90},
            {"lengthMm": 5100, "turnDeg": 90},
            {"lengthMm": 4700, "turnDeg": 90},
            {"lengthMm": 5100, "turnDeg": 90},
            {"lengthMm": 11700, "turnDeg": 0},
        ]

    L = _length_mm(cfg)
    if shape == "L":
        a = _f(cfg.get("legAMm"), L * 0.55 if L else 3000.0)
        b = _f(cfg.get("legBMm"), L * 0.45 if L else 2000.0)
        if a <= 0:
            a = 3000.0
        if b <= 0:
            b = 2000.0
        return [{"lengthMm": a, "turnDeg": 90}, {"lengthMm": b, "turnDeg": 0}]
    if shape == "U":
        a = _f(cfg.get("legAMm"), 3000.0)  # left
        b = _f(cfg.get("legBMm"), L or 5000.0)  # bottom / open span
        c = _f(cfg.get("legCMm"), a)  # right
        return [
            {"lengthMm": a, "turnDeg": 90},
            {"lengthMm": b, "turnDeg": 90},
            {"lengthMm": c, "turnDeg": 0},
        ]
    if shape == "arch":
        span = _f(cfg.get("archSpanMm"), L or 4000.0)
        return [{"lengthMm": span, "turnDeg": 0, "kind": "arch"}]
    if shape == "staircase":
        from WEOS.factory.railing_runs import build_stair_flights, normalize_railing_runs

        runs = normalize_railing_runs(cfg, stairs=True)
        if len(runs) > 1 or (runs and cfg.get("runs")):
            _, _, segs = build_stair_flights(cfg, runs)
            if segs:
                return segs
        sg = compute_stair_geometry(cfg)
        return [{
            "lengthMm": _f(sg["totalSlopeLengthMm"]),
            "turnDeg": 0,
            "kind": "staircase",
            "steps": sg["steps"],
            "riseMm": sg["riserMm"],
            "runMm": sg["treadMm"],
            "horizontalRunMm": sg["totalHorizontalRunMm"],
        }]
    # straight
    return [{"lengthMm": L or 0.0, "turnDeg": 0}]


def _polyline_points(segments: list[Mapping[str, Any]], *, start_heading_deg: float = 90.0) -> list[tuple[float, float]]:
    """Walk segments from origin; heading 0 = +X, 90 = +Y (plan view)."""
    x = y = 0.0
    heading = math.radians(start_heading_deg)
    pts = [(x, y)]
    for seg in segments:
        L = _f(seg.get("lengthMm"))
        x += L * math.cos(heading)
        y += L * math.sin(heading)
        pts.append((x, y))
        turn = _f(seg.get("turnDeg"))
        # Positive turnDeg = left (CCW) in plan — matches typical “turn left at corner”.
        heading += math.radians(turn)
    return pts


def _pillar_positions_along(length_mm: float, count: int, *, edge_mm: float = PILLAR_EDGE_MM) -> list[float]:
    """Pillar centres: 100 mm from both edges, remaining span divided equally."""
    if count <= 0 or length_mm <= 0:
        return []
    edge = min(edge_mm, length_mm / 2.0)
    usable = max(length_mm - 2.0 * edge, 0.0)
    if count == 1:
        return [length_mm / 2.0]
    if usable <= 0:
        return [length_mm * (i + 1) / (count + 1) for i in range(count)]
    # First at edge, last at length-edge, intermediates equal.
    if count == 2:
        return [edge, length_mm - edge]
    step = usable / (count - 1)
    return [edge + i * step for i in range(count)]


def _panel_widths_for_run(
    length_mm: float, *, panels: int, gap: float, wall_gap: float,
    wall_left: bool, wall_right: bool, explicit: list[float] | None,
) -> list[float]:
    if explicit:
        return [max(w, 0.0) for w in explicit if w > 0]
    n = max(panels, 1)
    gaps_total = (wall_gap if wall_left else 0.0) + (wall_gap if wall_right else 0.0) + gap * max(n - 1, 0)
    glass_total = max(length_mm - gaps_total, 0.0)
    each = glass_total / n if n else 0.0
    return [each] * n


def _handrail_connectors(length_mm: float, max_mm: float) -> int:
    """180° joins = max(0, ceil(length / bar) − 1). Handrail only — never bottom rail."""
    if length_mm <= 0 or max_mm <= 0:
        return 0
    pieces = max(int(math.ceil(length_mm / max_mm)), 1)
    return max(pieces - 1, 0)


def handrail_bar_length_mm(cfg: Mapping[str, Any] | None) -> float:
    """Standard bar length for 180° connectors. Default 16 ft; user may pick 12 ft."""
    cfg = cfg or {}
    explicit = _f(cfg.get("handrailMaxMm"), 0.0)
    if explicit > 0:
        return explicit
    ft = _f(cfg.get("handrailBarLengthFt") or cfg.get("barLengthFt") or cfg.get("standardBarFt"), 0.0)
    if ft <= 0:
        ft = DEFAULT_HANDRAIL_BAR_FT
    if abs(ft - 12.0) < 0.05:
        return FT_12_MM
    if abs(ft - 16.0) < 0.05:
        return FT_16_MM
    return max(ft, 0.01) * MM_PER_FT


def handrail_bar_length_ft(cfg: Mapping[str, Any] | None) -> float:
    mm = handrail_bar_length_mm(cfg)
    return round(mm / MM_PER_FT, 4) if mm else DEFAULT_HANDRAIL_BAR_FT


def continuous_rail_anchor_spacing_mm(cfg: Mapping[str, Any] | None) -> float:
    """User-selectable 1 ft or 2 ft spacing along the bottom continuous rail."""
    cfg = cfg or {}
    explicit = _f(cfg.get("anchorSpacingMm"), 0.0)
    if explicit > 0:
        return explicit
    ft = _f(cfg.get("anchorSpacingFt") or cfg.get("anchorsEveryFt"), 0.0)
    if ft <= 0:
        ft = DEFAULT_ANCHOR_SPACING_FT
    if abs(ft - 1.0) < 0.05:
        return MM_PER_FT
    if abs(ft - 2.0) < 0.05:
        return 2.0 * MM_PER_FT
    return max(ft, 0.01) * MM_PER_FT


def continuous_rail_anchor_count(length_mm: float, spacing_mm: float) -> int:
    """Anchors along a continuous bottom rail.

    First/last inset 100 mm from each end; remaining at ``spacing_mm`` (1 or 2 ft).
    Count = 1 + floor((L − 200) / spacingMm), min 2 when L > 200 mm.
    """
    L = float(length_mm or 0.0)
    sp = float(spacing_mm or (2.0 * MM_PER_FT))
    if L <= 0 or sp <= 0:
        return 0
    usable = L - (2.0 * ANCHOR_INSET_MM)
    if usable <= 0:
        return 1 if L > ANCHOR_INSET_MM else 0
    n = 1 + int(math.floor(usable / sp))
    if L > (2.0 * ANCHOR_INSET_MM):
        return max(2, n)
    return max(1, n)


def _measurement_basis(cfg: Mapping[str, Any], *, default: str = "sloping_rft") -> str:
    raw = str(cfg.get("measurementBasis") or cfg.get("saleBasis") or "").strip().lower()
    if not raw:
        # saleUnit alone → horizontal for flat runs when default is horizontal
        su = str(cfg.get("saleUnit") or "").strip().lower()
        if su == "rmt":
            return "horizontal_rmt" if "horizontal" in default else "sloping_rmt"
        if su == "rft":
            return "horizontal_rft" if "horizontal" in default else "sloping_rft"
        return default
    aliases = {
        "rft": default if "rft" in default else "sloping_rft",
        "rmt": default if "rmt" in default else "sloping_rmt",
        "horizontal rft": "horizontal_rft", "horizontal_rft": "horizontal_rft", "hrft": "horizontal_rft",
        "sloping rft": "sloping_rft", "sloping_rft": "sloping_rft", "srft": "sloping_rft",
        "horizontal rmt": "horizontal_rmt", "horizontal_rmt": "horizontal_rmt", "hrmt": "horizontal_rmt",
        "sloping rmt": "sloping_rmt", "sloping_rmt": "sloping_rmt", "srmt": "sloping_rmt",
    }
    return aliases.get(raw, raw if raw in (
        "horizontal_rft", "sloping_rft", "horizontal_rmt", "sloping_rmt",
    ) else default)


def _zero_wastage_nest(panels: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Normal railing path: purchased = net, nesting skipped, wastage 0%."""
    net_sqmm = sum(_f(p.get("netGlassAreaSqMm")) for p in panels)
    net_sqft = net_sqmm / SQMM_PER_SQFT if net_sqmm else 0.0
    return {
        "method": "no_wastage",
        "nestingAvailable": False,
        "nestingSkipped": True,
        "netGlassAreaSqMm": round(net_sqmm, 2),
        "netGlassAreaSqFt": round(net_sqft, 4),
        "netGlassAreaSqM": round(net_sqmm / SQMM_PER_SQM, 6) if net_sqmm else 0.0,
        "purchasedGlassAreaSqMm": round(net_sqmm, 2),
        "purchasedGlassAreaSqFt": round(net_sqft, 4),
        "purchasedGlassAreaSqM": round(net_sqmm / SQMM_PER_SQM, 6) if net_sqmm else 0.0,
        "wastageAreaSqMm": 0.0,
        "wastageAreaSqFt": 0.0,
        "wastagePercent": 0.0,
        "sheetsNeeded": 0,
        "sheetWidthMm": None,
        "sheetHeightMm": None,
        "nesting": {
            "algorithm": "skipped",
            "note": "Normal (non-stair) railing — wastage disabled; purchased = net glass area.",
        },
    }


def _span_overrides(cfg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Optional per-span config for L/U/polyline: panels, blocks, length, height."""
    raw = cfg.get("spans") or cfg.get("spanConfigs") or cfg.get("segmentPanels")
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict[str, Any]] = []
    for s in raw:
        if isinstance(s, Mapping):
            out.append(dict(s))
        elif isinstance(s, (int, float)):
            out.append({"panels": int(s)})
        else:
            out.append({})
    return out


def compute_stair_geometry(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Stair run geometry + floor-height mismatch flag.

    Inputs: riser, tread, optional steps, optional floor height.
    If steps omitted but riser + floor height given → derive steps from floor/riser.
    """
    riser = _f(cfg.get("stairRiseMm") or cfg.get("riserMm") or cfg.get("riser"), 150.0)
    tread = _f(cfg.get("stairRunMm") or cfg.get("treadMm") or cfg.get("tread"), 250.0)
    if riser <= 0:
        riser = 150.0
    if tread <= 0:
        tread = 250.0

    floor_h = _f(
        cfg.get("floorHeightMm") or cfg.get("stairTotalRiseMm") or cfg.get("floorHeight"),
        0.0,
    )
    if floor_h <= 0 and cfg.get("floorHeightM") not in (None, ""):
        floor_h = _f(cfg.get("floorHeightM")) * MM_PER_M
    if floor_h <= 0 and cfg.get("floorHeightFt") not in (None, ""):
        floor_h = _f(cfg.get("floorHeightFt")) * MM_PER_FT

    steps_in = cfg.get("stairSteps")
    if steps_in in (None, "") and cfg.get("steps") not in (None, ""):
        steps_in = cfg.get("steps")
    steps = _i(steps_in, 0)
    steps_derived = False
    if steps <= 0:
        if floor_h > 0 and riser > 0:
            steps = max(int(round(floor_h / riser)), 1)
            steps_derived = True
        else:
            steps = 12

    stair_angle_rad = math.atan(riser / tread)
    stair_angle_deg = stair_angle_rad * 180.0 / math.pi
    step_slope = math.hypot(riser, tread)
    total_rise = steps * riser
    total_run = steps * tread
    total_slope = steps * step_slope
    rise_mismatch = False
    rise_delta = 0.0
    if floor_h > 0:
        rise_delta = total_rise - floor_h
        rise_mismatch = abs(rise_delta) > FLOOR_RISE_TOL_MM

    return {
        "steps": steps,
        "stepsDerived": steps_derived,
        "riserMm": round(riser, 3),
        "treadMm": round(tread, 3),
        "floorHeightMm": round(floor_h, 3) if floor_h > 0 else None,
        "stairAngleDeg": round(stair_angle_deg, 4),
        "stairAngleRad": stair_angle_rad,
        "complementaryAngleDeg": round(90.0 - stair_angle_deg, 4),
        "stepSlopeLengthMm": round(step_slope, 3),
        "totalRiseMm": round(total_rise, 3),
        "totalHorizontalRunMm": round(total_run, 3),
        "totalSlopeLengthMm": round(total_slope, 3),
        "calculatedRiseMm": round(total_rise, 3),
        "riseMismatch": rise_mismatch,
        "riseDeltaMm": round(rise_delta, 3),
        "riseMismatchMessage": (
            f"Calculated rise {total_rise:.1f} mm ≠ floor height {floor_h:.1f} mm "
            f"(Δ {rise_delta:+.1f} mm)"
            if rise_mismatch else None
        ),
    }


def compute_stair_glass_panels(
    cfg: Mapping[str, Any],
    geo: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Per-panel trapezoid / parallelogram glass along the stair horizontal run.

    Glass inset 100 mm from both edges; 12 mm gaps between panels.
    When top/bottom follow the slope at constant vertical glass height, net area =
    horizontalPanelWidth × glassVerticalHeight (NOT × sloping length).
    """
    geo = geo or compute_stair_geometry(cfg)
    total_run = _f(geo.get("totalHorizontalRunMm"))
    angle = _f(geo.get("stairAngleDeg"))
    comp = _f(geo.get("complementaryAngleDeg"), 90.0 - angle)
    glass_h = _f(cfg.get("glassHeightMm") or cfg.get("heightMm"), 0.0)
    if glass_h <= 0:
        glass_h = _height_mm(cfg) or 900.0
    mount = str(cfg.get("stairMountType") or cfg.get("mountType") or "side").lower()
    overlap = 0.0 if "step" in mount else clamp_beam_overlap_mm(cfg.get("beamOverlapMm"))
    gap = _f(cfg.get("gapMm"), DEFAULT_GLASS_GAP_MM)
    edge = _f(cfg.get("glassEdgeInsetMm"), GLASS_EDGE_INSET_MM)
    edge = min(edge, total_run / 2.0) if total_run > 0 else edge
    n = _i(cfg.get("panels") or cfg.get("glassPanels"), 0)
    if n <= 0:
        from WEOS.factory.railing_runs import auto_panel_count, DEFAULT_MAX_GLASS_MM

        n = auto_panel_count(
            total_run,
            max_mm=_f(cfg.get("maxGlassMm"), DEFAULT_MAX_GLASS_MM) or DEFAULT_MAX_GLASS_MM,
            gap=gap,
            edge=edge,
        )
    n = max(n, 1)
    usable = max(total_run - 2.0 * edge, 0.0)
    gaps_total = gap * max(n - 1, 0)
    glass_total = max(usable - gaps_total, 0.0)
    each_h = glass_total / n if n else 0.0

    # Optional landing rectangle after the slope (horizontal).
    landing = _f(cfg.get("stairLandingMm") or cfg.get("landingMm"), 0.0)
    landing_panels = max(_i(cfg.get("landingPanels"), 1 if landing > 0 else 0), 0)

    panels: list[dict[str, Any]] = []
    cursor = edge
    for i in range(n):
        start = cursor
        end = start + each_h
        # Constant vertical height + slope-parallel cuts → parallelogram.
        left_h = right_h = glass_h + overlap
        net_sqmm = ((left_h + right_h) / 2.0) * each_h
        panels.append({
            "index": i + 1,
            "kind": "slope",
            "panelStartHorizontalPosition": round(start, 2),
            "panelEndHorizontalPosition": round(end, 2),
            "panelWidthHorizontal": round(each_h, 2),
            "panelSlopeLengthMm": round(each_h / max(math.cos(math.radians(angle)), 1e-9), 2),
            "visibleGlassHeightMm": round(glass_h, 2),
            "beamOverlapMm": round(overlap, 2),
            "cutGlassHeightMm": round(left_h, 2),
            "leftGlassHeight": round(left_h, 2),
            "rightGlassHeight": round(right_h, 2),
            "bottomCutAngle": round(angle, 4),
            "topCutAngle": round(angle, 4),
            "bottomCutAngleVsHorizontal": round(angle, 4),
            "topCutAngleVsHorizontal": round(angle, 4),
            "bottomCutAngleVsVertical": round(comp, 4),
            "topCutAngleVsVertical": round(comp, 4),
            "netGlassAreaSqMm": round(net_sqmm, 2),
            "netGlassAreaSqFt": round(net_sqmm / SQMM_PER_SQFT, 4),
            "netGlassAreaSqM": round(net_sqmm / SQMM_PER_SQM, 6),
            "bboxWidthMm": round(each_h, 2),
            "bboxHeightMm": round(max(left_h, right_h) + abs(each_h * math.tan(math.radians(angle))), 2),
        })
        cursor = end + gap

    if landing > 0 and landing_panels > 0:
        land_gap = gap * max(landing_panels - 1, 0)
        land_each = max(landing - land_gap, 0.0) / landing_panels
        lx = total_run + edge  # start after slope run (visual offset)
        for j in range(landing_panels):
            start = lx + j * (land_each + gap)
            end = start + land_each
            net_sqmm = glass_h * land_each
            panels.append({
                "index": n + j + 1,
                "kind": "landing",
                "panelStartHorizontalPosition": round(start, 2),
                "panelEndHorizontalPosition": round(end, 2),
                "panelWidthHorizontal": round(land_each, 2),
                "panelSlopeLengthMm": round(land_each, 2),
                "visibleGlassHeightMm": round(glass_h, 2),
                "beamOverlapMm": 0.0,
                "cutGlassHeightMm": round(glass_h, 2),
                "leftGlassHeight": round(glass_h, 2),
                "rightGlassHeight": round(glass_h, 2),
                "bottomCutAngle": 0.0,
                "topCutAngle": 0.0,
                "bottomCutAngleVsHorizontal": 0.0,
                "topCutAngleVsHorizontal": 0.0,
                "bottomCutAngleVsVertical": 90.0,
                "topCutAngleVsVertical": 90.0,
                "netGlassAreaSqMm": round(net_sqmm, 2),
                "netGlassAreaSqFt": round(net_sqmm / SQMM_PER_SQFT, 4),
                "netGlassAreaSqM": round(net_sqmm / SQMM_PER_SQM, 6),
                "bboxWidthMm": round(land_each, 2),
                "bboxHeightMm": round(glass_h, 2),
            })
    return panels


def _uniform_stair_glass_heights(panels):
    slopes = [p for p in panels if p.get("kind") == "slope"]
    if not slopes:
        return {}
    out = {}
    for key in ("visibleGlassHeightMm", "cutGlassHeightMm"):
        values = {p.get(key) for p in slopes}
        out[key] = next(iter(values)) if len(values) == 1 else None
    return out


def nest_railing_glass(
    panels: list[Mapping[str, Any]],
    *,
    sheet_w: float,
    sheet_h: float,
    estimated_wastage_pct: float | None = None,
    gap_mm: float = 5.0,
) -> dict[str, Any]:
    """Level-2 sheet nesting; Level-1 % fallback when nesting unavailable.

    wastagePercent = ((purchased − net) / net) × 100  (relative to net glass).
    """
    net_sqmm = sum(_f(p.get("netGlassAreaSqMm")) for p in panels)
    net_sqft = net_sqmm / SQMM_PER_SQFT if net_sqmm else 0.0

    pieces = []
    slope_groups = {}
    for p in panels:
        w = _f(p.get("bboxWidthMm") or p.get("panelWidthHorizontal"))
        h = _f(p.get("bboxHeightMm") or max(_f(p.get("leftGlassHeight")), _f(p.get("rightGlassHeight"))))
        if w > 0 and h > 0:
            angle = _f(p.get("bottomCutAngleVsHorizontal", p.get("bottomCutAngle")))
            left, right = _f(p.get("leftGlassHeight")), _f(p.get("rightGlassHeight"))
            top = _f(p.get("topCutAngleVsHorizontal", p.get("topCutAngle")), angle)
            is_parallel = (p.get("kind") == "slope" and 0 < abs(angle) < 89 and
                           abs(top - angle) < 1e-8 and left > 0 and left == right)
            if is_parallel:
                rise = abs(w * math.tan(math.radians(angle)))
                # Include the whole physical pane, including its sloped rise.
                h = max(h, left + rise)
            piece = {"widthMm": w, "heightMm": h, "label": f"G{p.get('index', '?')}", "qty": 1}
            pieces.append(piece)
            if is_parallel:
                slope_groups.setdefault((w, left, angle, h), []).append(piece)

    paired = list(pieces)
    pair_details = []
    for (w, edge, angle, h), group in slope_groups.items():
        # Same-profile panes can share an envelope. To keep the requested gap
        # perpendicular to the sloping cut, shift vertically by gap/cos(angle).
        offset = edge + max(gap_mm, 0.) / math.cos(math.radians(angle))
        if h + offset >= 2 * h:
            continue
        for i in range(0, len(group) - 1, 2):
            first, second = group[i:i+2]
            label = first["label"] + " + " + second["label"]
            pair_details.append({"label": label, "paneLabels": [first["label"], second["label"]],
                                 "verticalOffsetMm": offset, "angleDeg": angle,
                                 "widthMm": w, "heightMm": h + offset})
            paired.remove(first)
            paired.remove(second)
            paired.append({"widthMm": w, "heightMm": h + offset, "label": label, "qty": 1})

    nesting: dict[str, Any] | None = None
    nesting_ok = False
    sheets_needed = 0
    purchased_sqmm = 0.0
    method = "estimated_pct"

    if pieces and sheet_w > 0 and sheet_h > 0:
        try:
            from WEOS.factory.optimize_engine import GlassPiece, nest_glass_shelf

            candidates: list[dict[str, Any]] = []
            layouts = [(pieces, [])]
            if pair_details:
                layouts.append((paired, pair_details))
            for layout, pairs in layouts:
                gp = [GlassPiece(width_mm=x["widthMm"], height_mm=x["heightMm"],
                                 label=x["label"], qty=1) for x in layout]
                for sw, sh in ((sheet_w, sheet_h), (sheet_h, sheet_w)):
                    try:
                        candidate = nest_glass_shelf(gp, sheet_w=sw, sheet_h=sh, gap_mm=gap_mm, allow_rotate=True)
                        if pairs:
                            candidate["pairedPaneEnvelopes"] = pairs
                            candidate["pieceCount"] = len(pieces)
                        candidates.append(candidate)
                    except ValueError:
                        continue
            if candidates:
                best = min(
                    candidates,
                    key=lambda c: (_f(c.get("totalSheetAreaMm2"), 1e18), bool(c.get("pairedPaneEnvelopes"))),
                )
                nesting = best
                nesting_ok = True
                method = "sheet_nesting"
                sheets_needed = _i(best.get("sheetsNeeded"), 0)
                purchased_sqmm = _f(best.get("totalSheetAreaMm2"))
        except Exception as exc:
            nesting = {"error": str(exc), "algorithm": "unavailable"}

    if not nesting_ok:
        pct = _f(estimated_wastage_pct, 10.0) if estimated_wastage_pct is not None else 10.0
        purchased_sqmm = net_sqmm * (1.0 + pct / 100.0) if net_sqmm else 0.0
        method = "estimated_pct"
        nesting = {
            "algorithm": "estimated_pct",
            "estimatedWastagePercent": pct,
            "note": "Sheet nesting unavailable or panels do not fit — using configurable % wastage only.",
        }

    purchased_sqft = purchased_sqmm / SQMM_PER_SQFT if purchased_sqmm else 0.0
    unused_sqmm = max(purchased_sqmm - net_sqmm, 0.0)
    wastage_pct = ((purchased_sqmm - net_sqmm) / net_sqmm * 100.0) if net_sqmm > 0 else 0.0

    return {
        "method": method,
        "nestingAvailable": nesting_ok,
        "netGlassAreaSqMm": round(net_sqmm, 2),
        "netGlassAreaSqFt": round(net_sqft, 4),
        "netGlassAreaSqM": round(net_sqmm / SQMM_PER_SQM, 6) if net_sqmm else 0.0,
        "purchasedGlassAreaSqMm": round(purchased_sqmm, 2),
        "purchasedGlassAreaSqFt": round(purchased_sqft, 4),
        "purchasedGlassAreaSqM": round(purchased_sqmm / SQMM_PER_SQM, 6) if purchased_sqmm else 0.0,
        "wastageAreaSqMm": round(unused_sqmm, 2),
        "wastageAreaSqFt": round(unused_sqmm / SQMM_PER_SQFT, 4) if unused_sqmm else 0.0,
        "wastagePercent": round(wastage_pct, 3),
        "sheetsNeeded": sheets_needed,
        "sheetWidthMm": sheet_w,
        "sheetHeightMm": sheet_h,
        "nesting": nesting,
    }


def compute_railing_cost_cascade(
    *,
    net_glass_sqft: float,
    purchased_glass_sqft: float,
    glass_rate: float,
    hardware_cost: float,
    profile_cost: float,
    installation: float,
    transport: float,
    other_cost: float,
    overhead_pct: float,
    markup_pct: float,
    commercial_rft: float,
    commercial_rmt: float,
) -> dict[str, Any]:
    """Full internal cost cascade — wastage is explicit, not hidden in the rate."""
    glass_material = purchased_glass_sqft * glass_rate
    direct = glass_material + hardware_cost + profile_cost + installation + transport + other_cost
    overhead = direct * (overhead_pct / 100.0)
    before_profit = direct + overhead
    selling = before_profit * (1.0 + markup_pct / 100.0)
    profit = selling - before_profit

    def _per(length: float, amount: float) -> float:
        return round(amount / length, 4) if length > 0 else 0.0

    return {
        "netGlassAreaSqFt": round(net_glass_sqft, 4),
        "purchasedGlassAreaSqFt": round(purchased_glass_sqft, 4),
        "wastageAreaSqFt": round(max(purchased_glass_sqft - net_glass_sqft, 0.0), 4),
        "glassMaterialCost": round(glass_material, 2),
        "hardwareCost": round(hardware_cost, 2),
        "profileCost": round(profile_cost, 2),
        "installationCost": round(installation, 2),
        "transportCost": round(transport, 2),
        "otherCost": round(other_cost, 2),
        "directCost": round(direct, 2),
        "overheadPercent": overhead_pct,
        "overheadCost": round(overhead, 2),
        "totalBeforeProfit": round(before_profit, 2),
        "markupPercent": markup_pct,
        "profitAmount": round(profit, 2),
        "sellingPrice": round(selling, 2),
        "costPerRFTBeforeProfit": _per(commercial_rft, before_profit),
        "costPerRMTBeforeProfit": _per(commercial_rmt, before_profit),
        "sellingRatePerRFT": _per(commercial_rft, selling),
        "sellingRatePerRMT": _per(commercial_rmt, selling),
        "commercialRailingLengthRFT": round(commercial_rft, 4),
        "commercialRailingLengthRMT": round(commercial_rmt, 4),
    }


def compute_railing(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Compute quantities, BOM, per-RFT/RMT rate, and geometry for any shape."""
    cfg = dict(cfg or {})
    explicit_fittings = _explicit_railing_fitting_config(cfg)
    shape = _shape(cfg)
    height_mm = _height_mm(cfg)
    glass_height_mm = _f(cfg.get("glassHeightMm"), height_mm)
    if glass_height_mm <= 0:
        glass_height_mm = height_mm

    from WEOS.factory.railing_runs import (
        build_stair_flights,
        normalize_railing_runs,
        segments_from_runs,
    )

    resolved_runs: list[dict[str, Any]] = []
    if isinstance(cfg.get("runs") or cfg.get("flights"), (list, tuple)):
        resolved_runs = normalize_railing_runs(cfg, stairs=(shape == "staircase"))
        cfg["_resolvedRuns"] = resolved_runs
        if resolved_runs and shape != "staircase" and len(resolved_runs) >= 1:
            if len(resolved_runs) > 1:
                shape = "polyline"
                cfg = {
                    **cfg,
                    "shape": "polyline",
                    "segments": segments_from_runs(resolved_runs),
                    "spans": [
                        {
                            "panels": r.get("panels"),
                            "lengthMm": r.get("lengthMm"),
                            "label": r.get("label"),
                        }
                        for r in resolved_runs
                    ],
                }
            else:
                one = resolved_runs[0]
                if _f(one.get("lengthMm")) > 0 and _f(cfg.get("lengthMm")) <= 0:
                    cfg = {**cfg, "lengthMm": one.get("lengthMm")}
                if _i(one.get("panels")) > 0:
                    cfg = {**cfg, "panels": one.get("panels")}
                if _f(one.get("glassHeightMm")) > 0 and height_mm <= 0:
                    height_mm = _f(one.get("glassHeightMm"))
                    glass_height_mm = height_mm

    stair_geo: dict[str, Any] | None = None
    stair_panels: list[dict[str, Any]] = []
    flight_segs: list[dict[str, Any]] = []
    if shape == "staircase":
        if glass_height_mm <= 0:
            glass_height_mm = 900.0
        if height_mm <= 0:
            height_mm = glass_height_mm
        if resolved_runs:
            stair_geo, stair_panels, flight_segs = build_stair_flights(
                {
                    **cfg,
                    "glassHeightMm": glass_height_mm,
                    "heightMm": height_mm if height_mm > 0 else glass_height_mm,
                },
                resolved_runs,
            )
            cfg = {
                **cfg,
                "stairSteps": stair_geo["steps"],
                "stairRiseMm": stair_geo["riserMm"],
                "stairRunMm": stair_geo["treadMm"],
                "glassHeightMm": glass_height_mm,
                "heightMm": height_mm if height_mm > 0 else glass_height_mm,
            }
        else:
            stair_geo = compute_stair_geometry(cfg)
            cfg = {
                **cfg,
                "stairSteps": stair_geo["steps"],
                "stairRiseMm": stair_geo["riserMm"],
                "stairRunMm": stair_geo["treadMm"],
                "glassHeightMm": glass_height_mm,
                "heightMm": height_mm if height_mm > 0 else glass_height_mm,
            }
            stair_panels = compute_stair_glass_panels(cfg, stair_geo)

    segments = _preset_segments(shape, cfg)
    if shape == "staircase" and flight_segs:
        segments = flight_segs
    total_length_mm = sum(_f(s.get("lengthMm")) for s in segments)
    if shape == "arch":
        span = _f(segments[0].get("lengthMm")) if segments else _length_mm(cfg)
        rise = _f(cfg.get("archRiseMm"), span * 0.35 if span else 1000.0)
        if rise > 0 and span > 0:
            r = (rise / 2.0) + (span ** 2) / (8.0 * rise)
            theta = 2.0 * math.asin(min(1.0, (span / 2.0) / max(r, 1e-6)))
            total_length_mm = r * theta
            segments = [{"lengthMm": total_length_mm, "turnDeg": 0, "kind": "arch",
                         "spanMm": span, "riseMm": rise, "radiusMm": r}]

    gap = _f(cfg.get("gapMm"), DEFAULT_GLASS_GAP_MM)
    wall_gap = _f(cfg.get("wallGapMm"), DEFAULT_GLASS_GAP_MM)
    wall_start = bool(cfg.get("wallStart", cfg.get("wallLeft", True)))
    wall_end = bool(cfg.get("wallEnd", cfg.get("wallRight", True)))
    # Flat runs default to horizontal RFT; stairs keep sloping RFT.
    basis_default = "sloping_rft" if shape == "staircase" else "horizontal_rft"
    basis = _measurement_basis(cfg, default=basis_default)
    sale_unit = "rmt" if basis.endswith("rmt") else "rft"
    if str(cfg.get("saleUnit") or "").lower() in ("rft", "rmt") and not cfg.get("measurementBasis"):
        sale_unit = str(cfg.get("saleUnit")).lower()

    from WEOS.factory.railing_materials import (
        bom_stock_weight_kg, rates_from_selections, resolve_selections, stock_anchor_spacing_mm,
        stock_amount_per_bom_unit,
    )

    # An explicit system from the new designer is authoritative. Old snapshots
    # still use their existing bottomKind/installComponents fields.
    support = str(cfg.get("supportSystem") or "").strip().lower()
    if shape != "staircase" and support in {"block", "bracket", "continuous"}:
        cfg["bottomKind"] = "ss_pillar" if support == "bracket" else support

    # Gallery selections → rates (UI may still override rates explicitly)
    material_selections = cfg.get("materialSelections") or cfg.get("materials") or {}
    gallery_meta: dict[str, dict[str, Any]] = {}
    gallery_rates: dict[str, float] = {}
    try:
        stock_rail_unit = "rft" if shape != "staircase" and str(cfg.get("bottomKind") or "").lower() == "continuous" else sale_unit
        gallery_rates = rates_from_selections(
            material_selections if isinstance(material_selections, Mapping) else {},
            rail_unit=stock_rail_unit,
        )
        gallery_meta = resolve_selections(material_selections if isinstance(material_selections, Mapping) else {})
    except Exception:
        gallery_rates = {}
        gallery_meta = {}

    rates = dict(gallery_rates)
    explicit_quote_fittings = bool(support or "fittingQuantities" in cfg)
    for k, v in dict(cfg.get("rates") or {}).items():
        # Explicit UI rates win when non-zero; zeros do not wipe gallery SKUs
        if v in (None, ""):
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv != 0.0 or k not in rates or (explicit_quote_fittings and k in {"endCapPerPc", "modularBendPerPc", "connector90PerPc", "connector180PerPc", "wallConnectorPerPc", "anchorPerPc"}):
            rates[k] = fv
    quote_overrides = cfg.get("quoteRateOverrides")
    if not isinstance(quote_overrides, Mapping):
        quote_overrides = {}

    def line_quote_rate(key: str, unit: str, fallback: float) -> float:
        allowed = (
            {"sqft"} if key == "glass" else {"rft", "rmt"} if key in
            {"bottomRail", "handrail", "epdmHandrail", "epdmBottom"} else {"pc"} if key in
            {"blocks", "studs", "anchors", "modularBend", "connector180", "endCap", "wallConnector"} else set()
        )
        row = quote_overrides.get(key)
        if not isinstance(row, Mapping):
            return fallback
        given = str(row.get("unit") or "").lower()
        target = str(unit or "").lower()
        amount = _f(row.get("rate"), 0.0)
        if given not in allowed or target not in allowed or not 0 < amount <= 100_000_000:
            return fallback
        if given == target:
            return amount
        normalized = stock_amount_per_bom_unit(amount, given, target)
        return float(normalized) if normalized is not None else fallback

    r_glass = line_quote_rate("glass", "sqft", _f(rates.get("glassPerSqft") or cfg.get("glassRatePerSqft"), 200.0))
    r_block = _f(rates.get("blockPerPc"), 100.0)
    new_continuous = support == "continuous" and shape != "staircase"
    r_anchor = _f(rates.get("anchorPerPc"), 40.0 if new_continuous else 50.0)
    r_brail = _f(rates.get("bottomRailPerUnit") or cfg.get("profileCostPerUnit"))
    w_brail = _f(rates.get("bottomRailWeightPerUnit"))
    r_hrail = _f(rates.get("handrailPerUnit"))
    w_hrail = _f(rates.get("handrailWeightPerUnit"))
    r_epdm_hr = _f(rates.get("epdmHandrailPerUnit") or rates.get("epdmPerUnit"), 0.0)
    r_epdm_br = _f(rates.get("epdmBottomPerUnit") or rates.get("epdmPerUnit"), 0.0)
    r_wall = _f(rates.get("wallConnectorPerPc"))
    r_bend = _f(rates.get("connector90PerPc"), _f(rates.get("modularBendPerPc"), _f(rates.get("bendPerPc"), 0.0)))
    r_conn180 = _f(rates.get("connector180PerPc"), 0.0)
    r_endcap = _f(rates.get("endCapPerPc"), 0.0)
    r_stud = _f(rates.get("studPerPc"), 0.0)

    # Install components — UI multi-select of what is being installed.
    # Stairs never use a bottom rail option; continuous bottom-rail-only hides pillars.
    install = cfg.get("installComponents") if isinstance(cfg.get("installComponents"), Mapping) else {}
    if not install:
        install = {
            "bottomRail": shape != "staircase",
            "block": True,
            "ssPillar": False,
            "handrail": bool(cfg.get("handrail", shape != "straight")),
            "glass": True,
        }
    want_bottom = bool(install.get("bottomRail", shape != "staircase")) and shape != "staircase"
    want_block = bool(install.get("block", False))
    want_ss = bool(install.get("ssPillar", False) or install.get("ss_pillar", False))
    want_studs = bool(install.get("studs", False) or install.get("stud", False))
    want_pillars = want_block or want_ss
    want_handrail = bool(install.get("handrail", cfg.get("handrail", shape != "straight")))
    want_glass = bool(install.get("glass", True))
    # Exactly one bottom system on normal railings: continuous | block | ss_pillar | studs
    bottom_kind = normalize_bottom_kind(cfg.get("bottomKind"))
    if shape != "staircase":
        if bottom_kind not in ("continuous", "block", "ss_pillar", "studs"):
            if want_studs:
                bottom_kind = "studs"
            elif want_ss:
                bottom_kind = "ss_pillar"
            elif want_block:
                bottom_kind = "block"
            elif want_bottom or cfg.get("continuousRail"):
                bottom_kind = "continuous"
            else:
                bottom_kind = "block"
        want_bottom = bottom_kind == "continuous"
        want_block = bottom_kind == "block"
        want_ss = bottom_kind == "ss_pillar"
        want_studs = bottom_kind == "studs"
        want_pillars = want_block or want_ss
        cfg["bottomKind"] = bottom_kind
        # Continuous rail: no pillars / blocks / studs / brackets — only rail + handrail + glass + end/wall joins.
        if bottom_kind == "continuous":
            want_bottom = True
            want_block = False
            want_ss = False
            want_studs = False
            want_pillars = False
            cfg["blocksPerGlass"] = 0
            cfg["continuousRail"] = True
    if want_ss and not want_block:
        cfg["pillarType"] = "ss"
    elif want_block and not str(cfg.get("pillarType") or "").lower().startswith("ss"):
        cfg["pillarType"] = cfg.get("pillarType") or "block"

    panels_cfg = max(_i(cfg.get("panels") or cfg.get("glassPanels"), 1), 1)
    blocks_per_glass = max(_i(cfg.get("blocksPerGlass"), 2 if want_pillars else 0), 0)
    extra_wide = max(_i(cfg.get("extraBlocksAbove4Ft"), 0), 0)
    if not want_pillars or bottom_kind == "continuous":
        blocks_per_glass = 0
    if want_studs:
        blocks_per_glass = 0
        want_pillars = False
        want_bottom = False
    pillar_edge = _f(cfg.get("pillarEdgeMm"), PILLAR_EDGE_MM)
    handrail_on = want_handrail
    new_handrail_options = support in {"block", "bracket", "continuous"} or "handrailEnds" in cfg
    handrail_stock = _f(cfg.get("handrailStockLengthMm"), _f((gallery_meta.get("handrail") or {}).get("stockLengthMm")))
    handrail_max = handrail_stock if new_handrail_options and handrail_stock > 0 and math.isfinite(handrail_stock) else (
        DEFAULT_HANDRAIL_BAR_FT * MM_PER_FT if new_handrail_options else handrail_bar_length_mm(cfg))
    cfg["handrailMaxMm"] = handrail_max
    cfg["handrailBarLengthFt"] = handrail_bar_length_ft(cfg)
    continuous_rail = bool(cfg.get("continuousRail", blocks_per_glass == 0 or (want_bottom and not want_pillars)))
    if shape != "staircase":
        continuous_rail = want_bottom and not want_studs
    span_cfgs = _span_overrides(cfg)

    # Color system: global color applied to whole railing, or per-component overrides.
    color_mode = str(cfg.get("colorMode") or "global").lower()
    system_color = str(cfg.get("systemColor") or cfg.get("colour") or cfg.get("color") or "").strip()
    component_colors = cfg.get("componentColors") if isinstance(cfg.get("componentColors"), Mapping) else {}
    glass_type = str(cfg.get("glassType") or cfg.get("glassColour") or cfg.get("glassColor") or "clear")
    glass_brand = str(cfg.get("glassBrand") or "")
    hardware_brand = str(cfg.get("hardwareBrand") or cfg.get("brand") or "")
    glass_thickness = _f(cfg.get("glassThicknessMm"), 12.0)

    # ── per-segment glass / pillars ─────────────────────────────────────────
    explicit = cfg.get("panelSizesMm")
    explicit_list = [max(_f(x), 0.0) for x in explicit] if isinstance(explicit, (list, tuple)) else None

    run_details: list[dict[str, Any]] = []
    all_panel_widths: list[float] = []
    pillar_count = 0
    pillar_positions_plan: list[dict[str, Any]] = []
    global_panel_index = 0

    if shape == "staircase" and stair_panels:
        if resolved_runs and len(resolved_runs) > 1:
            for i, run in enumerate(resolved_runs):
                fps = [p for p in stair_panels if _i(p.get("flight"), 1) == i + 1]
                widths = [_f(p.get("panelWidthHorizontal")) for p in fps]
                all_panel_widths.extend(widths)
                run_details.append({
                    "index": i,
                    "lengthMm": int(round(_f(run.get("slopeLengthMm") or run.get("lengthMm")))),
                    "turnDeg": _f(run.get("signedTurnDeg")),
                    "kind": "staircase",
                    "label": run.get("label") or f"Floor {i + 1}",
                    "panelWidthsMm": [int(round(w)) for w in widths],
                    "pillarPositionsMm": [],
                    "wallStart": wall_start if i == 0 else False,
                    "wallEnd": wall_end if i == len(resolved_runs) - 1 else False,
                    "continuousRail": False,
                    "glassPanels": fps,
                    "panelStartIndex": (_i(fps[0].get("index"), 1) if fps else 1),
                    "horizontalMm": _f(run.get("horizontalMm")),
                    "floorHeightMm": _f(run.get("floorHeightMm")),
                    "steps": _i(run.get("steps")),
                    "riserMm": _f(run.get("riserMm")),
                    "treadMm": _f(run.get("treadMm")),
                    "glassHeightMm": _f(run.get("glassHeightMm"), glass_height_mm),
                })
        else:
            all_panel_widths = [_f(p.get("panelWidthHorizontal")) for p in stair_panels]
            L = total_length_mm
            run_details.append({
                "index": 0,
                "lengthMm": int(round(L)),
                "turnDeg": 0.0,
                "kind": "staircase",
                "panelWidthsMm": [int(round(w)) for w in all_panel_widths],
                "pillarPositionsMm": [],
                "wallStart": wall_start,
                "wallEnd": wall_end,
                "continuousRail": False,
                "glassPanels": stair_panels,
                "panelStartIndex": 1,
            })
    else:
        n_seg = len(segments)
        for si, seg in enumerate(segments):
            L = _f(seg.get("lengthMm"))
            # Per-span length override
            if si < len(span_cfgs) and _f(span_cfgs[si].get("lengthMm")) > 0:
                L = _f(span_cfgs[si].get("lengthMm"))
                seg = {**seg, "lengthMm": L}
            w_left = wall_start if si == 0 else False
            w_right = wall_end if si == n_seg - 1 else False
            span_ov = span_cfgs[si] if si < len(span_cfgs) else {}
            if n_seg == 1 and not span_ov:
                seg_panels = panels_cfg
                seg_explicit = explicit_list
                seg_blocks = blocks_per_glass
            else:
                # Prefer explicit per-span panels; else proportional share of total
                if span_ov.get("panels") not in (None, ""):
                    seg_panels = max(_i(span_ov.get("panels"), 1), 1)
                elif n_seg == 1:
                    seg_panels = panels_cfg
                else:
                    share = L / total_length_mm if total_length_mm else 0
                    seg_panels = max(1, int(round(panels_cfg * share))) if panels_cfg else 1
                seg_explicit = None
                if isinstance(span_ov.get("panelSizesMm"), (list, tuple)):
                    seg_explicit = [max(_f(x), 0.0) for x in span_ov["panelSizesMm"]]
                seg_blocks = (
                    max(_i(span_ov.get("blocksPerGlass"), blocks_per_glass), 0)
                    if span_ov.get("blocksPerGlass") not in (None, "")
                    else blocks_per_glass
                )
            widths = _panel_widths_for_run(
                L, panels=seg_panels, gap=gap, wall_gap=wall_gap,
                wall_left=w_left, wall_right=w_right, explicit=seg_explicit,
            )
            all_panel_widths.extend(widths)
            per_pane_blocks = [seg_blocks + (extra_wide if w > 4 * MM_PER_FT else 0)
                               if want_pillars and not want_studs and seg_blocks > 0 else 0 for w in widths]
            if any(per_pane_blocks):
                n_pillars = sum(per_pane_blocks)
            elif continuous_rail and seg_blocks == 0:
                n_pillars = 0
            else:
                n_pillars = max(_i(span_ov.get("pillarsPerSegment") or cfg.get("pillarsPerSegment"), 0), 0)
            if any(per_pane_blocks):
                cursor = wall_gap if w_left else 0.0
                positions = []
                for width, count in zip(widths, per_pane_blocks):
                    positions.extend(cursor + x for x in _pillar_positions_along(width, count, edge_mm=pillar_edge))
                    cursor += width + gap
            else:
                positions = _pillar_positions_along(L, n_pillars, edge_mm=pillar_edge)
            pillar_count += len(positions)
            for px in positions:
                pillar_positions_plan.append({"segment": si, "sMm": round(px, 1)})
            panel_start = global_panel_index + 1
            global_panel_index += len(widths)
            span_label = str(span_ov.get("label") or f"Span {chr(65 + si)}" if n_seg > 1 else "Span A")
            run_details.append({
                "index": si,
                "label": span_label,
                "lengthMm": int(round(L)),
                "turnDeg": _f(seg.get("turnDeg")),
                "kind": seg.get("kind") or "straight",
                "panelWidthsMm": [int(round(w)) for w in widths],
                "pillarPositionsMm": [int(round(p)) for p in positions],
                "blocksPerGlass": seg_blocks,
                "blockCountsPerPane": per_pane_blocks,
                "wallStart": w_left,
                "wallEnd": w_right,
                "continuousRail": n_pillars == 0,
                "panelStartIndex": panel_start,
                "panelEndIndex": global_panel_index,
            })
            # Keep segment list in sync for plan polyline / connectors
            if si < len(segments):
                segments[si] = {**segments[si], "lengthMm": L}
        # Recompute total length if spans overrode segment lengths
        total_length_mm = sum(_f(r.get("lengthMm")) for r in run_details) or total_length_mm

    panel_count = len(all_panel_widths)
    panel_widths_in = [round(w / MM_PER_IN, 2) for w in all_panel_widths]
    normal_studs = 0
    if shape != "staircase" and want_studs:
        studs_per_n = max(_i(cfg.get("studsPerGlass") or cfg.get("blocksPerGlass"), 2), 1)
        normal_studs = panel_count * studs_per_n
        if _i(cfg.get("studsPerGlass"), 0) <= 0:
            cfg["studsPerGlass"] = studs_per_n

    if shape == "staircase" and stair_panels:
        glass_area_sqmm = sum(_f(p.get("netGlassAreaSqMm")) for p in stair_panels)
        glass_h_for_area = glass_height_mm
    else:
        glass_h_for_area = glass_height_mm if glass_height_mm > 0 else height_mm
        glass_area_sqmm = sum(w * glass_h_for_area for w in all_panel_widths)
    glass_area_sqft = glass_area_sqmm / SQMM_PER_SQFT
    glass_area_sqm = glass_area_sqmm / SQMM_PER_SQM

    # ── corner / join hardware ──────────────────────────────────────────────
    # 90° (and other acute/right) corners → modular bend; 180° U-turn → 180° band.
    bend_count = sum(1 for s in segments[:-1] if 1.0 < abs(_f(s.get("turnDeg"))) < 170.0)
    turn_180 = sum(1 for s in segments[:-1] if abs(_f(s.get("turnDeg"))) >= 170.0)
    if shape == "arch":
        bend_count = 0
        turn_180 = 0

    connector_180 = turn_180
    if handrail_on:
        for s in segments:
            connector_180 += _handrail_connectors(_f(s.get("lengthMm")), handrail_max)

    end_caps = 0
    if handrail_on:
        if not wall_start:
            end_caps += 1
        if not wall_end:
            end_caps += 1

    wall_connectors = (1 if wall_start else 0) + (1 if wall_end else 0)

    # ── staircase studs ─────────────────────────────────────────────────────
    # Easy wizard: studsPerGlass × panel count (step: 2/3/4, side: 2/4/6/8).
    # Legacy fallback: every 3rd step → dual SS studs when studsPerGlass unset.
    stair_pillars = 0
    stair_studs = 0
    stair_stud_anchors = 0
    stud_stations: list[dict[str, Any]] = []
    stud_size = _i(cfg.get("studSizeMm"), 38)
    if stud_size not in (38, 50):
        stud_size = 38
    stair_mount = str(cfg.get("stairMountType") or cfg.get("mountType") or "side").lower()
    if "step" in stair_mount:
        stair_mount = "step"
    else:
        stair_mount = "side"
    studs_per_glass = _i(cfg.get("studsPerGlass"), 0)
    if shape == "staircase" and studs_per_glass <= 0:
        # Sensible defaults by mount if UI omitted the count
        studs_per_glass = 3 if stair_mount == "step" else 4
    if shape == "staircase" and stair_geo:
        steps = int(stair_geo["steps"])
        stair_pillars = steps // 3  # hardware rule: pillar/block every 3 steps
        panel_n = max(len(stair_panels) if stair_panels else panels_cfg, 1)
        if studs_per_glass > 0:
            stair_studs = panel_n * studs_per_glass
            stair_stud_anchors = stair_studs
            # Place stud stations evenly along the run (one group per glass)
            tread = _f(stair_geo["treadMm"])
            riser = _f(stair_geo["riserMm"])
            run_h = _f(stair_geo.get("totalHorizontalRunMm")) or (tread * steps)
            for i in range(panel_n):
                frac = (i + 0.5) / panel_n
                hx = run_h * frac
                stud_stations.append({
                    "panel": i + 1,
                    "step": max(1, int(round(hx / max(tread, 1e-6)))),
                    "horizontalMm": round(hx, 2),
                    "riseMm": round(riser * (hx / max(tread, 1e-6)), 2),
                    "studs": studs_per_glass,
                    "anchors": studs_per_glass,
                    "mount": stair_mount,
                    "studSizeMm": stud_size if stair_mount == "side" else None,
                    "edgeInsetMm": GLASS_EDGE_INSET_MM,
                })
        else:
            dual_stations = steps // 3
            stair_studs = dual_stations * 2
            stair_stud_anchors = stair_studs
            tread = _f(stair_geo["treadMm"])
            riser = _f(stair_geo["riserMm"])
            for n in range(3, steps + 1, 3):
                stud_stations.append({
                    "step": n,
                    "horizontalMm": round(tread * n, 2),
                    "riseMm": round(riser * n, 2),
                    "studs": 2,
                    "anchors": 2,
                    "edgeInsetMm": GLASS_EDGE_INSET_MM,
                })
        pillar_count = stair_pillars
        # Floor bands: 45/90/custom → modular; 180 → 180° band. Plus handrail bar joins.
        if resolved_runs and len(resolved_runs) > 1:
            bend_count = sum(
                1 for r in resolved_runs[:-1]
                if 1.0 < abs(_f(r.get("signedTurnDeg") or r.get("turnDeg"))) < 170.0
            )
            floor_180 = sum(
                1 for r in resolved_runs[:-1]
                if abs(_f(r.get("signedTurnDeg") or r.get("turnDeg"))) >= 170.0
            )
        else:
            bend_count = 0
            floor_180 = 0
        connector_180 = floor_180 + (_handrail_connectors(total_length_mm, handrail_max) if handrail_on else 0)
        # Stair bottom type: topiller (SS) or block — maps to pillarType
        sbt = str(cfg.get("stairBottomType") or "").lower()
        if sbt in ("topiller", "ss", "ss_pillar", "pillar"):
            cfg["pillarType"] = "ss"
            want_ss = True
            want_block = True
            want_pillars = True
        elif sbt in ("block", "aluminium_block"):
            cfg["pillarType"] = "block"
            want_ss = False
            want_block = True
            want_pillars = True
        if not want_pillars:
            stair_pillars = 0
            pillar_count = 0
            if not want_glass:
                stair_studs = 0
                stair_stud_anchors = 0
                stud_stations = []

    def _mat_for(*roles: str) -> dict[str, Any]:
        for role in roles:
            if role in gallery_meta:
                return gallery_meta[role]
            # also match by category
            for m in gallery_meta.values():
                if str(m.get("category") or "") == role:
                    return m
        return {}

    fitting_counts = cfg.get("fittingQuantities") if isinstance(cfg.get("fittingQuantities"), Mapping) else {}
    def _count(key, default):
        if fitting_counts.get(key) in (None, ""):
            return default
        return max(0, _i(fitting_counts[key], default))

    resolved_ends = {}
    handrail_spans = []
    handrail_stock_joins = 0
    if new_handrail_options:
        if not handrail_on:
            end_caps = bend_count = connector_180 = wall_connectors = 0
            resolved_ends = {"start": "none", "end": "none"}
        else:
            pending_length = 0.0
            default_bends = u_turns = 0
            for i, seg in enumerate(segments):
                pending_length += max(_f(seg.get("lengthMm")), 0.)
                turn = abs(_f(seg.get("turnDeg"))) if i < len(segments) - 1 else 0.0
                corner = turn > 1.
                if corner:
                    if abs(turn - 180.) <= 1.:
                        u_turns += 1
                    else:
                        default_bends += 1
                if pending_length and (corner or i == len(segments) - 1):
                    handrail_spans.append(pending_length)
                    pending_length = 0.
            handrail_stock_joins = sum(_handrail_connectors(span, handrail_max) for span in handrail_spans)
            bend_count = _count("connector90", default_bends)
            connector_180 = _count("connector180", u_turns + handrail_stock_joins)
            requested_ends = cfg.get("handrailEnds") if isinstance(cfg.get("handrailEnds"), Mapping) else {}
            auto_caps = []
            for key, wall in (("start", wall_start), ("end", wall_end)):
                choice = str(requested_ends.get(key) or "auto").strip().lower()
                if choice not in {"end_cap", "wall_connector", "none"}:
                    choice = "wall_connector" if wall else "end_cap"
                    if choice == "end_cap":
                        auto_caps.append(key)
                resolved_ends[key] = choice
            if fitting_counts.get("endCap") not in (None, ""):
                explicit_caps = sum(choice == "end_cap" and key not in auto_caps
                                    for key, choice in resolved_ends.items())
                allowed_auto_caps = min(len(auto_caps), max(0, _count("endCap", 0) - explicit_caps))
                for key in auto_caps[allowed_auto_caps:]:
                    resolved_ends[key] = "none"
            end_caps = sum(choice == "end_cap" for choice in resolved_ends.values())
            wall_connectors = sum(choice == "wall_connector" for choice in resolved_ends.values())
    else:
        end_caps = _count("endCap", end_caps)
        bend_count = _count("connector90", bend_count)
        connector_180 = _count("connector180", connector_180)
    pillar_type = str(cfg.get("pillarType") or ("ss" if want_ss else "block")).lower()
    block_mat = _mat_for("ss_pillar" if pillar_type in ("ss", "ss_pillar", "pillar") else "block", "block", "ss_pillar")
    anchors_per_pillar = min(max(_i(cfg.get("anchorsPerPillar"), 1), 1), 2) if pillar_count else 0
    if pillar_count and shape != "staircase" and support in {"block", "bracket"} and cfg.get("anchorsPerPillar") not in (None, ""):
        anchors_per_pillar = min(50, max(0, _i(cfg["anchorsPerPillar"], anchors_per_pillar)))
    elif pillar_count and block_mat.get("anchorsPerPiece") is not None:
        anchors_per_pillar = min(20, max(0, _i(block_mat["anchorsPerPiece"], anchors_per_pillar)))
    pillar_anchors = pillar_count * anchors_per_pillar
    stud_units = stair_studs or (normal_studs if want_studs else 0)
    stud_model = _mat_for("stud")
    stud_anchors = stair_stud_anchors + (normal_studs if want_studs else 0)
    if stud_units and stud_model.get("anchorsPerPiece") is not None:
        stud_anchors = stud_units * min(20, max(0, _i(stud_model["anchorsPerPiece"], 0)))
    bracket_model = gallery_meta.get("wall_connector") or {}
    bracket_anchors = wall_connectors * min(20, max(0, _i(bracket_model.get("anchorsPerPiece"), 0)))

    physical_length_mm = (_f(stair_geo.get("totalSlopeLengthMm")) if stair_geo else total_length_mm)

    # Commercial lengths (measurement basis)
    horiz_mm = _f(stair_geo.get("totalHorizontalRunMm")) if stair_geo else total_length_mm
    slope_mm = _f(stair_geo.get("totalSlopeLengthMm")) if stair_geo else total_length_mm
    # Allow explicit stair railing length override
    override_len = _f(cfg.get("stairRailingLengthMm") or cfg.get("railingLengthMm"), 0.0)
    if override_len > 0:
        if "horizontal" in basis:
            horiz_mm = override_len
        else:
            slope_mm = override_len

    horiz_rft = horiz_mm / MM_PER_FT if horiz_mm else 0.0
    slope_rft = slope_mm / MM_PER_FT if slope_mm else 0.0
    horiz_rmt = horiz_mm / MM_PER_M if horiz_mm else 0.0
    slope_rmt = slope_mm / MM_PER_M if slope_mm else 0.0

    if basis == "horizontal_rft":
        commercial_rft, commercial_rmt = horiz_rft, horiz_rft / RFT_PER_RMT
        length_rft, length_rmt = horiz_rft, horiz_rmt
        total_length_mm = horiz_mm
    elif basis == "horizontal_rmt":
        commercial_rmt, commercial_rft = horiz_rmt, horiz_rmt * RFT_PER_RMT
        length_rft, length_rmt = horiz_rft, horiz_rmt
        total_length_mm = horiz_mm
    elif basis == "sloping_rmt":
        commercial_rmt, commercial_rft = slope_rmt, slope_rmt * RFT_PER_RMT
        length_rft, length_rmt = slope_rft, slope_rmt
        total_length_mm = slope_mm
    else:  # sloping_rft
        commercial_rft, commercial_rmt = slope_rft, slope_rft / RFT_PER_RMT
        length_rft, length_rmt = slope_rft, slope_rmt
        total_length_mm = slope_mm

    from WEOS.factory.fmt import mm_n, money_n, rft_n

    width_unit = rft_n(commercial_rmt if sale_unit == "rmt" else commercial_rft)

    anchors_per_rft = _f(cfg.get("anchorsPerRft"), 0.0)
    include_base = bool(cfg.get("includeBaseAnchors", False))
    base_anchors = math.ceil(length_rft * anchors_per_rft) if (include_base and anchors_per_rft and not (shape != "staircase" and support in {"block", "bracket"})) else 0
    anchor_count = pillar_anchors + base_anchors + stud_anchors + bracket_anchors
    stock_spacing = stock_anchor_spacing_mm(cfg, gallery_meta)
    has_input_spacing = any(_f(cfg.get(k)) > 0 for k in ("anchorSpacingMm", "anchorSpacingFt", "anchorsEveryFt"))
    default_bottom_pitch = new_continuous and not stock_spacing and not has_input_spacing
    anchor_spacing_mm = MM_PER_FT if default_bottom_pitch else (stock_spacing or continuous_rail_anchor_spacing_mm(cfg))
    bottom_rail_anchor_count = None
    # Continuous bottom rail: 1 pc every 1 or 2 ft, first/last inset 100 mm. No pillars.
    if shape != "staircase" and str(cfg.get("bottomKind") or "").lower() == "continuous":
        run_for_anchors = physical_length_mm
        estimated_count = (math.ceil(run_for_anchors / MM_PER_FT - 1e-9) if default_bottom_pitch
                           else continuous_rail_anchor_count(run_for_anchors, anchor_spacing_mm))
        bottom_rail_anchor_count = estimated_count
        if cfg.get("anchorCount") not in (None, ""):
            bottom_rail_anchor_count = max(_i(cfg.get("anchorCount"), estimated_count), 0)
        anchor_count = bottom_rail_anchor_count + bracket_anchors
        pillar_count = 0
    elif anchor_count == 0 and not pillar_count and shape != "staircase" and not want_studs:
        anchor_count = math.ceil(length_rft * (anchors_per_rft or 1.0))

    # One run length for handrail + continuous bottom rail (same mm / same RFT).

    run_len_mm = mm_n(physical_length_mm)
    run_len_rft = rft_n(run_len_mm / MM_PER_FT if run_len_mm else length_rft)
    continuous_bottom = shape != "staircase" and str(cfg.get("bottomKind") or "").lower() == "continuous"
    if continuous_bottom:
        rail_unit_len = run_len_rft
        rail_bill_unit = "rft"
    else:
        rail_unit_len = rft_n(run_len_mm / (MM_PER_M if sale_unit == "rmt" else MM_PER_FT))
        rail_bill_unit = sale_unit
    items: list[dict[str, Any]] = []


    def add(
        key: str, label: str, qty: float, unit: str, rate: float,
        weight: float | None = None, *, material: Mapping[str, Any] | None = None,
        color_role: str | None = None,
    ) -> None:
        rate = line_quote_rate(key, unit, rate)
        amount = money_n(qty * rate)
        row: dict[str, Any] = {
            "key": key, "label": label,
            "qty": rft_n(qty) if str(unit).lower() in ("rft", "rmt", "sqft", "sqm") else round(qty, 3),
            "unit": unit,
            "rate": money_n(rate), "amount": amount,
        }
        mat = material or {}
        if weight is None and mat:
            weight = bom_stock_weight_kg(mat, qty, unit)
        if weight is not None:
            row["weightKg"] = round(weight, 3)
        if mat:
            try:
                from WEOS.factory.railing_materials import bom_meta_from_material
                meta = bom_meta_from_material(mat)
                stock_unit = meta.pop("unit", None)
                row.update(meta)  # Keep computed BOM quantity, unit and rate together.
                if stock_unit:
                    row["stockUnit"] = stock_unit
            except Exception:
                row["materialId"] = mat.get("id")
                row["color"] = mat.get("color")
                row["grade"] = mat.get("grade")
                row["sizeMm"] = mat.get("sizeMm")
                row["mountType"] = mat.get("mountType")
            # Prefer gallery display name in label when present
            if mat.get("name") and key != "glass":
                row["label"] = f"{label} · {mat.get('name')}"
        # Color system override
        role = color_role or key
        if color_mode == "per_part" and component_colors.get(role):
            row["color"] = component_colors.get(role)
        elif system_color and (color_mode == "global" or not row.get("color")):
            row["color"] = system_color
        if key == "glass":
            row["glassType"] = glass_type
            row["glassBrand"] = glass_brand or None
            row["sizeMm"] = row.get("sizeMm") or f"{glass_thickness:g} mm"
        items.append(row)

    # ── nesting wastage (stairs) / zero wastage (normal) ─────────────────────
    sheet_w = _f(cfg.get("sheetWidthMm") or cfg.get("standardGlassSheetWidthMm"), DEFAULT_SHEET_W_MM)
    sheet_h = _f(cfg.get("sheetHeightMm") or cfg.get("standardGlassSheetHeightMm"), DEFAULT_SHEET_H_MM)
    est_waste = cfg.get("estimatedWastagePercent")
    if est_waste in (None, ""):
        est_waste = cfg.get("wastagePercent")
    nest_panels: list[dict[str, Any]]
    if shape == "staircase" and stair_panels:
        nest_panels = stair_panels
    else:
        nest_panels = [{
            "index": i + 1,
            "netGlassAreaSqMm": w * glass_h_for_area,
            "panelWidthHorizontal": w,
            "bboxWidthMm": w,
            "bboxHeightMm": glass_h_for_area,
            "leftGlassHeight": glass_h_for_area,
            "rightGlassHeight": glass_h_for_area,
        } for i, w in enumerate(all_panel_widths) if w > 0 and glass_h_for_area > 0]

    # Normal railings: wastage OFF (purchased = net). Stairs keep nesting path.
    apply_wastage = shape == "staircase" and not bool(cfg.get("forceNoWastage", False))
    if apply_wastage:
        glass_nest = nest_railing_glass(
            nest_panels,
            sheet_w=sheet_w,
            sheet_h=sheet_h,
            estimated_wastage_pct=_f(est_waste, 10.0) if est_waste is not None else None,
        )
    else:
        glass_nest = _zero_wastage_nest(nest_panels)
    purchased_sqft = _f(glass_nest.get("purchasedGlassAreaSqFt"))
    net_sqft = _f(glass_nest.get("netGlassAreaSqFt"), glass_area_sqft)

    mount_hint = infer_railing_mount(
        bottom_kind=bottom_kind if shape != "staircase" else "",
        shape=shape,
        stair_bottom_type=str(cfg.get("stairBottomType") or ""),
        stair_mount_type=str(cfg.get("stairMountType") or cfg.get("stair_mount") or ""),
        mount_explicit=bool(cfg.get("mountExplicit") or cfg.get("mountTypeLocked")),
        explicit_mount=str(cfg.get("mountType") or ""),
    )
    # Persist inferred mount on cfg so cart / PDF / wizard stay in sync.
    cfg["mountType"] = mount_hint
    overlap_on = beam_overlap_applies(
        bottom_kind=bottom_kind if shape != "staircase" else "",
        shape=shape,
        stair_mount_type=str(stair_mount if shape == "staircase" else ""),
        mount_type=mount_hint if shape != "staircase" else "",
    )
    beam_overlap_mm = clamp_beam_overlap_mm(cfg.get("beamOverlapMm")) if overlap_on else None
    if overlap_on:
        cfg["beamOverlapMm"] = beam_overlap_mm
    else:
        cfg.pop("beamOverlapMm", None)

    # BOM glass line uses purchased area when nesting/estimate available
    include_stair_glass = want_glass and (shape != "staircase" or bool(cfg.get("stairGlass", True)))
    if include_stair_glass:
        glass_label = "Glass"
        if glass_thickness:
            glass_label += f" {glass_thickness:g} mm {glass_type}".rstrip()
        if not apply_wastage:
            glass_label += " · no wastage"
        else:
            glass_label += " · purchased / cutting"
        add("glass", glass_label, round(purchased_sqft or net_sqft, 3), "sqft", r_glass, color_role="glass")

    pillar_type = str(cfg.get("pillarType") or ("ss" if want_ss else "block")).lower()
    block_mat = _mat_for("ss_pillar" if pillar_type in ("ss", "ss_pillar", "pillar") else "block", "block", "ss_pillar")
    if pillar_count and want_pillars:
        support_label = {"block": "Blocks", "bracket": "Brackets"}.get(support) if shape != "staircase" else None
        label = f"{support_label or f'Blocks / pillars ({pillar_type})'} · {railing_mount_label(mount_hint)}"
        if shape == "staircase":
            loc = "Step" if mount_hint == "step_mount" else ("Side" if mount_hint == "side_mount" else "Top")
            label = f"{loc}-mount pillars (every 3 steps · {pillar_type})"
        add("blocks", label, pillar_count, "pc", r_block, material=block_mat, color_role="block")
    stud_qty = stair_studs or (normal_studs if want_studs else 0)
    if stud_qty:
        if shape == "staircase":
            mount_lbl = "step-mount" if stair_mount == "step" else f"side-mount Ø{stud_size}"
            stud_lbl = f"SS studs · {mount_lbl} · {studs_per_glass or 2}/glass × {(len(stair_panels) if stair_panels else panels_cfg) or 1}"
        else:
            sz = _i(cfg.get("studSizeMm"), 38)
            per = max(_i(cfg.get("studsPerGlass") or cfg.get("blocksPerGlass"), 2), 1)
            stud_lbl = f"SS studs · Ø{sz} · {per}/glass × {panel_count}"
        add(
            "studs",
            stud_lbl,
            stud_qty,
            "pc",
            r_stud or r_block,
            material=_mat_for("stud"),
            color_role="stud",
        )
    # Bill anchors whenever counted (continuous rail uses 1/2 ft spacing + 100 mm insets).
    if anchor_count:
        add("anchors", "Anchor bolts", anchor_count, "pc", r_anchor or 0.0, material=_mat_for("anchor"), color_role="anchor")
    def _add_stock_plan(row, field, material, spans_override=None, fallback=0.):
        stock_mm = _f(cfg.get(field), _f(material.get("stockLengthMm"), fallback))
        if not math.isfinite(stock_mm) or stock_mm <= 0:
            return
        spans = spans_override or [_f(x.get("lengthMm")) for x in segments if _f(x.get("lengthMm")) > 0]
        if not spans or abs(sum(spans) - physical_length_mm) > 2:
            spans = [physical_length_mm]
        row["stockLengthMm"] = stock_mm
        row["stockPieces"] = sum(math.ceil(length / stock_mm - 1e-9) for length in spans)
        row["stockPlanning"] = {
            "method": "whole_bars_per_span_no_offcut_reuse",
            "spanLengthsMm": [round(x, 2) for x in spans],
            "longestSpanMm": round(max(spans), 2),
            "requiresSpliceReview": any(length > stock_mm + 1e-6 for length in spans),
        }

    if want_bottom and run_len_mm:
        brail_mat = _mat_for("bottom_rail", "u_channel")
        br_label = "Bottom"
        if mount_hint:
            br_label += f" · {mount_hint}"
        if cfg.get("bottomSize"):
            br_label += f" · {cfg.get('bottomSize')}"
        add("bottomRail", br_label, rail_unit_len, rail_bill_unit, r_brail,
            weight=rail_unit_len * w_brail if w_brail else None, material=brail_mat, color_role="bottom_rail")
        if items:
            items[-1]["sizeMm"] = str(cfg.get("bottomSize") or items[-1].get("sizeMm") or "")
            items[-1]["lengthMm"] = run_len_mm
            items[-1]["lengthRft"] = run_len_rft
            _add_stock_plan(items[-1], "bottomRailStockLengthMm", brail_mat)
    if handrail_on and run_len_mm:
        hr_label = "Handrail"
        if cfg.get("handrailSize"):
            hr_label += f" · {cfg.get('handrailSize')}"
        hr_qty = run_len_rft if continuous_bottom else rail_unit_len
        hr_unit = "rft" if continuous_bottom else rail_bill_unit
        add("handrail", hr_label, hr_qty, hr_unit, r_hrail,
            weight=hr_qty * w_hrail if w_hrail else None, material=_mat_for("handrail"), color_role="handrail")
        if items:
            items[-1]["sizeMm"] = str(cfg.get("handrailSize") or items[-1].get("sizeMm") or "")
            items[-1]["lengthMm"] = run_len_mm
            items[-1]["lengthRft"] = run_len_rft
            _add_stock_plan(items[-1], "handrailStockLengthMm", _mat_for("handrail"),
                            handrail_spans, handrail_max if new_handrail_options else 0.)
    # EPDM: 1 run = matching rail RFT (handrail and/or bottom continuous rail).
    epdm_hr_qty = run_len_rft if (handrail_on and total_length_mm) else 0.0
    epdm_br_qty = run_len_rft if (want_bottom and continuous_bottom and total_length_mm) else 0.0
    if epdm_hr_qty:
        add(
            "epdmHandrail",
            "Handrail EPDM",
            epdm_hr_qty,
            "rft",
            r_epdm_hr,
            material=_mat_for("epdm_handrail", "epdm"),
            color_role="epdm",
        )
    if epdm_br_qty:
        add(
            "epdmBottom",
            "Bottom rail EPDM",
            epdm_br_qty,
            "rft",
            r_epdm_br,
            material=_mat_for("epdm_bottom", "epdm"),
            color_role="epdm",
        )
    if bend_count:
        add("modularBend", "Modular band", bend_count, "pc", r_bend, material=_mat_for("bend"), color_role="bend")
    if connector_180:
        add("connector180", "180° band", connector_180, "pc", r_conn180,
            material=_mat_for("connector_180"), color_role="connector_180")
    if end_caps:
        add("endCap", "End cap", end_caps, "pc", r_endcap, material=_mat_for("end_cap"), color_role="end_cap")
    if wall_connectors and (r_wall or True):
        add("wallConnector", "Wall connector", wall_connectors, "pc", r_wall,
            material=bracket_model, color_role="wall_connector")

    extras_in = cfg.get("extras") if isinstance(cfg.get("extras"), (list, tuple)) else []
    extras: list[dict[str, Any]] = []
    extras_total = 0.0
    for ex in extras_in:
        if not isinstance(ex, Mapping):
            continue
        amt = _f(ex.get("amount"))
        nm = str(ex.get("name") or "Extra")
        extras.append({"name": nm, "amount": round(amt, 2)})
        extras_total += amt

    items_total = sum(float(it["amount"]) for it in items)
    # Hardware / profile split for cascade (exclude glass line)
    hardware_cost = sum(
        float(it["amount"]) for it in items
        if it.get("key") in (
            "blocks", "studs", "anchors", "modularBend", "connector180",
            "endCap", "wallConnector", "epdmHandrail", "epdmBottom",
        )
    )
    profile_cost = sum(
        float(it["amount"]) for it in items if it.get("key") in ("bottomRail", "handrail")
    )
    # Allow lump-sum overrides from UI
    hw_override = cfg.get("hardwareCost")
    if hw_override not in (None, ""):
        hardware_cost = _f(hw_override)
    prof_override = cfg.get("profileCost")
    if prof_override not in (None, ""):
        profile_cost = _f(prof_override)
    installation = _f(cfg.get("installation") or cfg.get("installationCost") or rates.get("installation"), 0.0)
    transport = _f(cfg.get("transport") or cfg.get("transportCost") or rates.get("transport"), 0.0)
    other_cost = extras_total + _f(cfg.get("otherCost"), 0.0)
    overhead_pct = _f(cfg.get("overheadPercent") or rates.get("overheadPercent"), 0.0)
    markup_pct = _f(cfg.get("markupPercent") or cfg.get("profitPercent") or rates.get("markupPercent"), 0.0)

    cost = compute_railing_cost_cascade(
        net_glass_sqft=net_sqft,
        purchased_glass_sqft=purchased_sqft or net_sqft,
        glass_rate=r_glass,
        hardware_cost=hardware_cost,
        profile_cost=profile_cost,
        installation=installation,
        transport=transport,
        other_cost=other_cost,
        overhead_pct=overhead_pct,
        markup_pct=markup_pct,
        commercial_rft=commercial_rft,
        commercial_rmt=commercial_rmt,
    )

    # Prefer cascade sellingPrice (BOM materials + overhead + markup).
    # manualRatePerUnit is an explicit commercial override from the designer
    # "Manual rate" field only — cart "selling rate" must NOT be stuffed in here
    # or BOM line rates stop flowing into Total Amount.
    use_cascade = True
    total = round(cost["sellingPrice"] if use_cascade else (items_total + extras_total), 2)
    per_unit_rate = (
        cost["sellingRatePerRFT"] if sale_unit == "rft" else cost["sellingRatePerRMT"]
    ) if use_cascade else (round((items_total + extras_total) / width_unit, 2) if width_unit else 0.0)
    manual = cfg.get("manualRatePerUnit")
    manual_rate = _f(manual) if manual not in (None, "") else None
    # Treat 0 as "no override" so empty/zero inputs don't wipe the cascade.
    if manual_rate is not None and manual_rate <= 0:
        manual_rate = None
    selling_per_unit = money_n(manual_rate if manual_rate is not None else per_unit_rate)
    selling_total = money_n(selling_per_unit * width_unit) if width_unit else money_n(total)
    # Auto rates already include extras through other_cost.
    if manual_rate is not None and extras_total:
        selling_total = money_n(selling_total + extras_total)

    # Customer-facing commercial (only final rate) vs internal breakdown
    commercial = {
        "saleUnit": sale_unit,
        "measurementBasis": basis,
        "sellingRatePerUnit": money_n(selling_per_unit),
        "sellingTotal": selling_total,
        "sellingRatePerRFT": money_n(cost["sellingRatePerRFT"] if manual_rate is None else (
            selling_total / commercial_rft if commercial_rft else 0.0
        )),
        "sellingRatePerRMT": money_n(cost["sellingRatePerRMT"] if manual_rate is None else (
            selling_total / commercial_rmt if commercial_rmt else 0.0
        )),
    }
    internal = {
        "netGlassAreaSqFt": cost["netGlassAreaSqFt"],
        "wastageAreaSqFt": cost["wastageAreaSqFt"],
        "purchasedGlassAreaSqFt": cost["purchasedGlassAreaSqFt"],
        "wastagePercent": glass_nest.get("wastagePercent"),
        "nestingMethod": glass_nest.get("method"),
        "nestingSkipped": bool(glass_nest.get("nestingSkipped")),
        "glassMaterialCost": cost["glassMaterialCost"],
        "directCost": cost["directCost"],
        "overheadCost": cost["overheadCost"],
        "overheadPercent": overhead_pct,
        "profitMarkup": cost["profitAmount"],
        "markupPercent": markup_pct,
        "totalBeforeProfit": cost["totalBeforeProfit"],
        "sellingPrice": cost["sellingPrice"],
        "costPerRFTBeforeProfit": cost["costPerRFTBeforeProfit"],
        "costPerRMTBeforeProfit": cost["costPerRMTBeforeProfit"],
        "sellingRatePerRFT": cost["sellingRatePerRFT"],
        "sellingRatePerRMT": cost["sellingRatePerRMT"],
        "cutAngles": {
            "stairAngleDeg": (stair_geo or {}).get("stairAngleDeg"),
            "complementaryAngleDeg": (stair_geo or {}).get("complementaryAngleDeg"),
            "note": "Bottom/top vs horizontal = stairAngle; vs vertical edge = 90 − stairAngle",
        },
    }

    geometry = _railing_geometry(
        shape=shape, height_mm=height_mm if height_mm > 0 else glass_height_mm,
        segments=segments, run_details=run_details,
        gap=gap, wall_gap=wall_gap, wall_start=wall_start, wall_end=wall_end,
        handrail=handrail_on, bend_count=bend_count, end_caps=end_caps,
        connector_180=connector_180, cfg=cfg,
        stair_geo=stair_geo, stair_panels=stair_panels, stud_stations=stud_stations,
        glass_height_mm=glass_height_mm,
    )

    # Flat BOM detail rows for PDF / quote (rate + amount + specs)
    bom_details = []
    for it in items:
        bom_details.append({
            "item": it.get("label"),
            "key": it.get("key"),
            "qty": it.get("qty"),
            "unit": it.get("unit"),
            "rate": it.get("rate"),
            "amount": it.get("amount"),
            "color": it.get("color"),
            "grade": it.get("grade"),
            "sizeMm": it.get("sizeMm"),
            "lengthMm": it.get("lengthMm"),
            "anchorsPerPiece": it.get("anchorsPerPiece"),
            "lengthRft": it.get("lengthRft"),
            **{k: it[k] for k in ("stockLengthMm", "stockPieces", "stockPlanning") if k in it},
            "mountType": it.get("mountType") or (mount_hint if it.get("key") in ("blocks", "bottomRail") else None),
            "materialId": it.get("materialId"),
            **{k: it[k] for k in ("model", "partNumber", "widthMm", "heightMm", "depthMm", "rateUnit",
                                 "weightUnit", "billableWidthMm", "anchorSpacingMm", "weightKg")
               if it.get(k) not in (None, "")},
            "bends": bend_count if it.get("key") == "modularBend" else None,
            "anchors": anchor_count if it.get("key") == "anchors" else None,
            "endCaps": end_caps if it.get("key") == "endCap" else None,
            "wallConnectors": wall_connectors if it.get("key") == "wallConnector" else None,
        })

    glass_supports: list[dict[str, Any]] = []
    if shape == "staircase" and stud_stations:
        for st in stud_stations:
            n_st = _i(st.get("studs"), 0)
            if n_st <= 0:
                continue
            where = "step" if str(st.get("mount") or stair_mount) == "step" else "side"
            glass_supports.append({
                "glass": f"G{st.get('panel') or len(glass_supports) + 1}",
                "count": n_st,
                "kind": "studs",
                "where": where,
                "sizeMm": st.get("studSizeMm") or stud_size,
            })
    elif want_studs:
        per = max(_i(cfg.get("studsPerGlass") or cfg.get("blocksPerGlass"), 2), 1)
        sz = _i(cfg.get("studSizeMm"), 38)
        for i in range(max(panel_count, 1)):
            glass_supports.append({
                "glass": f"G{i + 1}",
                "count": per,
                "kind": "studs",
                "where": "side",
                "sizeMm": sz,
            })
    elif want_pillars and blocks_per_glass:
        kind_s = "pillars" if want_ss else "blocks"
        sz_s = str(cfg.get("bottomSize") or cfg.get("pillarSize") or "") or None
        for i in range(max(panel_count, 1)):
            glass_supports.append({
                "glass": f"G{i + 1}",
                "count": blocks_per_glass,
                "kind": kind_s,
                "where": "top",
                "sizeMm": sz_s,
            })

    return {
        "shape": shape,
        "lengthMm": mm_n(total_length_mm), "heightMm": mm_n(height_mm if height_mm > 0 else glass_height_mm),
        "glassHeightMm": mm_n(glass_height_mm),
        "runLengthMm": run_len_mm,
        "runLengthRft": run_len_rft,
        "glassThicknessMm": glass_thickness,
        "glassType": glass_type,
        "glassColour": glass_type,
        "glassBrand": glass_brand or None,
        "hardwareBrand": hardware_brand or None,
        "installComponents": {
            "bottomRail": want_bottom,
            "block": want_block,
            "ssPillar": want_ss,
            "studs": want_studs,
            "handrail": handrail_on,
            "glass": want_glass,
        },
        "colorMode": color_mode,
        "systemColor": system_color or None,
        "componentColors": dict(component_colors) if component_colors else {},
        "lengthRft": rft_n(length_rft), "lengthRmt": rft_n(length_rmt),
        "saleUnit": sale_unit, "measurementBasis": basis, "widthUnit": rft_n(width_unit),
        "commercialRailingLengthRFT": round(commercial_rft, 4),
        "commercialRailingLengthRMT": round(commercial_rmt, 4),
        "panelCount": panel_count, "gapMm": gap, "wallGapMm": wall_gap,
        "panelWidthsMm": [round(w, 1) for w in all_panel_widths],
        "panelWidthsIn": panel_widths_in,
        "glassPanels": stair_panels if stair_panels else [
            {
                "index": i + 1,
                "panelWidthHorizontal": round(w, 2),
                "leftGlassHeight": round(glass_h_for_area, 2),
                "rightGlassHeight": round(glass_h_for_area, 2),
                "netGlassAreaSqFt": round(w * glass_h_for_area / SQMM_PER_SQFT, 4),
                "netGlassAreaSqMm": round(w * glass_h_for_area, 2),
            }
            for i, w in enumerate(all_panel_widths)
        ],
        "glassAreaSqft": round(net_sqft, 4),
        "glassAreaSqm": round(net_sqft * SQMM_PER_SQFT / SQMM_PER_SQM, 6),
        "netGlassAreaSqFt": round(net_sqft, 4),
        "purchasedGlassAreaSqFt": round(purchased_sqft, 4),
        "wastageAreaSqFt": round(_f(glass_nest.get("wastageAreaSqFt")), 4),
        "wastagePercent": glass_nest.get("wastagePercent"),
        "glassNesting": glass_nest,
        "wastageEnabled": apply_wastage,
        "pillarCount": pillar_count, "anchorsPerPillar": anchors_per_pillar,
        "anchorCount": anchor_count, "baseAnchorCount": base_anchors,
        "bottomRailAnchorCount": bottom_rail_anchor_count,
        "anchorSpacingMm": round(anchor_spacing_mm, 2) if continuous_bottom else None,
        "anchorSpacingFt": round(anchor_spacing_mm / MM_PER_FT, 4) if continuous_bottom and anchor_spacing_mm else None,
        "handrailBarLengthFt": round(handrail_max / MM_PER_FT, 4) if handrail_on else None,
        "handrailMaxMm": round(handrail_max, 2) if handrail_on else None,
        "epdmHandrailRft": rft_n(epdm_hr_qty) if epdm_hr_qty else 0,
        "epdmBottomRft": rft_n(epdm_br_qty) if epdm_br_qty else 0,
        "handrail": handrail_on, "wallConnectors": wall_connectors,
        "handrailEnds": resolved_ends or None,
        "handrailStockJoinCount": handrail_stock_joins if new_handrail_options else None,
        "explicitFittingConfig": explicit_fittings,
        "bendCount": bend_count, "connector90Count": bend_count, "connector180Count": connector_180, "endCapCount": end_caps,
        "stairPillars": stair_pillars, "stairStuds": stair_studs,
        "stairStudAnchors": stair_stud_anchors, "studSizeMm": stud_size,
        "studsPerGlass": (
            studs_per_glass if shape == "staircase"
            else (max(_i(cfg.get("studsPerGlass") or cfg.get("blocksPerGlass"), 2), 1) if want_studs else None)
        ),
        "stairMountType": stair_mount if shape == "staircase" else None,
        "stairBottomType": str(cfg.get("stairBottomType") or ("ss" if want_ss else "block")) if shape == "staircase" else None,
        "bottomKind": str(cfg.get("bottomKind") or ("continuous" if continuous_rail else ("studs" if want_studs else ("ss_pillar" if want_ss else "block")))) if shape != "staircase" else None,
        "bottomSize": str(cfg.get("bottomSize") or "") or None,
        "handrailSize": str(cfg.get("handrailSize") or "") or None,
        "studStations": stud_stations,
        "stairGeometry": stair_geo,
        "runs": list(resolved_runs or []),
        "divideSuggestions": [
            {
                "label": r.get("label"),
                "lengthMm": r.get("horizontalMm") or r.get("lengthMm"),
                "suggestions": r.get("divideSuggestions") or [],
                "panels": r.get("panels"),
            }
            for r in (resolved_runs or [])
        ],
        "segments": run_details,
        "continuousRailSegments": sum(1 for r in run_details if r.get("continuousRail")),
        "mountType": mount_hint,
        "mountLabel": railing_mount_label(mount_hint),
        "beamOverlapMm": beam_overlap_mm,
        **_uniform_stair_glass_heights(stair_panels),
        "glassSupports": glass_supports,
        "materialSelections": {
            k: {"id": v.get("id"), "name": v.get("name"), "category": v.get("category")}
            for k, v in gallery_meta.items()
        },
        "items": items, "bomDetails": bom_details,
        "extras": extras, "extrasTotal": round(extras_total, 2),
        "costCascade": cost,
        "internal": internal,
        "commercial": commercial,
        "total": money_n(total), "perUnitRate": money_n(per_unit_rate),
        "manualRatePerUnit": money_n(manual_rate) if manual_rate is not None else None,
        "sellingPerUnit": money_n(selling_per_unit), "sellingTotal": money_n(selling_total),
        "sellingRatePerRFT": commercial["sellingRatePerRFT"],
        "sellingRatePerRMT": commercial["sellingRatePerRMT"],
        "geometry": geometry,
    }


# ── 2D designer geometry + SVG ───────────────────────────────────────────────

def _railing_geometry(
    *, shape: str, height_mm: float, segments: list[dict[str, Any]],
    run_details: list[dict[str, Any]], gap: float, wall_gap: float,
    wall_start: bool, wall_end: bool, handrail: bool,
    bend_count: int, end_caps: int, connector_180: int, cfg: Mapping[str, Any],
    stair_geo: Mapping[str, Any] | None = None,
    stair_panels: list[dict[str, Any]] | None = None,
    stud_stations: list[dict[str, Any]] | None = None,
    glass_height_mm: float = 0.0,
) -> dict[str, Any]:
    pts = _polyline_points(segments, start_heading_deg=_f(cfg.get("startHeadingDeg"), 90.0))
    rail_h = max(min(height_mm * 0.06, 60.0), 25.0) if height_mm else 40.0
    sg = dict(stair_geo or {})
    return {
        "shape": shape,
        "heightMm": round(height_mm, 1),
        "glassHeightMm": round(glass_height_mm or height_mm, 1),
        "railH": round(rail_h, 1),
        "handrail": handrail,
        "wallStart": wall_start, "wallEnd": wall_end,
        "gap": gap, "wallGap": wall_gap,
        "bendCount": bend_count, "endCapCount": end_caps, "connector180Count": connector_180,
        "points": [{"x": round(x, 1), "y": round(y, 1)} for x, y in pts],
        "segments": run_details,
        "stairSteps": _i(sg.get("steps"), _i(cfg.get("stairSteps"), _i(segments[0].get("steps") if segments else 0, 0))),
        "stairRiseMm": _f(sg.get("riserMm"), _f(cfg.get("stairRiseMm"), _f(segments[0].get("riseMm") if segments else 0, 150))),
        "stairRunMm": _f(sg.get("treadMm"), _f(cfg.get("stairRunMm"), _f(segments[0].get("runMm") if segments else 0, 250))),
        "stairAngleDeg": _f(sg.get("stairAngleDeg")),
        "complementaryAngleDeg": _f(sg.get("complementaryAngleDeg")),
        "riseMismatch": bool(sg.get("riseMismatch")),
        "riseMismatchMessage": sg.get("riseMismatchMessage"),
        "glassPanels": list(stair_panels or []),
        "studStations": list(stud_stations or []),
        "studSizeMm": _i(cfg.get("studSizeMm"), 38),
        "flights": list(cfg.get("_resolvedRuns") or (stair_geo or {}).get("flights") or []),
        "archSpanMm": _f(segments[0].get("spanMm") if segments else 0, 0),
        "archRiseMm": _f(segments[0].get("riseMm") if segments else 0, 0),
        "archRadiusMm": _f(segments[0].get("radiusMm") if segments else 0, 0),
        "lengthMm": round(sum(_f(s.get("lengthMm")) for s in segments), 1),
        "panels": list(stair_panels or []),
        "blocks": [],
    }


def railing_svg(cfg: Mapping[str, Any], *, quote: Mapping[str, Any] | None = None) -> str:
    """2D railing drawing — plan+elevations for multi-segment; elevation for straight; stair side view."""
    cfg = ensure_railing_dims(cfg)
    q = quote if isinstance(quote, Mapping) else compute_railing(cfg)
    g = q.get("geometry") or {}
    shape = str(g.get("shape") or q.get("shape") or "straight")

    from WEOS.factory.powder_finishes import colour_structure

    def coat(svg):
        return colour_structure(svg, None if cfg.get("cadPreview") else cfg.get("powderCoatId"), "railing")

    if shape == "straight" and len(g.get("segments") or []) <= 1:
        return coat(_svg_elevation_straight(cfg, q, g))
    if shape == "staircase":
        return coat(_svg_staircase(q, g))
    if shape == "arch":
        return coat(_svg_arch_plan(q, g))
    # L / U / polyline → shop drawing: plan + per-span elevations
    return coat(_svg_shop_drawing_multi(cfg, q, g))


def _svg_elevation_straight(cfg: Mapping[str, Any], q: Mapping[str, Any], g: Mapping[str, Any]) -> str:
    """Classic front elevation for a single straight run (with glass panels)."""
    segs = g.get("segments") or []
    L = _f(g.get("lengthMm")) or _f(q.get("lengthMm"))
    Hgt = _f(g.get("heightMm")) or _f(q.get("heightMm"))
    # Never draw the old collapsed 1 mm stub when length was missing.
    if L <= 1.0:
        return _svg_missing_size_error(kind="length")
    if Hgt <= 1.0:
        return _svg_missing_size_error(kind="height")
    rail_h = _f(g.get("railH"), 40.0)
    post_w = max(min(L * 0.01, 40.0), 18.0)
    gap = _f(g.get("gap"), 12.0)
    wall_gap = _f(g.get("wallGap"), 12.0)
    wall_left = bool(g.get("wallStart", True))
    wall_right = bool(g.get("wallEnd", True))

    widths = []
    if segs and segs[0].get("panelWidthsMm"):
        widths = [float(w) for w in segs[0]["panelWidthsMm"]]
    else:
        widths = [float(w) for w in (q.get("panelWidthsMm") or [])]

    mount = str(q.get("mountType") or "top_mount")
    bottom_kind = str(q.get("bottomKind") or "").lower()
    side_studs = mount == "side_mount" or bottom_kind == "studs"
    continuous = str(bottom_kind) == "continuous" or bool(q.get("continuousRail"))
    spigots_on = (not side_studs) and (not continuous)
    overlap = _f(q.get("beamOverlapMm")) if side_studs else 0.0
    extra_below = (overlap + 70.0) if overlap > 0 else 0.0
    pad = max(L, Hgt) * 0.16 + 120.0
    vb_w = L + pad * 2
    vb_h = Hgt + pad * 2 + extra_below
    ox, oy = pad, pad

    def X(mx: float) -> float:
        return ox + mx

    def Y(my: float) -> float:
        return oy + (Hgt - my)

    sw = max(1.35, min(max(L, Hgt) / 1400.0, 2.40))
    stroke, glass, glass_stroke, dim = "#14181c", "#e6eef6", "#14181c", "#8c1f18"
    fs = max(vb_w, vb_h) * 0.018
    p: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>',
        '<defs><pattern id="beamHatch" patternUnits="userSpaceOnUse" width="8" height="8">'
        '<path d="M0,8 L8,0" stroke="#b8c0c8" stroke-width="0.8"/></pattern></defs>',
    ]
    br_sz = str(q.get("bottomSize") or (cfg or {}).get("bottomSize") or "").strip()
    hr_sz = str(q.get("handrailSize") or (cfg or {}).get("handrailSize") or "").strip()
    spigot = _spigot_dims(section_mm=_parse_section_mm(br_sz or q.get("pillarSize") or (cfg or {}).get("pillarSize"), 50.0))
    hand_h = 0.0
    if g.get("handrail") or q.get("handrail"):
        hand_h = 24.0 if spigots_on else rail_h
    try:
        from WEOS.factory.fmt import mm_n, rft_str

        L_mm = mm_n(L)
        rft_lbl = rft_str(q.get("runLengthRft") or q.get("lengthRft") or q.get("widthUnit") or (L / 304.8))
    except Exception:
        L_mm = int(round(L))
        rft_lbl = f"{(q.get('lengthRft') or 0)} RFT"
    if continuous:
        p.append(
            f'<rect x="{X(0):.1f}" y="{Y(rail_h):.1f}" width="{L:.1f}" height="{rail_h:.1f}" '
            f'fill="none" stroke="{stroke}" {_solid_sw(sw)} data-bottom-rail="1"/>'
        )
        br_txt = "Bottom rail" + (f" {br_sz}" if br_sz else "") + f" · {L_mm} mm · {rft_lbl}"
        p.append(
            f'<text x="{X(L / 2):.1f}" y="{Y(rail_h * 0.45):.1f}" text-anchor="middle" '
            f'font-size="{fs * 0.62:.1f}" fill="#333">{escape(br_txt)}</text>'
        )

    x = wall_gap if wall_left else 0.0
    if side_studs and overlap > 0:
        glass_y0 = -overlap
    elif continuous:
        glass_y0 = rail_h
    elif spigots_on:
        glass_y0 = float(spigot["glass_y0"])
    else:
        glass_y0 = rail_h
    glass_y1 = Hgt - hand_h
    if side_studs and overlap > 0:
        slab_h = min(max(overlap * 0.55, 90.0), 160.0)
        p.append(
            f'<rect x="{X(-24):.1f}" y="{Y(0):.1f}" width="{L + 48:.1f}" height="{slab_h:.1f}" '
            f'fill="url(#beamHatch)" stroke="#6a7380" {_solid_sw(sw * 0.7)}/>'
        )
        p.append(
            f'<text x="{X(L + 28):.1f}" y="{Y(-slab_h * 0.45):.1f}" font-size="{fs * 0.65:.1f}" fill="#555">BEAM / SLAB</text>'
        )
        _dim_v(p, Y(0), Y(-overlap), X(L) + fs * 1.8, f'overlap {overlap:g} mm', dim, sw, fs * 0.85)
    panel_start = _i((segs[0] if segs else {}).get("panelStartIndex"), 1)
    for i, w in enumerate(widths):
        gx0, gx1 = x, x + w
        p.append(
            f'<rect x="{X(gx0):.1f}" y="{Y(glass_y1):.1f}" width="{(gx1-gx0):.1f}" height="{(glass_y1-glass_y0):.1f}" '
            f'fill="{glass}" stroke="{glass_stroke}" {_solid_sw(sw)} data-glass="1"/>'
        )
        pno = panel_start + i
        p.append(f'<text x="{X((gx0+gx1)/2):.1f}" y="{Y((glass_y0+glass_y1)/2):.1f}" text-anchor="middle" font-size="{fs:.1f}" fill="#173a63">G{pno}</text>')
        _dim_h(p, X(gx0), X(gx1), Y(0) + fs * 1.6, f'{(gx1-gx0):.0f}', dim, sw, fs)
        # Gap label between panels
        if i < len(widths) - 1:
            p.append(f'<text x="{X(gx1 + gap/2):.1f}" y="{Y(glass_y1) - fs*0.3:.1f}" text-anchor="middle" '
                     f'font-size="{fs*0.65:.1f}" fill="#666">gap {gap:.0f}</text>')
        n_block = _i((cfg or {}).get("blocksPerGlass"), _i((segs[0] if segs else {}).get("blocksPerGlass"), 0))
        pane_blocks = (segs[0].get("blockCountsPerPane") or []) if segs else []
        if i < len(pane_blocks):
            n_block = pane_blocks[i]
        n_studs = _i((cfg or {}).get("studsPerGlass") or (q.get("studsPerGlass")), 0)
        if continuous:
            n_block = 0
            n_studs = 0
        n_sup = n_studs if side_studs else n_block
        if side_studs and n_sup <= 0:
            n_sup = max(_i((cfg or {}).get("studsPerGlass") or (cfg or {}).get("blocksPerGlass"), 2), 0)
        if side_studs and n_sup:
            glass_h_bot = max(glass_y1 - glass_y0, 1.0)
            xl, xr = side_stud_column_xs(gx0, gx1)
            row_ys = side_stud_row_offsets_mm(n_sup, overlap_mm=overlap, glass_height_from_bottom_mm=glass_h_bot)
            stud_sz = _f(q.get("studSizeMm") or (cfg or {}).get("studSizeMm"), 38.0)
            drawn = 0
            target = n_sup
            for y_off in row_ys:
                for cx in (xl, xr):
                    if drawn >= target:
                        break
                    _draw_side_stud_plate(
                        p, cx=X(cx), cy=Y(glass_y0 + y_off), size_mm=stud_sz, sw=sw,
                    )
                    drawn += 1
                if drawn >= target:
                    break
        elif spigots_on and n_sup:
            for bx in _pillar_positions_along(w, n_sup, edge_mm=PILLAR_EDGE_MM):
                _draw_floor_spigot(p, cx=gx0 + bx, X=X, Y=Y, dims=spigot, sw=sw, stroke=stroke)
        if n_sup:
            kind = "studs" if side_studs else ("pillars" if spigots_on else "supports")
            p.append(f'<text x="{X((gx0+gx1)/2):.1f}" y="{Y(glass_y1) + fs*0.9:.1f}" text-anchor="middle" '
                     f'font-size="{fs*0.6:.1f}" fill="#444">G{pno}: {n_sup} {kind}</text>')
        x = gx1 + gap

    if hand_h > 0:
        p.append(
            f'<rect x="{X(0):.1f}" y="{Y(Hgt):.1f}" width="{L:.1f}" height="{hand_h:.1f}" '
            f'fill="none" stroke="{stroke}" {_solid_sw(sw)} data-handrail="1"/>'
        )
        hr_txt = "Handrail" + (f" {hr_sz}" if hr_sz else "") + f" · {L_mm} mm · {rft_lbl}"
        p.append(
            f'<text x="{X(L / 2):.1f}" y="{Y(Hgt - hand_h * 0.35):.1f}" text-anchor="middle" '
            f'font-size="{fs * 0.62:.1f}" fill="#333">{escape(hr_txt)}</text>'
        )

    # End caps / wall ticks
    if wall_left:
        p.append(f'<rect x="{X(-40):.1f}" y="{Y(Hgt):.1f}" width="30" height="{Hgt:.1f}" fill="#dfe6ea" stroke="{stroke}" {_solid_sw(sw*0.7)}/>')
        p.append(f'<text x="{X(-25):.1f}" y="{Y(Hgt/2):.1f}" text-anchor="middle" font-size="{fs*0.7:.1f}" fill="#444" transform="rotate(-90 {X(-25):.1f} {Y(Hgt/2):.1f})">Wall</text>')
    elif q.get("endCapCount"):
        p.append(f'<circle cx="{X(0):.1f}" cy="{Y(Hgt-hand_h/2 if hand_h else Hgt):.1f}" r="{post_w*0.45:.1f}" fill="none" stroke="{stroke}" {_solid_sw(sw)}/>')
    if wall_right:
        p.append(f'<rect x="{X(L+10):.1f}" y="{Y(Hgt):.1f}" width="30" height="{Hgt:.1f}" fill="#dfe6ea" stroke="{stroke}" {_solid_sw(sw*0.7)}/>')
        p.append(f'<text x="{X(L+25):.1f}" y="{Y(Hgt/2):.1f}" text-anchor="middle" font-size="{fs*0.7:.1f}" fill="#444" transform="rotate(-90 {X(L+25):.1f} {Y(Hgt/2):.1f})">Wall</text>')

    _dim_h(p, X(0), X(L), Y(0) + fs * 3.4, f'{L_mm} mm  ·  {rft_lbl}', dim, sw, fs)
    _dim_v(p, Y(0), Y(Hgt), X(0) - fs * 1.6, f'{Hgt:.0f}', dim, sw, fs)
    mount_lbl = q.get("mountLabel") or railing_mount_label(q.get("mountType") or mount)
    summ = (f'Railing · straight · {q.get("panelCount")} panels · {q.get("glassAreaSqft")} sft · '
            f'{mount_lbl}')
    p.append(f'<text x="{X(0):.1f}" y="{oy - fs*0.6:.1f}" font-size="{fs*1.05:.1f}" fill="#111">{escape(summ)}</text>')
    p.append('</svg>')
    return "".join(p)


def _svg_elevation_span(
    *, L: float, Hgt: float, widths: list[float], gap: float, wall_gap: float,
    wall_left: bool, wall_right: bool, handrail: bool, blocks_per_glass: int,
    panel_start: int, title: str, ox: float, oy: float, scale: float = 1.0,
    continuous: bool = False, pillar_size_mm: float = 50.0, block_counts: list[int] | None = None,
) -> tuple[list[str], float, float]:
    """Draw one span elevation into SVG fragments; returns (parts, width, height) in SVG units."""
    rail_h = max(min(Hgt * 0.06, 60.0), 25.0)
    spigots_on = (not continuous) and (any(block_counts) if block_counts is not None else blocks_per_glass > 0)
    hand_h = (24.0 if spigots_on else rail_h) if handrail else 0.0
    stroke, glass, glass_stroke, dim = "#14181c", "#e6eef6", "#14181c", "#8c1f18"
    sw = max(1.35, min(max(L, Hgt) / 1400.0, 2.40))
    fs = max(L, Hgt) * 0.022 * scale
    pad_x, pad_y = 80.0, 70.0
    spigot = _spigot_dims(section_mm=pillar_size_mm)

    def X(mx: float) -> float:
        return ox + pad_x + mx

    def Y(my: float) -> float:
        return oy + pad_y + (Hgt - my)

    parts: list[str] = [
        f'<text x="{ox + pad_x:.1f}" y="{oy + fs*1.1:.1f}" font-size="{fs*1.05:.1f}" fill="#111" font-weight="600">{escape(title)}</text>',
    ]
    if continuous:
        parts.append(
            f'<rect x="{X(0):.1f}" y="{Y(rail_h):.1f}" width="{L:.1f}" height="{rail_h:.1f}" '
            f'fill="#f0f2f4" stroke="{stroke}" {_solid_sw(sw)} data-bottom-rail="1"/>'
        )

    x = wall_gap if wall_left else 0.0
    glass_y0 = rail_h if continuous else (float(spigot["glass_y0"]) if spigots_on else rail_h)
    glass_y1 = Hgt - hand_h
    for i, w in enumerate(widths):
        if w <= 0:
            continue
        gx0, gx1 = x, x + w
        parts.append(
            f'<rect x="{X(gx0):.1f}" y="{Y(glass_y1):.1f}" width="{(gx1-gx0):.1f}" height="{(glass_y1-glass_y0):.1f}" '
            f'fill="{glass}" stroke="{glass_stroke}" {_solid_sw(sw)} data-glass="1"/>'
        )
        pno = panel_start + i
        parts.append(
            f'<text x="{X((gx0+gx1)/2):.1f}" y="{Y((glass_y0+glass_y1)/2):.1f}" text-anchor="middle" '
            f'font-size="{fs*0.9:.1f}" fill="#173a63">G{pno}</text>'
        )
        _dim_h(parts, X(gx0), X(gx1), Y(0) + fs * 1.4, f'{w:.0f}', dim, sw, fs * 0.85)
        if i < len(widths) - 1:
            parts.append(
                f'<text x="{X(gx1 + gap/2):.1f}" y="{Y(glass_y1)-fs*0.25:.1f}" text-anchor="middle" '
                f'font-size="{fs*0.6:.1f}" fill="#666">{gap:.0f}</text>'
            )
        if spigots_on:
            count = block_counts[i] if block_counts is not None and i < len(block_counts) else blocks_per_glass
            for bx in _pillar_positions_along(w, count, edge_mm=PILLAR_EDGE_MM):
                _draw_floor_spigot(parts, cx=gx0 + bx, X=X, Y=Y, dims=spigot, sw=sw, stroke=stroke)
        x = gx1 + gap

    if hand_h > 0:
        parts.append(
            f'<rect x="{X(0):.1f}" y="{Y(Hgt):.1f}" width="{L:.1f}" height="{hand_h:.1f}" '
            f'fill="none" stroke="{stroke}" {_solid_sw(sw)} data-handrail="1"/>'
        )
    if wall_left:
        parts.append(f'<rect x="{X(-36):.1f}" y="{Y(Hgt):.1f}" width="28" height="{Hgt:.1f}" fill="#dfe6ea" stroke="{stroke}" {_solid_sw(sw*0.7)}/>')
    if wall_right:
        parts.append(f'<rect x="{X(L+8):.1f}" y="{Y(Hgt):.1f}" width="28" height="{Hgt:.1f}" fill="#dfe6ea" stroke="{stroke}" {_solid_sw(sw*0.7)}/>')
    _dim_h(parts, X(0), X(L), Y(0) + fs * 3.0, f'{L:.0f} mm', dim, sw, fs * 0.9)
    _dim_v(parts, Y(0), Y(Hgt), X(0) - fs * 1.4, f'{Hgt:.0f}', dim, sw, fs * 0.85)
    drawn_w = L + pad_x * 2 + 40
    drawn_h = Hgt + pad_y * 2 + fs * 2
    return parts, drawn_w, drawn_h


def _svg_shop_drawing_multi(cfg: Mapping[str, Any], q: Mapping[str, Any], g: Mapping[str, Any]) -> str:
    """Shop drawing: plan (top) + per-span elevations (Panel #, gaps, blocks) for L/U/poly."""
    segs = list(g.get("segments") or q.get("segments") or [])
    Hgt = _f(g.get("heightMm") or q.get("heightMm") or q.get("glassHeightMm"), 900.0)
    gap = _f(g.get("gap"), DEFAULT_GLASS_GAP_MM)
    wall_gap = _f(g.get("wallGap"), DEFAULT_GLASS_GAP_MM)
    handrail = bool(g.get("handrail") or q.get("handrail"))
    continuous = str(q.get("bottomKind") or "").lower() == "continuous" or bool(q.get("continuousRail"))
    blocks_default = 0 if continuous else _i(cfg.get("blocksPerGlass"), 0)
    br_sz = str(q.get("bottomSize") or cfg.get("bottomSize") or "").strip()
    hr_sz = str(q.get("handrailSize") or cfg.get("handrailSize") or "").strip()

    pts_raw = g.get("points") or []
    pts = [(_f(p.get("x")), _f(p.get("y"))) for p in pts_raw]
    if len(pts) < 2:
        pts = [(0.0, 0.0), (_f(q.get("lengthMm"), 1000.0), 0.0)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    span_x = max(max(xs) - min(xs), 1.0)
    span_y = max(max(ys) - min(ys), 1.0)
    plan_pad = max(span_x, span_y) * 0.18 + 160.0
    plan_w = span_x + plan_pad * 2
    plan_h = span_y + plan_pad * 2

    elev_parts_all: list[str] = []
    elev_y = 36.0 + plan_h + 24.0
    elev_max_w = plan_w
    for si, seg in enumerate(segs):
        L = _f(seg.get("lengthMm"))
        widths = [float(w) for w in (seg.get("panelWidthsMm") or [])]
        if not widths:
            continue
        label = str(seg.get("label") or f"Span {chr(65 + si)}")
        pstart = _i(seg.get("panelStartIndex"), 1)
        bpg = _i(seg.get("blocksPerGlass"), blocks_default)
        title = f"{label} elevation · {len(widths)} panels · {int(round(L))} mm"
        parts, dw, dh = _svg_elevation_span(
            L=L, Hgt=Hgt, widths=widths, gap=gap, wall_gap=wall_gap,
            wall_left=bool(seg.get("wallStart")), wall_right=bool(seg.get("wallEnd")),
            handrail=handrail, blocks_per_glass=0 if continuous else bpg, panel_start=pstart,
            title=title, ox=20.0, oy=elev_y, continuous=continuous,
            block_counts=seg.get("blockCountsPerPane"),
            pillar_size_mm=_parse_section_mm(br_sz or q.get("pillarSize") or cfg.get("pillarSize"), 50.0),
        )
        elev_parts_all.extend(parts)
        elev_y += dh + 30.0
        elev_max_w = max(elev_max_w, dw + 40.0)

    vb_w = max(plan_w, elev_max_w) + 20.0
    vb_h = elev_y + 40.0
    plan_body = _svg_plan_polyline(q, g)
    inner = plan_body
    if inner.startswith("<svg"):
        start = inner.find(">")
        end = inner.rfind("</svg>")
        if start >= 0 and end > start:
            inner = inner[start + 1:end]

    p: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>',
        f'<text x="20" y="28" font-size="22" fill="#111" font-weight="600">'
        f'Railing shop drawing · {escape(str(q.get("shape")))} · '
        f'{q.get("panelCount")} panels · '
        f'{escape(str(q.get("mountLabel") or railing_mount_label(q.get("mountType"))))}'
        f'{escape(" · bottom " + br_sz) if br_sz else ""}'
        f'{escape(" · handrail " + hr_sz) if hr_sz else ""}</text>',
        f'<svg x="0" y="36" width="{plan_w:.1f}" height="{plan_h:.1f}" viewBox="0 0 {plan_w:.1f} {plan_h:.1f}">',
        inner,
        '</svg>',
    ]
    p.extend(elev_parts_all)
    p.append('</svg>')
    return "".join(p)


def _svg_plan_polyline(q: Mapping[str, Any], g: Mapping[str, Any]) -> str:
    """Plan (top) view for L / U / polyline with segment dims, bends, walls, end caps."""
    pts_raw = g.get("points") or []
    pts = [(_f(p.get("x")), _f(p.get("y"))) for p in pts_raw]
    if len(pts) < 2:
        pts = [(0.0, 0.0), (_f(q.get("lengthMm"), 1000.0), 0.0)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    pad = max(span_x, span_y) * 0.18 + 160.0
    vb_w = span_x + pad * 2
    vb_h = span_y + pad * 2
    ox = pad - min_x
    oy = pad + max_y  # flip Y for SVG

    def X(mx: float) -> float:
        return ox + mx

    def Y(my: float) -> float:
        return oy - my

    sw = max(1.20, min(max(span_x, span_y) / 900.0, 2.20))
    stroke, dim, bend_c, rail_c = "#14181c", "#8c1f18", "#0a5a48", "#2f6db0"
    fs = max(vb_w, vb_h) * 0.016
    p: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>',
    ]
    # Path polyline
    d = " ".join(f'{"M" if i == 0 else "L"}{X(x):.1f},{Y(y):.1f}' for i, (x, y) in enumerate(pts))
    p.append(f'<path d="{d}" fill="none" stroke="{rail_c}" {_solid_sw(sw*2.2)}/>')
    p.append(f'<path d="{d}" fill="none" stroke="{stroke}" {_solid_sw(sw*0.9)}/>')

    segs = g.get("segments") or []
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        L = math.hypot(x1 - x0, y1 - y0)
        label = f'{L:.0f}'
        p.append(f'<text x="{X(mx):.1f}" y="{Y(my) - fs*0.4:.1f}" text-anchor="middle" font-size="{fs:.1f}" fill="{dim}">{escape(label)}</text>')
        # Pillar ticks along segment
        positions = (segs[i].get("pillarPositionsMm") if i < len(segs) else None) or []
        dx, dy = x1 - x0, y1 - y0
        for s in positions:
            t = s / L if L else 0
            px, py = x0 + dx * t, y0 + dy * t
            p.append(f'<rect x="{X(px)-sw*3:.1f}" y="{Y(py)-sw*3:.1f}" width="{sw*6:.1f}" height="{sw*6:.1f}" '
                     f'fill="#fff" stroke="{stroke}" {_solid_sw(sw*0.7)}/>')
        # Bend marker at corner (end of segment except last)
        if i < len(pts) - 2:
            turn = _f(segs[i].get("turnDeg")) if i < len(segs) else 90.0
            side = "L" if turn > 0.5 else ("R" if turn < -0.5 else "")
            deg = abs(turn)
            blabel = f"{int(round(deg))}° {side}".strip() if deg >= 1 else "bend"
            p.append(f'<circle cx="{X(x1):.1f}" cy="{Y(y1):.1f}" r="{sw*4:.1f}" fill="#e7f3ee" stroke="{bend_c}" stroke-width="{sw*0.8:.2f}"/>')
            p.append(f'<text x="{X(x1)+fs*0.6:.1f}" y="{Y(y1)-fs*0.3:.1f}" font-size="{fs*0.75:.1f}" fill="{bend_c}">{escape(blabel)}</text>')

    # Wall / end-cap markers
    def _end_marker(pt: tuple[float, float], is_wall: bool, label: str) -> None:
        x, y = pt
        if is_wall:
            p.append(f'<rect x="{X(x)-fs*1.2:.1f}" y="{Y(y)-fs*0.45:.1f}" width="{fs*2.4:.1f}" height="{fs*0.9:.1f}" '
                     f'rx="{fs*0.2:.1f}" fill="#dfe6ea" stroke="{stroke}" stroke-width="{sw*0.6:.2f}"/>')
            p.append(f'<text x="{X(x):.1f}" y="{Y(y)+fs*0.25:.1f}" text-anchor="middle" font-size="{fs*0.7:.1f}" fill="#333">Wall</text>')
        else:
            p.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{sw*3.5:.1f}" fill="#fff" stroke="{stroke}" stroke-width="{sw:.2f}"/>')
            p.append(f'<text x="{X(x):.1f}" y="{Y(y)-fs*0.7:.1f}" text-anchor="middle" font-size="{fs*0.65:.1f}" fill="#555">end cap</text>')

    _end_marker(pts[0], bool(g.get("wallStart", True)), "start")
    _end_marker(pts[-1], bool(g.get("wallEnd", True)), "end")

    shape = g.get("shape") or q.get("shape")
    summ = (f'Railing · {shape} · {len(segs)} runs · {q.get("lengthMm")} mm · '
            f'bends {q.get("bendCount", 0)} · 180°×{q.get("connector180Count", 0)} · caps {q.get("endCapCount", 0)}')
    p.append(f'<text x="{pad*0.3:.1f}" y="{fs*1.4:.1f}" font-size="{fs*1.05:.1f}" fill="#111">{escape(summ)}</text>')
    p.append(f'<text x="{pad*0.3:.1f}" y="{fs*2.6:.1f}" font-size="{fs*0.85:.1f}" fill="#555">'
             f'{q.get("lengthRft")} RFT · pillars {q.get("pillarCount")} · anchors {q.get("anchorCount")}</text>')
    p.append('</svg>')
    return "".join(p)


def _svg_arch_plan(q: Mapping[str, Any], g: Mapping[str, Any]) -> str:
    span = _f(g.get("archSpanMm"), _f(q.get("lengthMm"), 4000))
    rise = _f(g.get("archRiseMm"), span * 0.35)
    r = _f(g.get("archRadiusMm"))
    if r <= 0:
        r = (rise / 2.0) + (span ** 2) / (8.0 * max(rise, 1.0))
    pad = max(span, rise) * 0.2 + 140.0
    vb_w = span + pad * 2
    vb_h = rise + pad * 2
    ox, oy = pad, pad + rise
    sw = max(0.50, min(max(span, rise) / 800.0, 1.20))
    stroke, dim, rail_c = "#14181c", "#8c1f18", "#2f6db0"
    fs = max(vb_w, vb_h) * 0.018
    # SVG arc from (-span/2) to (+span/2) with given rise (approx via quadratic)
    x0, y0 = 0.0, 0.0
    x1, y1 = span, 0.0
    cx, cy = span / 2.0, rise

    def X(mx: float) -> float:
        return ox + mx

    def Y(my: float) -> float:
        return oy - my

    p: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>',
        f'<path d="M {X(x0):.1f},{Y(y0):.1f} Q {X(cx):.1f},{Y(cy):.1f} {X(x1):.1f},{Y(y1):.1f}" '
        f'fill="none" stroke="{rail_c}" stroke-width="{sw*2.2:.2f}"/>',
        f'<path d="M {X(x0):.1f},{Y(y0):.1f} Q {X(cx):.1f},{Y(cy):.1f} {X(x1):.1f},{Y(y1):.1f}" '
        f'fill="none" stroke="{stroke}" stroke-width="{sw*0.9:.2f}"/>',
    ]
    _dim_h(p, X(0), X(span), Y(0) + fs * 2.2, f'span {span:.0f}', dim, sw, fs)
    _dim_v(p, Y(0), Y(rise), X(span / 2) + fs * 1.2, f'rise {rise:.0f}', dim, sw, fs)
    if g.get("wallStart"):
        p.append(f'<rect x="{X(-fs):.1f}" y="{Y(0)-fs*0.4:.1f}" width="{fs*1.6:.1f}" height="{fs*0.8:.1f}" rx="4" fill="#dfe6ea" stroke="{stroke}"/>')
        p.append(f'<text x="{X(0):.1f}" y="{Y(0)+fs*0.2:.1f}" text-anchor="middle" font-size="{fs*0.65:.1f}">Wall</text>')
    else:
        p.append(f'<circle cx="{X(0):.1f}" cy="{Y(0):.1f}" r="{sw*3:.1f}" fill="#fff" stroke="{stroke}"/>')
    if g.get("wallEnd"):
        p.append(f'<rect x="{X(span)-fs*0.8:.1f}" y="{Y(0)-fs*0.4:.1f}" width="{fs*1.6:.1f}" height="{fs*0.8:.1f}" rx="4" fill="#dfe6ea" stroke="{stroke}"/>')
    summ = f'Railing · arch · arc {q.get("lengthMm")} mm · caps {q.get("endCapCount", 0)}'
    p.append(f'<text x="{ox:.1f}" y="{fs*1.3:.1f}" font-size="{fs:.1f}" fill="#111">{escape(summ)}</text>')
    p.append('</svg>')
    return "".join(p)


def _svg_staircase(q: Mapping[str, Any], g: Mapping[str, Any]) -> str:
    """Side-view stair railing: one flight or stacked multi-floor switchback."""
    flights = list(g.get("flights") or q.get("runs") or [])
    if len(flights) > 1:
        return _svg_staircase_multi(q, g, flights)
    return _svg_staircase_single(q, g)


def _layout_stair_world(flights: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Elevation layout: climb +X; 180° switchback reverses; Left/Right fold the landing."""
    heading = 1.0
    x = 0.0
    y = 0.0
    laid: list[dict[str, Any]] = []
    n = len(flights)
    for i, run in enumerate(flights):
        steps = max(_i(run.get("steps"), 1), 1)
        riser = _f(run.get("riserMm"), 180.0)
        tread = _f(run.get("treadMm"), 305.0)
        horiz = _f(run.get("horizontalMm"))
        rise = _f(run.get("floorHeightMm"))
        if horiz <= 1:
            horiz = steps * tread
        if rise <= 1:
            rise = steps * riser
        if horiz <= 1:
            horiz = 1000.0
        last = i == n - 1
        turn = str(run.get("turn") or "none").strip().lower()
        if turn in ("end", "stop", ""):
            turn = "none"
        turn_deg = abs(_f(run.get("signedTurnDeg") or run.get("turnDeg")))
        if last:
            turn = "none"
            turn_deg = 0.0
        elif turn in ("left", "right") and turn_deg < 1:
            turn_deg = 180.0
        landing = _f(run.get("landingMm"))
        if (not last) and turn in ("left", "right") and landing <= 1:
            landing = max(tread * 2.0, 900.0)
        if turn == "none":
            landing = _f(run.get("landingMm"))  # only explicit landing if End
        laid.append({
            "run": run,
            "index": i,
            "x0": x,
            "y0": y,
            "heading": heading,
            "horiz": horiz,
            "rise": rise,
            "steps": steps,
            "riser": riser,
            "tread": tread,
            "glassHeightMm": _f(run.get("glassHeightMm"), 900.0),
            "landingMm": 0.0 if last else landing,
            "turn": turn,
            "turnDeg": 0.0 if last else turn_deg,
            "label": run.get("label") or f"Floor {i + 1}",
        })
        x = x + heading * horiz
        y = y + rise
        laid[-1]["x1"] = x
        laid[-1]["y1"] = y
        is_180 = (not last) and turn in ("left", "right") and turn_deg >= 170
        is_90 = (not last) and turn in ("left", "right") and 1 < turn_deg < 170
        if not last and landing > 1:
            # 180° right folds the landing behind the nosing; left continues forward.
            if is_180 and turn.startswith("r"):
                land_dir = -heading
            else:
                land_dir = heading
            laid[-1]["landX0"] = x
            laid[-1]["landY"] = y
            laid[-1]["landDir"] = land_dir
            x = x + land_dir * landing
            laid[-1]["landX1"] = x
        else:
            laid[-1]["landX0"] = x
            laid[-1]["landX1"] = x
            laid[-1]["landY"] = y
            laid[-1]["landDir"] = heading
        if is_180:
            heading *= -1
        elif is_90:
            heading = heading  # dog-leg: same climb direction after landing
    return laid


def _svg_staircase_multi(
    q: Mapping[str, Any], g: Mapping[str, Any], flights: list[Mapping[str, Any]],
) -> str:
    """Multi-floor stair: switchback elevation + per-flight glass."""
    laid = _layout_stair_world(flights)
    glass_h_default = _f(g.get("glassHeightMm") or q.get("glassHeightMm") or q.get("heightMm"), 900.0)
    guard = min(max(glass_h_default, 600.0), 1400.0) if glass_h_default > 50 else 900.0
    panels = list(g.get("glassPanels") or g.get("panels") or q.get("glassPanels") or [])
    stair_sm = str(q.get("stairMountType") or "").lower()
    side_studs = "side" in stair_sm or str(q.get("mountType") or "").lower() == "side_mount"
    overlap = _f(q.get("beamOverlapMm")) if side_studs else 0.0

    xs: list[float] = []
    ys: list[float] = []
    for fl in laid:
        xs.extend([fl["x0"], fl["x1"], fl.get("landX0", fl["x1"]), fl.get("landX1", fl["x1"])])
        ys.extend([fl["y0"], fl["y1"] + (_f(fl.get("glassHeightMm")) or guard)])
        if overlap:
            ys.append(fl["y0"] - overlap)
    min_x, max_x = (min(xs), max(xs)) if xs else (0.0, 1.0)
    min_y, max_y = (min(ys), max(ys)) if ys else (0.0, 1.0)
    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    pad = max(span_x, span_y) * 0.12 + 160.0
    vb_w = span_x + pad * 2
    vb_h = span_y + pad * 2.2
    ox = pad - min_x
    oy = pad + max_y

    def X(mx: float) -> float:
        return ox + mx

    def Y(my: float) -> float:
        return oy - my

    def nosing(fl: Mapping[str, Any], local: float) -> tuple[float, float]:
        hdg = _f(fl.get("heading"), 1.0)
        horiz = max(_f(fl.get("horiz")), 1.0)
        t = max(0.0, min(local / horiz, 1.0))
        return (
            _f(fl.get("x0")) + hdg * local,
            _f(fl.get("y0")) + _f(fl.get("rise")) * t,
        )

    sw = max(1.35, min(max(span_x, span_y) / 1400.0, 2.40))
    stroke, dim, rail_c = "#14181c", "#8c1f18", "#14181c"
    glass, glass_stroke = "#dceaf6", "#14181c"
    fs = max(vb_w, vb_h) * 0.013
    p: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>',
        '<defs><pattern id="beamHatchStair" patternUnits="userSpaceOnUse" width="8" height="8">'
        '<path d="M0,8 L8,0" stroke="#b8c0c8" stroke-width="0.8"/></pattern></defs>',
    ]

    for fl in laid:
        hdg = _f(fl.get("heading"), 1.0)
        sx, sy = _f(fl["x0"]), _f(fl["y0"])
        d_steps = [f'M{X(sx):.1f},{Y(sy):.1f}']
        for _step in range(max(_i(fl.get("steps"), 1), 1)):
            sx += hdg * _f(fl.get("tread"))
            d_steps.append(f'L{X(sx):.1f},{Y(sy):.1f}')
            sy += _f(fl.get("riser"))
            d_steps.append(f'L{X(sx):.1f},{Y(sy):.1f}')
        p.append(f'<path d="{" ".join(d_steps)}" fill="none" stroke="{stroke}" stroke-width="{sw*1.2:.2f}"/>')
        land = _f(fl.get("landingMm"))
        gh = _f(fl.get("glassHeightMm"), guard)
        if land > 1:
            lx0, ly = _f(fl.get("landX0")), _f(fl.get("landY"))
            lx1 = _f(fl.get("landX1"))
            # Landing is a platform + band — do not fill a glass rectangle (it overlapped slope glass).
            p.append(
                f'<line x1="{X(lx0):.1f}" y1="{Y(ly):.1f}" x2="{X(lx1):.1f}" y2="{Y(ly):.1f}" '
                f'stroke="{stroke}" stroke-width="{sw*1.1:.2f}"/>'
            )
            x0h, y0h = nosing(fl, _f(fl["horiz"]))
            p.append(
                f'<path d="M{X(x0h):.1f},{Y(y0h + gh):.1f} L{X(lx0):.1f},{Y(ly + gh):.1f} '
                f'L{X(lx1):.1f},{Y(ly + gh):.1f}" fill="none" stroke="{rail_c}" {_solid_sw(sw*1.6)} data-handrail="1"/>'
            )
            side = "LEFT" if (fl.get("turn") or "").startswith("l") else (
                "RIGHT" if (fl.get("turn") or "").startswith("r") else ""
            )
            deg = _f(fl.get("turnDeg"))
            bl = f'{int(round(deg))}° {side} BAND'.strip() if deg >= 1 else "LANDING"
            mx_l = (lx0 + lx1) / 2
            p.append(
                f'<text x="{X(mx_l):.1f}" y="{Y(ly + gh + fs * 1.15):.1f}" text-anchor="middle" '
                f'font-size="{fs*0.85:.1f}" fill="#0a5a48" font-weight="700">{escape(bl)}</text>'
            )
            # Small direction chevron so Left vs Right is obvious on the landing.
            if side:
                tip = lx1
                tail = lx0 + (0.22 * (lx1 - lx0) if (lx1 - lx0) != 0 else 0)
                p.append(
                    f'<polygon points="{X(tip):.1f},{Y(ly + gh * 0.45):.1f} '
                    f'{X(tail):.1f},{Y(ly + gh * 0.22):.1f} {X(tail):.1f},{Y(ly + gh * 0.68):.1f}" '
                    f'fill="#0a5a48"/>'
                )
        p.append(
            f'<text x="{X((_f(fl["x0"])+_f(fl["x1"]))/2):.1f}" y="{Y(_f(fl["y1"]) + _f(fl["glassHeightMm"], guard) + fs*1.6):.1f}" '
            f'text-anchor="middle" font-size="{fs*0.75:.1f}" fill="#555">{escape(str(fl.get("label")))}</text>'
        )
        # Slope handrail
        x0, y0 = nosing(fl, 0)
        x1, y1 = nosing(fl, _f(fl["horiz"]))
        gh = _f(fl.get("glassHeightMm"), guard)
        p.append(
            f'<line x1="{X(x0):.1f}" y1="{Y(y0 + gh):.1f}" x2="{X(x1):.1f}" y2="{Y(y1 + gh):.1f}" '
            f'stroke="{rail_c}" {_solid_sw(sw*1.6)} data-handrail="1"/>'
        )

    for panel in panels:
        if str(panel.get("kind") or "slope") == "landing":
            continue
        fi = max(_i(panel.get("flight"), 1) - 1, 0)
        if fi >= len(laid):
            continue
        fl = laid[fi]
        local0 = panel.get("localStartMm")
        if local0 is None:
            local0 = _f(panel.get("panelStartHorizontalPosition"))
        local1 = _f(local0) + _f(panel.get("panelWidthHorizontal") or (
            _f(panel.get("panelEndHorizontalPosition")) - _f(panel.get("panelStartHorizontalPosition"))
        ))
        if _f(local1) <= _f(local0):
            continue
        hl = _f(panel.get("visibleGlassHeightMm", panel.get("leftGlassHeight")), _f(fl.get("glassHeightMm"), guard))
        hr = _f(panel.get("visibleGlassHeightMm", panel.get("rightGlassHeight")), hl)
        wx0, wy0 = nosing(fl, _f(local0))
        wx1, wy1 = nosing(fl, _f(local1))
        y0b = wy0 - overlap if overlap > 0 else wy0
        y1b = wy1 - overlap if overlap > 0 else wy1
        pts = [
            (X(wx0), Y(y0b)),
            (X(wx1), Y(y1b)),
            (X(wx1), Y(wy1 + hr)),
            (X(wx0), Y(wy0 + hl)),
        ]
        poly = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        p.append(f'<polygon points="{poly}" fill="{glass}" fill-opacity="0.85" stroke="{glass_stroke}" {_solid_sw(sw)} data-glass="1"/>')
        mx = (wx0 + wx1) / 2
        my = (wy0 + wy1) / 2 + (hl + hr) / 4
        pno = panel.get("index") or ""
        wmm = abs(_f(local1) - _f(local0))
        label = f'G{pno} {wmm:.0f}×{max(hl, hr) + overlap:.0f}'
        p.append(f'<text x="{X(mx):.1f}" y="{Y(my):.1f}" text-anchor="middle" font-weight="700" font-size="{fs*0.85:.1f}" fill="#173a63">{escape(label)}</text>')

    mount_lbl = q.get("mountLabel") or railing_mount_label(q.get("mountType"))
    n_pan = len([p0 for p0 in panels if str(p0.get("kind") or "slope") != "landing"])
    summ = (
        f'Staircase railing · {mount_lbl} · {len(laid)} floors · {n_pan} panels · '
        f'pillars {q.get("stairPillars", 0)} · studs {q.get("stairStuds", 0)}'
    )
    p.append(f'<text x="{pad*0.35:.1f}" y="{fs*1.3:.1f}" font-size="{fs:.1f}" fill="#111">{escape(summ)}</text>')
    p.append('</svg>')
    return "".join(p)


def _svg_staircase_single(q: Mapping[str, Any], g: Mapping[str, Any]) -> str:
    """Side-view stair railing: trapezoid glass panels + dual studs every 3 steps."""
    steps = max(_i(g.get("stairSteps"), 12), 1)
    rise = _f(g.get("stairRiseMm"), 150.0)
    run = _f(g.get("stairRunMm"), 250.0)
    total_w = run * steps
    total_h = rise * steps
    glass_h = _f(g.get("glassHeightMm") or q.get("glassHeightMm") or q.get("heightMm"), 900.0)
    guard = min(max(glass_h, 600.0), 1400.0) if glass_h > 50 else 900.0
    angle = _f(g.get("stairAngleDeg"))
    if angle <= 0 and run > 0:
        angle = math.degrees(math.atan(rise / run))
    comp = _f(g.get("complementaryAngleDeg"), 90.0 - angle)
    panels = list(g.get("glassPanels") or g.get("panels") or q.get("glassPanels") or [])
    stair_sm = str(q.get("stairMountType") or "").lower()
    side_studs = "side" in stair_sm or str(q.get("mountType") or "").lower() == "side_mount"
    overlap = _f(q.get("beamOverlapMm")) if side_studs else 0.0
    pad = max(total_w, total_h + guard) * 0.12 + 140.0
    extra_below = overlap + 80.0 if overlap > 0 else 0.0
    vb_w = total_w + pad * 2
    vb_h = total_h + guard + pad * 2.2 + extra_below
    ox, oy = pad, pad + total_h + guard + extra_below

    def X(mx: float) -> float:
        return ox + mx

    def Y(my: float) -> float:
        return oy - my

    def nosing_y_at(x_h: float) -> float:
        """Stair nosing elevation at horizontal position (sawtooth top envelope ≈ slope)."""
        if run <= 0:
            return 0.0
        # Continuous slope line through nosings for glass baseline.
        return (rise / run) * x_h

    sw = max(1.35, min(max(total_w, total_h) / 1400.0, 2.40))
    stroke, dim, rail_c = "#14181c", "#8c1f18", "#14181c"
    glass, glass_stroke = "#dceaf6", "#14181c"
    fs = max(vb_w, vb_h) * 0.014
    p: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>',
        '<defs><pattern id="beamHatchStair" patternUnits="userSpaceOnUse" width="8" height="8">'
        '<path d="M0,8 L8,0" stroke="#b8c0c8" stroke-width="0.8"/></pattern></defs>',
    ]
    # Stair polyline
    sx = sy = 0.0
    d_steps = [f'M{X(0):.1f},{Y(0):.1f}']
    for _step in range(steps):
        sx += run
        d_steps.append(f'L{X(sx):.1f},{Y(sy):.1f}')
        sy += rise
        d_steps.append(f'L{X(sx):.1f},{Y(sy):.1f}')
    p.append(f'<path d="{" ".join(d_steps)}" fill="none" stroke="{stroke}" stroke-width="{sw*1.2:.2f}"/>')

    if overlap > 0:
        # Hatched beam/slab under the nosing; draw BEFORE glass so studs sit on the face.
        p.append(
            f'<polygon points="{X(0):.1f},{Y(0):.1f} {X(total_w):.1f},{Y(total_h):.1f} '
            f'{X(total_w):.1f},{Y(total_h - min(overlap, 160)):.1f} {X(0):.1f},{Y(-min(overlap, 160)):.1f}" '
            f'fill="url(#beamHatchStair)" stroke="#6a7380" stroke-width="{sw * 0.7:.2f}"/>'
        )
        _dim_v(p, Y(0), Y(-overlap), X(0) - fs * 2.2, f'overlap {overlap:g} mm', dim, sw, fs * 0.85)
        p.append(
            f'<text x="{X(total_w) + fs:.1f}" y="{Y(total_h - overlap * 0.4):.1f}" '
            f'font-size="{fs * 0.7:.1f}" fill="#555">BEAM / SLAB</text>'
        )

    # Trapezoidal / parallelogram glass panels (vertical edges, slope-parallel top/bottom)
    if not panels:
        # Fallback equal split with 100 mm edge inset + 12 mm gaps
        n = max(_i(q.get("panelCount"), 3), 1)
        edge = GLASS_EDGE_INSET_MM
        gap = _f(g.get("gap"), DEFAULT_GLASS_GAP_MM)
        usable = max(total_w - 2 * edge, 0.0)
        each = max(usable - gap * max(n - 1, 0), 0.0) / n
        cursor = edge
        for i in range(n):
            panels.append({
                "index": i + 1,
                "panelStartHorizontalPosition": cursor,
                "panelEndHorizontalPosition": cursor + each,
                "leftGlassHeight": guard,
                "rightGlassHeight": guard,
            })
            cursor += each + gap

    for panel in panels:
        if str(panel.get("kind") or "slope") == "landing":
            continue  # landing drawn as rectangle at top if present
        x0 = _f(panel.get("panelStartHorizontalPosition"))
        x1 = _f(panel.get("panelEndHorizontalPosition"))
        if x1 <= x0:
            continue
        hl = _f(panel.get("visibleGlassHeightMm", panel.get("leftGlassHeight")), guard)
        hr = _f(panel.get("visibleGlassHeightMm", panel.get("rightGlassHeight")), guard)
        y0 = nosing_y_at(x0)
        y1 = nosing_y_at(x1)
        y0b = y0 - overlap if overlap > 0 else y0
        y1b = y1 - overlap if overlap > 0 else y1
        # Bottom-left, bottom-right, top-right, top-left (plumb sides)
        pts = [
            (X(x0), Y(y0b)),
            (X(x1), Y(y1b)),
            (X(x1), Y(y1 + hr)),
            (X(x0), Y(y0 + hl)),
        ]
        poly = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        p.append(f'<polygon points="{poly}" fill="{glass}" fill-opacity="0.85" stroke="{glass_stroke}" {_solid_sw(sw)} data-glass="1"/>')
        mx = (x0 + x1) / 2
        my = nosing_y_at(mx) + (hl + hr) / 4
        pno = panel.get("index") or ""
        label = f'G{pno} {(x1-x0):.0f}×{max(hl, hr) + overlap:.0f}'
        p.append(f'<text x="{X(mx):.1f}" y="{Y(my):.1f}" text-anchor="middle" font-weight="700" font-size="{fs*0.9:.1f}" fill="#173a63">{escape(label)}</text>')
        n_studs = _i(panel.get("studs") or q.get("studsPerGlass"), 0)
        if n_studs:
            xl, xr = side_stud_column_xs(x0, x1)
            # Height from glass bottom (incl. overlap) at mid-panel.
            y_bot_m = (y0b + y1b) / 2.0
            y_top_m = ((y0 + hl) + (y1 + hr)) / 2.0
            glass_h_bot = max(y_top_m - y_bot_m, 1.0)
            row_ys = side_stud_row_offsets_mm(n_studs, overlap_mm=overlap, glass_height_from_bottom_mm=glass_h_bot)
            stud_sz = _f(q.get("studSizeMm") or g.get("studSizeMm"), 38.0)
            drawn = 0
            for y_off in row_ys:
                for cx in (xl, xr):
                    if drawn >= n_studs:
                        break
                    t = 0.0 if (x1 - x0) == 0 else (cx - x0) / (x1 - x0)
                    y_bot = y0b + t * (y1b - y0b)
                    _draw_side_stud_plate(
                        p, cx=X(cx), cy=Y(y_bot + y_off), size_mm=stud_sz, sw=sw,
                    )
                    drawn += 1
                if drawn >= n_studs:
                    break
            p.append(
                f'<text x="{X(mx):.1f}" y="{Y(y_top_m) - fs * 0.4:.1f}" text-anchor="middle" '
                f'font-size="{fs * 0.65:.1f}" fill="#444">G{pno}: {n_studs} studs</text>'
            )

    # Landing rectangular panels (horizontal after run)
    for panel in panels:
        if str(panel.get("kind")) != "landing":
            continue
        x0 = _f(panel.get("panelStartHorizontalPosition"))
        x1 = _f(panel.get("panelEndHorizontalPosition"))
        # Map landing start onto top of stair (after total_w)
        lx0 = total_w + (x0 - total_w) if x0 >= total_w else total_w
        w = max(x1 - x0, 0.0)
        hl = _f(panel.get("leftGlassHeight"), guard)
        p.append(
            f'<rect x="{X(lx0):.1f}" y="{Y(total_h + hl):.1f}" width="{w:.1f}" height="{hl:.1f}" '
            f'fill="{glass}" fill-opacity="0.85" stroke="{glass_stroke}" {_solid_sw(sw)} data-glass="1"/>'
        )

    # Top rail along slope (no vertical poles through glass)
    p.append(
        f'<line x1="{X(0):.1f}" y1="{Y(guard):.1f}" x2="{X(total_w):.1f}" y2="{Y(total_h + guard):.1f}" '
        f'stroke="{rail_c}" {_solid_sw(sw*1.6)} data-handrail="1"/>'
    )

    _dim_h(p, X(0), X(total_w), Y(0) + fs * 2.0, f'tread {run:.0f} × {steps} = {total_w:.0f} run', dim, sw, fs)
    _dim_v(p, Y(0), Y(total_h), X(0) - fs * 1.4, f'rise {total_h:.0f}', dim, sw, fs)
    mismatch = ""
    if g.get("riseMismatch") or (q.get("stairGeometry") or {}).get("riseMismatch"):
        msg = g.get("riseMismatchMessage") or (q.get("stairGeometry") or {}).get("riseMismatchMessage") or "rise ≠ floor height"
        mismatch = f' · ⚠ {msg}'
    mount_lbl = q.get("mountLabel") or railing_mount_label(q.get("mountType"))
    summ = (f'Staircase railing · {mount_lbl} · {steps} steps · {len(panels)} panels · '
            f'angle {angle:.2f}° / complement {comp:.2f}° · '
            f'pillars {q.get("stairPillars", 0)} · studs {q.get("stairStuds", 0)}')
    p.append(f'<text x="{ox:.1f}" y="{fs*1.25:.1f}" font-size="{fs:.1f}" fill="#111">{escape(summ)}</text>')
    p.append(f'<text x="{ox:.1f}" y="{fs*2.35:.1f}" font-size="{fs*0.85:.1f}" fill="#555">'
             f'net {q.get("netGlassAreaSqFt") or q.get("glassAreaSqft")} sft'
             f'{escape(mismatch)}</text>')
    p.append('</svg>')
    return "".join(p)


def _dim_h(p: list[str], x0: float, x1: float, y: float, text: str, dim: str, sw: float, fs: float) -> None:
    from WEOS.factory.svg_export import _svg_cad_axis

    _svg_cad_axis(p, x0=x0, y0=y, x1=x1, y1=y, font=fs, stroke=dim, extension=0)
    p.append(f'<text x="{(x0+x1)/2:.1f}" y="{y-fs*0.5:.1f}" text-anchor="middle" font-size="{fs:.1f}" fill="{dim}">{escape(text)}</text>')


def _dim_v(p: list[str], y0: float, y1: float, x: float, text: str, dim: str, sw: float, fs: float) -> None:
    from WEOS.factory.svg_export import _svg_cad_axis

    ylo, yhi = min(y0, y1), max(y0, y1)
    _svg_cad_axis(p, x0=x, y0=ylo, x1=x, y1=yhi, font=fs, stroke=dim, extension=1)
    cy = (ylo + yhi) / 2
    tx = x - fs * .42
    p.append(f'<text x="{tx:.1f}" y="{cy:.1f}" text-anchor="middle" font-size="{fs:.1f}" fill="{dim}" '
             f'transform="rotate(-90 {tx:.1f} {cy:.1f})">{escape(text)}</text>')
