"""Pure-renderer tests; synthetic aggregate inputs only, no live calls."""
from __future__ import annotations

from io import BytesIO

import openpyxl
from pypdf import PdfReader

from WEOS.factory.public_tool_report_export import render_pdf, render_xlsx


def fixture():
    return {
        "startDate": "2026-12-24",
        "endDate": "2026-12-25",
        "generatedAtIst": "2026-12-25T01:15:00+05:30",
        "filters": {"traffic": "external", "channel": "mcp", "period": "custom"},
        "coverageNote": "Historical data is not backfilled; exact first seen may be unavailable.",
        "attribution": "External means a verified telemetry credential, not a verified person or AI client.",
        "sessionCountMeaning": "Anonymous MCP initialize requests are starts, not unique users.",
        "tables": [
            {"title": "Overview", "columns": ["Metric", "Selected", "Previous", "Growth (%)"],
             "rows": [["Transport requests", 12, 6, 100.0],
                      ["Actual calculations", 5, 0, None],
                      ["Successful calculations", 3, 1, 200.0]]},
            {"title": "AI client report", "columns": ["AI client", "Version", "Verified identity",
                "First seen (IST)", "Last seen (IST)", "Requests", "Handshake", "Discovery",
                "Actual calculations", "Success", "HOLD", "Rejected", "Errors", "Avg response ms", "Sessions"],
             "rows": [["ChatGPT", "1.2.3", "External credential verified", "2026-12-24 21:00 (+05:30)",
                "2026-12-25 01:00 (+05:30)", 12, 2, 1, 5, 3, 1, 1, 0, 1234.5, 2],
                ["Other", "=HYPERLINK(\"https://example.invalid\",\"click\")", "Self-reported label",
                 None, None, 2, 1, 0, 0, 0, 0, 0, 0, None, 1]]},
            {"title": "Product demand", "columns": ["Product", "Requests", "Success", "HOLD"],
             "rows": [["40mm casement", 2, 1, 1]]},
            {"title": "Reasons", "columns": ["Outcome", "Reason", "Count"],
             "rows": [["HOLD", "Public shower pricing review", 1],
                      ["Rejected", "Unsupported configuration", 1]]},
            {"title": "Hourly detail", "columns": ["Date", "Hour", "Requests", "Tool attempts"],
             "rows": [["2026-12-24", 21, 4, 1], ["2026-12-25", 1, 8, 4]]},
            {"title": "Daily detail", "columns": ["Date", "Channel", "Requests", "Tool attempts", "HOLD", "Reason"],
             "rows": [["2026-12-24", "mcp", i, 0, None, "Fixture detail row "+str(i)] for i in range(80)]},
            {"title": "Empty data", "columns": ["Date", "Count"], "rows": []},
        ],
        "hourlyGraph": [
            {"date": "2026-12-24", "hour": 1, "requests": 0, "toolAttempts": 0},
            {"date": "2026-12-24", "hour": 21, "requests": 4, "toolAttempts": 1},
            {"date": "2026-12-25", "hour": 1, "requests": 8, "toolAttempts": 4},
        ],
    }


def test_pdf_branded_pages_filters_repeated_headers_and_full_rows():
    rendered = render_pdf(fixture())
    assert rendered.startswith(b"%PDF")
    reader = PdfReader(BytesIO(rendered))
    assert len(reader.pages) >= 4
    pages = [p.extract_text() for p in reader.pages]
    content = "\n".join(pages)
    assert "WEOS" in content
    assert "2026-12-24 to 2026-12-25" in content
    assert "2026-12-25T01:15:00+05:30" in content
    assert "External credential verified" in content.replace("\n", " ")
    assert "Hourly traffic graph" in content
    assert "Hourly detail" in content
    assert "Fixture detail row 79" in content
    assert "No recorded rows for the selected filters." in content
    assert "Anonymous MCP initialize requests" in content
    assert all("Page " in p for p in pages)
    assert sum("Tool attempts" in p and "Reason" in p and "Channel" in p for p in pages) >= 2


def test_excel_preserves_numeric_cells_filters_sheets_graph_and_no_formulas():
    rendered = render_xlsx(fixture())
    wb = openpyxl.load_workbook(BytesIO(rendered))
    assert wb.sheetnames == ["Report information", "Overview", "AI client report", "Product demand",
                             "Reasons", "Hourly detail", "Daily detail", "Empty data",
                             "Hourly graph", "Observed hours"]
    ws = wb["Overview"]
    assert ws["B5"].value == 12 and ws["B5"].data_type == "n"
    assert ws["D5"].value == 100 and ws["D6"].value is None
    assert ws.freeze_panes == "A5"
    assert ws.auto_filter.ref == "A4:D7"
    assert "external" in ws["A2"].value and "mcp" in ws["A2"].value
    client = wb["AI client report"]
    assert client["B5"].value == "1.2.3"
    assert client["B6"].data_type == "s"
    assert client["B6"].value.startswith("=HYPERLINK")
    assert len(wb["Hourly graph"]._charts) == 1
    hourly = wb["Hourly graph"]
    # Aggregates explicit zero and observed data by IST hour; absent remains blank.
    assert hourly["A6"].value == "01:00"
    assert hourly["B6"].value == 8
    assert hourly["C6"].value == 4
    assert hourly["B7"].value is None
    assert wb["Observed hours"]["B5"].value == 1
    assert wb["Observed hours"]["C5"].value == 0
    assert wb["Daily detail"].max_row == 84
    assert not any(c.data_type == "f" for ws in wb for row in ws.iter_rows() for c in row)


def test_export_empty_selections():
    report = fixture()
    report["tables"] = [{"title": "Overview", "columns": ["Metric", "Value"], "rows": []}]
    report["hourlyGraph"] = []
    pdf = PdfReader(BytesIO(render_pdf(report)))
    assert "No recorded rows for the selected filters." in "\n".join(p.extract_text() for p in pdf.pages)
    wb = openpyxl.load_workbook(BytesIO(render_xlsx(report)))
    assert wb["Overview"]["A5"].value == "No recorded rows for the selected filters."
    assert "Hourly graph" not in wb.sheetnames
