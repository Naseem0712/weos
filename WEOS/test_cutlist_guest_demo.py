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
def test_guest_uses_engine_for_drawing_cut_sizes_and_visible_sample_price(series, layout, panes):
    data = cutlist_demo(CutListDemoInput(
        series=series, layout=layout, widthMm=1500, heightMm=1400, qty=2, markup=25,
    ))
    assert data["svg"].lstrip().startswith("<svg")
    assert len(data["cuts"]) >= 5 and len(data["materials"]) >= 5
    assert sum(p["qty"] for p in data["glassCuts"]) == panes
    assert all(p["heightMm"] < data["heightMm"] and p["widthMm"] < data["widthMm"]
               for p in data["glassCuts"])
    assert data["unitCost"] > 0 and data["unitSale"] > data["unitCost"]
    assert data["totalSale"] == data["unitSale"] * 2
    if series in {"25", "29"}:
        assert any("allowance" in x for x in data["warnings"])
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
