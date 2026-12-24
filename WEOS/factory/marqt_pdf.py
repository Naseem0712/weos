"""MAR-QT-style customer quotation PDF — drawings with W/H callouts + detail specs.

DESIGN column: uploaded photo, else the live-canvas SVG (same as ``#livePreview``),
sanitized + pixel-normalized then rasterized. Never a dumbed-down schematic stub.
"""

from __future__ import annotations

import io
import logging
from datetime import date
from typing import Any, Mapping, Sequence

_log = logging.getLogger("weos.marqt_pdf")


def _rgb(color: Sequence[float] | None, fallback=(0.12, 0.22, 0.38)):
    if not color or len(color) < 3:
        return fallback
    return float(color[0]), float(color[1]), float(color[2])


def _money(v: Any) -> str:
    from WEOS.factory.pdf_fonts import money_text

    return money_text(v)


def _mask_phone_for_print(value: Any) -> str:
    import re

    digits = re.sub(r"\D", "", str(value or ""))
    if not digits:
        return ""
    n = len(digits)
    pre = max(1, min(4, n - 2))
    suf = 1 if n > 2 else 0
    if n <= 6:
        pre = 1
    hidden = max(1, n - pre - suf)
    return digits[:pre] + ("*" * hidden) + (digits[-suf:] if suf else "")


def _mm(v: Any) -> str:
    from WEOS.factory.fmt import mm_str

    return mm_str(v, suffix="")


def _set_font(c, size: float, *, bold: bool = False) -> str:
    from WEOS.factory.pdf_fonts import set_font

    return set_font(c, size, bold=bold)


def _area_sqft(w: float, h: float) -> float:
    return round((w * h) / 1_000_000.0 * 10.7639, 2)


# Uniform page margin (all four sides) used across every page.
MARGIN = 40


def _fit_font_size(c, text: str, max_width: float, base: float, *, bold: bool = False, minimum: float = 8.0) -> float:
    """Largest font size ≤ base whose ``text`` fits within ``max_width`` (never < minimum)."""
    font = "Helvetica-Bold" if bold else "Helvetica"
    size = float(base)
    if not text:
        return size
    while size > minimum and c.stringWidth(text, font, size) > max_width:
        size -= 0.5
    return size


def _draw_fit(c, text: str, x: float, y: float, max_width: float, base: float, *, bold: bool = False, minimum: float = 8.0) -> None:
    """Draw ``text`` at (x,y), auto-shrinking the font so it never overflows ``max_width``."""
    size = _fit_font_size(c, text, max_width, base, bold=bold, minimum=minimum)
    _set_font(c, size, bold=bold)
    c.drawString(x, y, text)


def _wrap_text(c, text: str, max_width: float, font_size: float = 7.0, *, bold: bool = False) -> list[str]:
    """Word-wrap ``text`` so each line fits within ``max_width`` (no mid-word hard truncate)."""
    face = "Helvetica-Bold" if bold else "Helvetica"
    try:
        face = _set_font(c, font_size, bold=bold) or face
    except Exception:
        pass
    raw = str(text or "").strip()
    if not raw:
        return []
    out: list[str] = []
    for para in raw.split("\n"):
        words = para.split()
        if not words:
            continue
        line = ""
        for word in words:
            trial = f"{line} {word}".lstrip()
            if c.stringWidth(trial, face, font_size) <= max_width:
                line = trial
            else:
                if line:
                    out.append(line)
                if c.stringWidth(word, face, font_size) > max_width:
                    chunk = ""
                    for ch in word:
                        t2 = chunk + ch
                        if chunk and c.stringWidth(t2, face, font_size) > max_width:
                            out.append(chunk)
                            chunk = ch
                        else:
                            chunk = t2
                    line = chunk
                else:
                    line = word
        if line:
            out.append(line)
    return out


def _flow_paragraphs(
    c,
    text: str,
    *,
    x: float,
    y: float,
    max_width: float,
    font_size: float,
    line_h: float,
    bottom: float,
    set_font,
    on_new_page,
    para_gap: float = 4.0,
    bold: bool = False,
) -> float:
    """Draw wrapping paragraphs; supports inline **bold** when present."""
    from WEOS.factory.pdf_rich_text import flow_rich_paragraphs

    return flow_rich_paragraphs(
        c,
        text,
        x=x,
        y=y,
        max_width=max_width,
        font_size=font_size,
        line_h=line_h,
        bottom=bottom,
        set_font=set_font,
        on_new_page=on_new_page,
        para_gap=para_gap,
        bold=bold,
    )


def draw_window_elevation(c, x, y, box_w, box_h, width_mm: float, height_mm: float, *, track_count: int = 2):
    """Fallback schematic only — prefer draw_line_elevation (canvas geometry SVG)."""
    # Outer frame — outline drafting style
    c.setStrokeColorRGB(0.12, 0.12, 0.14)
    c.setLineWidth(0.9)
    c.rect(x, y, box_w, box_h, fill=0, stroke=1)
    c.setLineWidth(0.55)
    c.rect(x + 3, y + 3, box_w - 6, box_h - 6, fill=0, stroke=1)

    # Inner glass panes
    pad = 6
    panes = max(int(track_count or 2), 1)
    pane_w = (box_w - pad * (panes + 1)) / panes
    for i in range(panes):
        px = x + pad + i * (pane_w + pad)
        c.setFillColorRGB(0.78, 0.88, 0.95)
        c.setStrokeColorRGB(0.30, 0.48, 0.65)
        c.setLineWidth(0.55)
        c.rect(px, y + pad, pane_w, box_h - 2 * pad, fill=1, stroke=1)

    c.setStrokeColorRGB(0.55, 0.15, 0.12)
    c.setFillColorRGB(0.55, 0.15, 0.12)
    c.setLineWidth(0.55)
    dim_y = y - 12
    c.line(x, dim_y, x + box_w, dim_y)
    c.line(x, dim_y - 3, x, dim_y + 3)
    c.line(x + box_w, dim_y - 3, x + box_w, dim_y + 3)
    c.setFont("Helvetica", 6)
    c.drawCentredString(x + box_w / 2, dim_y - 10, f"W = {_mm(width_mm)} mm")

    dim_x = x + box_w + 10
    c.line(dim_x, y, dim_x, y + box_h)
    c.line(dim_x - 3, y, dim_x + 3, y)
    c.line(dim_x - 3, y + box_h, dim_x + 3, y + box_h)
    c.saveState()
    c.translate(dim_x + 8, y + box_h / 2)
    c.rotate(90)
    c.drawCentredString(0, 0, f"H = {_mm(height_mm)} mm")
    c.restoreState()


def _photo_map(line: Mapping[str, Any]) -> Mapping[str, Any] | None:
    photo = line.get("designPhoto") if isinstance(line.get("designPhoto"), Mapping) else None
    if photo:
        return photo
    opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
    photo = opts.get("designPhoto") if isinstance(opts.get("designPhoto"), Mapping) else None
    return photo if isinstance(photo, Mapping) else None


def _line_design_photo_bytes(
    line: Mapping[str, Any], *, project_id: str | None = None
) -> tuple[bytes | None, str | None]:
    """Uploaded design photo for the DESIGN cell.

    Lookup order: blob key, then this project's line file. A missing pointer
    still finds a photo saved for this line id, so the print is not stuck on
    the generated window drawing.
    """
    from WEOS.factory.design_photo import design_photo_bytes, design_photo_bytes_by_key

    photo = _photo_map(line)
    key = str((photo or {}).get("key") or "").strip()
    if key:
        try:
            raw, ct = design_photo_bytes_by_key(key)
            if raw:
                return raw, ct
        except Exception:
            _log.exception("design photo load failed for %s", key)
    pid = str(project_id or line.get("projectId") or "").strip()
    lid = str(line.get("lineId") or line.get("id") or "").strip()
    if pid and lid:
        try:
            raw, ct = design_photo_bytes(pid, lid)
            if raw:
                return raw, ct
        except Exception:
            _log.exception("design photo line lookup failed for %s/%s", pid, lid)
    return None, None


def _png_for_pdf(raw: bytes) -> bytes:
    """ReportLab draws PNG reliably. Phone uploads are usually JPEG."""
    if not raw:
        return raw
    try:
        from PIL import Image

        im = Image.open(io.BytesIO(raw))
        im.load()
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue() or raw
    except Exception:
        _log.debug("design photo png convert skipped", exc_info=True)
        return raw


def line_elevation_png_bytes(line: Mapping[str, Any], *, scale: float = 0.55, max_px: int | None = 220) -> bytes | None:
    """PNG of the customer design column (photo or canvas SVG) for Excel embed.

    Thumbnails by default — full-res embeds made Excel export very slow.
    Does not change PDF layout — same sources as ``draw_line_elevation``.
    """
    try:
        from WEOS.factory.elevation_cache import png_for_line

        return png_for_line(line, scale=scale, max_px=max_px)
    except Exception:
        _log.debug("excel elevation png skipped", exc_info=True)
        return None


# A4 DESIGN cell ~200×210 pt. Cap rasters so 40–100 page quotes do not RIP-hang.
# 720 keeps shower/railing canvas readable without Cairo exploding mm viewBoxes.
_PDF_ELEV_MAX_PX = 720


def _is_skylight_quote(line):
    opts = line.get("options") or {}
    for data in (line.get("gate"), opts.get("gateQuote"), opts.get("gate")):
        if isinstance(data, Mapping) and (data.get("skylight") or data.get("bayType") == "iron_skylight"):
            return True
    preview = line.get("preview")
    return isinstance(preview, Mapping) and any(
        "data-iron-skylight" in str(preview.get(key) or "") for key in ("svg", "pdfSvg")
    )


def _line_canvas_svg(line: Mapping[str, Any], *, customer_quote: bool = False) -> str:
    """Live canvas SVG: keep ``preview.svg`` or regenerate from the designer engine."""
    prev = line.get("preview") if isinstance(line.get("preview"), Mapping) else {}
    live = str((prev or {}).get("svg") or (prev or {}).get("pdfSvg") or "").strip()
    if customer_quote and _is_skylight_quote(line):
        from WEOS.factory.iron_skylight_view import roof_sketch

        options = line.get("options") or {}
        latest = line.get("gate") or {}
        quote = latest if latest.get("cuts") else options.get("gateQuote") or {}
        cfg = options.get("gate") or latest
        roof = quote.get("skylight") or {}
        if not roof.get("panes") and (cfg.get("bayType") == "iron_skylight" or cfg.get("skylight")):
            from WEOS.factory.gate_engine import ensure_gate_dims, compute_gate

            quote = compute_gate(ensure_gate_dims(cfg, width=float(line.get("width") or 0) or None,
                                                 height=float(line.get("height") or 0) or None))
        if (quote.get("skylight") or {}).get("panes"):
            return roof_sketch(quote, customer_quote=True)
        return ""  # Never reuse a fabrication sketch in a customer quote.
    from WEOS.factory.svg_export import elevation_svg_for_line, is_stale_dimension_svg, is_stale_four_shutter_svg, is_stale_mesh_addon_svg, is_stale_window_joinery_svg, is_stale_sliding_joint_svg, strip_window_motion_art
    from WEOS.factory.window_handle_symbol import is_stale_default_handle_svg

    from WEOS.factory.powder_finishes import line_powder, stale_coated_linework
    coat = line_powder(line)
    is_svg = bool(live and "<svg" in live.lower())
    gate_cfg = (line.get("options") or {}).get("gate")
    uncoated_gate = False
    if isinstance(gate_cfg, Mapping):
        from WEOS.factory.gate_engine import gate_coating_disabled
        uncoated_gate = gate_coating_disabled(gate_cfg)
    current_coat = not coat or (f'data-powder-coat="{coat["id"]}"' in live and not
        (coat["apply"] and 'data-model-system="sliding"' in live and 'data-powder-face=' not in live))
    if is_svg and current_coat and not (uncoated_gate and "data-powder-coat=" in live) and not stale_coated_linework(live) and not is_stale_dimension_svg(live) and not is_stale_four_shutter_svg(live) and not is_stale_mesh_addon_svg(live) and not is_stale_window_joinery_svg(live) and not is_stale_sliding_joint_svg(line, live) and not is_stale_default_handle_svg(line, live):
        return strip_window_motion_art(live)
    try:
        svg = elevation_svg_for_line(line, style="preview") or ""
        if svg and "<svg" in str(svg).lower():
            return strip_window_motion_art(str(svg))
    except Exception:
        _log.debug("canvas svg rebuild skipped", exc_info=True)
    # Old drawings that no longer rebuild still print their original geometry.
    return strip_window_motion_art(live) if is_svg else ""



def _usable_png(png: bytes | None) -> bytes | None:
    if not png:
        return None
    try:
        from WEOS.factory.image_engine import png_has_ink

        if not png_has_ink(png):
            return None
    except Exception:
        pass
    return png


def _draw_special_reportlab(c, line: Mapping[str, Any], x: float, y: float, box_w: float, box_h: float) -> bool:
    """Last-resort schematic only when no canvas SVG exists."""
    from WEOS.factory.line_kind import (
        is_gate_cart_line,
        is_railing_cart_line,
        is_shower_cart_line,
        is_ventilator_cart_line,
    )

    try:
        if is_railing_cart_line(line):
            from WEOS.factory.railing_pdf import draw_railing_elevation

            return bool(draw_railing_elevation(c, line, x, y, box_w, box_h))
        if is_shower_cart_line(line):
            from WEOS.factory.shower_pdf import draw_shower_elevation

            return bool(draw_shower_elevation(c, line, x, y, box_w, box_h))
        if is_ventilator_cart_line(line):
            from WEOS.factory.ventilator_pdf import draw_ventilator_elevation

            return bool(draw_ventilator_elevation(c, line, x, y, box_w, box_h))
        if is_gate_cart_line(line):
            # Prefer regenerating SVG into the cell via canvas path; fallback rasterizes quote SVG.
            from WEOS.factory.gate_engine import ensure_gate_dims, gate_svg

            opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
            cfg = dict(opts.get("gate") or line.get("gate") or {})
            cfg = ensure_gate_dims(
                cfg,
                width=float(line.get("width") or 0) or None,
                height=float(line.get("height") or 0) or None,
            )
            q = opts.get("gateQuote") if isinstance(opts.get("gateQuote"), Mapping) else line.get("gate")
            from WEOS.factory.gate_fixing_detail import gate_svg_with_fixing_section

            svg = gate_svg(cfg, quote=q if isinstance(q, Mapping) else None)
            if svg:
                return bool(_draw_canvas_svg(c, gate_svg_with_fixing_section(svg), x, y, box_w, box_h))
    except Exception:
        _log.exception("special ReportLab elevation failed")
    return False


def _embed_rl_drawing(c, drawing, x: float, y: float, box_w: float, box_h: float) -> bool:
    """Place a svglib Drawing into the DESIGN cell, letterboxed."""
    try:
        from reportlab.graphics import renderPDF
    except Exception:
        return False
    dw = float(getattr(drawing, "width", 0) or 0)
    dh = float(getattr(drawing, "height", 0) or 0)
    if dw <= 1 or dh <= 1:
        return False
    scale = min(box_w / dw, box_h / dh)
    c.saveState()
    try:
        c.translate(x + (box_w - dw * scale) / 2.0, y + (box_h - dh * scale) / 2.0)
        c.scale(scale, scale)
        renderPDF.draw(drawing, c, 0, 0)
    finally:
        c.restoreState()
    return True


