"""ReportLab shower elevation — slim solid black, matches canvas (no Cairo hang)."""

from __future__ import annotations

from typing import Any, Mapping

from WEOS.factory.geometry import (
    HINGE_FILL_RGB,
    hinge_capsule_geom,
    hinge_capsule_size_mm,
    hinge_centers_mm,
)
from WEOS.factory.shower_engine import (
    DOOR_BOTTOM_CLEAR_MM,
    SLIDING_HEADER_COVER_MM,
    SLIDING_HEADER_TRACK_MM,
    shower_pull_geometry,
    shower_dim_arrows,
    compute_shower,
    ensure_shower_dims,
    _door_side,
    _front_role,
    _handle_side,
    _hinge_side,
    shower_hinge_x,
)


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
    t = str(value or "").strip()
    return t if t else default


def _cfg_and_quote(line: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    cfg = opts.get("shower") if isinstance(opts, Mapping) else None
    if not isinstance(cfg, Mapping):
        cfg = line.get("shower") if isinstance(line.get("shower"), Mapping) else {}
    cfg = dict(cfg) if isinstance(cfg, Mapping) else {}
    cfg = ensure_shower_dims(cfg, width=line.get("width"), height=line.get("height"))
    q = opts.get("showerQuote") if isinstance(opts, Mapping) else None
    if not isinstance(q, Mapping) or not q:
        q = compute_shower(cfg)
    return cfg, dict(q)


def _draw_sliding_header(c, x, y, w, scale) -> None:
    """No labels inside the slim header; one outline and a cover seam."""
    cover = max(SLIDING_HEADER_COVER_MM * scale, 0.85)
    track = max(SLIDING_HEADER_TRACK_MM * scale, 2.0)
    c.setFillColorRGB(0.84, 0.84, 0.86)
    c.rect(x, y, w, track, fill=1, stroke=0)
    c.setFillColorRGB(0.92, 0.92, 0.94)
    c.rect(x, y + track, w, cover, fill=1, stroke=0)
    c.setStrokeColorRGB(0.07, 0.07, 0.08)
    c.setLineWidth(0.52)
    c.rect(x, y, w, track + cover, fill=0, stroke=1)
    c.setLineWidth(0.30)
    c.line(x, y + track, x + w, y + track)


def _draw_shower_dim(c, x0, y0, x1, y1, label):
    c.saveState()
    try:
        c.setStrokeColorRGB(0.54, 0.12, 0.10)
        c.setFillColorRGB(0.54, 0.12, 0.10)
        c.setLineWidth(0.38)
        c.line(x0, y0, x1, y1)
        for a,b,d in shower_dim_arrows(x0,y0,x1,y1,2.8):
            c.lines([(*a,*b),(*b,*d)])
        c.setFont("Helvetica", 6.0)
        if y0 == y1:
            c.drawCentredString((x0+x1)/2, y0+2.1, label)
        else:
            c.translate(x0-2.7, (y0+y1)/2)
            c.rotate(90)
            c.drawCentredString(0,0,label)
    finally:
        c.restoreState()


def _draw_shower_pull(c, edge_x, center_y, height, leaf_w, *, side) -> None:
    g = shower_pull_geometry(edge_x, center_y, height, leaf_w, side=side)
    ax, bx, grip = g["anchorX"], g["barX"], g["grip"]
    c.setStrokeColorRGB(0.07, 0.07, 0.08)
    c.setLineWidth(0.40)
    for cy in g["stations"]:
        c.setFillColorRGB(0.96, 0.96, 0.97)
        c.circle(ax, cy, g["mountR"], fill=1, stroke=1)
        c.setFillColorRGB(0.84, 0.84, 0.86)
        c.roundRect(min(ax, bx), cy-grip*.30, abs(bx-ax), grip*.60, grip*.20, fill=1, stroke=1)
    c.setFillColorRGB(0.95, 0.95, 0.96)
    c.roundRect(bx-grip/2, g["barY"], grip, g["barH"], grip/2, fill=1, stroke=1)


def _draw_panel_quote(c, q: Mapping[str, Any], x: float, y: float, box_w: float, box_h: float) -> bool:
    """Mixed-height panel run for the customer PDF. Sliding leaves have no hinges."""
    panels = [p for p in (q.get("panels") or []) if isinstance(p, Mapping)]
    front = [p for p in panels if str(p.get("wall") or "front") != "leg"]
    legs = [p for p in panels if str(p.get("wall")) == "leg"]
    if not front and not legs:
        return False
    max_h = max((_f(p.get("heightMm")) for p in front + legs), default=1.0) or 1.0
    front_mm = sum(_f(p.get("widthMm")) for p in front) or 1.0
    track_mm = max(_f(q.get("trackSpanMm")), front_mm)
    leg_mm = sum(_f(p.get("widthMm")) for p in legs)
    gaps = 40.0 * len(legs)
    total = track_mm + leg_mm + gaps
    m = 8.0
    draw_w = max(box_w - m * 2, 12.0)
    draw_h = max(box_h - 22.0, 12.0)
    scale = min(draw_w / max(total, 1.0), draw_h / max_h)
    floor = y + 16.0
    ox = x + m
    align_right = _s(q.get("glassAlign")).lower() == "right" and track_mm > front_mm + 1
    c.setFillColorRGB(1, 1, 1)
    c.rect(x, y, box_w, box_h, fill=1, stroke=0)
    has_slide = any(str(p.get("role")) == "sliding" for p in panels) or _f(q.get("trackSpanMm")) > 0
    if has_slide:
        _draw_sliding_header(c, ox, floor + max_h * scale, track_mm * scale, scale)
    cursor = ox + ((track_mm - front_mm) * scale if align_right else 0.0)
    hinge_n = min(max(_i(q.get("hingeCount") or 3), 2), 6)
    frameless = bool(q.get("frameless"))

    def bay(panel: Mapping[str, Any], px0: float) -> float:
        role = str(panel.get("role") or "fix")
        pw = _f(panel.get("widthMm")) * scale
        ph = _f(panel.get("heightMm")) * scale
        if role == "gap":
            c.setFillColorRGB(0.93, 0.93, 0.94)
        elif role == "sliding":
            c.setFillColorRGB(0.82, 0.88, 0.94)
        elif role == "openable":
            c.setFillColorRGB(0.91, 0.88, 0.80)
        else:
            c.setFillColorRGB(0.90, 0.94, 0.97)
        c.setStrokeColorRGB(0.07, 0.07, 0.08)
        c.setLineWidth(0.55)
        c.rect(px0, floor, max(pw, 0.8), max(ph, 0.8), fill=1, stroke=1)
        c.setFillColorRGB(0.05, 0.24, 0.48)
        c.setFont("Helvetica-Bold", 6)
        c.drawCentredString(px0 + pw / 2.0, floor + ph / 2.0, str(panel.get("label") or role.upper())[:12])
        c.setFillColorRGB(0.2, 0.2, 0.2)
        c.setFont("Helvetica", 5.5)
        c.drawCentredString(px0 + pw / 2.0, floor - 8, f"{_i(panel.get('widthMm'))}")
        if role == "sliding":
            ymid = floor + ph * 0.62
            toward_left = _s(panel.get("direction"), "right") == "left"
            c.setStrokeColorRGB(0.04, 0.24, 0.48)
            c.setLineWidth(0.7)
            if toward_left:
                c.line(px0 + pw * 0.75, ymid, px0 + pw * 0.25, ymid)
            else:
                c.line(px0 + pw * 0.25, ymid, px0 + pw * 0.75, ymid)
        if role == "openable" and not frameless:
            side = _s(panel.get("hingeSide")).lower()
            if side not in ("left", "right"):
                side = "left"
            leaf_h = _f(panel.get("heightMm")) or max_h
            hx = px0 + 1.2 if side == "left" else px0 + pw - 1.2
            for frm in hinge_centers_mm(leaf_h, hinge_n):
                cy = floor + (leaf_h - frm) * scale
                c.setFillColorRGB(*HINGE_FILL_RGB)
                c.circle(hx, cy, 1.6, fill=1, stroke=1)
        if panel.get("topRoof"):
            c.setFont("Helvetica", 5)
            c.drawCentredString(px0 + pw / 2.0, floor + ph + 7, "TOP ROOF")
        return pw

    for panel in front:
        cursor += bay(panel, cursor)
    if legs:
        cursor = ox + track_mm * scale + 10
        for panel in legs:
            cursor += bay(panel, cursor) + 8
    c.setFillColorRGB(0.15, 0.15, 0.15)
    c.setFont("Helvetica", 6)
    c.drawString(ox, y + 4, f"{_f(q.get('areaSqft') or 0):.2f} sft")
    return True


def draw_shower_elevation(c, line: Mapping[str, Any], x: float, y: float, box_w: float, box_h: float) -> bool:
    cfg, q = _cfg_and_quote(line)
    if _s(q.get("layout")).lower() in ("panels", "custom", "run"):
        return _draw_panel_quote(c, q, x, y, box_w, box_h)
    panels = list(q.get("panels") or [])
    if not panels:
        return False
    height = _f(q.get("heightMm"), 2000)
    front_panels = [p for p in panels if str(p.get("wall") or "front") == "front"]
    if not front_panels:
        front_panels = panels[:2] or panels
    front_w = sum(_f(p.get("widthMm")) for p in front_panels) or _f(q.get("widthMm"), 1200)
    shape = _s(q.get("shape"), "straight")
    op = _s(q.get("operation"), "sliding")
    frame_kind = _s(q.get("frameKind"), "").lower()
    if frame_kind not in ("frameless", "profile"):
        frame_kind = "frameless" if bool(q.get("frameless")) else "profile"
    frameless = frame_kind == "frameless"
    handle_on = bool(q.get("handle"))
    door_side = _s(q.get("doorSide"), _door_side(cfg))
    if door_side not in ("left", "right"):
        door_side = "right"
    handle_side = _s(q.get("handleSide"), "")
    if handle_side not in ("left", "right"):
        handle_side = _handle_side(cfg, door_side=door_side)
    hinge_side = _s(q.get("hingeSide"), _hinge_side(handle_side) if op == "hinged" else "")
    hinge_count = min(max(_i(q.get("hingeCount") or q.get("hingesPerDoor"), 3), 2), 6)
    front_leaf = _front_role(cfg)
    depth_a = _f(q.get("depthMm"))
    depth_b = _f(q.get("depthBMm"))

    try:
        c.setDash()
    except Exception:
        pass
    c.setFillColorRGB(1, 1, 1)
    c.setStrokeColorRGB(0.85, 0.85, 0.85)
    c.setLineWidth(0.40)
    c.rect(x, y, box_w, box_h, fill=1, stroke=1)

    want_plan = shape != "straight" and box_h > 78
    plan_h = 22.0 if want_plan else 0.0
    plan_gap = 6.0 if want_plan else 0.0
    m_left, m_right, m_bottom, m_top = 16.0, 14.0, 18.0 + plan_h + plan_gap, 20.0 if op == "sliding" else 12.0
    draw_w = max(box_w - m_left - m_right, 16.0)
    draw_h = max(box_h - m_bottom - m_top, 16.0)
    scale = min(draw_w / max(front_w, 1.0), draw_h / max(height, 1.0))
    ox = x + m_left + (draw_w - front_w * scale) / 2.0
    oy = y + m_bottom + (draw_h - height * scale) / 2.0

    def px(mx: float) -> float:
        return ox + mx * scale

    def py(my: float) -> float:
        return oy + my * scale

    stroke = (0.07, 0.07, 0.08)
    glass_fix = (0.90, 0.94, 0.97)
    glass_door = (0.82, 0.88, 0.94) if op == "sliding" else (0.91, 0.88, 0.80)
    lw = 0.62
    frame_t = 45.0
    chok_t = 50.0
    overlap = 10.0
    clear = DOOR_BOTTOM_CLEAR_MM  # 20 mm door shorter than fix
    lap_meet = max(frame_t * 0.28, 1.4)

    # Outer plate already white. Draw elevation in y-up mm (floor=0, head=height).
    geom: list[tuple[dict[str, Any], float, float]] = []
    cursor = 0.0
    for p in front_panels:
        pw = _f(p.get("widthMm"))
        geom.append((p, cursor, pw))
        cursor += pw

    door_g = next((g0 for g0 in geom if str(g0[0].get("role")) in ("sliding", "openable")), None)
    fix_g = next((g0 for g0 in geom if str(g0[0].get("role")) == "fix"), None)

    def _glass(x0, y0, w, h, fill) -> None:
        if w <= 0.5 or h <= 0.5:
            return
        c.setFillColorRGB(*fill)
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(lw)
        c.rect(px(x0), py(y0), w * scale, h * scale, fill=1, stroke=1)

    def _frame_ring(x0, y0, w, h, t, *, skip: set[str] | None = None, omit_side: str | None = None) -> None:
        t = min(max(t, 8.0), w / 2.4, h / 2.4)
        skip = set(skip or ())
        if omit_side == "right":
            skip.update(("tr", "br"))
        elif omit_side == "left":
            skip.update(("tl", "bl"))
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(lw)
        c.setFillColorRGB(0.95, 0.95, 0.96)
        # Outer + inner as even-odd via two rects (outer stroke, inner hole implied by glass)
        c.rect(px(x0), py(y0), w * scale, h * scale, fill=0, stroke=1)
        ix0, iy0 = x0 + t, y0 + t
        iw, ih = w - 2 * t, h - 2 * t
        if omit_side == "right":
            c.rect(px(x0), py(y0), (w - t) * scale, h * scale, fill=0, stroke=1)
            c.line(px(x0 + w), py(y0 + t), px(x0 + w - t), py(y0 + h - t))
        elif omit_side == "left":
            c.rect(px(x0 + t), py(y0), (w - t) * scale, h * scale, fill=0, stroke=1)
        else:
            if iw > 1 and ih > 1:
                c.rect(px(ix0), py(iy0), iw * scale, ih * scale, fill=0, stroke=1)
        x1, y1 = x0 + w, y0 + h
        corners = {
            "tl": (x0, y1, x0 + t, y1 - t),
            "tr": (x1, y1, x1 - t, y1 - t),
            "br": (x1, y0, x1 - t, y0 + t),
            "bl": (x0, y0, x0 + t, y0 + t),
        }
        for key, (ax, ay, bx, by) in corners.items():
            if key in skip:
                continue
            c.line(px(ax), py(ay), px(bx), py(by))

    def _u_chokhat(x0, y0, w, h, t) -> None:
        t = min(max(t, 10.0), w / 2.8, h / 3.2)
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(lw)
        # Left jamb
        c.rect(px(x0), py(y0), t * scale, h * scale, fill=0, stroke=1)
        # Right jamb
        c.rect(px(x0 + w - t), py(y0), t * scale, h * scale, fill=0, stroke=1)
        # Head
        c.rect(px(x0), py(y0 + h - t), w * scale, t * scale, fill=0, stroke=1)
        # 45° miters at head/jamb
        c.line(px(x0), py(y0 + h), px(x0 + t), py(y0 + h - t))
        c.line(px(x0 + w), py(y0 + h), px(x0 + w - t), py(y0 + h - t))

    def _hinge_at(cx_mm: float, cy_mm: float, leaf_h_mm: float, stile_t_mm: float) -> None:
        ww, hh = hinge_capsule_size_mm(leaf_h_mm, stile_t_mm)
        gcap = hinge_capsule_geom(cx_mm, cy_mm, ww, hh)
        c.setFillColorRGB(*HINGE_FILL_RGB)
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(0.40)
        c.roundRect(
            px(gcap["x"]), py(gcap["y"]),
            gcap["w"] * scale, gcap["h"] * scale,
            gcap["rx"] * scale, fill=1, stroke=1,
        )
        c.setLineWidth(0.30)
        c.line(px(gcap["x1"]), py(gcap["y1"]), px(gcap["x2"]), py(gcap["y2"]))

    door_box = None  # (x0, y0, w, h) y-up mm
    inner_x, inner_r = chok_t, front_w - chok_t
    inner_top = height - chok_t

    if frameless:
        xcur = 0.0
        for p, _px0, pw in geom:
            role = str(p.get("role") or "fix")
            gh = height - (clear if role in ("sliding", "openable") else 0.0)
            fill = glass_door if role in ("sliding", "openable") else glass_fix
            _glass(xcur, 0.0 if role == "fix" else clear, pw, gh, fill)
            if role in ("sliding", "openable"):
                door_box = (xcur, clear, pw, gh)
            xcur += pw
    elif op == "hinged" and len(geom) >= 2 and door_g and fix_g:
        operable_is_front = front_leaf == "door"
        if door_side == "right":
            junction = door_g[1]
            fix_x0, fix_w = inner_x, max(junction - inner_x, frame_t * 2)
            fix_y0, fix_h = 0.0, inner_top
            door_x0 = junction
            door_x1 = inner_r + overlap
            door_y0 = clear
            door_h = max(inner_top + overlap - clear, frame_t * 3)
            door_w = max(door_x1 - door_x0, frame_t * 2)
            fix_skip: set[str] = set()
            door_skip: set[str] = set()
            if operable_is_front:
                door_x0 -= lap_meet
                door_w += lap_meet
                fix_skip = {"tr", "br"}
            else:
                fix_w += lap_meet
                door_skip = {"tl", "bl"}
        else:
            junction = door_g[1] + door_g[2]
            door_x0 = inner_x - overlap
            door_y0 = clear
            door_w = max(junction - door_x0, frame_t * 2)
            door_h = max(inner_top + overlap - clear, frame_t * 3)
            fix_x0, fix_w = junction, max(inner_r - junction, frame_t * 2)
            fix_y0, fix_h = 0.0, inner_top
            fix_skip = set()
            door_skip = set()
            if operable_is_front:
                door_w += lap_meet
                fix_skip = {"tl", "bl"}
            else:
                fix_x0 -= lap_meet
                fix_w += lap_meet
                door_skip = {"tr", "br"}
        # Glass fills first
        _glass(fix_x0 + frame_t * 0.15, fix_y0 + 2, max(fix_w - frame_t * 0.3, 4), max(fix_h - 4, 4), glass_fix)
        _glass(door_x0 + frame_t * 0.15, door_y0 + 2, max(door_w - frame_t * 0.3, 4), max(door_h - 4, 4), glass_door)
        if operable_is_front:
            _frame_ring(fix_x0, fix_y0, fix_w, fix_h, frame_t, skip=fix_skip)
            _frame_ring(door_x0, door_y0, door_w, door_h, frame_t, skip=door_skip)
        else:
            _frame_ring(door_x0, door_y0, door_w, door_h, frame_t, skip=door_skip)
            _frame_ring(fix_x0, fix_y0, fix_w, fix_h, frame_t, skip=fix_skip)
        _u_chokhat(0.0, 0.0, front_w, height, chok_t)
        door_box = (door_x0, door_y0, door_w, door_h)
    elif op == "sliding" and len(geom) >= 2:
        junction = geom[0][1] + geom[0][2]
        stile_x = junction - frame_t / 2.0
        slide_on_right = bool(door_g and fix_g and door_g[1] >= fix_g[1])
        slide_h = max(height - clear, frame_t * 3)
        if slide_on_right:
            _glass(0.0, 0.0, max(stile_x + frame_t, frame_t * 2), height, glass_fix)
            _glass(stile_x, clear, max(front_w - stile_x, frame_t * 2), slide_h, glass_door)
            _frame_ring(0.0, 0.0, max(stile_x + frame_t, frame_t * 2), height, frame_t, omit_side="right")
            _frame_ring(stile_x, clear, max(front_w - stile_x, frame_t * 2), slide_h, frame_t)
            door_box = (stile_x, clear, max(front_w - stile_x, frame_t * 2), slide_h)
        else:
            _glass(0.0, clear, max(stile_x + frame_t, frame_t * 2), slide_h, glass_door)
            _glass(stile_x, 0.0, max(front_w - stile_x, frame_t * 2), height, glass_fix)
            _frame_ring(0.0, clear, max(stile_x + frame_t, frame_t * 2), slide_h, frame_t)
            _frame_ring(stile_x, 0.0, max(front_w - stile_x, frame_t * 2), height, frame_t, omit_side="left")
            door_box = (0.0, clear, max(stile_x + frame_t, frame_t * 2), slide_h)
    else:
        _glass(0.0, 0.0, front_w, height, glass_fix)
        _frame_ring(0.0, 0.0, front_w, height, frame_t)
        if door_g:
            role = str(door_g[0].get("role") or "")
            dh = height - (clear if role in ("sliding", "openable") else 0.0)
            door_box = (door_g[1], clear if role in ("sliding", "openable") else 0.0, door_g[2], dh)

    if op == "sliding":
        top_y = py(height)
        _draw_sliding_header(c, px(0), top_y, front_w * scale, scale)
        if door_g:
            leaf_x, leaf_w = door_g[1], door_g[2]
            inset = leaf_w * 0.20
            r = min(max(leaf_w * scale * 0.038, 1.4), 3.6, leaf_w * scale * 0.14)
            c.setStrokeColorRGB(*stroke)
            c.setLineWidth(0.45)
            for mx in (leaf_x + inset, leaf_x + leaf_w - inset):
                cx = px(mx)
                c.setFillColorRGB(0.92, 0.92, 0.93)
                c.rect(cx-r*.40, top_y-r*1.13, r*.80, r*1.13, fill=1, stroke=1)
                c.setFillColorRGB(0.97, 0.97, 0.97)
                c.circle(cx, top_y, r, fill=1, stroke=1)
                c.circle(cx, top_y, r*.27, fill=0, stroke=1)

    if op == "hinged" and not frameless and door_box and hinge_side in ("left", "right"):
        dx, dy, dw, dh = door_box
        hx = shower_hinge_x(
            dx,
            dw,
            hinge_side,
            frame_left=chok_t,
            frame_right=front_w - chok_t,
            jamb_t=chok_t,
        )
        for y_from_top in hinge_centers_mm(dh, hinge_count):
            cy = dy + dh - y_from_top
            _hinge_at(hx, cy, dh, frame_t)

    if door_box and handle_on:
        dx, dy, dw, dh = door_box
        if handle_side == "right":
            stile_inner = dx + dw - (0.0 if frameless else frame_t)
        else:
            stile_inner = dx + (0.0 if frameless else frame_t)
        _draw_shower_pull(c, px(stile_inner), py(dy + dh * 0.52),
                          max(dh * .16 * scale, 9.0), dw * scale, side=handle_side)

    _draw_shower_dim(c, px(0), oy-12, px(front_w), oy-12, f"{_i(front_w)} mm")
    _draw_shower_dim(c, ox-6, py(0), ox-6, py(height), f"{_i(height)} mm")

    # Panel labels
    c.setFillColorRGB(0.04, 0.24, 0.48)
    c.setFont("Helvetica-Bold", 6.5)
    xcur = 0.0
    for p, _px0, pw in geom:
        lab = str(p.get("label") or str(p.get("role") or "").upper())
        c.drawCentredString(px(xcur + pw / 2.0), py(height * 0.52), lab[:10])
        xcur += pw

    c.setFillColorRGB(0.15, 0.15, 0.16)
    c.setFont("Helvetica", 6.0)
    c.drawString(x + 4, y + box_h - 10, f"Shower · {shape} · {op}")

    if want_plan:
        py0 = y + 6
        psw = 0.70
        max_return = max(depth_a, depth_b, 1.0)
        pscale = min(0.22, (box_w - 28) / max(front_w, 1.0), 18.0 / max_return)
        fw = front_w * pscale
        da = depth_a * pscale
        db = depth_b * pscale
        px0 = x + 14
        fy = py0 + 4
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(psw)
        if shape == "L":
            c.line(px0, fy, px0, fy + da)
            c.line(px0, fy + da, px0 + fw, fy + da)
        elif shape == "U":
            c.line(px0, fy, px0, fy + da)
            c.line(px0, fy + da, px0 + fw, fy + da)
            c.line(px0 + fw, fy + da, px0 + fw, fy + da - db if db < da else fy)
            c.line(px0 + fw, fy + da, px0 + fw, fy)
        c.setFillColorRGB(0.35, 0.35, 0.38)
        c.setFont("Helvetica", 5.0)
        c.drawString(px0, fy + max(da, 8) + 4, f"plan {shape}")
    return True
