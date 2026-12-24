"""Native supplier order PDF from the exact Workshop Materials projection.

No calculations, prices or stock substitutions take place in this renderer.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from WEOS.factory.workshop_export import supplier_order_data


def render_supplier_order_pdf(data):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle
    from WEOS.factory.pdf_fonts import ensure_rupee_font

    font, _ = ensure_rupee_font()
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=34, rightMargin=34,
                                 topMargin=40, bottomMargin=42,
                                 title="WEOS Supplier Order List")
    body = ParagraphStyle("order_cell", fontName=font, fontSize=9, leading=12,
                          splitLongWords=1)
    header = ParagraphStyle("order_header", parent=body, fontSize=10, leading=13,
                            textColor=colors.HexColor("#204b49"))
    title = ParagraphStyle("order_title", parent=header, fontSize=17, leading=22,
                           spaceAfter=8, keepWithNext=True)
    sub = ParagraphStyle("order_section", parent=header, fontSize=12, leading=16,
                         spaceBefore=10, spaceAfter=5, keepWithNext=True)
    hold = ParagraphStyle("order_hold", parent=body, textColor=colors.HexColor("#852319"),
                          spaceBefore=4, spaceAfter=4, keepWithNext=True)
    def paragraph(value, style=body):
        return Paragraph(escape(str(value if value not in (None, "") else "—")), style)
    story = [
        paragraph("Supplier Order List", title),
        paragraph(f"Customer: {data.get('customer') or '—'}  |  Print date (IST): {data['date']}"),
        Spacer(1, 5),
    ]
    story.extend(paragraph(warning, hold) for warning in data["warnings"])
    if not data["sections"]:
        story.append(paragraph("HOLD: No supplier material quantities are available."))
    for heading, headers, rows in data["sections"]:
        story.append(paragraph(heading, sub))
        ratios = (0.44, 0.28, 0.15, 0.13) if len(headers) == 4 else (0.67, 0.18, 0.15)
        values = [[paragraph(item, header) for item in headers]]
        values.extend([paragraph(item, hold if item == "HOLD" else body) for item in row]
                      for row in rows)
        table = LongTable(values, colWidths=[document.width * r for r in ratios],
                          repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#edf5f4")),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#b5c9cb")),
            ("LEFTPADDING", (0,0), (-1,-1), 6),
            ("RIGHTPADDING", (0,0), (-1,-1), 6),
            ("TOPPADDING", (0,0), (-1,-1), 4),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ]))
        story.append(table)
    def footer(canvas, doc):
        canvas.setFont(font, 8)
        canvas.setFillColor(colors.HexColor("#526667"))
        canvas.drawString(document.leftMargin, 25, "WEOS | Supplier Order List")
        canvas.drawRightString(A4[0]-document.rightMargin, 25, f"Page {doc.page}")
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    result = buffer.getvalue()
    if not result.startswith(b"%PDF-"):
        raise RuntimeError("Supplier order PDF failed")
    return result


def build_supplier_order_pdf(pack):
    return render_supplier_order_pdf(supplier_order_data(pack))
