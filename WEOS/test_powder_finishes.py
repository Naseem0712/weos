from io import BytesIO
from xml.etree import ElementTree as ET

import pytest
from pypdf import PdfReader

from WEOS.api.server import (PreviewRequest, api_preview, api_gate_quote, api_shower_quote,
                             api_railing_quote, api_gate_drawing_pdf)
from WEOS.factory.marqt_pdf import _spec_rows
from WEOS.factory.pergola_engine import calculate, drawing
from WEOS.factory.powder_finishes import palette, line_powder
from WEOS.test_pergola_engine import spec, CAT

COAT = "interpon_sda53n"
LABEL = "SDA53N · Champagne (Champagne Beige)"


def verify_markup(svg, expected=COAT):
    root = ET.fromstring(svg)
    assert root.attrib["data-powder-coat"] == expected
    assert '#aca27d' in svg or '#847d60' in svg


def test_curated_palette_only_and_preserves_real_catalogue_codes():
    assert [x.get("code") for x in palette() if not x.get("more")] == ["SC18AN", "SN25AN", "SDA53N", "SP12AN", "SP100N", "SP18AN", None]
    assert all(x["label"].endswith(")") for x in palette())
    assert len([x for x in palette() if x.get("more")]) == 11
    assert line_powder({"colour": COAT, "frameMaterial": "upvc"}) is None


@pytest.mark.parametrize("product,system,extra", [
    ("25mm_prestige","sliding",{"trackCount":2,"glassShutters":2}),
    ("50mm_casement_prestige","casement",{}),
    ("louvers_stub","louver",{"productType":"louvers"}),
    ("cladding_stub","surface",{"productType":"cladding"}),
    ("bathroom_ventilator","ventilator",{"productType":"bathroom_ventilator"}),
])
def test_general_preview_uses_powder_only_when_selected(product,system,extra):
    opts = dict(product=product, width=1400, height=2000, system=system, **extra)
    plain = api_preview(PreviewRequest(**opts))["svg"]
    coated = api_preview(PreviewRequest(**opts, colour=COAT))["svg"]
    verify_markup(coated)
    assert "data-powder-coat" not in plain
    roots = [ET.fromstring(s) for s in (plain,coated)]
    assert roots[0].attrib["viewBox"] == roots[1].attrib["viewBox"]
    assert [e.attrib for e in roots[0].iter() if e.get("data-glass")] == [e.attrib for e in roots[1].iter() if e.get("data-glass")]


def test_gate_preview_and_pdf_show_same_supplier_reference_with_unchanged_rates():
    cfg = {"bayType":"fixed_grill", "widthMm":1600, "heightMm":1700, "msRatePerKg":150, "fabricationPreview":True}
    plain = api_gate_quote(cfg)
    coated = api_gate_quote({**cfg, "finish":COAT})
    for k in ("svg","fabricationSvg"):
        verify_markup(coated[k])
    assert plain["quote"]["cost"] == coated["quote"]["cost"]
    data = api_gate_drawing_pdf({**cfg,"finish":COAT}).body
    assert any(LABEL in p.extract_text() for p in PdfReader(BytesIO(data)).pages)
    assert ("PROFILE COLOUR", LABEL) in _spec_rows({"productType":"gate","colour":COAT,"options":{"gateQuote":coated["quote"]}})


def test_shower_railing_and_pergola_do_not_recolour_glass_or_change_cost():
    for api,cfg in [
        (api_shower_quote,dict(widthMm=1400,heightMm=2000,operation="sliding",frameKind="profile")),
        (api_shower_quote,dict(widthMm=1450,heightMm=2000,partitionConfig="1+1",glassThicknessMm=6)),
        (api_railing_quote,dict(lengthMm=2000,heightMm=1000,handrail=True,continuousRail=True)),
    ]:
        plain, coloured = api(cfg),api({**cfg,"powderCoatId":COAT})
        verify_markup(coloured["svg"])
        assert plain["quote"] == coloured["quote"]
    fixture = spec()
    p = calculate(fixture,CAT.get)
    q = calculate({**fixture,"colour":COAT},CAT.get)
    verify_markup(drawing(q))
    assert q["total"] == p["total"]

