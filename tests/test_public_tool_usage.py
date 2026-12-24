"""Public usage counts never contain individual request or customer information."""
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from unittest.mock import patch
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from WEOS.api.main import app
from WEOS.db.models import PublicToolDaily, PublicToolHourly, PublicToolTestCredential, PublicToolPlatformHourly
from WEOS.factory import public_tool_usage as usage


@pytest.fixture
def aggregates(monkeypatch, tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "usage.db"))
    for model in (PublicToolDaily, PublicToolHourly, PublicToolTestCredential, PublicToolPlatformHourly):
        model.__table__.create(engine)

    @contextmanager
    def scope():
        with Session(engine) as s:
            yield s
            s.commit()

    monkeypatch.setattr("WEOS.db.engine.session_scope", scope)
    monkeypatch.setattr("WEOS.db.engine.init_db", lambda: {"ok": True})
    monkeypatch.setattr(usage, "_pending", {})
    monkeypatch.setattr(usage, "_pruned_day", None)
    yield engine
    engine.dispose()


def test_aggregate_persistence_retention_and_no_raw_rows(aggregates):
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    usage.record("mcp", "tool", "calculate_estimate", "all", "hold", .012, now=now)
    usage.record("mcp", "tool", "calculate_estimate", "all", "hold", .028, now=now)
    usage.record("mcp", "product", "calculate_estimate", "private@example.com", "hold", 1, now=now)
    usage.record("mcp", "tool", "private@example.com", "all", "success", 1, now=now)
    usage.record("rest", "tool", "get_products", "all", "success", 1, now=now - timedelta(days=31))
    usage.flush(now=now)
    # New process begins with an empty buffer; durable counters survive.
    usage._pending.clear()
    usage._pruned_day = None
    assert usage.summary(now=now)["rows"][0]["calls"] == 2
    usage.record("mcp", "tool", "calculate_estimate", "all", "hold", .02, now=now)
    usage.flush(now=now)
    rows = usage.summary(now=now)["rows"]
    assert rows == [dict(date="2026-12-24", channel="mcp", level="tool", tool="calculate_estimate",
                         product="all", outcome="hold", traffic="unknown", client="Unknown", clientVersion="", reason="unspecified", calls=3, averageMs=20, lastCallIst="2026-12-24T05:30:00+05:30")]
    assert "private@example.com" not in json.dumps(rows)
    assert usage.summary(now=now+timedelta(days=29))["rows"][0]["calls"] == 3
    assert usage.summary(now=now+timedelta(days=30))["rows"] == []
    usage.flush(now=now + timedelta(days=90))
    with Session(aggregates) as s:
        assert not list(s.scalars(select(PublicToolHourly)))


def test_entry_points_outcome_channel_and_no_identity(monkeypatch):
    events = []
    monkeypatch.setattr(usage, "record", lambda *args, **kw: events.append(args))
    # A FastMCP session manager is single-lifespan by design. Use a fresh
    # application instance with the same public installer and production tools.
    from fastapi import FastAPI
    from WEOS.api import public_mcp as public
    fresh = public.ObservedMCP("WEOS", stateless_http=True, json_response=True,
                               transport_security=public.mcp.settings.transport_security)
    for func in (public.get_products, public.get_configurations, public.calculate_estimate,
                 public.validate_configuration, public.compare_products):
        fresh.tool(annotations=public.READ)(func)
    monkeypatch.setattr(public, "mcp", fresh)
    test_app = FastAPI()
    public.install(test_app)
    from WEOS.api.marketing_demo import router as demo_router
    test_app.include_router(demo_router)
    c = TestClient(test_app, base_url="https://weos.allukraft.com")
    def rpc(name, arguments):
        return c.post("/mcp", json={"jsonrpc":"2.0", "id":1, "method":"tools/call",
                                     "params":{"name":name,"arguments":arguments}},
                      headers={"Accept":"application/json, text/event-stream"})
    req = dict(product="shower16x45", width_mm=1000, height_mm=2100, layout="sliding")
    # ASGI lifespan needs the real existing server schema, but no usage persistence.
    monkeypatch.setattr(usage, "flush", lambda: None)
    with c:
        assert c.get("/api/public/v1/products").status_code == 200
        assert c.get("/api/public/v1/configurations?product=shower16x45").status_code == 200
        assert c.post("/api/public/v1/estimate", json=req).json()["status"] == "HOLD"
        assert c.post("/api/public/v1/estimate", json={**req, "customer": "private@example.com"}).status_code == 422
        r = rpc("calculate_estimate", {"request":req})
        assert r.json()["result"]["structuredContent"]["status"] == "HOLD"
        r = rpc("get_configurations", {"product": "shower16x45"})
        assert not r.json()["result"].get("isError", False)
        assert rpc("private@example.com", {}).json()["result"]["isError"] is True
        assert c.post("/mcp", content="x"*33000).status_code == 413
        compare = rpc("compare_products", {"requests":[req, req]})
        assert len(compare.json()["result"]["structuredContent"]["results"]) == 2
        bad = rpc("compare_products", {"requests":[req]*5})
        assert bad.json()["result"]["isError"] is True
        demo = "/api/public/v1/marketing-preview"
        assert c.post(demo, json=req).json()["status"] == "HOLD"
        assert c.post(demo, json={"product":"iron_gate","width_mm":1800,"height_mm":2100}).json()["status"] == "HOLD"
        assert c.post(demo, json={"product":"c40","width_mm":1200,"height_mm":2100}).json()["status"] == "indicative"
        assert c.post(demo, json={**req,"customer":"private@example.com"}).status_code == 422
        with patch("WEOS.api.marketing_demo.build", side_effect=Exception("private failure detail")):
            assert c.post(demo, json=req).json()["reason"] == "native_engine_error"
        with patch("WEOS.api.public_mcp.compute", side_effect=Exception("private failure detail")):
            assert c.post("/api/public/v1/estimate", json=req).json()["status"] == "HOLD"
    labels = [e[:5] for e in events]
    for channel in ("mcp","rest"):
        assert (channel,"tool","calculate_estimate","all","hold") in labels
        assert (channel,"product","calculate_estimate","shower16x45","hold") in labels
        assert (channel,"product","get_configurations","shower16x45","success") in labels
        assert any(e[0]==channel and e[1]=="transport" and e[4]=="rejected" for e in labels)
    assert labels.count(("mcp","product","compare_products","shower16x45","hold")) == 2
    assert ("mcp","tool","compare_products","all","hold") in labels
    assert ("mcp","tool","compare_products","all","rejected") in labels
    assert ("mcp","tool","unknown","all","rejected") in labels
    assert ("rest","tool","calculate_estimate","all","error") in labels
    assert ("rest","tool","calculate_estimate","all","rejected") in labels
    assert ("rest","product","calculate_estimate","shower16x45","error") in labels
    assert ("rest","product","marketing_preview","iron_gate","hold") in labels
    assert ("rest","product","marketing_preview","c40","success") in labels
    assert ("rest","tool","marketing_preview","all","rejected") in labels
    assert ("rest","tool","marketing_preview","all","error") in labels
    assert ("rest","tool","marketing_preview","all","hold") in labels
    assert "private" not in str(events) and "1200" not in str(labels)


