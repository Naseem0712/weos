"""Official 2026 SDK protocol and historical client parity, entirely offline."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from WEOS.api import public_mcp as public
from WEOS.factory import public_tool_usage as usage
from test_public_reference_pricing import public_gate_tariffs
from test_priority_cross_surface_parity import CASES

MODERN = "2026-07-28"
LEGACY = "2025-11-25"


def test_dual_era_security_discovery_and_parity(monkeypatch, public_gate_tariffs):
    events = []
    def record(*args, **kwargs):
        events.append((args[:5], kwargs.get("reason"), usage.REQUEST_SOURCE.get()))
    monkeypatch.setattr(usage, "record", record)
    monkeypatch.setattr(usage, "flush", lambda: None)
    fresh = public.ObservedMCP()
    for f in (public.get_products, public.get_configurations, public.calculate_estimate,
              public.validate_configuration, public.compare_products):
        fresh.tool(annotations=public.READ)(f)
    monkeypatch.setattr(public, "mcp", fresh)
    app = FastAPI()
    public.install(app)
    with TestClient(app, base_url="https://weos.allukraft.com") as c:
        def modern(method, params=None, *, version=MODERN, extra=None, meta=True):
            params = dict(params or {})
            if meta:
                params["_meta"] = {
                    "io.modelcontextprotocol/protocolVersion": version,
                    "io.modelcontextprotocol/clientCapabilities": {},
                    "io.modelcontextprotocol/clientInfo": {"name": "Cursor", "version": "2.3.4"},
                }
            headers = {"Accept": "application/json, text/event-stream",
                       "MCP-Protocol-Version": version, "Mcp-Method": method}
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
            headers.update(extra or {})
            return c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method,
                                        "params": params}, headers=headers)

        def legacy(method, params=None, version=LEGACY):
            return c.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": method,
                                       "params": params or {}}, headers={
                "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": version})

        discover = modern("server/discover")
        assert discover.status_code == 200
        details = discover.json()["result"]
        assert MODERN in details["supportedVersions"]
        assert details["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "WEOS"
        assert "Mcp-Session-Id" not in discover.headers
        for version in public.HANDSHAKE_PROTOCOL_VERSIONS:
            r = legacy("initialize", {"protocolVersion": version, "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "1"}}, version)
            assert r.status_code == 200 and r.json()["result"]["protocolVersion"] == version
            assert len(legacy("tools/list", version=version).json()["result"]["tools"]) == 5

        assert {t["name"] for t in modern("tools/list").json()["result"]["tools"]} == public.PUBLIC_TOOLS
        # Same native calculation under both wire protocols for all products.
        for product, width, height in CASES:
            req = {"product": product, "width_mm": width, "height_mm": height, "qty": 2}
            params = {"name": "calculate_estimate", "arguments": {"request": req}}
            a, b = legacy("tools/call", params), modern("tools/call", params)
            assert a.status_code == b.status_code == 200
            old = a.json()["result"]["structuredContent"]
            new = b.json()["result"]["structuredContent"]
            assert old == new, product

        invalid = modern("tools/call", {"name": "get_configurations", "arguments": {"product": "private@example.com"}})
        assert invalid.json()["result"]["isError"]
        assert "private@example.com" not in invalid.text
        hold_req = {"product": "c40", "width_mm": 1000, "height_mm": 1200,
                    "layout": "side_hung_left", "glass": "dgu_6_12_6", "finish": "black", "qty": 1}
        result = modern("tools/call", {"name": "calculate_estimate", "arguments": {"request": hold_req}})
        assert result.json()["result"]["structuredContent"]["status"] == "HOLD"
        unknown = modern("unrecognized/method")
        assert unknown.status_code == 404 and unknown.json()["error"]["code"] == -32601
        unsupported = modern("server/discover", version="2099-01-01")
        assert unsupported.status_code == 400
        assert unsupported.json()["error"]["code"] == -32022
        assert MODERN in unsupported.json()["error"]["data"]["supported"]
        assert modern("tools/list", extra={"Mcp-Method": "server/discover"}).status_code == 400
        assert modern("tools/list", meta=False).status_code == 400
        assert modern("tools/list", extra={"Origin": "https://example.org"}).status_code == 403
        assert modern("tools/list", extra={"Host": "example.org"}).status_code == 421
        assert modern("tools/list", extra={"X-WEOS-Test-Token": "forged"}).status_code == 401
        assert c.post("/mcp", content="x"*33000).status_code == 413
        get = c.get("/mcp")
        assert get.status_code == 405 and get.headers["Allow"] == "POST"
        assert MODERN in get.json()["supportedProtocolVersions"]
    assert any(e[0] == ("mcp", "transport", "mcp_discovery", "all", "success") and e[2] == ("unknown", "Cursor", "2.3.4") for e in events)
    for reason in ("mcp_unsupported_protocol", "mcp_header_mismatch", "mcp_missing_metadata",
                   "mcp_origin_rejected", "mcp_host_rejected", "mcp_unknown_method",
                   "invalid_test_token", "invalid_tool_arguments"):
        assert any(e[1] == reason for e in events), reason
    assert any(e[0] == ("mcp", "tool", "calculate_estimate", "all", "hold") for e in events)
