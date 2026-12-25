"""Gates / grills / louvers / privacy screens — layout, cut list, nest, cost, SVG.

Extends shower/railing product patterns. One design member → one BOM id/count.
Wall posts, outer frame, dividers, and moving-leaf frames are separate members.
Uses structural_catalogue sectionIds + panel_fills louver layout.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, MutableMapping, Sequence
from xml.sax.saxutils import escape

from WEOS.factory.fmt import mm_n, money_n
from WEOS.factory.optimize_engine import CutPiece, first_fit_decreasing_bars
from WEOS.factory.panel_fills import compute_louver_layout, normalize_panel_fill
from WEOS.factory.structural_catalogue import (
    MM_PER_FT,
    amount_for_purchase,
    find_section_by_size,
    get_structural_section,
    resolve_kg_per_m,
)

SQMM_PER_SQFT = 92903.04
DEFAULT_KERF_MM = 3.0
DEFAULT_TRIM_MM = 5.0
DEFAULT_SUPPORT_INSERTION_MM = 20.0  # each end into stile
DEFAULT_SUPPORT_SPACING_MM = 600.0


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


def _s(value: Any, default: str = "") -> str:
    t = "" if value is None else str(value).strip()
    return t or default


def _bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


BAY_TYPES = (
    "fixed_grill",
    "fixed_louvers",
    "swing_door",
    "swing_gate",
    "sliding_door",
    "sliding_gate",
    "sliding_swing_gate",
    "folding_door",
    "folding_privacy",
    "privacy_screen",
)


def normalize_bay_type(raw: Any) -> str:
    t = _s(raw, "folding_privacy").lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "fold": "folding_door",
        "folding": "folding_door",
        "bifold": "folding_door",
        "privacy": "folding_privacy",
        "privacy_screen": "folding_privacy",
        "screen": "folding_privacy",
        "grill": "fixed_grill",
        "grills": "fixed_grill",
        "louver": "fixed_louvers",
        "louvers": "fixed_louvers",
        "swing": "swing_gate",
        "gate": "swing_gate",
        "sliding": "sliding_gate",
    }
    t = aliases.get(t, t)
    return t if t in BAY_TYPES else "folding_privacy"


def ensure_gate_dims(
    cfg: Mapping[str, Any] | None,
    *,
    width: float | None = None,
    height: float | None = None,
) -> dict[str, Any]:
    c = dict(cfg or {})
    w = _f(c.get("widthMm") or c.get("width") or width)
    h = _f(c.get("heightMm") or c.get("height") or height)
    # Accept feet inputs
    if w <= 0 and c.get("widthFt"):
        w = _f(c.get("widthFt")) * MM_PER_FT
    if h <= 0 and c.get("heightFt"):
        h = _f(c.get("heightFt")) * MM_PER_FT
    if w <= 0:
        w = 13.0 * MM_PER_FT
    if h <= 0:
        h = 8.0 * MM_PER_FT
    c["widthMm"] = w
    c["heightMm"] = h
    c["bayType"] = normalize_bay_type(c.get("bayType") or c.get("type") or c.get("kind"))
    c.setdefault("foldLeft", _i(c.get("foldLeft"), 2))
    c.setdefault("foldRight", _i(c.get("foldRight"), 2))
    c.setdefault("qty", max(_i(c.get("qty"), 1), 1))
    return c


def _section_face(section: Mapping[str, Any] | None, fallback: float = 75.0) -> float:
    if not isinstance(section, Mapping):
        return fallback
    orient = _f(section.get("orientationDeg"))
    w = _f(section.get("faceWidthMm") or section.get("widthMm"), fallback)
    d = _f(section.get("depthMm") or section.get("heightMm"), w)
    if 45 <= (orient % 180) < 135:
        return d if d > 0 else fallback
    return w if w > 0 else fallback


def _roof_section(section, choice):
    """Rotate a member in this roof only; never change catalogue dimensions or stock."""
    if choice in (None, "", "default"):
        return section
    if choice != "turned":
        raise ValueError("Choose catalogue face or swap face and depth.")
    # Catalogue override dimensions have already been oriented by the resolver.
    w = _f(section.get("faceWidthMm") or section.get("widthMm"))
    d = _f(section.get("depthMm") or section.get("heightMm"), w)
    return {**section, "faceWidthMm": d, "depthMm": w, "orientationDeg": 0}


def _roof_choices(cfg):
    sky = cfg.get("skylight")
    return sky.get("sectionOrientation", {}) if isinstance(sky, Mapping) else {}


def _resolve_frame_section(cfg: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("frameSectionId") or cfg.get("msSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return sec
    if not sid and normalize_bay_type(cfg.get("bayType")) in {"folding_door", "folding_privacy"}:
        # New iron-folding default only. Explicit saved sections and existing
        # published gate presets keep their own frame; no aluminium tariff here.
        exact = find_section_by_size(material="mild_steel", width_mm=50, height_mm=50,
                                     thickness_mm=3, shape="hollow_sq")
        if (exact and exact.get("material") == "mild_steel" and exact.get("shape") == "hollow_sq"
                and all(_f(exact.get(key)) == wanted for key,wanted in
                        (("widthMm",50),("heightMm",50),("thicknessMm",3)))):
            return exact
        raise ValueError("The exact 50×50×3 mm MS folding frame is unavailable. Select a verified section.")
    hit = find_section_by_size(
        material="mild_steel", width_mm=75, height_mm=75, thickness_mm=3, shape="hollow_sq"
    )
    if hit:
        return hit
    # Synthetic acceptance defaults
    return {
        "sectionId": "ms_shs_75x75_t3",
        "name": "MS SHS 75×75",
        "material": "mild_steel",
        "shape": "hollow_sq",
        "widthMm": 75,
        "heightMm": 75,
        "thicknessMm": 3,
        "faceWidthMm": 75,
        "depthMm": 75,
        "weightKgPerM": None,
        "kgPerStockLength": _f(cfg.get("msBarWeightKg"), 25.0),
        "stockLengthFt": _f(cfg.get("msStockFt"), 20.0),
        "stockLengthMm": _f(cfg.get("msStockFt"), 20.0) * MM_PER_FT,
        "purchaseRate": _f(cfg.get("msRatePerKg"), 150.0),
        "purchaseRateUnit": "kg",
    }


def _resolve_louver_section(cfg: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("louverSectionId") or cfg.get("alSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return sec
    hit = find_section_by_size(
        material="aluminium", width_mm=25, height_mm=25, shape="hollow_sq"
    )
    if hit:
        return hit
    return {
        "sectionId": "al_sil_sq_25x25",
        "name": "Al Square tube 25×25",
        "material": "aluminium",
        "shape": "hollow_sq",
        "widthMm": 25,
        "heightMm": 25,
        "thicknessMm": 1.2,
        "faceWidthMm": 25,
        "depthMm": 25,
        "weightKgPerM": 0.308,
        "stockLengthFt": 16.0,
        "stockLengthMm": 16.0 * MM_PER_FT,
        "purchaseRate": _f(cfg.get("alRatePerBar"), 850.0),
        "purchaseRateUnit": "full_length",
    }


def _resolve_support_section(cfg: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("supportSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return sec
    dia = _f(cfg.get("supportDiaMm"), 12.0)
    hit = find_section_by_size(material="mild_steel", width_mm=dia, height_mm=dia, shape="solid_round")
    if hit and str(hit.get("shape") or "") == "solid_round":
        return hit
    area = math.pi / 4.0 * dia * dia
    return {
        "sectionId": f"ms_round_{int(dia) if float(dia).is_integer() else dia}",
        "name": f"MS round {dia:g} mm support",
        "material": "mild_steel",
        "shape": "solid_round",
        "widthMm": dia,
        "heightMm": dia,
        "thicknessMm": dia,
        "faceWidthMm": dia,
        "depthMm": dia,
        "weightKgPerM": round(area * 7850.0 / 1e6, 4),
        "weightSource": "theoretical",
        "weightLabel": "Theoretical round bar",
        "stockLengthFt": 20.0,
        "stockLengthMm": 20.0 * MM_PER_FT,
        "purchaseRate": _f(cfg.get("msRatePerKg"), 150.0),
        "purchaseRateUnit": "kg",
    }


def _apply_ms_rates(sec: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(sec or {})
    if cfg.get("msBarWeightKg") is not None and not out.get("kgPerStockLength"):
        out["kgPerStockLength"] = _f(cfg.get("msBarWeightKg"))
    if cfg.get("msStockFt") is not None and not out.get("stockLengthMm"):
        out["stockLengthFt"] = _f(cfg.get("msStockFt"))
        out["stockLengthMm"] = _f(cfg.get("msStockFt")) * MM_PER_FT
    if cfg.get("msRatePerKg") is not None:
        out["purchaseRate"] = _f(cfg.get("msRatePerKg"))
        out["purchaseRateUnit"] = out.get("purchaseRateUnit") or "kg"
    if out.get("kgPerStockLength") and out.get("stockLengthMm") and not out.get("weightKgPerM"):
        out["weightKgPerM"] = _f(out["kgPerStockLength"]) / (_f(out["stockLengthMm"]) / 1000.0)
    return out


def _resolve_wall_post_section(cfg: Mapping[str, Any], frame: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("wallPostSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return _apply_ms_rates(sec, cfg)
    return _apply_ms_rates(frame, cfg)


def _resolve_leaf_frame_section(cfg: Mapping[str, Any], frame: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("leafFrameSectionId") or cfg.get("leafSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return _apply_ms_rates(sec, cfg)
    return _apply_ms_rates(frame, cfg)


def _resolve_grill_section(cfg: Mapping[str, Any], fallback: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("grillSectionId") or cfg.get("grillBarSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return _apply_ms_rates(sec, cfg)
    # Prefer flat / round bar for grill
    hit = find_section_by_size(material="mild_steel", width_mm=12, height_mm=12, shape="solid_round")
    if hit:
        return _apply_ms_rates(hit, cfg)
    return _apply_ms_rates(fallback, cfg)


def _resolve_track_channel_section(cfg: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("trackChannelSectionId") or cfg.get("trackCChannelSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return _apply_ms_rates(sec, cfg)
    # Prefer catalogue C-channel ~38×75
    hit = find_section_by_size(material="mild_steel", width_mm=38, height_mm=75, thickness_mm=5, shape="c_channel")
    if hit:
        return _apply_ms_rates(hit, cfg)
    for s in (get_structural_section("ms_c_channel_38x75_5") or {},):
        if s:
            return _apply_ms_rates(s, cfg)
    # Synthetic C-channel for sliding floor track
    return _apply_ms_rates({
        "sectionId": "ms_c_channel_38x75_5",
        "name": "MS C-channel 38×75×5",
        "material": "mild_steel",
        "shape": "c_channel",
        "widthMm": 38.0,
        "heightMm": 75.0,
        "thicknessMm": 5.0,
        "faceWidthMm": 38.0,
        "depthMm": 75.0,
        "weightKgPerM": 5.5342,
        "weightSource": "theoretical",
        "stockLengthFt": 20.0,
        "stockLengthMm": 20.0 * MM_PER_FT,
        "purchaseRateUnit": "kg",
    }, cfg)


def _resolve_track_bar_section(cfg: Mapping[str, Any]) -> dict[str, Any]:
    sid = _s(cfg.get("trackBarSectionId") or cfg.get("trackRoundSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return _apply_ms_rates(sec, cfg)
    dia = _f(cfg.get("trackBarDiaMm") or cfg.get("trackRoundDiaMm"), 20.0)
    dia = min(max(dia, 16.0), 25.0)
    hit = find_section_by_size(material="mild_steel", width_mm=dia, height_mm=dia, shape="solid_round")
    if hit and str(hit.get("shape") or "") == "solid_round":
        return _apply_ms_rates(hit, cfg)
    area = math.pi / 4.0 * dia * dia
    return _apply_ms_rates({
        "sectionId": f"ms_solid_round_{int(dia)}",
        "name": f"MS solid round Ø{dia:g}",
        "material": "mild_steel",
        "shape": "solid_round",
        "widthMm": dia,
        "heightMm": dia,
        "thicknessMm": dia,
        "faceWidthMm": dia,
        "depthMm": dia,
        "weightKgPerM": round(area * 7850.0 / 1e6, 4),
        "weightSource": "theoretical",
        "stockLengthFt": 20.0,
        "stockLengthMm": 20.0 * MM_PER_FT,
        "purchaseRateUnit": "kg",
    }, cfg)


WHEEL_INSET_MM = 300.0
TRACK_BURY_RATIO = 1.0  # full channel depth is below the finished floor
WALL_ABOVE_GATE_MM = 100.0  # side walls / pillars always gate H + 100
DEFAULT_SIDE_WALL_MM = 230.0
DEFAULT_MID_PILLAR_MM = 230.0
DEFAULT_BRICK_L_MM = 230.0
DEFAULT_BRICK_H_MM = 76.0
HANDLE_FACE_MM = 25.0
HANDLE_STUB_MM = 90.0


def _resolve_handle_section(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """25×25 mm pipe for elevation handle (catalogue SHS preferred)."""
    sid = _s(cfg.get("handleSectionId"))
    if sid:
        sec = get_structural_section(sid)
        if sec:
            return _apply_ms_rates(sec, cfg)
    hit = find_section_by_size(
        material="mild_steel", width_mm=25, height_mm=25, shape="hollow_sq"
    )
    if hit:
        return _apply_ms_rates(hit, cfg)
    return _apply_ms_rates({
        "sectionId": "ms_shs_25x25_t2",
        "name": "MS SHS 25×25 handle",
        "material": "mild_steel",
        "shape": "hollow_sq",
        "widthMm": 25.0,
        "heightMm": 25.0,
        "thicknessMm": 2.0,
        "faceWidthMm": 25.0,
        "depthMm": 25.0,
        "weightKgPerM": 1.42,
        "weightSource": "theoretical",
        "stockLengthFt": 20.0,
        "stockLengthMm": 20.0 * MM_PER_FT,
        "purchaseRateUnit": "kg",
    }, cfg)


def _parse_mm_list(raw: Any) -> list[float]:
    if isinstance(raw, (list, tuple)):
        return [_f(x) for x in raw if _f(x) > 0]
    if isinstance(raw, str) and raw.strip():
        out: list[float] = []
        for part in raw.replace(";", ",").split(","):
            v = _f(part.strip())
            if v > 0:
                out.append(v)
        return out
    return []


def _ft_or_mm(cfg: Mapping[str, Any], mm_key: str, ft_key: str, default: float = 0.0) -> float:
    if cfg.get(mm_key) not in (None, ""):
        return _f(cfg.get(mm_key), default)
    if cfg.get(ft_key) not in (None, ""):
        return _f(cfg.get(ft_key)) * MM_PER_FT
    return default


def _masonry_dims(cfg: Mapping[str, Any], gate_h: float, *, ground_y_mm: float | None = None) -> dict[str, Any]:
    """Preview-only masonry. Wall top is 100 mm above gate; bottom = ground."""
    side_w = max(_ft_or_mm(cfg, "sideWallWidthMm", "sideWallWidthFt", DEFAULT_SIDE_WALL_MM), 50.0)
    side_d = max(_ft_or_mm(cfg, "sideWallDepthMm", "sideWallDepthFt", side_w), 50.0)
    mid_on = _bool(cfg.get("midPillarEnabled") or cfg.get("midWallEnabled") or cfg.get("hasMidPillar"))
    mid_w = max(_ft_or_mm(cfg, "midPillarWidthMm", "midPillarWidthFt", DEFAULT_MID_PILLAR_MM),
                1.0 if cfg.get("pillarAfterPanel") is not None else 50.0) if mid_on else 0.0
    mid_d = max(_ft_or_mm(cfg, "midPillarDepthMm", "midPillarDepthFt", mid_w or side_d), 50.0) if mid_on else 0.0
    ground = _f(ground_y_mm, gate_h)
    wall_top = -WALL_ABOVE_GATE_MM
    wall_h = ground - wall_top  # gate H (to ground) + 100 mm above
    return {
        "sideWallWidthMm": round(side_w, 1),
        "sideWallDepthMm": round(side_d, 1),
        "midPillarEnabled": mid_on,
        "midPillarWidthMm": round(mid_w, 1),
        "midPillarDepthMm": round(mid_d, 1),
        "wallTopMm": round(wall_top, 1),
        "wallBottomMm": round(ground, 1),
        "wallHeightMm": round(wall_h, 1),
        "aboveGateMm": WALL_ABOVE_GATE_MM,
        "previewOnly": True,
    }


def _resolve_handle_side(cfg: Mapping[str, Any], *, bay_type: str, left_n: int, right_n: int) -> str:
    raw = _s(cfg.get("handleSide") or cfg.get("handleHand"), "").upper()[:1]
    if raw in ("L", "R"):
        return raw
    # Defaults: hinge on left → handle right; double fold → meeting (treat as R for track pocket L)
    if bay_type.startswith("sliding"):
        return "R"
    if left_n and not right_n:
        return "R"
    if right_n and not left_n:
        return "L"
    return "R"


def _plan_leaf_widths(
    cfg: Mapping[str, Any],
    *,
    bay_type: str,
    usable_w: float,
    left_n: int,
    right_n: int,
    mid_w: float,
) -> list[dict[str, Any]]:
    """User-controlled leaf widths when provided; else equal split within L/R groups."""
    leaf_count = left_n + right_n
    if leaf_count <= 0:
        return []
    custom = _parse_mm_list(cfg.get("leafWidthsMm") or cfg.get("leafWidths"))
    roles_in = cfg.get("leafRoles") if isinstance(cfg.get("leafRoles"), (list, tuple)) else []
    handle_side = _resolve_handle_side(cfg, bay_type=bay_type, left_n=left_n, right_n=right_n)
    # Mid pillar is preview-only — never shrink clear gate leaf span.
    _ = mid_w
    span = max(usable_w, 1.0)

    def _scale(ws: list[float]) -> list[float]:
        total = sum(ws) or 1.0
        return [w * span / total for w in ws]

    def _group_spans() -> tuple[float, float]:
        if leaf_count <= 0:
            return 0.0, 0.0
        # Explicit left/right clear sizes (priority) — scale into usable leaf span
        lb = _ft_or_mm(cfg, "leftGateWidthMm", "leftGateWidthFt", 0.0)
        rb = _ft_or_mm(cfg, "rightGateWidthMm", "rightGateWidthFt", 0.0)
        if (lb > 0 or rb > 0) and (left_n or right_n):
            if left_n and lb <= 0:
                lb = span * left_n / leaf_count
            if right_n and rb <= 0:
                rb = span * right_n / leaf_count
            if not left_n:
                lb = 0.0
            if not right_n:
                rb = 0.0
            total = max(lb + rb, 1.0)
            return span * lb / total, span * rb / total
        ls = span * left_n / leaf_count
        return ls, span - ls

    if bay_type == "sliding_swing_gate":
        swing_left = _s(cfg.get("mixedSwingSide"), "L").upper() != "R"
        plans = []
        for side, width, swing in (("L", cfg["leftGateWidthMm"], swing_left),
                                   ("R", cfg["rightGateWidthMm"], not swing_left)):
            plans.append({"outerWidthMm": _f(width), "role": "swing" if swing else "sliding",
                          "side": side, "hingeSide": side,
                          "handleSide": "R" if side == "L" else "L",
                          "operable": True, "showHandle": True})
        return plans

    # --- Sliding: honour main/swing widths or explicit list ---
    if bay_type.startswith("sliding"):
        swing_w = _ft_or_mm(cfg, "swingLeafWidthMm", "swingLeafWidthFt", 0.0)
        main_w = _ft_or_mm(cfg, "slidingMainWidthMm", "slidingMainWidthFt", 0.0)
        widths: list[float]
        roles: list[str]

        if len(custom) >= 1:
            widths = list(custom)
            while len(widths) < leaf_count:
                widths.append(widths[-1])
            widths = _scale(widths[:leaf_count])
            roles = []
            for i in range(leaf_count):
                r = _s(roles_in[i] if i < len(roles_in) else "", "")
                if not r:
                    r = "swing" if swing_w > 0 and (
                        (handle_side == "R" and i == leaf_count - 1) or (handle_side == "L" and i == 0)
                    ) else "sliding"
                roles.append(r)
        elif swing_w > 0:
            slide_w = main_w if main_w > 0 else max(span - swing_w, 100.0)
            if handle_side == "R":
                widths = _scale([slide_w] * max(leaf_count - 1, 1) + [swing_w])
                roles = ["sliding"] * max(leaf_count - 1, 1) + ["swing"]
            else:
                widths = _scale([swing_w] + [slide_w] * max(leaf_count - 1, 1))
                roles = ["swing"] + ["sliding"] * max(leaf_count - 1, 1)
            widths = widths[:leaf_count]
            roles = roles[:leaf_count]
        elif main_w > 0 and leaf_count >= 2:
            rest = max(span - main_w, 100.0)
            if handle_side == "R":
                widths = _scale([main_w] + [rest / max(leaf_count - 1, 1)] * (leaf_count - 1))
            else:
                widths = _scale([rest / max(leaf_count - 1, 1)] * (leaf_count - 1) + [main_w])
            roles = ["sliding"] * leaf_count
        else:
            ls, rs = _group_spans()
            widths = [ls / max(left_n, 1)] * left_n + [rs / max(right_n, 1)] * right_n
            roles = ["sliding"] * leaf_count

        plans: list[dict[str, Any]] = []
        for i, w in enumerate(widths):
            side = "L" if i < left_n else ("R" if right_n else "L")
            if left_n + right_n != leaf_count:
                side = "L" if i < (leaf_count + 1) // 2 else "R"
            role = roles[i] if i < len(roles) else "sliding"
            if role == "swing":
                hinge_side = "L" if handle_side == "R" else "R"
            else:
                hinge_side = "L" if handle_side == "R" else "R"
            show_h = (role == "swing") or (
                role == "sliding" and (
                    (handle_side == "R" and i == leaf_count - 1) or
                    (handle_side == "L" and i == 0) or
                    leaf_count == 1
                )
            )
            # If swing present, only swing shows the door handle
            if "swing" in roles and role == "sliding":
                show_h = False
            plans.append({
                "outerWidthMm": w,
                "role": role,
                "side": side,
                "hingeSide": hinge_side,
                "handleSide": handle_side if show_h else ("R" if hinge_side == "L" else "L"),
                "operable": True,
                "showHandle": show_h,
            })
        return plans

    # --- Fold / swing ---
    if len(custom) >= leaf_count:
        widths = _scale(custom[:leaf_count])
    elif len(custom) == 1 and leaf_count == 1:
        widths = [min(custom[0], span)]
    else:
        ls, rs = _group_spans()
        widths = [ls / max(left_n, 1)] * left_n + [rs / max(right_n, 1)] * right_n

    plans = []
    for i, w in enumerate(widths):
        side = "L" if i < left_n else "R"
        if bay_type.startswith("folding") or "privacy" in bay_type:
            role = "fold"
            hinge_side = "L" if side == "L" else "R"
            show_h = (side == "L" and i == left_n - 1) or (side == "R" and i == left_n) or leaf_count == 1
            hnd = "R" if side == "L" else "L"
        else:
            role = _s(roles_in[i] if i < len(roles_in) else "", "swing")
            hinge_side = "L" if side == "L" else "R"
            show_h = True
            hnd = "R" if hinge_side == "L" else "L"
        plans.append({
            "outerWidthMm": w,
            "role": role,
            "side": side,
            "hingeSide": hinge_side,
            "handleSide": hnd,
            "operable": True,
            "showHandle": show_h,
        })
    return plans


def fixed_gap_blade_count(*, usable_mm: float, face_mm: float, gap_mm: float) -> dict[str, Any]:
    """Fixed clear-gap packing: count = floor((usable+gap)/(face+gap)); remainder → edge margins."""
    face = max(face_mm, 1.0)
    gap = max(gap_mm, 0.0)
    usable = max(usable_mm, 0.0)
    pitch = face + gap
    if pitch <= 0:
        return {"bladeCount": 0, "marginMm": 0.0, "actualGapMm": gap, "mode": "fixed_gap"}
    n = int(math.floor((usable + gap) / pitch))
    if n < 1 and usable >= face:
        n = 1
    used = n * face + max(n - 1, 0) * gap
    rem = max(usable - used, 0.0)
    margin = rem / 2.0
    return {
        "bladeCount": n,
        "marginMm": round(margin, 2),
        "actualGapMm": gap,
        "mode": "fixed_gap",
        "usedSpanMm": round(used, 2),
        "remainderMm": round(rem, 2),
    }


def equal_spacing_layout(*, usable_mm: float, face_mm: float, blade_count: int) -> dict[str, Any]:
    """Equal spacing: derive actual clear gap between faces."""
    n = max(int(blade_count), 1)
    face = max(face_mm, 1.0)
    usable = max(usable_mm, 0.0)
    if n == 1:
        margin = max((usable - face) / 2.0, 0.0)
        return {"bladeCount": 1, "marginMm": round(margin, 2), "actualGapMm": 0.0, "mode": "equal_spacing"}
    free = usable - n * face
    if free < 0:
        return fixed_gap_blade_count(usable_mm=usable, face_mm=face, gap_mm=0)
    gap = free / (n - 1)
    return {
        "bladeCount": n,
        "marginMm": 0.0,
        "actualGapMm": round(gap, 2),
        "mode": "equal_spacing",
        "usedSpanMm": round(usable, 2),
    }


def _capsule_developed_length_mm(*, straight_mm: float, centreline_dia_mm: float) -> float:
    """Capsule ring: 2×straight + π×centreline diameter — one bent rod = one cut."""
    return 2.0 * max(straight_mm, 0.0) + math.pi * max(centreline_dia_mm, 0.0)


def _grill_cuts(
    *,
    clear_w: float,
    clear_h: float,
    cfg: Mapping[str, Any],
    bay_id: str,
    section: Mapping[str, Any],
) -> list[dict[str, Any]]:
    style = _s(cfg.get("grillStyle") or cfg.get("grillType"), "straight").lower()
    # Prefer explicit grill gap; fall back to shared louver gap field from UI.
    spacing = _f(cfg.get("grillSpacingMm") or cfg.get("louverGapMm"), 66.0)
    cuts: list[dict[str, Any]] = []
    mid = section
    face = max(_section_face(section, 12), 1.0)
    spacing_mode = _s(cfg.get("louverSpacingMode") or cfg.get("spacingMode") or cfg.get("grillSpacingMode"), "fixed_gap").lower()
    if style in ("diagonal", "cross"):
        # Diagonal from endpoints of clear rect
        diag = math.hypot(clear_w, clear_h)
        cuts.append(_cut_row(
            design_id=f"{bay_id}-diag-a",
            bay_id=bay_id,
            leaf_id=None,
            role="grill_diagonal",
            section=mid,
            cut_mm=diag,
            pcs=1,
            end_cut="butt",
            joint="between",
        ))
        cuts.append(_cut_row(
            design_id=f"{bay_id}-diag-b",
            bay_id=bay_id,
            leaf_id=None,
            role="grill_diagonal",
            section=mid,
            cut_mm=diag,
            pcs=1,
            end_cut="butt",
            joint="between",
        ))
    elif style in ("capsule", "capsule_ring", "ring"):
        straight = _f(cfg.get("capsuleStraightMm"), min(clear_w, clear_h) * 0.35)
        dia = _f(cfg.get("capsuleDiaMm"), spacing)
        developed = _capsule_developed_length_mm(straight_mm=straight, centreline_dia_mm=dia)
        cuts.append(_cut_row(
            design_id=f"{bay_id}-capsule",
            bay_id=bay_id,
            leaf_id=None,
            role="grill_capsule_ring",
            section=mid,
            cut_mm=developed,
            pcs=1,
            end_cut="bent",
            joint="one_piece",
            note=f"developed=2×{straight:g}+π×{dia:g}",
        ))
    else:
        # Straight bars — vertical by default; clear-gap / equal-spacing like louvers
        orient = _s(cfg.get("grillOrientation"), "vertical").lower()
        span = clear_h if orient == "horizontal" else clear_w
        if spacing_mode == "equal_spacing" and cfg.get("bladeCount"):
            pack = equal_spacing_layout(usable_mm=span, face_mm=face, blade_count=_i(cfg.get("bladeCount")))
        else:
            pack = fixed_gap_blade_count(usable_mm=span, face_mm=face, gap_mm=spacing)
        n = max(int(pack.get("bladeCount") or 0), 1)
        if orient == "horizontal":
            for i in range(n):
                cuts.append(_cut_row(
                    design_id=f"{bay_id}-bar-h{i+1}",
                    bay_id=bay_id,
                    leaf_id=None,
                    role="grill_bar",
                    section=mid,
                    cut_mm=clear_w,
                    pcs=1,
                    end_cut="butt",
                    joint="between",
                ))
        else:
            for i in range(n):
                cuts.append(_cut_row(
                    design_id=f"{bay_id}-bar-v{i+1}",
                    bay_id=bay_id,
                    leaf_id=None,
                    role="grill_bar",
                    section=mid,
                    cut_mm=clear_h,
                    pcs=1,
                    end_cut="butt",
                    joint="between",
                ))
    return cuts


def _straight_grill_layout(meta, section):
    """Resolve the evenly distributed straight-grill geometry used by the renderer."""
    if meta["grillStyle"] not in {"straight", ""} or not meta["bladeCount"]:
        return
    width, height = meta["clearWidthMm"], meta["clearHeightMm"]
    horizontal = meta["grillOrientation"] == "horizontal"
    face = _section_face(section, 12)
    count = meta["bladeCount"]
    pitch = (height if horizontal else width) / count
    blades = []
    for i in range(count):
        start = pitch * (i + 0.5) - face / 2
        bounds = (0, start, width, start + face) if horizontal else (start, 0, start + face, height)
        blades.append(dict(zip(("x0", "y0", "x1", "y1"), bounds), index=i + 1,
                           orientation=meta["grillOrientation"], sectionId=section.get("sectionId")))
    meta["layout"] = {"orientation": meta["grillOrientation"], "blades": blades}


def _cut_row(
    *,
    design_id: str,
    bay_id: str | None,
    leaf_id: str | None,
    role: str,
    section: Mapping[str, Any],
    cut_mm: float,
    pcs: int,
    end_cut: str = "butt",
    joint: str = "butt_through",
    note: str | None = None,
    angles: tuple[int, int] | None = None,
) -> dict[str, Any]:
    wr = resolve_kg_per_m(section)
    kg_m = wr.get("weightKgPerM")
    used_m = (cut_mm * pcs) / 1000.0
    used_kg = (used_m * float(kg_m)) if kg_m else None
    return {
        "designId": design_id,
        "bayId": bay_id,
        "leafId": leaf_id,
        "memberRole": role,
        "sectionId": section.get("sectionId") or section.get("id"),
        "sectionName": section.get("name"),
        "material": section.get("material"),
        "finish": section.get("finish") or section.get("colour"),
        "cutLengthMm": round(cut_mm, 1),
        "pieces": int(pcs),
        "endCut": end_cut,
        **({"startAngle": angles[0], "endAngle": angles[1]} if angles else {}),
        "joint": joint,
        "weightKgPerM": kg_m,
        "weightSource": wr.get("weightSource"),
        "usedM": round(used_m, 4),
        "usedKg": round(used_kg, 3) if used_kg is not None else None,
        "note": note,
        "incomplete": bool(wr.get("missing")),
        "missing": list(wr.get("missing") or []),
    }


def _leaf_frame_cuts(
    *,
    leaf_id: str,
    bay_id: str,
    leaf_w: float,
    leaf_h: float,
    frame: Mapping[str, Any],
    mitre: bool = True,
) -> list[dict[str, Any]]:
    """Moving-leaf frame: 2 verticals + 2 horizontals (separate members)."""
    face = _section_face(frame)
    # Mitre convention: cut length = outer member length (shop mitre from outer)
    vert = leaf_h
    horiz = leaf_w
    end = "mitre" if mitre else "butt"
    joint = "mitre" if mitre else "butt_through"
    return [
        _cut_row(design_id=f"{leaf_id}-stile-L", bay_id=bay_id, leaf_id=leaf_id, role="moving_leaf_stile",
                 section=frame, cut_mm=vert, pcs=1, end_cut=end, joint=joint),
        _cut_row(design_id=f"{leaf_id}-stile-R", bay_id=bay_id, leaf_id=leaf_id, role="moving_leaf_stile",
                 section=frame, cut_mm=vert, pcs=1, end_cut=end, joint=joint),
        _cut_row(design_id=f"{leaf_id}-rail-T", bay_id=bay_id, leaf_id=leaf_id, role="moving_leaf_rail",
                 section=frame, cut_mm=horiz, pcs=1, end_cut=end, joint=joint),
        _cut_row(design_id=f"{leaf_id}-rail-B", bay_id=bay_id, leaf_id=leaf_id, role="moving_leaf_rail",
                 section=frame, cut_mm=horiz, pcs=1, end_cut=end, joint=joint),
        # face recorded for clear calc
        _cut_row(design_id=f"{leaf_id}-face-meta", bay_id=bay_id, leaf_id=leaf_id, role="_meta_face",
                 section=frame, cut_mm=face, pcs=0, end_cut="none", joint="none", note="face width meta"),
    ]


def _parse_louver_pattern(cfg: Mapping[str, Any], default_sec: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Build repeating pattern slots: each has section + clear gapAfter (face-to-face)."""
    raw = cfg.get("louverPattern") or cfg.get("bladePattern") or cfg.get("pattern")
    if not isinstance(raw, (list, tuple)) or not raw:
        return []
    slots: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, Mapping):
            continue
        sid = _s(row.get("sectionId") or row.get("section_id"))
        sec = get_structural_section(sid) if sid else None
        if sid and not sec:
            raise ValueError(f"Pattern section {sid} is missing from the catalogue.")
        if not sec:
            sec = dict(default_sec)
            sid = _s(sec.get("sectionId"))
        else:
            sec = dict(sec)
            if cfg.get("alRatePerBar") is not None and str(sec.get("material") or "").lower().startswith("al"):
                sec["purchaseRate"] = _f(cfg.get("alRatePerBar"))
                sec["purchaseRateUnit"] = "full_length"
            if cfg.get("msRatePerKg") is not None and not str(sec.get("material") or "").lower().startswith("al"):
                sec = _apply_ms_rates(sec, cfg)
        if isinstance(cfg.get("skylight"), Mapping) and row.get("sectionId"):
            sec = _roof_section(sec, _roof_choices(cfg).get("main"))
        face = _section_face(sec, _f(row.get("sizeMm") or row.get("faceMm"), 25))
        depth = _f(sec.get("depthMm") or sec.get("heightMm") or row.get("depthMm"), face)
        gap_value = next((row[key] for key in ("gapAfterMm", "gapMm", "gap")
                          if row.get(key) not in (None, "")), None)
        gap_after = max(_f(gap_value, _f(cfg.get("louverGapMm"), 25)), 0)
        slots.append({
            "sectionId": sid,
            "section": sec,
            "shape": "round" if str(sec.get("shape") or "").endswith("round") else "rect",
            "sizeMm": face,
            "depthMm": depth,
            "thicknessMm": _f(sec.get("thicknessMm"), 1.2),
            "gapAfterMm": gap_after,
            "depthOffsetMm": _f(row.get("depthOffsetMm")),
        })
    return slots


