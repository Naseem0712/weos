"""Guest demo uses bounded shared catalog inputs without opening a workspace."""
import pytest
from fastapi.testclient import TestClient

from WEOS.api.server import app
from WEOS.factory.cutlist_guest_demo import CutListDemoInput, cutlist_demo
from WEOS.factory.tenant_catalogue import vendor_gst


@pytest.mark.parametrize("series,layout,panes", [
    ("25", "2", 2), ("25", "3", 3), ("29", "2", 2), ("29", "3", 3),
    ("35", "2", 2), ("35", "3", 3), ("16x45", "1+1", 2), ("16x45", "1+2", 3),
    ("16x45", "1+3", 4), ("16x45", "2+2", 4),
])
def test_guest_uses_engine_for_drawing_cut_sizes_and_public_selling_estimate(series, layout, panes):
    data = cutlist_demo(CutListDemoInput(
        series=series, layout=layout, widthMm=1500, heightMm=1400, qty=2, markup=25,
    ))
    assert data["svg"].lstrip().startswith("<svg")
    assert len(data["cuts"]) >= 5 and len(data["materials"]) >= 5
    assert sum(p["qty"] for p in data["glassCuts"]) == panes
    assert all(p["heightMm"] < data["heightMm"] and p["widthMm"] < data["widthMm"]
               for p in data["glassCuts"])
    assert not ({"unitCost", "markup", "markupPercent", "profit"} & data.keys())
    # Public seller catalogue currently has exact 2-track/2-glass combinations
    # only; the guest can still create all other native designs without pricing.
    if layout == "2":
        from WEOS.factory.woodenmax_window_preview import FINDER_PAGE, locked_window_preview
        pid = {"25":"25mm_prestige", "29":"29mm_premium", "35":"35mm_gulf"}[series]
        estimate = locked_window_preview(FINDER_PAGE, 1500, 1400, "6mm_toughened", "black", 2,
                                         series=pid, tracks=2, glass_count=2, mesh_count=0)
        expected = estimate["priceBeforeGst"]
        assert data["priceStatus"] == "indicative"
        assert data["unitSale"] == expected["unitPrice"]
        assert data["totalSale"] == expected["lineTotal"]
    else:
        assert data["priceStatus"] == "HOLD"
        assert "unitSale" not in data and "totalSale" not in data
    assert not any("₹" in warning or "rate:" in warning.lower() for warning in data["warnings"])
    if series == "35":
        assert any("before cutting" in x for x in data["warnings"])
        assert any("rail" in x["name"].lower() for x in data["cuts"])


def test_workspace_credentials_are_not_consulted(monkeypatch):
    import WEOS.factory.company_store as company_store

    def forbid(*args, **kwargs):
        raise AssertionError("Guest route must not resolve workspace credentials")

    monkeypatch.setattr(company_store, "gst_for_session_token", forbid)
    client = TestClient(app)
    sample = dict(series="16x45", layout="1+1", widthMm=1500, heightMm=2130)
    base = client.post("/api/cutlist/demo", json=sample)
    scoped = client.post("/api/cutlist/demo", json=sample, headers={
        "X-WEOS-Session": "synthetic-session", "Cookie": "weos_workspace=synthetic-token",
    })
    assert base.status_code == scoped.status_code == 200
    assert base.headers["Cache-Control"] == "no-store"
    assert base.json() == scoped.json()
    assert scoped.json()["glassCuts"][0]["heightMm"] == 1988
    for changes in ({"series": "unlisted"}, {"gstNo": "synthetic"}, {"widthMm": 40000},
                    {"layout": "3"}, {"finish": "white"}, {"qty": 21}, {"markup": True}):
        assert client.post("/api/cutlist/demo", json=sample | changes).status_code == 422


def test_guest_restores_vendor_context():
    sample = CutListDemoInput(series="25", layout="2", widthMm=1500, heightMm=1400)
    baseline = cutlist_demo(sample)
    token = vendor_gst.set("DUMMY-WORKSPACE")
    try:
        assert cutlist_demo(sample) == baseline
        assert vendor_gst.get() == "DUMMY-WORKSPACE"
    finally:
        vendor_gst.reset(token)


def test_legacy_markup_parameters_are_ignored_and_no_internal_financial_data():
    client = TestClient(app)
    sample = dict(series="25", layout="2", widthMm=1500, heightMm=1400, qty=2)
    baseline = client.post("/api/cutlist/demo", json=sample)
    assert baseline.status_code == 200
    out = baseline.json()
    for markup in (0, 25, 100, 200):
        tested = client.post("/api/cutlist/demo", json=sample | {"markup": markup})
        assert tested.status_code == 200
        assert tested.json() == out
    assert out["priceStatus"] == "indicative"
    assert set(out) <= {"svg","series","label","widthMm","heightMm","qty","areaSqft",
                        "priceStatus","currency","unitSale","totalSale","priceNote",
                        "cuts","glassCuts","materials","warnings"}
    assert all(set(row) == {"name", "qty", "unit"} for row in out["materials"])
    assert not any(x in out["svg"].lower() for x in ("unitcost", "costtotal", "markup", "profit", "₹"))
    for config in ({"supplyOnly":True}, {"finish":"bronze"}, {"layout":"3"}):
        response = client.post("/api/cutlist/demo", json=sample | config)
        assert response.status_code == 200
        data = response.json()
        assert data["priceStatus"] == "HOLD"
        assert not {"unitSale","totalSale","unitCost","markup","profit"} & data.keys()
        assert data["svg"] and data["cuts"] and data["glassCuts"] and data["materials"]


def test_no_public_price_on_mismatched_configuration_or_service(monkeypatch):
    from WEOS.factory import woodenmax_window_preview as public
    original = public.locked_window_preview
    req = CutListDemoInput(series="29", layout="2", widthMm=1500, heightMm=1400)
    actual = cutlist_demo(req)
    assert actual["priceStatus"] == "indicative"
    for altered in ({"glass":"8mm_toughened"}, {"serviceScope":"supply_only"},
                    {"glassShutters":3}, {"finish":"white"}, {"priceBasis":"unavailable"}):
        def mismatch(*a, **kw):
            return original(*a, **kw) | altered
        monkeypatch.setattr(public,"locked_window_preview",mismatch)
        data=cutlist_demo(req)
        assert data["priceStatus"]=="HOLD" and "totalSale" not in data


def test_guest_page_has_no_markup_input_and_fresh_script():
    client=TestClient(app)
    for path in ("/cutlist","/cutlist/guide"):
        response=client.get(path)
        assert response.status_code==200 and response.headers["cache-control"]=="no-store"
        assert 'id="markup"' not in response.text and 'id="cost"' not in response.text
        assert 'demo.js?v=public-selling-privacy1' in response.text
    js=client.get("/static/learn/demo.js?v=public-selling-privacy1").text
    assert "Review required" in js and "Estimate incomplete" in js
    assert "d.unitCost" not in js and "n('markup')" not in js
