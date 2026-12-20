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


def test_designer_live_views_are_separable_and_transparent_but_pdf_keeps_paper():
    for w, h in [(1600, 2100), (2900, 2000), (900, 2350)]:
        for frame in ("profile", "frameless"):
            for operation in ("fixed", "hinged", "sliding"):
                for shape in ("straight", "L"):
                    cfg = dict(BASE, widthMm=w, heightMm=h, showerDesigner=True,
                               halfWall=True, glassKind="fluted", shape=shape,
                               operation=operation, frameKind=frame)
                    quote = compute_shower(cfg)
                    live = ElementTree.fromstring(shower_svg(cfg, quote=quote))
                    assert live.get("data-shower-board") == "1"
                    assert [el.get("data-shower-view") for el in live] == ["elevation", "side", "plan"]
                    assert not live.findall(".//*[@fill='white']")
                    assert live.find(".//*[@data-glass-flute='1']") is not None
                    assert live.find(".//*[@data-role='brick_bed']") is not None
                    assert live.find(".//*[@data-role='brick_head']") is not None
                    assert live.find(".//*[@data-part='half-wall-plan']") is not None
                    elevation_glass = live.find("./*[@data-shower-view='elevation']")
                    assert any("fluted" in (mark.text or "") for mark in elevation_glass.findall(f"./{SVG}text"))
                    elevation = live.find("./*[@data-shower-view='elevation']")
                    assert (elevation.find(".//*[@data-part='outer-frame']") is not None) == (frame == "profile" and operation != "sliding")
                    assert (elevation.find(".//*[@data-part='sliding-bottom-collar']") is not None) == (frame == "profile" and operation == "sliding")
                    assert ("chokhat" in {item["key"] for item in quote["items"]}) == (frame == "profile" and operation != "sliding")
                    pdf = ElementTree.fromstring(shower_svg(cfg, quote=quote, for_pdf=True))
                    assert pdf.find("./*[@fill='white']") is not None
                    assert len(pdf.findall("./*[@data-quote-view]")) == 3
                    assert "fluted" in pdf.find("./*[@data-glass-legend='1']").text
                    assert pdf.find(".//*[@data-role='brick_head']") is not None


def test_designer_quote_prints_material_keys_without_optional_svg_dependencies():
    from WEOS.factory.marqt_pdf import draw_line_elevation
    import re

    cfg = dict(BASE, showerDesigner=True, frameKind="profile",
               halfWall=True, glassKind="fluted")
    quote = compute_shower(cfg)
    line = {"product":"shower_partition", "system":"shower", "width":1400, "height":2000,
            "options":{"shower":cfg,"showerQuote":quote}}
    out = io.BytesIO()
    canvas = Canvas(out, pageCompression=0)
    with patch("WEOS.factory.marqt_pdf._draw_canvas_svg", return_value=False) as fallback:
        assert draw_line_elevation(canvas,line,12,12,500,300)
        fallback.assert_not_called()
    canvas.save()
    data = out.getvalue()
    for label in (b"Top view", b"Glass: 8 mm clear fluted", b"SIDE VIEW"):
        assert re.search(re.escape(label), data, re.I)


def test_folding_shower_prices_vendor_kit_and_separates_optional_jambs():
    for half, left, right in ((False,False,False),(False,True,False),(True,False,True),(True,True,True)):
        cfg=dict(BASE, widthMm=1800, heightMm=2100, operation="folding", showerDesigner=True,
                 frameKind="profile", handle=False, halfWall=half, outerChokhat=True,
                 foldJambLeft=left, foldJambRight=right, foldHardwareName="Vendor top-hung set")
        pending=compute_shower(cfg)
        assert pending["missingRateKeys"] == ["foldingKit"]
        assert pending["costTotal"] is None
        quote=compute_shower({**cfg,"rates":{"foldingKitPerSet":4200,"trackPerRft":150}})
        items={i["key"]:i for i in quote["items"]}
        assert quote["foldingLeafCount"]==2 and quote["doorCount"]==1
        assert quote["foldingJambs"]==[s for s,t in (("left",left),("right",right)) if t]
        assert {"vertical","horizontalSliding","track","foldingKit"} <= items.keys()
        assert ("chokhat" in items)==(left or right)
        assert {"hinge","slidingKit"}.isdisjoint(items)
        assert items["foldingKit"]["label"]=="Vendor top-hung set"
        assert items["foldingKit"]["amount"]==4200 and items["track"]["rate"]==150
        assert quote["costTotal"]>4200
        board=ElementTree.fromstring(shower_svg(cfg,quote=quote,for_pdf=True))
        assert len(board.findall(".//*[@data-fold-leaf='1']"))==2
        assert board.find(".//*[@data-part='outer-frame']") is None
        assert (board.find(".//*[@data-part='fold-jamb-left']") is not None)==left
        assert (board.find(".//*[@data-part='fold-jamb-right']") is not None)==right
        assert (board.find(".//*[@data-part='half-wall']") is not None)==half
        if half:
            assert len(board.findall(".//*[@data-part='side-half-wall']"))==1
            assert board.find("./*[@data-quote-view='side']").find(".//*[@data-part='side-half-wall']") is not None



def test_designer_shower_marks_nominal_component_envelopes_and_compacts_labels():
    for side, frame, op in (("left","frameless","hinged"), ("right","profile","sliding"),
                            ("left","profile","folding")):
        cfg=dict(BASE,widthMm=1600,heightMm=2100,operation=op,showerDesigner=True,
                 frameKind=frame,halfWall=True,halfWallSide=side,
                 halfWallWidthMm=800,halfWallHeightMm=1050,hingesPerDoor=7)
        quote=compute_shower(cfg)
        for pdf in (False, True):
            document=ElementTree.fromstring(shower_svg(cfg, quote=quote, for_pdf=pdf))
            front=document.find(
                "./*[@data-quote-view='elevation']" if pdf else "./*[@data-shower-view='elevation']")
            values={e.text for e in front.iter(f"{SVG}text")}
            assert {"1,600 W","2,100 H","Wall 800 × 1,050","Fixed 800 × 1,050"} <= values
            assert not any("nominal" in t or "Door bay" in t for t in values)
            assert sum("toughened" in t for t in values) == (0 if pdf else 1)
            fixed=front.find(".//*[@data-shower-component='fixed']")
            assert [e.text for e in fixed.findall(f"{SVG}text")] == ["Fixed 800 × 1,050"]
            moving=(front.findall(".//*[@data-shower-component='fold']") if op=="folding"
                else front.findall(".//*[@data-shower-component='door']"))
            assert len(moving)==(2 if op=="folding" else 1)
            for pane in moving:
                labels=[e.text for e in pane.findall(f"{SVG}text")]
                if op=="folding":
                    assert labels==["Leaf 400 × 2,100"]
                else:
                    assert labels==["Door 800 × 2,100"]
            if op == "hinged":
                assert len(front.findall(".//*[@data-part='hinge']")) == 7
            for marks in front.findall(".//*[@data-shower-component]"):
                assert all(float(el.get("y")) > 316 for el in marks.findall(f"{SVG}text"))
                assert all(min(float(el.get("y1")),float(el.get("y2"))) > 316 for el in marks.findall(f"{SVG}line"))