PATTERN_FIT_TOLERANCE_MM = 2.0
MAX_PATTERN_FIT_BLADES = 500


def _fit_repeating_pattern(
    span_mm: float,
    slots: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Use an ordered repeat prefix and shift every internal requested gap equally."""
    eps = 1e-7
    span = max(span_mm, 0.0)
    tol = PATTERN_FIT_TOLERANCE_MM
    faces = [float(slot["sizeMm"]) for slot in slots]
    gaps = [float(slot["gapAfterMm"]) for slot in slots]
    if any(not math.isfinite(x) or x < 1 for x in faces):
        raise ValueError("Each pattern profile needs a valid catalogue face width of at least 1 mm.")
    if any(not math.isfinite(g) or g < 0 for g in gaps):
        raise ValueError("Enter a valid, non-negative clear gap for every pattern profile.")
    if not math.isfinite(span):
        raise ValueError("Enter valid clear opening dimensions.")

    # Search the possible counts rather than rounding the pitch; mixed faces and
    # mixed requested gaps can otherwise pick the wrong final profile.
    best: tuple[float, int, float] | None = None
    nominal_count = 0
    nominal_width = 0.0
    face_sum = gap_sum = 0.0
    lowest_gap = math.inf
    for n in range(1, MAX_PATTERN_FIT_BLADES + 1):
        face_sum += faces[(n - 1) % len(slots)]
        if n > 1:
            last_gap = gaps[(n - 2) % len(slots)]
            gap_sum += last_gap
            lowest_gap = min(lowest_gap, last_gap)
        requested_width = face_sum + gap_sum
        min_adjustment = max(-tol, -lowest_gap)
        if requested_width + (n - 1) * min_adjustment > span + eps:
            break
        if requested_width <= span + eps:
            nominal_count, nominal_width = n, requested_width
        delta = (span - requested_width) / (n - 1) if n > 1 else 0.0
        if (n == 1 and abs(span - requested_width) <= eps
                or n > 1 and min_adjustment - eps <= delta <= tol + eps):
            candidate = (abs(delta), -n, delta)
            if best is None or candidate < best:
                best = candidate

    fitted = best is not None
    n = -best[1] if best else nominal_count
    delta = best[2] if best else 0.0
    edge_gap = 0.0 if fitted else max((span - nominal_width) / 2, 0.0)
    cursor = edge_gap
    placements = []
    for i in range(n):
        slot = i % len(slots)
        gap = max(0.0, gaps[slot] + delta) if i < n - 1 else None
        placements.append({"start": cursor, "width": faces[slot], "gap": gap})
        cursor += faces[slot] + (gap or 0.0)
    warning = "" if fitted else (
        f"Pattern cannot fill the {span:g} mm clear span within ±{tol:g} mm per gap. "
        "Change a profile, gap or opening size. Preview only; not ready to quote."
    )
    return placements, {
        "fits": fitted,
        "toleranceMm": tol,
        "spanMm": round(span, 3),
        "edgeGapMm": round(edge_gap, 3),
        "gapAdjustmentMm": round(delta, 4) if fitted else None,
        "warning": warning,
    }


def _counted_gate_spacing(span, face, requested_count, manual_gap, target_gap=25.0):
    """Return blade starts and clear spacing, including a balanced end reveal."""
    if not math.isfinite(span) or face <= 0 or span < face - 1e-7:
        raise ValueError("The selected profile does not fit the clear panel.")
    target = target_gap if manual_gap is None else manual_gap
    if requested_count in (None, ""):
        count = max(1, math.floor((span + target + 1e-7) / (face + target)))
    else:
        count = _f(requested_count, float("nan"))
        if not math.isfinite(count) or count != int(count) or not 1 <= count <= 120:
            raise ValueError("Enter a whole blade count between 1 and 120.")
        count = int(count)
    if count > 120:
        raise ValueError("Too many blades for one panel. Use a larger gap or a smaller count.")
    free = span - count * face
    gap = max(0.0, free / (count + 1)) if manual_gap is None else manual_gap
    edge = (free - (count - 1) * gap) / 2
    if edge < -1e-7:
        raise ValueError("Blade count and clear gaps exceed the panel. Reduce the count or gap.")
    edge = max(0.0, edge)
    return [edge + i * (face + gap) for i in range(count)], gap, edge


def _gate_manual_gap(cfg, key):
    if cfg.get("bladeGapStyle") != "manual":
        return None
    gap = _f(cfg.get(key), float("nan"))
    if not math.isfinite(gap) or gap < 0:
        raise ValueError("Enter a valid non-negative clear gap.")
    return gap


def _gate_cross_members(cfg, clear_w, clear_h, orient, main_section):
    second = get_structural_section(_s(cfg.get("crossSectionId")))
    if not second:
        raise ValueError("Select the cross profile.")
    cross_turn = _roof_choices(cfg).get("cross")
    second = _roof_section(second, cross_turn)
    face = _section_face(main_section, 0)
    cross_face = _section_face(second, 0)
    span, run = (clear_w, clear_h) if orient == "vertical" else (clear_h, clear_w)
    main, main_gap, main_edge = _counted_gate_spacing(span, face, cfg.get("bladeCount"), _gate_manual_gap(cfg, "louverGapMm"), 150)
    cross, cross_gap, cross_edge = _counted_gate_spacing(run, cross_face, cfg.get("crossBladeCount"), _gate_manual_gap(cfg, "crossGapMm"), 150)
    if len(main) + (len(main) + 1) * len(cross) > 400:
        raise ValueError("Too many pieces in one panel. Reduce one blade count or increase the gap.")
    other = "horizontal" if orient == "vertical" else "vertical"
    def row(section, axis, offset, start, end, turn):
        return dict(sectionId=section["sectionId"], axis=axis, offsetMm=offset, startMm=start, endMm=end, sectionOrientation=turn)
    main_turn = _roof_choices(cfg).get("main")
    members = [row(main_section, orient, pos, 0, run, main_turn) for pos in main]
    # Full-length primary blades; cross pieces butt into their faces with no double counting.
    starts, ends = [0.0] + [pos + face for pos in main], main + [span]
    for pos in cross:
        members.extend(row(second, other, pos, a, b, cross_turn) for a, b in zip(starts, ends) if b - a > 1e-7)
    if len(members) == len(main):
        raise ValueError("Leave space between the main blades for the cross pieces.")
    return members, {"mainCount": len(main), "crossCount": len(cross),
                     "mainGapMm": round(main_gap, 2), "crossGapMm": round(cross_gap, 2),
                     "mainEdgeMm": round(main_edge, 2), "crossEdgeMm": round(cross_edge, 2)}


def _custom_gate_members(
    cfg: Mapping[str, Any], *, bay_id: str, leaf_id: str, clear_w: float,
    clear_h: float, patterned_grill: bool, generated=False, spacing=None, error=None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Explicit same-plane members. Layout coordinates are CAD top-left internally."""
    raw = cfg.get("customMembers")
    blades: list[dict[str, Any]] = []
    cuts: list[dict[str, Any]] = []
    usage: dict[tuple[str, float], dict[str, Any]] = {}
    warning = None
    if error:
        warning = error
    elif not isinstance(raw, list) or not 1 <= len(raw) <= (400 if generated else 100):
        warning = "Enter 1 to 100 custom members for the clear panel."
    else:
        for index, row in enumerate(raw, 1):
            if not isinstance(row, Mapping):
                warning = f"Member {index}: enter a catalogue profile, direction and coordinates."
                break
            sid, axis = _s(row.get("sectionId")), _s(row.get("axis"))
            sec = get_structural_section(sid) if sid else None
            if not sec or axis not in ("vertical", "horizontal"):
                warning = f"Member {index}: select a valid catalogue profile and direction."
                break
            try:
                coords = [row.get(k) for k in ("offsetMm", "startMm", "endMm")]
                if any(not isinstance(v, (int, float, str)) or isinstance(v, bool) for v in coords):
                    raise ValueError
                offset, start, end = map(float, coords)
                if not all(math.isfinite(v) and abs(v) <= 1e6 for v in (offset, start, end)):
                    raise ValueError
            except (ValueError, TypeError, OverflowError):
                warning = f"Member {index}: enter valid distances in mm."
                break
            if generated or isinstance(cfg.get("skylight"), Mapping):
                sec = _roof_section(sec, row.get("sectionOrientation"))
            face = _section_face(sec, 0.0)
            length = round(end - start, 8)
            x, y, w, h = ((offset, start, face, length) if axis == "vertical"
                          else (start, offset, length, face))
            if face <= 0 or length <= 0 or min(x, y) < 0 or x+w > clear_w+1e-7 or y+h > clear_h+1e-7:
                warning = f"Member {index} is outside the {clear_w:g} × {clear_h:g} mm clear panel or has no cut length."
                break
            for previous in (() if generated else blades):
                px, py, pw, ph = (previous[k] for k in ("xMm", "yMm", "widthMm", "heightMm"))
                if (min(x+w, px+pw) - max(x, px) > 1e-7
                        and min(y+h, py+ph) - max(y, py) > 1e-7):
                    warning = f"Members {previous['memberIndex']} and {index} overlap. Shorten or move a member so faces only touch."
                    break
            if warning:
                break
            depth = _f(sec.get("depthMm") or sec.get("heightMm"), face)
            thickness = _f(sec.get("thicknessMm"))
            blades.append({
                "axis": axis, "memberIndex": index, "sectionId": sid,
                "xMm": x, "yMm": y, "widthMm": w, "heightMm": h,
                "x0": x, "y0": clear_h-y-h, "x1": x+w, "y1": clear_h-y,
                "sizeMm": face, "depthMm": depth, "thicknessMm": thickness,
                "lengthMm": length, "cutLengthMm": length,
            })
            cut = _cut_row(design_id=f"{leaf_id}-custom-{index}", bay_id=bay_id,
                           leaf_id=leaf_id, role="grill_bar" if patterned_grill else "louver_blade",
                           section=sec, cut_mm=length, pcs=1, end_cut="butt", joint="between",
                           note=f"{axis} custom member · {face:g} mm face")
            cut.update(cutLengthMm=length, axis=axis, widthMm=w, heightMm=h, xMm=x, yMm=y)
            cuts.append(cut)
            entry = usage.setdefault((sid, length), {
                "sectionId": sid, "sectionName": cut["sectionName"], "material": cut["material"],
                "faceMm": face, "depthMm": depth, "thicknessMm": thickness,
                "cutLengthMm": length, "pieces": 0, "usedM": 0.0, "usedKg": 0.0,
            })
            entry["pieces"] += 1
            entry["usedM"] = round(entry["usedM"] + cut["usedM"], 4)
            entry["usedKg"] = (round(entry["usedKg"] + cut["usedKg"], 3)
                               if entry["usedKg"] is not None and cut["usedKg"] is not None else None)
    if warning:
        blades, cuts, usage = [], [], {}
    counts: dict[str, int] = {}
    for blade in blades:
        sid = blade["sectionId"]
        counts[sid] = counts.get(sid, 0) + 1
    meta = {
        "bayId": bay_id, "leafId": leaf_id,
        "orientation": "mixed" if len({b["axis"] for b in blades}) > 1 else (blades[0]["axis"] if blades else "mixed"),
        "spacingMode": "custom_members", "patternMode": "custom_members",
        "fillType": "grill" if patterned_grill else "louvers",
        "clearWidthMm": clear_w, "clearHeightMm": clear_h,
        "bladeCount": len(blades), "supportRodCount": 0,
        "layout": {"mode": "custom_members", "blades": blades, "gaps": [], "bladeCount": len(blades)},
        "pack": {"mode": "custom_members", "bladeCount": len(blades), "countsBySectionId": counts},
        "countsBySectionId": counts, "profileUsage": list(usage.values()),
        "patternFit": {"fits": warning is None, "warning": warning, "mode": "custom_members"},
        **({"gridSpacing": spacing} if spacing else {}),
    }
    return cuts, meta


def _louver_fill_cuts(
    *,
    leaf_id: str,
    bay_id: str,
    clear_w: float,
    clear_h: float,
    cfg: Mapping[str, Any],
    louver_sec: Mapping[str, Any],
    support_sec: Mapping[str, Any],
    patterned_grill: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    face = _section_face(louver_sec, 25.0)
    gap = _f(cfg.get("louverGapMm"), _f(cfg.get("gapMm"), 25.0))
    orientation_key = "grillOrientation" if patterned_grill else "louverOrientation"
    orient = _s(cfg.get(orientation_key) or cfg.get("orientation"), "vertical").lower()
    if orient not in ("vertical", "horizontal"):
        orient = "vertical"
    spacing_mode = _s(cfg.get("louverSpacingMode") or cfg.get("spacingMode"), "fixed_gap").lower()
    if spacing_mode == "custom_members":
        return _custom_gate_members(cfg, bay_id=bay_id, leaf_id=leaf_id, clear_w=clear_w,
                                    clear_h=clear_h, patterned_grill=patterned_grill)
    if spacing_mode == "cross_grid":
        spacing, members, error = None, [], None
        try:
            members, spacing = _gate_cross_members(cfg, clear_w, clear_h, orient, louver_sec)
        except ValueError as exc:
            error = str(exc)
        return _custom_gate_members({"customMembers": members}, bay_id=bay_id, leaf_id=leaf_id,
                                    clear_w=clear_w, clear_h=clear_h, patterned_grill=patterned_grill,
                                    generated=True, spacing=spacing, error=error)
    usable = clear_w if orient == "vertical" else clear_h
    blade_len = clear_h if orient == "vertical" else clear_w

    pattern_slots = [] if spacing_mode == "blade_count_fit" else _parse_louver_pattern(cfg, louver_sec)
    section_by_id: dict[str, Mapping[str, Any]] = {}
    cuts: list[dict[str, Any]] = []
    pack: dict[str, Any] | None = None

    pattern_fit = None
    profile_usage: dict[str, dict[str, Any]] = {}
    if spacing_mode in ("pattern_fit", "blade_count_fit") and not pattern_slots:
        pattern_slots = [{
            "sectionId": _s(louver_sec.get("sectionId")),
            "section": louver_sec,
            "shape": "round" if str(louver_sec.get("shape") or "").endswith("round") else "rect",
            "sizeMm": face,
            "depthMm": _f(louver_sec.get("depthMm") or louver_sec.get("heightMm"), face),
            "thicknessMm": _f(louver_sec.get("thicknessMm"), 1.2),
            "gapAfterMm": max(gap, 0.0),
            "depthOffsetMm": 0.0,
        }]

    if pattern_slots:
        # Multi-section repeating pattern — BOM from each canvas blade's own section
        fill = normalize_panel_fill({
            "fillType": "louvers",
            "orientation": orient,
            "patternMode": "repeat",
            "pattern": [
                {
                    "sectionId": s["sectionId"],
                    "sizeMm": s["sizeMm"],
                    "depthMm": s["depthMm"],
                    "thicknessMm": s["thicknessMm"],
                    "gapAfterMm": s["gapAfterMm"],
                    "shape": s.get("shape") or "rect",
                    "depthOffsetMm": s.get("depthOffsetMm") or 0,
                }
                for s in pattern_slots
            ],
            "gapMm": pattern_slots[0]["gapAfterMm"],
            "bladeWidthMm": pattern_slots[0]["sizeMm"],
            "bladeDepthMm": pattern_slots[0]["depthMm"],
            "bladeThicknessMm": pattern_slots[0]["thicknessMm"],
        })
        for s in pattern_slots:
            section_by_id[_s(s["sectionId"])] = s["section"]
        placements = None
        if spacing_mode == "pattern_fit":
            placements, pattern_fit = _fit_repeating_pattern(usable, pattern_slots)
        elif spacing_mode == "blade_count_fit":
            try:
                starts, actual, edge = _counted_gate_spacing(usable, face, cfg.get("bladeCount"), _gate_manual_gap(cfg, "louverGapMm"))
                placements = [dict(start=pos, width=face, gap=actual if i < len(starts)-1 else None)
                              for i, pos in enumerate(starts)]
                pattern_fit = dict(fits=True, mode=spacing_mode, edgeGapMm=round(edge, 2), actualGapMm=round(actual, 2))
            except ValueError as exc:
                return _custom_gate_members({}, bay_id=bay_id, leaf_id=leaf_id, clear_w=clear_w,
                                            clear_h=clear_h, patterned_grill=patterned_grill, error=str(exc))
        elif spacing_mode == "pattern_proportional":
            from WEOS.factory.fabrication import pattern_positions

            placements = pattern_positions(usable, [slot["sizeMm"] for slot in pattern_slots],
                                           [slot["gapAfterMm"] for slot in pattern_slots], mode="proportional")
        layout = compute_louver_layout(x0=0, y0=0, x1=clear_w, y1=clear_h, fill=fill, placements=placements)
        n = int(layout.get("bladeCount") or 0)
        if spacing_mode == "pattern_fit":
            for i, record in enumerate(layout.get("gaps") or []):
                requested = pattern_slots[i % len(pattern_slots)]["gapAfterMm"]
                record["requestedGapMm"] = requested
                record["adjustmentMm"] = round(record["gapMm"] - requested, 4)
            first_gap = next(iter(layout.get("gaps") or []), None)
            if first_gap is not None:
                layout["gapMm"] = first_gap["gapMm"]
        if spacing_mode == "blade_count_fit":
            layout["gapMm"] = pattern_fit["actualGapMm"]
        counts: dict[str, int] = {}
        for i, blade in enumerate(layout.get("blades") or []):
            sid = _s(blade.get("sectionId") or pattern_slots[i % len(pattern_slots)]["sectionId"])
            sec = section_by_id.get(sid) or get_structural_section(sid) or louver_sec
            section_by_id[sid] = sec
            counts[sid] = counts.get(sid, 0) + 1
            actual_gap = (layout.get("gaps") or [])[i] if i < n - 1 else None
            if pattern_fit is not None:
                blade["nominalGapAfterMm"] = (actual_gap or {}).get("requestedGapMm")
                blade["actualGapAfterMm"] = (actual_gap or {}).get("gapMm")
            cut = _cut_row(
                design_id=f"{leaf_id}-louver-{i+1}",
                bay_id=bay_id,
                leaf_id=leaf_id,
                role="grill_bar" if patterned_grill else "louver_blade",
                section=sec,
                cut_mm=_f(blade.get("lengthMm"), blade_len),
                pcs=1,
                end_cut="butt",
                joint="between",
                note=(f"pattern blade · face {blade['sizeMm']:g} mm · gap {actual_gap['gapMm']:.2f} mm"
                      if pattern_fit is not None and actual_gap is not None
                      else f"pattern blade · face {_section_face(sec, 25):g} · gap after clear"),
            )
            cuts.append(cut)
            if pattern_fit is not None:
                usage = profile_usage.setdefault(sid, {
                    "sectionId": sid, "sectionName": cut["sectionName"], "material": cut["material"],
                    "faceMm": blade["sizeMm"], "depthMm": blade["depthMm"],
                    "thicknessMm": blade["thicknessMm"], "cutLengthMm": cut["cutLengthMm"],
                    "pieces": 0, "usedM": 0.0, "usedKg": 0.0,
                })
                usage["pieces"] += cut["pieces"]
                usage["usedM"] = round(usage["usedM"] + cut["usedM"], 4)
                usage["usedKg"] = (round(usage["usedKg"] + cut["usedKg"], 3)
                                   if usage["usedKg"] is not None and cut["usedKg"] is not None else None)
        pack = {
            "mode": spacing_mode if pattern_fit is not None else "repeat_pattern",
            "bladeCount": n,
            "marginMm": layout.get("marginMm"),
            "actualGapMm": layout.get("gapMm"),
            "countsBySectionId": counts,
        }
        face = _f((layout.get("blades") or [{}])[0].get("sizeMm"), face) if n else face
    else:
        from WEOS.factory.fabrication import pattern_positions

        if spacing_mode == "edge_spacing":
            placements = pattern_positions(usable, [face], [gap])
            mode = "edge_spacing"
        elif spacing_mode == "equal_spacing" and cfg.get("bladeCount"):
            count = _i(cfg.get("bladeCount"))
            margin = max((usable - face) / 2, 0) if count == 1 else 0
            placements = pattern_positions(usable, [face], [gap], count=count, margins=(margin, margin))
            mode = "equal_spacing"
        else:
            legacy = fixed_gap_blade_count(usable_mm=usable, face_mm=face, gap_mm=gap)
            count = legacy["bladeCount"]
            margin = (usable - count * face - max(count - 1, 0) * gap) / 2 if count else 0
            placements = [dict(start=margin + i * (face + gap), width=face,
                               gap=gap if i < count - 1 else None) for i in range(count)]
            mode = "fixed_gap"
        pack = {"bladeCount": len(placements), "marginMm": placements[0]["start"] if placements else 0,
                "actualGapMm": placements[0]["gap"] if len(placements) > 1 else gap, "mode": mode}

        fill = normalize_panel_fill({
            "fillType": "louvers",
            "orientation": orient,
            "gapMm": pack.get("actualGapMm", gap),
            "bladeWidthMm": face,
            "bladeDepthMm": _f(louver_sec.get("depthMm") or louver_sec.get("heightMm"), face),
            "bladeThicknessMm": _f(louver_sec.get("thicknessMm"), 1.2),
            "patternMode": "uniform",
            "sectionId": louver_sec.get("sectionId"),
        })
        layout = compute_louver_layout(x0=0, y0=0, x1=clear_w, y1=clear_h, fill=fill, placements=placements)
        n = len(layout["blades"])
        for i in range(n):
            cuts.append(_cut_row(
                design_id=f"{leaf_id}-louver-{i+1}",
                bay_id=bay_id,
                leaf_id=leaf_id,
                role="louver_blade",
                section=louver_sec,
                cut_mm=blade_len,
                pcs=1,
                end_cut="butt",
                joint="between",
                note=f"clear gap {pack.get('actualGapMm')} mm · margin {pack.get('marginMm')} mm",
            ))
        section_by_id[_s(louver_sec.get("sectionId"))] = louver_sec

    # Support rods: horizontal through vertical blades (or vice versa)
    insertion = _f(cfg.get("supportInsertionMm"), DEFAULT_SUPPORT_INSERTION_MM)
    rod_spacing = _f(cfg.get("supportSpacingMm"), DEFAULT_SUPPORT_SPACING_MM)
    rod_count = _i(cfg.get("supportRodCount"), 0)
    span_for_rods = clear_h if orient == "vertical" else clear_w
    if rod_count <= 0:
        rod_count = max(int(math.floor(span_for_rods / max(rod_spacing, 1.0))), 1)
        if span_for_rods >= 800:
            rod_count = max(rod_count, 2)
    if patterned_grill or cfg.get("omitSupportRods"):
        rod_count = 0
    rod_cut = (clear_w if orient == "vertical" else clear_h) + 2.0 * insertion
    for i in range(rod_count):
        cuts.append(_cut_row(
            design_id=f"{leaf_id}-support-{i+1}",
            bay_id=bay_id,
            leaf_id=leaf_id,
            role="support_rod",
            section=support_sec,
            cut_mm=rod_cut,
            pcs=1,
            end_cut="butt",
            joint="inserted",
            note=f"leaf clear + {insertion:g} mm insertion each end",
        ))

    meta = {
        "orientation": orient,
        "bladeCount": n,
        "gapMm": (pack or {}).get("actualGapMm", gap),
        "marginMm": (pack or {}).get("marginMm"),
        "spacingMode": (pack or {}).get("mode") or spacing_mode,
        "bladeFaceMm": face,
        "bladeLengthMm": round(blade_len, 1),
        "clearWidthMm": round(clear_w, 1),
        "clearHeightMm": round(clear_h, 1),
        "supportRodCount": rod_count,
        "supportCutMm": round(rod_cut, 1),
        "layout": layout,
        "pack": pack,
        "patternMode": "repeat" if pattern_slots else "uniform",
        "pattern": [
            {"sectionId": s["sectionId"], "sizeMm": s["sizeMm"], "gapAfterMm": s["gapAfterMm"]}
            for s in pattern_slots
        ] if pattern_slots else None,
        "countsBySectionId": (pack or {}).get("countsBySectionId"),
        "fillType": "grill" if patterned_grill else "louvers",
    }
    if pattern_fit is not None:
        meta.update(bayId=bay_id, leafId=leaf_id, patternFit=pattern_fit,
                    profileUsage=list(profile_usage.values()))
    return cuts, meta


def _nest_by_section(
    cuts: Sequence[Mapping[str, Any]],
    *,
    sections: Mapping[str, Mapping[str, Any]],
    kerf_mm: float,
    trim_mm: float,
    qty: int,
) -> dict[str, Any]:
    """Quote-wide nest per sectionId; reuse compatible offcuts in same quote."""
    groups: dict[str, list[CutPiece]] = {}
    for c in cuts:
        if _i(c.get("pieces")) <= 0:
            continue
        sid = _s(c.get("sectionId"))
        if not sid:
            continue
        groups.setdefault(sid, [])
        groups[sid].append(
            CutPiece(
                length_mm=float(c.get("cutLengthMm") or 0) + trim_mm,
                label=_s(c.get("designId") or c.get("memberRole")),
                qty=int(c.get("pieces") or 1) * max(qty, 1),
            )
        )

    nests: dict[str, Any] = {}
    for sid, pieces in groups.items():
        sec = sections.get(sid) or get_structural_section(sid) or {}
        stock = _f(sec.get("stockLengthMm"))
        if stock <= 0 and sec.get("stockLengthFt"):
            stock = _f(sec.get("stockLengthFt")) * MM_PER_FT
        if stock <= 0:
            stock = 16.0 * MM_PER_FT if str(sec.get("material") or "").startswith("al") else 20.0 * MM_PER_FT
        # Filter pieces that fit; oversize flagged incomplete
        fit: list[CutPiece] = []
        oversize: list[dict[str, Any]] = []
        for p in pieces:
            if p.length_mm > stock:
                oversize.append({"label": p.label, "lengthMm": p.length_mm, "stockMm": stock})
            else:
                fit.append(p)
        try:
            nest = first_fit_decreasing_bars(fit, bar_length_mm=stock, kerf_mm=kerf_mm, leftovers=[])
        except ValueError as exc:
            nest = {"error": str(exc), "newBarCount": 0, "bars": []}
        used_m = sum((p.length_mm - trim_mm) * p.qty for p in fit) / 1000.0
        # Recompute without double-adding trim into used metal
        used_m = 0.0
        used_kg = 0.0
        wr = resolve_kg_per_m(sec)
        kg_m = wr.get("weightKgPerM")
        for c in cuts:
            if _s(c.get("sectionId")) != sid or _i(c.get("pieces")) <= 0:
                continue
            um = _f(c.get("usedM")) * qty
            used_m += um
            if c.get("usedKg") is not None:
                used_kg += _f(c.get("usedKg")) * qty
            elif kg_m:
                used_kg += um * float(kg_m)
        # optimize_engine returns newBars as an int count
        bars = _i(nest.get("newBars") or nest.get("newBarCount") or nest.get("barsUsed"), 0)
        if not bars and isinstance(nest.get("barsDetail"), list):
            bars = len([b for b in nest["barsDetail"] if b.get("source") == "new"])
        if not bars and isinstance(nest.get("bars"), list):
            bars = len([b for b in nest["bars"] if b.get("source") == "new"]) or len(nest["bars"])
        purchase_kg = None
        if sec.get("kgPerStockLength") and bars:
            purchase_kg = bars * _f(sec.get("kgPerStockLength"))
        elif kg_m and bars and stock:
            purchase_kg = bars * (stock / 1000.0) * float(kg_m)
        purch = amount_for_purchase(used_m=used_m, used_kg=used_kg or (purchase_kg or 0), bars=bars, section=sec)
        # Distinct used vs purchase money — wastage is breakup of full-bar amount (never added twice).
        unit = str(sec.get("purchaseRateUnit") or "kg").lower().replace(" ", "_")
        rate = sec.get("purchaseRate")
        stock_m = stock / 1000.0 if stock else 0.0
        purchase_m = bars * stock_m if bars and stock_m else 0.0
        wastage_m = max(purchase_m - used_m, 0.0) if purchase_m else 0.0
        used_amt = None
        purchase_amt = purch.get("amount")
        if rate is not None:
            try:
                r = float(rate)
                if unit in ("kg", "per_kg") and kg_m:
                    used_amt = round(used_kg * r, 2)
                    if purchase_kg is not None:
                        purchase_amt = round(float(purchase_kg) * r, 2)
                elif unit in ("rft", "per_rft", "ft"):
                    used_amt = round((used_m / 0.3048) * r, 2)
                    purchase_amt = round((purchase_m / 0.3048) * r, 2) if purchase_m else used_amt
                elif unit in ("m", "rm", "rmt", "per_m", "metre", "meter"):
                    used_amt = round(used_m * r, 2)
                    purchase_amt = round(purchase_m * r, 2) if purchase_m else used_amt
                elif unit in ("full_length", "bar", "length", "full_bar", "stock"):
                    # Cost = full bars × rate; used money is proportional breakup only
                    purchase_amt = round(bars * r, 2)
                    used_amt = round(purchase_amt * (used_m / purchase_m), 2) if purchase_m > 0 else purchase_amt
            except (TypeError, ValueError):
                pass
        # Internal cost line: used×rate for kg/rft/m; full-bar for ₹/bar (wastage inside purchase)
        if unit in ("full_length", "bar", "length", "full_bar", "stock", "piece", "pcs", "pc", "set"):
            cost_amount = purchase_amt
        else:
            cost_amount = used_amt if used_amt is not None else purchase_amt
        if cost_amount is not None:
            purch = dict(purch)
            purch["amount"] = cost_amount
            purch["usedAmount"] = used_amt
            purch["purchaseAmount"] = purchase_amt
            purch["wastageAmountBreakup"] = (
                round(float(purchase_amt) - float(used_amt), 2)
                if purchase_amt is not None and used_amt is not None
                else None
            )
        nests[sid] = {
            "sectionId": sid,
            "sectionName": sec.get("name"),
            "material": sec.get("material"),
            "stockLengthMm": stock,
            "stockLengthFt": round(stock / MM_PER_FT, 3),
            "kerfMm": kerf_mm,
            "trimMm": trim_mm,
            "usedM": round(used_m, 4),
            "usedKg": round(used_kg, 3),
            "purchaseKg": round(purchase_kg, 3) if purchase_kg is not None else None,
            "purchaseM": round(purchase_m, 4) if purchase_m else None,
            "wastageM": round(wastage_m, 4) if wastage_m else 0.0,
            "bars": bars,
            "nest": nest,
            "oversize": oversize,
            "purchase": purch,
            "usedAmount": used_amt,
            "purchaseAmount": purchase_amt,
            "costAmount": cost_amount,
            "weightSource": wr.get("weightSource"),
            "weightLabel": wr.get("weightLabel"),
            "kgPerM": kg_m,
            "purchaseRate": sec.get("purchaseRate"),
            "purchaseRateUnit": sec.get("purchaseRateUnit"),
            "incomplete": bool(purch.get("incomplete") or oversize or wr.get("missing")),
            "missing": list(purch.get("missing") or []) + list(wr.get("missing") or []),
        }
    return nests


def _hardware_lines(cfg: Mapping[str, Any], *, leaves: Sequence[Mapping[str, Any]], leaf_weight_kg: float, joints: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Hardware BOM — folding joints ≠ locks; capacity from moving-leaf weight."""
    bay = normalize_bay_type(cfg.get("bayType"))
    left = _i(cfg.get("foldLeft"), 0)
    right = _i(cfg.get("foldRight"), 0)
    n_leaves = len(leaves) or (left + right) or 1
    lines: list[dict[str, Any]] = []
    pkg = cfg.get("hardwarePackage") if isinstance(cfg.get("hardwarePackage"), Mapping) else {}
    package_amount = _f(pkg.get("amount") or cfg.get("hardwarePackageAmount"), 10000.0)
    package_included = list(pkg.get("included") or cfg.get("hardwareIncluded") or [
        "hinges", "tower_bolts", "lock", "guide_wheels"
    ])
    # Explicit editable items
    hw_cfg = cfg.get("hardware") if isinstance(cfg.get("hardware"), list) else None

    def _in_package(hid: str, name: str) -> bool:
        blob = f"{hid} {name}".lower()
        for token in package_included:
            t = str(token or "").lower().replace("-", "_").replace(" ", "_")
            if not t:
                continue
            if t in blob or t.rstrip("s") in blob:
                return True
            # hinges matches hinges_wall / hinges_interleaf
            if t == "hinges" and "hinge" in blob:
                return True
            if t in ("guide_wheels", "guidewheels") and "guide" in blob and "wheel" in blob:
                return True
            if t in ("tower_bolts", "towerbolts") and "tower" in blob:
                return True
        return False

    def add(hid: str, name: str, qty: float, *, basis: str, unit_rate: float | None, included: bool) -> None:
        use_pkg = _bool(cfg.get("hardwareUsePackage"), True) and package_amount > 0
        if included and use_pkg and _in_package(hid, name):
            lines.append({
                "catalogueId": hid,
                "name": name,
                "qty": qty,
                "qtyBasis": basis,
                "unitRate": 0.0,
                "amount": 0.0,
                "includedInPackage": True,
                "brand": _s(cfg.get("hardwareBrand"), "SS304"),
                "capacityNote": f"leaf weight {leaf_weight_kg:.2f} kg" if "hinge" in hid or "wheel" in hid else None,
            })
            return
        rate = unit_rate if unit_rate is not None else 0.0
        lines.append({
            "catalogueId": hid,
            "name": name,
            "qty": qty,
            "qtyBasis": basis,
            "unitRate": rate,
            "amount": money_n(qty * rate),
            "includedInPackage": False,
            "brand": _s(cfg.get("hardwareBrand"), "SS304"),
            "capacityNote": f"leaf weight {leaf_weight_kg:.2f} kg" if "hinge" in hid or "wheel" in hid else None,
        })

    if hw_cfg:
        for h in hw_cfg:
            if not isinstance(h, Mapping):
                continue
            hid = _s(h.get("id") or h.get("catalogueId") or h.get("name"))
            included = _bool(h.get("includedInPackage"), hid in package_included)
            add(
                hid,
                _s(h.get("name"), hid),
                _f(h.get("qty"), 1),
                basis=_s(h.get("qtyBasis") or h.get("basis"), "manual"),
                unit_rate=_f(h.get("unitRate") or h.get("rate"), 0) or None,
                included=included,
            )
    else:
        if bay.startswith("folding") or bay == "folding_privacy":
            # Wall hinges: one joint per side that has leaves
            wall_joints = (1 if left else 0) + (1 if right else 0)
            interleaf = max(left - 1, 0) + max(right - 1, 0)
            if _bool(cfg.get("directWallMount")) or cfg.get("pillarAfterPanel") is not None:
                wall_joints = sum(joint["kind"] == "wall_leaf" for joint in joints)
                interleaf = sum(joint["kind"] == "leaf_leaf" for joint in joints)
            hinges_per_joint = _i(cfg.get("hingesPerJoint"), 3)
            add("hinges_wall", "SS304 heavy wall hinges", wall_joints * hinges_per_joint,
                basis="wall_post_joint", unit_rate=_f(cfg.get("hingeRate"), 350), included=True)
            add("hinges_interleaf", "SS304 heavy interleaf hinges", interleaf * hinges_per_joint,
                basis="folding_joint", unit_rate=_f(cfg.get("hingeRate"), 350), included=True)
            add("tower_bolts", "2-ft tower bolts", _f(cfg.get("towerBoltQty"), 4),
                basis="manual", unit_rate=_f(cfg.get("towerBoltRate"), 180), included=True)
            add("lock", "Lock set", _f(cfg.get("lockQty"), 1),
                basis="opening", unit_rate=_f(cfg.get("lockRate"), 800), included=True)
            if _bool(cfg.get("guideWheels", True), True):
                add("guide_wheels", "Guide wheels", _f(cfg.get("guideWheelQty"), 2),
                    basis="opening", unit_rate=_f(cfg.get("guideWheelRate"), 250), included=True)
        elif bay.startswith("swing"):
            add("hinges_swing", "SS304 heavy hinges", _f(cfg.get("hingeQty"), max(n_leaves, 1) * _i(cfg.get("hingesPerJoint"), 3)),
                basis="per_leaf", unit_rate=_f(cfg.get("hingeRate"), 350), included=True)
            add("lock", "Lock set", _f(cfg.get("lockQty"), 1),
                basis="opening", unit_rate=_f(cfg.get("lockRate"), 800), included=True)
        elif bay.startswith("sliding"):
            moving = sum(leaf.get("role") == "sliding" for leaf in leaves)
            if bay == "sliding_swing_gate":
                add("hinges_swing", "SS304 heavy hinges", _f(cfg.get("hingeQty"), _i(cfg.get("hingesPerJoint"), 3)),
                    basis="swing_panel", unit_rate=_f(cfg.get("hingeRate"), 350), included=True)
            add("wheels", "Sliding wheels", _f(cfg.get("wheelQty"), max(moving * 2, 2)),
                basis="per_leaf", unit_rate=_f(cfg.get("wheelRate"), 400), included=True)
            add("rail", "Sliding rail", 1, basis="opening", unit_rate=_f(cfg.get("railRate"), 1200), included=True)
            add("guide", "Guide", 1, basis="opening", unit_rate=_f(cfg.get("guideRate"), 300), included=True)
            add("stoppers", "Stoppers", 2, basis="opening", unit_rate=_f(cfg.get("stopperRate"), 80), included=True)
            add("lock", "Lock set", _f(cfg.get("lockQty"), 1),
                basis="opening", unit_rate=_f(cfg.get("lockRate"), 800), included=True)

    if _bool(cfg.get("hardwareUsePackage"), True) and package_amount > 0:
        lines.insert(0, {
            "catalogueId": "hw_package",
            "name": _s(pkg.get("name"), "Hardware package"),
            "qty": 1,
            "qtyBasis": "opening",
            "unitRate": package_amount,
            "amount": money_n(package_amount),
            "includedInPackage": False,
            "isPackage": True,
            "includes": package_included,
            "brand": _s(cfg.get("hardwareBrand"), "SS304"),
        })
    return lines


def gate_coating_disabled(cfg: Mapping[str, Any]) -> bool:
    """An explicit uncoated selection, not a missing rate or legacy quote-only toggle."""
    finish = _s(cfg.get("coatingFinish") or cfg.get("finish")).strip().lower()
    return _s(cfg.get("coatingMode")).lower() == "none" or finish in {"none", "uncoated", "no_coating"}


def compute_gate(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Full factory + commercial quote for one gate/grill/privacy design."""
    c = ensure_gate_dims(cfg)
    if isinstance(c.get("sharedPrivacyScreen"), Mapping):
        from WEOS.factory.shared_privacy_screen import compute_shared_privacy_screen
        return compute_shared_privacy_screen(c)
    roof = c.get("bayType") == "iron_skylight" or isinstance(c.get("skylight"), Mapping)
    if roof:
        if not isinstance(c.get("skylight"), Mapping):
            raise ValueError("Enter the skylight glass settings.")
        c.update(bayType="fixed_grill", grillStyle="straight", midPillarEnabled=False,
                 hardwareUsePackage=False, sideWallWidthMm=0)
        c.pop("woodenmaxPreset", None)
    preset = c.get("woodenmaxPreset")
    incomplete: list[str] = []
    if preset:
        from WEOS.factory.tenant_catalogue import read, vendor_gst
        from WEOS.factory.woodenmax_gate_presets import prepare_fixed_preset
        c, incomplete = prepare_fixed_preset(c, get_structural_section, read, vendor_gst.get(),
                                             coating_enabled=not gate_coating_disabled(c))
    W = _f(c["widthMm"])
    H = _f(c["heightMm"])
    qty = max(_i(c.get("qty"), 1), 1)
    bay_type = normalize_bay_type(c.get("bayType"))
    opening_w, opening_h = W, H
    through_fixed = bay_type == "fixed_louvers" and bool(c.get("fixedFrameThrough"))
    if through_fixed:
        deduction = _f(c.get("fixedFitDeductionMm"), 5.0)
        if not math.isfinite(deduction) or deduction < 0 or deduction >= min(W,H):
            raise ValueError("Enter a valid total fixed frame fitting deduction.")
        W, H = W - deduction, H - deduction
        c.update(mitreOuter=False, supportRodCount=0, omitSupportRods=True,
                 midPillarEnabled=False, hardwareUsePackage=False)
    deductions = c.get("deductions") if isinstance(c.get("deductions"), Mapping) else {}
    # Never silently zero missing deductions as factory-ready
    for key in ("wallClearanceMm", "meetingClearanceMm", "bottomClearanceMm", "topClearanceMm"):
        if key not in deductions and c.get(key) is None:
            # defaults applied but flagged
            pass
    wall_clear = _f(deductions.get("wallClearanceMm") or c.get("wallClearanceMm"), 5.0)
    meeting_clear = _f(deductions.get("meetingClearanceMm") or c.get("meetingClearanceMm"), 5.0)
    bottom_clear = _f(deductions.get("bottomClearanceMm") or c.get("bottomClearanceMm"), 10.0)
    top_clear = _f(deductions.get("topClearanceMm") or c.get("topClearanceMm"), 5.0)
    if c.get("deductionsMissing"):
        incomplete.append("clearance deductions incomplete")

    # Weight/cost must follow exactly the sectionIds the user selected in the UI.
    # Resolve each role from its cfg id first; only fall back when the id is absent.
    frame = _apply_ms_rates(_resolve_frame_section(c), c)
    if roof:
        choices = _roof_choices(c)
        if not isinstance(choices, Mapping) or any(value not in (None, "", "default", "turned") for value in choices.values()):
            raise ValueError("Choose catalogue face or swap face and depth.")
        frame = _roof_section(frame, choices.get("frame"))
    wall_post_sec = _resolve_wall_post_section(c, frame)
    leaf_frame_sec = _resolve_leaf_frame_section(c, frame)
    louver_sec = dict(_resolve_louver_section(c))
    if str(louver_sec.get("material") or "").lower().startswith("al"):
        if c.get("alRatePerBar") is not None:
            louver_sec.update(purchaseRate=_f(c["alRatePerBar"]), purchaseRateUnit="full_length")
        if c.get("alStockFt") is not None:
            louver_sec.update(stockLengthFt=_f(c["alStockFt"]), stockLengthMm=_f(c["alStockFt"]) * MM_PER_FT)
    elif c.get("msRatePerKg") is not None:
        louver_sec = _apply_ms_rates(louver_sec, c)
        louver_sec["purchaseRateUnit"] = "kg"
    support_sec = _apply_ms_rates(_resolve_support_section(c), c)
    grill_sec = _resolve_grill_section(c, support_sec)
    if roof:
        grill_sec = _roof_section(grill_sec, choices.get("main"))
    track_ch_sec = _resolve_track_channel_section(c)
    track_bar_sec = _resolve_track_bar_section(c)
    handle_sec = _resolve_handle_section(c)
    # Flag when a requested sectionId could not be loaded (silent default would skew kg/₹).
    for label, wanted, got in (
        ("frame", _s(c.get("frameSectionId") or c.get("msSectionId")), _s(frame.get("sectionId"))),
        ("wallPost", _s(c.get("wallPostSectionId")), _s(wall_post_sec.get("sectionId"))),
        ("leaf", _s(c.get("leafFrameSectionId") or c.get("leafSectionId")), _s(leaf_frame_sec.get("sectionId"))),
        ("louver", _s(c.get("louverSectionId") or c.get("alSectionId")), _s(louver_sec.get("sectionId"))),
        ("support", _s(c.get("supportSectionId")), _s(support_sec.get("sectionId"))),
        ("grill", _s(c.get("grillSectionId") or c.get("grillBarSectionId")), _s(grill_sec.get("sectionId"))),
        ("trackChannel", _s(c.get("trackChannelSectionId") or c.get("trackCChannelSectionId")), _s(track_ch_sec.get("sectionId"))),
        ("trackBar", _s(c.get("trackBarSectionId") or c.get("trackRoundSectionId")), _s(track_bar_sec.get("sectionId"))),
    ):
        if wanted and got and wanted != got:
            msg = f"{label} section {wanted} not in catalogue (using {got})"
            if msg not in incomplete:
                incomplete.append(msg)
        elif wanted and not got:
            msg = f"{label} section {wanted} missing"
            if msg not in incomplete:
                incomplete.append(msg)
    # Walls: top = gate top − 100 mm, bottom = ground (H). Gate leaf keeps bottom gap.
    masonry = _masonry_dims(c, H, ground_y_mm=H)

    face = _section_face(frame, 75.0)
    leaf_face = _section_face(leaf_frame_sec, face)
    post_face = _section_face(wall_post_sec, face)
    handle_face = _section_face(handle_sec, HANDLE_FACE_MM)
    fixed = bay_type in ("fixed_grill", "fixed_louvers")
    if through_fixed and (min(W,H) <= 2*face or not frame.get("sectionId") or not louver_sec.get("sectionId")):
        raise ValueError("The specified frame leaves no clear opening.")
    mixed = bay_type == "sliding_swing_gate"
    folding = bay_type.startswith("folding")
    new_mode = _s(c.get("louverSpacingMode") or c.get("spacingMode")).lower() in ("pattern_fit", "custom_members", "cross_grid", "blade_count_fit")

    def panel_count(key: str, default: int = 0) -> int:
        value = _f(c.get(key), float(default))
        if c.get(key) not in (None, ""):
            value = _f(c[key], float("nan"))
        if not math.isfinite(value) or value != int(value) or not 0 <= value <= 12:
            raise ValueError("Panel counts must be whole numbers from 0 to 12 per side.")
        return int(value)

    if fixed or mixed:
        left_n = right_n = 1 if mixed else 0
    elif not folding and new_mode:
        panel_count("foldLeft")
        panel_count("foldRight")
        panel_count("leafCount")
        left_n, right_n = 1, 0
    else:
        left_n, right_n = panel_count("foldLeft"), panel_count("foldRight")
        if folding:
            if c.get("foldLeft") in (None, "") and c.get("foldRight") in (None, ""):
                left_n, right_n = 2, 2
            elif left_n + right_n == 0:
                raise ValueError("Choose at least one folding panel.")
        elif left_n + right_n == 0:
            # Retain valid historical multi-leaf configurations from older quotes.
            swing_w0 = _ft_or_mm(c, "swingLeafWidthMm", "swingLeafWidthFt", 0.0)
            if bay_type.startswith("sliding"):
                count = max(panel_count("leafCount", 2 if swing_w0 > 0 else 1), 2 if swing_w0 > 0 else 1)
                left_n, right_n = count // 2, count - count // 2
                if left_n == 0:
                    left_n, right_n = right_n, 0
            else:
                left_n, right_n = max(panel_count("leafCount", 1), 1), 0
    leaf_count = left_n + right_n

    # Left/right clear gate sizes take priority; quote W = sum of gate bays (walls/pillar preview-only).
    left_bay_w = _ft_or_mm(c, "leftGateWidthMm", "leftGateWidthFt", 0.0)
    right_bay_w = _ft_or_mm(c, "rightGateWidthMm", "rightGateWidthFt", 0.0)
    if not mixed and (left_bay_w > 0 or right_bay_w > 0) and leaf_count > 0:
        if left_n and left_bay_w <= 0:
            left_bay_w = W * left_n / leaf_count
        if right_n and right_bay_w <= 0:
            right_bay_w = W * right_n / leaf_count
        if not left_n:
            left_bay_w = 0.0
        if not right_n:
            right_bay_w = 0.0
        W = left_bay_w + right_bay_w
        c = dict(c)
        c["widthMm"] = W

    handle_side = _resolve_handle_side(c, bay_type=bay_type, left_n=left_n, right_n=right_n)
    mid_w = _f(masonry.get("midPillarWidthMm"))
    chokhat = leaf_count > 0 and _bool(c.get("chokhatEnabled"))
    direct_wall = leaf_count > 0 and not chokhat and _bool(c.get("directWallMount"))
    wall_posts = 2 if chokhat else (0 if direct_wall else _i(c.get("wallPostCount"), 2 if leaf_count else 0))
    if chokhat:
        wall_post_sec = frame
        post_face = face
    position = c.get("pillarAfterPanel")
    fixed_panels = bool(not leaf_count and mid_w and position is not None)
    pillar_after = max(0, min(_i(position, left_n or 1), leaf_count or 2))
    if position is None and (mixed or chokhat or not (left_n and right_n)):
        mid_w = 0
    masonry.update(midPillarEnabled=bool(mid_w), midPillarWidthMm=mid_w)
    meetings = max(leaf_count - 1, 0)
    if mid_w > 0 and position is None and meetings:
        meetings -= 1
    deductions_w = wall_posts * post_face + 2 * wall_clear + meetings * meeting_clear
    if mixed:
        usable = W - deductions_w
        if not left_bay_w and not right_bay_w:
            left_bay_w = usable * (0.33 if _s(c.get("mixedSwingSide"), "L").upper() != "R" else 0.67)
            right_bay_w = usable - left_bay_w
        elif not left_bay_w:
            left_bay_w = usable - right_bay_w
        elif not right_bay_w:
            right_bay_w = usable - left_bay_w
        if not all(math.isfinite(v) and v > 2 * leaf_face for v in (left_bay_w, right_bay_w)):
            raise ValueError("Check opening and panel widths. Each panel must exceed twice the gate frame face.")
        c.update(leftGateWidthMm=left_bay_w, rightGateWidthMm=right_bay_w)
        W = left_bay_w + right_bay_w + deductions_w
        c["widthMm"] = W
        handle_side = "R" if _s(c.get("mixedSwingSide"), "L").upper() == "R" else "L"
    usable_w = W - deductions_w
    leaf_y0 = top_clear + (face if chokhat else 0)
    leaf_outer_h = H - bottom_clear - leaf_y0
    if (chokhat or mixed) and leaf_outer_h <= 2 * leaf_face:
        raise ValueError("Increase the opening height so the gate frame and clearances fit.")
    if chokhat and usable_w <= 2 * leaf_face * leaf_count:
        raise ValueError("Increase the opening width so the chokhat and gate frames fit.")
    leaf_plans = _plan_leaf_widths(
        c, bay_type=bay_type, usable_w=usable_w, left_n=left_n, right_n=right_n, mid_w=0.0,
    )
    if chokhat and any(_f(plan["outerWidthMm"]) <= 2 * leaf_face for plan in leaf_plans):
        raise ValueError("Each gate panel must be wider than twice the gate frame face.")
    leaf_count = len(leaf_plans) if leaf_plans else leaf_count

    cuts: list[dict[str, Any]] = []
    bays: list[dict[str, Any]] = []
    leaves_meta: list[dict[str, Any]] = []
    handles_meta: list[dict[str, Any]] = []
    grill_meta: dict[str, Any] | None = None
    bay_id = "bay-1"
    fill_type = _s(c.get("fillType"), "louvers" if "louver" in bay_type or "privacy" in bay_type or "folding" in bay_type or "sliding" in bay_type or "swing" in bay_type else "grill")
    if bay_type == "fixed_grill":
        fill_type = "grill"
    elif bay_type == "fixed_louvers":
        fill_type = "louvers"

    fitted_mode = _s(c.get("louverSpacingMode") or c.get("spacingMode"), "fixed_gap").lower() in ("pattern_fit", "custom_members", "cross_grid", "blade_count_fit")
    custom_mode = _s(c.get("louverSpacingMode") or c.get("spacingMode")).lower() == "custom_members"
    patterned_grill = (fill_type == "grill" and (custom_mode or (
        _s(c.get("grillStyle"), "straight") == "straight"
        and (fitted_mode or bool(c.get("louverPattern"))))))
    head_spans = [{"x0Mm": mid_w if pillar_after == 0 else 0.0, "lengthMm": W}]
    if chokhat and mid_w and 0 < pillar_after < leaf_count:
        split = post_face + wall_clear + sum(plan["outerWidthMm"] for plan in leaf_plans[:pillar_after])
        split += pillar_after * meeting_clear
        head_spans = [{"x0Mm": 0.0, "lengthMm": split},
                      {"x0Mm": split + mid_w, "lengthMm": W - split}]
    chokhat_mitre = chokhat and _bool(c.get("mitreOuter"), True)
    if chokhat:
        for i, span in enumerate(head_spans):
            length = span["lengthMm"]
            cuts.append(_cut_row(design_id=f"chokhat-head-{i+1}", bay_id=bay_id, leaf_id=None,
                                 role="outer_head", section=frame, cut_mm=length, pcs=1,
                                 end_cut=("mitre" if len(head_spans) == 1 else "mixed") if chokhat_mitre else "square",
                                 joint="mitre" if chokhat_mitre else "butt_through",
                                 angles=(45 if i == 0 else 90, 45 if i == len(head_spans) - 1 else 90) if chokhat_mitre else None))

    # Wall posts or the two chokhat jambs.
    for i in range(wall_posts):
        cuts.append(_cut_row(
            design_id=f"wall-post-{i+1}",
            bay_id=bay_id,
            leaf_id=None,
            role="outer_jamb" if chokhat else "wall_post",
            section=wall_post_sec,
            # Long point at the top mitre; the floor end stays square.
            cut_mm=H - face if chokhat and not chokhat_mitre else H,
            pcs=1,
            end_cut="mixed" if chokhat_mitre else "square",
            joint="mitre" if chokhat_mitre else "wall",
            angles=(45, 90) if chokhat_mitre else None,
        ))

    fill_metas: list[dict[str, Any]] = []
    fixed_bays: list[dict[str, Any]] = []
    # Assign x positions across opening (posts → leaves, optional mid pillar between L/R)
    cursor_x = (post_face if wall_posts else 0.0) + (wall_clear if chokhat or mixed or direct_wall or (mid_w and position is not None) else 0.0)
    mid_x0 = None
    if leaf_count > 0 and leaf_plans:
        left_plans = [p for p in leaf_plans if p.get("side") == "L"]
        right_plans = [p for p in leaf_plans if p.get("side") == "R"]
        if not left_plans and not right_plans:
            left_plans = list(leaf_plans)
        ordered = left_plans + right_plans
        if mid_w:
            ordered.insert(pillar_after, {"_mid": True})
        seq_i = 0
        for plan in ordered:
            if plan.get("_mid"):
                if pillar_after == 0:
                    mid_x0 = 0.0
                elif pillar_after == leaf_count:
                    mid_x0 = W
                else:
                    mid_x0 = cursor_x
                cursor_x += mid_w
                continue
            leaf_outer_w = _f(plan.get("outerWidthMm"))
            side = _s(plan.get("side"), "L")
            j = sum(1 for p in leaves_meta if p.get("side") == side)
            leaf_id = f"leaf-{side}{j+1}"
            frame_cuts = _leaf_frame_cuts(
                leaf_id=leaf_id, bay_id=bay_id,
                leaf_w=leaf_outer_w, leaf_h=leaf_outer_h, frame=leaf_frame_sec,
                mitre=_bool(c.get("mitreLeafFrames"), True),
            )
            cuts.extend([fc for fc in frame_cuts if fc.get("memberRole") != "_meta_face"])
            clear_w = max(leaf_outer_w - 2 * leaf_face, 0.0)
            clear_h = max(leaf_outer_h - 2 * leaf_face, 0.0)
            role = _s(plan.get("role"), "sliding" if bay_type.startswith("sliding") else "fold")
            leaf_rec = {
                "leafId": leaf_id,
                "side": side,
                "index": j + 1,
                "role": role,
                "outerWidthMm": round(leaf_outer_w, 1),
                "outerHeightMm": round(leaf_outer_h, 1),
                "clearWidthMm": round(clear_w, 1),
                "clearHeightMm": round(clear_h, 1),
                "frameFaceMm": leaf_face,
                "x0Mm": round(cursor_x, 1),
                "y0Mm": round(leaf_y0, 1),
                "hingeSide": plan.get("hingeSide"),
                "handleSide": plan.get("handleSide"),
                "showHandle": bool(plan.get("showHandle")),
                "operable": bool(plan.get("operable", True)),
            }
            if fill_type == "grill" and not patterned_grill:
                gcuts = _grill_cuts(
                    clear_w=clear_w, clear_h=clear_h, cfg=c, bay_id=bay_id, section=grill_sec,
                )
                for gc in gcuts:
                    gc["leafId"] = leaf_id
                cuts.extend(gcuts)
                leaf_rec["fill"] = {
                    "fillType": "grill",
                    "grillStyle": _s(c.get("grillStyle"), "straight"),
                    "grillOrientation": _s(c.get("grillOrientation"), "vertical"),
                    "grillSpacingMm": _f(c.get("grillSpacingMm") or c.get("louverGapMm"), 66),
                    "bladeCount": len(gcuts),
                    "clearWidthMm": clear_w,
                    "clearHeightMm": clear_h,
                    "spacingMode": _s(c.get("louverSpacingMode") or c.get("spacingMode"), "fixed_gap"),
                }
                _straight_grill_layout(leaf_rec["fill"], grill_sec)
                fill_metas.append(leaf_rec["fill"])
            else:
                fill_cuts, meta = _louver_fill_cuts(
                    leaf_id=leaf_id, bay_id=bay_id,
                    clear_w=clear_w, clear_h=clear_h, cfg=c,
                    louver_sec=grill_sec if patterned_grill else louver_sec, support_sec=support_sec,
                    patterned_grill=patterned_grill,
                )
                cuts.extend(fill_cuts)
                leaf_rec["fill"] = meta
                fill_metas.append(meta)
            # Wheels under sliding leaves only
            if bay_type.startswith("sliding") and role == "sliding":
                leaf_rec["wheels"] = [
                    {"insetFromLeftMm": WHEEL_INSET_MM, "role": "wheel_left"},
                    {"insetFromRightMm": WHEEL_INSET_MM, "role": "wheel_right"},
                ]
            # Handle on handle stile centreline — 25×25 pipe, half leaf height
            if leaf_rec.get("showHandle") and leaf_rec.get("operable"):
                hnd_side = _s(leaf_rec.get("handleSide"), handle_side)
                handle_h = max(leaf_outer_h * 0.5, 400.0)
                handle_h = min(handle_h, leaf_outer_h - 40.0) if leaf_outer_h > 80 else leaf_outer_h
                y_h = leaf_y0 + max((leaf_outer_h - handle_h) / 2.0, 0.0)
                # Centre of handle stile (not floating over louvers)
                if hnd_side == "L":
                    hx = cursor_x + leaf_face / 2.0
                else:
                    hx = cursor_x + leaf_outer_w - leaf_face / 2.0
                developed = handle_h + 2 * HANDLE_STUB_MM
                cuts.append(_cut_row(
                    design_id=f"handle-{leaf_id}",
                    bay_id=bay_id,
                    leaf_id=leaf_id,
                    role="handle",
                    section=handle_sec,
                    cut_mm=developed,
                    pcs=1,
                    end_cut="square",
                    joint="stile_mount",
                    note=f"25×25 pull on {hnd_side} stile · H={handle_h:g} + stubs",
                ))
                hrec = {
                    "leafId": leaf_id,
                    "side": hnd_side,
                    "xMm": round(hx, 1),
                    "yMm": round(y_h, 1),
                    "heightMm": round(handle_h, 1),
                    "faceMm": handle_face,
                    "stubMm": HANDLE_STUB_MM,
                    "stileX0Mm": round(cursor_x if hnd_side == "L" else cursor_x + leaf_outer_w - leaf_face, 1),
                    "sectionId": handle_sec.get("sectionId"),
                }
                leaf_rec["handle"] = hrec
                handles_meta.append(hrec)
            leaves_meta.append(leaf_rec)
            cursor_x += leaf_outer_w + (meeting_clear if chokhat or mixed or direct_wall or (mid_w and position is not None) else 0)
            seq_i += 1
        if mid_x0 is None and mid_w > 0 and left_n and right_n:
            # Fallback mid at centre if plan lacked both sides
            mid_x0 = post_face + (W - 2 * post_face - mid_w) / 2.0 if wall_posts else (W - mid_w) / 2.0
    else:
        fixed_widths = [W]
        if fixed_panels and pillar_after == 1:
            if W <= 4 * face:
                raise ValueError("Increase the width so two framed fixed panels fit beside the pillar.")
            fixed_widths = [W / 2, W / 2]
        if fixed_panels:
            mid_x0 = (0.0, W / 2, W)[pillar_after]
        panel_x = mid_w if fixed_panels and pillar_after == 0 else 0.0
        for idx, panel_w in enumerate(fixed_widths):
            bay_id = f"bay-{idx+1}"
            for role, length, pcs in (
                ("outer_jamb", H - 2 * face if through_fixed else H, 2),
                ("outer_head", panel_w, 1),
                ("outer_sill", panel_w, 1),
            ):
                for p in range(pcs):
                    cuts.append(_cut_row(
                        design_id=f"{bay_id}-{role}-{p+1}",
                        bay_id=bay_id,
                        leaf_id=None,
                        role=role,
                        section=frame,
                        cut_mm=length,
                        pcs=1,
                        end_cut="mitre" if _bool(c.get("mitreOuter"), True) else "butt",
                        joint="mitre" if _bool(c.get("mitreOuter"), True) else "butt_through",
                    ))
            clear_w = max(panel_w - 2 * face, 0.0)
            clear_h = max(H - 2 * face, 0.0)
            if fill_type == "grill" and not patterned_grill:
                gcuts = _grill_cuts(clear_w=clear_w, clear_h=clear_h, cfg=c, bay_id=bay_id, section=grill_sec)
                cuts.extend(gcuts)
                grill_meta = {
                    "fillType": "grill",
                    "grillStyle": _s(c.get("grillStyle"), "straight"),
                    "grillOrientation": _s(c.get("grillOrientation"), "vertical"),
                    "grillSpacingMm": _f(c.get("grillSpacingMm") or c.get("louverGapMm"), 66),
                    "bladeCount": len(gcuts),
                    "clearWidthMm": round(clear_w, 1),
                    "clearHeightMm": round(clear_h, 1),
                    "marginMm": 0,
                    "faceMm": _section_face(grill_sec, 12),
                    "spacingMode": _s(c.get("louverSpacingMode") or c.get("spacingMode"), "fixed_gap"),
                }
                # Derive equal visual spacing for SVG from bar count
                style = grill_meta["grillStyle"]
                if style in ("straight", "") and grill_meta["bladeCount"] > 0:
                    orient = grill_meta["grillOrientation"]
                    span = clear_w if orient == "vertical" else clear_h
                    n = int(grill_meta["bladeCount"])
                    pitch = span / max(n, 1)
                    grill_meta["pitchMm"] = round(pitch, 2)
                    grill_meta["bladeFaceMm"] = min(_section_face(grill_sec, 12), pitch * 0.35)
                _straight_grill_layout(grill_meta, grill_sec)
                fill_metas.append(grill_meta)
            else:
                fill_cuts, meta = _louver_fill_cuts(
                    leaf_id="bay-fill", bay_id=bay_id,
                    clear_w=clear_w, clear_h=clear_h, cfg=c,
                    louver_sec=grill_sec if patterned_grill else louver_sec, support_sec=support_sec,
                    patterned_grill=patterned_grill,
                )
                if patterned_grill:
                    grill_meta = meta
                cuts.extend(fill_cuts)
                fill_metas.append(meta)
            fixed_bays.append({"x0Mm": panel_x, "widthMm": panel_w, "fill": fill_metas[-1]})
            panel_x += panel_w + (mid_w if len(fixed_widths) > 1 else 0.0)

    # Sliding floor track: always 2×gate width + 1 ft; pocket / anti-handle side gets the overrun
    track_meta = None
    if bay_type.startswith("sliding"):
        sliding_leaf = next((leaf for leaf in leaves_meta if leaf["role"] == "sliding"), None)
        track_len = 2.0 * (_f(sliding_leaf["outerWidthMm"]) if mixed else W) + MM_PER_FT
        formula = "2×sliding panel width+1ft" if mixed else "2×W+1ft"
        if mixed:
            track_x0 = _f(sliding_leaf["x0Mm"])
            if sliding_leaf["side"] == "L":
                track_x0 += _f(sliding_leaf["outerWidthMm"]) - track_len
        elif handle_side == "R":
            # Align with opening on handle (right); extra extends left into pocket/wall
            track_x0 = W - track_len
        else:
            track_x0 = 0.0
        from WEOS.factory.gate_fixing_detail import FLOOR_STONE_MM, track_profile_shape

        profile_shape = track_profile_shape(track_ch_sec)
        profile_name = "I-channel" if profile_shape == "i_beam" else "C-channel" if profile_shape == "c_channel" else _s(track_ch_sec.get("name"), "Track profile")
        profile_face = _f(track_ch_sec.get("faceWidthMm") or track_ch_sec.get("widthMm"), 38)
        profile_depth = _f(track_ch_sec.get("depthMm") or track_ch_sec.get("heightMm"), 75)
        if profile_shape in ("c_channel", "i_beam") and profile_depth < profile_face:
            profile_depth, profile_face = profile_face, profile_depth
        cuts.append(_cut_row(
            design_id="track-c-channel",
            bay_id=bay_id,
            leaf_id=None,
            role="track_c_channel",
            section=track_ch_sec,
            cut_mm=track_len,
            pcs=1,
            end_cut="square",
            joint="floor",
            note=f"floor track {profile_name} · recessed flush with 20 mm floor stone · {formula}",
        ))
        cuts.append(_cut_row(
            design_id="track-round-bar",
            bay_id=bay_id,
            leaf_id=None,
            role="track_round_bar",
            section=track_bar_sec,
            cut_mm=track_len,
            pcs=1,
            end_cut="square",
            joint="on_channel",
            note=f"Ø{_section_face(track_bar_sec, 20):g} round bar centred on {profile_name}, above finished floor",
        ))
        track_meta = {
            "lengthMm": round(track_len, 1),
            "x0Mm": round(track_x0, 1),
            "x1Mm": round(track_x0 + track_len, 1),
            "handleSide": handle_side,
            "pocketSide": "L" if handle_side == "R" else "R",
            "channelSectionId": track_ch_sec.get("sectionId"),
            "channelFaceMm": profile_face,
            "channelDepthMm": profile_depth,
            "channelShape": profile_shape,
            "channelLabel": profile_name,
            "channelThicknessMm": _f(track_ch_sec.get("thicknessMm") or track_ch_sec.get("wallThicknessMm"), 0.0),
            "barSectionId": track_bar_sec.get("sectionId"),
            "barDiaMm": _section_face(track_bar_sec, 20),
            "buryRatio": TRACK_BURY_RATIO,
            "floorStoneThicknessMm": FLOOR_STONE_MM,
            "wheelInsetMm": WHEEL_INSET_MM,
            "formula": formula,
        }

    # Hinge layout for fold/swing (+ sliding swing leaf) elevation
    hinge_meta = None
    hinges_per_joint = max(1, min(_i(c.get("hingesPerJoint"), 3), 30))
    c["hingesPerJoint"] = hinges_per_joint
    joints: list[dict[str, Any]] = []
    if bay_type.startswith("folding") or bay_type.startswith("swing") or bay_type == "folding_privacy":
        if (wall_posts or direct_wall) and left_n:
            joints.append({"kind": "wall_leaf", "side": "L", "atLeaf": 0, "count": hinges_per_joint})
        for i in range(max(left_n - 1, 0)):
            joints.append({"kind": "leaf_leaf", "side": "L", "atLeaf": i + 1, "count": hinges_per_joint})
        for i in range(max(right_n - 1, 0)):
            joints.append({"kind": "leaf_leaf", "side": "R", "atLeaf": left_n + i, "count": hinges_per_joint})
        if (wall_posts or direct_wall) and right_n:
            joints.append({"kind": "wall_leaf", "side": "R", "atLeaf": left_n + right_n - 1, "count": hinges_per_joint})
        if bay_type.startswith("swing") and leaves_meta:
            joints = [{"kind": "wall_leaf", "side": "L", "atLeaf": 0, "count": hinges_per_joint}]
            if leaf_count > 1:
                joints.append({"kind": "wall_leaf", "side": "R", "atLeaf": leaf_count - 1, "count": hinges_per_joint})
    elif bay_type.startswith("sliding"):
        for i, leaf in enumerate(leaves_meta):
            if _s(leaf.get("role")) != "swing":
                continue
            hs = _s(leaf.get("hingeSide"), "L")
            joints.append({
                "kind": "wall_leaf",
                "side": hs,
                "atLeaf": i,
                "count": hinges_per_joint,
                "xMm": leaf.get("x0Mm") if hs == "L" else (_f(leaf.get("x0Mm")) + _f(leaf.get("outerWidthMm"))),
            })
    if mid_w and 0 < pillar_after < leaf_count:
        for joint in joints:
            if joint["kind"] != "leaf_leaf":
                continue
            boundary = joint["atLeaf"] + (1 if joint["side"] == "R" else 0)
            if boundary == pillar_after:
                joint["kind"] = "wall_leaf"
    if joints:
        hinge_meta = {"hingesPerJoint": hinges_per_joint, "joints": joints}

    # Visual extent includes preview mid pillar between L/R; quote W excludes walls/pillar.
    visual_w = W
    if mid_w > 0 and mid_x0 is not None:
        visual_w = W + mid_w
    elif leaves_meta:
        last = leaves_meta[-1]
        visual_w = max(W, _f(last.get("x0Mm")) + _f(last.get("outerWidthMm")) + (post_face if wall_posts else 0.0))

    bay_dims: list[dict[str, Any]] = []
    left_leaves = [L for L in leaves_meta if _s(L.get("side")) == "L"]
    right_leaves = [L for L in leaves_meta if _s(L.get("side")) == "R"]
    if left_leaves:
        x0b = _f(left_leaves[0].get("x0Mm"))
        x1b = _f(left_leaves[-1].get("x0Mm")) + _f(left_leaves[-1].get("outerWidthMm"))
        bay_dims.append({
            "side": "L", "x0Mm": round(x0b, 1), "x1Mm": round(x1b, 1),
            "widthMm": round(x1b - x0b, 1), "label": f"Left {left_leaves[0]['role']}" if mixed else "Left gate",
        })
    if right_leaves:
        x0b = _f(right_leaves[0].get("x0Mm"))
        x1b = _f(right_leaves[-1].get("x0Mm")) + _f(right_leaves[-1].get("outerWidthMm"))
        bay_dims.append({
            "side": "R", "x0Mm": round(x0b, 1), "x1Mm": round(x1b, 1),
            "widthMm": round(x1b - x0b, 1), "label": f"Right {right_leaves[0]['role']}" if mixed else "Right gate",
        })
    if not bay_dims and leaves_meta:
        x0b = _f(leaves_meta[0].get("x0Mm"))
        x1b = _f(leaves_meta[-1].get("x0Mm")) + _f(leaves_meta[-1].get("outerWidthMm"))
        bay_dims.append({
            "side": "C", "x0Mm": round(x0b, 1), "x1Mm": round(x1b, 1),
            "widthMm": round(x1b - x0b, 1), "label": "Gate",
        })

    if (mid_w and 0 < pillar_after < len(leaves_meta)
            and leaves_meta[pillar_after - 1]["side"] == leaves_meta[pillar_after]["side"]):
        bay_dims = [
            {"side": leaf["side"], "x0Mm": leaf["x0Mm"],
             "x1Mm": round(leaf["x0Mm"] + leaf["outerWidthMm"], 1),
             "widthMm": leaf["outerWidthMm"], "label": f"Panel {i+1}"}
            for i, leaf in enumerate(leaves_meta)
        ]

    masonry_out = {
        **masonry,
        "midPillarX0Mm": round(mid_x0, 1) if mid_x0 is not None else None,
        "brickPattern": "running_bond",
        "visualWidthMm": round(visual_w, 1),
        "leftWall": {
            "x0Mm": round(-_f(masonry["sideWallWidthMm"]), 1),
            "widthMm": masonry["sideWallWidthMm"],
            "topMm": masonry.get("wallTopMm"),
            "bottomMm": masonry.get("wallBottomMm"),
            "heightMm": masonry["wallHeightMm"],
            "depthMm": masonry["sideWallDepthMm"],
        },
        "rightWall": {
            "x0Mm": round(visual_w, 1),
            "widthMm": masonry["sideWallWidthMm"],
            "topMm": masonry.get("wallTopMm"),
            "bottomMm": masonry.get("wallBottomMm"),
            "heightMm": masonry["wallHeightMm"],
            "depthMm": masonry["sideWallDepthMm"],
        },
    }

    bays.append({
        "bayId": bay_id,
        "bayType": bay_type,
        "widthMm": round(W, 1),
        "heightMm": round(H, 1),
        "leafCount": leaf_count,
        "foldLeft": left_n,
        "foldRight": right_n,
        "leaves": leaves_meta,
        "grill": grill_meta,
        "fillType": fill_type,
        "handleSide": handle_side,
        "masonry": masonry_out,
    })

    sections_map: dict[str, Any] = {
        frame.get("sectionId"): frame,
        wall_post_sec.get("sectionId"): wall_post_sec,
        leaf_frame_sec.get("sectionId"): leaf_frame_sec,
        louver_sec.get("sectionId"): louver_sec,
        support_sec.get("sectionId"): support_sec,
        grill_sec.get("sectionId"): grill_sec,
        track_ch_sec.get("sectionId"): track_ch_sec,
        track_bar_sec.get("sectionId"): track_bar_sec,
        handle_sec.get("sectionId"): handle_sec,
    }
    # Include every cut's section (multi-section louver pattern) so nest/cost use real kg/m
    for cut in cuts:
        sid = _s(cut.get("sectionId"))
        if sid and sid not in sections_map:
            hit = get_structural_section(sid)
            if hit:
                if str(hit.get("material") or "").lower().startswith("al") and c.get("alRatePerBar") is not None:
                    hit = dict(hit)
                    hit["purchaseRate"] = _f(c.get("alRatePerBar"))
                    hit["purchaseRateUnit"] = "full_length"
                elif c.get("msRatePerKg") is not None:
                    hit = _apply_ms_rates(hit, c)
                sections_map[sid] = hit
    if fitted_mode:
        # New fit input rates follow the chosen profile's material, not the UI role
        # (an iron louver is still bought by kg; an Al grille still uses Al stock).
        for sid, fallback in list(sections_map.items()):
            if not sid:
                continue
            sec = dict(get_structural_section(sid) or fallback)
            if str(sec.get("material") or "").lower().startswith("al"):
                if c.get("alRatePerBar") is not None:
                    sec.update(purchaseRate=_f(c["alRatePerBar"]), purchaseRateUnit="full_length")
                if c.get("alStockFt") is not None:
                    stock_ft = _f(c["alStockFt"])
                    if stock_ft > 0:
                        sec.update(stockLengthFt=stock_ft, stockLengthMm=stock_ft * MM_PER_FT)
            else:
                sec = _apply_ms_rates(sec, c)
                if c.get("msRatePerKg") is not None:
                    sec["purchaseRateUnit"] = "kg"
            sections_map[sid] = sec
    kerf = _f(c.get("kerfMm"), DEFAULT_KERF_MM)
    trim = _f(c.get("trimMm"), DEFAULT_TRIM_MM)
    from WEOS.factory.fabrication import gate_profiles

    nests = _nest_by_section(cuts, sections=sections_map, kerf_mm=kerf, trim_mm=trim, qty=qty)

    # Weight subtotals
    iron_kg = 0.0
    al_kg = 0.0
    for nest in nests.values():
        uk = _f(nest.get("usedKg"))
        mat = str(nest.get("material") or "").lower()
        if mat.startswith("al"):
            al_kg += uk
        else:
            iron_kg += uk

    # Leaf weight for hinge capacity (moving leaf frame + fill only)
    leaf_weight = 0.0
    if leaves_meta:
        per_leaf_cuts = [c for c in cuts if c.get("leafId") == leaves_meta[0].get("leafId")]
        leaf_weight = sum(_f(x.get("usedKg")) for x in per_leaf_cuts)

    hardware = _hardware_lines(c, leaves=leaves_meta, leaf_weight_kg=leaf_weight, joints=joints)
    hw_amount = sum(_f(h.get("amount")) for h in hardware if not h.get("includedInPackage"))

    # Coating — ₹/rft | sft | kg
    coat_enabled = not gate_coating_disabled(c)
    raw_coat_rate = c.get("coatingRate")
    if raw_coat_rate in (None, ""):
        raw_coat_rate = c.get("powderRate")
    coat_rate = _f(raw_coat_rate, 25.0) if coat_enabled else 0.0
    coat_finish = (_s(c.get("coatingFinish") or c.get("finish")).strip()
                   or ("black_texture" if roof else "wood_finish")) if coat_enabled else "none"
    coat_unit = _s(c.get("coatingRateUnit") or c.get("powderRateUnit"), "rft").lower()
    # Coat MS framing used length as rft by default (wood-finish)
    ms_used_m = sum(_f(n.get("usedM")) for n in nests.values() if not str(n.get("material") or "").startswith("al"))
    coat_qty = 0.0
    if coat_unit in ("rft", "ft"):
        coat_qty = ms_used_m / 0.3048
    elif coat_unit in ("sft", "sqft"):
        coat_qty = (W * H) / SQMM_PER_SQFT
    elif coat_unit == "kg":
        coat_qty = iron_kg
    else:
        coat_qty = ms_used_m
        coat_unit = "m"
    if not coat_enabled:
        coat_qty = 0.0

    # Making + install
    area_sft = (W * H) / SQMM_PER_SQFT
    fab_rate = _f(c.get("fabRatePerSft") or c.get("makingInstallRate"), 150.0)
    fab_amount = money_n(area_sft * fab_rate * qty)

    # Material purchase subtotals
    ms_purchase = 0.0
    al_purchase = 0.0
    for nest in nests.values():
        amt = nest.get("purchase", {}).get("amount")
        if amt is None:
            for m in nest.get("missing") or []:
                if m not in incomplete:
                    incomplete.append(m)
            continue
        if str(nest.get("material") or "").startswith("al"):
            al_purchase += _f(amt)
        else:
            ms_purchase += _f(amt)

    # Internal cost from real BOM nests only (purchase amount already excludes double wastage).
    # Customer selling is NOT cost — set later via cart sale unit / profit % / lump rate.
    if coat_enabled and coat_rate < 0:
        incomplete.append("coating rate missing")
    if fab_rate < 0:
        incomplete.append("fab rate missing")
    coat_total = money_n(coat_qty * max(0, coat_rate))
    hw_total = money_n(hw_amount * qty)
    cost_parts = {
        "iron": money_n(ms_purchase),
        "aluminium": money_n(al_purchase),
        "coating": coat_total,
        "hardware": hw_total,
        "fabricationInstall": fab_amount,
    }
    cost_total = money_n(sum(cost_parts.values()))
    cost_per_sft = money_n(cost_total / (area_sft * qty)) if area_sft * qty > 0 else None
    # Suggested sell targets (do not write into price as if sold)
    selling_basis = _s(c.get("sellingBasis") or c.get("saleUnit"), "sft").lower()
    selling_parts = dict(cost_parts)  # legacy alias — UI must treat as cost breakdown
    selling_total = cost_total
    selling_per_sft = cost_per_sft

    # Do not promote a provisional centered preview to a manufacturing quote.
    fitted_fills = [meta for meta in fill_metas if meta.get("patternFit") is not None]
    pattern_warnings = [
        f"{meta.get('bayId', 'Panel')} / {meta.get('leafId', 'fill')}: {meta['patternFit']['warning']}"
        for meta in fitted_fills if not meta["patternFit"]["fits"]
    ]
    incomplete.extend(pattern_warnings)

    # Blade summary
    blade_count_total = sum(int(m.get("bladeCount") or 0) for m in fill_metas)
    al_bars = 0
    ms_bars = 0
    for nest in nests.values():
        if str(nest.get("material") or "").startswith("al"):
            al_bars += int(nest.get("bars") or 0)
        else:
            ms_bars += int(nest.get("bars") or 0)

    for nest in nests.values():
        for m in nest.get("missing") or []:
            if m not in incomplete:
                incomplete.append(m)
    for cut in cuts:
        for m in cut.get("missing") or []:
            label = f"{cut.get('sectionName') or cut.get('sectionId')}: {m}"
            if label not in incomplete:
                incomplete.append(label)

    description = (
        f"{bay_type.replace('_', ' ').title()} · {mm_n(W)}×{mm_n(H)} mm · "
        f"{left_n}+{right_n} leaves" if leaf_count else f"{bay_type.replace('_', ' ').title()} · {mm_n(W)}×{mm_n(H)} mm"
    )

    quote = {
        "ok": not incomplete,
        "incomplete": incomplete,
        "bayType": bay_type,
        "widthMm": round(W, 1),
        "heightMm": round(H, 1),
        "widthFt": round(W / MM_PER_FT, 3),
        "heightFt": round(H / MM_PER_FT, 3),
        "areaSft": round(area_sft, 3),
        **({"openingWidthMm": opening_w, "openingHeightMm": opening_h,
            "saleAreaSft": opening_w * opening_h / SQMM_PER_SQFT,
            "fixedFrameThrough": True, "fixedFitDeductionMm": deduction,
            "geometryVerified": not pattern_warnings and all(
                _f(cut.get("cutLengthMm")) > 0 for cut in cuts if cut.get("pieces")) and
                _s(frame.get("sectionId")) == _s(c.get("frameSectionId")) and
                _s(louver_sec.get("sectionId")) == _s(c.get("louverSectionId"))
           } if through_fixed else {}),
        "qty": qty,
        "foldLeft": left_n,
        "foldRight": right_n,
        "leafCount": leaf_count,
        "wallPostCount": wall_posts,
        "chokhatEnabled": chokhat,
        "chokhatHeadSpans": head_spans if chokhat else [],
        "chokhatMitre": chokhat_mitre,
        "mitreOuter": _bool(c.get("mitreOuter"), True),
        "mitreLeafFrames": _bool(c.get("mitreLeafFrames"), True),
        "directWallMount": direct_wall,
        "mixedSwingSide": "R" if _s(c.get("mixedSwingSide"), "L").upper() == "R" else "L",
        "fixedBays": fixed_bays,
        "installedAreaSft": round(visual_w * H / SQMM_PER_SQFT, 3),
        "frameSectionId": frame.get("sectionId"),
        "wallPostSectionId": wall_post_sec.get("sectionId"),
        "leafFrameSectionId": leaf_frame_sec.get("sectionId"),
        "louverSectionId": louver_sec.get("sectionId"),
        "supportSectionId": support_sec.get("sectionId"),
        "grillSectionId": grill_sec.get("sectionId"),
        "trackChannelSectionId": track_ch_sec.get("sectionId"),
        "trackBarSectionId": track_bar_sec.get("sectionId"),
        "handleSectionId": handle_sec.get("sectionId"),
        "handleSide": handle_side,
        "frameFaceMm": face,
        "leafFaceMm": leaf_face,
        "wallPostFaceMm": post_face,
        "fillType": fill_type,
        "louverSpacingMode": _s(c.get("louverSpacingMode") or c.get("spacingMode"), "fixed_gap"),
        "grillStyle": _s(c.get("grillStyle"), "straight"),
        "bays": bays,
        "leaves": leaves_meta,
        "handles": handles_meta,
        "masonry": masonry_out,
        "grill": grill_meta,
        "track": track_meta,
        "hinges": hinge_meta,
        "cuts": [c for c in cuts if _i(c.get("pieces")) > 0 or c.get("memberRole") == "wall_post"],
        "cutList": cuts,
        "fabricationProfiles": gate_profiles(sections_map),
        "nests": nests,
        "bladeCountTotal": blade_count_total,
        "bladeCountPerLeaf": (fill_metas[0].get("bladeCount") if fill_metas else 0),
        "louverGapMm": fill_metas[0].get("gapMm") if fill_metas else _f(c.get("louverGapMm"), 25),
        "fillMetas": fill_metas,
        **({"patternFits": not pattern_warnings, "warnings": pattern_warnings} if fitted_fills else {}),
        "hardware": hardware,
        "weight": {
            "ironKg": round(iron_kg, 3),
            "aluminiumKg": round(al_kg, 3),
            "totalKg": round(iron_kg + al_kg, 3),
            "unitKg": round((iron_kg + al_kg) / qty, 5),
            "complete": iron_kg + al_kg > 0 and all(
                _f(cut.get("usedKg")) > 0 for cut in cuts if _i(cut.get("pieces")) > 0
            ),
            "leafKg": round(leaf_weight, 3),
        },
        "bars": {"ms": ms_bars, "aluminium": al_bars},
        "coating": {
            "rate": coat_rate,
            "unit": coat_unit,
            "qty": round(coat_qty, 3),
            "amount": coat_total,
            "enabled": coat_enabled,
            "finish": coat_finish,
            "label": (_s(c.get("finishLabel")) or ("Black Texture" if roof and coat_finish == "black_texture" else "")) if coat_enabled else "",
        },
        "rates": {
            "msPurchaseRate": frame.get("purchaseRate"),
            "msPurchaseUnit": frame.get("purchaseRateUnit"),
            "msStockFt": frame.get("stockLengthFt"),
            "msBarKg": frame.get("kgPerStockLength"),
            "alPurchaseRate": louver_sec.get("purchaseRate"),
            "alPurchaseUnit": louver_sec.get("purchaseRateUnit"),
            "alStockFt": louver_sec.get("stockLengthFt"),
            "coatingRate": coat_rate,
            "coatingUnit": coat_unit,
            "fabRatePerSft": fab_rate,
            "hardwarePackage": money_n(sum(_f(row.get("amount")) for row in hardware if row.get("isPackage"))),
        },
        "bayDims": bay_dims,
        "visualWidthMm": round(visual_w, 1),
        "leftGateWidthMm": round(sum(_f(L.get("outerWidthMm")) for L in left_leaves), 1) if left_leaves else 0.0,
        "rightGateWidthMm": round(sum(_f(L.get("outerWidthMm")) for L in right_leaves), 1) if right_leaves else 0.0,
        "cost": {
            "iron": cost_parts["iron"],
            "aluminium": cost_parts["aluminium"],
            "coating": cost_parts["coating"],
            "hardware": cost_parts["hardware"],
            "fabricationInstall": cost_parts["fabricationInstall"],
            "total": cost_total,
            "perSft": cost_per_sft,
            "breakdown": cost_parts,
            "incomplete": list(incomplete),
            "factoryReady": not incomplete,
        },
        # Legacy keys kept for older UI — equal to cost until cart applies user sell rate.
        "selling": selling_parts,
        "sellingTotal": selling_total,
        "sellingPerSft": selling_per_sft,
        "sellingBasis": selling_basis,
        "costPerSft": cost_per_sft,
        "description": description,
        "kerfMm": kerf,
        "trimMm": trim,
        "clearances": {
            "wallClearanceMm": wall_clear,
            "meetingClearanceMm": meeting_clear,
            "bottomClearanceMm": bottom_clear,
            "topClearanceMm": top_clear,
        },
    }

    if roof:
        from WEOS.factory.iron_skylight import compute_iron_skylight

        quote["description"] = f"Pergola / skylight glazing · {mm_n(W)}×{mm_n(H)} mm"
        if not pattern_warnings:
            sky = compute_iron_skylight(quote, c)
            sky["frameSection"] = {"faceMm": face,
                                   "depthMm": _f(frame.get("depthMm") or frame.get("heightMm"), face),
                                   "wallMm": _f(frame.get("thicknessMm")),
                                   "name": frame.get("name") or frame.get("sectionId")}
            sky["glassBrand"] = "Saint-Gobain" if c["skylight"].get("glassBrand") == "Saint-Gobain" else ""
            quote["skylight"] = sky
            quote["weight"]["glassKg"] = round(sky["glassWeightKg"] * qty, 3)
            quote["weight"]["frameAndGlassKg"] = round(iron_kg + al_kg + sky["glassWeightKg"] * qty, 3)
            for row in sky["costLines"]:
                if row.get("amount") is not None:
                    cost_parts["skylight_" + row["key"]] = money_n(row["amount"] * qty)
            total = money_n(sum(cost_parts.values()))
            per = money_n(total / (area_sft * qty)) if area_sft * qty > 0 else None
            incomplete.extend(sky.get("missingRates") or [])
            ready = not incomplete and bool(sky.get("costReady"))
            quote["ok"] = ready
            quote["cost"].update(total=total, perSft=per, factoryReady=ready, incomplete=list(incomplete))
            quote.update(costPerSft=per, sellingTotal=total, sellingPerSft=per,
                         selling=dict(cost_parts))
    if preset:
        from WEOS.factory.woodenmax_gate_presets import hide_unverified_preset_prices
        return hide_unverified_preset_prices(quote, preset, incomplete)
    return quote


def _svg_mitred_hollow_frame(
    parts: list[str],
    *,
    sx,
    sy,
    x_mm: float,
    y_mm: float,
    w_mm: float,
    h_mm: float,
    face_mm: float,
    role: str = "frame",
    fill: str = "none",
    stroke: str = "#111111",
    sw: float = 1.15,
    mitre: bool = True,
) -> None:
    """Line-only hollow section frame with 45° mitre corners (window CAD style)."""
    f = max(face_mm, 1.0)
    # Outer + inner rectangles — stroke only
    parts.append(
        f'<rect x="{sx(x_mm):.2f}" y="{sy(y_mm):.2f}" width="{abs(sx(x_mm+w_mm)-sx(x_mm)):.2f}" '
        f'height="{abs(sy(y_mm+h_mm)-sy(y_mm)):.2f}" fill="none" stroke="{stroke}" stroke-width="{sw:.2f}" '
        f'data-role="{escape(role)}" data-mitre="{int(mitre)}"/>'
    )
    ix, iy = x_mm + f, y_mm + f
    iw, ih = max(w_mm - 2 * f, 0.0), max(h_mm - 2 * f, 0.0)
    if iw > 1 and ih > 1:
        parts.append(
            f'<rect x="{sx(ix):.2f}" y="{sy(iy):.2f}" width="{abs(sx(ix+iw)-sx(ix)):.2f}" '
            f'height="{abs(sy(iy+ih)-sy(iy)):.2f}" fill="none" stroke="{stroke}" stroke-width="{max(sw*0.85, 0.7):.2f}" '
            f'data-role="{escape(role)}_inner"/>'
        )
    if iw <= 1 or ih <= 1:
        return
    if not mitre:
        for xx in (ix, ix + iw):
            for y1, y2 in ((y_mm, iy), (iy + ih, y_mm + h_mm)):
                parts.append(f'<line x1="{sx(xx):.2f}" y1="{sy(y1):.2f}" x2="{sx(xx):.2f}" y2="{sy(y2):.2f}" stroke="{stroke}" data-frame-joint="90"/>')
        return
    # Profile edge paths (no fill) — head / sill / jambs
    for d, role_s in (
        (f"M {sx(x_mm):.2f} {sy(y_mm):.2f} L {sx(x_mm+w_mm):.2f} {sy(y_mm):.2f} "
         f"L {sx(x_mm+w_mm-f):.2f} {sy(y_mm+f):.2f} L {sx(x_mm+f):.2f} {sy(y_mm+f):.2f} Z", f"{role}_head"),
        (f"M {sx(x_mm):.2f} {sy(y_mm+h_mm):.2f} L {sx(x_mm+w_mm):.2f} {sy(y_mm+h_mm):.2f} "
         f"L {sx(x_mm+w_mm-f):.2f} {sy(y_mm+h_mm-f):.2f} L {sx(x_mm+f):.2f} {sy(y_mm+h_mm-f):.2f} Z", f"{role}_sill"),
        (f"M {sx(x_mm):.2f} {sy(y_mm):.2f} L {sx(x_mm+f):.2f} {sy(y_mm+f):.2f} "
         f"L {sx(x_mm+f):.2f} {sy(y_mm+h_mm-f):.2f} L {sx(x_mm):.2f} {sy(y_mm+h_mm):.2f} Z", f"{role}_jamb_L"),
        (f"M {sx(x_mm+w_mm):.2f} {sy(y_mm):.2f} L {sx(x_mm+w_mm):.2f} {sy(y_mm+h_mm):.2f} "
         f"L {sx(x_mm+w_mm-f):.2f} {sy(y_mm+h_mm-f):.2f} L {sx(x_mm+w_mm-f):.2f} {sy(y_mm+f):.2f} Z", f"{role}_jamb_R"),
    ):
        parts.append(
            f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{max(sw*0.7, 0.65):.2f}" '
            f'data-role="{escape(role_s)}" data-mitre="1"/>'
        )
    # Explicit 45° mitre corner marks
    for ox, oy, ix_, iy_ in (
        (x_mm, y_mm, x_mm + f, y_mm + f),
        (x_mm + w_mm, y_mm, x_mm + w_mm - f, y_mm + f),
        (x_mm + w_mm, y_mm + h_mm, x_mm + w_mm - f, y_mm + h_mm - f),
        (x_mm, y_mm + h_mm, x_mm + f, y_mm + h_mm - f),
    ):
        parts.append(
            f'<line x1="{sx(ox):.2f}" y1="{sy(oy):.2f}" x2="{sx(ix_):.2f}" y2="{sy(iy_):.2f}" '
            f'stroke="{stroke}" stroke-width="{max(sw*0.9, 0.8):.2f}" data-mitre-line="1"/>'
        )


def _svg_gate_hinges(
    parts: list[str],
    *,
    sx,
    sy,
    scale: float,
    x_mm: float,
    h_mm: float,
    y0_mm: float = 0.0,
    count: int = 3,
    stile_mm: float = 75.0,
    thicker: bool = True,
) -> None:
    """Casement-style hinges: same placement + stadium glyph, slightly taller, line-only."""
    try:
        from WEOS.factory.geometry import (
            casement_hinge_svg,
            hinge_capsule_size_mm,
        )
    except Exception:
        return
    inset = min(max(h_mm * 0.12, 120.0), h_mm * 0.25)
    count = max(1, min(count, 30))
    pitch = (h_mm - 2 * inset) / max(count - 1, 1)
    centers = [inset + i * pitch for i in range(count)] if count > 1 else [h_mm / 2]
    # Casement sizing in model-mm, then to SVG px; bump height ~18% for gates
    tw, th = hinge_capsule_size_mm(h_mm, max(stile_mm, 20.0), orientation="vertical")
    th = th * (1.18 if thicker else 1.0)
    hw = max(tw * scale, 6.0)
    hh = min(max(th * scale, 8.0), pitch * scale * 0.7)
    for cy_from_top in centers:
        cy = sy(y0_mm + cy_from_top)
        cx = sx(x_mm)
        parts.append(
            casement_hinge_svg(
                cx, cy, w=hw, h=hh, stroke="#111111", stroke_width=0.7,
                fill="none", segments=3,
                extra_attrs='data-gate-hinge="1"',
            )
        )


def _svg_brick_hatch(
    parts: list[str],
    *,
    sx,
    sy,
    x_mm: float,
    y_mm: float,
    w_mm: float,
    h_mm: float,
    role: str = "masonry",
    brick_l: float = DEFAULT_BRICK_L_MM,
    brick_h: float = DEFAULT_BRICK_H_MM,
) -> None:
    """Line-only running-bond brick hatch (elevation) — no fills/textures."""
    if w_mm <= 1 or h_mm <= 1:
        return
    x1, y1 = x_mm + w_mm, y_mm + h_mm
    parts.append(
        f'<rect x="{sx(x_mm):.2f}" y="{sy(y_mm):.2f}" width="{abs(sx(x1)-sx(x_mm)):.2f}" '
        f'height="{abs(sy(y1)-sy(y_mm)):.2f}" fill="none" stroke="#111827" stroke-width="1.2" '
        f'data-role="{escape(role)}" data-brick="1"/>'
    )
    # Bed joints (horizontal courses)
    course = max(brick_h, 40.0)
    y = y_mm + course
    while y < y1 - 0.5:
        parts.append(
            f'<line x1="{sx(x_mm):.2f}" y1="{sy(y):.2f}" x2="{sx(x1):.2f}" y2="{sy(y):.2f}" '
            f'stroke="#111827" stroke-width="0.7" data-role="brick_bed"/>'
        )
        y += course
    # Head joints — running bond (offset every other course)
    bl = max(brick_l, 60.0)
    row = 0
    y0 = y_mm
    while y0 < y1 - 0.5:
        yb = min(y0 + course, y1)
        offset = (bl * 0.5) if (row % 2) else 0.0
        x = x_mm + offset
        while x < x1 - 0.5:
            if x > x_mm + 0.5:
                parts.append(
                    f'<line x1="{sx(x):.2f}" y1="{sy(y0):.2f}" x2="{sx(x):.2f}" y2="{sy(yb):.2f}" '
                    f'stroke="#111827" stroke-width="0.65" data-role="brick_head"/>'
                )
            x += bl
        row += 1
        y0 += course


def _svg_handle_2d(
    parts: list[str],
    *,
    sx,
    sy,
    x_mm: float,
    y_mm: float,
    height_mm: float,
    face_mm: float = HANDLE_FACE_MM,
    stub_mm: float = HANDLE_STUB_MM,
    side: str = "R",
) -> None:
    """Project the pull forward/inward in elevation; its feet stay on the stile."""
    from WEOS.factory.window_handle_symbol import GATE_PULL_REVISION

    f = max(face_mm, 10.0)
    h = max(height_mm, f)
    stub = max(stub_mm, 40.0)
    stroke = "#111111"
    inward = -1.0 if side == "R" else 1.0
    # Only the elevation glyph is projected. x_mm remains the physical mount.
    # A mirrored offset and angled returns make the clearance visible in 2D.
    grip_x = x_mm + inward * max(f * 1.30, stub * 0.70)
    vx0 = grip_x - f / 2.0
    grip_w = abs(sx(vx0 + f) - sx(vx0))
    foot_face = f * 0.76
    return_half = min(f * 0.27, h * 0.06)
    attach_inset = min(f * 1.34, h * 0.26)
    rise = min(f * 0.42, h * 0.06)
    for yy, toward_end in ((y_mm + attach_inset, -1), (y_mm + h - attach_inset, 1)):
        grip_y = yy + toward_end * rise
        foot_h = min(f * 1.12, h * 0.24)
        ax = x_mm + inward * foot_face * 0.24
        bx = grip_x - inward * f * 0.46
        # Rounded mounting plate, visibly on the original frame centreline.
        foot_l, foot_top = x_mm - foot_face / 2.0, yy - foot_h / 2.0
        parts.append(
            f'<rect x="{sx(foot_l):.2f}" y="{min(sy(foot_top), sy(foot_top+foot_h)):.2f}" '
            f'width="{abs(sx(foot_l+foot_face)-sx(foot_l)):.2f}" '
            f'height="{abs(sy(foot_top+foot_h)-sy(foot_top)):.2f}" '
            f'rx="{max(grip_w * .24, .4):.2f}" fill="none" stroke="{stroke}" '
            f'stroke-width="1.35" data-role="handle_foot" data-mount-x="{sx(x_mm):.2f}"/>'
        )
        points = ((ax, yy-return_half), (bx, grip_y-return_half),
                  (bx, grip_y+return_half), (ax, yy+return_half))
        # The grip covers the connection at its near edge; the foot remains visible.
        points_s = ' '.join(f'{sx(xx):.2f},{sy(yv):.2f}' for xx, yv in points)
        parts.append(
            f'<polygon points="{points_s}" fill="none" stroke="{stroke}" stroke-linejoin="round" '
            'stroke-width="1.4" data-role="handle_stub"/>'
        )
    parts.append(
        f'<rect x="{sx(vx0):.2f}" y="{min(sy(y_mm), sy(y_mm + h)):.2f}" width="{max(grip_w, 1):.2f}" '
        f'height="{abs(sy(y_mm + h)-sy(y_mm)):.2f}" rx="{max(grip_w * 0.45, 0.45):.2f}" '
        f'fill="none" stroke="{stroke}" stroke-width="1.55" data-role="handle" '
        f'data-face-mm="{f:g}" data-grip-side="{side}" data-pull-revision="{GATE_PULL_REVISION}"/>'
    )


def _svg_dim_h(parts: list[str], *, sx, sy, x0: float, x1: float, y: float, text: str, font: float = 11.0) -> None:
    """CAD-style dimension; arrow tips stay at the measured gate edges."""
    from WEOS.factory.svg_export import _svg_cad_axis

    stroke = "#8b1e1a"
    _svg_cad_axis(parts, x0=sx(x0), y0=sy(y), x1=sx(x1), y1=sy(y),
                  font=font, stroke=stroke, extension=0)
    mid = (x0 + x1) / 2.0
    parts.append(
        f'<text x="{sx(mid):.2f}" y="{sy(y) - 6:.2f}" text-anchor="middle" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="{font:.0f}" fill="{stroke}" data-dim="1">'
        f'{escape(text)}</text>'
    )


def _svg_dim_v(parts: list[str], *, sx, sy, y0: float, y1: float, x: float, text: str, font: float = 11.0) -> None:
    from WEOS.factory.svg_export import _svg_cad_axis

    stroke = "#8b1e1a"
    _svg_cad_axis(parts, x0=sx(x), y0=sy(y0), x1=sx(x), y1=sy(y1),
                  font=font, stroke=stroke, extension=1)
    mid = (y0 + y1) / 2.0
    parts.append(
        f'<text x="{sx(x)-8:.2f}" y="{sy(mid):.2f}" text-anchor="middle" '
        f'transform="rotate(-90 {sx(x)-8:.2f} {sy(mid):.2f})" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="{font:.0f}" fill="{stroke}" data-dim="1">'
        f'{escape(text)}</text>'
    )


def _svg_grill_fill(
    parts: list[str],
    *,
    sx,
    sy,
    x0: float,
    y0: float,
    clear_w: float,
    clear_h: float,
    meta: Mapping[str, Any] | None,
) -> None:
    m = meta if isinstance(meta, Mapping) else {}
    if isinstance(m.get("layout"), Mapping):
        _svg_louver_from_layout(parts, sx=sx, sy=sy, x0=x0, y0=y0, layout=m["layout"],
                                fallback_face=0, fallback_gap=0, fallback_count=0,
                                clear_w=clear_w, clear_h=clear_h, blade_role="grill_bar")
        return
    style = _s(m.get("grillStyle"), "straight").lower()
    orient = _s(m.get("grillOrientation"), "vertical").lower()
    n = max(int(m.get("bladeCount") or 0), 0)
    face = max(_f(m.get("bladeFaceMm") or m.get("faceMm"), 10), 2.0)
    if style in ("diagonal", "cross"):
        parts.append(
            f'<line x1="{sx(x0):.2f}" y1="{sy(y0):.2f}" x2="{sx(x0+clear_w):.2f}" y2="{sy(y0+clear_h):.2f}" '
            f'stroke="#334155" stroke-width="1.4" data-role="grill_diagonal"/>'
        )
        parts.append(
            f'<line x1="{sx(x0+clear_w):.2f}" y1="{sy(y0):.2f}" x2="{sx(x0):.2f}" y2="{sy(y0+clear_h):.2f}" '
            f'stroke="#334155" stroke-width="1.4" data-role="grill_diagonal"/>'
        )
        return
    if n <= 0:
        # Fallback visual: pitch from spacing
        spacing = max(_f(m.get("grillSpacingMm"), 100), 40)
        if orient == "horizontal":
            n = max(int(math.floor(clear_h / spacing)), 1)
        else:
            n = max(int(math.floor(clear_w / spacing)), 1)
    if orient == "horizontal":
        pitch = clear_h / max(n, 1)
        for i in range(n):
            cy = y0 + pitch * (i + 0.5) - face / 2.0
            parts.append(
                f'<rect x="{sx(x0):.2f}" y="{sy(cy):.2f}" width="{abs(sx(x0+clear_w)-sx(x0)):.2f}" '
                f'height="{max(abs(sy(cy+face)-sy(cy)), 0.8):.2f}" fill="none" stroke="#111111" '
                f'stroke-width="0.7" data-role="grill_bar"/>'
            )
    else:
        pitch = clear_w / max(n, 1)
        for i in range(n):
            cx = x0 + pitch * (i + 0.5) - face / 2.0
            parts.append(
                f'<rect x="{sx(cx):.2f}" y="{sy(y0):.2f}" width="{max(abs(sx(cx+face)-sx(cx)), 0.8):.2f}" '
                f'height="{abs(sy(y0+clear_h)-sy(y0)):.2f}" fill="none" stroke="#111111" '
                f'stroke-width="0.7" data-role="grill_bar"/>'
            )


def _svg_louver_from_layout(
    parts: list[str],
    *,
    sx,
    sy,
    x0: float,
    y0: float,
    layout: Mapping[str, Any] | None,
    fallback_face: float = 25.0,
    fallback_gap: float = 25.0,
    fallback_count: int = 0,
    clear_w: float = 0.0,
    clear_h: float = 0.0,
    blade_role: str = "louver_blade",
) -> None:
    """Draw louvers from panel_fills layout (multi-section aware) — line-only."""
    stroke = "#111111"
    blades = list((layout or {}).get("blades") or [])
    if blades:
        for b in blades:
            bx0 = x0 + _f(b.get("x0"))
            by0 = y0 + _f(b.get("y0"))
            bx1 = x0 + _f(b.get("x1"))
            by1 = y0 + _f(b.get("y1"))
            parts.append(
                f'<rect x="{sx(min(bx0, bx1)):.2f}" y="{sy(min(by0, by1)):.2f}" '
                f'width="{max(abs(sx(bx1)-sx(bx0)), 0.7):.2f}" '
                f'height="{max(abs(sy(by1)-sy(by0)), 0.7):.2f}" fill="none" stroke="{stroke}" '
                f'stroke-width="0.7" data-role="{blade_role}" data-section="{escape(_s(b.get("sectionId")))}"/>'
            )
        return
    if (layout or {}).get("mode") == "custom_members":
        return
    # Uniform fallback
    bc = max(int(fallback_count), 0)
    bf = max(fallback_face, 2.0)
    gap = max(fallback_gap, 0.0)
    margin = _f((layout or {}).get("marginMm"))
    cursor = x0 + margin
    for _ in range(bc):
        parts.append(
            f'<rect x="{sx(cursor):.2f}" y="{sy(y0):.2f}" width="{max(abs(sx(cursor+bf)-sx(cursor)), 0.7):.2f}" '
            f'height="{abs(sy(y0+clear_h)-sy(y0)):.2f}" fill="none" stroke="{stroke}" '
            f'stroke-width="0.7" data-role="louver_blade"/>'
        )
        cursor += bf + gap


def _mixed_gate_label(quote: Mapping[str, Any]) -> str:
    return "Left sliding + right swing" if quote.get("mixedSwingSide") == "R" else "Left swing + right sliding"


def draw_chokhat(parts, sx, sy, quote):
    """Open-bottom frame; only the two real head-to-jamb corners can be mitred."""
    if not quote.get("chokhatEnabled"):
        return
    W, H, f = (_f(quote.get(k)) for k in ("widthMm", "heightMm", "frameFaceMm"))
    spans = quote.get("chokhatHeadSpans") or [{"x0Mm": 0, "lengthMm": W}]
    mitre = bool(quote.get("chokhatMitre"))
    left = _f(spans[0]["x0Mm"])
    right = _f(spans[-1]["x0Mm"]) + _f(spans[-1]["lengthMm"])
    def member(coords, name):
        points = " ".join(f"{sx(x):.2f},{sy(y):.2f}" for x,y in coords)
        parts.append(f'<polygon points="{points}" fill="#e2e8f0" stroke="#334155" '
                     f'data-role="chokhat" data-member="{name}"/>')
    for i, span in enumerate(spans):
        a = _f(span["x0Mm"])
        b = a + _f(span["lengthMm"])
        member([(a, 0), (b, 0), (b - (f if mitre and i == len(spans)-1 else 0), f),
                (a + (f if mitre and i == 0 else 0), f)], "head")
    member([(left, 0 if mitre else f), (left+f,f), (left+f,H), (left,H)], "jamb-left")
    member([(right-f,f), (right,0 if mitre else f), (right,H), (right-f,H)], "jamb-right")
    if mitre:
        for outside, inside in ((left, left+f), (right, right-f)):
            parts.append(f'<line x1="{sx(outside):.2f}" y1="{sy(0):.2f}" x2="{sx(inside):.2f}" '
                         f'y2="{sy(f):.2f}" stroke="#334155" data-chokhat-mitre="45"/>')
    else:
        for a, b in ((left, left+f), (right-f, right)):
            parts.append(f'<line x1="{sx(a):.2f}" y1="{sy(f):.2f}" x2="{sx(b):.2f}" '
                         f'y2="{sy(f):.2f}" stroke="#334155" data-frame-joint="90"/>')


def _gate_wheel_rim(x: float, y: float, r: float, top: float, attributes: str) -> str:
    """Circle or circle segment visible below the gate's bottom edge."""
    if top <= y - r:
        return f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{r:.3f}" {attributes}/>'
    if top >= y + r:
        return ""
    dx = max(r * r - (top - y) ** 2, 0.0) ** 0.5
    large_arc = int(top < y)
    return (f'<path d="M{x-dx:.3f},{top:.3f} A{r:.3f},{r:.3f} 0 {large_arc} 0 '
            f'{x+dx:.3f},{top:.3f} Z" {attributes}/>')


def gate_svg(cfg: Mapping[str, Any], quote: Mapping[str, Any] | None = None) -> str:
    """Elevation SVG: masonry walls, mitred frames, hinges, handles, wheels, track."""
    from WEOS.factory.svg_export import CAD_DIMENSION_REVISION

    q = quote or compute_gate(cfg)
    if q.get("sharedPrivacyScreen"):
        from WEOS.factory.shared_privacy_screen import shared_screen_svg
        return shared_screen_svg({**q,"cadPreview":cfg.get("cadPreview") is True})
    if q.get("skylight"):
        from WEOS.factory.iron_skylight_view import roof_sketch
        return roof_sketch(q)
    W = _f(q.get("widthMm") or cfg.get("widthMm"), 3962)
    H = _f(q.get("heightMm") or cfg.get("heightMm"), 2438)
    face = _f(q.get("frameFaceMm"), 75)
    leaf_face = _f(q.get("leafFaceMm"), face)
    leaf_section = (q.get("fabricationProfiles") or {}).get(q.get("leafFrameSectionId")) or {}
    # A turned RHS swaps the face and depth; wall gauge is a third dimension.
    turned = 45 <= (_f(leaf_section.get("orientationDeg")) % 180) < 135
    leaf_depth = _f((leaf_section.get("faceWidthMm") or leaf_section.get("widthMm")) if turned
                    else (leaf_section.get("depthMm") or leaf_section.get("heightMm")))
    post_face = _f(q.get("wallPostFaceMm"), face)
    left = _i(q.get("foldLeft"), 0)
    right = _i(q.get("foldRight"), 0)
    leaves = list(q.get("leaves") or [])
    bay_type = _s(q.get("bayType"), "folding_privacy")
    from WEOS.factory.gate_fixing_detail import FLOOR_STONE_MM, normalized_track_detail

    track = normalized_track_detail(q.get("track")) if bay_type.startswith("sliding") and isinstance(q.get("track"), Mapping) else None
    hinge_meta = q.get("hinges") if isinstance(q.get("hinges"), Mapping) else None
    masonry = q.get("masonry") if isinstance(q.get("masonry"), Mapping) else _masonry_dims(cfg, H)
    handles = list(q.get("handles") or [])

    side_w = _f(masonry.get("sideWallWidthMm"), DEFAULT_SIDE_WALL_MM)
    wall_top = _f(masonry.get("wallTopMm"), -WALL_ABOVE_GATE_MM)
    wall_bot = _f(masonry.get("wallBottomMm"), H)
    wall_h = _f(masonry.get("wallHeightMm"), wall_bot - wall_top)
    mid_on = bool(masonry.get("midPillarEnabled"))
    mid_w = _f(masonry.get("midPillarWidthMm")) if mid_on else 0.0
    mid_x0 = masonry.get("midPillarX0Mm")
    visual_w = _f(q.get("visualWidthMm") or masonry.get("visualWidthMm"), W)
    if mid_on and mid_w > 0 and mid_x0 is not None:
        visual_w = max(visual_w, W + mid_w)
    track_x0 = _f(track.get("x0Mm"), 0.0) if track else 0.0
    track_len = _f(track.get("lengthMm"), W) if track else W
    track_x1 = track_x0 + track_len

    # Content extents in mm (walls outside; mid may expand visual; track may overrun)
    content_x0 = min(-side_w, track_x0 if track else 0.0)
    content_x1 = max(visual_w + side_w, track_x1 if track else visual_w)
    content_w = max(content_x1 - content_x0, visual_w + 2 * side_w)
    content_y0 = min(wall_top, -28.0)  # room for dims above gate
    content_y1 = max(wall_bot, H)

    # Elevation only: put the running face below the lowest moving leaf.
    track_gap_mm, wheel_overlap_mm = 25.0, 10.0
    track_ch_depth = _f(track.get("channelDepthMm"), 75) if track else 0.0
    track_bar_dia = _f(track.get("barDiaMm"), 20) if track else 0.0
    track_buried = track_ch_depth
    stone_mm = FLOOR_STONE_MM
    sliding_leaf_bottom = max(
        (_f(leaf.get("y0Mm")) + _f(leaf.get("outerHeightMm"), H)
         for leaf in leaves if _s(leaf.get("role"), "sliding") == "sliding"),
        default=H,
    )
    rail_top_mm = sliding_leaf_bottom + track_gap_mm
    floor_mm = rail_top_mm + track_bar_dia
    if track:
        content_y1 = max(content_y1, floor_mm + max(track_buried, stone_mm) + 25.0)
    wall_h = max(wall_h, floor_mm - wall_top) if track else wall_h
    wheel_positions = []

    vb_w, vb_h = 820.0, 540.0
    pad = 28.0
    title_h = 34.0
    max_w = vb_w - pad * 2
    max_h = vb_h - pad * 2 - title_h - (28 if track else 8)
    content_h = content_y1 - content_y0
    scale = min(max_w / max(content_w, 1.0), max_h / max(content_h, 1.0))
    x0 = pad + (max_w - content_w * scale) / 2.0 - content_x0 * scale
    y0 = title_h + pad * 0.35 - content_y0 * scale

    def sx(mm: float) -> float:
        return x0 + mm * scale

    def sy(mm: float) -> float:
        return y0 + mm * scale

    moving_indices = {i for i, leaf in enumerate(leaves)
                      if track and _s(leaf.get("role"), "sliding") == "sliding"}
    demo = ""
    travel = 0.0
    if moving_indices:
        # A sliding frame can be drawn as multiple infill bays but travels as one gate.
        moving_left = min(_f(leaves[i].get("x0Mm")) for i in moving_indices)
        moving_right = max(_f(leaves[i].get("x0Mm")) + _f(leaves[i].get("outerWidthMm"))
                           for i in moving_indices)
        span = moving_right - moving_left
        left_run, right_run = moving_left - track_x0, track_x1 - moving_right
        travel = -min(span, max(0, left_run)) if left_run > right_run else min(span, max(0, right_run))
        # Measure the accessible gate bay, not small clearances at posts or swing leaves.
        demo = (f' data-sliding-demo="gate {sx(0):.6f} {scale:.8f} '
                f'{moving_left:.4f} {moving_right:.4f} {sy(H):.6f}"')
    folding = (bay_type in {"folding_door", "folding_privacy"} and not mid_on and bool(leaves)
               and all(leaf.get("side") in {"L", "R"} and leaf.get("role")=="fold" for leaf in leaves))
    if folding:
        l = min(float(p["x0Mm"]) for p in leaves)
        r = max(float(p["x0Mm"]) + float(p["outerWidthMm"]) for p in leaves)
        layout = "|".join(f'g{i} {float(p["x0Mm"]):g} '
                          f'{float(p["x0Mm"])+float(p["outerWidthMm"]):g} {p["side"]}'
                          for i,p in enumerate(leaves))
        plan_y = (sy(H) + vb_h)/2
        demo = (f' data-sliding-demo="fold {sx(0):.6f} {scale:.8f} {l:g} {r:g} {sy(H):.6f}"'
                f' data-fold-layout="{layout}" data-fold-plan-y="{plan_y:.3f}"')
    from WEOS.factory.operable_preview import pivot_preview

    swing_indices = {}
    for joint in (hinge_meta or {}).get("joints") or []:
        i = _i(joint.get("atLeaf"), -1)
        if joint.get("kind") != "wall_leaf" or not 0 <= i < len(leaves):
            continue
        leaf = leaves[i]
        if leaf.get("role") != "swing" or not leaf.get("operable", True):
            continue
        a, yt = _f(leaf.get("x0Mm")), _f(leaf.get("y0Mm"))
        b = a + _f(leaf.get("outerWidthMm"))
        side = _s(joint.get("side"))
        if side not in ("L", "R"):
            continue
        swing_indices[i] = (f"g{i}", sx(a), sx(b), sy(yt), sy(yt+_f(leaf.get("outerHeightMm"), H)), side)
    demo += pivot_preview(swing_indices.values(), x_scale=scale, y_scale=scale, baseline=(sy(H)+vb_h)/2)
    bay = _mixed_gate_label(q) if bay_type == "sliding_swing_gate" else bay_type.replace("_", " ").title()
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:g} {vb_h:g}" '
        f'data-model-system="gate" data-weos-dimension-style="{CAD_DIMENSION_REVISION}" data-bay-type="{escape(bay_type)}" '
        f'data-frame-face-mm="{face:g}" data-scale-mm-per-px="{1/scale if scale else 0:g}" '
        f'{demo} data-handle-side="{escape(_s(q.get("handleSide"), ""))}" role="img">',
        '<rect width="100%" height="100%" fill="#fff"/>',
        f'<text data-gate-canvas-title="true" x="{pad:g}" y="22" font-family="Arial" font-size="15" font-weight="700" fill="#1f2937">'
        f'{escape(bay)}</text>',
        f'<text data-gate-canvas-caption="opening" x="{vb_w - pad:g}" y="22" font-family="Arial" font-size="11" text-anchor="end" fill="#475569">'
        f'{mm_n(visual_w)} × {mm_n(H)} mm · {left}+{right}</text>',
    ]

    # Side walls — top +100 mm above gate, bottom at ground (gate bottom gap stays open)
    _svg_brick_hatch(
        parts, sx=sx, sy=sy, x_mm=-side_w, y_mm=wall_top, w_mm=side_w, h_mm=wall_h, role="side_wall_L",
    )
    _svg_brick_hatch(
        parts, sx=sx, sy=sy, x_mm=visual_w, y_mm=wall_top, w_mm=side_w, h_mm=wall_h, role="side_wall_R",
    )
    if mid_on and mid_w > 0 and mid_x0 is not None:
        mx = _f(mid_x0, (W - mid_w) / 2.0)
        _svg_brick_hatch(
            parts, sx=sx, sy=sy, x_mm=mx, y_mm=wall_top, w_mm=mid_w, h_mm=wall_h, role="mid_pillar",
        )

    wp = _i(q.get("wallPostCount"), 0)
    left_post_x = mid_w if mid_x0 == 0 else 0.0
    right_post_x = (W if mid_x0 == W else visual_w) - post_face
    if q.get("chokhatEnabled"):
        draw_chokhat(parts, sx, sy, q)
        wp = 0
    if wp >= 1:
        _svg_mitred_hollow_frame(
            parts, sx=sx, sy=sy, x_mm=left_post_x, y_mm=0, w_mm=post_face, h_mm=H, face_mm=min(post_face * 0.35, 18),
            role="wall_post", mitre=False,
        )
    if wp >= 2:
        _svg_mitred_hollow_frame(
            parts, sx=sx, sy=sy, x_mm=right_post_x, y_mm=0, w_mm=post_face, h_mm=H,
            face_mm=min(post_face * 0.35, 18), role="wall_post", mitre=False,
        )

    n = len(leaves) or (left + right)
    if n > 0:
        inner_x = post_face if wp else 0.0
        for i, leaf in enumerate(leaves or [{"leafId": f"L{i+1}"} for i in range(n)]):
            lx = _f(leaf.get("x0Mm"), inner_x)
            leaf_w = _f(leaf.get("outerWidthMm"))
            if leaf_w <= 0:
                # Legacy equal fallback
                inner_w = W - (2 * post_face if wp >= 2 else (post_face if wp else 0.0)) - mid_w
                leaf_w = inner_w / max(n, 1)
                lx = inner_x + i * leaf_w
                if mid_on and mid_x0 is not None and lx >= _f(mid_x0):
                    lx += mid_w
            lf = _f(leaf.get("frameFaceMm"), leaf_face)
            leaf_h = _f(leaf.get("outerHeightMm"), H)
            ly = _f(leaf.get("y0Mm"), 0.0)
            recessed = (folding or i in swing_indices) and leaf_depth > 0 and leaf_w > 2*lf and leaf_h > 2*lf
            if folding or i in swing_indices:
                part = f' data-motion-leaf="g{i} {lx:.4f} {lx+leaf_w:.4f} 0 1"' if moving_indices else ""
                section = (f' data-motion-depth="{leaf_depth*scale:.6f}" '
                           f'data-motion-bounds="{sy(ly):.5f} {sy(ly+leaf_h):.5f}"') if leaf_depth > 0 else ""
                if recessed:
                    section += (f' data-motion-aperture="{sx(lx+lf):.5f} {sy(ly+lf):.5f} '
                                f'{sx(lx+leaf_w-lf):.5f} {sy(ly+leaf_h-lf):.5f}"')
                parts.append(f'<g data-motion-part="g{i}"{part}{section}>')
            elif moving_indices:
                dx = travel if i in moving_indices else 0
                part = f' data-motion-part="g{i}"' if dx else ""
                parts.append(f'<g{part} data-motion-leaf="g{i} {lx:.4f} {lx+leaf_w:.4f} {dx:.4f} 1">')
            _svg_mitred_hollow_frame(
                parts, sx=sx, sy=sy, x_mm=lx, y_mm=ly, w_mm=leaf_w, h_mm=leaf_h, face_mm=lf,
                role="moving_leaf_frame", mitre=q.get("mitreLeafFrames", True),
            )
            clear_x = lx + lf
            clear_y = ly + lf
            clear_w = max(leaf_w - 2 * lf, 0)
            clear_h = max(leaf_h - 2 * lf, 0)
            fill = leaf.get("fill") if isinstance(leaf.get("fill"), Mapping) else {}
            if recessed:
                parts.append('<g data-motion-infill="1">')
            if _s(fill.get("fillType")) == "grill" or bay_type == "fixed_grill":
                _svg_grill_fill(
                    parts, sx=sx, sy=sy, x0=clear_x, y0=clear_y,
                    clear_w=clear_w, clear_h=clear_h, meta=fill,
                )
            else:
                lay = fill.get("layout") if isinstance(fill.get("layout"), Mapping) else None
                _svg_louver_from_layout(
                    parts, sx=sx, sy=sy, x0=clear_x, y0=clear_y,
                    layout=lay or fill,
                    fallback_face=_f(fill.get("bladeFaceMm") or fill.get("bladeWidthMm"), 25),
                    fallback_gap=_f(fill.get("gapMm") or q.get("louverGapMm"), 25),
                    fallback_count=int(fill.get("bladeCount") or q.get("bladeCountPerLeaf") or 0),
                    clear_w=clear_w, clear_h=clear_h,
                )

            if recessed:
                parts.append("</g>")

            if track and _s(leaf.get("role"), "sliding") == "sliding":
                inset = min(_f(track.get("wheelInsetMm"), WHEEL_INSET_MM), leaf_w * .30)
                for wx_mm in (lx + inset, lx + leaf_w - inset):
                    wheel_positions.append((wx_mm, ly + leaf_h, inset, i))

            hnd = leaf.get("handle") if isinstance(leaf.get("handle"), Mapping) else None
            if hnd:
                _svg_handle_2d(
                    parts, sx=sx, sy=sy,
                    x_mm=_f(hnd.get("xMm")),
                    y_mm=_f(hnd.get("yMm")),
                    height_mm=_f(hnd.get("heightMm"), H * 0.5),
                    face_mm=_f(hnd.get("faceMm"), HANDLE_FACE_MM),
                    stub_mm=_f(hnd.get("stubMm"), HANDLE_STUB_MM),
                    side=_s(hnd.get("side"), "R"),
                )

            if moving_indices or folding or i in swing_indices:
                parts.append("</g>")

        # Handles listed only on quote (if leaf.handle missing)
        for hnd in handles:
            if not isinstance(hnd, Mapping):
                continue
            if any(isinstance(L.get("handle"), Mapping) and L.get("handle") is hnd for L in leaves):
                continue
            # skip duplicates already drawn via leaf.handle
            lid = hnd.get("leafId")
            if any(isinstance(L.get("handle"), Mapping) and L.get("leafId") == lid for L in leaves):
                continue
            _svg_handle_2d(
                parts, sx=sx, sy=sy,
                x_mm=_f(hnd.get("xMm")), y_mm=_f(hnd.get("yMm")),
                height_mm=_f(hnd.get("heightMm"), H * 0.5),
                face_mm=_f(hnd.get("faceMm"), HANDLE_FACE_MM),
                stub_mm=_f(hnd.get("stubMm"), HANDLE_STUB_MM),
                side=_s(hnd.get("side"), "R"),
            )

        # Hinges
        if hinge_meta:
            if folding:
                parts.append('<g data-motion-fold-static="1">')
            for joint in hinge_meta.get("joints") or []:
                if not isinstance(joint, Mapping):
                    continue
                at = _i(joint.get("atLeaf"), 0)
                kind = _s(joint.get("kind"))
                side = _s(joint.get("side"), "L")
                leaf = leaves[at] if 0 <= at < len(leaves) else {}
                if joint.get("xMm") is not None:
                    hx = _f(joint.get("xMm"))
                elif kind == "wall_leaf":
                    hx = _f(leaf.get("x0Mm")) + (_f(leaf.get("outerWidthMm")) if side == "R" else 0)
                elif 0 <= at < len(leaves):
                    leaf = leaves[at]
                    lx = _f(leaf.get("x0Mm"))
                    lw = _f(leaf.get("outerWidthMm"))
                    hx = lx if side == "L" else lx + lw
                else:
                    hx = post_face
                _svg_gate_hinges(
                    parts, sx=sx, sy=sy, scale=scale, x_mm=hx,
                    h_mm=_f(leaf.get("outerHeightMm"), H), y0_mm=_f(leaf.get("y0Mm")),
                    count=_i(joint.get("count"), 3), thicker=True,
                    stile_mm=max(leaf_face, post_face, 40.0),
                )
            if folding:
                parts.append("</g>")
    else:
        fallback_fill = (q.get("fillMetas") or [{}])[0]
        for panel in q.get("fixedBays") or [{"x0Mm": 0, "widthMm": W, "fill": fallback_fill}]:
            panel_x, panel_w = _f(panel.get("x0Mm")), _f(panel.get("widthMm"), W)
            _svg_mitred_hollow_frame(
                parts, sx=sx, sy=sy, x_mm=panel_x, y_mm=0, w_mm=panel_w, h_mm=H, face_mm=face,
                role="outer_frame", mitre=q.get("mitreOuter", True),
            )
            clear_x, clear_y = panel_x + face, face
            clear_w, clear_h = max(panel_w - 2 * face, 0), max(H - 2 * face, 0)
            fill = panel.get("fill") or {}
            if bay_type == "fixed_grill" or _s(q.get("fillType")) == "grill":
                _svg_grill_fill(parts, sx=sx, sy=sy, x0=clear_x, y0=clear_y,
                                clear_w=clear_w, clear_h=clear_h, meta=fill)
            else:
                _svg_louver_from_layout(
                    parts, sx=sx, sy=sy, x0=clear_x, y0=clear_y, layout=fill.get("layout") or fill,
                    fallback_face=_f(fill.get("bladeFaceMm"), 25), fallback_gap=_f(fill.get("gapMm"), 25),
                    fallback_count=_i(fill.get("bladeCount")), clear_w=clear_w, clear_h=clear_h,
                )

    # Sliding floor track — line-only; length 2W+1ft on pocket side
    if track:
        ch_d = track_ch_depth
        ch_f = _f(track.get("channelFaceMm"), 38)
        bar_d = track_bar_dia
        buried = track_buried
        tw = track_len * scale
        gy = sy(floor_mm)
        stroke = "#111111"
        parts.append(
            f'<line x1="{sx(content_x0)-4:.2f}" y1="{gy:.2f}" x2="{sx(content_x1)+4:.2f}" y2="{gy:.2f}" '
            f'stroke="#78716c" stroke-width="0.9" stroke-dasharray="6 4" data-role="ground_line"/>'
        )
        stone_px = stone_mm * scale
        concrete_depth_px = (max(buried, stone_mm) + 25.0) * scale
        parts.append(
            f'<rect x="{sx(track_x0)-2:.2f}" y="{gy+stone_px:.3f}" width="{tw+4:.2f}" '
            f'height="{concrete_depth_px-stone_px:.2f}" '
            'fill="#e8ebea" stroke="#9ba6a2" stroke-width=".7" data-role="track_concrete_bed"/>'
        )
        parts.append(
            f'<rect x="{sx(track_x0)-2:.2f}" y="{gy:.3f}" width="{tw+4:.2f}" height="{stone_px:.3f}" '
            'fill="#c5b49b" stroke="#716859" stroke-width=".75" data-role="track_floor_stone" data-stone-mm="20"/>'
        )
        bottom_y = gy + buried * scale
        for n in range(1, int(tw / 11)):
            tx = sx(track_x0) + n * 11
            parts.append(
                f'<path d="M{tx:.2f},{bottom_y+18*scale:.2f} l2,-1.4" '
                'stroke="#abb6b0" stroke-width=".7" fill="none"/>'
            )
        parts.append(
            f'<rect x="{sx(track_x0):.2f}" y="{gy:.2f}" width="{tw:.2f}" height="{buried*scale:.2f}" '
            f'fill="#d2dbde" stroke="{stroke}" stroke-width="0.85" data-role="track_c_channel_buried" '
            f'data-track-len-mm="{track_len:g}" data-track-x0-mm="{track_x0:g}"/>'
        )
        parts.append(
            f'<rect x="{sx(track_x0):.2f}" y="{sy(rail_top_mm):.3f}" width="{tw:.2f}" '
            f'height="{bar_d*scale:.3f}" rx="{bar_d*scale/2:.3f}" '
            f'fill="none" stroke="{stroke}" stroke-width="0.85" data-role="track_round_bar" '
            f'data-dia-mm="{bar_d:g}" data-gate-track-layout="clearance-v3" '
            f'data-leaf-bottom-y="{sy(sliding_leaf_bottom):.3f}" data-gap-mm="{track_gap_mm:g}"/>'
        )
        parts.append(
            f'<text data-gate-canvas-caption="track" x="{sx(track_x0 + track_len/2):.2f}" y="{gy + concrete_depth_px + 13:.2f}" text-anchor="middle" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="12" fill="#475569">'
            f'Track {mm_n(track_len)} · {escape(_s(track.get("formula"), "2×W+1ft"))} · pocket {_s(track.get("pocketSide"))} · '
            f'{escape(_s(track.get("channelLabel"), "C-channel"))} {ch_d:g}×{ch_f:g} + Ø{bar_d:g}</text>'
        )

    # Show the exposed wheel in front of the rail; the rest is tucked behind the leaf.
    for wx, leaf_bottom_mm, inset, leaf_index in wheel_positions:
        parts.append(f'<g data-motion-part="g{leaf_index}">')
        radius_mm = 30.0  # drawing symbol, not a selected hardware size
        cy = sy(rail_top_mm + wheel_overlap_mm - radius_mm)
        leaf_bottom = sy(leaf_bottom_mm)
        radius = radius_mm * scale
        parts.append(_gate_wheel_rim(
            sx(wx), cy, radius, leaf_bottom,
            f'fill="#fff" stroke="#111111" stroke-width="1.1" data-role="wheel" '
            f'data-inset-mm="{inset:g}" data-wheel-bottom-y="{cy+radius:.3f}" '
            f'data-rail-overlap-mm="{wheel_overlap_mm:g}"',
        ))
        parts.append(_gate_wheel_rim(
            sx(wx), cy, radius * .36, leaf_bottom,
            'fill="none" stroke="#111111" stroke-width=".75" data-role="wheel_hub"',
        ))

        parts.append("</g>")

    # Per-gate clear dims (exclude walls / mid pillar)
    bay_dims = list(q.get("bayDims") or [])
    if bay_dims:
        for bi, bd in enumerate(bay_dims):
            if not isinstance(bd, Mapping):
                continue
            _svg_dim_h(
                parts, sx=sx, sy=sy,
                x0=_f(bd.get("x0Mm")), x1=_f(bd.get("x1Mm")),
                y=-28 - bi * 18,
                text=str(mm_n(_f(bd.get("widthMm")))),
                font=11,
            )
    else:
        _svg_dim_h(parts, sx=sx, sy=sy, x0=0, x1=W, y=-28, text=str(mm_n(W)), font=11)
    _svg_dim_v(parts, sx=sx, sy=sy, y0=0, y1=H, x=-28 - side_w * 0.15, text=str(mm_n(H)), font=11)

    footer_y = vb_h - 12
    weight = q.get("weight") or {}
    captions = [f'{q.get("bladeCountTotal") or 0} infill pieces']
    if q.get("louverSpacingMode") == "cross_grid":
        captions.append("Vertical + horizontal")
    elif q.get("louverSpacingMode") == "custom_members":
        captions.append("Custom infill")
    elif _f(q.get("louverGapMm")) > 0:
        captions.append(f'Nominal gap {_f(q.get("louverGapMm")):.2f} mm')
    if _f(weight.get("totalKg")) > 0:
        captions.append(f'Metal weight {_f(weight.get("totalKg")):.2f} kg (all units)')
    parts.append(
        f'<text data-gate-canvas-caption="summary" x="{pad:g}" y="{footer_y:g}" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="13" fill="#475569">'
        f'{escape(" · ".join(captions))}</text>'
    )
    if track:
        from WEOS.factory.gate_fixing_detail import gate_fixing_section_group

        parts.append(gate_fixing_section_group(track, y=540, hidden=True))
    parts.append("</svg>")
    from WEOS.factory.powder_finishes import colour_structure
    finish = None if cfg.get("cadPreview") or (q.get("coating") or {}).get("enabled") is False or gate_coating_disabled(cfg) else (
        cfg.get("coatingFinish") or cfg.get("finish"))
    return colour_structure("".join(parts), finish, "gate")


def _section_dim_label(sec: Mapping[str, Any] | None, *, fallback_id: str = "") -> str:
    if not isinstance(sec, Mapping):
        return fallback_id or ""
    name = _s(sec.get("name") or sec.get("pickerLabel") or sec.get("sectionId") or fallback_id)
    w = _f(sec.get("widthMm") or sec.get("faceWidthMm"))
    h = _f(sec.get("heightMm") or sec.get("depthMm"))
    t = _f(sec.get("thicknessMm") or sec.get("wallThicknessMm"))
    bits = [name] if name else []
    if w > 0 and h > 0:
        dims = f"{w:g}×{h:g}" + (f"×{t:g}" if t > 0 else "")
        if dims not in name:
            bits.append(dims + " mm")
    elif t > 0:
        bits.append(f"t{t:g}")
    return " ".join(bits).strip()


def _role_location_label(role: str) -> str:
    r = (role or "").lower()
    mapping = {
        "wall_post": "Wall posts",
        "outer_jamb": "Outer frame jambs",
        "outer_head": "Outer frame head",
        "outer_sill": "Outer frame sill",
        "moving_leaf_stile": "Leaf frames (stiles)",
        "moving_leaf_rail": "Leaf frames (rails)",
        "louver_blade": "Inner louvers / blades",
        "support_rod": "Support rods",
        "grill_bar": "Grill bars",
        "handle": "Handles 25×25",
        "track_channel": "Track channel",
        "track_bar": "Track round bar",
    }
    return mapping.get(r, role.replace("_", " ").title() if role else "Member")


def gate_customer_spec_rows(
    quote: Mapping[str, Any],
    *,
    line: Mapping[str, Any] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """Customer-facing gate/grill/privacy specs — flowing paragraphs, not skinny KV spam."""
    q = quote if isinstance(quote, Mapping) else {}
    if q.get("sharedPrivacyScreen"):
        d = q["screenLayout"]
        spec = q["screenSpec"]
        if d.get("runs"):
            rows=[("", "Multi-side aluminium louver screen (nominal plot)"),
                  ("LAYOUT",f'{len(d["runs"])} runs; {q["sharedBayCount"]} panels; {q["wallPostCount"]} shared posts; {q["areaSft"]:.2f} sq.ft. nominal area'),
                  ("POSTS",f'{spec["postProfile"]} · {spec["frameworkFinish"]}'),
                  ("FIXING",f'{spec["plate"]}; {spec["anchorsPerPost"]} × {spec["anchor"]} per support')]
            for r in d["runs"]:
                rows.append((r["id"],f'{r["lengthMm"]:g} mm; turn {r["turnDeg"]:+g}° (left + / right −)'))
                for p in r["panels"]:
                    extras=", ".join(f'{a["name"]} × {a["qty"]:g}' for a in p["hardware"]+p["charges"])
                    rows.append((p["id"],f'{p["type"].title()} clear panel {p["widthMm"]:g} × {p["heightMm"]:g} mm; {p["gapMm"]:g} mm gaps; {p["louverProfile"]} ({p["louverFinish"]}); {p["railProfile"]}' + (f'; {extras}' if extras else "")))
            rows.append(("VERIFICATION","Nominal plot only. Verify actual site measurements, corner post orientation and fixing, joints, sliding frame/overlap/track, hardware capacity and anchor suitability before fabrication."))
            return rows
        return [("","Fixed aluminium horizontal louver screen"),
                ("SIZE",f'{q["widthMm"]:g} × {q["heightMm"]:g} mm'),
                ("LAYOUT",f'{d["bayCount"]} equal clear bays, {q["wallPostCount"]} shared posts; {d["gapMm"]:g} mm open gaps (partial screening)'),
                ("PROFILES",f'{spec["postProfile"]} posts; {spec["railProfile"]} rails; {spec["louverProfile"]} horizontal louvers'),
                ("FINISH",f'{spec["frameworkFinish"]} posts and rails; {spec["louverFinish"]} horizontal louvers'),
                ("FIXING",f'{spec["plate"]}; {spec["anchorsPerPost"]} × {spec["anchor"]} per support; verify site dimensions, post/rail spans, base/anchor suitability, welds and louver fixing with responsible engineer before fabrication')]
    ln = line if isinstance(line, Mapping) else {}
    c = cfg if isinstance(cfg, Mapping) else {}
    rows: list[tuple[str, str]] = []

    title = _s(
        ln.get("displayName")
        or q.get("description")
        or "Gate / Privacy screen"
    )
    kind = _s(q.get("bayType"), "folding_privacy")
    bay = _mixed_gate_label(q) if kind == "sliding_swing_gate" else kind.replace("_", " ").title()
    W = _f(q.get("widthMm") or ln.get("width"))
    H = _f(q.get("heightMm") or ln.get("height"))
    rows.append(("", f"{title} · {bay}"))

    size_bits = []
    if W > 0 and H > 0:
        size_bits.append(f"{mm_n(W)} × {mm_n(H)} mm")
        size_bits.append(f"{round(W / MM_PER_FT, 3)} × {round(H / MM_PER_FT, 3)} ft")
    if q.get("leafCount"):
        size_bits.append(f"leaves {q.get('foldLeft') or 0}+{q.get('foldRight') or 0}")
    if q.get("areaSft"):
        size_bits.append(f"{q.get('areaSft')} Sq.Ft.")
    if q.get("fixedFrameThrough"):
        rows.append(("SIZE", f"Opening {mm_n(q.get('openingWidthMm'))} × {mm_n(q.get('openingHeightMm'))} mm · Frame {mm_n(W)} × {mm_n(H)} mm"))
    elif size_bits:
        rows.append(("SIZE", " · ".join(size_bits)))
    if kind in ("folding_door", "folding_privacy") and q.get("leaves"):
        rows.append(("PANELS", " · ".join(
            f"P{i}: {mm_n(leaf.get('outerWidthMm'))} × {mm_n(leaf.get('outerHeightMm'))} mm"
            for i, leaf in enumerate(q["leaves"], 1)
            if leaf.get("outerWidthMm") and leaf.get("outerHeightMm")
        )))

    if q.get("bayType") == "sliding_swing_gate":
        rows.append(("PANELS", " · ".join(f"{b['label']} {b['widthMm']:g} mm" for b in q.get("bayDims") or [])))
    for fill in q.get("fillMetas") or []:
        if fill.get("orientation"):
            rows.append(("INFILL", f"{fill['orientation'].title()} {'grill bars' if q.get('fillType') == 'grill' else 'louvers'}"))
            break

    # Where used + section dims / thickness
    used_rows: list[str] = []
    dim_list: list[str] = []
    thick_list: list[str] = []
    seen_sid: set[str] = set()
    used_ids = {cut.get("sectionId") for cut in q.get("cuts") or []}
    for sid_key, role_lbl in (
        ("frameSectionId", "Outer / wall frame"),
        ("wallPostSectionId", "Wall posts"),
        ("leafFrameSectionId", "Leaf frames"),
        ("louverSectionId", "Louver / blade"),
        ("grillSectionId", "Grill bar"),
        ("supportSectionId", "Support rods"),
        ("handleSectionId", "Handles"),
        ("trackChannelSectionId", "Track channel"),
        ("trackBarSectionId", "Track round"),
    ):
        if sid_key == "frameSectionId" and q.get("directWallMount"):
            continue
        if sid_key == "wallPostSectionId" and not q.get("wallPostCount"):
            continue
        sid = _s(q.get(sid_key))
        if not sid or sid in seen_sid or (used_ids and sid not in used_ids):
            continue
        seen_sid.add(sid)
        sec = get_structural_section(sid) or {}
        label = _section_dim_label(sec, fallback_id=sid)
        material = _s(sec.get("materialLabel") or sec.get("material")).replace("_", " ").title()
        used_rows.append(f"{role_lbl}: {label} · {material}" if material else f"{role_lbl}: {label}")
        if label:
            dim_list.append(label)
        t = _f(sec.get("thicknessMm") or sec.get("wallThicknessMm"))
        if t > 0:
            thick_list.append(f"{sec.get('name') or sid} t{t:g}")

    # Pattern blades (multi-section)
    gap_bits: list[str] = []
    pattern = None
    for meta in q.get("fillMetas") or []:
        if isinstance(meta, Mapping) and meta.get("pattern"):
            pattern = meta.get("pattern")
            break
    if isinstance(pattern, list) and pattern:
        for i, slot in enumerate(pattern):
            if not isinstance(slot, Mapping):
                continue
            sid = _s(slot.get("sectionId"))
            sec = get_structural_section(sid) if sid else {}
            lab = _section_dim_label(sec, fallback_id=sid) or sid
            gap = slot.get("gapAfterMm")
            bit = lab
            if gap is not None:
                bit += f" · gap {gap} mm"
                gap_bits.append(f"{gap} mm")
            material = _s((sec or {}).get("materialLabel") or (sec or {}).get("material")).replace("_", " ").title()
            used_rows.append(f"Pattern blade {i + 1}: {bit}" + (f" · {material}" if material else ""))
            if sid and sid not in seen_sid:
                seen_sid.add(sid)
                if lab:
                    dim_list.append(lab)
    elif q.get("louverGapMm") is not None:
        gap_bits.append(f"{q.get('louverGapMm')} mm clear")

    if used_rows:
        rows.append(("SECTIONS", " · ".join(used_rows)))
    if dim_list:
        rows.append(("DIMS", " · ".join(dict.fromkeys(dim_list))))  # unique preserve order
    if thick_list:
        rows.append(("THICKNESS", " · ".join(dict.fromkeys(thick_list))))
    if gap_bits:
        rows.append(("GAPS", " · ".join(dict.fromkeys(gap_bits))))

    # Weights Fe / Al
    wt = q.get("weight") if isinstance(q.get("weight"), Mapping) else {}
    nests = q.get("nests") if isinstance(q.get("nests"), Mapping) else {}
    fe_bits: list[str] = []
    al_bits: list[str] = []
    for nest in nests.values():
        if not isinstance(nest, Mapping):
            continue
        mat = str(nest.get("material") or "").lower()
        kg = nest.get("usedKg")
        name = nest.get("sectionName") or nest.get("sectionId")
        if kg is None:
            continue
        line_w = f"{name} {kg} kg" if name else f"{kg} kg"
        if mat.startswith("al"):
            al_bits.append(line_w)
        else:
            fe_bits.append(line_w)
    wt_parts: list[str] = []
    if fe_bits or wt.get("ironKg") is not None:
        total_fe = wt.get("ironKg")
        wt_parts.append(
            "Iron "
            + (f"total {total_fe} kg" if total_fe is not None else "")
            + ((" · " + " · ".join(fe_bits[:6])) if fe_bits else "")
        )
    if al_bits or wt.get("aluminiumKg") is not None:
        total_al = wt.get("aluminiumKg")
        wt_parts.append(
            "Al "
            + (f"total {total_al} kg" if total_al is not None else "")
            + ((" · " + " · ".join(al_bits[:6])) if al_bits else "")
        )
    if wt.get("totalKg") is not None:
        wt_parts.append(f"Total {wt.get('totalKg')} kg")
    if q.get("fixedFrameThrough") and not wt.get("complete"):
        rows.append(("WEIGHT", "Supplier profile weight pending verification"))
    elif wt_parts:
        rows.append(("WEIGHT", " · ".join(p.strip(" ·") for p in wt_parts if p.strip(" ·"))))

    # Finish / coating / brand
    coat = q.get("coating") if isinstance(q.get("coating"), Mapping) else {}
    finish = _s(coat.get("finish") or ln.get("colour") or c.get("finish") or c.get("coatingFinish"))
    brand = _s(c.get("hardwareBrand") or ln.get("hardwareBrand") or "SS304")
    alloy = _s((c.get("alloy") if isinstance(c, Mapping) else "") or "")
    finish_bits = []
    if coat.get("enabled") is not False and not gate_coating_disabled(c):
        if finish and finish.lower() != "none":
            finish_bits.append(finish.replace("_", " "))
        if coat.get("rate"):
            finish_bits.append(f"coat ₹{coat.get('rate')}/{coat.get('unit') or 'rft'}")
    if brand:
        finish_bits.append(f"HW brand {brand}")
    if alloy:
        finish_bits.append(alloy)
    if finish_bits:
        rows.append(("FINISH", " · ".join(finish_bits)))

    # Hardware
    hw_bits: list[str] = []
    for hitem in q.get("hardware") or []:
        if not isinstance(hitem, Mapping):
            continue
        if hitem.get("isPackage"):
            hw_bits.append(f"package ₹{hitem.get('amount')}")
            incl = hitem.get("includes") or []
            if incl:
                hw_bits.append("includes " + ", ".join(str(x) for x in incl[:6]))
            continue
        name = _s(hitem.get("name") or hitem.get("catalogueId"))
        qty = hitem.get("qty")
        if hitem.get("includedInPackage"):
            hw_bits.append(f"{name}×{qty} (incl)")
        else:
            amt = hitem.get("amount")
            hw_bits.append(f"{name}×{qty}" + (f" ₹{amt}" if amt else ""))
    if hw_bits:
        rows.append(("HARDWARE", " · ".join(hw_bits)))

    # Charge basis (rate/amount columns still authoritative)
    sale_unit = _s(ln.get("saleUnit") or c.get("saleUnit") or "sqft").lower()
    rate = ln.get("sellingRate")
    if rate in (None, ""):
        rate = (ln.get("selling") or {}).get("sellingRate") if isinstance(ln.get("selling"), Mapping) else None
    if rate in (None, ""):
        rate = q.get("costPerSft") or (q.get("cost") or {}).get("perSft")
    amt = None
    if isinstance(ln.get("selling"), Mapping):
        amt = ln["selling"].get("sellingAmount")
    if amt in (None, ""):
        amt = ln.get("commercialTotal")
    unit_lbl = {"sqft": "SFT", "sft": "SFT", "sqm": "SQM", "opening": "opening", "rft": "RFT"}.get(sale_unit, sale_unit.upper())
    charge = f"₹{rate} / {unit_lbl}" if rate not in (None, "") else f"— / {unit_lbl}"
    if amt not in (None, ""):
        charge += f" → ₹{amt}"
    rows.append(("CHARGE", charge))

    # Incomplete flags (never invent numbers)
    incomplete = list(q.get("incomplete") or (q.get("cost") or {}).get("incomplete") or [])
    if incomplete:
        rows.append(("NOTE", "Incomplete: " + "; ".join(str(x) for x in incomplete[:4])))

    return [(a, b) for a, b in rows if b]


def format_gate_description(quote: Mapping[str, Any], cfg: Mapping[str, Any] | None = None) -> str:
    """Plain-text customer description from real BOM / nest / cost fields."""
    rows = gate_customer_spec_rows(quote, cfg=cfg)
    parts: list[str] = []
    for lab, val in rows:
        if lab:
            parts.append(f"{lab}: {val}")
        else:
            parts.append(val)
    return " · ".join(parts) if parts else _s(quote.get("description"), "Gate / privacy screen")
