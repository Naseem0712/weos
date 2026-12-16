"""ReportLab elevation drawer — same geometry engine as live canvas, sized for PDF columns."""

from __future__ import annotations

from typing import Any, Mapping

from reportlab.pdfbase.pdfmetrics import stringWidth

from WEOS.factory.fmt import mm_n
from WEOS.factory.geometry import HINGE_FILL_RGB, hinge_capsule_geom
from WEOS.factory.svg_export import _cad_dimension_marks, _parse_grid
from WEOS.factory.types import DrawingModel, Polyline


def _handle_finish_rgb(finish: str) -> dict[str, tuple[float, float, float]]:
    """2D outline handle line colour (no solid fill)."""
    if str(finish).lower() in ("black", "black_texture", "matte_black", "dark"):
        return {"stroke": (0.11, 0.12, 0.14)}
    return {"stroke": (0.42, 0.45, 0.47)}


def _resolve_finish(meta: Mapping, colour: str | None) -> str:
    f = str(meta.get("handle_finish") or "")
    if f:
        return f
    cl = str(colour or "").lower()
    return "black" if ("black" in cl or "dark" in cl) else "silver"


def _bbox(pl: Polyline) -> tuple[float, float, float, float] | None:
    if len(pl.points) < 2:
        return None
    xs = [p.x for p in pl.points]
    ys = [p.y for p in pl.points]
    return min(xs), min(ys), max(xs), max(ys)


def _glasses(model: DrawingModel) -> list[tuple[str, float, float, float, float]]:
    out: list[tuple[str, float, float, float, float]] = []
    for pl in model.polylines:
        if pl.layer != "GLASS":
            continue
        bb = _bbox(pl)
        if bb:
            out.append((pl.name or f"glass_{len(out)+1}", *bb))
    out.sort(key=lambda g: (-(g[4] + g[2]) / 2.0, g[1]))  # top→bottom, then left→right
    return out


def _draw_casement_hinge_pdf(c, px, py, scale: float, x0: float, y0: float, x1: float, y1: float, stroke_rgb, *, lw: float = 0.40) -> None:
    """Light stadium hinge + horizontal barrel split — same glyph as live SVG preview."""
    w_m = abs(float(x1) - float(x0))
    h_m = abs(float(y1) - float(y0))
    if w_m <= 0.2 or h_m <= 0.2:
        return
    g = hinge_capsule_geom((float(x0) + float(x1)) / 2.0, (float(y0) + float(y1)) / 2.0, w_m, h_m)
    c.setFillColorRGB(*HINGE_FILL_RGB)
    c.setStrokeColorRGB(*stroke_rgb)
    c.setLineWidth(lw)
    c.roundRect(px(g["x"]), py(g["y"]), g["w"] * scale, g["h"] * scale, g["rx"] * scale, fill=1, stroke=1)
    c.setLineWidth(max(lw * 0.7, 0.3))
    c.line(px(g["x1"]), py(g["y1"]), px(g["x2"]), py(g["y2"]))


def _pdf_mesh_hatch(
    c,
    px,
    py,
    scale: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    W: float,
    H: float,
) -> None:
    """Dark-grey 45° cross-hatch clipped to the mesh sash *inner* (net) rect.

    Callers must pass ``mesh_N_net`` (sash inner opening), never the outer
    frame, so the hatch reads like glass: inside the inner line only.
    Wider check spacing + slim stroke keep the mesh light (not a dark block).
    """
    if x1 - x0 <= 1.0 or y1 - y0 <= 1.0:
        return
    ref = max(float(W), float(H), 1.0)
    cell_mm = 24.0 * max(0.55, min(ref / 1000.0, 4.0))
    step = max(cell_mm * scale, 3.6)  # open checks — never denser than ~3.6pt on paper
    X0, Y0, X1, Y1 = px(x0), py(y0), px(x1), py(y1)
    c.saveState()
    try:
        clip = c.beginPath()
        clip.rect(X0, Y0, X1 - X0, Y1 - Y0)
        c.clipPath(clip, stroke=0, fill=0)
        # very light wash so the net still reads as a panel, then slim hatch
        c.setFillColorRGB(0.97, 0.97, 0.97)
        c.rect(X0, Y0, X1 - X0, Y1 - Y0, fill=1, stroke=0)
        c.setStrokeColorRGB(0.22, 0.22, 0.22)
        c.setLineWidth(0.18)
        try:
            c.setDash()
        except Exception:
            pass
        span = (X1 - X0) + (Y1 - Y0)
        d = -(Y1 - Y0)
        while d <= (X1 - X0) + 0.001:
            # "/" diagonals
            c.line(X0 + d, Y0, X0 + d + (Y1 - Y0), Y1)
            # "\" diagonals
            c.line(X1 - d, Y0, X1 - d - (Y1 - Y0), Y1)
            d += step
        _ = span
    finally:
        c.restoreState()


def _hollow_plan_band(c, x: float, y: float, w: float, h: float, *, lw: float = 0.55) -> None:
    """Thin hollow sash section for plan view."""
    if w < 1.5 or h < 1.0:
        return
    c.setLineWidth(lw)
    c.rect(x, y, w, h, fill=0, stroke=1)
    ix = min(max(w * 0.015, 0.6), 2.2)
    iy = max(h * 0.22, 0.7)
    if w > ix * 2.5 and h > iy * 2.4:
        c.setLineWidth(lw * 0.75)
        c.rect(x + ix, y + iy, w - 2 * ix, h - 2 * iy, fill=0, stroke=1)


def _pdf_cad_axis(c, x0, y0, x1, y1, *, toward=1):
    c.line(x0, y0, x1, y1)
    for a, tip, b in _cad_dimension_marks(x0, y0, x1, y1, 3.2):
        c.line(*a, *tip)
        c.line(*tip, *b)
    if y0 == y1:
        for x in (x0, x1):
            c.line(x, y0 - .6, x, y0 + 2.7)
    else:
        for y in (y0, y1):
            c.line(x0 - toward * .6, y, x0 + toward * 2.7, y)


