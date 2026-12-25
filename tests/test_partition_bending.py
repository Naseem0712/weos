"""Each independent bent member is billed by actual stock bars, not cut count."""
import pytest
from WEOS.factory.glass_partition_engine import compute_partition
from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicDesignBody,telescopic_design_template
from WEOS.factory.partition_infill import stock_bars

def q_with(panels, *, width=1200,height=2000,qty=1,rate=None,extra=None):
    cfg=dict(widthMm=width,heightMm=height,qty=qty,partitionConfig="1+2",glassThicknessMm=8,
             glassId="8mm_toughened",colour="matt_black",partitionDesign={"panels":panels})
    if rate is not None:cfg["partitionSetup"]={"bendingRate":rate}
    if extra:cfg.update(extra)
    return compute_partition(cfg)

def arc(pieces=2, height=61, anchor="bottom"):
    return {"dividers":[dict(zone="1",mode="arch",start=56,end=height,pieces=pieces,archAnchor=anchor)],
            "glass":{"1":{"type":"inherit"}}}

def bend(q):
    return next((r for r in q["items"] if r["key"]=="bending"),None)

def test_small_arch_two_cut_pieces_bills_one_complete_bar():
    q=q_with({"P1":arc()})
    row=bend(q)
    assert row["qty"]==1 and row["rate"]==800 and row["amount"]==800
    plan=q["bendingStockPlan"][0]
    assert 0<plan["developedLengthMm"]<plan["stockLengthMm"]
    assert len(plan["segmentLengthsMm"])==2
    assert plan["developedLengthMm"]==pytest.approx(sum(plan["segmentLengthsMm"]),abs=.001)
    assert q["costTotal"]-q_with({"P1":arc()},rate=0)["costTotal"]==pytest.approx(800)

def test_each_arch_minimum_one_bar_and_qty_scales():
    q=q_with({"P1":arc(height=31),"P2":arc(height=31,anchor="top"),"P3":arc(height=31)},qty=2)
    assert [p["stockBars"] for p in q["bendingStockPlan"]]==[1,1,1]
    assert bend(q)["amount"]==2400 and bend(q)["totalAmount"]==4800
    zero=q_with({"P1":arc(height=31),"P2":arc(height=31,anchor="top"),"P3":arc(height=31)},qty=2,rate=0)
    assert q["costTotal"]-zero["costTotal"]==pytest.approx(4800)

@pytest.mark.parametrize("pieces,expected",[(2,2),(3,3)])
def test_large_arch_actual_segments_can_use_two_or_three_bars(pieces,expected):
    q=q_with({"P1":arc(pieces=pieces,height=97)},width=2400,height=2400)
    p=q["bendingStockPlan"][0]
    assert p["developedLengthMm"]>p["stockLengthMm"]
    assert p["stockBars"]==stock_bars(p["segmentLengthsMm"],p["stockLengthMm"],q["partitionSetup"]["dividerStockKerfMm"])==expected
    assert bend(q)["amount"]==800*expected

def test_unbent_grid_and_angled_straight_bars_no_bending():
    for preset in ("geo-cross","geo-chevron","geo-diagonal"):
        t=telescopic_design_template(WoodenMaxTelescopicDesignBody(width=1200,height=2000,configuration="1+2",preset=preset))
        assert bend(q_with(t["panels"])) is None

def test_override_and_historical_snapshot():
    q=q_with({"P1":arc()},rate=950)
    assert bend(q)["rate"]==950 and q["partitionSetup"]["bendingRate"]==950
    previous=dict(q["partitionSetup"]);previous.pop("bendingRate")
    old=q_with({"P1":arc()},extra={"partitionSetup":previous})
    assert bend(old) is None and old["partitionSetup"]["bendingRate"]==0
    assert old["costTotal"]==pytest.approx(q["costTotal"]-950)
