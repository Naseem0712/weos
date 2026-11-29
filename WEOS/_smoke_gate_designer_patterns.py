"""Regression coverage for the gate designer's frame, pattern and mixed-panel controls."""

import io

from pypdf import PdfReader

from WEOS.api.server import api_gate_quote
from WEOS.factory.gate_engine import gate_customer_spec_rows
from WEOS.factory.pdf_engine import build_customer_pdf_bytes
from WEOS.factory.project_engine import calculate_line

FIRST = "ms_shs_25x25_2_0"
SECOND = "ms_rhs_50x25_2_0"
THIRD = "ms_shs_25x25_2_2"
CHOKHAT = "ms_shs_75x75_3_0"
PANEL = FIRST


def main():
    cfg = {
        "bayType": "sliding_swing_gate", "chokhatEnabled": True,
        "widthMm": 3000, "heightMm": 2200,
        "leftGateWidthMm": 900, "rightGateWidthMm": 2300,
        "frameSectionId": CHOKHAT, "leafFrameSectionId": PANEL,
        "fillType": "grill", "grillOrientation": "horizontal",
        "louverPattern": [
            {"sectionId": FIRST, "gapAfterMm": 25},
            {"sectionId": SECOND, "gapAfterMm": 20},
            {"sectionId": THIRD, "gapAfterMm": 0},
        ],
    }
    response = api_gate_quote(cfg)
    quote = response["quote"]
    left, right = quote["leaves"]
    assert (left["role"], left["outerWidthMm"]) == ("swing", 900)
    assert (right["role"], right["outerWidthMm"]) == ("sliding", 2300)
    assert quote["widthMm"] == 3365
    assert right["x0Mm"] - (left["x0Mm"] + left["outerWidthMm"]) == 5
    assert quote["track"]["x0Mm"] == right["x0Mm"]
    assert quote["track"]["lengthMm"] == 4904.8
    assert len(quote["hinges"]["joints"]) == 1
    assert next(hw["qty"] for hw in quote["hardware"] if hw["catalogueId"] == "wheels") == 2
    assert response["svg"].count('data-role="chokhat"') == 3
    assert response["svg"].count('data-role="wheel"') == 2
    assert response["svg"].count('data-role="grill_bar"') == quote["bladeCountTotal"]
    for leaf in quote["leaves"]:
        layout = leaf["fill"]["layout"]["blades"]
        assert [blade["sectionId"] for blade in layout[:6]] == [FIRST, SECOND, THIRD] * 2
        assert [round(layout[i + 1]["y0"] - layout[i]["y1"], 3) for i in range(3)] == [25, 20, 0]
        assert {cut["sectionId"] for cut in quote["cuts"] if cut["leafId"] == leaf["leafId"]
                and cut["memberRole"] == "moving_leaf_rail"} == {PANEL}
    assert {cut["sectionId"] for cut in quote["cuts"] if cut["memberRole"].startswith("outer_")} == {CHOKHAT}
    assert not any(cut["memberRole"] == "support_rod" for cut in quote["cuts"])
    fixed = api_gate_quote({**cfg, "bayType": "fixed_grill", "grillOrientation": "vertical"})
    assert fixed["quote"]["grill"]["layout"]["orientation"] == "vertical"
    assert f'data-section="{SECOND}"' in fixed["svg"]
    louvers = api_gate_quote({**cfg, "bayType": "fixed_louvers", "louverOrientation": "horizontal"})
    assert louvers["quote"]["fillMetas"][0]["layout"]["orientation"] == "horizontal"
    assert f'data-section="{THIRD}"' in louvers["svg"]

    saved = {"product": "gates_privacy", "productType": "gate", "width": 3000, "height": 2200,
             "options": {"gate": cfg}, "sellingRate": 950}
    line = calculate_line(saved)
    assert line["width"] == 3365
    assert line["options"]["gate"]["louverPattern"] == cfg["louverPattern"]
    specs = dict(gate_customer_spec_rows(line["gate"]))
    assert specs["PANELS"] == "Left swing 900 mm · Right sliding 2300 mm"
    assert specs["INFILL"] == "Horizontal grill bars"
    pdf = build_customer_pdf_bytes({"quotationId": "GATE/TEST", "lines": [line]})
    printed = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "Left swing 900 mm" in printed and "Right sliding 2300 mm" in printed
    assert "Pattern blade 3" in printed
    panel_fill = {"fillType": "louvers", "orientation": "horizontal", "patternMode": "repeat",
                  "pattern": [{"sizeMm": 25, "depthMm": 25, "thicknessMm": 2, "gapAfterMm": 25},
                              {"sizeMm": 50, "depthMm": 25, "thicknessMm": 2, "gapAfterMm": 20}]}
    standalone = calculate_line({"product": "louvers_stub", "productType": "louvers",
                                 "width": 1000, "height": 1000, "options": {"panelFill": panel_fill}})
    assert standalone["layout"]["orientation"] == "horizontal"
    assert [b["sizeMm"] for b in standalone["layout"]["blades"][:4]] == [25, 50, 25, 50]
    assert standalone["options"]["panelFill"]["patternMode"] == "repeat"
    direct = {
        **cfg, "widthMm": 3365, "chokhatEnabled": False, "directWallMount": True,
        "mixedSwingSide": "R", "leftGateWidthMm": None, "rightGateWidthMm": 900,
        "hingesPerJoint": 10,
    }
    no_pillar = api_gate_quote(direct)
    with_pillar_cfg = {**direct, "midPillarEnabled": True, "midPillarWidthMm": 125, "pillarAfterPanel": 1,
                       "notes": "Confirm pillar finish on site."}
    with_pillar = api_gate_quote(with_pillar_cfg)
    before, after = no_pillar["quote"], with_pillar["quote"]
    assert after["wallPostCount"] == 0 and not any(cut["memberRole"].startswith("outer_") for cut in after["cuts"])
    assert [(leaf["role"], leaf["outerWidthMm"]) for leaf in after["leaves"]] == [("sliding", 2450), ("swing", 900)]
    assert [leaf["outerWidthMm"] for leaf in before["leaves"]] == [leaf["outerWidthMm"] for leaf in after["leaves"]]
    assert after["visualWidthMm"] == before["visualWidthMm"] + 125
    assert after["installedAreaSft"] > before["installedAreaSft"]
    assert after["masonry"]["midPillarX0Mm"] == after["leaves"][1]["x0Mm"] - 125
    assert after["hinges"]["joints"][0]["count"] == 10
    assert with_pillar["svg"].count('data-gate-hinge="1"') == 10
    assert next(hw["qty"] for hw in after["hardware"] if hw["catalogueId"] == "hinges_swing") == 10

    fixed_pillar = api_gate_quote({**with_pillar_cfg, "bayType": "fixed_grill"})["quote"]
    assert len(fixed_pillar["fixedBays"]) == 2
    assert sum(bay["widthMm"] for bay in fixed_pillar["fixedBays"]) == fixed_pillar["widthMm"]
    assert fixed_pillar["visualWidthMm"] == fixed_pillar["widthMm"] + 125
    fold = api_gate_quote({**with_pillar_cfg, "bayType": "folding_door", "rightGateWidthMm": None,
                          "foldLeft": 2, "foldRight": 2, "hingesPerJoint": 5})["quote"]
    assert len(fold["leaves"]) == 4
    assert sum(joint["count"] for joint in fold["hinges"]["joints"]) == 20
    assert fold["visualWidthMm"] == fold["widthMm"] + 125

    mixed_line = calculate_line({**saved, "serialIndex": 0, "locationName": "Direct wall gate",
                                 "options": {"gate": with_pillar_cfg}})
    fixed_line = calculate_line({**saved, "serialIndex": 1, "locationName": "Fixed grill",
                                 "options": {"gate": {**with_pillar_cfg, "bayType": "fixed_grill"}}})
    dedicated_pdf = build_customer_pdf_bytes({"quotationId": "GATE/PAGES", "lines": [mixed_line, fixed_line]})
    pages = [" ".join(page.extract_text().split()) for page in PdfReader(io.BytesIO(dedicated_pdf)).pages]
    assert any("W1" in page and "W2" not in page and "OPENING WITH PILLAR" in page for page in pages)
    assert any("W2" in page and "W1" not in page and "20% allowance" in page for page in pages)
    assert f"{mixed_line['gate']['weight']['totalKg'] * 1.2:.2f} kg with 20% allowance" in " ".join(pages)
    assert any("Confirm pillar finish on site." in page for page in pages)
    print("OK chokhat, exact mixed widths, pattern cuts and SVG, standalone louver, calculated quote and PDF")


if __name__ == "__main__":
    main()
