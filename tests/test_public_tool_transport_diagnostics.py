"""Offline ASGI tests: no live public requests, identity fields or request logs."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from WEOS.api import public_mcp as public
from WEOS.db.models import PublicToolHourly, PublicToolDaily, PublicToolPlatformHourly, PublicToolTestCredential
from WEOS.factory import public_tool_usage as usage
from WEOS.factory.public_tool_report import build_report

@pytest.fixture
def db(monkeypatch,tmp_path):
    engine=create_engine("sqlite:///"+str(tmp_path/"public-tool-diag.db"))
    for model in (PublicToolHourly,PublicToolDaily,PublicToolPlatformHourly,PublicToolTestCredential):
        model.__table__.create(engine)
    @contextmanager
    def scope():
        with Session(engine) as s:
            yield s
            s.commit()
    monkeypatch.setattr("WEOS.db.engine.init_db",lambda:{"ok":True})
    monkeypatch.setattr("WEOS.db.engine.session_scope",scope)
    monkeypatch.setattr(usage,"_pending",{})
    monkeypatch.setattr(usage,"_pruned_day",None)
    yield engine
    engine.dispose()

def test_fixed_reasons_actual_http_and_tool_errors(db,monkeypatch):
    fresh=public.ObservedMCP("WEOS",stateless_http=True,json_response=True,
                            transport_security=public.mcp.settings.transport_security)
    @fresh.tool(name="get_products",annotations=public.READ)
    def deliberate_failure() -> dict[str,str]:
        raise ValueError("synthetic internal failure, not invalid arguments")
    fresh.tool(annotations=public.READ)(public.get_configurations)
    monkeypatch.setattr(public,"mcp",fresh)
    app=FastAPI();public.install(app)
    h={"Accept":"application/json, text/event-stream","Content-Type":"application/json",
       "X-WEOS-Client":"Cursor","X-WEOS-Client-Version":"2.3.4","X-WEOS-Client-Platform":"Windows"}
    req={"jsonrpc":"2.0","id":1,"method":"tools/list"}
    def rpc(name,args):
        return {"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":name,"arguments":args}}
    with TestClient(app,base_url="https://weos.allukraft.com") as c:
        assert c.post("/mcp",content=json.dumps(req),headers={**h,"Content-Type":"text/plain"}).status_code==400
        assert c.post("/mcp",content="{malformed-json",headers=h).status_code==400
        assert c.post("/mcp",json={"jsonrpc":"1.0","id":1,"method":"tools/list"},headers=h).status_code==400
        assert c.post("/mcp",json=req,headers={**h,"MCP-Protocol-Version":"1999-01-01"}).status_code==400
        assert c.get("/mcp",headers=h).status_code==405
        assert c.delete("/mcp",headers=h).status_code==405
        assert c.put("/mcp",json=req,headers=h).status_code==405
        assert c.post("/mcp",json=req,headers={**h,"Accept":"text/plain"}).status_code==406
        assert c.post("/mcp",json=req,headers={**h,"Origin":"https://example.org"}).status_code==403
        assert c.post("/mcp",json=rpc("mcp_discovery",{}),headers=h).json()["result"]["isError"] is True
        assert c.post("/mcp",json=rpc("get_configurations",{"product":"not-a-product"}),headers=h).json()["result"]["isError"] is True
        assert c.post("/mcp",json=rpc("get_products",{}),headers=h).json()["result"]["isError"] is True
        assert c.post("/mcp",json=req,headers={"Accept":h["Accept"],"X-WEOS-Client":"private@example.com","X-WEOS-Client-Version":"1.2.3","X-WEOS-Client-Platform":"private@example.com","User-Agent":"Mozilla/5.0 (iPhone; fake-device-model)"}).status_code==200
    usage.flush()
    data=usage.summary()["rows"]
    actual={(r["outcome"],r["reason"]) for r in data if r["level"]=="transport"}
    expected={"mcp_invalid_content_type","mcp_json_parse_error","mcp_invalid_jsonrpc","mcp_unsupported_protocol",
              "mcp_get_post_only","mcp_no_session_termination","mcp_method_not_supported","mcp_not_acceptable","mcp_origin_rejected"}
    assert {reason for outcome,reason in actual if outcome=="rejected"}==expected
    tool_rows={(r["tool"],r["outcome"],r["reason"]) for r in data if r["level"]=="tool"}
    assert ("unknown","rejected","unknown_tool") in tool_rows
    assert ("get_configurations","rejected","invalid_tool_arguments") in tool_rows
    assert ("get_products","error","tool_error") in tool_rows
    with Session(db) as s:
        rows=list(s.scalars(select(PublicToolPlatformHourly)))
        assert any(r.platform=="Windows" and r.client=="Cursor" and r.client_version=="2.3.4" for r in rows)
        assert any(r.platform=="iOS" and r.client=="Other" and r.client_version=="" for r in rows)
    raw=json.dumps(build_report("today"))
    for secret in ("private@example.com","fake-device-model","malformed-json","synthetic internal failure","not-a-product","1999-01-01"):
        assert secret not in raw
    assert all(len(reason)<=32 for reason in usage.REASONS)

def test_platform_aggregate_preserves_totals_and_cohort_not_identity(db):
    now=datetime(2026,12,25,3,tzinfo=timezone.utc)
    token=usage.REQUEST_SOURCE.set(("unknown","Cursor","3.2"))
    try:
        for when,platform in [(now-timedelta(hours=1),"Windows"),(now,"Windows"),(now,"iOS")]:
            hint=usage.REQUEST_PLATFORM.set(platform)
            try:
                usage.record("mcp","transport","mcp_discovery","all","success",0.1,now=when)
                usage.record("mcp","tool","get_products","all","success",0.1,now=when)
            finally: usage.REQUEST_PLATFORM.reset(hint)
    finally: usage.REQUEST_SOURCE.reset(token)
    usage.flush(now=now)
    with Session(db) as s:
        # Two platform observations in one canonical bucket must sum exactly
        # once. A separately persisted historic count cannot be reclassified.
        assert sum(r.count for r in s.scalars(select(PublicToolHourly)) if r.level=="transport")==3
        assert sum(r.count for r in s.scalars(select(PublicToolPlatformHourly)) if r.level=="transport")==3
        s.add(PublicToolDaily(date="2026-12-25",channel="mcp",level="transport",tool="transport",product="all",outcome="rejected",count=28,elapsed_ms=280))
        s.commit()
    report=build_report("today",now=now)
    assert report["metrics"]["requests"]==31 and report["metrics"]["toolAttempts"]==3
    tables={t["title"]:t for t in report["tables"]}
    p=tables["Declared client platforms (new observations only)"]["rows"]
    assert sum(r[7] for r in p)==3
    assert {r[3] for r in p}=={"Windows","iOS"}
    r=tables["Anonymous repeat-cohort activity (not users)"]["rows"]
    assert any(row[1]=="Cursor" and row[7]==2 and row[8]=="Multiple observed hours" for row in r)
    rejections=tables["Transport HTTP rejection categories"]["rows"]
    assert rejections==[["MCP","Unknown","HTTP / historical unclassified","rejected","Unavailable","Historical reason unavailable",28]]
    assert report["hourlyGraph"][-1]["discovery"]==2 and report["hourlyGraph"][-1]["estimateAttempts"]==0

def test_platform_allowlist_does_not_store_os_versions_or_arbitrary_text():
    assert usage.client_platform("macOS","private@example.com")=="macOS"
    assert usage.client_platform("private@example.com","Mozilla/5.0 (Linux; Android 18; device-long-id)")=="Android"
    assert usage.client_platform("private@example.com","Mozilla/5.0 (iPhone; CPU iPhone OS 19_1 like Mac OS X)")=="iOS"
    assert usage.client_platform("private@example.com","private@example.com")=="Unknown"
    assert usage.client_platform("private@example.com","x"*513)=="Unknown"
