from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from WEOS.api.main import app
from WEOS.db.models import PublicToolHourly, PublicToolDaily, PublicToolTestCredential, PublicToolPlatformHourly
from WEOS.factory import public_tool_usage as usage
from WEOS.factory.public_tool_report import build_report, resolve_period

@pytest.fixture
def db(monkeypatch,tmp_path):
    engine=create_engine("sqlite:///"+str(tmp_path/"monitor.db"))
    for model in (PublicToolHourly,PublicToolDaily,PublicToolTestCredential,PublicToolPlatformHourly):model.__table__.create(engine)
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

def record(at,traffic,client,version,channel,level,tool,product="all",outcome="success",reason="none",secs=.05):
    token=usage.REQUEST_SOURCE.set((traffic,client,version))
    try:usage.record(channel,level,tool,product,outcome,secs,now=at,reason=reason)
    finally:usage.REQUEST_SOURCE.reset(token)

def test_filters_growth_exact_time_and_legacy(db):
    now=datetime(2026,12,25,3,tzinfo=timezone.utc)
    yesterday=now-timedelta(days=1)
    record(yesterday,"external","Cursor","1.2","mcp","transport","mcp_handshake")
    record(now-timedelta(minutes=10),"external","Cursor","1.2","mcp","transport","mcp_handshake")
    record(now,"external","Cursor","1.2","mcp","transport","mcp_discovery")
    record(now,"external","Cursor","1.2","mcp","tool","calculate_estimate")
    record(now,"external","Cursor","1.2","mcp","product","calculate_estimate","c40")
    record(now,"internal","WEOS website","1.0","rest","transport","transport")
    record(now,"internal","WEOS website","1.0","rest","tool","calculate_estimate",outcome="hold",reason="shower_price_review")
    record(now,"unknown","Unknown","private@example.com","mcp","transport","mcp_other",outcome="rejected",reason="invalid_request")
    usage.flush(now=now)
    # Earlier schema: last observation is known but exact first observation isn't.
    with Session(db) as s:
        s.add(PublicToolDaily(date="2026-12-23",channel="rest",level="transport",tool="transport",product="all",outcome="success",count=7,elapsed_ms=700))
        s.add(PublicToolHourly(date="2026-12-24",hour=7,channel="mcp",level="transport",tool="mcp_discovery",product="all",outcome="success",traffic="unknown",client="ChatGPT",client_version="2.0",reason="none",count=3,elapsed_ms=30,last_at=int(datetime(2026,12,24,2,tzinfo=timezone.utc).timestamp()),first_at=None))
        s.commit()
    r=build_report("today",traffic="external",channel="mcp",now=now)
    assert r["metrics"]["requests"]==2 and r["metrics"]["toolAttempts"]==1 and r["metrics"]["successfulCalculations"]==1
    assert r["metrics"]["sessions"]==1 and r["metrics"]["lastCallIst"]=="2026-12-25T08:30:00+05:30"
    prev=next(t for t in r["tables"] if t["title"]=="Previous period comparison")
    assert prev["rows"][0]==["Transport requests",2,1,100.0]
    client=next(t for t in r["tables"] if t["title"]=="AI client report")["rows"][0]
    assert client[1:3]==["Cursor","1.2"] and client[5:9]==["Self-reported","Verified scope","2026-12-25T08:20:00+05:30","2026-12-25T08:30:00+05:30"]
    assert r["hourlyGraph"]==[{"date":"2026-12-25","hour":8,"requests":2,"toolAttempts":1,"discovery":1,"estimateAttempts":1}]
    full=build_report("last7",now=now)
    assert full["metrics"]["requests"]==15
    assert "private@example.com" not in json.dumps(full)
    assert "oldest observed date: 2026-12-23" in full["coverageNote"]
    prior=next(t for t in full["tables"] if t["title"]=="Previous period comparison")
    assert prior["rows"][0][-2:]==[None,None]
    clients=next(t for t in full["tables"] if t["title"]=="AI client report")["rows"]
    assert any(x[1]=="ChatGPT" and "hour only" in x[7] for x in clients)
    assert any(x[1]=="Unknown" and "date only" in x[7] for x in clients)
    internal=build_report("today",traffic="internal",channel="rest",now=now)
    assert internal["metrics"]["requests"]==1 and internal["metrics"]["hold"]==1
    reason=next(t for t in internal["tables"] if t["title"]=="HOLD rejection error reasons")
    assert reason["rows"][0][-2:]==["Public shower pricing review",1]

def test_periods_invalid_and_month_alignment():
    today=date(2026,12,25)
    assert resolve_period("weekly",None,None,today)==(date(2026,12,21),today,date(2026,12,14),date(2026,12,18))
    assert resolve_period("monthly",None,None,today)==(date(2026,12,1),today,date(2026,11,1),date(2026,11,25))
    assert resolve_period("last7",None,None,today)[0]==date(2026,12,19)
    for args in [("custom","2026-12-26","2026-12-27"),("custom","2026-12-25","2026-12-24"),("custom","bad","2026-12-24"),("today","2026-12-25",None)]:
        with pytest.raises(ValueError):resolve_period(*args,today)