def test_finishes_store_texture_and_preview_independently():
    args = dict(product="25mm_prestige", width=1400, height=1600, trackCount=2, glassShutters=2)
    plain = api_preview(PreviewRequest(**args))["svg"]
    sample = api_preview(PreviewRequest(**args, colour=COAT + "__t0"))["svg"]
    textured = api_preview(PreviewRequest(**args, colour=COAT + "__t1"))["svg"]
    assert 'data-coat-applied="0"' in sample and 'data-coat-grain' not in sample
    assert sample.replace('data-powder-coat="interpon_sda53n__t0" data-coat-applied="0" ', '') == plain
    assert 'data-coat-applied="1"' in textured and 'data-coat-grain' in textured
    rows = _spec_rows(dict(product="25mm_prestige", width=1400, height=1600, colour=COAT+"__t0"))
    assert ("PROFILE COLOUR", LABEL) in rows and rows[rows.index(("PROFILE COLOUR", LABEL))+1] == ("FINISH", "Texture Matt")


@pytest.mark.parametrize("shade", ["interpon_sn25an__t1", "interpon_sc18an__s1"])
def test_painted_joints_keep_contrast_without_geometry_changes(shade):
    from WEOS.factory.powder_finishes import joint_ink, powder_finish
    cfg = dict(bayType="folding_privacy",widthMm=3000,heightMm=2000,foldLeft=2,foldRight=2,
               chokhatEnabled=True,finish=shade)
    for mitre,key in ((True,"data-chokhat-mitre"), (False,"data-frame-joint")):
        svg = api_gate_quote({**cfg,"mitreOuter":mitre,"mitreLeafFrames":mitre})["svg"]
        seams = ET.fromstring(svg).findall(f".//*[@{key}]")
        assert seams and all(line.attrib["stroke"] == joint_ink(powder_finish(shade)["hex"]) for line in seams)
    result = api_preview(PreviewRequest(product="25mm_prestige", width=1400, height=1600,
                                        trackCount=2, glassShutters=2, colour=shade))
    seams = ET.fromstring(result["svg"]).findall(".//*[@data-frame-joint]")
    assert seams
    assert all(x.attrib["stroke"] == joint_ink(powder_finish(shade)["hex"]) for x in seams)


def test_champagne_is_painted_on_real_profile_faces_without_changing_glass_or_size():
    args=dict(product="29mm_sliding", system="sliding", width=3962, height=2438, trackCount=2, glassShutters=2)
    plain=ET.fromstring(api_preview(PreviewRequest(**args, colour=COAT+"__s0"))["svg"])
    painted=ET.fromstring(api_preview(PreviewRequest(**args, colour=COAT+"__t1"))["svg"])
    assert not plain.findall(".//*[@data-powder-face]")
    faces=painted.findall(".//*[@data-powder-face]")
    assert [row.get("data-powder-face") for row in faces] == ["frame","sash","sash"]
    assert all(row.get("fill")=="#aca27d" and row.get("fill-rule")=="evenodd" for row in faces)
    assert len(painted.findall(".//*[@data-powder-face-grain]")) == 3
    assert plain.get("viewBox")==painted.get("viewBox")
    assert [x.attrib for x in plain.iter() if x.get("fill","").startswith("rgba(")] == [
        x.attrib for x in painted.iter() if x.get("fill","").startswith("rgba(")]
    assert painted.findall(".//*[@data-frame-joint]")


def test_quote_drawing_bounds_are_identical_with_selected_coat(monkeypatch):
    from WEOS.factory import marqt_pdf
    calls=[]
    monkeypatch.setattr(marqt_pdf, "_line_design_photo_bytes", lambda *a,**k:(None,None))
    monkeypatch.setattr(marqt_pdf, "_line_canvas_svg", lambda *a: "<svg/>")
    monkeypatch.setattr(marqt_pdf, "_draw_canvas_svg", lambda c,svg,*box: calls.append(box) or True)
    from WEOS.factory import elevation_pdf as drawing_pdf
    monkeypatch.setattr(drawing_pdf, "draw_line_model_elevation", lambda c,line,*box: calls.append(box) or True)
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    base = dict(product="29mm_sliding", width=3962, height=2438)
    c = Canvas(BytesIO())
    for line in (base,{**base,"colour":COAT+"__s1"}):
        assert marqt_pdf.draw_line_elevation(c, line, 25,40,230,215)
    assert calls==[(25,40,230,215)]*2
