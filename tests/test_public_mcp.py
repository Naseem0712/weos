from fastapi.testclient import TestClient
from WEOS.api.main import app


def test_public_weos():
    with TestClient(app, base_url="https://weos.allukraft.com") as client:
        base = "/api/public/v1"
        def rpc(method, params):
            res = client.post("/mcp", json={"jsonrpc":"2.0", "id":1, "method":method, "params":params},
                              headers={"Accept":"application/json, text/event-stream"})
            assert res.status_code == 200, res.text
            result = res.json()["result"]
            return result
        assert client.get("/health").status_code == 200
        assert rpc("initialize", {"protocolVersion":"2025-06-18","capabilities":{},
                                  "clientInfo":{"name":"weos-test","version":"1"}})["serverInfo"]["name"] == "WEOS"
        assert len(rpc("tools/list", {})["tools"]) == 5
        rows = client.get(base+"/products").json()["products"]
        assert len(rows) == 10
        for row in rows:
            product = row["product"]
            req = dict(width_mm=3000 if product=="telescopic" else 1200, height_mm=2100, product=product)
            result = client.post(base+"/estimate", json=req).json()
            assert result == rpc("tools/call", {"name":"calculate_estimate",
                                                "arguments":{"request":req}})["structuredContent"]
            assert "Cost" not in str(result) and "markup" not in str(result)
            if product.startswith("shower"):
                assert result["status"] == "HOLD" and "panels_per_unit" in result
            else:
                assert result.get("total_before_gst",0) > 0, result
        req = dict(product="s25",width_mm=2085,height_mm=1735,qty=3)
        assert client.post(base+"/estimate",json={**req,"markup":0}).status_code == 422
        assert client.post(base+"/estimate",json={**req,"layout":"3-3-0"}).json()["status"]=="HOLD"
        assert client.post(base+"/validate",json=req).json()["status"]=="indicative"
        assert len(client.post(base+"/compare",json={"requests":[req,{**req,"product":"gulf35"}]}).json()["results"]) == 2
        assert client.post("/mcp",content="x"*33000).status_code == 413
