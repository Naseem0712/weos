from io import BytesIO

import pytest
from pypdf import PdfReader

from WEOS.api.server import api_gate_drawing_pdf, api_gate_quote

EXAMPLE = {
    "bayType": "folding_privacy", "widthMm": 3962.4, "heightMm": 2438.4,
    "foldLeft": 2, "foldRight": 2, "chokhatEnabled": True,
    "frameSectionId": "ms_shs_75x75_3_0", "leafFrameSectionId": "ms_shs_75x75_3_0",
    "louverSectionId": "ms_shs_25x25_2_0", "louverGapMm": 25, "msRatePerKg": 150,
}


@pytest.mark.parametrize("pillar", [None, 0, 2, 4])
def test_chokhat_mitres_match_both_views_and_factory_cuts(pillar):
    config = {**EXAMPLE, "fabricationPreview": True}
    if pillar is not None:
        config.update(midPillarEnabled=True, pillarAfterPanel=pillar, midPillarWidthMm=230)
    result = api_gate_quote(config)
    for k in ("svg", "fabricationSvg"):
        svg = result[k]
        assert svg.count('data-chokhat-mitre="45"') == 2
        assert svg.count('data-mitre-line="1"') >= 16
    cuts = result["quote"]["cuts"]
    jambs = [cut for cut in cuts if cut["memberRole"] == "outer_jamb"]
    assert [(c["startAngle"], c["endAngle"], c["cutLengthMm"]) for c in jambs] == [(45, 90, 2438.4)] * 2
    heads = [cut for cut in cuts if cut["memberRole"] == "outer_head"]
    assert [(c["startAngle"], c["endAngle"]) for c in heads] == ([(45, 90), (90, 45)] if pillar == 2 else [(45, 45)])
    plain = api_gate_quote({**config, "mitreOuter": False, "mitreLeafFrames": False})
    assert 'data-chokhat-mitre' not in plain["fabricationSvg"]
    assert 'data-mitre-line' not in plain["fabricationSvg"]


def test_fixed_outer_frame_has_marks_without_fake_chokhat():
    r = api_gate_quote({**EXAMPLE, "bayType": "fixed_grill", "fabricationPreview": True})
    assert r["fabricationSvg"].count('data-mitre-line="1"') == 4
    assert 'data-chokhat-mitre' not in r["fabricationSvg"]


def test_print_pdf_is_a4_portrait_with_materials_and_separate_allowance():
    cfg = {**EXAMPLE, "qty": 2, "fabricationPreview": True}
    result = api_gate_quote(cfg)
    out = api_gate_drawing_pdf(cfg)
    assert out.media_type == "application/pdf"
    reader = PdfReader(BytesIO(out.body))
    sheet = " ".join(page.extract_text() for page in reader.pages)
    assert all(abs(float(p.mediabox.width) - 595.28) < .03 and
               abs(float(p.mediabox.height) - 841.89) < .03 for p in reader.pages)
    assert "Materials and hardware" in sheet and "45° / 90°" in sheet
    actual = result["quote"]["weight"]["totalKg"]
    assert f"{actual:,.2f} kg total" in sheet
    assert f"{actual * 1.2:,.2f} kg total" in sheet
    assert "Planning metal weight (+20%)" in sheet
    assert "Selling rate" not in sheet and "₹" not in sheet


def test_draft_estimates_update_expenses_and_convert_not_saved_quote_rates():
    cfg = {**EXAMPLE, "louverSpacingMode": "pattern_fit", "louverGapMm": 100, "saleUnit": "kg", "markupPercent": 50}
    q = api_gate_quote(cfg)["quote"]
    assert q["patternFits"] is False
    by_kg = q["commercial"]
    assert by_kg["sellingAmount"] is None
    preview = by_kg["draftEstimate"]
    assert preview["costPerUnit"] > 0 and preview["sellingRate"] > preview["costPerUnit"]
    assert preview["sellingAmount"] == round(q["cost"]["total"] * 1.5, 2)
    new = api_gate_quote({**cfg, "saleUnit": "opening", "hardwarePackageAmount": 12345})["quote"]
    assert new["cost"]["hardware"] == 12345
    assert new["commercial"]["draftEstimate"]["costPerUnit"] == new["cost"]["total"]
    assert new["commercial"]["sellingAmount"] is None
    for unit in ("kg", "sqft", "opening"):
        ready = api_gate_quote({**cfg, "louverSpacingMode": "fixed_gap", "saleUnit": unit})["quote"]
        c = ready["commercial"]
        assert c["costPerUnit"] > 0 and c["sellingRate"] > c["costPerUnit"] and c["sellingAmount"] > 0