def _draw_grid_pdf(c, *, px, py, scale, meta, W, H, finish, stroke, dim, glass_stroke) -> None:
    """Clean 2D partition-grid in the PDF (frames, per-cell role + hardware, dims)."""
    grid = meta.get("grid") or {}
    cells = grid.get("cells") or []
    fc = _handle_finish_rgb(finish)
    role_rgb = {"fix": (0.35, 0.22, 0.05), "sliding": (0.05, 0.24, 0.48), "openable": (0.04, 0.42, 0.24), "top_hung": (0.04, 0.42, 0.24)}
    role_text = {"fix": "FIX", "sliding": "SLIDING", "openable": "OPENABLE", "top_hung": "TOP HUNG"}

    def rect_ol(x0, y0, x1, y1, lw, rgb=stroke, dash=None):
        c.setStrokeColorRGB(*rgb)
        c.setLineWidth(lw)
        if dash:
            c.setDash(*dash)
        c.rect(px(x0), py(y0), (x1 - x0) * scale, (y1 - y0) * scale, fill=0, stroke=1)
        if dash:
            c.setDash()

    # Outer frame
    rect_ol(0, 0, W, H, 0.70)

    for cell in cells:
        x0, y0, x1, y1 = float(cell["x0"]), float(cell["y0"]), float(cell["x1"]), float(cell["y1"])
        role = cell.get("role") or "fix"
        rect_ol(x0, y0, x1, y1, 0.65)
        for g in cell.get("glass") or []:
            gx0, gy0, gx1, gy1 = float(g["x0"]), float(g["y0"]), float(g["x1"]), float(g["y1"])
            c.setFillColorRGB(0.88, 0.93, 0.97)
            c.setStrokeColorRGB(*glass_stroke)
            c.setLineWidth(0.55)
            c.rect(px(gx0), py(gy0), (gx1 - gx0) * scale, (gy1 - gy0) * scale, fill=1, stroke=1)
        for sx in cell.get("sashLines") or []:
            c.setStrokeColorRGB(*stroke)
            c.setLineWidth(0.55)
            c.line(px(float(sx)), py(y0), px(float(sx)), py(y1))
        m = cell.get("mesh")
        if isinstance(m, Mapping):
            c.setStrokeColorRGB(0.15, 0.45, 0.30)
            c.setLineWidth(0.55)
            c.rect(px(float(m["x0"])), py(float(m["y0"])), (float(m["x1"]) - float(m["x0"])) * scale, (float(m["y1"]) - float(m["y0"])) * scale, fill=0, stroke=1)
        for d in cell.get("diagonals") or []:
            c.setStrokeColorRGB(*role_rgb.get(role, (0.1, 0.1, 0.1)))
            c.setLineWidth(0.50)
            c.line(px(float(d[0])), py(float(d[1])), px(float(d[2])), py(float(d[3])))
        for a in cell.get("arrows") or []:
            c.setStrokeColorRGB(0.05, 0.24, 0.48)
            c.setLineWidth(0.75)
            ax0, ay0, ax1, ay1 = float(a["x0"]), float(a["y0"]), float(a["x1"]), float(a["y1"])
            c.line(px(ax0), py(ay0), px(ax1), py(ay1))
            ah = 2.6
            dirx = 1 if ax1 > ax0 else -1
            c.line(px(ax1), py(ay1), px(ax1) - dirx * ah, py(ay1) + ah * 0.7)
            c.line(px(ax1), py(ay1), px(ax1) - dirx * ah, py(ay1) - ah * 0.7)
        # Hinges (stadium + horizontal barrel split)
        for hg in cell.get("hinges") or []:
            _draw_casement_hinge_pdf(
                c, px, py, scale,
                float(hg["x0"]), float(hg["y0"]), float(hg["x1"]), float(hg["y1"]),
                fc["stroke"], lw=0.40,
            )
        # Handles (outline lever)
        for hd in cell.get("handles") or []:
            hx0, hy0, hx1, hy1 = float(hd["x0"]), float(hd["y0"]), float(hd["x1"]), float(hd["y1"])
            hcx, hcy = (hx0 + hx1) / 2.0, (hy0 + hy1) / 2.0
            if role in ("openable", "top_hung"):
                from WEOS.factory.window_handle_symbol import resolve_window_handle_symbol

                symbol = resolve_window_handle_symbol("casement", meta.get("handle_style"))
                _draw_reference_handle_pdf(c, cx=px(hcx), cy=py(hcy), size=scale,
                                           side=hd.get("side"), stroke=fc["stroke"], symbol=symbol, casement=True)
                continue
            pw, ph = (hx1 - hx0), (hy1 - hy0)
            rx = max(pw * 0.6, 2.0)
            ry = max(ph * 0.5, 4.0)
            c.setStrokeColorRGB(*fc["stroke"])
            c.setLineWidth(0.50)
            c.ellipse(px(hcx) - rx * scale, py(hcy) - ry * scale, px(hcx) + rx * scale, py(hcy) + ry * scale, fill=0, stroke=1)
            direction = -1.0 if hd.get("side") == "right" else 1.0
            arm = max(pw * 2.4, 10.0)
            bar_h = max(pw * 0.52, 2.0) * scale
            lx0 = hcx if direction > 0 else hcx - arm
            lx1 = hcx + arm if direction > 0 else hcx
            ly = hcy - ry * 0.35
            c.roundRect(px(lx0), py(ly) - bar_h / 2, (lx1 - lx0) * scale, bar_h, bar_h / 2, fill=0, stroke=1)
        # Labels + size
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        cw = 20
        c.setFillColorRGB(1, 1, 1)
        c.setStrokeColorRGB(0.2, 0.2, 0.2)
        c.setLineWidth(0.5)
        c.roundRect(px(cx) - cw / 2, py(cy) - 5, cw, 10, 1.5, fill=1, stroke=1)
        c.setFillColorRGB(0.05, 0.05, 0.05)
        c.setFont("Helvetica-Bold", 7)
        c.drawCentredString(px(cx), py(cy) - 2.2, str(cell.get("label") or ""))
        c.setFillColorRGB(*role_rgb.get(role, (0.1, 0.1, 0.1)))
        c.setFont("Helvetica-Bold", 6)
        c.drawCentredString(px(cx), py(cy) + 8, role_text.get(role, role.upper()))
        c.setFillColorRGB(0.28, 0.28, 0.28)
        c.setFont("Helvetica", 5.5)
        c.drawCentredString(px(cx), py(cy) - 13, f"{mm_n(cell.get('wmm'))}\u00d7{mm_n(cell.get('hmm'))}")

    # Dimensions
    colX = grid.get("colX") or [0, W]
    rowTop = grid.get("rowTop") or [H, 0]
    c.setStrokeColorRGB(*dim)
    c.setFillColorRGB(*dim)

    def dh(x0, x1, ymm, txt, fs=6.5):
        yy = py(ymm)
        c.setLineWidth(0.55)
        _pdf_cad_axis(c, px(x0), yy, px(x1), yy)
        c.setFont("Helvetica", fs)
        c.drawCentredString((px(x0) + px(x1)) / 2.0, yy - 8, txt)

    def dv(y0, y1, xmm, txt, fs=6.5):
        xx = px(xmm)
        c.setLineWidth(0.55)
        _pdf_cad_axis(c, xx, py(y0), xx, py(y1), toward=1 if xmm <= 0 else -1)
        c.setFont("Helvetica", fs)
        c.saveState()
        c.translate(xx - 8, (py(y0) + py(y1)) / 2.0)
        c.rotate(90)
        c.drawCentredString(0, 0, txt)
        c.restoreState()

    dv(0.0, H, -14.0 / max(scale, 1e-6), str(mm_n(H)))
    dh(0.0, W, -20.0 / max(scale, 1e-6), str(mm_n(W)))
    for i in range(len(colX) - 1):
        dh(float(colX[i]), float(colX[i + 1]), -9.0 / max(scale, 1e-6), str(mm_n(float(colX[i + 1]) - float(colX[i]))), fs=5.5)
    for i in range(len(rowTop) - 1):
        dv(float(rowTop[i + 1]), float(rowTop[i]), W + 12.0 / max(scale, 1e-6), str(mm_n(float(rowTop[i]) - float(rowTop[i + 1]))), fs=5.5)