def _draw_canvas_svg(c, svg: str, x: float, y: float, box_w: float, box_h: float) -> bool:
    """Print the live-canvas SVG: sanitized + pixel-normalized PNG, else svglib vectors."""
    raw = str(svg or "").strip()
    if not raw or "<svg" not in raw.lower():
        return False
    png = None
    try:
        from WEOS.factory.image_engine import svg_to_png_bytes

        png = _usable_png(
            svg_to_png_bytes(raw, scale=1.15, allow_slow=False, max_px=float(_PDF_ELEV_MAX_PX))
        )
        if not png:
            png = _usable_png(
                svg_to_png_bytes(raw, scale=1.0, allow_slow=True, max_px=min(float(_PDF_ELEV_MAX_PX), 720.0))
            )
    except Exception:
        _log.debug("canvas svg rasterize skipped", exc_info=True)
        png = None
    if png:
        try:
            if _embed_png(c, png, x, y, box_w, box_h):
                return True
        except Exception:
            _log.exception("canvas png embed failed")
    try:
        from WEOS.factory.image_engine import svg_to_rl_drawing

        drawing = svg_to_rl_drawing(raw)
        if drawing is not None and _embed_rl_drawing(c, drawing, x, y, box_w, box_h):
            return True
    except Exception:
        _log.debug("canvas svg vector embed skipped", exc_info=True)
    return False


def _embed_png(c, png: bytes, x: float, y: float, box_w: float, box_h: float) -> bool:
    from reportlab.lib.utils import ImageReader

    img = ImageReader(io.BytesIO(png))
    iw, ih = img.getSize()
    if iw <= 0 or ih <= 0:
        return False
    scale = min(box_w / float(iw), box_h / float(ih))
    dw, dh = iw * scale, ih * scale
    ix = x + (box_w - dw) / 2.0
    iy = y + (box_h - dh) / 2.0
    try:
        c.drawImage(img, ix, iy, width=dw, height=dh, mask="auto")
    except Exception:
        c.drawImage(img, ix, iy, width=dw, height=dh)
    return True


def draw_line_elevation(
    c, line: Mapping[str, Any], x: float, y: float, box_w: float, box_h: float, *, project_id: str | None = None, gate_quote_page: bool = False, gate_quote_svg: str = "", gate_quote_vector=None
) -> bool:
    """DESIGN column: uploaded photo, else #livePreview SVG, else schematic.

    Railing / shower / ventilator MUST print the canvas SVG (sanitized +
    pixel-normalized) when it exists. Never a dumbed-down ReportLab drawing
    in that case. Windows keep the existing ReportLab model drawer.
    """
    from WEOS.factory.line_kind import (
        is_gate_cart_line,
        is_louver_cart_line,
        is_pergola_cart_line,
        is_railing_cart_line,
        is_shower_cart_line,
        is_surface_cart_line,
        is_ventilator_cart_line,
    )

    w = float(line.get("width") or 0)
    h = float(line.get("height") or 0)
    try:
        c.setDash()
    except Exception:
        pass

    # A telescopic plan has installation dimensions a reference photo cannot
    # show. Always keep the calculated design and plan on its quote sheet.
    if is_shower_cart_line(line):
        options = line.get("options") or {}
        q = options.get("showerQuote") or {}
        cfg = options.get("shower") or line.get("shower") or {}
        if q.get("showerDesigner") or cfg.get("showerDesigner"):
            try:
                from WEOS.factory.shower_engine import compute_shower, shower_svg

                if not q.get("showerDesigner"):
                    q = compute_shower(cfg)
                svg = shower_svg(cfg, quote=q, for_pdf=True)
                if 'aria-label="Shower quote elevation, plan and side view"' in svg:
                    from WEOS.factory.shower_cad_pdf import draw_shower_cad_board

                    if draw_shower_cad_board(c, svg, x, y, box_w, box_h):
                        return True
                if _draw_canvas_svg(c, svg, x, y, box_w, box_h):
                    return True
            except (KeyError, ValueError, TypeError):
                _log.warning("Shower quote elevation/plan could not be rebuilt", exc_info=True)
        if q.get("partitionConfig") or cfg.get("partitionConfig"):
            try:
                from WEOS.factory.glass_partition_engine import compute_partition, partition_svg
                from WEOS.factory.powder_finishes import colour_structure, line_powder

                if not (q.get("partitionSetup") and q.get("panels")):
                    q = compute_partition(cfg)
                coat = line_powder(line)
                svg = colour_structure(partition_svg(q, rose_gloss=not coat), coat["id"] if coat else None, "shower")
                if _draw_canvas_svg(c, svg, x, y, box_w, box_h):
                    return True
            except (KeyError, ValueError, TypeError):
                _log.warning("Telescopic quote plan could not be rebuilt", exc_info=True)

    photo_raw, _photo_ct = _line_design_photo_bytes(line, project_id=project_id)
    if photo_raw and not (gate_quote_page and _is_skylight_quote(line)):
        try:
            from WEOS.factory.elevation_cache import _resize_png

            png = _png_for_pdf(photo_raw)
            thumb = _resize_png(png, max_px=_PDF_ELEV_MAX_PX) or png
            if is_gate_cart_line(line) and not gate_quote_page:
                from WEOS.factory.gate_fixing_detail import gate_fixing_section_svg

                opts = line.get("options") if isinstance(line.get("options"), Mapping) else {}
                q = opts.get("gateQuote") or line.get("gate") or {}
                track = q.get("track") if isinstance(q, Mapping) else None
                if track:
                    detail_h = box_h * .28
                    if _draw_canvas_svg(c, gate_fixing_section_svg(track), x, y, box_w, detail_h):
                        if _embed_png(c, thumb, x, y + detail_h, box_w, box_h-detail_h):
                            return True
            if _embed_png(c, thumb, x, y, box_w, box_h):
                return True
        except Exception:
            _log.exception("design photo embed failed; falling back to canvas SVG")

    if is_pergola_cart_line(line):
        # Print this tall annotated drawing as vectors to keep centre-span text readable.
        from WEOS.factory.pergola_engine import calculate, draw_pdf

        plan = line.get("pergola")
        if not isinstance(plan, Mapping) or not plan.get("width"):
            plan = calculate(line)
        return draw_pdf(c, plan, x, y, box_w, box_h)

    special = (
        is_railing_cart_line(line)
        or is_shower_cart_line(line)
        or is_ventilator_cart_line(line)
        or is_gate_cart_line(line)
        or is_louver_cart_line(line)
        or is_pergola_cart_line(line)
        or is_surface_cart_line(line)
    )
    if special:
        # Shared-screen plots are authored as native geometry; use the exact
        # same primitives as the preview, independent of optional SVG libraries.
        if is_gate_cart_line(line):
            q=(line.get("options") or {}).get("gateQuote") or line.get("gate") or {}
            if q.get("sharedPrivacyScreen"):
                from WEOS.factory.shared_screen_cad import rl_scenes
                return _embed_rl_drawing(c,rl_scenes(q)[0],x,y,box_w,box_h)
        if gate_quote_vector is not None:
            try:
                if _embed_rl_drawing(c, gate_quote_vector, x, y, box_w, box_h):
                    return True
            except Exception:
                _log.debug("gate quote vector embed skipped", exc_info=True)
        svg = gate_quote_svg or _line_canvas_svg(line, customer_quote=gate_quote_page)
        if svg:
            if is_gate_cart_line(line) and not gate_quote_svg:
                # The legacy caption can contradict actual adjusted gaps.
                import re

                from WEOS.factory.gate_fixing_detail import gate_svg_with_fixing_section

                svg = re.sub(r"<text\b[^>]*>\s*Blades/leaf=[^<]*</text>", "", svg)
                if gate_quote_page:
                    from WEOS.factory.gate_fixing_detail import gate_quote_elevation_svg
                    svg = gate_quote_elevation_svg(svg)
                else:
                    svg = gate_svg_with_fixing_section(svg)
            if _draw_canvas_svg(c, svg, x, y, box_w, box_h):
                return True
            # These native renderers reconstruct the configured special item,
            # not the generic window schematic. Keep the drawing if SVG embed fails.
            if not is_gate_cart_line(line) and _draw_special_reportlab(c, line, x, y, box_w, box_h):
                return True
            _log.warning("canvas SVG present but PDF embed failed")
            return False
        if not (gate_quote_page and _is_skylight_quote(line)) and _draw_special_reportlab(c, line, x, y, box_w, box_h):
            return True
        return False

    from WEOS.factory.powder_finishes import line_powder
    if (coat := line_powder(line)) and coat["apply"] and _draw_canvas_svg(c, _line_canvas_svg(line), x, y, box_w, box_h):
        return True

    try:
        from WEOS.factory.elevation_pdf import draw_line_model_elevation

        if draw_line_model_elevation(c, line, x, y, box_w, box_h):
            return True
    except Exception:
        _log.exception("reportlab model elevation failed")

    layout = line.get("layout") if isinstance(line.get("layout"), Mapping) else {}
    panels = list((layout or {}).get("panels") or [])
    track_count = max(len(panels), 2)
    draw_window_elevation(c, x, y, box_w, box_h, w, h, track_count=track_count)
    return False


def _partition_special_charge_rows(quote, config):
    """Break out amounts already included in the quoted total; never add them again."""
    quoted = float(quote.get("sellingTotal") or 0) > 0
    manual = config.get("manualRatePerUnit") not in (None, "")
    markup = float((quote.get("partitionSetup") or {}).get("markupPercent") or 0)
    factor = 1 if manual else 1 + markup / 100
    qty = int(quote.get("qty") or 1)
    rows = []
    for item in quote.get("items") or []:
        key = str(item.get("key") or "")
        if not key.startswith(("extra_work_", "glass_special_zone_")):
            continue
        amount = item.get("amount")
        if amount is None:
            continue
        package = item.get("chargeBasis") == "package"
        if not amount and not key.startswith("extra_work_"):
            continue
        label = item.get("label") or "Special work"
        if not quoted:
            value = f"{label} · Not priced"
        else:
            amount_per = round(float(amount) * factor, 2)
            billing = "one-time" if package else (f"{_money(amount_per)} × {qty}" if qty > 1 else "per opening")
            total = _money(round(amount_per * (1 if package else qty), 2))
            included = "in manual price" if manual and not package else "in total"
            value = f"{label} · {total} ({billing}; included {included})"
        rows.append(("SPECIAL CHARGE", value))
    return rows


def _gate_customer_pdf_rows(q, line, cfg):
    from WEOS.factory.gate_engine import gate_customer_spec_rows, _role_location_label
    from WEOS.factory.structural_catalogue import get_structural_section

    if q.get("sharedPrivacyScreen"):
        rows = gate_customer_spec_rows(q,line=line,cfg=cfg)
        weight = float((q.get("weight") or {}).get("aluminiumKg") or 0)
        qty = max(float(q.get("qty") or line.get("qty") or 1),1)
        label = (f"Estimated known aluminium profiles: {weight/qty:.2f} kg / unit; excludes base plates, anchors and other hardware"
                 if weight > 0 else "Aluminium profile weight pending verification; assembly weight unknown")
        # Explicit unit weight row prevents the generic gate renderer from
        # misclassifying an incomplete assembly subtotal as actual weight.
        return rows[:1] + [("UNIT WEIGHT",label)] + rows[1:]
    fills = q.get("fillMetas") or []
    mode = q.get("louverSpacingMode") or cfg.get("louverSpacingMode")
    custom = mode == "custom_members" or bool(cfg.get("customMembers"))
    mixed = any(len({slot.get("sectionId") for slot in (fill.get("pattern") or [])
                     if isinstance(slot, Mapping) and slot.get("sectionId")}) > 1 for fill in fills)
    rows = [(k, v) for k, v in gate_customer_spec_rows(q, line=line, cfg=cfg)
            if k in {"", "SIZE", "PANELS", "INFILL"}]
    roof = q.get("skylight")
    if roof:
        from WEOS.factory.iron_skylight_view import skylight_spec_rows, skylight_mount_quote_row

        rows = [(k, v) for k, v in rows if k == "SIZE"]
        frame = roof.get("frameSection") or {}
        if frame.get("faceMm") and frame.get("depthMm"):
            size = f'{frame["faceMm"]:g} face × {frame["depthMm"]:g} depth mm'
            if frame.get("wallMm"):
                size += f', {frame["wallMm"]:g} mm wall'
            rows.append(("OUTER SECTION", f"MS hollow section · {size}"))
        roof_rows = dict(skylight_spec_rows(q))
        for label in ("VERTICAL GRID SECTIONS", "HORIZONTAL GRID SECTIONS", "GLASS"):
            if label in roof_rows:
                rows.append((label, roof_rows[label]))
        import re

        thickness = roof.get("glassThicknessMm")
        if thickness and not re.search(
                rf'(?<![\d.]){re.escape(f"{thickness:g}")}\s*mm\b', roof_rows.get("GLASS", ""), re.I):
            rows.append(("GLASS THICKNESS", f'{roof["glassThicknessMm"]:g} mm'))
        qty = max(float(q.get("qty") or line.get("qty") or 1), 1.)
        glass_area = roof.get("glassAreaSft") or 0
        rows.append(("GLASS AREA", f"{glass_area:.2f} sq ft / opening · {glass_area * qty:.2f} sq ft total"))
        fixing = {"adhesive": "Silicone / tape / adhesive", "mechanical": "Mechanical fitting",
                  "pressure_plate": "Aluminium pressure plate + cover + EPDM"}
        if roof.get("fixing") in fixing:
            rows.append(("GLASS FIXING", fixing[roof["fixing"]]))
        if (row := skylight_mount_quote_row(q)):
            rows.append(row)
    style = q.get("grillStyle") if q.get("fillType") == "grill" else None
    pattern = ("Vertical + horizontal grid" if mode == "cross_grid" else
               "By blade count" if mode == "blade_count_fit" else "Custom spacing" if custom else str(style).replace("_", " ").title()
               if style and style != "straight" else "Mixed profile repeat" if mixed
               else "Even-fit repeat" if mode == "pattern_fit" else "Uniform repeat")
    rows = [(k, " · ".join(bit for bit in v.split(" · ") if not bit.endswith("Sq.Ft."))
             if k == "SIZE" else v) for k, v in rows]
    if not roof:
        rows.append(("PATTERN", pattern))
    if mode == "cross_grid" and not roof:
        grid_gaps = list(dict.fromkeys(
            f"Main {g['mainGapMm']:.2f} mm / Cross {g['crossGapMm']:.2f} mm"
            for fill in fills if (g := fill.get("gridSpacing"))
        ))
        if grid_gaps:
            rows.append(("CLEAR GAP", " · ".join(grid_gaps)))
    elif not custom and not roof:
        gaps = [float(gap["gapMm"]) for fill in fills for gap in (fill.get("layout") or {}).get("gaps") or []
                if gap.get("gapMm") is not None]
        if gaps:
            lo, hi = min(gaps), max(gaps)
            rows.append(("CLEAR GAP", f"{lo:.2f} mm" if lo == hi else f"{lo:.2f}–{hi:.2f} mm"))

    profiles = {}
    brands = {}
    parts = q.get("cuts") or []
    for part in parts:
        if not part.get("pieces"):
            continue
        role = str(part.get("memberRole") or "")
        sid = str(part.get("sectionId") or "")
        if role in ("track_channel", "track_c_channel", "track_round_bar", "track_bar"):
            continue  # Covered in the fixing inset.
        sec = (q.get("fabricationProfiles") or {}).get(sid) or get_structural_section(sid) or {}
        name = str(part.get("sectionName") or sec.get("name") or sid or "Profile")
        material = str(part.get("material") or sec.get("material") or "").replace("_", " ").title()
        if material and material.lower() not in name.lower():
            name += f" · {material}"
        if not sid:
            sid = name
        location = ("OUTER FRAME" if role.startswith("outer_") else "INNER LEAF FRAME"
                    if role.startswith("moving_leaf_") else "INNER INFILL"
                    if role.startswith(("louver_", "grill_")) else _role_location_label(role).upper())
        if roof and location == "INNER INFILL":
            location = "INNER " + str(part.get("axis") or "GRID").upper() + " PROFILE"
        profiles.setdefault(location, {})[sid] = name
        if "steel" in material.lower():
            brand = sec.get("brand") or part.get("brand")
            if brand:
                brands[str(brand)] = None
    if not roof:
        rows.extend((loc, " / ".join(names.values())) for loc, names in profiles.items())
    wt = q.get("weight") or {}
    qty = max(float(q.get("qty") or line.get("qty") or 1), 1.)
    from WEOS.factory.window_weight import format_weight_kg

    total_kg = float(wt.get("totalKg") or 0)
    partial = wt.get("complete") is False or any(p.get("usedKg") is None for p in parts if p.get("pieces"))
    if roof:
        design_weight = roof.get("designWeight") or {}
        per_opening = float(design_weight.get("unitKg") or 0)
        label = "ESTIMATED WEIGHT" if design_weight.get("complete") is True else "KNOWN WEIGHT"
        if not per_opening:
            per_opening = float(wt.get("frameAndGlassKg") or 0) / qty
        if per_opening > 0:
            rows.append((label, f"{per_opening:.2f} kg / opening · {per_opening * qty:.2f} kg total"))
    else:
        rows.append(("UNIT WEIGHT", (
            f"{format_weight_kg(total_kg / qty, partial=partial)} metal"
            f" · {format_weight_kg(total_kg, partial=partial)} total"
            if total_kg > 0 else "Metal weight not available"
        )))
        material = [f"{label} {float(wt[key]) / qty:.2f} kg / unit" for key, label in
                    (("ironKg", "MS"), ("aluminiumKg", "Aluminium")) if wt.get(key)]
        if material:
            rows.append(("MATERIAL WEIGHT", " · ".join(material)))

    if roof:
        rows.append(("DESIGN NOTE", "Verify overhead glazing, support, drainage and hardware before fabrication."))

    from WEOS.factory.gate_engine import gate_coating_disabled
    from WEOS.factory.powder_finishes import powder_finish

    coating = q.get("coating") or {}
    finish = coating.get("finish") or cfg.get("coatingFinish") or cfg.get("finish") or line.get("colour")
    coat_included = cfg.get("coatingIncluded")
    if (finish and str(finish).lower() != "none" and coating.get("enabled") is not False
            and not gate_coating_disabled(cfg) and coat_included is not False):
        swatch = powder_finish(finish)
        description = (f"{swatch['shadeLabel']} · {swatch['finish']}" if swatch else
                       coating.get("label") or cfg.get("finishLabel") or str(finish).replace("_", " "))
        rows.append(("COATING INCLUDED", description))
    brand = (cfg.get("msBrand") or (roof or {}).get("msBrand") or q.get("msBrand") or line.get("msBrand")
             or ("APL Apollo / Tata" if roof else ", ".join(brands)))
    if brand:
        rows.append(("MS BRAND", str(brand)))
    hardware = {}
    for item in q.get("hardware") or []:
        if item.get("isPackage"):
            continue
        name = item.get("name") or item.get("catalogueId")
        if name:
            brand = str(item.get("brand") or "").strip()
            hardware[f"{name} ({brand})" if brand else str(name)] = None
    if not hardware:
        for item in q.get("hardware") or []:
            for name in item.get("includes") or []:
                hardware[str(name).replace("_", " ").capitalize()] = None
    if hardware:
        rows.append(("HARDWARE", " · ".join(hardware)))
    primer = str(cfg.get("primerType") or q.get("primerType") or line.get("primerType") or "").lower()
    if primer in {"red_oxide", "yellow_primer"}:
        rows.append(("PRIMER INCLUDED", {"red_oxide": "Red oxide", "yellow_primer": "Yellow primer"}[primer]))
    scope = cfg.get("quoteScope") or q.get("quoteScope") or line.get("quoteScope")
    if scope == "supply_only" or cfg.get("supplyOnly") is True or line.get("supplyOnly") is True:
        rows.append(("SCOPE", "Supply only · Installation not included"))
    elif scope == "supply_install" or cfg.get("installationIncluded") is True:
        rows.append(("SCOPE", "Supply and installation included"))
    return rows


