"""Fixed synthetic rates exercise the public website adapter without production traffic."""
import pytest
from WEOS.factory.public_reference_pricing import gate_preview,gate_options,shower_preview,category_budget
from WEOS.api.public_mcp import compute,Request
from WEOS.api.marketing_demo import build,Demo

@pytest.fixture(autouse=True)
def public_gate_tariffs(monkeypatch):
    for k,v in {"WM_LOUVER_GATE_PER_KG":"180","WM_LOUVER_HEAVY_HINGE_PER_LEAF":"2000",
        "WM_LOUVER_HEAVY_4X4_WHEEL_SET":"3500","WM_CNC_HEAVY_2X2_WHEEL_SET":"900",
        "WM_LOUVER_TOP_TRACK_PER_RFT":"200","WM_LOUVER_TOP_WHEEL_PER_PIECE":"1450","WM_LOUVER_TOWER_BOLT_PER_PIECE":"1500",
        "WM_CNC_POWDER_PER_KG":"35","WM_CNC_HINGE_SET_PER_LEAF":"1500","WM_CNC_WHEEL_SET":"2500",
        "WM_CNC_CHANNEL_PER_KG":"220","WM_CNC_RAIL_PER_KG":"320"}.items(): monkeypatch.setenv(k,v)

@pytest.mark.parametrize("layout",gate_options()["layouts"])
def test_gate_models(layout):
    q,price=gate_preview(2400,1800,2,layout)
    assert price["unitPrice"]==q["supplyTotal"] and price["lineTotal"]==2*q["supplyTotal"]
    r=compute(Request(product="iron_gate",width_mm=2400,height_mm=1800,qty=2,layout=layout))
    d=build(Demo(product="iron_gate",width_mm=2400,height_mm=1800,qty=2,layout=layout))
    assert r["status"]==d["status"]=="indicative"
    assert r["total_before_gst"]==d["total_before_gst"]==price["lineTotal"]
    assert d["design"]==r["design"] and "<svg" in d["svg"]
    assert "gateAmount" not in str(r) and "gateAmount" not in str(d)
def test_shower_prices():
    from decimal import Decimal,ROUND_HALF_UP
    for p,layout,g,f,rate,hardware in [
        ("shower16x45","hinged","8mm_toughened","matt_black","826.1","5203"),
        ("shower16x45","sliding","8mm_toughened","matt_black","826.1","7513"),
        ("shower_frameless","hinged","10mm_toughened","rose_gold","445.5","8668"),
        ("shower_frameless","sliding","10mm_toughened","gold","572","7513")]:
        _,q,price=shower_preview(p,1500,2100,3,layout,g,f)
        expected=(Decimal(1500*2100)/Decimal("92903.04")*Decimal(rate)+Decimal(hardware)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        assert price["unitPrice"]==float(expected) and price["lineTotal"]==float(expected*3)
        assert q["doorCount"]==1 and q["fixCount"]==1
    with pytest.raises(ValueError):
        shower_preview("shower_frameless",1500,2100,1,"sliding","10mm_toughened","rose_gold")
def test_budget_not_exact():
    r=compute(Request(product="iron_grill",width_mm=1500,height_mm=2000,qty=2))
    assert r["status"]=="indicative_range" and r["budget_min_before_gst"]<r["budget_max_before_gst"]
    assert "total_before_gst" not in r