def _draw_reference_handle_pdf(c, *, cx, cy, size, side, stroke, symbol, casement=False):
    from WEOS.factory.window_handle_symbol import TOUCH_POCKET, lever_tip_x, symbol_dimensions, symbol_orientation

    x, y, w, h, radius, ly = symbol_dimensions(symbol, casement=casement)
    angle, sx = symbol_orientation(side)
    c.saveState()
    try:
        c.translate(cx, cy)
        c.rotate(-angle)
        c.scale(size * sx, -size)
        c.setFillColorRGB(1, 1, 1)
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(1.75 if symbol == "touch" else 1.45)
        c.roundRect(x, y, w, h, radius, fill=1, stroke=1)
        if symbol == "touch":
            c.roundRect(*TOUCH_POCKET, fill=0, stroke=1)
            return
        if symbol == "mortice":
            c.circle(0, 25, 2.6, fill=0, stroke=1)
        arm = c.beginPath()
        arm.moveTo(lever_tip_x(symbol, casement=casement), ly - 4.8)
        arm.lineTo(-0.2, ly - 4.8)
        # Cubic segments equivalent to the two quadratic SVG return corners.
        arm.curveTo(1.333333, ly - 4.8, 2.1, ly - 4.033333, 2.1, ly - 2.5)
        arm.lineTo(2.1, ly + 2.5)
        arm.curveTo(2.1, ly + 4.033333, 1.333333, ly + 4.8, -0.2, ly + 4.8)
        arm.lineTo(lever_tip_x(symbol, casement=casement), ly + 4.8)
        arm.close()
        c.drawPath(arm, fill=1, stroke=1)
    finally:
        c.restoreState()