def _gate_quote_track(line):
    options = line.get("options") or {}
    return ((line.get("gate") or {}).get("track") or (options.get("gateQuote") or {}).get("track"))


def _draw_gate_quote_inset(c, track, x, y, width, set_font):
    from WEOS.factory.gate_fixing_detail import gate_fixing_section_svg, normalized_track_detail

    track = normalized_track_detail(track)
    label = track.get("channelLabel") or "Track channel"
    depth, face, dia, wall = (float(track.get(k) or 0) for k in
                              ("channelDepthMm", "channelFaceMm", "barDiaMm", "channelThicknessMm"))
    svg = gate_fixing_section_svg(track, dimension_keys=True)
    # Compact keyed diagram, with readable dimensions in the adjacent legend.
    svg = svg.replace('viewBox="0 0 820 236"', 'viewBox="48 30 240 192"')
    svg = svg.replace('width="820" height="236"', 'width="240" height="192"')
    c.setFillColorRGB(.96, .97, .97)
    c.setStrokeColorRGB(.73, .79, .77)
    c.roundRect(x, y, width, 150, 5, fill=1, stroke=1)
    set_font(c, 9, bold=True)
    c.setFillColorRGB(.08, .22, .18)
    c.drawString(x + 8, y + 136, "Track fixing section")
    from WEOS.factory.image_engine import svg_to_rl_drawing
    from WEOS.factory.tenant_catalogue import calculation_snapshot

    diag = calculation_snapshot(("quote_fixing_vector", svg), lambda: svg_to_rl_drawing(svg))
    try:
        drawn = diag is not None and _embed_rl_drawing(c, diag, x + 17, y + 55, width - 34, 76)
    except Exception:
        drawn = False
    if not drawn:
        _draw_canvas_svg(c, svg, x + 17, y + 55, width - 34, 76)
    set_font(c, 7.3)
    c.setFillColorRGB(.11, .19, .17)
    lines = [f"1  Ø{dia:g} mm round rail above floor",
             f"2  {label} {depth:g} × {face:g} mm recessed" + (f" · t {wall:g} mm" if wall else ""),
             "3  20 mm floor stone flush with channel",
             "4  Concrete beam shown: min. 12 × 12 in",
             "Verify beam and reinforcement for vehicle loads."]
    for i, value in enumerate(lines):
        c.drawString(x + 8, y + 46 - i * 9, value)


def _spec_rows(line: Mapping[str, Any], *, audience: str = "customer") -> list[tuple[str, str]]:
    from WEOS.factory.powder_finishes import line_powder

    rows = _base_spec_rows(line, audience=audience)
    coat = line_powder(line)
    from WEOS.factory.line_kind import is_gate_cart_line

    if coat and not is_gate_cart_line(line):
        rows = [row for row in rows if row[0] not in ("COLOUR", "FINISH", "POWDER COAT", "PROFILE FINISH")]
        rows[1:1] = [("PROFILE COLOUR", coat["shadeLabel"]), ("FINISH", coat["finish"])]
    return rows


