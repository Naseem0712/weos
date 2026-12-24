"""Owner-report document renderers for already-authorized public-tool aggregates.

These routines are deliberately pure: they never fetch telemetry, authenticate,
calculate counts, make public tool calls or read workspace/customer records.
The report service supplies the same filtered tables used by the owner panel.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from html import escape
from io import BytesIO
import math
from pathlib import Path
import re
from typing import Any, Mapping

_BRAND = "075E54"
_DARK = "19342E"
_MUTED = "526760"
_PALE = "EBF5F0"
_RULE = "CDDFD5"
_BLUE = "3F6799"
_LIGHT = "F6F9F7"
_LOGO = Path(__file__).resolve().parents[1] / "website" / "plugin" / "logo.png"
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_BAD_SHEET = re.compile(r"[\\/*?:\[\]]")


def _scalar(value: Any) -> Any:
    """Leave numbers numeric, retain safe text, reject nested or raw objects."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return _INVALID.sub("", value)
    raise TypeError("Expected report table scalar")


def _display(value: Any) -> str:
    value = _scalar(value)
    if value is None or value == "":
        return "N/A"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return str(value)


def _metadata(report: Mapping[str, Any]) -> list[tuple[str, str]]:
    filters = report.get("filters") or {}
    return [
        ("Date range (IST)", f"{report.get('startDate') or 'N/A'} to {report.get('endDate') or 'N/A'}"),
        ("Report generated (IST)", str(report.get("generatedAtIst") or "N/A")),
        ("Period", str(filters.get("period") or "Custom / all")),
        ("Source", str(filters.get("traffic") or "All")),
        ("Channel", str(filters.get("channel") or "All")),
    ]


def _notes(report: Mapping[str, Any]) -> list[tuple[str, str]]:
    return [
        (label, str(report[key]))
        for label, key in [
            ("Coverage", "coverageNote"),
            ("Attribution", "attribution"),
            ("Anonymous sessions", "sessionCountMeaning"),
        ]
        if report.get(key)
    ]


def _tables(report: Mapping[str, Any]):
    for table in report.get("tables") or ():
        columns = [_display(c) for c in table["columns"]]
        if not columns:
            continue
        rows: list[list[Any]] = []
        for row in table.get("rows") or ():
            if len(row) != len(columns):
                raise ValueError("Report table row and column count mismatch")
            rows.append([_scalar(cell) for cell in row])
        yield _display(table["title"]), columns, rows


def _hourly_rows(report: Mapping[str, Any]):
    rows = []
    for point in report.get("hourlyGraph") or ():
        date = str(point["date"])
        # Validate a date-only value: the report must express it in India time.
        parsed = datetime.strptime(date, "%Y-%m-%d").date()
        if parsed.isoformat() != date:
            raise ValueError("Invalid hourly report date")
        hour = point["hour"]
        requests = point["requests"]
        tools = point["toolAttempts"]
        if any(not isinstance(x, int) or isinstance(x, bool) or x < 0 for x in [hour, requests, tools]) or hour > 23:
            raise ValueError("Invalid hourly report counter")
        rows.append((date, hour, requests, tools))
    return sorted(rows)


def _hourly_series(rows):
    """Hourly chart is exact for one day, totals by hour for a multi-day range.

    Missing hours are not invented as zero. Explicit zero points remain zero.
    Hourly tables in the source and Excel workbook retain date-specific values.
    """
    dates = sorted({r[0] for r in rows})
    grouped = defaultdict(lambda: [0, 0])
    for _, hour, requests, tools in rows:
        grouped[hour][0] += requests
        grouped[hour][1] += tools
    values = [(f"{h:02d}:00", *grouped[h]) if h in grouped else (f"{h:02d}:00", None, None)
              for h in range(24)]
    note = (f"Observed hour buckets for {dates[0]} (IST)."
            if len(dates) == 1 else
            f"Totals by hour of day (IST) across {len(dates)} dates with hourly observations.")
    return values, note + " Missing hours are not recorded; they are not assumed to be zero."


