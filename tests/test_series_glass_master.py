"""Boundary and native/public policy regression for owner-approved glass envelopes."""
import pytest
from WEOS.factory.glass_compatibility import RULES, glass_issue, measured_glass
from WEOS.factory.glass_catalogue import get_glass
from WEOS.factory.design_cost import compute_design_cost
from WEOS.api.public_mcp import _get_configurations, Request, compute
from WEOS.api.server import api_glass_cart_options

def dgu(mm, a=5,b=5):
    return dict(makeup="dgu",overallMm=mm,glass1Mm=a,airGapMm=mm-a-b,glass2Mm=b,rate=1)
def single(mm):
    return dict(makeup="single",overallMm=mm,rate=1)
def lam(mm):
    return dict(makeup="laminated",overallMm=mm,glass1Mm=6,pvbMm=1.52,glass2Mm=mm-7.52,rate=1)

@pytest.mark.parametrize("series,cap",[(k,v["maximumMm"]) for k,v in RULES.items()])
def test_every_series_boundary(series,cap):
    assert glass_issue(series,single(8)) is None
    assert glass_issue(series,single(cap)) is None
    assert glass_issue(series,single(cap+.01))
    if series=="minimul":
        assert glass_issue(series,lam(13.52)) is None
        assert glass_issue(series,lam(13.53))
        assert glass_issue(series,dgu(13))
    elif series=="telescopic":
        assert glass_issue(series,dgu(10,3,3))
        assert glass_issue(series,dict(makeup="laminated",overallMm=9.52,glass1Mm=4,glass2Mm=4,pvbMm=1.52))
    else:
        assert glass_issue(series,dgu(cap)) is None
        assert glass_issue(series,dgu(cap+.01))
        if series=="25mm_prestige":
            assert glass_issue(series,dgu(18,6,6))
            assert glass_issue(series,dgu(16))
    assert glass_issue(series,{**dgu(30),"overallMm":8})

@pytest.mark.parametrize("public,series", [("s25","25mm_prestige"),("domal27","27mm_domal"),("s29","29mm_premium"),("gulf35","35mm_gulf"),("minimal","minimul"),("c40","40mm_casement_standard"),("c50","50mm_casement_prestige")])
def test_real_catalogue_choices(public,series):
    opts=_get_configurations(public)
    private=api_glass_cart_options()["glassCompatibility"]["allowedIds"][series]
    assert opts["maximumGlassThicknessMm"]==RULES[series]["maximumMm"]
    assert opts["defaultGlass"] in opts["glass"]
    assert set(opts["glass"]) <= set(private)
    for gid in opts["glass"]:
        assert glass_issue(series,get_glass(gid)) is None
    for gid in ["dgu_10_8_10","dgu_6_12_6","dgu_5_8_5"]:
        issue=glass_issue(series,get_glass(gid))
        if issue:
            assert gid not in opts["glass"] and gid not in private
            with pytest.raises(ValueError):
                compute(Request(product=public,width_mm=1200,height_mm=1400,glass=gid))
            result=compute_design_cost(dict(product=series,sectionSeries=series,glass=gid,width=1200,height=1400))
            assert result["reason"]=="unsupported_glass" and result["total"]==0 and not result["geometryVerified"]

def test_telescopic_choices():
    opts=_get_configurations("telescopic")
    assert opts["maximumGlassThicknessMm"]==10
    assert "8mm_toughened" in opts["glass"]
    assert "dgu_5_8_5" not in opts["glass"]
    with pytest.raises(ValueError):
        compute(Request(product="telescopic",width_mm=2500,height_mm=2100,glass="dgu_5_8_5"))

def test_native_preview_uses_exact_new_glass():
    from WEOS.factory.product_loader import load_product, apply_customer_options
    p=load_product("25mm_prestige")
    chosen=apply_customer_options(p,glass="dgu_5_8_5")
    assert chosen["glass"]["thicknessMm"]==18
    assert chosen["glass"]["_selectedOption"]=="dgu_5_8_5"
    with pytest.raises(ValueError):
        apply_customer_options(p,glass="dgu_6_12_6")

def test_actual_endpoint_boundary_parity():
    from fastapi.testclient import TestClient
    from WEOS.api.main import app
    with TestClient(app,base_url="https://weos.allukraft.com") as c:
        # Each series gets a real catalogue boundary selection and a prohibited pack.
        for public,allowed,rejected in [
            ("s25","dgu_5_8_5","dgu_6_12_6"),
            ("domal27","dgu_5_8_5","dgu_6_12_6"),
            ("s29","dgu_5_8_5","dgu_6_12_6"),
            ("gulf35","dgu_10_8_10","not_a_glass"),
            ("minimal","10mm_toughened","dgu_5_8_5"),
            ("telescopic","10mm_toughened","dgu_5_8_5"),
            ("c40","dgu_6_12_6","dgu_10_8_10"),
            ("c50","dgu_10_8_10","not_a_glass"),
        ]:
            for glass in (allowed,rejected):
                req=dict(product=public,width_mm=1800,height_mm=1600,glass=glass)
                if public=="telescopic":req.update(width_mm=2500,height_mm=2100)
                if public=="minimal":req.update(width_mm=2400,height_mm=2100)
                r=c.post("/api/public/v1/estimate",json=req)
                w=c.post("/api/public/v1/marketing-preview",json=req)
                m=c.post("/mcp",headers={"Accept":"application/json,text/event-stream"},json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"calculate_estimate","arguments":{"request":req}}})
                if glass==allowed:
                    assert r.status_code==w.status_code==m.status_code==200,(public,r.text,w.text,m.text)
                    a,b,z=r.json(),w.json(),m.json()["result"]["structuredContent"]
                    assert a["status"]==b["status"]==z["status"]
                    assert a.get("total_before_gst")==b.get("total_before_gst")==z.get("total_before_gst")
                    assert a.get("glass")==b.get("glass")==z.get("glass")==glass
                else:
                    assert "total_before_gst" not in r.json() and "total_before_gst" not in w.json()
                    assert "total_before_gst" not in str(m.json())
