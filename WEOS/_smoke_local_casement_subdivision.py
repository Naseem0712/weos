"""Actual WEOS preview, quote estimate, saved cart and workshop guard."""
from copy import deepcopy
from WEOS.api.server import PreviewRequest, api_preview
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.geometry_engine import compute_two_track_layout
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.product_loader import load_product
from WEOS.factory.project_engine import calculate_line
from WEOS.factory.workshop_export import render_workshop_export


def main():
    line = {"product": "40mm_casement_standard", "width": 1600, "height": 1500,
            "system": "casement", "glass": "8mm_toughened", "qty": 1}
    bands = [{"heightMm": 1500, "panels": [
        {"role": "door", "widthMm": 800, "handleSide": "left"},
        {"role": "fix", "widthMm": 800},
    ]}]
    line["casementLayout"] = {"bands": bands}
    normal = compute_design_cost(line)
    assert normal["counts"]["panels"] == 2 and normal["counts"]["mullionCount"] == 1
    geom = load_product(line["product"])["geometry"]
    sub = {"children": [{"role": "fix"}, {"role": "door", "handleSide": "left"}]}
    for axis in ("horizontal", "vertical"):
        bay = bands[0]["panels"][1]
        bay["subdivision"] = dict(sub, axis=axis)
        design = compute_two_track_layout(line["width"], line["height"], geom,
                                         system="casement", casement_layout=line["casementLayout"])
        first, a, b = design.shutters
        assert first.index == 0 and first.operable
        assert a.index == 1 and b.index == 2
        assert not a.operable and b.operable and b.handle_side == "left"
        assert a.nom_x0 > first.nom_x1 and b.nom_x0 > first.nom_x1
        if axis == "horizontal":
            assert a.nom_y0 > b.nom_y1 and a.nom_x0 == b.nom_x0
            assert any(m.width == a.nominal_width and m.x0 == a.nom_x0 for m in design.mullions)
        else:
            assert a.nom_x1 < b.nom_x0 and a.nom_y0 == b.nom_y0
        result = api_preview(PreviewRequest(**line))
        assert not result["stub"]
        panels = result["layout"]["panels"]
        assert [p["operable"] for p in panels] == [True, False, True]
        if axis == "horizontal":
            assert panels[1]["heightMm"] < panels[0]["heightMm"]
        else:
            assert panels[1]["widthMm"] < panels[0]["widthMm"]
        cost = compute_design_cost(line)
        assert cost["counts"]["panels"] == 3 and cost["counts"]["mullionCount"] == 2
        assert cost["counts"]["sideSwingDoors"] == 2 and cost["counts"]["fixed"] == 1
        assert cost["glass"]["paneCount"] == 3
        assert cost["costComplete"] is False and cost["geometryVerified"] is False
        assert cost["suggestedSellRate"] is None and cost["total"] > normal["total"]
        saved = calculate_line(line, include_preview=True)
        options = saved["options"]
        assert options["casementLayout"]["bands"][0]["panels"][1]["subdivision"]["axis"] == axis
        reopened = {k: v for k, v in line.items() if k != "casementLayout"}
        reopened["options"] = deepcopy(options)
        assert api_preview(PreviewRequest(**line))["layout"] == api_preview(PreviewRequest(
            **{**reopened, "casementLayout": options["casementLayout"]}))["layout"]
        assert compute_design_cost(reopened)["total"] == cost["total"]
        workshop = render_workshop_export(build_quote_materials_list([line]))
        assert "Local casement subdivision is an estimate" in workshop
        assert "Do not place a final order" in workshop
    print("WEOS local casement horizontal/vertical geometry, saved estimate and workshop guard verified.")


if __name__ == "__main__":
    main()