def _base_spec_rows(line: Mapping[str, Any], *, audience: str = "customer") -> list[tuple[str, str]]:
    """Structured SPECIFICATIONS rows: (LABEL, value) for tabular PDF layout.

    Labels are uppercase without trailing colon. Empty label = full-width title line.
    ``audience``: customer (no BOM / purchase rates) or factory (full BOM + rates).
    Applies to windows, doors, railings, louvers, and other product lines.
    """
    factory = str(audience or "customer").lower() == "factory"
    opts = line.get("options") or {}
    layout = line.get("layout") if isinstance(line.get("layout"), Mapping) else {}
    w = float((layout or {}).get("widthMm") or line.get("width") or 0)
    h = float((layout or {}).get("heightMm") or line.get("height") or 0)
    weight = (line.get("weight") or {}).get("totalKg")
    section = line.get("sectionSpecs") or {}
    if not section and line.get("sectionSeries"):
        try:
            from WEOS.factory.section_catalogue import specs_summary_for_series

            section = specs_summary_for_series(str(line.get("sectionSeries")))
        except Exception:
            section = {}

    rows: list[tuple[str, str]] = []

    def add(label: str, value: Any) -> None:
        v = str(value or "").strip()
        if not v:
            return
        rows.append((str(label or "").strip().upper(), v))

    # ── Railing lines: product → bottom → handrail → glass → hardware → qty → amount
    from WEOS.factory.line_kind import is_railing_cart_line
    from WEOS.factory.railing_pdf import railing_cfg_and_quote

    if is_railing_cart_line(line):
        rail_cfg, q = railing_cfg_and_quote(line)
        shape = q.get("shape") or (rail_cfg or {}).get("shape") or "straight"
        color_mode = (rail_cfg or {}).get("colorMode") or "global"
        sys_color = (rail_cfg or {}).get("systemColor") or q.get("systemColor") or ""
        from WEOS.factory.railing_engine import format_railing_description

        title = format_railing_description(q, rail_cfg)
        try:
            from WEOS.factory.railing_engine import infer_railing_mount, railing_mount_label

            mount = q.get("mountType") or infer_railing_mount(
                bottom_kind=str(q.get("bottomKind") or (rail_cfg or {}).get("bottomKind") or ""),
                shape=str(shape),
                stair_bottom_type=str(q.get("stairBottomType") or (rail_cfg or {}).get("stairBottomType") or ""),
                stair_mount_type=str(q.get("stairMountType") or (rail_cfg or {}).get("stairMountType") or ""),
                mount_explicit=bool((rail_cfg or {}).get("mountExplicit") or (rail_cfg or {}).get("mountTypeLocked")),
                explicit_mount=str((rail_cfg or {}).get("mountType") or q.get("mountType") or ""),
            )
            mount_lbl = q.get("mountLabel") or railing_mount_label(mount)
        except Exception:
            mount = q.get("mountType") or (rail_cfg or {}).get("mountType") or "top_mount"
            mount_lbl = str(q.get("mountLabel") or str(mount).replace("_", " ").upper())
        add("", title)
        add("TYPE", f"{shape} · {mount_lbl}")
        add("MOUNT", mount_lbl)
        add("SIZE", f"{_mm(q.get('lengthMm') or w)} × {_mm(q.get('heightMm') or h)} mm")
        gh = q.get("glassHeightMm") or q.get("heightMm") or h
        add("GLASS HEIGHT", f"{_mm(gh)} mm")

        bom = list(q.get("bomDetails") or q.get("items") or [])
        def _bom(key: str) -> Mapping[str, Any] | None:
            for it in bom:
                if isinstance(it, Mapping) and str(it.get("key") or "") == key:
                    return it
            return None

        bottom_kind = str(q.get("bottomKind") or (rail_cfg or {}).get("bottomKind") or "").lower()
        if shape == "staircase":
            sbt = q.get("stairBottomType") or (rail_cfg or {}).get("stairBottomType") or "block"
            bottom_kind = "ss_pillar" if str(sbt).lower() in ("topiller", "ss", "ss_pillar") else "block"
        kind_label = {
            "continuous": "Continuous rail",
            "block": "Aluminium block",
            "ss_pillar": "SS pillars",
            "studs": "SS studs",
        }.get(bottom_kind, bottom_kind.replace("_", " ").title() or "Bottom")
        b_item = _bom("bottomRail") or _bom("blocks") or _bom("studs")
        b_bits = [kind_label]
        if sys_color:
            b_bits.append(f"color {sys_color}")
        elif b_item and b_item.get("color"):
            b_bits.append(f"color {b_item.get('color')}")
        br_size = (
            (b_item or {}).get("sizeMm")
            or q.get("bottomSize")
            or (rail_cfg or {}).get("bottomSize")
        )
        if br_size:
            b_bits.append(f"size {br_size}")
        if b_item:
            b_bits.append(f"qty {b_item.get('qty')} {b_item.get('unit') or ''}".strip())
            if b_item.get("lengthMm"):
                b_bits.append(f"{_mm(b_item.get('lengthMm'))} mm")
            elif bottom_kind == "continuous" and (q.get("runLengthMm") or q.get("lengthMm")):
                b_bits.append(f"{_mm(q.get('runLengthMm') or q.get('lengthMm'))} mm")
        elif q.get("lengthRft"):
            b_bits.append(f"len {q.get('lengthRft')} rft")
        b_bits.append(mount_lbl)
        add("BOTTOM", " · ".join(str(x) for x in b_bits if x))

        pillar_sz = (
            (rail_cfg or {}).get("bottomSize")
            or (rail_cfg or {}).get("pillarSize")
            or q.get("bottomSize")
            or q.get("studSizeMm")
            or (b_item or {}).get("sizeMm")
        )
        if pillar_sz and bottom_kind not in ("continuous", "rail", ""):
            add("PILLAR", f"{pillar_sz}" + (f" · {kind_label}" if kind_label else ""))

        supports = q.get("glassSupports") or []
        if supports:
            add(
                "SUPPORTS",
                " · ".join(
                    f"{s.get('glass')}: {s.get('count')} {s.get('kind')}"
                    + (f" ({s.get('where')})" if s.get("where") else "")
                    for s in supports
                    if isinstance(s, Mapping)
                ),
            )
        elif q.get("panelCount") and (q.get("studsPerGlass") or (rail_cfg or {}).get("blocksPerGlass")):
            n_g = int(q.get("panelCount") or 0)
            per = int(q.get("studsPerGlass") or (rail_cfg or {}).get("blocksPerGlass") or 0)
            if n_g and per:
                kind_s = "studs" if bottom_kind == "studs" or (q.get("stairStuds") or 0) else "supports"
                add("SUPPORTS", " · ".join(f"G{i + 1}: {per} {kind_s}" for i in range(n_g)))

        if q.get("handrail") or (rail_cfg or {}).get("handrail") or _bom("handrail"):
            hr = _bom("handrail") or {}
            hr_size = str((rail_cfg or {}).get("handrailSize") or q.get("handrailSize") or hr.get("sizeMm") or "Handrail")
            hr_len_rft = hr.get("qty") or q.get("lengthRft") or q.get("widthUnit") or 0
            hr_unit = hr.get("unit") or q.get("saleUnit") or "rft"
            try:
                hr_mm = round(float(hr_len_rft) * 304.8, 0) if str(hr_unit).lower() in ("rft", "ft") else None
            except (TypeError, ValueError):
                hr_mm = None
            hr_bits = [hr_size]
            if hr.get("color") or sys_color:
                hr_bits.append(f"color {hr.get('color') or sys_color}")
            hr_bits.append(f"{hr_len_rft} {hr_unit}")
            hr_len_mm = hr.get("lengthMm") or q.get("runLengthMm") or hr_mm or q.get("lengthMm")
            if hr_len_mm:
                hr_bits.append(f"{_mm(hr_len_mm)} mm")
            bar_ft = q.get("handrailBarLengthFt") or (rail_cfg or {}).get("handrailBarLengthFt")
            if bar_ft:
                try:
                    hr_bits.append(f"bar {float(bar_ft):g} ft")
                except (TypeError, ValueError):
                    hr_bits.append(f"bar {bar_ft} ft")
            add("HANDRAIL", " · ".join(str(x) for x in hr_bits if x))

        thk = q.get("glassThicknessMm") or (rail_cfg or {}).get("glassThicknessMm")
        from WEOS.factory.quote_item_snapshot import get_glass_snapshot, glass_display_label

        rail_glass = get_glass_snapshot(line)
        glass_val = glass_display_label(rail_glass) if rail_glass else ""
        if not glass_val:
            gtype = (rail_cfg or {}).get("glassType") or q.get("glassType") or ""
            gcol = (rail_cfg or {}).get("glassColour") or q.get("glassColour") or ""
            from WEOS.factory.quote_item_snapshot import build_glass_snapshot

            rebuilt = build_glass_snapshot(line, railing=True)
            glass_val = glass_display_label(rebuilt)
            if not glass_val:
                if thk in (None, ""):
                    thk = 12
                glass_bits = [f"{float(thk):g} mm"]
                if gtype and "lam" not in str(gtype).lower():
                    glass_bits.append(str(gtype))
                if gcol and str(gcol).lower() not in str(gtype).lower():
                    glass_bits.append(str(gcol))
                glass_val = " · ".join(str(b) for b in glass_bits if b) or "—"
        # Never prepend a rounded mm ("12 mm · 5+1.52+5") onto a laminated label.
        if q.get("panelCount"):
            glass_val += f" · {q.get('panelCount')} glass"
        net_sft = q.get("netGlassAreaSqFt") or q.get("glassAreaSqft") or 0
        glass_val += f" · net {net_sft} sft"
        if factory:
            glass_val += (
                f" · purchased {q.get('purchasedGlassAreaSqFt') or 0} sft"
                f" · wastage {q.get('wastagePercent') or 0}%"
            )
        add("GLASS", glass_val)

        hw_brand = q.get("hardwareBrand") or (rail_cfg or {}).get("hardwareBrand") or ""
        hw_bits = []
        if hw_brand:
            hw_bits.append(str(hw_brand))
        br = _bom("bottomRail") or {}
        hr = _bom("handrail") or {}
        gl = _bom("glass") or {}
        mb = _bom("modularBend") or {}
        b180 = _bom("connector180") or {}
        cap = _bom("endCap") or {}
        def _qty(row, fallback=0):
            if row.get("qty") not in (None, ""):
                return row.get("qty")
            return fallback
        hw_bits.append(f"Bottom {_qty(br, q.get('lengthRft') or 0)} {br.get('unit') or 'rft'}")
        hw_bits.append(f"Handrails {_qty(hr, q.get('lengthRft') or 0)} {hr.get('unit') or 'rft'}")
        hw_bits.append(f"Glass {q.get('panelCount') or 0}")
        hw_bits.append(f"Modular band {_qty(mb, q.get('bendCount') or q.get('connector90Count') or 0)}")
        hw_bits.append(f"180° band {_qty(b180, q.get('connector180Count') or 0)}")
        hw_bits.append(f"End cap {_qty(cap, q.get('endCapCount') or 0)}")
        if q.get("anchorCount"):
            hw_bits.append(f"anchors {q.get('anchorCount') or 0}")
        asp = q.get("anchorSpacingFt") or (rail_cfg or {}).get("anchorSpacingFt")
        if asp and (bottom_kind in ("continuous", "rail") or q.get("continuousRail")):
            try:
                hw_bits.append(f"every {float(asp):g} ft")
            except (TypeError, ValueError):
                hw_bits.append(f"every {asp} ft")
        epdm_h = _bom("epdmHandrail") or {}
        epdm_b = _bom("epdmBottom") or {}
        epdm_hr_q = epdm_h.get("qty") or q.get("epdmHandrailRft")
        epdm_br_q = epdm_b.get("qty") or q.get("epdmBottomRft")
        if epdm_hr_q:
            hw_bits.append(f"EPDM handrail {epdm_hr_q} rft")
        if epdm_br_q:
            hw_bits.append(f"EPDM bottom {epdm_br_q} rft")
        if q.get("wallConnectors"):
            hw_bits.append(f"wall connectors {q.get('wallConnectors')}")
        add("HARDWARE", " · ".join(hw_bits) or "—")
        ov = q.get("beamOverlapMm") or (rail_cfg or {}).get("beamOverlapMm")
        if ov:
            add("OVERLAP", f"{ov:g} mm over beam / slab")

        sale_u = str(q.get("saleUnit") or line.get("saleUnit") or "rft").upper()
        add(
            "QTY",
            f"Area {q.get('netGlassAreaSqFt') or q.get('glassAreaSqft') or 0} sft"
            f" · {sale_u} {q.get('widthUnit') or q.get('lengthRft') or q.get('lengthRmt') or 0}"
            f" · qty {line.get('qty') or 1}",
        )
        rate = q.get("sellingPerUnit") or line.get("sellingRate") or 0
        amt = q.get("sellingTotal") or line.get("commercialTotal") or (line.get("selling") or {}).get("sellingAmount")
        add("AMOUNT", f"{rate} / {sale_u} → {amt}")
        add("COLOUR", f"{sys_color or 'per-part'} ({color_mode})")

        sg = q.get("stairGeometry") if isinstance(q.get("stairGeometry"), Mapping) else {}
        if shape == "staircase" or sg:
            add(
                "STAIRS",
                f"{sg.get('steps') or (rail_cfg or {}).get('stairSteps') or '—'} steps"
                f" · riser {sg.get('riserMm') or (rail_cfg or {}).get('stairRiseMm') or '—'} mm"
                f" · tread {sg.get('treadMm') or (rail_cfg or {}).get('stairRunMm') or '—'} mm"
                f" · floor {sg.get('floorHeightMm') or (rail_cfg or {}).get('floorHeightMm') or '—'} mm"
                f" · {sg.get('flightCount') or len(q.get('runs') or []) or 1} floor(s)",
            )
            for run in (q.get("runs") or sg.get("flights") or []):
                if not isinstance(run, Mapping):
                    continue
                method = str(run.get("sizeMethod") or "")
                turn = str(run.get("turn") or "none")
                bits = [
                    str(run.get("label") or f"Floor {(run.get('index') or 0) + 1}"),
                    method,
                    f"H {run.get('floorHeightMm') or '—'} mm",
                    f"run {run.get('horizontalMm') or '—'} mm",
                    f"slope {run.get('slopeLengthMm') or run.get('lengthMm') or '—'} mm",
                    f"{run.get('panels') or 0} glass",
                ]
                if turn not in ("none", "", "end"):
                    bits.append(f"{int(round(float(run.get('turnDeg') or 180)))}° {turn}")
                add("FLOOR", " · ".join(str(b) for b in bits if b))
            if sg.get("riseMismatch"):
                add("NOTE", str(sg.get("riseMismatchMessage") or "Rise mismatch vs floor height"))
        runs_n = q.get("runs") if isinstance(q.get("runs"), list) else []
        if shape != "staircase" and len(runs_n) > 1:
            for run in runs_n:
                if not isinstance(run, Mapping):
                    continue
                turn = str(run.get("turn") or "none")
                bits = [
                    str(run.get("label") or "Span"),
                    f"{run.get('lengthMm') or 0} mm",
                    f"{run.get('panels') or 0} glass",
                ]
                if turn not in ("none", "", "end"):
                    bits.append(f"{int(round(float(run.get('turnDeg') or 90)))}° {turn}")
                add("SPAN", " · ".join(str(b) for b in bits))
        if factory:
            for it in bom[:12]:
                if not isinstance(it, Mapping):
                    continue
                bits = [
                    str(it.get("item") or it.get("label") or it.get("key") or "Item"),
                    f"{it.get('qty')} {it.get('unit')}",
                ]
                if it.get("sizeMm"):
                    bits.append(f"size {it['sizeMm']}")
                if it.get("color"):
                    bits.append(f"color {it['color']}")
                if it.get("grade"):
                    bits.append(f"grade {it['grade']}")
                if it.get("mountType"):
                    bits.append(str(it["mountType"]))
                bits.append(f"@ {it.get('rate')} = {it.get('amount')}")
                add("BOM", " · ".join(bits))
        return rows

    from WEOS.factory.line_kind import is_shower_cart_line, is_ventilator_cart_line
    if is_ventilator_cart_line(line):
        opts_v = line.get("options") if isinstance(line.get("options"), Mapping) else {}
        cfg_v = opts_v.get("ventilator") if isinstance(opts_v, Mapping) else None
        cfg_v = dict(cfg_v) if isinstance(cfg_v, Mapping) else {}
        qv = opts_v.get("ventilatorQuote") if isinstance(opts_v, Mapping) else None
        if not isinstance(qv, Mapping):
            qv = line.get("ventilator") if isinstance(line.get("ventilator"), Mapping) else {}
        if (not qv or not qv.get("widthMm")) and cfg_v:
            try:
                from WEOS.factory.ventilator_engine import compute_ventilator, ensure_ventilator_dims

                qv = compute_ventilator(ensure_ventilator_dims(cfg_v, width=w or None, height=h or None))
            except Exception:
                qv = qv if isinstance(qv, Mapping) else {}
        from WEOS.factory.ventilator_engine import format_ventilator_description

        add("", format_ventilator_description(qv, cfg_v))
        add("TYPE", "Bathroom ventilator"
            + (f" · {qv.get('mode')}" if qv.get("mode") else ""))
        add("SIZE", f"{_mm(qv.get('widthMm') or w)} × {_mm(qv.get('heightMm') or h)} mm")
        add("PROFILE", f"outer {qv.get('outerProfile') or '25×40'}"
            + (f" · sash {qv.get('sashProfile')}" if qv.get('remainFill') == 'top_hung' or qv.get('mode') == 'split' else "")
            + (f" · mullion {qv.get('mullionProfile')}" if qv.get("mode") == "split" else ""))
        add("GLASS", qv.get("glassLabel") or f"{qv.get('glassThicknessMm') or 5} mm {qv.get('glassColour') or 'frosted'}")
        add("COLOUR", str(qv.get("colour") or line.get("colour") or "").replace("_", " "))
        layout_bits = []
        if qv.get("mode") == "full_cutout":
            layout_bits.append(f"full glass · fan cut-out Ø{_mm(qv.get('fanDiameterMm') or 200)} mm")
        else:
            layout_bits.append(f"{qv.get('louversSide') or 'left'} {(qv.get('louversFill') or 'glass').replace('_', ' ')}")
            layout_bits.append(f"remain {(qv.get('remainFill') or 'top_hung').replace('_', ' ')}")
            if qv.get("exhaust"):
                layout_bits.append(f"exhaust Ø{_mm(qv.get('fanDiameterMm') or 200)} mm · {qv.get('exhaustSide') or 'center'}")
        add("LAYOUT", " · ".join(layout_bits))
        hw_v = []
        if qv.get("hardwareBrand"):
            hw_v.append(str(qv.get("hardwareBrand")))
        if qv.get("hardwareOrigin"):
            hw_v.append(str(qv.get("hardwareOrigin")))
        if qv.get("handle"):
            hw_v.append(f"handle {qv.get('handleName') or 'D-type'} (bottom)")
        if qv.get("hingeCount"):
            hw_v.append(f"{qv.get('hingeType') or 'casement'} ×{qv.get('hingeCount')} (top)")
        if hw_v:
            add("HARDWARE", " · ".join(hw_v))
        add("SIDE", str(qv.get("louversSide") or qv.get("exhaustSide") or "—"))
        add("AREA", f"{qv.get('areaSqft') or 0} Sq.Ft.")
        if factory:
            for it in qv.get("items") or []:
                if not isinstance(it, Mapping):
                    continue
                add("BOM", f"{it.get('label') or it.get('key')} · {it.get('qty')} {it.get('unit')} @ {it.get('rate')} = {it.get('amount')}")
        return rows

    if is_shower_cart_line(line):
        opts_s = line.get("options") if isinstance(line.get("options"), Mapping) else {}
        cfg_s = opts_s.get("shower") if isinstance(opts_s, Mapping) else None
        cfg_s = dict(cfg_s) if isinstance(cfg_s, Mapping) else {}
        q = opts_s.get("showerQuote") if isinstance(opts_s, Mapping) else None
        if not isinstance(q, Mapping):
            q = line.get("shower") if isinstance(line.get("shower"), Mapping) else {}
        if (not q or not q.get("panels")) and cfg_s:
            try:
                from WEOS.factory.shower_engine import compute_shower, ensure_shower_dims

                q = compute_shower(ensure_shower_dims(cfg_s, width=w or None, height=h or None))
            except Exception:
                q = q if isinstance(q, Mapping) else {}
        from WEOS.factory.shower_engine import format_shower_description

        if cfg_s.get("partitionConfig") and not q.get("fixingDepthMm"):
            try:
                from WEOS.factory.glass_partition_engine import compute_partition

                q = compute_partition({**cfg_s, "widthMm": w or cfg_s.get("widthMm"),
                                       "heightMm": h or cfg_s.get("heightMm")})
            except (ValueError, TypeError, KeyError):
                pass
        if q.get("partitionConfig"):
            add("SYSTEM", f"16×45 Telescopic {q['partitionConfig']}")
            add("OPENING", f"{_mm(q.get('widthMm') or w)} × {_mm(q.get('heightMm') or h)} mm")
            add("PANELS", f"{len(q.get('panels') or [])} panels · {sum(p.get('role') == 'fixed' for p in q.get('panels') or [])} fixed / {sum(p.get('role') == 'sliding' for p in q.get('panels') or [])} sliding")
            if q.get("customLayout"):
                glass_zones = {}
                for pane in q.get("glassCuts") or []:
                    name = pane.get("name")
                    if pane.get("specialWork"):
                        name = f"{name} + {pane['specialWork']}"
                    glass_zones.setdefault(name,[]).append(f"{pane['panel']}/{pane['zone']}")
                for glass_name, zones in glass_zones.items():
                    add("GLASS", f"{glass_name}: {', '.join(zones)}" if factory else glass_name)
            else:
                add("GLASS", q.get("glassLabel"))
            if factory and q.get("customLayoutChecks"):
                add("FABRICATION", "Confirm custom templates and divider joints before production.")
            for label, value in _partition_special_charge_rows(q, cfg_s):
                add(label, value)
            add("FINISH", str(q.get("colour") or "").replace("_", " ").title())
            if q.get("fixingDepthMm"):
                add("TOP FIXING", f"{q['trackCount']} full-width tracks · {_mm(q['fixingDepthMm'])} mm clear depth")
                note = q.get("fixingNote")
                if q.get("fixingNoteVersion") != 2:
                    from WEOS.factory.glass_partition_engine import partition_fixing_requirements

                    weight = (q.get("windowUnitWeight") or line.get("windowUnitWeight") or {}).get("totalKg")
                    if weight is not None:
                        weight = float(weight)
                    _, note = partition_fixing_requirements(q["partitionConfig"], weight)
                add("SITE REQUIREMENT", note)
            return rows
        if q.get("showerDesigner"):
            geometry = q.get("geometrySettings") or {}
            runs = q.get("showerRuns") or []
            add("SYSTEM", f"{q.get('shape','straight')} · {q.get('frameKind')} · {q.get('operation')}")
            add("SIZE", f"{_mm(q.get('widthMm') or w)} × {_mm(q.get('heightMm') or h)} mm")
            if q.get("halfWall"):
                add("HALF WALL", f"{geometry.get('half_wall_side','left').title()} · {_mm(geometry.get('half_wall_width_mm'))} × {_mm(geometry.get('half_wall_height_mm'))} mm · existing wall excluded")
            if q.get("shape") == "L" and not runs:
                add("SIDE RETURN", f"{geometry.get('return_side','left').title()} · {_mm(q.get('depthMm'))} mm")
            if q.get("operation")=="folding":
                jambs=q.get("foldingJambs") or []
                add("FRAME", "Top track · "+("vertical jambs: "+", ".join(jambs) if jambs else "no vertical jambs"))
                add("FOLD", f"{q.get('foldingLeafCount',2)} leaves · stack {q.get('foldingStackSide') or 'right'} · folds {geometry.get('swing','out')}")
                add("SITE REQUIREMENT", "Confirm structural backing and clearance for the selected folding hardware before fabrication.")
            elif not runs:
                frame_text = "Outer frame on top, left and right" if q.get("outerChokhat") else "No outer frame"
                if q.get("outerChokhat") and q.get("halfWall"):
                    frame_text += " · glazing-side jamb stops at the wall top"
                if q.get("meetingChokhat"):
                    frame_text += " · separate jamb between fixed panel and door"
                add("FRAME", frame_text)
                if leaf:=q.get("hingedLeaf"):
                    note = f'{leaf["bottom_gap_mm"]:g} mm below door'
                    if leaf["side_inset_mm"]:
                        note += " · 16 mm chokhat face / 10 mm visible door frame / 6 mm overlap"
                    add("DOOR DETAIL", note)
            add("PROFILE FINISH", str(q.get("colour") or "").replace("_", " ").title())
            add("GLASS", q.get("glassLabel"))
            add("AREA", f"{float(q.get('areaSqft') or 0):.2f} sq ft / set")
            if q.get("panels"):
                role = {"fix": "Fixed", "sliding": "Sliding", "openable": "Hinged", "folding":"Folding"}
                def shower_bay(p):
                    name = role.get(p.get("role"), "Panel")
                    detail = f"{name} {_mm(p.get('widthMm'))} × {_mm(p.get('heightMm'))} mm"
                    if p.get("sillMm"):
                        detail += f" at {_mm(p['sillMm'])} mm above floor"
                    if p.get("glassOverlapMm"):
                        detail += f" (+{p['glassOverlapMm']:g} mm glass overlap)"
                    return detail

                if runs:
                    for index, run in enumerate(runs):
                        label = f"SIDE {'AB'[index]}"
                        entries = [f"{_mm(run.get('widthMm'))} mm total"]
                        panels = run.get("panels") or []
                        entries.extend(shower_bay(p) for p in panels)
                        if run.get("wallHeightMm") and run.get("wallWidthMm"):
                            entries.append(f"existing wall {_mm(run['wallWidthMm'])} × {_mm(run['wallHeightMm'])} mm")
                        if run.get("trackLengthMm"):
                            count = run.get("trackCount", 1)
                            entries.append(f"track {_mm(run['trackLengthMm'])} mm" if count == 1
                                           else f"{count} track lanes × {_mm(run['trackLengthMm'])} mm")
                        if run.get("trackExtensionMm"):
                            entries.append(f"incl. {_mm(run['trackExtensionMm'])} mm extension")
                        if run.get("outerChokhat"):
                            entries.append("outer frame: " + ", ".join(
                                str(m["role"]).lower() for m in run.get("outerFrameMembers", [])))
                        add(label, " · ".join(entries))
                else:
                    add("PANEL BAYS", " · ".join(
                        ("Return: " if p.get("wall") != "front" else "") + shower_bay(p)
                        for p in q["panels"]))
            add("SUPPLY SCOPE", "Supply + installation" if q.get("includeInstallation") else "Supply only")
            items = [i for i in (q.get("items") or []) if isinstance(i, Mapping)]
            by_key = {str(i.get("key")): i for i in items}
            def origin(value):
                return str(value).title() if str(value or "").lower() in ("indian","imported") else None
            sections = []
            for key, name, value in (
                ("vertical", "Vertical" if "horizontalSliding" in by_key else "Vertical / horizontal", q.get("verticalProfile")),
                ("horizontalSliding","Sliding / fold horizontal",q.get("horizontalProfile")),
                ("chokhat","Outer Door Frame (Profile Chokhat)" if q.get("operation")!="fixed" else
                 "Outer Frame (Profile Chokhat)",q.get("chokhat")),
                ("track","Top track",None), ("coverPlate","Track cover",None),
            ):
                if key in by_key:
                    sections.append(f"{name}: {value}" if value else name)
            if sections:
                selected = origin(q.get("profileOrigin") or cfg_s.get("profileOrigin"))
                add("ALUMINIUM SECTIONS"," · ".join(([selected] if selected else [])+sections))
            glass_origin=origin(q.get("glassOrigin") or cfg_s.get("glassOrigin"))
            if glass_origin:
                add("GLASS ORIGIN",glass_origin)
            hardware_identity = [str(v) for v in (
                q.get("hardwareBrand") or cfg_s.get("hardwareBrand"),
                origin(q.get("hardwareOrigin") or cfg_s.get("hardwareOrigin"))
            ) if v]
            if hardware_identity:
                add("HARDWARE SOURCE"," · ".join(hardware_identity))
            physical_extra = ("lock","doorCloser","floorSpring","softClose")
            def part(i):
                unit = "pc" if i.get("unit")=="door" and i.get("key") in physical_extra else i.get("unit")
                return f"{i.get('label') or i.get('key')}: {float(i.get('qty') or 0):g} {unit or 'pc'}"
            hinge = by_key.get("hinge")
            if hinge:
                add("HINGES",part(hinge) + " per set")
            normal = [i for i in items if i.get("hardware") and i.get("key") not in (*physical_extra,"hinge")
                      and not str(i.get("key")).startswith("custom")]
            if normal:
                add("HARDWARE"," · ".join(part(i) for i in normal))
            handle_type=str(q.get("handleType") or "").lower()
            if "handle" in by_key and (handle_type=="towel" or
                    (handle_type not in ("pull","concealed","integrated") and "towel" in str(q.get("handleName") or "").lower())):
                add("HANDLE DETAIL","L-shape: 350 mm outside rail, 200 mm inside grip; junction approx. 1,000 mm above door bottom")
            if q.get("integratedHandleProfile"):
                add("HANDLE",f"{q.get('handleName')} · Vertical profile: {q['integratedHandleProfile']}")
                add("WHEELS",q.get("hiddenWheelName") or "Concealed wheels")
            if q.get("operation") in ("sliding","folding"):
                mode=q.get("softCloseMode") or cfg_s.get("softCloseMode") or "standard"
                add("CLOSING",{"included":"Soft-close (part of selected kit)","addon":"Soft-close (separate fitting)"}.get(mode,"Normal closing"))
            if q.get("openableCount"):
                add("DOOR CLOSER",part(by_key["doorCloser"]) if "doorCloser" in by_key else (
                    f"No separate closer · {part(by_key['floorSpring'])}" if "floorSpring" in by_key else "Not included"))
            if q.get("doorCount"):
                add("LOCK",part(by_key["lock"]) if "lock" in by_key else "Not included")
            extensions = [i for i in items if str(i.get("key")).startswith("custom") or
                          i.get("key") in ("glassTreatment",*physical_extra)]
            if extensions:
                from WEOS.factory.special_commercial import special_commercial
                base = float(q.get("costTotal") or 0)
                commercial = line.get("commercial") or q.get("commercial") or special_commercial(q,cfg_s,"shower")
                sell = commercial.get("sellingAmount")
                # Show included customer-price components only when priced by
                # markup. A single manual sale price has no true per-part breakout.
                factor = (float(sell)/base if sell is not None and base>0 and
                          commercial.get("inputRate") is None and commercial.get("costComplete") else None)
                qty = float(commercial.get("qty") or q.get("qty") or 1)
                add("EXTRAS" if factor is None else "INCLUDED IN QUOTED AMOUNT",
                    " · ".join(part(i) + (f" · {_money(float(i['amount'])*qty*factor)}"
                        if factor is not None and i.get("amount") is not None else "") for i in extensions
                        if factor is not None or i.get("key") not in ("lock","doorCloser","floorSpring")))
            return rows
        add("", format_shower_description(q, cfg_s))
        add("TYPE", f"{q.get('shape') or 'straight'} · {q.get('operation') or 'sliding'}"
            + (f" · 1+1 slide {(q.get('slidingSide') or 'right')}" if q.get("operation") == "sliding" else ""))
        add("SIZE", f"{_mm(q.get('widthMm') or w)} × {_mm(q.get('heightMm') or h)} mm")
        fp = q.get("footprint") if isinstance(q.get("footprint"), Mapping) else {}
        if fp:
            if fp.get("kind") == "L":
                add("PLAN", f"L · front {fp.get('frontMm')} · return {fp.get('returnMm')} mm")
            elif fp.get("kind") == "U":
                add("PLAN", f"U · front {fp.get('frontMm')} · L {fp.get('leftMm')} · R {fp.get('rightMm')} mm")
            else:
                add("PLAN", f"Straight · {fp.get('frontMm')} mm")
        panels_s = q.get("panels") or []
        if panels_s:
            add("PANELS", "; ".join(
                f"{p.get('label') or p.get('role')} {_mm(p.get('widthMm'))}×{_mm(p.get('heightMm'))}"
                for p in panels_s if isinstance(p, Mapping)
            ))
        add("PROFILE", f"{q.get('verticalProfile') or '16×45'} vert"
            + (f" · {q.get('horizontalProfile')} horiz" if q.get("horizontalProfile") else "")
            + (f" · {q.get('frameKind')}" if q.get("frameKind") else
               (f" · chokhat {q.get('chokhat')}" if q.get("chokhat") else " · frameless")))
        add("GLASS", q.get("glassLabel") or f"{q.get('glassThicknessMm') or ''} mm {q.get('glassColour') or ''}")
        thickness = float(q.get("glassThicknessMm") or 0)
        if thickness > 0 and panels_s:
            areas = [float(panel.get("widthMm") or 0) * float(panel.get("heightMm") or 0)
                     for panel in panels_s if isinstance(panel, Mapping)]
            if len(areas) == len(panels_s) and all(area > 0 for area in areas):
                glass_kg = sum(areas) * thickness * 2.5 / 1_000_000
                add("GLASS WEIGHT ONLY", f"Approx. {glass_kg:.2f} kg / opening · excludes frame and hardware")
        profiles_s = {"vertical", "horizontal", "chokhat", "track", "coverPlate"}
        hardware_s = {"giConnector", "handle", "lock", "hinge"}
        for keys, title in ((profiles_s, "PROFILE QUANTITIES"), (hardware_s, "HARDWARE QUANTITIES")):
            details = []
            for item in q.get("items") or q.get("bomDetails") or []:
                if isinstance(item, Mapping) and item.get("key") in keys and item.get("label") and item.get("qty") is not None:
                    details.append(f"{item['label']}: {float(item['qty']):g} {item.get('unit') or 'pc'}")
            if details:
                add(title, " · ".join(details) + " / opening")
        hw_s = []
        if q.get("hardwareBrand"):
            hw_s.append(str(q.get("hardwareBrand")))
        if q.get("hardwareOrigin"):
            hw_s.append(str(q.get("hardwareOrigin")))
        if q.get("handle"):
            hw_s.append(f"handle {q.get('handleName') or 'D-type'}")
        hw_s.append(f"lock {'yes' if q.get('lock') else 'no'}")
        if q.get("hingesPerDoor"):
            hw_s.append(f"{q.get('hingeType') or 'casement'} ×{q.get('hingesPerDoor')}/door")
        add("HARDWARE", " · ".join(hw_s))
        add("COLOUR", str(q.get("colour") or line.get("colour") or "").replace("_", " "))
        add("AREA", f"{q.get('areaSqft') or 0} Sq.Ft.")
        rate_s = q.get("sellingPerUnit") if q.get("sellingPerUnit") not in (None, "") else line.get("sellingRate")
        amt_s = q.get("sellingTotal")
        if amt_s in (None, ""):
            amt_s = line.get("commercialTotal") or (line.get("selling") or {}).get("sellingAmount")
        sale_s = str(q.get("saleUnit") or line.get("saleUnit") or "sqft").upper()
        add("AMOUNT", f"{rate_s if rate_s not in (None, '') else '—'} / {sale_s} → {amt_s if amt_s not in (None, '') else '—'}")
        return rows

    from WEOS.factory.line_kind import is_gate_cart_line, is_louver_cart_line

    if is_gate_cart_line(line):
        opts_g = line.get("options") if isinstance(line.get("options"), Mapping) else {}
        q = (opts_g or {}).get("gateQuote") if isinstance(opts_g, Mapping) else None
        latest = line.get("gate")
        if isinstance(latest, Mapping) and latest.get("cuts"):
            q = latest
        if not isinstance(q, Mapping):
            q = latest if isinstance(latest, Mapping) else {}
        cfg_g = (opts_g or {}).get("gate") if isinstance(opts_g, Mapping) else None
        if not isinstance(cfg_g, Mapping):
            cfg_g = {}
        # Rich flowing specs (weights, section dims by location, gaps, HW, finish, charge).
        # Marker row tells the PDF drawer to use wide flow layout under Rate/Amount.
        rows.append(("__FLOW__", "1"))
        for lab, val in _gate_customer_pdf_rows(q, line, cfg_g):
            add(lab, val)
        return rows

    if is_louver_cart_line(line):
        from WEOS.factory.quote_item_snapshot import get_item_snapshot, get_glass_snapshot, glass_display_label

        snap = get_item_snapshot(line)
        title = str(
            (snap or {}).get("product_name_snapshot")
            or line.get("displayName")
            or line.get("description")
            or "Louvers"
        )
        add("", title)
        add("CATEGORY", str((snap or {}).get("category_snapshot") or line.get("category") or "Louvers"))
        add("SIZE", f"{_mm(w)} × {_mm(h)} mm")
        add("QTY", str(line.get("qty") or line.get("quantity") or 1))
        opts_l = line.get("options") if isinstance(line.get("options"), Mapping) else {}
        fill_type = "louvers"
        try:
            from WEOS.factory.panel_fills import fill_spec_rows, panel_fill_from_line

            fill = panel_fill_from_line(line) or {}
            fill_type = str(fill.get("fillType") or "louvers")
            if fill_type in ("", "glass"):
                fill = {**fill, "fillType": "louvers"}
                fill_type = "louvers"
            for lab, val in fill_spec_rows(fill):
                add(lab, val)
        except Exception:
            pass
        opted_glass = bool(line.get("glass") or (opts_l or {}).get("glass")) and fill_type == "glass"
        if opted_glass:
            gs = get_glass_snapshot(line)
            if gs and glass_display_label(gs):
                add("GLASS", glass_display_label(gs))
        handle = line.get("handle") or (opts_l or {}).get("handle")
        if handle:
            add("HANDLE", str(handle).replace("_", " "))
        gs_n = line.get("glassShutters") or (opts_l or {}).get("glassShutters")
        if gs_n not in (None, "", 0, "0"):
            add("SHUTTER", f"{gs_n} Nos")
        return rows

    from WEOS.factory.window_specs import short_window_spec_rows

    return short_window_spec_rows(line, audience=audience)