def test_owner_report_requires_existing_verified_owner_even_if_header_spoofed(monkeypatch):
    owner = "36AAAPA0000A1ZA"
    monkeypatch.setattr("WEOS.factory.platform_usage.owner_gst", lambda: owner)
    monkeypatch.setattr("WEOS.factory.company_store.gst_for_session_token",
                        lambda token: {"valid-owner":owner,"valid-tenant":"36AAAPA0001A1ZA"}.get(token))
    with patch("WEOS.factory.public_tool_usage.summary", return_value={"rows": [], "unit": "calls"}):
        c = TestClient(app, base_url="https://weos.allukraft.com")
        url = "/api/platform/public-tool-usage"
        for h in ({}, {"X-WEOS-Session":"invalid","X-Company-GST":owner}, {"X-WEOS-Session":"valid-tenant"}):
            assert c.get(url, headers=h).status_code == 404
        r = c.get(url, headers={"X-WEOS-Session":"valid-owner"})
        assert r.status_code == 200
        assert r.headers["cache-control"] == "private, no-store"
        assert r.json() == {"rows": [], "unit":"calls"}
        with patch("WEOS.factory.public_tool_usage.issue_test_credential", return_value={"token":"mock-only","header":"X-WEOS-Test-Token","expiresInSeconds":3600}) as issue:
            for h in ({},{"X-WEOS-Session":"invalid","X-Company-GST":owner},{"X-WEOS-Session":"valid-tenant"}):
                assert c.post("/api/platform/public-tool-test-token",headers=h).status_code==404
            assert not issue.called
            r=c.post("/api/platform/public-tool-test-token",headers={"X-WEOS-Session":"valid-owner"})
            assert r.status_code==200 and r.headers["cache-control"]=="private, no-store"
            issue.assert_called_once_with("internal")



def test_unavailable_database_does_not_lose_buffer_or_block_request(monkeypatch):
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    monkeypatch.setattr(usage, "_pending", {})
    monkeypatch.setattr(usage, "_pruned_day", None)
    calls = []
    def fail(*args, **kwargs):
        calls.append(args)
        raise RuntimeError("synthetic storage unavailable")
    monkeypatch.setattr(usage, "_persist", fail)
    usage.record("rest", "tool", "get_products", "all", "success", .001, now=now)
    assert calls == []  # public hot path has no persistence I/O
    usage.flush(now=now)
    assert len(calls) == 1 and next(iter(usage._pending.values())) == (1, 1, int(now.timestamp()), int(now.timestamp()))
    usage.record("rest", "tool", "get_products", "all", "success", .003, now=now)
    assert len(calls) == 1 and next(iter(usage._pending.values())) == (2, 4, int(now.timestamp()), int(now.timestamp()))


