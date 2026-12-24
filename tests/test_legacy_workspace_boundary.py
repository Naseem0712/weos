"""Actual HTTP security boundary without touching any production workspace."""
from unittest.mock import patch
import json

import pytest
from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory import customer_rates, public_package_quote
from WEOS.factory.tenant_catalogue import vendor_gst

A = "36AAAAA0000A1Z5"
B = "27BBBBB0000B1Z5"
AUTH = {"X-WEOS-Session": "fixture-a"}
RAW = (
    "/api/quote/live", "/api/ventilator/quote", "/api/gate/quote", "/api/railing/quote",
    "/api/preview", "/api/shower/quote", "/api/calculate", "/api/quote/materials-list",
    "/api/quote/cart-pdf/factory", "/api/glass/compute", "/api/glass/size",
    "/api/hardware/rules/apply", "/api/weight/calculate", "/api/engineering/weight",
    "/api/weight/analyze", "/api/public/package-quote/save", "/api/finishes",
)
CATALOGUES = ("/api/products/25mm_prestige", "/api/structural/sections",
              "/api/profiles/catalogue", "/api/glass/library", "/api/glass/options",
              "/api/commercial/defaults", "/api/railing/materials", "/api/templates",
              "/api/admin/meta", "/api/quote/copy-suggestions")


@pytest.fixture(autouse=True)
def synthetic_auth(monkeypatch):
    monkeypatch.setattr("WEOS.factory.company_store.gst_for_session_token",
                        lambda token: {"fixture-a": A, "fixture-b": B}.get(token))
    monkeypatch.setattr("WEOS.factory.platform_usage.owner_gst", lambda: "")
    yield


def test_raw_routes_denied_before_handler_even_with_spoofed_company():
    c = TestClient(app)
    for path in RAW:
        for suffix in ("", "/"):
            for headers in ({}, {"X-WEOS-Session":"spoofed", "X-Company-GST":A}):
                r = c.post(path+suffix, json={"width":1200,"height":2100}, headers=headers)
                assert r.status_code == 401, (path,r.status_code,r.text[:100])
                assert r.headers["cache-control"] == "private, no-store"
    for path in CATALOGUES:
        assert c.get(path).status_code == 401, path
        assert c.get(path, headers={"X-WEOS-Session":"fake"}).status_code == 401
    assert c.get("/api/quotes").status_code == 403


def test_regular_authenticated_live_pricing_uses_own_scope_and_saved_rate():
    c = TestClient(app)
    req = dict(product="25mm_prestige",sectionSeries="25mm_prestige",system="sliding",
               width=1200,height=1500,qty=1,glass="5mm_clear_toughened",
               lookupSavedRate=True, customer="Synthetic customer")
    def saved(*args, **kw):
        assert kw["company_gst"] == vendor_gst.get()
        return {"sellingRate": 450 if vendor_gst.get()==A else 600, "saleUnit":"sqft"}
    def priced(payload):
        return {"fixtureRate":payload["sellingRate"], "fixtureCost":123}
    with patch("WEOS.factory.customer_rates.lookup_rate", side_effect=saved) as lookup, \
         patch("WEOS.factory.live_pricing.live_price", side_effect=priced):
        for token, expected in (("fixture-a",450),("fixture-b",600)):
            r=c.post("/api/quote/live",json=req,headers={"X-WEOS-Session":token})
            assert r.status_code==200, r.text[:200]
            assert r.json()["fixtureRate"]==expected
            assert r.headers["cache-control"]=="private, no-store"
        assert lookup.call_count==2
    # No authentication bypass via GST query, and prior actual saved price
    # lookup cannot fall back to an unattributed legacy customer file.
    assert c.post("/api/quote/live?gst="+A,json=req).status_code==401


def test_saved_rate_ownership_and_legacy_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(customer_rates,"data_dir",lambda:tmp_path)
    old=customer_rates.customer_path("Fixture")
    old.write_text(json.dumps({"customer":"Fixture","rates":[{"product":"p","sellingRate":500}]}))
    assert customer_rates.lookup_rate("Fixture","p",company_gst=A) is None
    assert customer_rates.lookup_rate("Fixture","p",company_gst=B) is None
    old.write_text(json.dumps({"customer":"Fixture","companyGst":A,"rates":[{"product":"p","sellingRate":500}]}))
    assert customer_rates.lookup_rate("Fixture","p",company_gst=A)["sellingRate"]==500
    assert customer_rates.lookup_rate("Fixture","p",company_gst=B) is None
    customer_rates.save_customer_rate("Fixture",product="p",selling_rate=600,company_gst=B)
    assert customer_rates.lookup_rate("Fixture","p",company_gst=B)["sellingRate"]==600
    assert json.loads(old.read_text())["rates"][0]["sellingRate"]==500


