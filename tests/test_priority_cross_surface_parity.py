"""Local ASGI regression: same public selection via REST, MCP and website native preview.
No network or production usage; synthetic gate rates only.
"""
from fastapi.testclient import TestClient
from WEOS.api.main import app
from test_public_reference_pricing import public_gate_tariffs
import pytest

CASES=[
    ("c40",1200,1500),("c50",1200,1500),("s25",1800,1500),
    ("domal27",1800,1500),("s29",1800,1500),("gulf35",1800,1500),
    ("minimal",2400,2100),("telescopic",3000,2100),
    ("shower16x45",1500,2100),("shower_frameless",1500,2100),
    ("iron_gate",2400,1800),("iron_grill",1200,1500),
    ("aluminium_louver",1800,1500),("glass_partition",1500,2100),
    ("ventilator",600,450),("skylight",2400,2400),("folding",4000,2100)]
def test_three_surface_parity(public_gate_tariffs):
    # Full app serves website native preview / REST and MCP endpoints.
    with TestClient(app,base_url="https://weos.allukraft.com") as c:
      for product,width,height in CASES:
        req={"product":product,"width_mm":width,"height_mm":height,"qty":2}
        rest=c.post("/api/public/v1/estimate",json=req)
        web=c.post("/api/public/v1/marketing-preview",json=req)
        mcp=c.post("/mcp",headers={"Accept":"application/json, text/event-stream"},
                   json={"jsonrpc":"2.0","id":1,"method":"tools/call",
                         "params":{"name":"calculate_estimate","arguments":{"request":req}}})
        assert rest.status_code==web.status_code==mcp.status_code==200
        r,w,m=rest.json(),web.json(),mcp.json()["result"]["structuredContent"]
        # The sole permitted REST/MCP difference is the fixed referral marker.
        m={k:v.replace("?source=weos_mcp","") if k.endswith("_url") and isinstance(v,str) else v for k,v in m.items()}
        assert r==m
        assert r["status"]==w["status"] in {"indicative","indicative_range"},(product,r,w)
        for field in ("unit_before_gst","total_before_gst","budget_min_before_gst","budget_max_before_gst"):
            assert r.get(field)==w.get(field),(product,field,r.get(field),w.get(field))
        if product=="folding":
            assert w["geometry_status"]==r["geometry_status"]=="HOLD" and not w.get("svg")
        else:
            assert isinstance(w.get("svg"),str) and "<svg" in w["svg"]
        for field in ("layout","finish","glass"):
            if field in w: assert w[field]==r.get(field),(product,field)
        assert all(term not in str(w).lower() for term in ("purchase_rate","totalcost","markuppercent","customer_id","customername"))
        print(product, r["status"], "parity verified")
      for layout, extra in [
          ("fixed_full",{}),("fixed",{"divider_width_mm":440,"orientation":"right"}),("split",{"divider_width_mm":460,"orientation":"left"}),
          ("full_cutout",{"fan_diameter_mm":150}),("side_louver",{"divider_width_mm":400,"exhaust":True,"fan_diameter_mm":180,"orientation":"right"}),
          ("top_hung_fan_bottom_fixed",{"divider_width_mm":400,"top_height_mm":500,"fan_diameter_mm":150,"orientation":"right"})]:
        req={"product":"ventilator","width_mm":1000,"height_mm":900,"qty":1,"layout":layout,
             "vent_series":"50mm_casement_prestige","glass":"5mm_clear_toughened","finish":"matt_black",**extra}
        r=c.post("/api/public/v1/estimate",json=req).json()
        w=c.post("/api/public/v1/marketing-preview",json=req).json()
        m=c.post("/mcp",headers={"Accept":"application/json, text/event-stream"},json={"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"calculate_estimate","arguments":{"request":req}}}).json()["result"]["structuredContent"]
        assert r["status"]==w["status"]==m["status"]
        assert r["selected_dimensions"]==w["selected_dimensions"]==m["selected_dimensions"]
        assert r.get("total_before_gst")==w.get("total_before_gst")==m.get("total_before_gst")
        assert w["svg"] and "data-layout-preset" in w["svg"]
        print("ventilator",layout,r["status"],"parity verified")
      for product, expected in [("c40","HOLD"),("c50","indicative")]:
        req={"product":product,"width_mm":1000,"height_mm":1200,"layout":"side_hung_left","glass":"dgu_6_12_6","finish":"black","qty":1}
        r=c.post("/api/public/v1/estimate",json=req).json()
        w=c.post("/api/public/v1/marketing-preview",json=req).json()
        m=c.post("/mcp",headers={"Accept":"application/json, text/event-stream"},json={"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"calculate_estimate","arguments":{"request":req}}}).json()["result"]["structuredContent"]
        assert r["status"]==w["status"]==m["status"]==expected
        assert r.get("total_before_gst")==w.get("total_before_gst")==m.get("total_before_gst")
        if product=="c40":assert r["reason"]==w["reason"]==m["reason"]=="catalogue_components_missing"
      bad={"product":"c40","width_mm":1000,"height_mm":900,"fan_diameter_mm":150}
      assert c.post("/api/public/v1/estimate",json=bad).status_code==422
      assert c.post("/api/public/v1/marketing-preview",json=bad).status_code==422
