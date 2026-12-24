"""A plain, price-free A4 drawing sheet from the current gate calculation."""
from collections import Counter
from io import BytesIO
import math
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from WEOS.factory.gate_fixing_detail import gate_fixing_section_svg, gate_svg_without_fixing_section
from WEOS.factory.image_engine import svg_to_rl_drawing
from WEOS.factory.powder_finishes import draw_pdf_chip, powder_finish


def gate_drawing_pdf(quote, svg):
    if quote.get("sharedPrivacyScreen"):
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import landscape
        from reportlab.graphics import renderPDF
        from WEOS.factory.shared_screen_cad import rl_scenes
        buffer=BytesIO()
        pw,ph=landscape(A4)
        c=canvas.Canvas(buffer,pagesize=(pw,ph))
        c.setTitle("Shared-screen CAD drawings — nominal HOLD")
        for i,drawing in enumerate(rl_scenes(quote),1):
            ratio=min((pw-44)/drawing.width,(ph-46)/drawing.height)
            c.saveState()
            c.translate((pw-drawing.width*ratio)/2,(ph-drawing.height*ratio)/2)
            c.scale(ratio,ratio)
            renderPDF.draw(drawing,c,0,0)
            c.restoreState()
            c.setFont("Helvetica",8)
            c.drawString(22,12,f"Nominal design — verify site and structural fixings before fabrication | Sheet {i}")
            c.showPage()
        c.save()
        return buffer.getvalue()
    out = BytesIO()
    ink = colors.HexColor("#17382e")
    body = ParagraphStyle("drawing", fontName="Helvetica", fontSize=9, leading=12, textColor=ink)
    title = ParagraphStyle("drawing title", parent=body, fontName="Helvetica-Bold", fontSize=19, leading=23)
    small = ParagraphStyle("drawing small", parent=body, fontSize=8, leading=11)
    text = lambda x, style=body: Paragraph(escape(str(x)), style)
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=32, rightMargin=32, topMargin=29, bottomMargin=29,
                            title="CutList Gate / Grill Drawing")
    width = doc.width - 12
    qty = quote["qty"]
    coat = powder_finish(quote["coating"]["finish"])
    roof = quote.get("skylight")
    header_lines = [text((roof.get("designName") or "Pergola / Skylight") if roof else str(quote["bayType"]).replace("_", " ").title(), title), Spacer(1, 5),
                    text(f'Opening: {quote["widthMm"]:g} × {quote["heightMm"]:g} mm   |   Qty {qty:g}')]
    if coat:
        header_lines.append(text("Coating: " + coat["shadeLabel"] + " · " + coat["finish"], small))
        class Chip(Flowable):
            width = height = 15 * mm
            def draw(self):
                draw_pdf_chip(self.canv, coat, 0, 0, self.width)
        head = Table([[header_lines, Chip()]], colWidths=[width - 15 * mm - 9, 15 * mm + 9], hAlign="LEFT")
        head.setStyle(TableStyle([("VALIGN", (0,0), (-1,-1), "TOP"), ("LEFTPADDING", (0,0), (-1,-1), 0),
                                  ("RIGHTPADDING", (0,0), (-1,-1), 0), ("TOPPADDING", (0,0), (-1,-1), 0)]))
        story = [head, Spacer(1, 7)]
    else:
        if quote["coating"].get("enabled") is not False:
            header_lines.append(text("Coating: " + str(quote["coating"].get("label") or quote["coating"]["finish"]).replace("_", " "), small))
        story = header_lines + [Spacer(1, 7)]
    if quote.get("patternFits") is False:
        story += [text("DESIGN PREVIEW ONLY. Adjust the infill gap or profile before fabrication."), Spacer(1, 6)]
    if roof and roof.get("panes"):
        from WEOS.factory.iron_skylight_view import roof_sketch

        svg = roof_sketch(quote, pdf_layout=True)
    drawing = svg_to_rl_drawing(gate_svg_without_fixing_section(svg))
    if not drawing or not drawing.width or not drawing.height:
        raise ValueError("No printable design for this opening.")
    ratio = min(width / drawing.width, 370 / drawing.height)
    drawing.scale(ratio, ratio)
    drawing.width *= ratio
    drawing.height *= ratio
    drawing.hAlign = "CENTER"
    story.extend([drawing, Spacer(1, 9)])
    track = quote.get("track")
    if track:
        section = svg_to_rl_drawing(gate_fixing_section_svg(track))
        if section and section.width and section.height:
            fit = width / section.width
            section.scale(fit, fit)
            section.width *= fit
            section.height *= fit
            section.hAlign = "CENTER"
            story.extend([section, Spacer(1, 9)])
    cuts = [c for c in quote["cuts"] if c.get("pieces", 0) > 0]
    total = float(quote["weight"]["totalKg"])
    if roof:
        from WEOS.factory.iron_skylight_view import skylight_spec_rows, skylight_pane_rows, skylight_design_weight_rows
        story.extend(text(f"{key}: {value}", small) for key, value in skylight_spec_rows(quote))
        weight_rows = skylight_design_weight_rows(quote)
        if weight_rows:
            story.extend(text(f"{key}: {value}",small) for key,value in weight_rows)
        else:
            story.append(text(f"Calculated metal weight: {total/qty:.2f} kg per opening", small))
        profile_counts = Counter()
        for c in cuts:
            role = ("outer frame" if str(c.get("memberRole") or "").startswith("outer")
                    else str(c.get("axis") or "grid").lower()+" inner")
            profile_counts[role] += c["pieces"]
        if profile_counts:
            summary = " · ".join(f"{role} {pieces:g} pc" for role,pieces in profile_counts.items())
            story.append(text("Frame and grid per opening: " + summary,small))
        dims = [[text("Grid cell",small),text("Glass / access dimensions per opening",small)]]
        dims.extend([text(key,small),text(value,small)] for key, value in skylight_pane_rows(quote))
        panes = Table(dims,colWidths=[width*.19,width*.81],repeatRows=1,hAlign="LEFT")
        panes.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e4eeea")),
                                    ("VALIGN",(0,0),(-1,-1),"TOP"),("BOTTOMPADDING",(0,0),(-1,-1),4)]))
        story.extend([Spacer(1,7),panes,Spacer(1,6),text(
            "Layout and quantities only. Confirm overhead glass, support, overhang, drainage and hardware before fabrication.",small)])
    elif total > 0 and math.isfinite(total):
        partial = any(c.get("usedKg") is None for c in cuts)
        kg = lambda n: ("At least " if partial else "") + f"{(math.floor(n*100)/100 if partial else n):,.2f} kg"
        story += [text(f"Calculated metal weight: {kg(total / qty)} / unit · {kg(total)} total"),
                  text(f"Planning metal weight (+20%): {kg(total * 1.2)} total. Not a measured weight.", small)]
        if partial:
            story.append(text("Some material weights are missing; the planning figure also excludes them.", small))
    else:
        story.append(text("Metal weight unavailable for this design.", small))
    if not roof:
        story.append(Spacer(1, 12))
        story.append(text("Materials and hardware", title))
        story.append(Spacer(1, 6))

        materials = Counter()
        for c in cuts:
            a, b = c.get("startAngle"), c.get("endAngle")
            if a is None:
                a = b = 45 if c.get("endCut") == "mitre" else 90 if c.get("endCut") in ("butt", "square") else None
            angles = f"{a}° / {b}°" if a is not None else "—"
            profile = str(c.get("sectionName") or c.get("sectionId") or "Profile")
            materials[(profile, str(c.get("material") or "").upper(), float(c["cutLengthMm"]), angles)] += c["pieces"] * qty
        data = [[text(c, small) for c in ("Profile / hardware", "Material", "Cut / ends", "Total qty")]]
        for (profile, material, length, angles), count in materials.items():
            data.append([text(profile, small), text(material or "—", small),
                         text(f"{length:g} mm · {angles}", small), text(f"{count:g} pc", small)])
        for hw in quote.get("hardware") or ():
            if hw.get("qty", 0) > 0:
                item_unit = hw.get("unit") or ("set" if hw.get("isPackage") else "pc")
                data.append([text(hw.get("name") or "Hardware", small), text("Hardware", small), text("—", small),
                             text(f'{hw["qty"] * qty:g} {item_unit}', small)])
        if len(data) > 1:
            table = Table(data, colWidths=[width*.43, width*.14, width*.29, width*.14], repeatRows=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#e4eeea")),
                ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f4f7f6")]),
                ("VALIGN", (0,0), (-1,-1), "TOP"),
                ("BOTTOMPADDING", (0,0), (-1,-1), 4),
            ]))
            story.append(table)

    def page_number(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(ink)
        canvas.drawRightString(A4[0] - 32, 16, f"CutList  |  {doc.page}")
    doc.build(story, onFirstPage=page_number, onLaterPages=page_number)
    return out.getvalue()
