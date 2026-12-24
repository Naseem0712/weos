from fastapi.testclient import TestClient
from WEOS.api.main import app


from test_public_reference_pricing import public_gate_tariffs

def test_public_weos(public_gate_tariffs):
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
        assert len(rows) == 17
        for row in rows:
            product = row["product"]
            req = dict(width_mm=3000 if product=="telescopic" else 1200, height_mm=2100, product=product)
            result = client.post(base+"/estimate", json=req).json()
            mcp_result=rpc("tools/call", {"name":"calculate_estimate",
                                                "arguments":{"request":req}})["structuredContent"]
            for key,value in list(mcp_result.items()):
                if key.endswith("_url") and isinstance(value,str) and "?source=weos_mcp" in value:
                    mcp_result[key]=value.replace("?source=weos_mcp", "")
            assert result == mcp_result
            assert "Cost" not in str(result) and "markup" not in str(result)
            if product.startswith("shower"):
                assert result["status"] == "indicative" and "panels_per_unit" in result and result["total_before_gst"] > 0
            elif product=="folding":
                assert result["status"]=="indicative" and result["geometry_status"]=="HOLD" and result["total_before_gst"]>0
            elif product in ("aluminium_louver","iron_grill"):
                assert result["status"]=="indicative_range" and result["budget_min_before_gst"]>0
            else:
                assert result.get("total_before_gst",0) > 0, result
        req = dict(product="s25",width_mm=2085,height_mm=1735,qty=3)
        assert client.post(base+"/estimate",json={**req,"markup":0}).status_code == 422
        assert client.post(base+"/estimate",json={**req,"layout":"3-3-0"}).json()["status"]=="HOLD"
        assert client.post(base+"/validate",json=req).json()["status"]=="indicative"
        assert len(client.post(base+"/compare",json={"requests":[req,{**req,"product":"gulf35"}]}).json()["results"]) == 2
        assert client.post("/mcp",content="x"*33000).status_code == 413
        req = dict(product="s25", width_mm=1200, height_mm=2100)
        for count in (0, 1, 5):
            r = client.post("/api/public/v1/compare", json={"requests": [req] * count})
            assert r.status_code == 422
            r = client.post("/mcp", json={"jsonrpc":"2.0", "id":1, "method":"tools/call",
                                         "params":{"name":"compare_products","arguments":{"requests":[req]*count}}},
                            headers={"Accept":"application/json, text/event-stream"})
            assert r.status_code == 200
            result = r.json()["result"]
            assert result["isError"] is True
            assert "results" not in (result.get("structuredContent") or {})
        out = client.post("/api/public/v1/estimate", json=req).json()
        assert out["status"] == "indicative"
        assert "Indicative selling estimate" in out["note"]
        assert "not purchase costs or a final offer" in out["note"]
        assert "service coverage and installation availability" in out["note"]


def test_compare_has_explicit_server_length_guard():
    # Even if an MCP client fails to honor the JSON Schema array limits,
    # the handler rejects out-of-range requests before any calculation.
    import asyncio
    from unittest.mock import patch
    from WEOS.api.public_mcp import Request, compare_products
    req = Request(product="s25", width_mm=1200, height_mm=2100)
    with patch("WEOS.api.public_mcp.evaluate") as evaluate:
        for count in (0, 1, 5):
            import pytest
            with pytest.raises(ValueError, match="2 to 4"):
                asyncio.run(compare_products([req] * count))
        evaluate.assert_not_called()


def test_openai_domain_verification_token_is_opt_in_plaintext(monkeypatch):
    client = TestClient(app, base_url="https://weos.allukraft.com")
    url = "/.well-known/openai-apps-challenge"
    monkeypatch.delenv("WEOS_OPENAI_APPS_CHALLENGE", raising=False)
    assert client.get(url).status_code == 404
    challenge = "synthetic-fixture-only-1234"
    monkeypatch.setenv("WEOS_OPENAI_APPS_CHALLENGE", challenge)
    response = client.get(url)
    assert response.status_code == 200
    assert response.content == challenge.encode("utf-8")
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
