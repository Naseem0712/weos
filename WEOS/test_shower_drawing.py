import io
from unittest.mock import patch
from xml.etree import ElementTree

from reportlab.pdfgen.canvas import Canvas

from WEOS.factory.shower_engine import compute_shower, shower_svg
from WEOS.factory.shower_pdf import draw_shower_elevation

SVG = "{http://www.w3.org/2000/svg}"
BASE = dict(widthMm=1400, heightMm=2000, operation="sliding", shape="straight", handle=True)


def test_shower_sliding_header_and_pull_are_distinct_in_elevation_and_print():
    for side in ("left", "right"):
        for frame in ("profile", "frameless"):
            cfg = dict(BASE, doorSide=side, slidingSide=side, handleSide=side, frameKind=frame)
            quote = compute_shower(cfg)
            root = ElementTree.fromstring(shower_svg(cfg, quote=quote))
            header = root.find(".//*[@data-shower-header]")
            assert header is not None and not header.findall(f".//{SVG}text")
            assert len(root.findall(".//*[@data-roller]")) == 2
            assert root.find(".//*[@data-shower-dimension]") is not None
            handle = root.find(".//*[@data-shower-pull]")
            assert handle is not None and handle.attrib["data-handle-side"] == side
            mounts = handle.findall(".//*[@data-shower-handle-mount]")
            assert len(mounts) == 2 and len(handle.findall(".//*[@data-shower-handle-return]")) == 2
            grip = handle.find(".//*[@data-shower-handle-grip]")
            assert grip is not None
            grip_center = float(grip.attrib["x"]) + float(grip.attrib["width"])/2
            assert (grip_center > float(mounts[0].attrib["cx"])) == (side == "left")

            out = io.BytesIO()
            canvas = Canvas(out)
            with patch.object(canvas, "circle", wraps=canvas.circle) as circles:
                assert draw_shower_elevation(canvas, {"options": {"shower": cfg, "showerQuote": quote}},
                                             30, 30, 230, 200)
                assert circles.call_count == 6  # two rollers, two hubs, two through-glass mounts
            canvas.save()
            assert out.getvalue().startswith(b"%PDF")


def test_quote_print_uses_shower_vector_when_svg_embed_fails():
    from WEOS.factory.marqt_pdf import draw_line_elevation

    cfg = dict(BASE, operation="sliding")
    line = {"product":"shower_partition", "system":"shower", "width":1400, "height":2000,
            "options":{"shower":cfg,"showerQuote":compute_shower(cfg)}}
    out = io.BytesIO()
    canvas = Canvas(out)
    with patch("WEOS.factory.marqt_pdf._draw_canvas_svg", return_value=False) as failed_embed:
        assert draw_line_elevation(canvas,line,12,12,200,200)
        assert failed_embed.called
    canvas.save()
    assert out.getvalue().startswith(b"%PDF")


if __name__ == "__main__":
    test_shower_sliding_header_and_pull_are_distinct_in_elevation_and_print()
    test_quote_print_uses_shower_vector_when_svg_embed_fails()
    print("SVG and native PDF shower header, rollers, mirrored pull and dimensions verified.")
