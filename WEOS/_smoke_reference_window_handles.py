"""Verify approved lever/mortice symbols through live SVG and customer PDF drawing."""
from io import BytesIO
from unittest.mock import patch
from xml.etree import ElementTree as ET

from reportlab.pdfgen import canvas

from WEOS.api.server import PreviewRequest, api_preview
from WEOS.factory import elevation_pdf
from WEOS.factory.elevation_cache import line_export_fingerprint, svg_for_line
from WEOS.factory.project_engine import calculate_line

SVG = {"s": "http://www.w3.org/2000/svg"}


def handle_groups(doc):
    return [g for g in ET.fromstring(doc).findall(".//s:g", SVG) if g.get("data-handle") is not None]


def main():
    for system, product in (("casement", "40mm_casement_standard"), ("sliding", "35mm_gulf")):
        line = dict(product=product, system=system, width=1600, height=1400,
                    qty=1, trackCount=2, glassShutters=2, glass="8mm_toughened", handle="standard")
        orig = calculate_line(line, include_preview=True)
        standard = api_preview(PreviewRequest(**line))["svg"]
        mortice_line = dict(line, handleStyle="mortice")
        mortice = api_preview(PreviewRequest(**mortice_line))["svg"]
        assert line_export_fingerprint(line) != line_export_fingerprint(mortice_line)
        assert mortice == api_preview(PreviewRequest(**line, options={"handleStyle": "mortice"}))["svg"]
        stock, alternate = handle_groups(standard), handle_groups(mortice)
        assert len(stock) == len(alternate) == 2
        assert [g.get("data-handle") for g in stock] == [g.get("data-handle") for g in alternate]
        for g in stock:
            assert g.get("data-handle-symbol") == "casement-lever"
            assert g.get("data-handle-revision") == "lever-100-v1"
            plate = g.find(".//s:rect", SVG)
            assert (float(plate.get("width")), float(plate.get("height"))) == ((30, 115) if system == "casement" else (25, 100))
            tip = float(g.find(".//s:path", SVG).get("d").split(",")[0][1:])
            assert float(plate.get("x")) - tip == 100
            assert "1.00000" in g[0].get("transform")
        assert [g[0].get("transform").split(" rotate")[0] for g in stock] == [
            g[0].get("transform").split(" rotate")[0] for g in alternate]
        assert standard == api_preview(PreviewRequest(**line, handleStyle="standard"))["svg"]
        stale = '<svg><g class="weos-handle"><ellipse/></g></svg>'
        assert 'lever-100-v1' in svg_for_line(dict(line, preview={"svg": stale}))
        for g in alternate:
            assert g.get("data-handle-symbol") == "mortice"
            assert g.find(".//s:ellipse", SVG) is None
            plate = g.find(".//s:rect", SVG)
            assert float(plate.get("width")) == (28 if system == "casement" else 18)
            assert float(plate.get("height")) == 112
            assert g.find(".//s:circle", SVG).get("cy") == "25"
        calc = calculate_line(mortice_line, include_preview=True)
        assert calc["options"]["handleStyle"] == "mortice"
        assert calc["price"] == orig["price"] and calc["bom"] == orig["bom"]

        styles = [(None, "casement-lever"), ("mortice", "mortice")]
        if system == "sliding":
            styles.extend((("premium", "casement-lever"), ("touch", "touch")))
            for style, label in styles[-2:]:
                design = api_preview(PreviewRequest(**line, handleStyle=style))["svg"]
                groups = handle_groups(design)
                assert len(groups) == 2
                assert all(g.get("data-handle-symbol") == label for g in groups)
                assert [g.get("data-handle") for g in groups] == [g.get("data-handle") for g in stock]
                if style == "touch":
                    assert all(g.find(".//s:path", SVG) is None and len(g.findall(".//s:rect", SVG)) == 2
                               for g in groups)
                else:
                    assert all(g.find(".//s:path", SVG) is not None for g in groups)
                saved = calculate_line(dict(line, handleStyle=style), include_preview=True)
                assert saved["options"]["handleStyle"] == style and saved["price"] == orig["price"]

        for style, expected in styles:
            buf = BytesIO()
            pdf = canvas.Canvas(buf)
            # Simulate reading the saved options back from a project/export.
            pdf_line = dict(line, options={"handleStyle": style}) if style else line
            with patch.object(elevation_pdf, "_draw_reference_handle_pdf",
                              wraps=elevation_pdf._draw_reference_handle_pdf) as draw_handle:
                assert elevation_pdf.draw_line_model_elevation(pdf, pdf_line, 10, 10, 260, 330)
                assert [c.kwargs["symbol"] for c in draw_handle.call_args_list] == ([expected] * 2 if expected else [])
            pdf.save()
            assert buf.getvalue().startswith(b"%PDF")
    # Reproduce the screenshot scale: no opening-size multiplier on the default glyph.
    big = api_preview(PreviewRequest(product="35mm_gulf", system="sliding", width=2974,
                                     height=2090, trackCount=3, glassShutters=2, glass="8mm_toughened"))["svg"]
    for g in handle_groups(big):
        assert g.get("data-handle-revision") == "lever-100-v1"
        assert g[0].get("transform").endswith("1.00000)")
        assert float(g.find(".//s:rect", SVG).get("height")) == 100
    print("Reference handle SVG, PDF, saved options and unchanged SKU pricing verified.")


if __name__ == "__main__":
    main()
