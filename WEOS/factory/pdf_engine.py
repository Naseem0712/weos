"""Dual PDF generation — Customer Quotation + Factory Production Package."""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

_log = logging.getLogger("weos.pdf_engine")

# Placeholder used when the user never typed a Project Setup name. Print paths
# must not treat this as a real name if a saved project name exists.
_PLACEHOLDER_PROJECT_NAME = re.compile(r"^weos\s+project$", re.I)


def is_placeholder_project_name(value: Any) -> bool:
    raw = str(value or "").strip()
    return (not raw) or bool(_PLACEHOLDER_PROJECT_NAME.match(raw))


def project_print_name(payload: Mapping[str, Any] | None, *, fallback: str = "CutList Project") -> str:
    """Saved Project Setup name for quote/PDF headers.

    Prefers ``name`` / ``projectName`` on the quote payload. The hardcoded
    ``CutList Project`` string is only used when the user truly never set a name.
    """
    src = payload or {}
    for key in ("name", "projectName", "project_name"):
        raw = str(src.get(key) or "").strip()
        if raw and not _PLACEHOLDER_PROJECT_NAME.match(raw):
            return raw
    for key in ("name", "projectName", "project_name"):
        raw = str(src.get(key) or "").strip()
        if raw:
            return raw
    return fallback


def export_pdf_bytes(builder_name: str, payload: Mapping[str, Any]) -> bytes:
    if builder_name == "factory":
        return build_factory_pdf_bytes(payload)
    return build_customer_pdf_bytes(payload)


def export_pdf(payload: Mapping[str, Any], path: str | Path, *, kind: str = "customer") -> Path:
    path = Path(path)
    path.write_bytes(export_pdf_bytes(kind, payload))
    return path


def build_quote_pdf_bytes(payload: Mapping[str, Any]) -> bytes:
    """Back-compat alias → customer quotation."""
    return build_customer_pdf_bytes(payload)


def build_customer_pdf_bytes(payload: Mapping[str, Any]) -> bytes:
    """Customer PDF — prefer Template Designer JSON, fallback to hardcoded layout."""
    try:
        from WEOS.factory.template_pdf import render_template_pdf

        return render_template_pdf(payload, kind="customer")
    except Exception:
        _log.exception("customer template PDF failed; falling back to reportlab layout")
        try:
            return _customer_reportlab(payload)
        except Exception:
            _log.exception("customer reportlab PDF failed; falling back to minimal text PDF")
            return _minimal_text_pdf("CutList Customer Quotation", payload)


def build_factory_pdf_bytes(payload: Mapping[str, Any]) -> bytes:
    """Factory PDF — a dedicated PRODUCTION package, deliberately distinct from the
    customer quotation: panel schedule, glass sizes, hardware BOM, cut list, weights
    and optimization/nesting — and NO customer pricing/margins.

    The rich reportlab factory renderer is used as the primary path so the output is
    always a proper factory document (never the MAR-QT commercial customer layout).
    If the factory renderer fails, return a safe troubleshooting sheet rather
    than a template which might expose confidential totals.
    """
    try:
        return _factory_reportlab(payload)
    except Exception:
        _log.exception("factory reportlab PDF failed")
        return build_factory_unavailable_pdf(payload)


def build_factory_unavailable_pdf(payload: Mapping[str, Any]) -> bytes:
    # Don't render arbitrary customer/project text when the technical export failed.
    safe_id = str(payload.get("quotationId") or "").strip()
    safe_id = safe_id[:80] if re.fullmatch(r"[A-Za-z0-9/_-]+", safe_id) else ""
    return _minimal_text_pdf("Factory sheet unavailable; regenerate before cutting",
                             {"quotationId": safe_id}, include_total=False)


def _qr_png(data: str, box_size: int = 4) -> bytes | None:
    try:
        import qrcode

        img = qrcode.make(data)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


def _customer_reportlab(payload: Mapping[str, Any]) -> bytes:
    from WEOS.factory.marqt_pdf import render_marqt_pdf
    from WEOS.factory.template_store import default_template

    template = default_template(str(payload.get("brand") or "marqt"), "customer")
    company = payload.get("company") or {}
    branding = payload.get("branding") or {}
    template["branding"] = {
        **template.get("branding", {}),
        **{key: value for key, value in company.items() if value},
        **{key: value for key, value in branding.items() if value},
    }
    return render_marqt_pdf(template, payload)


