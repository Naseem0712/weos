"""Window factory costing parity with Glass Engine rate units (no writes)."""
from math import isclose
from unittest.mock import patch

from WEOS.factory.design_cost import _glass_cost
from WEOS.factory.glass_catalogue import build_glass_spec, commercial_rate_for_spec


def calc(spec, *, qty=1, override=None, cart_option=False):
    line = {"glass": spec["id"]}
    if override is not None:
        line["options"] = {"glassRate": override}
    order = {"areaSft": 1_000_000 / 92903.04, "panes": [{"widthMm": 1000, "heightMm": 1000}]}
    with patch("WEOS.factory.glass_catalogue.get_glass", return_value=None if cart_option else spec), patch(
        "WEOS.factory.glass_catalogue.cart_glass_options", return_value=[spec] if cart_option else []
    ):
        return _glass_cost(line, width_mm=1000, height_mm=1000, qty=qty, order=order)


def main():
    spec = build_glass_spec(makeup="single", thickness_mm=8, rate=1000, rate_unit="sqm")
    for cart_option in (False, True):
        result = calc(spec, qty=2, cart_option=cart_option)
        assert result["amount"] == 2000.00, result
        assert result["sourceRate"] == 1000 and result["sourceRateUnit"] == "sqm"
        assert isclose(result["unitRate"], 92.90304) and result["unitRateUnit"] == "sqft"
        assert result["rateSource"] == ("cart_catalogue" if cart_option else "catalogue")
    override = calc(spec, override=120)
    assert override["amount"] == 1291.67 and override["sourceRateUnit"] == "sqft"
    assert override["rateSource"] == "line_override"

    normal = calc(dict(spec, rate=100, rateUnit="sqft"))
    assert normal["amount"] == 1076.39 and normal["unitRate"] == 100

    # Missing-catalogue-rate commercial fallback is already per square foot.
    fallback = calc(dict(spec, rate=None, toughened=True))
    assert fallback["sourceRateUnit"] == "sqft" and fallback["rateSource"] == "commercial_fallback"
    assert fallback["unitRate"] == fallback["sourceRate"] > 0

    # Commercial DGU / laminated formulas stay in their own rate basis even
    # if a loaded record carried an older unit label.
    for makeup, overall in (("dgu", 22), ("laminated", 11.52)):
        pack = build_glass_spec(makeup=makeup, overall_mm=overall, rate=1000, rate_unit="sqm")
        for cart_option in (False, True):
            result = calc(dict(pack, rateUnit="sqm"), cart_option=cart_option)
            assert result["sourceRateUnit"] == "sqft" and result["rateSource"] == "commercial_formula"
            assert result["unitRate"] == commercial_rate_for_spec(pack)["rate"]
    print("Window glass rate units, quantities and unchanged commercial formula verified")


if __name__ == "__main__":
    main()
