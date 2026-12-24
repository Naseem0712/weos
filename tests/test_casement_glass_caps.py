"""User-confirmed overall thickness caps; no master rate changes."""
import pytest
from WEOS.api.public_mcp import Request,compute,_get_configurations
from WEOS.factory.woodenmax_window_preview import casement_glass_rows,EURO_40,EURO_50
from WEOS.factory.ventilator_public import options,estimate
def test_caps():
    a=_get_configurations("c40");b=_get_configurations("c50")
    assert a["maximumGlassThicknessMm"]==24 and b["maximumGlassThicknessMm"]==30
    assert all(x["overallMm"]<=24 for x in a["glassSpecifications"])
    assert all(x["overallMm"]<=30 for x in b["glassSpecifications"])
    assert "dgu_6_12_6" in a["glass"] and "dgu_10_8_10" not in a["glass"]
    assert "dgu_10_8_10" in b["glass"]
    v=options()
    assert "dgu_10_8_10" not in v["glassBySeries"][EURO_40] and "dgu_10_8_10" in v["glassBySeries"][EURO_50]
    with pytest.raises(ValueError):compute(Request(product="c40",width_mm=1000,height_mm=1200,glass="dgu_10_8_10"))
    with pytest.raises(ValueError):estimate(1000,1200,1,"split","dgu_10_8_10",series=EURO_40)
def test_exact_thirty_boundary(monkeypatch):
    def row(mm):
        return {"id":f"dgu_{mm}","overallMm":mm,"makeup":"dgu","colour":"clear","glass1Mm":5,"airGapMm":mm-10,"glass2Mm":5,"rate":1.0,"toughened":True}
    monkeypatch.setattr("WEOS.factory.woodenmax_window_preview.list_glass",lambda:[row(24),row(25),row(30),row(31)])
    assert [g["overallMm"] for g in casement_glass_rows(EURO_40)]==[24]
    assert [g["overallMm"] for g in casement_glass_rows(EURO_50)]==[24,25,30]
def test_actual_dgu_pricing_and_clip_hold():
    for p in ("c40","c50"):
        r=compute(Request(product=p,width_mm=1000,height_mm=1200,glass="dgu_6_12_6",layout="side_hung_left",finish="black"))
        if p=="c40":
            assert r["status"]=="HOLD" and r["reason"]=="catalogue_components_missing" and "total_before_gst" not in r
        else:
            assert r["status"]=="indicative" and r["total_before_gst"]>0
    x=estimate(1000,1200,1,"split","dgu_6_12_6",series=EURO_40,include_svg=True)
    assert x["status"]=="HOLD" and x["hold_code"]=="catalogue_components_missing" and "total_before_gst" not in x
    x=estimate(1000,1200,1,"split","dgu_6_12_6",series=EURO_50,include_svg=True)
    assert x["status"]=="indicative" and x["total_before_gst"]>0
