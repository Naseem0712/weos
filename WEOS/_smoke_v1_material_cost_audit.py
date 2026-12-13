"""V1 costing regressions on the original WEOS engine; no production catalogue writes."""
from math import isclose
from unittest.mock import patch
from WEOS.factory.design_cost import compute_design_cost, compute_quote_design_costs
from WEOS.factory.materials_list import build_quote_materials_list, materials_list_html
from WEOS.factory.mesh_addon import mesh_fabric_for_line
from WEOS.factory.product_loader import load_product

BOX = dict(product="35mm_gulf", system="sliding", trackCount=2, glassShutters=2,
           width=1000, height=1000, glass="8mm_toughened", glassRate=120, qty=1)
# This is the taught workshop example, not the catalogue for a real series.
GEOMETRY = {
    "openingMarginWidthMm": 5, "openingMarginHeightMm": 5,
    "leftTrackTakeupMm": 20, "rightTrackTakeupMm": 20,
    "leftTrackCollarMm": 0, "rightTrackCollarMm": 0, "topGuideTakeupMm": 25,
    "railProjectionMm": 3, "interlockOverlapMm": 22, "closingGapMm": 10,
    "handleFaceMm": 58, "interlockFaceMm": 22, "handleCollarMm": 0, "interlockCollarMm": 0,
    "horizontalCutIncrementMm": 1, "topSashFaceMm": 60, "bottomSashFaceMm": 60,
    "railSeatAdjustmentMm": 0, "singleGlassReducerMaxThicknessMm": 12,
    "glass": {"sgu": {"handleBiteMm": 12, "interlockBiteMm": 8, "topBiteMm": 10,
                      "bottomBiteMm": 10, "glassMarginWidthMm": 5, "glassMarginHeightMm": 5}},
}


def main():
    raw = load_product("35mm_gulf", strict=False)
    product = dict(raw, s35CutGeometry=GEOMETRY)
    cost = compute_design_cost(BOX, product=product)
    assert cost["geometryVerified"] and isclose(cost["areaSft"], 10.764)
    assert cost["cutGeometry"] == dict(jambMm=995, horizontalTrackMm=955, sashVerticalMm=967,
                                      sashHorizontalMm=403, railMm=955, glassWidthMm=418,
                                      glassHeightMm=862, innerSashWidthMm=403.5, innerSashHeightMm=847), cost["cutGeometry"]
    assert cost["glass"]["panes"] == [{"widthMm": 418, "heightMm": 862}]*2
    rail = next(h for h in cost["hardware"] if "track rail" in h["name"].lower())
    assert isclose(rail["qty"], 1.910/.3048)
    uses = {("track",.995),("track",.955),("shutter_handle",.967)}
    assert uses <= {(x["use"],x["lengthM"]) for x in cost["cutSpecs"]}
    assert sum(x["lengthM"] == .403 for x in cost["cutSpecs"]) == 4, cost["cutSpecs"]
    assert cost["usedProfileKgPerWindow"] > 0
    assert cost["glassPaneWeightsKg"] == [7.2063,7.2063], cost["glassPaneWeightsKg"]

    unconfigured = compute_design_cost(BOX, product=dict(raw, s35CutGeometry=None))
    assert not unconfigured["geometryVerified"] and not unconfigured["costComplete"]
    assert unconfigured["suggestedSellRate"] is None
    dgu = compute_design_cost(dict(BOX, glass="dgu_5_12_5"), product=product)
    assert not dgu["geometryVerified"] and "dgu" in dgu["costIssues"][0]
    unknown = compute_design_cost(dict(BOX, glass="nonexistent"), product=product)
    assert not unknown["geometryVerified"] and not unknown["glassPaneWeightsKg"]

    mesh = dict(BOX, trackCount=3, meshShutters=1, meshRate=65)
    m1 = mesh_fabric_for_line(mesh)
    mesh["meshShutters"] = 2
    m2 = mesh_fabric_for_line(mesh)
    assert isclose(m2["areaSqft"], m1["areaSqft"]*2, abs_tol=.0001)
    assert m2["amountUnit"] == 699.65 and not m2["fabricVerified"]
    verified = dict(mesh, meshFabricCutsMm=[{"widthMm":400,"heightMm":900},
                                            {"widthMm":450,"heightMm":900}])
    assert mesh_fabric_for_line(verified)["fabricVerified"]
    assert mesh_fabric_for_line(verified)["areaSqft"] == 8.2344
    assert mesh_fabric_for_line(dict(verified, meshType="rolling"))["areaSqft"] == 10.7639

    slim = compute_design_cost(dict(BOX, product="35mm_gulf_slim"))
    assert slim["missingMaterialRates"] and slim["missingProfileWeights"] and not slim["costComplete"]
    assert slim["suggestedSellRate"] is None
    case = dict(BOX, product="40mm_casement_standard", system="casement", width=1600, height=1500,
                casementLayout={"bands": [{"heightMm":1500,"panels":[{"role":"door","widthMm":900},
                                                                       {"role":"fix","widthMm":700}]}]})
    for testline in (BOX, case):
        single = build_quote_materials_list([testline])
        double = build_quote_materials_list([dict(testline, qty=2)])
        u, d = single["lines"][0], double["lines"][0]
        assert isclose(u["usedCutCostPerWindow"], d["usedCutCostPerWindow"], abs_tol=.02)
        assert isclose(u["stockBasisCostPerWindow"], u["usedCutCostPerWindow"]+u["stockBalanceCost"], abs_tol=.02)
        assert isclose(double["glassSummary"][0]["areaSft"], 2*single["glassSummary"][0]["areaSft"])
        for x,y in zip(single["materialsSummary"],double["materialsSummary"]):
            assert isclose(x["qty"]*2,y["qty"])
            assert isclose((x["weightKg"] or 0)*2,y["weightKg"] or 0)
        assert "used cuts" in materials_list_html(single)
    q = compute_quote_design_costs([BOX])
    assert q["lines"][0]["cost"]["geometryVerified"]
    assert q["lines"][0]["cost"]["suggestedSellRate"] is None

    from WEOS.factory.live_pricing import live_price
    with patch("WEOS.factory.design_cost.compute_design_cost", return_value={
        "ok": True, "costEngine": "live", "perWindowCost": 250, "unitTotal": 300,
        "total": 600, "profitAmount": 100, "suggestedSellRate": None,
    }):
        assert live_price(dict(BOX, qty=2))["cost"]["total"] == 500
    print("V1 material, glass, mesh, stock, quantity and profit regressions passed")


if __name__ == "__main__":
    main()