def test_attribution_credentials_hourly_and_historical(aggregates, monkeypatch):
    now = datetime(2026,12,24,19,0,tzinfo=timezone.utc)
    internal = usage.issue_test_credential("internal")
    external = usage.issue_test_credential("external")
    assert usage.valid_test_credential(internal["token"],"internal")
    assert not usage.valid_test_credential(internal["token"],"external")
    assert usage.valid_test_credential(external["token"],"external")
    assert not usage.valid_test_credential("invalid")
    with Session(aggregates) as s:
        s.add(PublicToolDaily(date="2026-12-24",channel="mcp",level="transport",tool="transport",product="all",outcome="success",count=19,elapsed_ms=190))
        s.commit()
    for kind,client,version,h in [("internal","ChatGPT","1.2.3",0),("external","Claude","2.1",1),("unknown","Unknown","private@example.com",2)]:
        tok=usage.REQUEST_SOURCE.set((kind,client,version))
        try:
            usage.record("mcp","transport","mcp_handshake","all","success",.01,now=now+timedelta(hours=h))
            usage.record("mcp","tool","calculate_estimate","all","hold",.02,now=now+timedelta(hours=h),reason="shower_price_review")
        finally: usage.REQUEST_SOURCE.reset(tok)
    usage.flush(now=now+timedelta(hours=2))
    report=usage.summary(now=now+timedelta(hours=2))
    assert report["anonymousSessionStarts"]==3
    assert report["lastCallIst"]=="2026-12-25T02:30:00+05:30"
    assert len(report["hourly"])==6
    assert sum(r["calls"] for r in report["rows"] if r["level"]=="transport")==22
    assert any(r["traffic"]=="unknown" and r["calls"]==19 and r["lastCallIst"] is None for r in report["rows"])
    assert any(r["traffic"]=="internal" and r["clientVersion"]=="1.2.3" and r["reason"]=="shower_price_review" for r in report["rows"])
    assert "private@example.com" not in json.dumps(report)
    assert internal["token"] not in json.dumps(report) and external["token"] not in json.dumps(report)
    with Session(aggregates) as s:
        assert all(r.digest not in (internal["token"],external["token"]) for r in s.scalars(select(PublicToolTestCredential)))


def test_credential_and_mcp_stage_at_live_entrypoint(aggregates, monkeypatch):
    from fastapi import FastAPI
    from WEOS.api import public_mcp as public
    from datetime import datetime,timezone
    fresh=public.ObservedMCP("WEOS",stateless_http=True,json_response=True,transport_security=public.mcp.settings.transport_security)
    for func in (public.get_products,public.get_configurations,public.calculate_estimate,public.validate_configuration,public.compare_products):
        fresh.tool(annotations=public.READ)(func)
    monkeypatch.setattr(public,"mcp",fresh)
    app=FastAPI();public.install(app)
    internal=usage.issue_test_credential("internal")["token"]
    external=usage.issue_test_credential("external")["token"]
    headers={"Accept":"application/json, text/event-stream","X-WEOS-Test-Token":internal}
    with TestClient(app,base_url="https://weos.allukraft.com") as c:
        init={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"Claude Code","version":"2.1.3"}}}
        r=c.post("/mcp",json=init,headers=headers); assert r.status_code==200 and "result" in r.json()
        r=c.post("/mcp",json={"jsonrpc":"2.0","id":2,"method":"tools/list"},headers=headers); assert r.status_code==200
        r=c.post("/mcp",json={"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_products","arguments":{}}},headers=headers);assert "result" in r.json()
        assert c.get("/api/public/v1/products",headers={"X-WEOS-External-Token":external,"X-WEOS-Client":"Cursor","X-WEOS-Client-Version":"1.2.3"}).status_code==200
        assert c.get("/api/public/v1/products",headers={"X-WEOS-Client":"ChatGPT","X-WEOS-Client-Version":"1.2.3"}).status_code==200
        assert c.get("/api/public/v1/products",headers={"X-WEOS-Test-Token":"forged"}).status_code==401
        assert c.get("/api/public/v1/products",headers={"X-WEOS-External-Token":internal}).status_code==401
    usage.flush()
    report=usage.summary()
    rows=report["rows"]
    assert report["anonymousSessionStarts"]==1
    assert all(any(r["traffic"]=="internal" and r["tool"]==name and r["outcome"]=="success" for r in rows) for name in ("mcp_handshake","mcp_discovery","mcp_tool_call","get_products"))
    assert any(r["traffic"]=="internal" and r["client"]=="Claude Code" and r["clientVersion"]=="2.1.3" for r in rows)
    assert any(r["traffic"]=="external" and r["client"]=="Cursor" and r["clientVersion"]=="1.2.3" for r in rows)
    assert any(r["traffic"]=="unknown" and r["client"]=="ChatGPT" for r in rows)
    assert any(r["traffic"]=="unknown" and r["reason"]=="invalid_test_token" for r in rows)