def _spec_lines(line: Mapping[str, Any], *, audience: str = "customer") -> list[str]:
    """Flat string form of specs (smoke tests / legacy). Prefer ``_spec_rows`` for PDF."""
    out: list[str] = []
    for label, value in _spec_rows(line, audience=audience):
        if label:
            out.append(f"{label}: {value}")
        else:
            out.append(value)
    return out


def _bank_details_for_print(bank: str) -> str:
    """Do not print an invalid explicitly labeled Indian IFSC as a payment code."""
    import re

    def checked(match):
        value = match.group(2).strip()
        if re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", value.upper()):
            return match.group(1) + value
        return match.group(1) + "Verify with the company before payment."

    return re.sub(r"(?im)^([ \t]*IFSC(?:[ \t]+code)?[ \t]*[:=-][ \t]*)([^\r\n]*)", checked, bank)


def _owner_catalogue_icons(company_gst: object) -> bool:
    """Use the authenticated or bound workspace, never the printed brand."""
    from WEOS.factory.company_store import normalise_gstin
    from WEOS.factory.platform_usage import owner_gst
    from WEOS.factory.tenant_catalogue import vendor_gst

    owner = owner_gst()
    return bool(owner and vendor_gst.get() == owner and isinstance(company_gst, str)
                and normalise_gstin(company_gst) == owner)


def _draw_catalogue_icon(c, kind, x, y):
    """A tiny vector pictogram with matching weight across all six categories."""
    def path(*points):
        p = c.beginPath()
        p.moveTo(*points[0])
        for point in points[1:]:
            p.lineTo(*point)
        c.drawPath(p)

    c.saveState()
    try:
        c.translate(x,y)
        c.setLineCap(1)
        c.setLineJoin(1)
        c.setLineWidth(.75)
        c.setStrokeColorRGB(.11,.31,.49)
        if kind == "Windows":
            c.rect(1,1,10,8.5)
            c.line(6,1,6,9.5)
            c.line(1,5.25,11,5.25)
        elif kind == "Pergolas":
            path((1,1),(1,7.5),(3.8,10),(11,10),(11,1))
            path((.5,7.5),(8.5,7.5),(11,10))
            for x0 in (3,5.6,8.1):
                c.line(x0,7.5,x0+2.3,10)
        elif kind == "Railings":
            path((.7,9),(11.3,9))
            path((1.5,1),(1.5,9),(10.5,9),(10.5,1))
            for x0 in (4.5,7.5):
                c.line(x0,1,x0,9)
            c.line(1.5,2.2,10.5,2.2)
        elif kind == "Grills":
            c.rect(1,1,10,9)
            for x0 in (3.5,6,8.5):
                c.line(x0,1,x0,10)
            c.line(1,4,11,4)
            c.line(1,7,11,7)
        elif kind == "Louvers":
            c.rect(1,1,10,9)
            for y0 in (2.4,4.4,6.4):
                c.line(2.3,y0,9.7,y0+1.7)
        elif kind == "Shower Partitions":
            path((1.2,1),(1.2,10),(10.8,10),(10.8,1),(1.2,1))
            c.line(5,1,5,10)
            c.line(8.6,4.5,8.6,6)
            c.line(6.2,2.3,9.5,2.3)
    finally:
        c.restoreState()