def _pdf_chart(rows, width):
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib.colors import HexColor
    if not rows:
        return None
    values, _ = _hourly_series(rows)
    height = 155
    d = Drawing(width, height)
    left, right, bottom, top = 48, width - 12, 26, height - 20
    ymax = max(1, max(x for _, req, tools in values for x in (req, tools) if x is not None))
    # 4 clean integer y-axis ticks; avoid fractional counts.
    raw_step = max(1, math.ceil(ymax / 4))
    magnitude = 10 ** int(math.log10(raw_step))
    step = math.ceil(raw_step / magnitude) * magnitude
    ymax = step * math.ceil(ymax / step)
    font = "Helvetica"
    d.add(Rect(left, bottom, right-left, top-bottom, strokeColor=None, fillColor=HexColor("#F4F8F6")))
    for tick in range(0, ymax+1, step):
        y = bottom + (top-bottom)*tick/ymax
        d.add(Line(left, y, right, y, strokeColor=HexColor("#D6E5DE"), strokeWidth=0.55))
        d.add(String(left-6, y-2.5, f"{tick:,}", fontName=font, fontSize=7, textAnchor="end", fillColor=HexColor("#526760")))
    slot = (right-left)/24
    barwidth = min(10, slot*.32)
    d.add(Line(left, bottom, right, bottom, strokeColor=HexColor("#819E90"), strokeWidth=.6))
    for hour, (label, requests, tools) in enumerate(values):
        center = left + (hour+.5)*slot
        if hour%3 == 0 or hour == 23:
            d.add(String(center, bottom-12, label, fontName=font, fontSize=7, textAnchor="middle", fillColor=HexColor("#526760")))
        for j, (count, color) in enumerate([(requests, _BRAND), (tools, _BLUE)]):
            if count is None:
                continue
            if count == 0:
                d.add(Line(center + (j-1)*barwidth, bottom, center + j*barwidth, bottom,
                           strokeColor=HexColor("#"+color), strokeWidth=1.0))
            else:
                barheight = (top-bottom)*count/ymax
                d.add(Rect(center + (j-1)*barwidth, bottom, barwidth*.86, barheight,
                           strokeColor=None, fillColor=HexColor("#"+color)))
    for x, label, color in [(left, "Transport requests", _BRAND),
                             (left+116, "Tool attempts", _BLUE)]:
        d.add(Rect(x, height-9, 8, 7, strokeColor=None, fillColor=HexColor("#"+color)))
        d.add(String(x+12, height-8, label, fontName=font, fontSize=8, fillColor=HexColor("#"+_DARK)))
    return d


def _pdf_column_widths(columns, rows, usable):
    """Allocate text columns room while numeric columns absorb less width."""
    w = []
    for i, col in enumerate(columns):
        sample = [row[i] for row in rows[:250] if row[i] is not None and row[i] != ""]
        numerical = bool(sample) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in sample)
        longest = max([len(col), *[len(_display(v)) for v in sample]])
        if numerical:
            weight = min(16, max(6, longest))
        else:
            weight = min(34, max(9, longest * .76))
        w.append(weight)
    base = min(34, usable/(2*len(w)))
    remaining = usable - base*len(w)
    return [base + weight*remaining/sum(w) for weight in w]


