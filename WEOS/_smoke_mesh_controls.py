"""Existing V1 checkbox and shutter count must not disagree on fabric or powder."""
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.live_pricing import line_sell_amount
from WEOS.factory.materials_list import build_quote_materials_list

BASE = dict(product="35mm_gulf", system="sliding", width=1000, height=1000,
            qty=1, trackCount=3, glassShutters=2, glass="8mm_toughened",
            colour="white", meshRate=65, sellingRate=1000)


def main():
    results = {}
    for checked, count in [(False, 0), (True, 0), (False, 1), (True, 1), (False, 2), (True, 2)]:
        line = dict(BASE, mesh=checked, meshShutters=count)
        cost = compute_design_cost(line)
        materials = build_quote_materials_list([line])
        results[checked, count] = (cost["meshCost"], cost["aluminiumCost"], cost["coatingCost"],
                                   materials["purchaseSummary"]["coatingCost"])
    assert results[False, 0][0] == 0
    assert results[True, 0] == results[False, 1] == results[True, 1]
    assert results[False, 2] == results[True, 2]
    assert results[True, 1][0] == 349.82 and results[True, 2][0] == 699.65
    off = dict(BASE, mesh=False, meshShutters=0, options={"mesh": True, "meshCount": 2})
    actual = compute_design_cost(off)
    assert (actual["meshCost"], actual["aluminiumCost"], actual["coatingCost"]) == results[False,0][:3]
    fallback = compute_design_cost(dict(BASE, trackCount=4, mesh=False, meshShutters=0))
    assert not fallback["costComplete"] and fallback["suggestedSellRate"] is None
    assert any("Requested 4-track" in issue for issue in fallback["costIssues"])
    r = dict(BASE, trackCount=2, mesh=True, meshType="rolling")
    clean = compute_design_cost(dict(r, meshShutters=0))
    stale_count = compute_design_cost(dict(r, meshShutters=2))
    no_mesh = compute_design_cost(dict(r, mesh=False, meshShutters=0))
    assert clean["meshCost"] == stale_count["meshCost"] == 699.65
    assert clean["coatingCost"] == stale_count["coatingCost"] == no_mesh["coatingCost"]
    sale = line_sell_amount(dict(r, meshShutters=2))
    assert sale["sellingAmount"] == sale["windowAmount"] + sale["meshAmount"]
    assert compute_design_cost(dict(r, mesh=False, meshShutters=2))["meshCost"] == 0
    print("WEOS V1 mesh checkbox/count, coating, and rolling selling totals passed.")


if __name__ == "__main__":
    main()
