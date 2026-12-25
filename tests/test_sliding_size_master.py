import pytest
from WEOS.factory.sliding_size_rules import size_issue,RULES,PUBLIC_SERIES,public_size_limits
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.product_loader import load_product
from WEOS.api.public_mcp import Request,compute,_get_configurations
from WEOS.api.marketing_demo import Demo,build

@pytest.mark.parametrize("series,maxh",[(s,r["maximumHeightMm"]) for s,r in RULES.items()])
def test_height_boundaries(series,maxh):
    assert size_issue(series,3000,maxh,2) is None
    assert "maximum opening height" in size_issue(series,3000,maxh+.1,2)
    if series!="minimul":
        assert size_issue(series,25000,maxh,6) is None  # no width rule on the physical series

@pytest.mark.parametrize("count,w",[(2,3657.6),(4,7315.2)])
def test_minimul_width_per_shutter(count,w):
    assert size_issue("minimul",w,3657.6,count) is None
    assert "maximum opening width" in size_issue("minimul",w+.1,3000,count)
    p=load_product("minimul")
    line=dict(product="minimul",sectionSeries="minimul",system="sliding",width=w,height=2500,qty=1,trackCount=2,glassShutters=count,opening="center" if count==4 else "side",glass="10mm_toughened",colour="black")
    r=compute_design_cost(line,product=p)
    assert r["hardware"] and (r["perWindowCost"] or r.get("budgetEstimatePerWindow"))>0
    invalid=compute_design_cost({**line,"width":w+.1},product=p)
    assert not invalid["hardware"] and invalid["total"]==0
    assert "maximum opening width" in " ".join(invalid["costIssues"])

def test_native_height_and_stock():
    p="25mm_prestige"
    line=dict(product=p,sectionSeries=p,system="sliding",width=12000,height=2743.2,qty=1,trackCount=3,glassShutters=4,glass="6mm_toughened",colour="white",mesh=False)
    r=compute_design_cost(line,product=load_product(p))
    assert r["longStockJoinPending"] and not r["geometryVerified"]
    assert any(g["overlengthCuts"] for g in r["nestGroups"])
    invalid=compute_design_cost({**line,"height":2743.3},product=load_product(p))
    assert invalid["reason"]=="unsupported_dimensions" and invalid["total"]==0
    assert not invalid["cutSpecs"]

CASES=[("minimal",3657.6,3657.6,"2"),("minimal",7315.2,3657.6,"4"),
       ("s25",12000,2743.2,"3-4-0"),("domal27",8000,2743.2,"3-4-0"),
       ("s29",8000,2743.2,"3-4-0"),("gulf35",8000,3657.6,"3-4-0")]
def test_public_rest_mcp_marketing_parity():
    from fastapi.testclient import TestClient
    from WEOS.api.main import app
    with TestClient(app,base_url="https://weos.allukraft.com") as c:
      for product,w,h,layout in CASES:
        config=c.get("/api/public/v1/configurations",params={"product":product}).json()
        assert config["dimensionRules"]==RULES[PUBLIC_SERIES[product]]
        assert config["preview_limits"]==public_size_limits(product)
        for height in (h,h+.1):
          req=dict(product=product,width_mm=w,height_mm=height,layout=layout)
          r=c.post("/api/public/v1/estimate",json=req).json()
          m=c.post("/mcp",headers={"Accept":"application/json,text/event-stream"},json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"calculate_estimate","arguments":{"request":req}}}).json()["result"]["structuredContent"]
          d=c.post("/api/public/v1/marketing-preview",json=req).json()
          assert r["status"]==m["status"]==d["status"]
          if height==h:
            assert r["status"]=="indicative" and r["total_before_gst"]==m["total_before_gst"]==d["total_before_gst"]
            assert d["svg"] and d["size_mm"]==[w,h]
            assert r["glazingValidation"]["status"]=="HOLD"
            assert "design_preview_url" in r
          else:
            assert r["reason"]==m["reason"]==d["reason"]=="unsupported_dimensions"
            assert "total_before_gst" not in r and "total_before_gst" not in d
      for count,w in [("2",3657.7),("4",7315.3)]:
        req=dict(product="minimal",width_mm=w,height_mm=2500,layout=count)
        assert c.post("/api/public/v1/estimate",json=req).json()["reason"]=="unsupported_dimensions"
        assert c.post("/api/public/v1/marketing-preview",json=req).json()["reason"]=="unsupported_dimensions"