def draw_model_elevation(
    c,
    model: DrawingModel,
    x: float,
    y: float,
    box_w: float,
    box_h: float,
    *,
    colour: str | None = None,
    grid: Any = None,
    include_plan: bool = True,
) -> None:
    """Draw DrawingModel into a PDF box with MAR-QT-style dims / panel labels / optional grids.

    Drafting style: profile outlines only (no solid colour fills), light glass, thin plan.
    ``colour`` is accepted for API compatibility but does not fill frames.
    """
    meta = model.metadata or {}
    finish = _resolve_finish(meta, colour)
    W = float(model.width)
    H = float(model.height)
    glasses = _glasses(model)
    grid_div = _parse_grid(grid)

    plan_h = 20.0 if include_plan else 0.0
    plan_gap = 18.0 if include_plan else 5.0
    # Margins reserved for dimension text (PDF points)
    m_left, m_right, m_bottom, m_top = 28.0, 43.0, 34.0 + plan_h + plan_gap, 29.0
    draw_w = max(box_w - m_left - m_right, 20.0)
    draw_h = max(box_h - m_bottom - m_top, 20.0)
    scale = min(draw_w / max(W, 1.0), draw_h / max(H, 1.0))
    ox = x + m_left + (draw_w - W * scale) / 2.0
    oy = y + m_bottom + (draw_h - H * scale) / 2.0

    def px(mx: float) -> float:
        return ox + mx * scale

    def py(my: float) -> float:
        return oy + my * scale

    stroke = (0.07, 0.07, 0.08)  # solid black frames
    dim = (0.55, 0.12, 0.10)
    glass_stroke = (0.07, 0.07, 0.08)  # solid black glass edge
    try:
        c.setDash()
    except Exception:
        pass

    # White plate behind drawing
    c.setFillColorRGB(1, 1, 1)
    c.setStrokeColorRGB(0.85, 0.85, 0.85)
    c.setLineWidth(0.40)
    c.rect(x, y, box_w, box_h, fill=1, stroke=1)

    # Partition/grid designer — dedicated clean 2D from metadata (matches canvas)
    if str(meta.get("system") or "") == "grid":
        _draw_grid_pdf(c, px=px, py=py, scale=scale, meta=meta, W=W, H=H, finish=finish, stroke=stroke, dim=dim, glass_stroke=glass_stroke)
        return

    def _is_mesh_profile(name: str) -> bool:
        nm = (name or "").lower()
        return nm.startswith("mesh_") and "net" not in nm

    # Mesh outer bboxes — glass lites under a mesh bay are skipped (mesh plate owns them).
    mesh_outers_bb: list[tuple[float, float, float, float]] = []
    for pl in model.polylines:
        nm = (pl.name or "").lower()
        if not (nm.startswith("mesh_") and nm.endswith("_outer")) or len(pl.points) < 3:
            continue
        xs = [p.x for p in pl.points]
        ys = [p.y for p in pl.points]
        mesh_outers_bb.append((min(xs), min(ys), max(xs), max(ys)))

    def _glass_under_mesh_pdf(xs: list[float], ys: list[float], *, eps: float = 1.0) -> bool:
        if not xs or not ys:
            return False
        gx0, gx1, gy0, gy1 = min(xs), max(xs), min(ys), max(ys)
        for mx0, my0, mx1, my1 in mesh_outers_bb:
            if gx0 >= mx0 - eps and gx1 <= mx1 + eps and gy0 >= my0 - eps and gy1 <= my1 + eps:
                return True
        return False

    # Glass fills first — light tint only (never solid dark)
    for pl in model.polylines:
        if pl.layer != "GLASS" or len(pl.points) < 2:
            continue
        xs = [p.x for p in pl.points]
        ys = [p.y for p in pl.points]
        if _glass_under_mesh_pdf(xs, ys):
            continue
        path = c.beginPath()
        path.moveTo(px(pl.points[0].x), py(pl.points[0].y))
        for p in pl.points[1:]:
            path.lineTo(px(p.x), py(p.y))
        path.close()
        c.setFillColorRGB(0.88, 0.93, 0.97)  # very light
        c.setStrokeColorRGB(*glass_stroke)
        c.setLineWidth(0.55)
        c.drawPath(path, fill=1, stroke=1)

    # Collect mesh nets (hatch drawn later, after glass profiles, with an opaque plate).
    mesh_nets: list[tuple[float, float, float, float]] = []
    for pl in model.polylines:
        if pl.layer != "MESH" or len(pl.points) < 3:
            continue
        xs = [p.x for p in pl.points]
        ys = [p.y for p in pl.points]
        mesh_nets.append((min(xs), min(ys), max(xs), max(ys)))

    # Closed profile outlines (no fill) — defer mesh sash (redrawn clean on top).
    for pl in model.polylines:
        if len(pl.points) < 2 or pl.layer in ("GLASS", "HARDWARE", "MESH") or not pl.closed:
            continue
        if _is_mesh_profile(pl.name or ""):
            continue
        path = c.beginPath()
        path.moveTo(px(pl.points[0].x), py(pl.points[0].y))
        for p in pl.points[1:]:
            path.lineTo(px(p.x), py(p.y))
        path.close()
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(0.72)  # slim print-safe profile (not hairline RIP dots)
        c.drawPath(path, fill=0, stroke=1)

    for pl in model.polylines:
        if pl.closed or pl.layer == "GLASS" or len(pl.points) < 2:
            continue
        if _is_mesh_profile(pl.name or ""):
            continue
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(0.62)
        for a, b in zip(pl.points, pl.points[1:]):
            c.line(px(a.x), py(a.y), px(b.x), py(b.y))

    for seg in model.segments:
        lname = (seg.name or "").lower()
        if lname.startswith("mesh_"):
            continue  # mesh miters redrawn on top of the opaque plate
        is_il = "interlock" in lname or "meeting" in lname
        if is_il:
            c.setStrokeColorRGB(0.05, 0.05, 0.06)
            c.setLineWidth(0.80)
        else:
            c.setStrokeColorRGB(*stroke if seg.layer == "PROFILES" else (0.20, 0.20, 0.22))
            c.setLineWidth(0.62)
        c.line(px(seg.start.x), py(seg.start.y), px(seg.end.x), py(seg.end.y))

    # Mesh sash on top: opaque plate masks rear glass corners, then hatch + clean
    # outer/inner/45° miters (fabrication-identical to a glass sash corner).
    for pl in model.polylines:
        nm = (pl.name or "").lower()
        if not (nm.startswith("mesh_") and nm.endswith("_outer")) or len(pl.points) < 3:
            continue
        path = c.beginPath()
        path.moveTo(px(pl.points[0].x), py(pl.points[0].y))
        for p in pl.points[1:]:
            path.lineTo(px(p.x), py(p.y))
        path.close()
        c.setFillColorRGB(1, 1, 1)
        c.setStrokeColorRGB(1, 1, 1)
        c.setLineWidth(0.1)
        c.drawPath(path, fill=1, stroke=0)
    for mx0, my0, mx1, my1 in mesh_nets:
        # Inset hatch slightly so wires do not collide with the 45° mitre tip.
        inset = min(1.5, max(0.0, (mx1 - mx0) * 0.01), max(0.0, (my1 - my0) * 0.01))
        _pdf_mesh_hatch(
            c, px, py, scale,
            mx0 + inset, my0 + inset, mx1 - inset, my1 - inset,
            W=W, H=H,
        )
    for pl in model.polylines:
        if not _is_mesh_profile(pl.name or "") or len(pl.points) < 2:
            continue
        if pl.closed:
            path = c.beginPath()
            path.moveTo(px(pl.points[0].x), py(pl.points[0].y))
            for p in pl.points[1:]:
                path.lineTo(px(p.x), py(p.y))
            path.close()
            c.setStrokeColorRGB(*stroke)
            c.setLineWidth(0.72)
            c.drawPath(path, fill=0, stroke=1)
        else:
            c.setStrokeColorRGB(*stroke)
            c.setLineWidth(0.62)
            for a, b in zip(pl.points, pl.points[1:]):
                c.line(px(a.x), py(a.y), px(b.x), py(b.y))
    for seg in model.segments:
        if not (seg.name or "").lower().startswith("mesh_"):
            continue
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(0.62)
        c.line(px(seg.start.x), py(seg.start.y), px(seg.end.x), py(seg.end.y))

    # Same edge-to-bar grid as the live elevation; vector strokes print cleanly.
    mesh_addon = meta.get("mesh_addon")
    if isinstance(mesh_addon, Mapping):
        from WEOS.factory.mesh_addon import mesh_screen_geometry, mesh_screen_wires

        c.saveState()
        for _side, _orient, fabric, bar in mesh_screen_geometry(mesh_addon):
            ax0, ay0, ax1, ay1 = fabric
            c.setStrokeColorRGB(0.35, 0.42, 0.44)
            c.setLineWidth(0.30)
            c.rect(px(ax0), py(ay0), (ax1 - ax0)*scale, (ay1 - ay0)*scale, fill=0, stroke=1)
            wires = c.beginPath()
            for a, b, d, e in mesh_screen_wires(fabric, max(W, H)):
                wires.moveTo(px(a), py(b))
                wires.lineTo(px(d), py(e))
            c.drawPath(wires, fill=0, stroke=1)
            mx0, my0, mx1, my1 = bar
            c.setStrokeColorRGB(*stroke)
            c.setLineWidth(0.52)
            c.rect(px(mx0), py(my0), (mx1 - mx0)*scale, (my1 - my0)*scale, fill=0, stroke=1)
        if mesh_addon.get("rects"):
            c.setFillColorRGB(*stroke)
            c.setFont("Helvetica-Bold", 6)
            lbl = str(mesh_addon.get("typeLabel") or "MESH").upper()
            drawing_top = max((p.y for pl in model.polylines for p in pl.points), default=H)
            drawing_top = max(H, drawing_top)
            c.drawCentredString(px(W / 2.0), py(drawing_top) + 5, lbl)
        c.restoreState()

    # Hardware — casement hinge capsules + lever handles (outline)
    fc = _handle_finish_rgb(finish)
    for h in meta.get("hinges") or []:
        if not isinstance(h, Mapping):
            continue
        hx0, hy0, hx1, hy1 = float(h["x0"]), float(h["y0"]), float(h["x1"]), float(h["y1"])
        _draw_casement_hinge_pdf(c, px, py, scale, hx0, hy0, hx1, hy1, fc["stroke"], lw=0.40)
    from WEOS.factory.window_handle_symbol import CASEMENT_SYSTEMS, resolve_window_handle_symbol, symbol_scale

    casement = str(meta.get("system") or "").lower() in CASEMENT_SYSTEMS
    symbol = resolve_window_handle_symbol(meta.get("system"), meta.get("handle_style"))
    for sp in meta.get("shutters") or []:
        if not isinstance(sp, Mapping):
            continue
        hd = sp.get("handle")
        if not isinstance(hd, Mapping):
            continue
        hx0, hy0, hx1, hy1 = float(hd["x0"]), float(hd["y0"]), float(hd["x1"]), float(hd["y1"])
        hcx, hcy = (hx0 + hx1) / 2.0, (hy0 + hy1) / 2.0
        if symbol:
            _draw_reference_handle_pdf(
                c, cx=px(hcx), cy=py(hcy), size=symbol_scale(W, H, symbol, casement=casement) * scale,
                side=sp.get("handleSide"), stroke=fc["stroke"], symbol=symbol, casement=casement,
            )
            continue
        pw, ph = (hx1 - hx0), (hy1 - hy0)
        rx = max(pw * 0.60, 2.0)
        ry = max(ph * 0.5, 4.0)
        c.setStrokeColorRGB(*fc["stroke"])
        c.setLineWidth(0.50)
        # oval escutcheon (outline)
        c.ellipse(px(hcx) - rx * scale, py(hcy) - ry * scale, px(hcx) + rx * scale, py(hcy) + ry * scale, fill=0, stroke=1)
        # keyhole hint
        c.circle(px(hcx), py(hcy) + ry * 0.32 * scale, max(pw * 0.16, 1.2) * scale, fill=0, stroke=1)
        # lever arm into the leaf (outline)
        direction = -1.0 if sp.get("handleSide") == "right" else 1.0
        arm = max(pw * 2.4, 10.0)
        bar_h = max(pw * 0.52, 2.0) * scale
        lx0 = hcx if direction > 0 else hcx - arm
        lx1 = hcx + arm if direction > 0 else hcx
        ly = hcy - ry * 0.35
        c.roundRect(px(lx0), py(ly) - bar_h / 2, (lx1 - lx0) * scale, bar_h, bar_h / 2, fill=0, stroke=1)

    # Muntin grids
    if grid_div:
        cols, rows = grid_div
        c.setStrokeColorRGB(0.30, 0.42, 0.55)
        c.setLineWidth(0.55)
        for _n, x0, y0, x1, y1 in glasses:
            gw, gh = x1 - x0, y1 - y0
            for i in range(1, max(cols, 1)):
                gx = x0 + gw * i / cols
                c.line(px(gx), py(y0), px(gx), py(y1))
            for j in range(1, max(rows, 1)):
                gy = y0 + gh * j / rows
                c.line(px(x0), py(gy), px(x1), py(gy))

    # Panel labels + sliding arrows
    import re as _re
    system = str(meta.get("system") or "sliding")
    sys_role = {"casement": "OPENABLE", "openable": "OPENABLE", "bifold": "FOLD"}.get(system, "SLIDING")
    shutters_by_idx = {
        int(s["index"]): s
        for s in (meta.get("shutters") or [])
        if isinstance(s, Mapping) and s.get("index") is not None
    }
    c.setFont("Helvetica-Bold", 7)
    slide_idx = 0
    fix_idx = 0
    # Sliding sashes labelled S1, S2 … from the right, in both elevation and plan.
    printed_shutter_ids = {}
    n_slide = sum(
        1 for _nm, *_ in glasses
        if not any(t in (str(_nm) or "").lower() for t in ("fix", "leaf", "door"))
    )
    for name, x0, y0, x1, y1 in glasses:
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        lname = (name or "").lower()
        _m = _re.search(r"(\d+)", lname)
        sp_meta = shutters_by_idx.get(int(_m.group(1))) if _m else None
        is_sliding = False
        if "fix" in lname:
            fix_idx += 1
            panel_id, role = f"F{fix_idx}", "FIX"
            role_rgb = (0.35, 0.22, 0.05)
        elif "leaf" in lname:
            slide_idx += 1
            panel_id, role = f"L{slide_idx}", "FOLD"
            role_rgb = (0.05, 0.30, 0.55)
        elif "door" in lname:
            panel_id, role = "D1", "DOOR"
            role_rgb = (0.05, 0.30, 0.55)
        else:
            slide_idx += 1
            role = sys_role
            role_rgb = (0.05, 0.30, 0.55)
            is_sliding = role == "SLIDING"
            panel_id = f"{'S' if is_sliding else 'A'}{max(n_slide - slide_idx + 1, 1)}"

        if not is_sliding:
            chip_w, chip_h = 18, 9
            c.setFillColorRGB(1, 1, 1)
            c.setStrokeColorRGB(0.2, 0.2, 0.2)
            c.setLineWidth(0.5)
            c.roundRect(px(cx) - chip_w / 2, py(cy + (y1 - y0) * 0.28) - chip_h / 2, chip_w, chip_h, 1.5, fill=1, stroke=1)
            c.setFillColorRGB(0.05, 0.05, 0.05)
            c.drawCentredString(px(cx), py(cy + (y1 - y0) * 0.28) - 2.2, panel_id)

        c.setFillColorRGB(*role_rgb)
        if sp_meta:
            printed_shutter_ids[str(sp_meta.get("index"))] = panel_id
        if is_sliding:
            # Keep the short printed ID inside the glass and above the arrow.
            # The arrow alone shows motion, so there is no repeated role label.
            pane_w, pane_h = (x1 - x0) * scale, (y1 - y0) * scale
            if pane_w <= 0 or pane_h <= 0:
                continue
            id_size = min(6.5, pane_w * 0.72 / stringWidth(panel_id, "Helvetica-Bold", 1), pane_h * 0.16)
            id_y = py(y0 + (y1 - y0) * 0.72)
            id_w = stringWidth(panel_id, "Helvetica-Bold", id_size)
            c.setFillColorRGB(1, 1, 1)
            c.roundRect(px(cx) - id_w / 2 - id_size * 0.22, id_y - id_size * 0.62,
                        id_w + id_size * 0.44, id_size * 1.24, id_size * 0.20, fill=1, stroke=0)
            c.setFillColorRGB(*role_rgb)
            c.setFont("Helvetica-Bold", id_size)
            c.drawCentredString(px(cx), id_y - id_size * 0.34, panel_id)
            c.setStrokeColorRGB(*role_rgb)
            c.setLineWidth(0.75)
            ay = py(cy)
            od = float(sp_meta.get("openDir") or 0) if sp_meta else 0.0
            if od == 0:
                od = 1.0 if slide_idx % 2 == 1 else -1.0
            direction = 1 if od > 0 else -1
            ax0, ax1 = px(cx) - direction * pane_w * 0.24, px(cx) + direction * pane_w * 0.22
            c.line(ax0, ay, ax1, ay)
            ah = min(2.8, pane_w * 0.16, pane_h * 0.13)
            c.line(ax1, ay, ax1 - direction * ah, ay + ah * 0.7)
            c.line(ax1, ay, ax1 - direction * ah, ay - ah * 0.7)
        else:
            c.setFont("Helvetica-Bold", 6)
            c.drawCentredString(px(cx), py(cy - (y1 - y0) * 0.30) - 2, role)
        c.setFont("Helvetica-Bold", 7)

    # Mesh sash chips low in the net so they never collide with
    # the glass sash label behind it.
    for mi, (mx0, my0, mx1, my1) in enumerate(mesh_nets):
        cxm = (mx0 + mx1) / 2.0
        ly = my0 + (my1 - my0) * 0.12
        label = f"M{mi + 1}" if system == "sliding" else f"M{mi + 1} MESH"
        pane_w, pane_h = (mx1 - mx0) * scale, (my1 - my0) * scale
        if pane_w <= 0 or pane_h <= 0:
            continue
        size = min(6.0, pane_w * 0.70 / stringWidth(label, "Helvetica-Bold", 1), pane_h * 0.15)
        chip_w, chip_h = stringWidth(label, "Helvetica-Bold", size) + size * 0.72, size * 1.5
        c.setFillColorRGB(1, 1, 1)
        c.setStrokeColorRGB(0.1, 0.1, 0.1)
        c.setLineWidth(min(0.5, size * 0.08))
        c.roundRect(px(cxm) - chip_w / 2, py(ly) - chip_h / 2, chip_w, chip_h, size * 0.25, fill=1, stroke=1)
        c.setFillColorRGB(0.05, 0.05, 0.05)
        c.setFont("Helvetica-Bold", size)
        c.drawCentredString(px(cxm), py(ly) - size * 0.34, label)
    c.setFont("Helvetica-Bold", 7)

    # Dimension helpers in PDF points
    def dim_h(x0: float, x1: float, y_mm: float, text: str, text_dy: float = -9) -> None:
        c.setStrokeColorRGB(*dim)
        c.setFillColorRGB(*dim)
        c.setLineWidth(0.55)
        yy = py(y_mm)
        _pdf_cad_axis(c, px(x0), yy, px(x1), yy)
        c.setFont("Helvetica", 6.5)
        c.drawCentredString((px(x0) + px(x1)) / 2.0, yy + text_dy, text)

    def dim_v(y0: float, y1: float, x_mm: float, text: str, text_dx: float = -8) -> None:
        c.setStrokeColorRGB(*dim)
        c.setFillColorRGB(*dim)
        c.setLineWidth(0.55)
        xx = px(x_mm)
        _pdf_cad_axis(c, xx, py(y0), xx, py(y1), toward=1 if x_mm <= 0 else -1)
        c.setFont("Helvetica", 6.5)
        c.saveState()
        c.translate(xx + text_dx, (py(y0) + py(y1)) / 2.0)
        c.rotate(90)
        c.drawCentredString(0, 0, text)
        c.restoreState()

    shutters_meta = [s for s in (meta.get("shutters") or []) if isinstance(s, Mapping)]
    glass_meta = [s for s in shutters_meta if s.get("role") == "glass"]
    mesh_meta = [s for s in shutters_meta if s.get("role") == "mesh"]
    mesh = bool(meta.get("mesh"))
    track_count = float(meta.get("track_count") or 2)
    system = str(meta.get("system") or "sliding")

    # Overall H left, overall W bottom (whole mm labels only — geometry stays exact)
    dim_v(0.0, H, -18.0 / max(scale, 1e-6), str(mm_n(H)), text_dx=-9)
    dim_h(0.0, W, -28.0 / max(scale, 1e-6), str(mm_n(W)), text_dy=-9)
    # Separate clear casement openings; retain nominal sliding shares.
    try:
        from WEOS.factory.svg_export import _panel_height_dim_spans, _panel_width_dim_spans

        _panel_spans = _panel_width_dim_spans(meta, W)
        _height_spans = _panel_height_dim_spans(meta, H)
    except Exception:
        _panel_spans = []
        _height_spans = []
    for nx0, nx1 in _panel_spans:
        dim_h(nx0, nx1, -12.0 / max(scale, 1e-6), str(mm_n(nx1 - nx0)), text_dy=-8)
    if _height_spans:
        xv_h = W + 14.0 / max(scale, 1e-6)
        for vy0, vy1 in _height_spans:
            dim_v(vy0, vy1, xv_h, str(mm_n(vy1 - vy0)), text_dx=8)

    # Fix / partition split chain — "FIX 600" + remaining door/sash height
    # (and left/right fix widths) so the fabricator reads both sizes, not
    # just the overall opening. Glass / daylight sash-inner dims are omitted.
    try:
        from WEOS.factory.svg_export import (
            _horizontal_split_chain,
            _partition_split_sizes,
            _vertical_split_chain,
        )

        _ps = _partition_split_sizes(meta)
        _top_fix, _bot_fix = float(_ps.get("top") or 0.0), float(_ps.get("bottom") or 0.0)
        _left_fix, _right_fix = float(_ps.get("left") or 0.0), float(_ps.get("right") or 0.0)
    except Exception:
        _top_fix = _bot_fix = _left_fix = _right_fix = 0.0
    if _top_fix > 0 or _bot_fix > 0:
        xv = W + (28.0 if _height_spans else 14.0) / max(scale, 1e-6)
        for vy0, vy1, vlabel in _vertical_split_chain(H, _top_fix, _bot_fix):
            dim_v(vy0, vy1, xv, vlabel, text_dx=8)
    if _left_fix > 0 or _right_fix > 0:
        yh = H + 10.0 / max(scale, 1e-6)
        for hx0, hx1, hlabel in _horizontal_split_chain(W, _left_fix, _right_fix):
            dim_h(hx0, hx1, yh, hlabel, text_dy=2.5)

    # Section sizes (bifold): top/bottom rail + jamb/leaf stile — printed on the PDF
    sec = meta.get("sectionSizes")
    if isinstance(sec, Mapping):
        c.setFont("Helvetica", 5.5)
        c.setFillColorRGB(*dim)
        bits = [
            f"Top {sec.get('topRail','?')}", f"Bot {sec.get('bottomRail','?')}",
            f"Jamb {sec.get('leftJamb','?')}/{sec.get('rightJamb','?')}", f"Leaf {sec.get('leafStile','?')}",
        ]
        section_lines = ["Sections (mm): " + "  ".join(bits[:2]), "  ".join(bits[2:])]
        for i, text in enumerate(section_lines):
            c.drawString(x + 2, y + box_h - 6 - i * 7, text)
    notes = meta.get("notes") or []
    if notes and not include_plan:
        c.setFont("Helvetica-Oblique", 5)
        c.setFillColorRGB(0.55, 0.12, 0.10)
        c.drawString(px(0), y + 0.5, "; ".join(str(n) for n in notes)[:120])

    if include_plan and plan_h > 0:
        py0 = y + (12 if system == "sliding" else 4)
        box_ph = plan_h - 4
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(0.55)
        c.rect(px(0), py0, W * scale, box_ph, fill=0, stroke=1)
        c.setFont("Helvetica", 5)
        c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawCentredString(px(W / 2), py0 + box_ph + 1.5, "PLAN")

        ymid = py0 + box_ph / 2
        band = box_ph * 0.32
        if isinstance(mesh_addon, Mapping):
            from WEOS.factory.mesh_addon import mesh_screen_plan_spans

            c.saveState()
            mesh_y = py0 + box_ph * 0.13
            c.setStrokeColorRGB(0.27, 0.41, 0.39)
            c.setLineWidth(0.55)
            for _side, x0, x1, b0, b1 in mesh_screen_plan_spans(mesh_addon):
                c.setDash(2, 1)
                c.line(px(x0), mesh_y, px(x1), mesh_y)
                c.setDash()
                if b1 > b0:
                    c.rect(px(b0), mesh_y - 0.55, (b1-b0)*scale, 1.1, fill=0, stroke=1)
            c.restoreState()
        if system == "bifold" and glass_meta:
            # Accordion zigzag across leaf boundaries
            bounds = [float(glass_meta[0].get("nomX0") or 0)] + [float(s.get("nomX1") or 0) for s in glass_meta]
            amp = box_ph * 0.32
            c.setStrokeColorRGB(0.09, 0.23, 0.39)
            c.setLineWidth(0.8)
            prev = None
            for j, bx in enumerate(bounds):
                yy = ymid + (amp if j % 2 == 0 else -amp)
                if prev is not None:
                    c.line(px(prev[0]), prev[1], px(bx), yy)
                prev = (bx, yy)
        elif system in ("casement", "openable", "opening") and glass_meta:
            # A single leaf or a top-hung vent must not stroke into the sash
            # centre — that reads as a false mid rail. Hinge ticks sit on the
            # real hinge edge (head for top-hung, stile for side-hung).
            single = sum(1 for s in glass_meta if bool(s.get("operable", True))) == 1
            for s in glass_meta:
                sx0, sx1 = float(s.get("x0") or 0), float(s.get("x1") or 0)
                c.setStrokeColorRGB(0.09, 0.23, 0.39)
                _hollow_plan_band(c, px(sx0), ymid - band / 2, (sx1 - sx0) * scale, band, lw=0.55)
                # Fixed panels: glazing only — no hinge ticks / door swing in plan.
                if not bool(s.get("operable", True)):
                    continue
                hinge = str(s.get("hingeSide") or "").lower()
                if not hinge:
                    hinge = "left" if float(s.get("openDir") or 1) >= 0 else "right"
                top_hung = hinge == "top" or str(s.get("pack") or "") == "top_hung"
                c.setStrokeColorRGB(0.55, 0.12, 0.10)
                c.setLineWidth(0.5)
                span = max(sx1 - sx0, 1.0)
                if top_hung or single:
                    if top_hung:
                        yb = ymid + band / 2.0
                        tick = band * 0.55
                        for frac in (0.22, 0.78):
                            hx = sx0 + span * frac
                            c.line(px(hx), yb, px(hx), yb - tick)
                    else:
                        side_left = hinge != "right"
                        hx = sx0 if side_left else sx1
                        stub = max(span * 0.045, 8.0)
                        direction = 1.0 if side_left else -1.0
                        for frac in (0.22, 0.78):
                            yy = (ymid - band / 2.0) + band * frac
                            c.line(px(hx), yy, px(hx + direction * stub), yy)
                else:
                    hx = sx0 if hinge == "left" else sx1
                    c.line(px(hx), ymid, px((sx0 + sx1) / 2), ymid + band * 1.1)
        elif glass_meta:
            # Sliding: External / Internal offset track indicator (reference Image B)
            # One plan line per glass track level: 2-track → 2, 3-track
            # telescopic → 3, 4-track → 4. Mesh rides its own front line.
            depths = sorted({int(s.get("depth") or 1) for s in glass_meta}) or [1]
            dmin = depths[0]
            n_levels = max(len(depths), 1)
            try:
                n_levels = max(n_levels, int(track_count) - (1 if (mesh or mesh_meta) else 0))
            except (TypeError, ValueError):
                pass
            n_levels = max(min(n_levels, 6), 1)
            spread = 0.55 if n_levels <= 2 else 0.80
            ext_y = ymid + band * spread
            int_y = ymid - band * spread

            def _level_y(depth: int) -> float:
                if n_levels <= 1:
                    return int_y
                rank = depths.index(depth) if depth in depths else 0
                return int_y + (ext_y - int_y) * (rank / float(n_levels - 1))

            c.setFont("Helvetica", 4.5)
            c.setFillColorRGB(0.05, 0.24, 0.48)
            left_x = min(float(s.get("x0") or 0) for s in glass_meta)
            c.drawRightString(px(left_x) - 2, ext_y - 1.5, "External")
            c.drawRightString(px(left_x) - 2, int_y - 1.5, "Internal")
            if n_levels > 2:
                # faint guide for every track so empty tracks still read
                c.setStrokeColorRGB(0.62, 0.70, 0.78)
                c.setLineWidth(0.3)
                for lv in range(n_levels):
                    gyy = int_y + (ext_y - int_y) * (lv / float(n_levels - 1))
                    c.line(px(left_x), gyy, px(W - left_x), gyy)
            mesh_y = int_y - band * (0.5 if n_levels <= 2 else 0.35)
            for s in mesh_meta:
                mx0, mx1 = float(s.get("x0") or 0), float(s.get("x1") or 0)
                c.setStrokeColorRGB(0.10, 0.10, 0.10)
                c.setLineWidth(1.1)
                c.line(px(mx0), mesh_y, px(mx1), mesh_y)
                if system != "sliding":
                    c.setFont("Helvetica", 3.8)
                    c.setFillColorRGB(0.10, 0.10, 0.10)
                    c.drawCentredString(px((mx0 + mx1) / 2.0), mesh_y - 4.2, "MESH")
            ends = {(str(end["index"]), end["side"]): end for end in meta.get("slidingInterlockEnds", [])}
            for pos, s in enumerate(glass_meta):
                sx0, sx1 = float(s.get("x0") or 0), float(s.get("x1") or 0)
                depth = int(s.get("depth") or 1)
                is_front = depth == dmin
                yy = _level_y(depth) if n_levels > 2 else (int_y if is_front else ext_y)
                c.setStrokeColorRGB(0.05, 0.24, 0.48)
                c.setLineWidth(1.0)
                c.line(px(sx0), yy, px(sx1), yy)
                for side, ex in (("left", sx0), ("right", sx1)):
                    end = ends.get((str(s.get("index")), side)) or {}
                    depth_mm = float(end.get("depthMm") or 0)
                    tick = min(3.1, depth_mm * 0.035) if depth_mm else 2
                    c.line(px(ex), yy - tick, px(ex), yy + tick)
                cxp = (sx0 + sx1) / 2.0
                c.setFillColorRGB(0.05, 0.24, 0.48)
                if system == "sliding":
                    # Separate legend row under the plan keeps text off the rails.
                    plan_id = printed_shutter_ids.get(str(s.get("index")))
                    if plan_id:
                        nominal_l = float(s.get("nomX0", sx0))
                        nominal_r = float(s.get("nomX1", sx1))
                        cap = max((nominal_r - nominal_l) * scale * 0.70, 0)
                        size = min(5, cap / stringWidth(plan_id, "Helvetica-Bold", 1))
                        if size > 0:
                            c.setFont("Helvetica-Bold", size)
                            c.drawCentredString(px((nominal_l + nominal_r) / 2), py0 - 7, plan_id)
                else:
                    num_y = ymid - band * 1.15
                    c.setLineWidth(0.8)
                    c.circle(px(cxp), num_y, 4.5, fill=0, stroke=1)
                    c.setFont("Helvetica", 5)
                    c.drawCentredString(px(cxp), num_y - 1.8, str(pos + 1))