def test_steel_louvers_use_steel_rates_even_in_legacy_gap_mode():
    config = {**EXAMPLE, "saleUnit": "sqft", "fixed_gap": True,
              "louverSpacingMode": "fixed_gap", "msRatePerKg": 150,
              "alRatePerBar": 850, "markupPercent": 50}
    result = lambda **edits: api_gate_quote({**config, **edits})["quote"]
    base = result()
    assert base["cost"]["factoryReady"]
    assert base["cost"]["iron"] > 0 and base["cost"]["aluminium"] == 0
    assert result(alRatePerBar=1200)["cost"]["iron"] == base["cost"]["iron"]
    assert result(msRatePerKg=180)["cost"]["iron"] > base["cost"]["iron"]


def test_sliding_track_export_shows_selected_recessed_channel_and_concrete_beam():
    from xml.etree import ElementTree as ET
    from WEOS.factory.gate_fixing_detail import gate_svg_with_fixing_section
    from WEOS.factory.marqt_pdf import _gate_customer_pdf_rows
    from pypdf import PdfReader
    from io import BytesIO
    import pytest

    for sid, shape, depth, width in (
        ("ms_c_channel_38x100x5_5_0","c_channel",100,38),
        ("ms_i_channel_76x150x5_5_0","i_beam",150,76),
    ):
        cfg = dict(EXAMPLE, bayType="sliding_gate", trackChannelSectionId=sid)
        data = api_gate_quote(cfg)
        q, svg = data["quote"], data["svg"]
        track = q["track"]
        assert track["buryRatio"] == 1.0
        assert track["channelSectionId"] == sid and track["channelShape"] == shape
        assert (track["channelDepthMm"],track["channelFaceMm"]) == (depth,width)
        old = ET.fromstring(svg)
        detail = old.find(".//*[@data-gate-fixing-section]")
        assert detail.get("visibility") == "hidden" and detail.get("data-gate-fixing-section") == "v2"
        assert old.find(".//*[@data-role='track_concrete_bed']") is not None
        bar = old.find(".//*[@data-fixing-round-bar]")
        grade = float(old.find(".//*[@data-fixing-grade]").get("data-fixing-grade"))
        assert float(bar.get("cy")) + float(bar.get("r")) == pytest.approx(grade)
        poly = old.find(".//*[@data-fixing-channel]")
        points = [tuple(map(float,p.split(","))) for p in poly.get("points").split()]
        assert poly.get("data-fixing-channel") == shape
        assert max(x for x,_ in points) + min(x for x,_ in points) == pytest.approx(2*float(bar.get("cx")))
        assert min(y for _,y in points) == grade
        beam = old.find(".//*[@data-min-beam-mm]")
        assert float(beam.get("data-min-beam-mm")) == 304.8
        mm_per_px = depth / (max(y for _,y in points)-grade)
        assert float(beam.get("height")) * mm_per_px == pytest.approx(304.8,abs=.05)
        assert (float(beam.get("y"))-grade) * mm_per_px == pytest.approx(20,abs=.05)
        stone = old.findall(".//*[@data-fixing-floor-stone='20']")
        assert len(stone) == 2
        assert all(float(t.get("y")) == grade and float(t.get("height"))*mm_per_px == pytest.approx(20,abs=.05) for t in stone)
        exported = ET.fromstring(gate_svg_with_fixing_section(svg))
        assert exported.get("viewBox") == "0 0 820 776"
        assert exported.find(".//*[@data-gate-fixing-section]").get("visibility") is None
        printed = PdfReader(BytesIO(api_gate_drawing_pdf(cfg).body)).pages[0].extract_text()
        assert "Track fixing section" in printed and "min. 12" in printed and "20 mm floor stone" in printed
        rows = dict(_gate_customer_pdf_rows(q, {}, cfg))
        assert "TRACK FIXING" not in rows  # shown once, in the customer inset
        assert "CONCRETE BEAM" not in rows