def test_public_metadata_projects_only_known_safe_fields():
    c=TestClient(app)
    row={"id":"fixture","name":"Fixture","label":"Fixture","displayName":"Fixture",
         "rate":8765,"cost":8765,"pricing":{"cost":8765},"nested":{"purchaseRate":8765}}
    with patch("WEOS.api.server.products_catalog", return_value=[row]), \
         patch("WEOS.factory.hardware_catalogue.list_hardware", return_value=[row]), \
         patch("WEOS.factory.glass_catalogue.cart_glass_options", return_value=[row]), \
         patch("WEOS.factory.section_catalogue.get_series", return_value={**row,"title":"Fixture","sections":[row]}):
        for path in ("/api/products","/api/hardware/library","/api/glass/cart-options","/api/sections/fixture"):
            public=c.get(path)
            private=c.get(path,headers=AUTH)
            assert public.status_code==private.status_code==200
            assert "8765" not in public.text
            assert "8765" in private.text
    assert c.get("/api/shower/partition-glass").status_code==200
    assert c.get("/api/sections").status_code==200
    assert c.get("/api/version").json()["buildRevision"]
    assert "dataDir" not in c.get("/api/version").json()


def test_public_package_read_and_preview_do_not_leak_or_write(tmp_path, monkeypatch):
    monkeypatch.setattr(public_package_quote,"data_dir",lambda:tmp_path)
    pq="pq_fixture_test"
    original={"quoteId":pq,"packagePrice":12000,"packagePricePerUnit":12000,
              "customer":{"name":"Private Fixture","mobile":"12345","address":"Hidden"},
              "shareToken":"private-share","projectId":"private-project","scanUrl":"private-scan",
              "selection":{"product":"25mm_prestige","widthMm":1200,"heightMm":1500,
                           "customer":"Private Fixture","purchaseRate":98765}}
    public_package_quote._save_record(pq,original)
    c=TestClient(app)
    assert c.get("/api/public/package-quote/"+pq).status_code==200
    with patch("WEOS.factory.public_package_quote.build_public_package_quote",
               return_value={"ok":True,"preview":{"svg":"<svg/>"},"packagePrice":99999}) as build:
        r=c.get("/api/public/package-quote/"+pq+"?preview=true")
        assert r.status_code==200
        assert build.call_args.kwargs["persist"] is False
    assert r.json()["packagePrice"]==12000
    for leaked in ("Private Fixture","private-share","private-project","private-scan","98765","12345","99999"):
        assert leaked not in r.text
    assert public_package_quote.load_package_quote(pq)==original
    assert c.post("/api/public/package-quote/save",json={"quoteId":pq}).status_code==401


def test_new_public_package_id_cannot_overwrite_existing_and_has_no_markup(tmp_path, monkeypatch):
    monkeypatch.setattr(public_package_quote,"data_dir",lambda:tmp_path)
    original={"quoteId":"pq_fixture_test","customer":{"name":"Private Fixture"}}
    public_package_quote._save_record(original["quoteId"],original)
    c=TestClient(app)
    req=dict(product="29mm_premium",width=1500,height=1200,qty=1,glass="10mm",
             colour="black",quoteId=original["quoteId"])
    r=c.post("/api/public/package-quote",json=req,headers=AUTH)
    assert r.status_code==200,r.text[:300]
    out=r.json()
    assert out["quoteId"]!=original["quoteId"]
    assert "markupPercent" not in out and "_internal" not in out
    assert public_package_quote.load_package_quote(original["quoteId"])==original


def test_authenticated_regular_frontend_all_confirmed_raw_routes():
    c=TestClient(app)
    sliding=dict(product="25mm_prestige",sectionSeries="25mm_prestige",system="sliding",
                 width=1200,height=1500,qty=1,trackCount=2,glassShutters=2,
                 glass="5mm_clear_toughened",colour="white")
    vent=dict(widthMm=900,heightMm=1000,qty=2,saleUnit="opening",markupPercent=25,rates=dict(
              glassPerSqft=300,outerPerRft=100,sashPerRft=100,mullionPerRft=100,handlePerPc=250,
              hingePerPc=100,louverPerSqft=200,fanOpeningPerPc=100))
    gate=dict(bayType="fixed_louvers",widthMm=1200,heightMm=1200,louverOrientation="vertical",
              louverSpacingMode="pattern_fit",frameSectionId="ms_shs_75x75_3_0",
              louverSectionId="ms_shs_25x25_2_0",louverGapMm=25,msRatePerKg=150,alRatePerBar=850)
    rail=dict(shape="straight",lengthMm=2612,heightMm=1100,panels=2,panelSizesMm=[1100,1500],
              wallStart=False,wallEnd=False,handrail=False,blocksPerGlass=2,
              extraBlocksAbove4Ft=1,supportSystem="block")
    for path, req in (("/api/quote/live",sliding),("/api/preview",sliding),
                      ("/api/ventilator/quote",vent),("/api/gate/quote",gate),
                      ("/api/railing/quote",rail)):
        r=c.post(path,json=req,headers=AUTH)
        assert r.status_code==200,(path,r.text[:400])
        assert r.headers["cache-control"]=="private, no-store"
        assert isinstance(r.json(),dict) and r.json()