def draw_line_model_elevation(c, line: Mapping[str, Any], x: float, y: float, box_w: float, box_h: float) -> bool:
    """Regenerate geometry for a cart line and draw it. Returns False if unavailable."""
    from WEOS.factory.line_kind import (
        is_louver_cart_line,
        is_pergola_cart_line,
        is_railing_cart_line,
        is_shower_cart_line,
        is_surface_cart_line,
        is_ventilator_cart_line,
    )

    # Never regenerate window geometry for designer lines (ReportLab drawers handle them).
    if (
        is_railing_cart_line(line)
        or is_shower_cart_line(line)
        or is_ventilator_cart_line(line)
        or is_louver_cart_line(line)
        or is_pergola_cart_line(line)
        or is_surface_cart_line(line)
    ):
        return False
    w = float(line.get("width") or 0)
    h = float(line.get("height") or 0)
    if w <= 0 or h <= 0:
        return False
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    colour = (opts or {}).get("colour") or line.get("colour") or "white"
    grid = (opts or {}).get("grid") or (opts or {}).get("grille") or line.get("grid")
    product = str(line.get("product") or line.get("productId") or "")
    # calculate_line replaces glass with a sized list — prefer option string
    glass = (opts or {}).get("glass")
    if not isinstance(glass, str):
        g = line.get("glass")
        glass = g if isinstance(g, str) else None
    handle = (opts or {}).get("handle") or line.get("handle")
    if not isinstance(handle, str):
        handle = None
    from WEOS.factory.layout_options import line_layout_options

    lo = line_layout_options(line)
    try:
        from WEOS.factory.pipeline import generate_job

        # Catalogue/imported (stub) products now carry a synthesised renderable
        # geometry (see product_loader._ensure_renderable), so we draw their
        # elevation in the PDF too.
        job = generate_job(
            w,
            h,
            product,
            glass=glass,
            colour=str(colour) if colour else None,
            handle=handle,
            partitions=lo.get("partitions"),
            mesh=bool(lo.get("mesh")),
            track_count=lo.get("trackCount"),
            section_series=lo.get("sectionSeries") or line.get("sectionSeries"),
            glass_count=lo.get("glassCount"),
            mesh_count=lo.get("meshCount"),
            opening=lo.get("opening"),
            opening_side=lo.get("openingSide"),
            opening_explicit=bool(lo.get("openingExplicit")),
            fixed_shutters=lo.get("fixShuttersRaw"),
            system=lo.get("system"),
            fold_left=lo.get("foldLeft"),
            fold_right=lo.get("foldRight"),
            section_sizes=lo.get("sectionSizes"),
            handle_finish=lo.get("handleFinish"),
            handle_style=lo.get("handleStyle"),
            handle_level=lo.get("handleLevel"),
            handle_overrides=lo.get("handleOverrides"),
            grid=lo.get("gridSpec"),
            sash_overlap_mm=lo.get("sashOverlapMm"),
            mullion_gap_mm=lo.get("mullionGapMm"),
            casement_layout=lo.get("casementLayout") if isinstance(lo.get("casementLayout"), Mapping) else None,
            casement_panels=lo.get("casementPanels") if isinstance(lo.get("casementPanels"), (list, tuple)) else None,
        )
        try:
            from WEOS.factory.mesh_addon import attach_mesh_addon_to_drawing, mesh_addon_for_line

            attach_mesh_addon_to_drawing(job.drawing, mesh_addon_for_line(line))
        except Exception:
            pass
        draw_model_elevation(
            c,
            job.drawing,
            x,
            y,
            box_w,
            box_h,
            colour=str(colour),
            grid=grid,
            include_plan=True,
        )
        return True
    except Exception:
        return False