def render_pdf(report: Mapping[str, Any]) -> bytes:
    """Render a professional WEOS landscape PDF directly from filtered report tables."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import CondPageBreak, KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    page_w, page_h = landscape(A4)
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=(page_w, page_h), leftMargin=36, rightMargin=36,
        topMargin=64, bottomMargin=31, title="WEOS MCP & API monitoring",
        author="WEOS", subject="Owner-only aggregate monitoring report",
        allowSplitting=True,
    )
    # The frame includes 6pt padding on each side.
    usable = doc.width - 12
    brand, dark, muted, pale, rule, light = (colors.HexColor("#"+v) for v in
                                            (_BRAND, _DARK, _MUTED, _PALE, _RULE, _LIGHT))
    regular = ParagraphStyle("Body", fontName="Helvetica", fontSize=8.8,
                             leading=12, textColor=dark, spaceAfter=3)
    small = ParagraphStyle("Note", parent=regular, fontSize=8, leading=10.5, textColor=muted)
    title = ParagraphStyle("Report title", fontName="Helvetica-Bold", fontSize=22,
                           leading=25, textColor=brand, spaceAfter=9)
    section = ParagraphStyle("Section", fontName="Helvetica-Bold", fontSize=12,
                             leading=15, textColor=brand, spaceBefore=10, spaceAfter=6,
                             keepWithNext=False)

    def para(v, style=regular):
        return Paragraph(escape(_display(v)).replace("\n", "<br/>"), style)

    logo = ImageReader(str(_LOGO)) if _LOGO.is_file() else None

    def page(canvas, _doc):
        canvas.saveState()
        canvas.setFillColor(brand)
        canvas.rect(0, page_h-46, page_w, 46, stroke=0, fill=1)
        if logo is not None:
            canvas.drawImage(logo, 36, page_h-40, width=30, height=30, preserveAspectRatio=True, mask="auto")
        canvas.setFont("Helvetica-Bold", 13)
        canvas.setFillColor(colors.white)
        canvas.drawString(76 if logo else 36, page_h-21, "WEOS")
        canvas.setFont("Helvetica", 8)
        canvas.drawString(76 if logo else 36, page_h-32, "MCP & API MONITORING")
        canvas.drawRightString(page_w-36, page_h-26, "OWNER-ONLY | IST  (UTC+05:30)")
        canvas.setStrokeColor(rule)
        canvas.line(36, 22, page_w-36, 22)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(36, 12, "Aggregate telemetry only  |  No personal data or unique-user claims")
        canvas.drawRightString(page_w-36, 12, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    story = [para("MCP & API monitoring report", title)]
    md = []
    for label, value in _metadata(report):
        md.append([para(label, small), para(value)])
    mdtable = Table(md, colWidths=[125, usable-125], hAlign="LEFT")
    mdtable.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), pale),
        ("ROWBACKGROUNDS", (1, 0), (-1, -1), [colors.white, light]),
        ("LINEBELOW", (0, 0), (-1, -1), .45, rule),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(mdtable)
    story.append(Spacer(1, 6))
    for label, note in _notes(report):
        story.append(Paragraph(f"<b>{escape(label)}:</b> {escape(note)}", small))

    def append_table(table_title, columns, rows):
        # Wide reports are not squeezed into illegible 5pt type. Repeat key
        # identity columns in a separate continuation block instead.
        if len(columns) > 11:
            identity_count = 3 if "client" in table_title.lower() else 2
            first_end = 10
            append_table(f"{table_title} (part 1)", columns[:first_end],
                         [row[:first_end] for row in rows])
            start = first_end
            part = 2
            while start < len(columns):
                indices = list(range(identity_count)) + list(range(start, min(start + 10 - identity_count, len(columns))))
                append_table(f"{table_title} (part {part}, continued columns)",
                             [columns[i] for i in indices],
                             [[row[i] for i in indices] for row in rows])
                start += 10 - identity_count
                part += 1
            return
        story.append(CondPageBreak(60))
        story.append(para(table_title, section))
        if not rows:
            story.append(para("No recorded rows for the selected filters.", small))
            return
        # Avoid reducing below 7.2pt even for wide tables.
        fs = 8.4 if len(columns) <= 9 else 7.6 if len(columns) <= 14 else 7.2
        head = ParagraphStyle("Header", fontName="Helvetica-Bold", fontSize=fs,
                              leading=fs+2, textColor=colors.white, alignment=TA_LEFT)
        cell = ParagraphStyle("Cell", fontName="Helvetica", fontSize=fs,
                              leading=fs+2.1, textColor=dark)
        numeric = ParagraphStyle("Number", parent=cell, alignment=TA_RIGHT)
        values = [[para(c, head) for c in columns]]
        for row in rows:
            values.append([para(v, numeric if isinstance(v, (int, float)) and not isinstance(v, bool)
                                else cell) for v in row])
        table = LongTable(values, colWidths=_pdf_column_widths(columns, rows, usable),
                          repeatRows=1, hAlign="LEFT", splitByRow=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), brand),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, light]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, 0), .5, brand),
            ("LINEBELOW", (0, 1), (-1, -1), .28, rule),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.extend([table, Spacer(1, 5)])

    hours = _hourly_rows(report)
    all_tables = list(_tables(report))
    if all_tables:
        append_table(*all_tables[0])
    if hours:
        story.append(KeepTogether([
            para("Hourly traffic graph", section),
            para(_hourly_series(hours)[1], small),
            _pdf_chart(hours, usable),
        ]))
    elif not any("hourly" in name.lower() for name, _, _ in all_tables):
        story.append(para("Hourly traffic graph", section))
        story.append(para("No hourly observations are available for these filters.", small))
    for table in all_tables[1:]:
        append_table(*table)
    if not all_tables:
        story.append(para("No report tables available for the selected filters.", small))
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def _sheet_name(title: str, used: set[str]) -> str:
    title = _BAD_SHEET.sub(" ", title).strip("' ").strip() or "Report"
    base = title[:31]
    name = base
    n = 2
    while name.casefold() in used:
        suffix = f" ({n})"
        name = base[:31-len(suffix)] + suffix
        n += 1
    used.add(name.casefold())
    return name


def render_xlsx(report: Mapping[str, Any]) -> bytes:
    """Render an analyst-ready workbook with one sheet per report category."""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.title = "WEOS MCP & API monitoring"
    wb.properties.subject = "Owner-only filtered aggregate telemetry"
    wb.properties.creator = "WEOS"
    used: set[str] = set()
    font = "Calibri"
    bold_white = Font(name=font, size=10, bold=True, color="FFFFFF")
    regular = Font(name=font, size=10, color=_DARK)
    note_font = Font(name=font, size=10, color=_MUTED)
    thin = Side(style="hair", color=_RULE)
    brand_fill = PatternFill("solid", fgColor=_BRAND)
    alt_fill = PatternFill("solid", fgColor=_LIGHT)
    white_fill = PatternFill("solid", fgColor="FFFFFF")

    def write(ws, row, col, value, *, header=False):
        val = _scalar(value)
        # Force strings to text to prevent formula execution and external links.
        cell = ws.cell(row, col)
        cell.value = val
        if isinstance(val, str):
            cell.data_type = "s"
        cell.font = bold_white if header else regular
        cell.fill = brand_fill if header else alt_fill if row%2 == 0 else white_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True,
                                   horizontal=("right" if isinstance(val, (int, float)) and not isinstance(val, bool) else "left"))
        cell.border = Border(bottom=thin)
        if isinstance(val, int) and not isinstance(val, bool):
            cell.number_format = "#,##0"
        if isinstance(val, float):
            # Report supplies percentages in display-unit values; never rescale.
            cell.number_format = "#,##0.00"
        return cell

    def merged_text(ws, row, text, end, *, main=False):
        if end > 1:
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=end)
        cell = write(ws, row, 1, text, header=main)
        cell.font = Font(name=font, size=15 if main else 10,
                         bold=main, color="FFFFFF" if main else _MUTED)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.row_dimensions[row].height = 27 if main else 30

    def new_sheet(name, columns, rows):
        ws = wb.create_sheet(_sheet_name(name, used))
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.sheet_properties.tabColor = _BRAND
        ncol = len(columns)
        merged_text(ws, 1, f"WEOS | {name}", max(ncol, 2), main=True)
        merged_text(ws, 2, " | ".join(f"{k}: {v}" for k, v in _metadata(report)), max(ncol, 2))
        ws.row_dimensions[2].height = 36
        for i, c in enumerate(columns, 1):
            write(ws, 4, i, c, header=True)
        ws.row_dimensions[4].height = 28
        widths = []
        for i, col in enumerate(columns):
            observed = [len(_display(row[i])) for row in rows[:300] if row[i] is not None]
            widths.append(min(50, max(13, int(max([len(col)+2, *observed])*0.94+2))))
        for row_no, row in enumerate(rows, 5):
            max_lines = 1
            for i, value in enumerate(row, 1):
                write(ws, row_no, i, value)
                max_lines = max(max_lines, math.ceil(len(_display(value)) / max(widths[i-1]-2, 1)))
            ws.row_dimensions[row_no].height = max(17, min(180, 14 * max_lines+4))
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        meta_text = " | ".join(f"{k}: {v}" for k, v in _metadata(report))
        ws.row_dimensions[2].height = min(84, max(32, 15 * math.ceil(len(meta_text)/max(sum(widths)-5, 20))))
        if not rows:
            merged_text(ws, 5, "No recorded rows for the selected filters.", max(ncol, 2))
        ws.freeze_panes = "A5"
        ws.auto_filter.ref = f"A4:{get_column_letter(ncol)}{max(4, len(rows)+4)}"
        ws.print_title_rows = "1:4"
        ws.print_options.horizontalCentered = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.oddFooter.center.text = "WEOS | Owner-only aggregate telemetry"
        ws.oddFooter.right.text = "Page &P of &N"
        return ws

    # Clear methodology and filter coverage in front. The raw sheets remain unedited.
    md_rows = [[label, value] for label, value in _metadata(report)]
    md_rows.extend([[label, note] for label, note in _notes(report)])
    md_rows.append(["Scope", "Filters apply to all report tables. Requests, tool attempts and product selections are separate measures; do not add them."])
    cover = new_sheet("Report information", ["Setting / definition", "Value"], md_rows)
    cover.column_dimensions["A"].width = 26
    cover.column_dimensions["B"].width = 95
    for row_no, (_, value) in enumerate(md_rows, 5):
        cover.row_dimensions[row_no].height = max(23, 15 * math.ceil(len(value)/90))
    cover.row_dimensions[2].height = 30

    for table_title, columns, rows in _tables(report):
        new_sheet(table_title, columns, rows)

    hours = _hourly_rows(report)
    if hours:
        series, chart_note = _hourly_series(hours)
        ws = new_sheet("Hourly graph", ["IST hour", "Transport requests", "Tool attempts"],
                       [list(r) for r in series])
        merged_text(ws, 30, chart_note, 3)
        ws.row_dimensions[30].height = 42
        chart = BarChart()
        chart.title = "Hourly usage (IST)"
        chart.type = "col"
        chart.grouping = "clustered"
        chart.overlap = 0
        chart.y_axis.title = "Count"
        chart.x_axis.title = "Hour of day"
        chart.display_blanks = "gap"
        chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=4, max_row=28), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=5, max_row=28))
        for i, color in enumerate([_BRAND, _BLUE]):
            chart.series[i].graphicalProperties.solidFill = color
            chart.series[i].graphicalProperties.line.noFill = True
        chart.width = 25
        chart.height = 12
        ws.add_chart(chart, "E4")
        # Export complete dated observations rather than only the aggregated graph.
        new_sheet("Observed hours", ["Date (IST)", "Hour (IST)", "Transport requests", "Tool attempts"],
                  [[date, hour, req, tool] for date, hour, req, tool in hours])

    wb.active = 0
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
