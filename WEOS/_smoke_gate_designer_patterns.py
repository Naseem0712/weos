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
    print("OK chokhat, exact mixed widths, pattern cuts and SVG, standalone louver, calculated quote and PDF")


if __name__ == "__main__":
    main()