def render_marqt_pdf(template: Mapping[str, Any], payload: Mapping[str, Any]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from WEOS.factory.line_kind import is_railing_cart_line, line_quote_group, sort_lines_by_quote_group
    from WEOS.factory.currency import resolve_currency
    from WEOS.factory.pdf_fonts import ensure_rupee_font, money_text, rupee_prefix, set_active_currency, set_font

    ensure_rupee_font()  # register before any drawString with currency glyphs
    currency = resolve_currency(
        payload,
        payload.get("company"),
        payload.get("branding") or template.get("branding"),
        (payload.get("price") or {}),
        default="INR",
    )
    set_active_currency(currency)

    buf = io.BytesIO()
    page = A4
    c = canvas.Canvas(buf, pagesize=page)
    W, H = page
    branding = template.get("branding") or {}
    primary = _rgb(branding.get("primaryColor"), (0.12, 0.22, 0.38))
    accent = _rgb(branding.get("accentColor"), (0.75, 0.15, 0.12))
    company = branding.get("companyName") or branding.get("logoText") or "CutList"
    phone = branding.get("phone") or ""
    email = branding.get("email") or ""
    address = branding.get("address") or ""
    website = branding.get("website") or ""
    gst = branding.get("gstNo") or ""
    tax_id = branding.get("taxId") or ""
    logo_path = branding.get("logoPath")
    qid = payload.get("quotationId") or payload.get("quoteNumber") or payload.get("projectId") or "WEOS-QT"
    qdate = payload.get("quoteDate") or payload.get("createdOn") or date.today().strftime("%d-%m-%Y")
    updated_on = payload.get("updatedOn") if payload.get("editedAfter48h") else None
    date_line = payload.get("dateLine")
    if not date_line:
        date_line = f"Generated: {qdate}" + (f" · Updated: {updated_on}" if updated_on else "")
    customer = payload.get("customer") or "—"
    cust_profile = payload.get("customerProfile") or {}
    from WEOS.factory.pdf_engine import project_print_name

    project_name = project_print_name(payload)
    group_order = payload.get("cartQuoteGroups") or []
    if not isinstance(group_order, (list, tuple)):
        group_order = []
    lines = sort_lines_by_quote_group(payload.get("lines") or [], group_order)
    _rs = rupee_prefix()
    try:
        from WEOS.factory.media_assets import resolve_doc_images

        customer_key = str(customer).strip() if customer and str(customer).strip() != "—" else None
        doc_images = resolve_doc_images(customer=customer_key)
    except Exception:
        doc_images = {}

    def _draw_logo(cx: float, top_y: float, max_w: float, max_h: float) -> tuple[float, float]:
        """Draw company logo if configured. Returns (drawn_width, drawn_height)."""
        if not logo_path:
            return 0.0, 0.0
        try:
            from reportlab.lib.utils import ImageReader

            lp = str(logo_path)
            if lp.lower().endswith(".svg"):
                from WEOS.factory.image_engine import svg_to_png_bytes

                png = svg_to_png_bytes(open(lp, "r", encoding="utf-8").read(), scale=1.0)
                if not png:
                    return 0.0, 0.0
                img = ImageReader(io.BytesIO(png))
            else:
                img = ImageReader(lp)
            iw, ih = img.getSize()
            if iw <= 0 or ih <= 0:
                return 0.0, 0.0
            scale = min(max_w / float(iw), max_h / float(ih))
            dw, dh = iw * scale, ih * scale
            c.drawImage(img, cx, top_y - dh, width=dw, height=dh, mask="auto")
            return dw, dh
        except Exception:
            return 0.0, 0.0

    def _draw_doc_image(path: Any, x: float, top_y: float, max_w: float, max_h: float) -> None:
        if not path:
            return
        try:
            from pathlib import Path
            from reportlab.lib.utils import ImageReader

            p = Path(path)
            if not p.is_file():
                return
            img = ImageReader(str(p))
            iw, ih = img.getSize()
            if iw <= 0 or ih <= 0:
                return
            scale = min(max_w / float(iw), max_h / float(ih))
            dw, dh = iw * scale, ih * scale
            c.drawImage(img, x, top_y - dh, width=dw, height=dh, mask="auto")
        except Exception:
            return

    # —— Cover letter page ——
    M = MARGIN
    # Logo — compact gap to company text (actual drawn width + 10pt, not a fixed 205pt).
    logo_w, logo_h = _draw_logo(M, H - M, 120, 64)
    text_x = M + ((logo_w + 10) if logo_h else 0)
    name_avail = (W - M) - text_x  # keep company name inside the right margin
    c.setFillColorRGB(*primary)
    _draw_fit(c, company, text_x, H - 48, name_avail, 16, bold=True, minimum=10)
    c.setFillColorRGB(0.3, 0.3, 0.3)
    set_font(c, 8)
    default_tagline = ("Project Quotation" if lines and all(_is_skylight_quote(line) for line in lines)
                       else "Windows and Doors Quotation")
    c.drawString(text_x, H - 62, (branding.get("tagline") or default_tagline)[:90])
    header_extra = H - 74
    contact_size = 8
    label_font = set_font(c, contact_size, bold=True)
    value_font = set_font(c, contact_size)
    contact_gap = 14

    def draw_contact_icon(label: str, x: float, y: float) -> None:
        """Small print-safe line icons, independent of the PDF font."""
        c.saveState()
        c.translate(x, y)
        c.setStrokeColorRGB(*primary)
        c.setLineWidth(0.65)
        c.setLineCap(1)
        c.setLineJoin(1)
        if label == "Address":
            pin = c.beginPath()
            pin.moveTo(3.5, 0)
            pin.curveTo(2, 1.5, 0.6, 3.5, 0.6, 4.6)
            pin.curveTo(0.6, 8.3, 6.4, 8.3, 6.4, 4.6)
            pin.curveTo(6.4, 3.5, 5, 1.5, 3.5, 0)
            c.drawPath(pin)
            c.circle(3.5, 4.8, 0.8)
        elif label == "Phone":
            c.roundRect(1.3, 0, 4.4, 7, 0.7)
            c.line(3, 1.2, 4, 1.2)
        elif label == "Email":
            c.roundRect(0, 0.7, 7, 5.5, 0.5)
            c.lines([(0.4, 5.8, 3.5, 3.3), (3.5, 3.3, 6.6, 5.8)])
        elif label == "Website":
            c.circle(3.5, 3.5, 3.45)
            c.ellipse(2.0, 0.05, 5.0, 6.95)
            c.line(0.3, 3.5, 6.7, 3.5)
        else:
            c.roundRect(0.5, 0.1, 6, 6.8, 0.65)
            c.lines([(2, 2.3, 5, 2.3), (2, 4.5, 5, 4.5)])
        c.restoreState()

    def draw_contact_row(fields) -> None:
        nonlocal header_extra
        x = text_x
        for label, raw in fields:
            value = " ".join(str(raw or "").split())
            if not value:
                continue
            prefix = label + ":"
            offset = 11 + c.stringWidth(prefix + " ", label_font, contact_size)
            right = text_x + name_avail
            if x != text_x and x + offset + c.stringWidth(value, value_font, contact_size) > right:
                header_extra -= 11
                x = text_x
            draw_contact_icon(label, x, header_extra - 0.5)
            c.setFillColorRGB(*primary)
            set_font(c, contact_size, bold=True)
            c.drawString(x + 11, header_extra, prefix)
            c.setFillColorRGB(0.25, 0.25, 0.25)
            rows = _wrap_text(c, value, right - x - offset, contact_size)
            for idx, part in enumerate(rows):
                c.drawString(x + offset, header_extra - idx * 11, part)
            header_extra -= (len(rows) - 1) * 11
            x += offset + c.stringWidth(rows[-1], value_font, contact_size) + contact_gap
        if x != text_x:
            header_extra -= 11

    draw_contact_row([("Address", address)])
    draw_contact_row([("Phone", phone), ("Email", email), ("Website", website)])
    draw_contact_row([("GSTIN", gst)] if gst else [("Tax ID", tax_id)])
    # Divider under the company header so the cover never reads as "blank".
    header_bottom = min(H - 96, header_extra - 6, (H - M - logo_h - 8) if logo_h else H - 96)
    c.setStrokeColorRGB(*primary)
    c.setLineWidth(1)
    c.line(M, header_bottom, W - M, header_bottom)
    y = header_bottom - 20
    c.setFillColorRGB(0, 0, 0)
    set_font(c, 10, bold=True)
    c.drawString(M, y, "To:")
    set_font(c, 10)
    for customer_line in _wrap_text(c, str(customer or "—").upper(), name_avail - 22, 10):
        c.drawString(M + 22, y, customer_line)
        y -= 14
    set_font(c, 8)
    c.setFillColorRGB(0.3, 0.3, 0.3)
    if cust_profile.get("address"):
        for address_line in _wrap_text(c, str(cust_profile["address"]), W - 2 * M - 22, 8):
            c.drawString(M + 22, y, address_line)
            y -= 11
    cust_phone = _mask_phone_for_print(cust_profile.get("phone"))
    cust_contact = " · ".join(str(x) for x in (cust_profile.get("contactPerson"), cust_phone, cust_profile.get("email")) if x)
    if cust_contact:
        c.drawString(M + 22, y, cust_contact[:110])
        y -= 11
    if cust_profile.get("gstNo"):
        c.drawString(M + 22, y, f"GSTIN / Tax ID: {cust_profile['gstNo']}")
        y -= 11
    c.setFillColorRGB(0, 0, 0)
    y -= 4
    set_font(c, 10)
    architect = " ".join(str(payload.get("architectContact") or "").split())[:120]
    if architect and architect.casefold() != str(customer).strip().casefold():
        set_font(c, 8)
        for row in _wrap_text(c, f"Architect / Contact person (CC): {architect}", W - 2 * M, 8):
            c.drawString(M, y, row)
            y -= 11
        set_font(c, 10)
    c.drawString(M, y, f"Project: {project_name}")
    y -= 16
    c.drawString(M, y, f"Quote No: {qid}    Date: {qdate}")
    y -= 16
    # Same V1 record: generate date + optional late-edit mark (≥48h after create).
    set_font(c, 9)
    c.setFillColorRGB(0.25, 0.25, 0.25)
    c.drawString(M, y, str(date_line)[:110])
    y -= 14
    if updated_on:
        c.setFillColorRGB(*accent)
        set_font(c, 9, bold=True)
        c.drawString(M, y, "Updated · edited after 48h")
        c.setFillColorRGB(0, 0, 0)
        set_font(c, 10)
        y -= 16
    else:
        c.setFillColorRGB(0, 0, 0)
        set_font(c, 10)
    y -= 12
    cover_page = 1
    cover_bottom = M + 40

    def _cover_footer():
        set_font(c, 7)
        c.setFillColorRGB(0.5, 0.5, 0.5)
        c.drawString(M, M / 2 + 8, f"Computer generated document - powered by CutList - page {cover_page}")
        c.setFillColorRGB(0, 0, 0)

    def _cover_new_page():
        nonlocal cover_page, y
        _cover_footer()
        c.showPage()
        cover_page += 1
        y = H - M - 20
        c.setFillColorRGB(0, 0, 0)
        return y

    cover = ""
    for b in template.get("blocks") or []:
        if b.get("type") == "cover_letter":
            cover = str(b.get("text") or "")
            break
    skylight_only = bool(lines) and all(_is_skylight_quote(line) for line in lines)
    if not cover or (skylight_only and "our windows and doors" in cover.lower()):
        subject = "the proposed work" if any(_is_skylight_quote(line) for line in lines) else "our windows and doors"
        cover = f"We thank you for your enquiry and are pleased to offer {subject} as per the enclosed design, specifications and value."
    text_w = W - 2 * M
    set_font(c, 10)
    y = _flow_paragraphs(
        c, cover, x=M, y=y, max_width=text_w, font_size=10, line_h=14,
        bottom=cover_bottom, set_font=set_font, on_new_page=_cover_new_page, para_gap=6.0,
    )

    # —— Per-quote Description (optional) ——
    description = str(payload.get("description") or "").strip()
    if description:
        y -= 6
        if y < cover_bottom + 20:
            y = _cover_new_page()
        c.setFillColorRGB(*primary)
        set_font(c, 10, bold=True)
        c.drawString(M, y, "Description")
        y -= 15
        c.setFillColorRGB(0, 0, 0)
        set_font(c, 9)
        y = _flow_paragraphs(
            c, description, x=M, y=y, max_width=text_w, font_size=9, line_h=13,
            bottom=cover_bottom, set_font=set_font, on_new_page=_cover_new_page, para_gap=4.0,
        )

    y -= 16
    if y < cover_bottom + 40:
        y = _cover_new_page()
    set_font(c, 9)
    c.drawString(M, y, "Enclosures:")
    y -= 14
    c.drawString(M + 10, y, "a) Design / Specifications / Value")
    y -= 12
    c.drawString(M + 10, y, "b) Terms & Conditions")
    # Company address lives in the letterhead only — do not repeat at cover bottom.
    _cover_footer()
    c.showPage()

    # Window blocks share a full-width heading and two content regions.
    from WEOS.factory.line_kind import design_serial_label
    from WEOS.factory.customer_pdf_specs import indian_number_groups, is_window, pdf_spec_rows, summary_rows

    def format_amount(text):
        return indian_number_groups(text) if currency == "INR" else text

    draw_w, draw_h = 207, 205
    col_spec = M + draw_w + 12
    spec_width = W - M - col_spec
    bottom_limit = M + 30
    page_top = H - M - 44
    page_no = cover_page + 1

    def header(*, show_design=True):
        c.setFillColorRGB(*primary)
        _draw_fit(c, company, M, H - M, col_spec - M, 12, bold=True, minimum=8)
        set_font(c, 8)
        c.setFillColorRGB(0.25, 0.25, 0.25)
        c.drawRightString(W - M, H - M + 4, f"Quote No. {qid}")
        c.drawRightString(W - M, H - M - 8, f"Quote Date {qdate}")
        c.setStrokeColorRGB(*primary)
        c.setLineWidth(1)
        c.line(M, H - M - 16, W - M, H - M - 16)
        set_font(c, 8, bold=True)
        c.setFillColorRGB(*primary)
        if show_design:
            c.drawString(M, page_top + 12, "DESIGN")
        return page_top

    def next_items_page(*, show_design=True):
        nonlocal page_no
        set_font(c, 7)
        c.setFillColorRGB(0.5, 0.5, 0.5)
        c.drawString(M, M / 2 + 8, f"Computer generated document - powered by CutList - page {page_no}")
        c.showPage()
        page_no += 1
        return header(show_design=show_design)

    y = header()
    total_area = 0.0
    total_qty = 0
    grand = 0.0
    show_group_headers = len({line_quote_group(line) for line in lines}) > 1
    last_quote_group = None

    from WEOS.factory.line_kind import is_gate_cart_line, is_louver_cart_line, is_pergola_cart_line, is_shower_cart_line

    from WEOS.factory.pdf_sale_basis import UNIT_LABELS, pdf_billable, pdf_unit

    pdf_line_units = payload.get("pdfLineUnits") or {}
    previous_full_page = False
    previous_partition_page = False
    screen_annexure_rows = {}
    for idx, line in enumerate(lines):
        pergola_line = is_pergola_cart_line(line)
        options = line.get("options") or {}
        partition_line = bool(((options.get("shower") or line.get("shower") or {}).get("partitionConfig") or
                               (options.get("showerQuote") or {}).get("partitionConfig")) and is_shower_cart_line(line))
        gate_line = is_gate_cart_line(line)
        gate_track = _gate_quote_track(line) if gate_line else None
        gate_or_louver = gate_line or is_louver_cart_line(line)
        detailed_special = gate_or_louver or is_shower_cart_line(line)
        gate_data = line.get("gate") or (line.get("options") or {}).get("gateQuote") or {}
        if gate_or_louver and gate_data.get("patternFits") is False:
            raise ValueError("Louver pattern does not fit. Adjust the profiles or gaps before exporting.")
        full_page = detailed_special or pergola_line
        if y < page_top and (full_page or previous_full_page):
            y = next_items_page()
        previous_full_page = full_page
        previous_partition_page = partition_line
        item_spec_width = W - 2 * M if full_page else spec_width
        item_spec_x = M if full_page else col_spec
        gname = line_quote_group(line)
        group = gname.upper() if show_group_headers and gname != last_quote_group else ""
        last_quote_group = gname
        try:
            spec_rows = pdf_spec_rows(line, _spec_rows(line))
        except Exception:
            _log.exception("marqt spec build failed for line %d", idx)
            spec_rows = [("", str(line.get("displayName") or line.get("product") or "Window"))]

        w = float(line.get("width") or 0)
        h = float(line.get("height") or 0)
        qty = int(line.get("qty") or 1)
        try:
            from WEOS.factory.line_addons import is_line_cancelled, line_addons_for_display

            line_cancelled = is_line_cancelled(line)
            line_addon_rows = line_addons_for_display(line)
        except Exception:
            line_cancelled = bool(line.get("cancelled") or line.get("canceled"))
            line_addon_rows = []
        area = _area_sqft(w, h) * qty
        if gate_line or (options.get("showerQuote") or {}).get("showerDesigner"):
            from WEOS.factory.quote_commercial import _area_sqft as commercial_area_sqft
            area = commercial_area_sqft(line)
        if not line_cancelled:
            total_area += area
            total_qty += qty

        selling = line.get("selling") or {}
        rate = line.get("pdfSellingRate") if is_window(line) else None
        if rate in (None, ""):
            rate = selling.get("sellingRate")
        try:
            from WEOS.factory.customer_line_view import customer_line_amount

            amount = customer_line_amount(line)
        except Exception:
            amount = selling.get("sellingAmount")
        if amount is None:
            amount = line.get("commercialTotal")
        if amount is None:
            amount = (line.get("price") or {}).get("total") or 0
        if rate is None and selling.get("billableQty"):
            try:
                rate = float(amount) / float(selling["billableQty"])
            except (TypeError, ValueError, ZeroDivisionError):
                rate = None
        if rate is None and is_railing_cart_line(line):
            # Prefer railing commercial RFT/RMT rate — never fake sqft from length×height.
            rate = line.get("sellingRate") or (line.get("price") or {}).get("unitRate")
            if rate is None:
                from WEOS.factory.railing_pdf import railing_cfg_and_quote

                _, rq = railing_cfg_and_quote(line)
                rate = (rq or {}).get("sellingPerUnit")
        if rate is None:
            # derive from cost / area for display
            try:
                rate = float(amount) / max(_area_sqft(w, h) * qty, 0.001)
            except (TypeError, ValueError):
                rate = 0
        commercial = line.get("commercial") if isinstance(line.get("commercial"), Mapping) else {}
        protected = detailed_special and line.get("commercialPricing") is True
        protected_unpriced = protected and not selling
        if protected:
            amount = float(commercial.get("sellingAmount") or 0) + (
                sum(float(row.get("amount") or 0) for row in line_addon_rows) if not line_cancelled else 0
            )
            rate = commercial.get("sellingRate")
        if not line_cancelled:
            grand += float(amount or 0)
        else:
            amount = float(amount or 0)

        confirmed_unpriced = not line_cancelled and not (float(amount or 0) > 0)
        design_label = design_serial_label(idx, line)
        code = design_label.split(" · ", 1)[0]
        if _is_skylight_quote(line):
            opts = line.get("options") or {}
            quote = opts.get("gateQuote") or line.get("gate") or {}
            cfg = opts.get("gate") or {}
            name = str((quote.get("skylight") or {}).get("designName")
                       or (cfg.get("skylight") or {}).get("designName")
                       or line.get("customerQuoteName") or opts.get("customerQuoteName") or "").strip()
            if name:
                design_label = f"{code} · {name}"
        heading = _wrap_text(c, design_label, W - 2 * M, 10, bold=True)
        if group:
            heading = _wrap_text(c, group, W - 2 * M, 10, bold=True) + heading
        if line_cancelled:
            heading.append("CANCELLED")

        if is_window(line):
            spec_rows = [(label, value) for label, value in spec_rows if label != "AREA"]
            spec_rows.insert(3 if any(label == "PROFILE COLOUR" for label, _ in spec_rows) else 2, ("AREA", f"{_area_sqft(w, h):.2f} sq ft per unit · {area:.2f} sq ft total"))
        if line_addon_rows:
            for addon in line_addon_rows:
                qty_addon = float(addon.get("qty") or 0)
                rate_addon = addon.get("rate") or 0
                amount_addon = addon.get("amount") or 0
                label = "+ " + str(addon.get("name") or "Add-on")
                note = addon.get("note")
                rated = qty_addon != 1 or note == "Rate × quantity"
                value = format_amount(money_text(amount_addon))
                if rated:
                    qty_text = f"{qty_addon:.2f}".rstrip("0").rstrip(".")
                    value = f"{qty_text} × {format_amount(money_text(rate_addon))} = {value}"
                if note and note != "Rate × quantity":
                    value = f"{note} · {value}"
                spec_rows.append((label, value))

        if full_page and not partition_line and not is_shower_cart_line(line):
            gate = line.get("gate") or (line.get("options") or {}).get("gateQuote") or {}
            actual_weight = (gate.get("weight") or {}).get("totalKg") or (line.get("weight") or {}).get("totalKg")
            spec_rows = [(label, value) for label, value in spec_rows if label not in ("WEIGHT", "DIMS", "THICKNESS", "CHARGE", "AREA")]
            weight_label = "actual"
            if is_louver_cart_line(line) and not actual_weight and w > 0 and h > 0:
                from WEOS.factory.panel_fills import compute_louver_weight, normalize_panel_fill, panel_fill_from_line

                fill = normalize_panel_fill(panel_fill_from_line(line) or {"fillType": "louvers"})
                weight_label = "estimated blade weight"
                actual_weight = compute_louver_weight(fill, opening_width_mm=w, opening_height_mm=h)["weightKg"]
                spec_rows.insert(2, ("MATERIAL", "Aluminium louver blades"))
                profiles = fill.get("pattern") or fill.get("blades") or []
                if profiles:
                    dims = (f"{slot['sizeMm']:g} × {slot['depthMm']:g} × {slot['thicknessMm']:g} mm"
                            f" · {slot['gapAfterMm']:g} mm gap" for slot in profiles)
                    spec_rows.append(("PROFILES", " / ".join(dims)))
            if actual_weight and not _is_skylight_quote(line) and not any(label == "UNIT WEIGHT" for label, _ in spec_rows):
                actual_weight = float(actual_weight)
                spec_rows.insert(1, ("WEIGHT / PC", f"{actual_weight / qty:.2f} kg {weight_label}"))
            area_digits = 2 if _is_skylight_quote(line) else 3
            spec_rows.insert(1, ("AREA", f"{(area / qty if gate_line else _area_sqft(w, h)):.{area_digits}f} sq ft / pc · {area:.{area_digits}f} sq ft total"))
            if (gate.get("masonry") or {}).get("midPillarEnabled") and gate.get("visualWidthMm"):
                installed_width = float(gate["visualWidthMm"])
                installed_area = gate.get("installedAreaSft") or _area_sqft(installed_width, h)
                spec_rows.insert(2, ("OPENING WITH PILLAR", f"{installed_width:g} mm · {installed_area:g} sq ft"))
            notes = str(line.get("notes") or (line.get("description") if not gate else "") or "").strip()
            if notes and notes != gate.get("description") and ("NOTE", notes) not in spec_rows:
                spec_rows.append(("NOTE", notes))

        if partition_line:
            spec_rows.insert(3 if any(label == "PROFILE COLOUR" for label, _ in spec_rows) else 2, ("AREA", f"{_area_sqft(w, h):.2f} sq ft per unit · {area:.2f} sq ft total"))
        if pergola_line:
            from WEOS.factory.pergola_engine import calculate
            pg = line.get("pergola")
            if not isinstance(pg, Mapping) or not pg.get("width"):
                pg = calculate(line)
            frame = pg.get("postFrame")
            if frame:
                for key, title in (("outsideMm", "OUTSIDE POST FRAME"), ("centerSpanMm", "POST CENTRES"),
                                   ("overallClearMm", "CLEAR BETWEEN END POSTS")):
                    spec_rows.append((title, f"{frame['width'][key]:g} × {frame['depth'][key]:g} mm"))
            floor = pg.get("floor") or {}
            if floor.get("areaSqft") is not None:
                spec_rows.append(("FLOOR ALLOWANCE", f"{floor['areaSqft']:.2f} sq ft total · {floor.get('spec') or floor['scope']}"))
            fixings = [
                f"{f['name']}: {f['qty']} pc" for f in pg.get("fixings") or [] if f.get("qty") is not None
            ]
            if fixings:
                spec_rows.append(("FIXING ALLOWANCE", " · ".join(fixings)))
            if pg.get("errors"):
                spec_rows.append(("DRAFT", "Pergola options incomplete. Do not release for fabrication."))

        from reportlab.lib.units import mm
        from WEOS.factory.powder_finishes import draw_pdf_chip, line_powder

        coat = line_powder(line)
        if coat and gate_line and not any(label == "COATING INCLUDED" for label, _ in spec_rows):
            coat = None
        if coat and not gate_line:
            # Customer view sorting and AREA insertion can separate the pair.
            # Keep the two short finish lines together, next to their swatch.
            spec_rows = [(label, value) for label, value in spec_rows
                         if label not in ("PROFILE COLOUR", "COLOUR", "FINISH")]
            where = 1 if spec_rows and not spec_rows[0][0] else 0
            spec_rows[where:where] = [("COLOUR", coat["shadeLabel"]), ("FINISH", coat["finish"])]
        chip_side = 15 * mm
        inset_w = 200 if gate_track else 0
        corner_h = 150 + (chip_side + 7 if coat else 0) if gate_track else 0
        chip_text_height = 0
        paragraphs = []
        for label, value in spec_rows:
            if label in ("__FLOW__", "QTY", "RATE", "AMOUNT"):
                continue
            body = f"{label}: {value}" if label else str(value)
            # Measure the whole line in bold to allow for the bold label prefix.
            lane = item_spec_width
            if gate_track and chip_text_height < corner_h + 5:
                lane -= inset_w + 10
            elif coat and chip_text_height < chip_side + 3:
                lane -= chip_side + 8
            parts = _wrap_text(c, body, lane, 8.5, bold=True)
            chip_text_height += len(parts)*11 + 1
            paragraphs.append((parts, label))
        commercial_h = 29
        specs_height = commercial_h + max(chip_text_height, corner_h, chip_side + 5 if coat else 0)
        item_draw_h = min(455 if pergola_line else 340, max(200, page_top - bottom_limit - len(heading) * 13 - specs_height - 23)) if full_page else draw_h
        if detailed_special:
            item_draw_h = min((page_top-bottom_limit)*.49, max(210,page_top-bottom_limit-len(heading)*13-specs_height-46))
        gate_quote_svg, gate_quote_vector = "", None
        if gate_line:
            from WEOS.factory.gate_fixing_detail import gate_quote_elevation_assets
            from WEOS.factory.image_engine import _svg_wh

            gate_quote_svg, gate_quote_vector = gate_quote_elevation_assets(_line_canvas_svg(line, customer_quote=True))
            svg_w, svg_h = _svg_wh(gate_quote_svg)
            ideal_h = max(100, item_spec_width * svg_h / svg_w + 8) if gate_quote_svg else 315
            item_draw_h = min(ideal_h, 420, max(165, page_top-bottom_limit-len(heading)*13-specs_height-30))
        from WEOS.factory.window_weight import window_weight_caption

        weight_caption = "" if gate_line else window_weight_caption(line)
        shower_q = options.get("showerQuote") or {}
        if shower_q.get("showerDesigner"):
            glass_kg = float(shower_q.get("glassWeightKg") or 0)
            assembly_kg = shower_q.get("assemblyWeightKg")
            weight_caption = (f"Approx. assembly {float(assembly_kg):.2f} kg / set  ·  Glass {glass_kg:.2f} kg / set"
                              if assembly_kg is not None else f"Approx. glass {glass_kg:.2f} kg / set  ·  Frame and hardware weight not entered")
        weight_height = 12 if weight_caption else 0
        item_draw_h += weight_height
        item_draw_w = item_spec_width if full_page else draw_w
        combined_height = item_draw_h + specs_height if full_page else max(item_draw_h, specs_height)
        full_height = len(heading) * 13 + combined_height + 17
        first_height = min(full_height, len(heading) * 13 + item_draw_h + 17)
        required = full_height if full_height <= page_top - bottom_limit else min(first_height, page_top - bottom_limit)
        if y - required < bottom_limit and y < page_top:
            y = next_items_page()

        for part in heading:
            if y < bottom_limit + 15:
                y = next_items_page()
            set_font(c, 10, bold=True)
            c.setFillColorRGB(*accent)
            c.drawString(M, y, part)
            y -= 13
        if y < bottom_limit + item_draw_h + 8:
            y = next_items_page()
            set_font(c, 9, bold=True)
            c.drawString(M, y, f"{code} (continued)")
            y -= 15

        drawing_bottom = y - item_draw_h
        try:
            draw_line_elevation(c, line, M, drawing_bottom + weight_height, item_draw_w, item_draw_h - weight_height, project_id=str(payload.get("projectId") or ""), gate_quote_page=gate_line, gate_quote_svg=gate_quote_svg, gate_quote_vector=gate_quote_vector)
        except Exception:
            _log.exception("marqt elevation draw failed for line %d", idx)

        if weight_caption:
            font = set_font(c, 8, bold=True)
            measured = c.stringWidth(weight_caption, font, 8)
            if measured > item_draw_w - 8:
                set_font(c, 8 * (item_draw_w - 8) / measured, bold=True)
            c.setFillColorRGB(0.27, 0.31, 0.34)
            c.drawCentredString(M + item_draw_w / 2, drawing_bottom + 3, weight_caption)

        if full_page:
            y = drawing_bottom - 5
        unit = str(commercial.get("saleUnit") or selling.get("saleUnit") or line.get("saleUnit") or "sqft")
        unit_label = UNIT_LABELS.get(pdf_unit(unit), unit)
        line_id = str(line.get("lineId") or line.get("id") or "")
        display_unit = pdf_unit(pdf_line_units.get(line_id)) if line_id else ""
        display_basis = (pdf_billable(line, display_unit, width=w, height=h, qty=qty)
                         if display_unit in UNIT_LABELS else 0)
        numeric_rate = float(rate or 0)
        has_partition_charges = partition_line and any(label == "SPECIAL CHARGE" for label, _ in spec_rows)
        if display_basis > 0 and not protected_unpriced and not confirmed_unpriced and not line_cancelled:
            price_label = f"Rate / {UNIT_LABELS[display_unit]}"
            service_amount = sum(float(row.get("amount") or 0) for row in line_addon_rows)
            price_text = money_text(max(0, float(amount or 0) - service_amount) / display_basis)
        elif protected_unpriced or confirmed_unpriced:
            price_label = f"Rate / {unit_label}"
            price_text = "—"
        elif has_partition_charges or (not detailed_special and payload.get("pdfPriceDisplay") == "unit"):
            price_label = "Price / unit (avg.)" if has_partition_charges and qty > 1 else "Price / unit"
            # Show the quoted selling price per item, never production cost.
            price_text = money_text(float(amount or 0) / qty) if qty > 0 else "—"
        else:
            price_label = f"Rate / {unit_label}"
            price_text = f"{_rs} {numeric_rate:,.2f}"
        billable = commercial.get("billableQty") or selling.get("billableQty")
        qty_col = ("Qty", f"{qty} pc" if full_page else str(qty))
        metrics = [qty_col]
        if display_basis > 0 and display_unit == "kg" and not confirmed_unpriced:
            metrics.append(("Billable kg", f"{display_basis:,.2f}"))
        elif not display_basis and detailed_special and not protected_unpriced and unit == "kg" and billable:
            if not gate_line:
                metrics = []
            metrics.append(("Billable kg", f"{float(billable):,.2f}"))
        metrics += [(price_label, price_text), ("Amount", "Unpriced" if confirmed_unpriced else money_text(amount))]
        if gate_line and gate.get("sharedPrivacyScreen"):
            screen_annexure_rows[idx] = [(label, format_amount(value)) for label, value in metrics]
            screen_annexure_rows[idx].insert(1, ("Area (total)", f"{area:,.2f} sq ft"))
        for index, (label, value) in enumerate(metrics):
            edge = item_spec_x + item_spec_width * (index + 1) / len(metrics)
            c.setFillColorRGB(*primary)
            set_font(c, 8, bold=True)
            c.drawRightString(edge, y - 8, label)
            c.setFillColorRGB(*((0.72, 0.12, 0.12) if line_cancelled else (0, 0, 0)))
            set_font(c, 8.5)
            c.drawRightString(edge, y - 21, format_amount(value))

        y -= commercial_h
        spec_x = item_spec_x
        chip_bottom = None
        if coat:
            chip_bottom = y + 7 - chip_side
            if chip_bottom >= bottom_limit:
                draw_pdf_chip(c, coat, item_spec_x + item_spec_width - chip_side, chip_bottom, chip_side)
            else:
                chip_bottom = None
        inset_bottom = None
        if gate_track:
            inset_bottom = y + 7 - corner_h
            _draw_gate_quote_inset(c, gate_track, item_spec_x + item_spec_width - inset_w, inset_bottom, inset_w, set_font)
        item_page = page_no
        for parts, label in paragraphs:
            if spec_x == M and (not (coat or gate_track) or page_no != item_page):
                parts = _wrap_text(c, " ".join(parts), W - 2 * M, 8.5, bold=True)
            index = 0
            first_part = True
            while index < len(parts):
                if y - 11 < bottom_limit:
                    y = next_items_page()
                    set_font(c, 9, bold=True)
                    c.setFillColorRGB(*accent)
                    c.drawString(M, y, f"{code} (continued)")
                    y -= 18
                    drawing_bottom = y
                    if spec_x != M:
                        # The continuation has no drawing beside it.
                        spec_x = M
                        parts = _wrap_text(c, " ".join(parts[index:]), W - 2 * M, 8.5, bold=True)
                        index = 0
                part = parts[index]
                prefix = f"{label}:" if label and first_part else ""
                x = spec_x
                if partition_line and label in ("SITE REQUIREMENT","FABRICATION"):
                    c.setFillColorRGB(0.69,0.09,0.09)
                else:
                    c.setFillColorRGB(0.05, 0.08, 0.14)
                if prefix and part.startswith(prefix):
                    set_font(c, 8.5, bold=True)
                    c.drawString(x, y, prefix)
                    x += c.stringWidth(prefix, c._fontname, 8.5) + 3
                    part = part[len(prefix):].lstrip()
                set_font(c, 8.5, bold=not label)
                c.drawString(x, y, part)
                y -= 11
                first_part = False
                index += 1
            y -= 1

        y = min(y, drawing_bottom, chip_bottom if chip_bottom is not None and page_no == item_page else y,
                inset_bottom if inset_bottom is not None and page_no == item_page else y) - 3
        c.setStrokeColorRGB(0.85, 0.85, 0.85)
        c.setLineWidth(0.5)
        c.line(M, y, W - M, y)
        y -= 14

    # Resolve the entire totals block before reserving page space.
    from WEOS.factory.company_store import workspace_gst_percent
    gst_pct = workspace_gst_percent(payload.get("companyGst"))
    price = payload.get("price") or {}
    commercial = None
    try:
        from WEOS.factory.quote_commercial import format_commercial_totals_rows, quote_commercial_breakdown

        commercial = payload.get("commercialBreakdown")
        if not isinstance(commercial, dict):
            commercial = (payload.get("combined") or {}).get("commercialBreakdown")
        if not isinstance(commercial, dict):
            commercial = quote_commercial_breakdown(
                lines,
                discount=payload.get("quoteDiscount"),
                quote_charges=payload.get("quoteCharges"),
                gst_percent=gst_pct,
            )
    except Exception:
        commercial = None

    # Prefer commercial grand; fall back
    if isinstance(commercial, dict) and commercial.get("grandTotal") is not None:
        basic_ex = float(commercial.get("afterDiscount") or commercial.get("beforeGst") or 0)
        gst_amt = float(commercial.get("gstAmount") or 0)
        project = float(commercial.get("grandTotal") or 0)
        gst_pct = float(commercial.get("gstPercent", gst_pct))
        if commercial.get("totalAreaSqft") is not None:
            total_area = float(commercial.get("totalAreaSqft") or total_area)
    else:
        basic = float(grand or price.get("total") or (payload.get("combined") or {}).get("grandTotal") or 0)
        if payload.get("sellingIncludesGst"):
            project = basic
            gst_amt = round(project * gst_pct / (100 + gst_pct), 2)
            basic_ex = round(project - gst_amt, 2)
        else:
            basic_ex = round(basic, 2)
            gst_amt = round(basic_ex * gst_pct / 100.0, 2)
            project = round(basic_ex + gst_amt, 2)

    total_rows = None
    if isinstance(commercial, dict):
        try:
            from WEOS.factory.quote_commercial import format_commercial_totals_rows

            money_rows = format_commercial_totals_rows({**commercial, "sliding": {}, "casement": {}, "other": {}})
            total_rows = [(f"{label}:", format_amount(value))
                          for label, value in summary_rows(lines) + money_rows if label != "Grand total"]
        except Exception:
            pass
    if total_rows is None:
        try:
            from WEOS.factory.line_kind import format_qty_totals_lines, quote_qty_breakdown

            qty_lines = format_qty_totals_lines(quote_qty_breakdown(lines), fallback_qty=total_qty)
        except Exception:
            qty_lines = [f"Items: {total_qty} Nos"]
        total_rows = [(f"Total Area: {total_area:.2f} Sq.Ft.", "")]
        total_rows.extend((row, "") for row in qty_lines)
        total_rows += [("Basic / Project Value:", money_text(basic_ex)), (f"GST @ {gst_pct:g}%:", money_text(gst_amt))]

    from WEOS.factory.window_weight import format_weight_kg, project_known_weight

    load = project_known_weight(lines)
    from WEOS.factory.line_addons import is_line_cancelled

    import math

    added_kg = 0.
    for line in lines:
        if not _is_skylight_quote(line) or is_line_cancelled(line):
            continue
        quote = line.get("gate") or (line.get("options") or {}).get("gateQuote") or {}
        roof = quote.get("skylight") or {}
        weights = quote.get("weight") or {}
        try:
            qty = float(line.get("qty", line.get("quantity", 1)))
            if not math.isfinite(qty) or qty <= 0 or not qty.is_integer():
                continue
            design = roof.get("designWeight") or {}
            measured_qty = float(quote.get("qty") or 0)
            metal_total = float(weights.get("totalKg") or 0)
            metal_unit = metal_total / measured_qty if metal_total > 0 and measured_qty > 0 else float(weights.get("unitKg") or 0)
            known_design = float(design.get("unitKg") or 0)
            delta = known_design - metal_unit if known_design > 0 else float(roof.get("glassWeightKg") or 0)
            if math.isfinite(delta) and delta > 0:
                added_kg += delta * qty
            if design.get("complete") is True and math.isfinite(known_design) and known_design > 0:
                load["incompleteQty"] = max(0, load["incompleteQty"] - int(qty))
        except (TypeError, ValueError, OverflowError):
            continue
    if added_kg > 0:
        load["knownKg"] = (load["knownKg"] or 0.) + added_kg
    if load["knownKg"] is not None:
        partial = bool(load["incompleteQty"])
        estimated = bool(load.get("estimatedGeometry"))
        value = format_weight_kg(load["knownKg"], partial=partial, estimated=estimated)
        label = " (partial estimate)" if partial and estimated else " (known partial)" if partial else ""
        total_rows.append(("Total weight (unpacked):", value + label))

    # All subtotal, tax, weight and final-value rows share the same page.
    if previous_partition_page or y - (42 + 12 * len(total_rows)) < bottom_limit:
        y = next_items_page(show_design=False)
    y -= 8
    c.setFillColorRGB(*primary)
    set_font(c, 9, bold=True)
    c.drawString(M, y, "TOTALS")
    y -= 14
    c.setFillColorRGB(0, 0, 0)
    set_font(c, 8)
    for label, value in total_rows:
        c.drawString(M, y, label)
        if value:
            c.drawRightString(W - M, y, value)
        y -= 12
    y -= 4
    set_font(c, 12, bold=True)
    c.setFillColorRGB(*accent)
    c.drawString(M, y, "Grand Total")
    c.drawRightString(W - M, y, format_amount(money_text(project)))
    c.setFillColorRGB(0, 0, 0)

    set_font(c, 7)
    c.setFillColorRGB(0.5, 0.5, 0.5)
    c.drawString(M, M / 2 + 8, f"Computer generated document - powered by CutList - page {page_no}")
    c.showPage()
    page_no += 1

    # Dedicated sharp CAD annexure sheets for shared-screen products only.
    # Landscape pages keep vector design in the upper 80% and public specs
    # with the exact same existing commercial display values in the bottom 20%.
    from WEOS.factory.shared_screen_cad import rl_scenes, draw_pdf_sheet
    for line_index, line in enumerate(lines):
        if is_line_cancelled(line):
            continue
        screen=(line.get("options") or {}).get("gateQuote") or line.get("gate") or {}
        if not screen.get("sharedPrivacyScreen"):
            continue
        for sheet in rl_scenes(screen):
            c.setPageSize((H,W))
            set_font(c,10,bold=True)
            c.setFillColorRGB(*primary)
            c.drawString(M,W-M+3,f"CAD DESIGN ANNEXURE · {qid}")
            draw_pdf_sheet(c, sheet, screen, H, W, M,
                           commercial=screen_annexure_rows.get(line_index),
                           reserve_header=18, font_setter=set_font)
            set_font(c,8)
            c.drawString(M,10,f"Nominal design / site verification HOLD · page {page_no}")
            c.showPage()
            page_no+=1
    c.setPageSize(page)

    # —— Terms page ——
    text_w = W - 2 * M
    c.setFillColorRGB(*primary)
    set_font(c, 14, bold=True)
    c.drawString(M, H - (M + 14), "Terms & Conditions")
    # Precedence: per-quote override → template block → Company Setup default → built-in.
    terms_text = str(payload.get("terms") or "").strip()
    if not terms_text:
        for b in template.get("blocks") or []:
            if b.get("type") == "terms":
                terms_text = str(b.get("text") or "").strip()
                break
    if not terms_text:
        terms_text = str(branding.get("terms") or "").strip()
    if not terms_text:
        terms_text = (
            "1. Specs & sizes may differ 7–9 mm after site measurement.\n"
            "2. Pricing Ex-Works unless noted. GST extra as applicable.\n"
            "3. Payment as agreed. Order confirmation required.\n"
            "4. Delivery typically 3+ weeks from confirmation.\n"
            "5. Quotation valid 15 days.\n"
            "6. Warranty: profile manufacturing defects as per policy."
        )
    if payload.get("paymentTerms"):
        terms_text += "\n\n**Agreed payment and delivery schedule**\n" + str(payload["paymentTerms"])
    y = H - (M + 40)
    terms_bottom = M + 48

    def _terms_footer():
        set_font(c, 7)
        c.setFillColorRGB(0.5, 0.5, 0.5)
        c.drawString(M, M / 2 + 8, f"Computer generated document - powered by CutList - page {page_no}")
        c.setFillColorRGB(0, 0, 0)

    def _terms_new_page():
        nonlocal page_no, y
        _terms_footer()
        c.showPage()
        page_no += 1
        y = H - (M + 14)
        c.setFillColorRGB(*primary)
        set_font(c, 11, bold=True)
        c.drawString(M, y, "Terms & Conditions (continued)")
        y -= 18
        c.setFillColorRGB(0, 0, 0)
        set_font(c, 9)
        return y

    c.setFillColorRGB(0, 0, 0)
    set_font(c, 9)
    y = _flow_paragraphs(
        c, terms_text, x=M, y=y, max_width=text_w, font_size=9, line_h=13,
        bottom=terms_bottom, set_font=set_font, on_new_page=_terms_new_page, para_gap=4.0,
    )

    # —— Bank details (from Company Setup) ——
    bank = _bank_details_for_print(str(branding.get("bankDetails") or "").strip())
    if bank:
        if y < terms_bottom + 50:
            y = _terms_new_page()
        y -= 18
        c.setFillColorRGB(*primary)
        set_font(c, 11, bold=True)
        c.drawString(M, y, "Bank Details")
        y -= 15
        c.setFillColorRGB(0, 0, 0)
        set_font(c, 9)
        y = _flow_paragraphs(
            c, bank, x=M, y=y, max_width=text_w, font_size=9, line_h=13,
            bottom=terms_bottom, set_font=set_font, on_new_page=_terms_new_page, para_gap=4.0,
        )

    # Reserve the whole sign-off section on one page.
    signoff_top = M + 175
    if y < signoff_top + 12:
        _terms_new_page()

    signature_width = min(172, (text_w - 32) / 2)
    customer_x = W - M - signature_width
    signature_y = signoff_top - 54
    set_font(c, 9, bold=True)
    c.setFillColorRGB(*primary)
    c.drawString(M, signoff_top, "For " + company)
    c.drawString(customer_x, signoff_top, "Customer Acceptance")
    _draw_doc_image(doc_images.get("companySignature") or doc_images.get("companyStamp"),
                    M, signoff_top - 10, signature_width, 38)
    c.setStrokeColorRGB(0.55, 0.55, 0.55)
    c.setLineWidth(0.5)
    for x, caption in ((M, "Authorized Signatory"), (customer_x, "Customer Signature / Date")):
        c.line(x, signature_y, x + signature_width, signature_y)
        set_font(c, 8)
        c.setFillColorRGB(0.22, 0.22, 0.22)
        c.drawString(x, signature_y - 13, caption)

    # Keep the QR and its full caption inside the left signature column.
    try:
        from WEOS.factory.pdf_qr import draw_quote_qr

        qr_x = M + (signature_width - 64) / 2
        draw_quote_qr(c, payload, x=qr_x, y=M + 13, size=64, label="Scan to view, accept or reject quote")
    except Exception:
        pass

    # Six catalogue links fit under the customer signature, opposite the QR.
    # This block is part of the customer quote only, not any workshop PDF.
    categories = (
        ("Windows", "/products/aluminium-windows"),
        ("Pergolas", "/products/pergola"),
        ("Railings", "/products/glass-railing"),
        ("Grills", "/products/grills"),
        ("Louvers", "/products/metal-louvers"),
        ("Shower Partitions", "/products/shower-partitions"),
    )
    service_x = W / 2
    service_top = M + 83
    set_font(c, 9, bold=True)
    c.setFillColorRGB(*primary)
    c.drawString(service_x, service_top, "Explore our product ranges")
    column = (W - M - service_x) / 2
    set_font(c, 8)
    c.setFillColorRGB(0.11, 0.31, 0.49)
    show_icons = _owner_catalogue_icons(payload.get("companyGst"))
    for i, (label, path) in enumerate(categories):
        link_x = service_x + (i % 2) * column
        link_y = service_top - 14 - (i // 2) * 13
        label_x = link_x
        if show_icons:
            _draw_catalogue_icon(c, label, link_x, link_y - 2)
            label_x += 16
        c.drawString(label_x, link_y, label)
        width = c.stringWidth(label, c._fontname, 8)
        c.linkURL("https://woodenmax.in" + path, (link_x, link_y - 2, label_x + width, link_y + 8),
                  relative=0, thickness=0)

    _terms_footer()
    c.showPage()
    c.save()
    return buf.getvalue()