def _factory_reportlab(payload: Mapping[str, Any]) -> bytes:
    from datetime import datetime, timedelta, timezone
    from math import isfinite
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
    from WEOS.factory.elevation_pdf import draw_line_model_elevation
    from WEOS.factory.line_addons import is_line_cancelled
    from WEOS.factory.line_kind import line_world
    from WEOS.factory.fabrication_notes import CUTTING_VERIFICATION_NOTE

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    left, right, bottom = 38, width - 38, 43
    y = height
    current = ""
    india = timezone(timedelta(hours=5, minutes=30))
    currency = re.compile(r"(?:₹|\bINR\b|\bRs\.?\s*(?=\d)|\$|€|£)\s*[-\d,.]+(?:\s*/\s*[A-Za-z]+)?", re.I)
    price_label = re.compile(r"\b(?:price|rate|cost|amount)\s*[:=]\s*[-\d,.]+(?:\s*/\s*[A-Za-z]+)?", re.I)
    at_rate = re.compile(r"\s+@\s*[-\d,.]+(?:\s*/\s*[A-Za-z]+)?(?:\s*=\s*[-\d,.]+)?")
    sides = {"track vertical":"Track jambs (left / right)", "track top":"Head (top track)",
             "track bottom":"Sill (bottom track)", "track horizontal":"Horizontal track (head / sill)",
             "track left":"Left jamb", "track right":"Right jamb", "shutter handle":"Shutter handle stile",
             "shutter top":"Shutter head", "shutter bottom":"Shutter sill"}

    def obj(value):
        return value if isinstance(value, Mapping) else {}

    def rows(value):
        return [v for v in value if isinstance(v, Mapping)] if isinstance(value, (tuple, list)) else []

    def desc(value):
        if not isinstance(value, (str, int, float)):
            return ""
        value = price_label.sub("", at_rate.sub("", currency.sub("", str(value))))
        return " ".join(value.split())[:650].strip(" ;·")

    def number(value, *, by=1):
        try:
            numeric = float(value) * by
            return f"{numeric:.3f}".rstrip("0").rstrip(".") if isfinite(numeric) else ""
        except (TypeError, ValueError, OverflowError):
            return ""

    def join(*pieces):
        return "  ·  ".join(str(x) for x in pieces if x is not None and x != "")

    def date_label(value):
        if not value:
            return ""
        try:
            stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return (stamp.astimezone(india) if stamp.tzinfo else stamp).strftime("%d-%m-%Y")
        except ValueError:
            return desc(value)

    order = desc(payload.get("orderNumber") or payload.get("orderNo"))
    quote = desc(payload.get("quotationId") or payload.get("quoteNumber"))
    order_date = date_label(payload.get("orderDate") or payload.get("approvedAt"))
    quote_date = date_label(payload.get("quoteDate") or payload.get("createdAt"))
    from WEOS.factory.ledger_store import CONFIRMED_STATUSES
    approved = str(payload.get("status") or "").lower() in CONFIRMED_STATUSES
    if order:
        job_ref = f"Order no.: {order}"
    elif approved and quote and quote.upper() != "DRAFT":
        job_ref = f"Order reference (quote no.): {quote}"
    else:
        job_ref = f"Quote no.: {quote}" if quote and quote.upper() != "DRAFT" else "Draft - no order number"
    printed = datetime.now(india).strftime("%d-%m-%Y")
    date_text = (f"Order date: {order_date}" if order_date else f"Quote date: {quote_date}" if quote_date and quote.upper() != "DRAFT"
                 else f"Print date: {printed}")
    customer = desc(payload.get("customer"))
    address = desc(payload.get("customerAddress"))

    def head():
        nonlocal y
        c.setFont("Helvetica-Bold", 15)
        c.drawString(left, height - 32, "CutList - Factory Production Sheet")
        y = height - 49
        paragraph(join(job_ref, date_text), font="Helvetica-Bold", size=10)
        paragraph(f"Customer: {customer or 'Not recorded'}", size=9)
        paragraph(f"Address: {address or 'Not recorded'}", size=9)
        c.line(left, y + 3, right, y + 3)
        y -= 12
        paragraph(CUTTING_VERIFICATION_NOTE, font="Helvetica-Bold", size=8)
        y -= 4

    def page():
        c.setFont("Helvetica", 7)
        c.drawRightString(right, 23, f"Page {c.getPageNumber()}")
        c.showPage()
        head()
        if current:
            paragraph(current + " - continued", font="Helvetica-Bold", size=10)

    def room(required):
        if y - required < bottom:
            page()

    def paragraph(text, *, font="Helvetica", size=9, indent=0):
        nonlocal y
        # Wrap measured text at the printable edge, including long section labels.
        max_width = right - left - indent
        words = str(text).split()
        lines = []
        current_line = ""
        for word in words:
            while stringWidth(word, font, size) > max_width:
                if current_line:
                    lines.append(current_line)
                    current_line = ""
                at = 1
                while at < len(word) and stringWidth(word[:at + 1], font, size) <= max_width:
                    at += 1
                lines.append(word[:at])
                word = word[at:]
            candidate = (current_line + " " + word).strip()
            if current_line and stringWidth(candidate, font, size) > max_width:
                lines.append(current_line)
                current_line = word
            else:
                current_line = candidate
        if current_line:
            lines.append(current_line)
        for value in lines:
            room(size + 3)
            c.setFont(font, size)
            c.setFillColorRGB(.52, .1, .08) if value.startswith("HOLD") else c.setFillColorRGB(.09, .13, .18)
            c.drawString(left + indent, y, value)
            y -= size + 3

    def section(label, data):
        if not data:
            return
        room(25)
        paragraph(label, font="Helvetica-Bold", size=9)
        for value in data:
            paragraph(value, indent=10)

    def identical_cuts(source, item_colour):
        groups = {}
        for shape in source:
            role = desc(shape.get("use") or shape.get("role")).lower().replace("_", " ")
            label = desc(shape.get("sides") or shape.get("roleLabel") or shape.get("position") or role).replace("_", " ")
            side = sides.get(label.lower(), label)
            profile = desc(shape.get("catalogueName") or shape.get("name") or shape.get("sectionId"))
            cut = number(shape.get("lengthM"), by=1000)
            span = number(shape.get("clearSpanMm"))
            joint = desc(shape.get("ends") or shape.get("joint"))
            stock = desc(shape.get("stock"))
            module = desc(shape.get("module"))
            basis = "Outer frame / tracks" if role.startswith(("track", "outer frame", "outer ")) or label.lower().startswith(("outer", "track")) else (
                "Shutter frame" if role.startswith(("shutter", "sash", "door")) or " sash " in f" {label.lower()} " else "Other profiles")
            label_key = side.lower()
            if any(k in label_key for k in ("vertical", "jamb", "stile", "handle")):
                member = "Vertical"
            elif any(k in label_key for k in ("horizontal", "top", "bottom", "head", "sill")):
                member = "Horizontal"
            else:
                member = side
            try:
                pcs = float(shape.get("pcs", shape.get("qty")))
            except (TypeError, ValueError):
                pcs = None
            identity = (basis, module, member, profile, cut, span, joint, stock,
                        desc(shape.get("sectionId")), desc(shape.get("colour")),
                        # Accessories/unknown spans retain their distinct roles.
                        side if not cut or basis == "Other profiles" or pcs is None else "")
            entry = groups.setdefault(identity, [[], 0, False])
            if side and side not in entry[0]:
                entry[0].append(side)
            if pcs is not None and isfinite(pcs):
                entry[1] += pcs
                entry[2] = True
        sections = {name: [] for name in ("Outer frame / tracks", "Shutter frame", "Other profiles")}
        for (basis, module, member, profile, cut, span, joint, stock, _id, _finish, _side), (labels, qty, has_qty) in groups.items():
            qty_text = f"{number(qty)} pcs" if has_qty else "Qty not recorded"
            side = " + ".join(labels) or member
            measure = f"{cut} mm" if cut else f"{span} mm clear span (not saw length)" if span else "Cut length not verified"
            colour_detail = desc(_finish).replace("_", " ")
            if colour_detail.casefold() == item_colour.casefold():
                colour_detail = ""
            sections[basis].append(join(module, side, profile, f"{qty_text} x {measure}", joint,
                                        f"Finish: {colour_detail}" if colour_detail else "", f"Stock: {stock}" if stock else ""))
        return sections

    head()
    project = desc(project_print_name(payload))
    if project and not is_placeholder_project_name(project):
        paragraph(f"Project: {project}", font="Helvetica-Bold", size=10)
    sheet_lines = [ln for ln in rows(payload.get("lines")) if not is_line_cancelled(ln)]
    for index, line in enumerate(sheet_lines, 1):
        current = ""
        if index > 1:
            page()
        room(185)
        design = obj(line.get("designCost"))
        opts = obj(line.get("options"))
        serial = desc(line.get("serial") or line.get("serialLabel") or f"Item {index}")
        pos = desc(line.get("locationName") or line.get("positionName") or opts.get("locationName") or opts.get("positionName"))
        name = desc(line.get("displayName") or line.get("product") or "Product")
        current = join(serial, pos, name)
        y -= 6
        paragraph(current, font="Helvetica-Bold", size=11)
        q = number(line.get("qty", line.get("quantity"))) or "1"
        w = number(line.get("width"))
        h = number(line.get("height"))
        series = desc(line.get("sectionSeries") or opts.get("sectionSeries"))
        world = line_world(line)
        depth = number(line.get("depthMm") or opts.get("depthMm") or obj(line.get("pergola")).get("depth"))
        area = None
        if w and h and world in {"window", "other", "shower", "ventilator", "gate", "louver", "railing", "staircase_railing", "surface", "pergola"}:
            plan_depth = depth if world == "pergola" else h
            if plan_depth and float(w) > 0 and float(plan_depth) > 0:
                area = float(w) * float(plan_depth) / 92903.04
        # Return runs add to the face area; don't substitute glass billing area.
        if world == "shower":
            shower_quote = obj(opts.get("showerQuote"))
            if shower_quote.get("showerRuns"):
                run_areas = [(number(r.get("widthMm")), number(r.get("heightMm"))) for r in rows(shower_quote["showerRuns"])]
                if len(run_areas) > 1 and all(rw and rh for rw, rh in run_areas):
                    area = sum(float(rw)*float(rh) for rw,rh in run_areas)/92903.04
        envelope = f"{w} W x {h} H mm" if w and h else "Opening size unavailable"
        if world == "pergola" and w and depth and h:
            envelope = f"{w} W x {depth} D x {h} H mm"
        paragraph(join(f"Size: {envelope}", f"Qty: {q}", f"Series: {series}" if series else ""),
                  font="Helvetica-Bold", size=10)
        if area is not None:
            paragraph(f"{'Roof plan area' if world == 'pergola' else 'Opening area'}: {area:.2f} sq ft each"
                      f"   |   {area*float(q):.2f} sq ft total", size=10)
        from WEOS.factory.powder_finishes import line_powder
        selected_coat = line_powder(line)
        colour = selected_coat["shadeLabel"] if selected_coat else desc(line.get("colour") or opts.get("colour")).replace("_", " ")
        finish = selected_coat["finish"] if selected_coat else desc(design.get("coatingFinishFamily"))
        brand = desc(design.get("coatingBrand"))
        material = desc(line.get("frameMaterial") or opts.get("frameMaterial"))
        finish_details = join(f"Colour: {colour or 'Not specified'}", f"Finish: {finish}" if finish else "",
                              f"Coating: {brand}" if brand else "", f"Frame material: {material}" if material else "")
        paragraph("Design preview", font="Helvetica-Bold", size=10)

        if line_world(line) == "pergola":
            from WEOS.factory.pergola_engine import calculate, drawing
            from xml.etree import ElementTree

            pg = obj(line.get("pergola")) or calculate(line)
            svg = drawing(pg, allow_draft=False)
            if svg:
                root = ElementTree.fromstring(svg)
                _, _, svg_w, svg_h = map(float, root.get("viewBox").split())
                # Keep the roof plan and all four side views legible; split at
                # the gap between plan and elevations, not through a drawing.
                panels = ([(0, 460), (460, 930), (930, svg_h)] if svg_h > 940
                          else [(0, 460), (460, svg_h)] if svg_h >= 900 else [(0, svg_h)])
                for start, stop in panels:
                    scale = min((right - left) / svg_w, (height - 200) / (stop - start))
                    drawing_h = (stop - start) * scale
                    room(drawing_h + 12)
                    for shape in root:
                        tag = shape.tag.rsplit("}", 1)[-1]
                        if tag == "g" and shape.get("data-role") == "dimension":
                            marks = list(shape)
                            text_mark = next((m for m in marks if m.tag.rsplit("}", 1)[-1] == "text"), None)
                            if text_mark is None or not start <= float(text_mark.get("y")) < stop:
                                continue
                            c.saveState()
                            c.setDash()
                            c.setStrokeColorRGB(.55, .12, .10)
                            c.setFillColorRGB(.55, .12, .10)
                            c.setLineWidth(.55)
                            def dp(mx, my):
                                return left + float(mx) * scale, y - (float(my) - start) * scale

                            for mark in marks:
                                kind = mark.tag.rsplit("}", 1)[-1]
                                if kind == "line":
                                    c.line(*dp(mark.get("x1"), mark.get("y1")), *dp(mark.get("x2"), mark.get("y2")))
                                elif kind == "polyline":
                                    coords = [dp(*pair.split(",")) for pair in mark.get("points").split()]
                                    for u, v in zip(coords, coords[1:]):
                                        c.line(*u, *v)
                                elif kind == "text":
                                    xx, yy = dp(mark.get("x"), mark.get("y"))
                                    c.saveState()
                                    c.translate(xx, yy)
                                    if mark.get("transform"):
                                        c.rotate(90)
                                    c.setFont("Helvetica", max(float(mark.get("font-size")) * scale, 5.5))
                                    c.drawCentredString(0, 0, desc(mark.text))
                                    c.restoreState()
                            c.restoreState()
                            continue
                        if tag not in ("rect", "text") or shape.get("y") is None:
                            continue
                        yy = float(shape.get("y"))
                        if not (start <= yy < stop):
                            continue
                        y_local = yy - start
                        if tag == "rect" and shape.get("data-role"):
                            x, ww, hh = (float(shape.get(k)) for k in ("x", "width", "height"))
                            c.setLineWidth(.55)
                            c.setDash(2, 1) if shape.get("stroke-dasharray") else c.setDash()
                            c.rect(left + x*scale, y - (y_local+hh)*scale, ww*scale, hh*scale, fill=0)
                        elif tag == "text":
                            x = float(shape.get("x"))
                            c.setFont("Helvetica", float(shape.get("font-size"))*scale)
                            c.drawString(left + x*scale, y - y_local*scale, desc(shape.text)[:110])
                    c.setDash()
                    y -= drawing_h + 8
            else:
                paragraph("Pergola drawing unavailable: " + "; ".join(pg.get("errors") or []))
            paragraph(finish_details)
            section("Metal cuts (all quantities on this line)", [
                join(desc(cut["role"]), desc(cut["name"]), f"{cut['pcs']} pcs x {number(cut['lengthMm'])} mm", "90 deg")
                for cut in rows(pg.get("cuts"))
            ])
            section("Roof panel cuts — ESTIMATE ONLY / DO NOT CUT", [
                join(desc(panel["name"]), desc(panel.get("spec")),
                     f"{panel['pcs']} pcs x {number(panel['widthMm'])} x {number(panel['heightMm'])} mm",
                     f"{number(panel['thicknessMm'])} mm thick")
                for panel in rows(pg.get("covers"))
            ])
            section("Stock to order / offcuts", [
                join(desc(group["name"]), f"{group['barCount']} bars x {number(group['stockLengthMm'])} mm",
                     f"Offcut {number(group['offcutMm'])} mm", f"Kerf {number(group['kerfTotalMm'])} mm")
                for group in rows(pg.get("stock"))
            ])
            frame = obj(pg.get("postFrame"))
            if frame:
                fw, fd = frame["width"], frame["depth"]
                def dimensions(key):
                    return f"{number(fw[key])} x {number(fd[key])} mm"
                section("Roof and post dimensions", [
                    f"Roof envelope: {number(pg['width'])} x {number(pg['depth'])} mm",
                    f"Outside post frame: {dimensions('outsideMm')}",
                    f"Post centre spans: {dimensions('centerSpanMm')}",
                    f"Overall clear inside post faces: {dimensions('overallClearMm')}",
                    "Post bays c/c (width): " + ", ".join(f"{number(v)} mm" for v in fw["bayCentresMm"]),
                    "Post bays c/c (depth): " + ", ".join(f"{number(v)} mm" for v in fd["bayCentresMm"]),
                    *[f"{name} centre offsets: " + ", ".join(f"{number(v)} mm" for v in pg.get(key, []))
                      for name,key in (("Main rafter","rafterCentresMm"),("Cross rafter","roofGridCentresMm")) if pg.get(key)],
                ])
            floor = obj(pg.get("floor"))
            if floor and floor.get("areaSqft") is not None:
                section("Floor allowance (not a construction detail)", [
                    join(desc(floor.get("spec")), f"{number(floor['widthMm'])} x {number(floor['depthMm'])} mm",
                         f"{number(floor['areaSqft'])} sq ft total")
                ])
            section("Fixing allowances — confirm details", [
                join(desc(f.get("name")), desc(f.get("spec")), f"{number(f['qty'])} pc")
                for f in rows(pg.get("fixings")) if f.get("qty") is not None
            ])
            section("Before fabrication", [desc(note) for note in pg.get("warnings", [])])
            current = ""
            continue

        # Generate factory elevation from the drawing model, not a customer photo/quote SVG.
        if line_world(line) in {"window", "other"} and w and h:
            # The drawing backend reserves points for plan + three dimension tiers.
            # Give the physical frame its own useful height while retaining the aspect ratio.
            elevation_h = min(128.0, (right - left - 71.0) * float(h) / float(w))
            drawing_h = 101.0 + max(45.0, elevation_h)
            room(drawing_h + 13)
            try:
                drawn = draw_line_model_elevation(c, line, left, y - drawing_h - 4, right - left, drawing_h)
            except Exception:
                drawn = False
                _log.debug("factory elevation unavailable", exc_info=True)
            if drawn:
                y -= drawing_h + 10
                from WEOS.factory.window_weight import window_weight_caption

                caption = window_weight_caption(line)
                if caption:
                    paragraph(caption)
            else:
                paragraph("Elevation unavailable for this item.")
        else:
            # Prefer the same dimensioned model used by the canvas, not an
            # uploaded reference photo, in this internal production sheet.
            drawing_h = 190
            room(drawing_h + 20)
            try:
                from WEOS.factory.marqt_pdf import draw_line_elevation
                technical = {k:v for k,v in line.items() if k not in {"designPhoto","drawingPhoto","photo"}}
                drawn = draw_line_elevation(c, technical, left, y-drawing_h-4, right-left, drawing_h)
            except Exception:
                _log.debug("Could not draw factory item preview", exc_info=True)
                drawn = False
            if drawn:
                y -= drawing_h + 10
            else:
                paragraph("Design preview unavailable. Confirm the approved drawing before fabrication.")

        paragraph(finish_details)
        cfg = obj(opts.get("shower") or line.get("shower"))
        if world == "shower" and cfg.get("showerDesigner") and not cfg.get("partitionConfig"):
            try:
                from WEOS.factory.shower_workshop import shower_workshop_row
                shop = shower_workshop_row(line, cfg, include_elevations=False)
            except (TypeError, ValueError, KeyError):
                shop = {}
            if shop:
                if not shop.get("geometryVerified"):
                    section("HOLD - do not cut", [desc(x) for x in shop.get("incomplete") or []] or ["Confirm workshop geometry."])
                section("Profiles - cut list (for one opening)", [
                    join(desc(m.get("position")), desc(m.get("role")), desc(m.get("name")),
                         f"{number(m.get('pcs'))} pc x {number(m.get('lengthMm'))} mm" if m.get("cutVerified") else "HOLD - cut length not verified",
                         desc(m.get("ends")))
                    for m in rows(shop.get("materials"))
                ] or ["No metal profiles required or recorded."])
                glazing = obj(shop.get("glass"))
                section("Glass - cut sizes (for one opening)", [
                    desc(glazing.get("name")),
                    *[join(desc(p.get("position")),
                           "HOLD - verify pane template" if p.get("templateRequired") else
                           f"{number(p.get('widthMm'))} x {number(p.get('heightMm'))} mm",
                           f"{number(p.get('qty') or 1)} pc") for p in rows(glazing.get("panes"))],
                ])
                section("Hardware (for one opening)", [join(desc(x.get("name")), f"{number(x.get('qty'))} {desc(x.get('unit'))}")
                                                      for x in rows(shop.get("hardware"))] or ["No hardware recorded."])
                current = ""
                continue

        if world in {"gate", "louver"}:
            # Gates use their own engine, not the window cutList schema.
            gate = obj(opts.get("gateQuote") or line.get("gate"))
            cuts = rows(gate.get("cuts"))
            if cuts:
                if gate.get("geometryVerified") is not True:
                    paragraph("HOLD - indicative gate cuts. Fabricator must confirm geometry, joints and installation before cutting.")
                grouped = {}
                for cut in cuts:
                    if not cut.get("pieces") or not cut.get("cutLengthMm"):
                        continue
                    angles = [cut.get("startAngle"), cut.get("endAngle")]
                    end = (" / ".join(f"{a} deg" for a in angles)
                           if all(a is not None for a in angles) else
                           {"mitre":"45 deg / 45 deg", "butt":"90 deg / 90 deg", "square":"90 deg / 90 deg"}.get(cut.get("endCut"), "Verify joint"))
                    ident = (desc(cut.get("sectionName") or cut.get("sectionId")),
                             desc(cut.get("memberRole")).replace("_", " "),
                             number(cut["cutLengthMm"]), end)
                    grouped[ident] = grouped.get(ident, 0) + int(cut["pieces"])
                section("Profile cut list (for one opening)", [
                    join(profile, role, f"{count} pcs x {length} mm", ends)
                    for (profile, role, length, ends), count in grouped.items()
                ] or ["No verified section cuts available."])
                section("Hardware (for one opening)", [
                    join(desc(item.get("name")), f"{number(item.get('qty'))} pc")
                    for item in rows(gate.get("hardware")) if item.get("qty")
                ])
                current = ""
                continue

        from WEOS.factory.quote_item_snapshot import product_id_of

        minimul = "minimul" in {str(line.get("sectionSeries") or "").lower(), str(product_id_of(line) or "").lower()}
        verified_minimul = not minimul or design.get("geometryVerified") is True
        from WEOS.factory.c50_workshop import build_casement_workshop_plan

        from WEOS.factory.layout_options import normalize_partitions
        line_opts = obj(line.get("options"))
        external_fixed = any(p["role"] in {"fix", "fixed"} for p in
                             normalize_partitions(line.get("partitions") or line_opts.get("partitions")))
        raw_layout = line.get("casementLayout") or line_opts.get("casementLayout")
        from WEOS.factory.mixed_casement_slider import has_sliding_bay
        mixed_bay = bool(design.get("mixedCasementBay") or has_sliding_bay(raw_layout))
        c50 = None if external_fixed or mixed_bay else build_casement_workshop_plan(line)
        if (external_fixed and not design.get("externalFixedModules")) or (mixed_bay and not design.get("mixedCasementBay")):
            # Do not print an older full-opening mixed job's manufacturing cuts.
            from WEOS.factory.design_cost import compute_design_cost
            try:
                design = obj(compute_design_cost(line))
            except Exception:
                design = {}
        if c50:
            paragraph(f"Workshop profile set: {c50['profileSet']}. Verify profiles against the job.")
            for check in c50["checks"]:
                paragraph(check)
        section_rows = []
        partition_quote = obj(line_opts.get("showerQuote"))
        if partition_quote.get("customLayoutChecks"):
            paragraph("HOLD – custom divider dimensions and shaped glass need a confirmed workshop template.")
        grouped_cuts = identical_cuts(c50["cuts"] if c50 else rows(design.get("profiles")) if verified_minimul else [], colour)
        has_grouped_cuts = any(grouped_cuts.values())
        if not has_grouped_cuts and verified_minimul and not c50 and not (external_fixed or mixed_bay):
            for cut in rows(line.get("cutList")):
                n = number(cut.get("quantity", cut.get("qty")))
                length = number(cut.get("length_mm", cut.get("lengthMm")))
                profile = desc(cut.get("profile") or cut.get("name"))
                angle = number(cut.get("cut_angle"))
                section_rows.append(join(desc(cut.get("side") or cut.get("position")), profile,
                                         f"{n} pcs x {length} mm" if n and length else "",
                                         f"Angle: {angle} deg" if angle else "",
                                         "Estimate – verify template" if cut.get("templateRequired") else "",
                                         "Projecting collar: square (90 deg)" if cut.get("collarSquare") else ""))
        gh = design.get("gulfHeightSetup") or {}
        if gh:
            s35_label = "Prestige" if gh.get("series")=="35mm_prestige" else "Gulf"
            deduction_note = (f"Total deduction {gh['shutterDeductionMm']:g} mm "
                              "(70 mm standard inclusive; adjusted for actual track depths). "
                              if gh.get("version")==3 else
                              f"Total deduction {gh['shutterDeductionMm']:g} mm (48 mm measured standard including 5 mm rail; 58 mm sash face). DGU glass height = shutter height minus 90 mm. " if gh.get("version")==4 else
                              f"Top {gh['topTrackMm']:g} minus insertion {gh['topInsertionMm']:g} + bottom {gh['bottomTrackMm']:g} + rail {gh['railMm']:g} "
                              f"= {gh['shutterDeductionMm']:g} mm; ")
            paragraph(f"{s35_label} height: opening minus {gh['outerMarginMm']:g} mm installation margin = "
                      f"{gh['outerHeightMm']:g} mm outer. " + deduction_note +
                      f"shutter vertical {gh['shutterVerticalMm']:g} mm. "
                      "Shutter width and glass bite require separate verification.", font="Helvetica-Bold")
            if gh.get("version") in (2, 3, 4):
                paragraph(f"Outer width {gh['outerWidthMm']:g} mm - (18+18) = {gh['horizontalTrackMm']:g} mm "
                          "top/bottom track. " + ("" if gh.get("version") in (3, 4) else "Actual rail 3 mm + 2 mm height clearance; ") + "Rail seat HOLD.",
                          font="Helvetica-Bold")
        if design.get("geometryVerified") is False or any("fallback" in str(x) for x in design.get("costIssues") or []):
            paragraph("Check frame and sash cut sizes against the selected series before cutting.")
        for issue in design.get("costIssues") or []:
            if "bottom rail run length" in str(issue).lower():
                paragraph("HOLD - bottom rail cut length needs confirmation.", font="Helvetica-Bold")
                break
        if (external_fixed or mixed_bay) and not design.get("geometryVerified"):
            paragraph("DO NOT CUT - confirm the mixed modules, profiles and joining tube.")
            for issue in design.get("costIssues") or []:
                paragraph(str(issue))
        if has_grouped_cuts:
            paragraph("Profile cut list - quantities for one opening", font="Helvetica-Bold", size=10)
            for title, specs in grouped_cuts.items():
                section(title, specs)
        else:
            section("Profile cut list (as recorded)", section_rows or ["No verified section cuts available."])

        from WEOS.factory.workshop_export import pane_areas
        glass = obj(design.get("glass"))
        pack = desc(glass.get("packName") or glass.get("name") or line.get("glassName") or opts.get("glass"))
        if c50 and c50.get("glazingUnit"):
            pack = join(pack or desc(line.get("glass")), c50["glazingUnit"])
        thick = number(glass.get("thicknessMm"))
        glass_rows = [join(pack, f"Thickness {thick} mm" if thick else "",
                           f"Tint: {desc(glass.get('colour'))}" if glass.get("colour") else "")] if pack else []
        panes = c50["panes"] if c50 else rows(glass.get("panes"))
        total_area = 0.0
        line_qty = float(q)
        if not verified_minimul:
            panes = []
            glass_rows.append("HOLD - MINIMUL glass cut sizes are not verified. Confirm the series deductions before cutting.")
        elif panes:
            for i, pane in enumerate(panes, 1):
                pw, ph = number(pane.get("widthMm")), number(pane.get("heightMm"))
                pieces = float(number(pane.get("qty")) or 1) * line_qty
                each, total = pane_areas(pw, ph, pieces)
                if total is not None:
                    total_area += total
                    label = desc(pane.get("position")) or f"Pane {i}"
                    glass_rows.append(f"{label}: {pw} x {ph} mm · {pieces:g} pc · {each:.3f} sq ft/pc · {total:.3f} sq ft")
        elif not minimul and not c50:
            for pane in rows(line.get("glass")):
                pw, ph = number(pane.get("width")), number(pane.get("height"))
                n, th = number(pane.get("qty")), number(pane.get("thicknessMm"))
                each, total = pane_areas(pw, ph, n or line_qty)
                if total is not None:
                    total_area += total
                    if pane.get("cutAreaMm2"):
                        total_area -= total
                        each = float(pane["cutAreaMm2"]) / 304.8**2
                        total = each * float(n or line_qty)
                        total_area += total
                    glass_rows.append(join(desc(pane.get("panel") or ""), desc(pane.get("zone") or ""),
                                           desc(pane.get("name")), f"{pw} x {ph} mm",
                                           "Stock blank – template required" if pane.get("templateRequired") else "",
                                           f"{th} mm thick" if th else "", f"Listed qty {n}" if n else "",
                                           f"{each:.3f} sq ft/pc", f"{total:.3f} sq ft"))
        if total_area:
            glass_rows.append(f"Glass total for this item: {total_area:.3f} sq ft")
        if c50 and c50.get("glassKgPerWindow") is not None:
            kg = c50["glassKgPerWindow"]
            glass_rows.append(f"Glass only (unpacked): {kg:.3f} kg/window · {kg * line_qty:.3f} kg for this item")
        if not c50 and ("linked" in str(glass.get("areaBasis") or "") or "nominal" in str(glass.get("areaBasis") or "")):
            glass_rows.append("Glass sizes use linked or nominal geometry. Verify against the actual profile before cutting.")
        section("Glass (pane sizes in mm)", glass_rows or ["No glass sizes recorded."])

        mesh_rows = []
        for mesh in rows(design.get("meshLines")):
            mesh_name = desc(mesh.get("catalogueName") or mesh.get("name"))
            n = number(mesh.get("pcs"))
            mesh_rows.append(join(mesh_name, f"{n} pcs" if n else ""))
            for cut in rows(mesh.get("fabricCutsMm")):
                mw, mh = number(cut.get("widthMm")), number(cut.get("heightMm"))
                if mw and mh:
                    mesh_rows.append(f"Fabric: {mw} x {mh} mm")
        if mesh_rows and not obj(design.get("mesh")).get("fabricVerified"):
            mesh_rows.append("Verify fabric sizes on the actual sash before cutting.")
        section("Mesh (per item)", mesh_rows)

        railing = obj(opts.get("railingQuote") or line.get("railing"))
        design_hardware = rows(design.get("hardware"))
        hardware = design_hardware or rows(railing.get("bomDetails") or railing.get("items")) or rows(line.get("bom")) or rows(line.get("hardware"))
        hardware_rows = []
        for item in hardware:
            label = desc(item.get("catalogueName") or item.get("item") or item.get("label") or item.get("name") or item.get("key"))
            qty = number(item.get("qty", item.get("quantity")))
            size = desc(item.get("sizeMm") or item.get("size"))
            brand_name = desc(item.get("brand"))
            if brand_name and label.casefold().startswith(brand_name.casefold() + " "):
                brand_name = ""
            hardware_rows.append(join(label, f"{qty} {desc(item.get('unit'))}".strip(), brand_name,
                                      f"Size: {size}" if size else "", desc(item.get("colour") or item.get("color")),
                                      desc(item.get("grade")), desc(item.get("remarks"))))
        section("Hardware (for one opening)" if design_hardware else "Hardware / materials (as listed)",
                hardware_rows or ["No hardware list recorded."])
        current = ""

    opt = obj(payload.get("optimization"))
    from WEOS.factory.c50_workshop import workshop_series
    if opt and any(workshop_series(ln) for ln in sheet_lines):
        paragraph("Stock optimization omitted: the commercial nest does not use these casement workshop cuts.")
        opt = {}
    if opt:
        alu, glass = obj(opt.get("aluminium")), obj(opt.get("glass"))
        section("Stock and optimization", [
            join(f"Aluminium: {number(alu.get('newBars')) or '0'} new bars", f"Waste: {number(alu.get('wastePercent')) or '0'}%"),
            f"Glass sheets: {number(glass.get('sheetsNeeded')) or '0'}",
        ])
        section("Purchase list (quantities only)", [
            join(desc(item.get("item")), number(item.get("qty")), desc(item.get("unit")))
            for item in rows(opt.get("purchaseList"))
        ])
    wsum = obj(obj(payload.get("combined")).get("weight"))
    pieces_kg = [float(number(wsum.get(k)) or 0) for k in ("aluminiumKg", "glassKg", "hardwareKg")]
    if wsum and abs(sum(pieces_kg) - float(number(wsum.get("totalKg")) or 0)) <= .05:
        weights = []
        hardware = number(wsum.get("hardwareKg"))
        hardware_known = hardware not in ("", "0")
        for label, field in (("Aluminium", "aluminiumKg"), ("Glass", "glassKg"),
                             ("Hardware", "hardwareKg"), ("Total", "totalKg")):
            measured = number(wsum.get(field))
            if measured in ("", "0"):
                weights.append(f"{label}: not recorded")
            elif label == "Total" and not hardware_known:
                weights.append(f"Recorded subtotal: {measured} kg (hardware weight not recorded)")
            else:
                weights.append(f"{label}: {measured} kg")
        section("Calculated weight summary", [join(*weights)])
    if not sheet_lines:
        paragraph("No active items on this quote.")
    c.setFont("Helvetica", 7)
    c.drawRightString(right, 23, f"Page {c.getPageNumber()}")
    c.save()
    return buf.getvalue()


def _minimal_text_pdf(title: str, payload: Mapping[str, Any], *, include_total: bool = True) -> bytes:
    price = payload.get("price") or {}
    lines = [title, f"Project: {project_print_name(payload)}", f"Quote: {payload.get('quotationId') or ''}"]
    if include_total:
        lines.append(f"Total: {price.get('total', 0)}")
    def literal(value):
        value = " ".join(str(value).split()).encode("latin-1", errors="replace").decode("latin-1")
        return value.replace(chr(92), chr(92)*2).replace("(", chr(92)+"(").replace(")", chr(92)+")")
    content = "BT /F1 12 Tf 50 750 Td " + " 0 -17 Td ".join(f"({literal(value)}) Tj" for value in lines) + " ET"
    objects = [
        "1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n",
        "2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n",
        "3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources<< /Font<< /F1 5 0 R >> >> >>endobj\n",
        f"4 0 obj<< /Length {len(content)} >>stream\n{content}\nendstream\nendobj\n",
        "5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj.encode("latin-1"))
    xref = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(f"trailer<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1"))
    return bytes(out)