def test_first_at_min_and_historical_null(db):
    now=datetime(2026,12,25,3,tzinfo=timezone.utc)
    for at in [now,now-timedelta(minutes=5),now+timedelta(minutes=3)]:
        record(at,"external","Cursor","1","mcp","transport","mcp_handshake")
        usage.flush(now=now)
    with Session(db) as s:
        row=s.scalar(select(PublicToolHourly))
        assert row.first_at==int((now-timedelta(minutes=5)).timestamp()) and row.last_at==int((now+timedelta(minutes=3)).timestamp()) and row.count==3
        row.first_at=None; s.commit()
    record(now,"external","Cursor","1","mcp","transport","mcp_handshake")
    usage.flush(now=now)
    with Session(db) as s: assert s.scalar(select(PublicToolHourly)).first_at is None

def test_owner_access_and_export_filter(monkeypatch):
    owner="36AAAPA0000A1ZA"
    monkeypatch.setattr("WEOS.factory.platform_usage.owner_gst",lambda:owner)
    monkeypatch.setattr("WEOS.factory.company_store.gst_for_session_token",lambda token:{"valid-owner":owner,"valid-tenant":"36AAAPA0001A1ZA"}.get(token))
    c=TestClient(app,base_url="https://weos.allukraft.com")
    url="/api/platform/public-tool-report"
    for h in ({},{"X-WEOS-Session":"valid-tenant"},{"X-WEOS-Session":"invalid","X-Company-GST":owner}):
        assert c.get(url,headers=h).status_code==404
        assert c.get(url+"/export?format=pdf",headers=h).status_code==404
    h={"X-WEOS-Session":"valid-owner"}
    with patch("WEOS.factory.public_tool_report.build_report",return_value={"startDate":"2026-12-25","endDate":"2026-12-25","tables":[]}) as report:
        r=c.get(url+"?period=today&traffic=internal&channel=mcp",headers=h)
        assert r.status_code==200 and r.headers["cache-control"]=="private, no-store"
        report.assert_called_once_with("today",None,None,"internal","mcp")
        # Import renderer when present; no raw user data and no live calls.
        import WEOS.factory.public_tool_report_export
        with patch("WEOS.factory.public_tool_report_export.render_pdf",return_value=b"%PDF-TEST"):
            r=c.get(url+"/export?format=pdf&period=today&traffic=internal&channel=mcp",headers=h)
            assert r.status_code==200 and r.content==b"%PDF-TEST" and r.headers["content-type"]=="application/pdf"
            assert r.headers["cache-control"]=="private, no-store"
    assert c.get(url+"?period=bad",headers=h).status_code==422

def test_unrecognized_client_is_other_without_raw_identity():
    assert usage.client_label("private@example.com",explicit=True)=="Other"
    assert usage.client_label("private@example.com")=="Unknown"
    assert usage.client_version("12.34.56","Other")==""
    assert usage.client_label("Claude Code",explicit=True)=="Claude Code"

def test_additive_migration_preserves_legacy_hourly_counts(monkeypatch,tmp_path):
    from WEOS.db import engine as db_engine
    engine=create_engine("sqlite:///"+str(tmp_path/"legacy-hour.db"))
    with engine.begin() as s:
        s.execute(text("CREATE TABLE public_tool_hourly (date VARCHAR(10), count BIGINT)"))
        s.execute(text("INSERT INTO public_tool_hourly VALUES ('2026-12-24',123)"))
    monkeypatch.setattr(db_engine,"get_engine",lambda:engine)
    monkeypatch.setattr(db_engine,"_legacy_migration_engines",{})
    db_engine.ensure_legacy_columns("public_tool_hourly",{"first_at":"BIGINT"})
    db_engine.ensure_legacy_columns("public_tool_hourly",{"first_at":"BIGINT"})
    with engine.begin() as s:
        assert s.execute(text("SELECT count, first_at FROM public_tool_hourly")).one()==(123,None)
    engine.dispose()

def test_native_renderers_use_same_filtered_report(db,monkeypatch):
    from io import BytesIO
    from openpyxl import load_workbook
    from pypdf import PdfReader
    from WEOS.factory.public_tool_report_export import render_pdf,render_xlsx
    now=datetime(2026,12,25,3,tzinfo=timezone.utc)
    record(now,"external","Cursor","1.2","mcp","transport","mcp_handshake")
    record(now,"internal","WEOS website","1.0","rest","transport","transport")
    usage.flush(now=now)
    report=build_report("today",traffic="external",channel="mcp",now=now)
    pdf=render_pdf(report); workbook=load_workbook(BytesIO(render_xlsx(report)),read_only=True)
    extracted=" ".join(p.extract_text() or "" for p in PdfReader(BytesIO(pdf)).pages)
    assert "WEOS" in extracted and "2026-12-25" in extracted and "Cursor" in extracted
    assert "WEOS website" not in extracted
    assert any("Overview" in n for n in workbook.sheetnames)
    values=[v for ws in workbook for row in ws.iter_rows(values_only=True) for v in row if v is not None]
    assert "Cursor" in values and "WEOS website" not in values
    workbook.close()
