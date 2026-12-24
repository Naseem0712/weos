"""Verify public estimates cannot leak internal shower costing or tenant data."""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory.shower_engine import compute_shower

BASE = {
    "showerDesigner": True, "halfWall": True, "halfWallWidthMm": 900, "halfWallHeightMm": 1050,
    "widthMm": 1800, "heightMm": 2100, "frameKind": "frameless", "glassThicknessMm": 10,
    "glassKind": "plain", "glassColour": "clear", "operation": "sliding", "hardwareFinish": "rose_gold",
    "slidingKit": "a2", "handle": False, "includeInstallation": True, "commercialPricing": True,
    "qty": 2, "saleUnit": "opening",
}
AUTH = {"X-WEOS-Session": "fixture-valid"}
PRIVATE_QUOTE = "/api/shower/quote"


def test_no_anonymous_shower_cost_or_bom_even_with_fake_session():
    with patch("WEOS.factory.company_store.gst_for_session_token", return_value=None):
        c = TestClient(app)
        for headers in ({}, {"X-WEOS-Session": "fake"}):
            for path in (PRIVATE_QUOTE, PRIVATE_QUOTE+"/"):
                r = c.post(path, headers=headers, json=BASE)
                assert r.status_code == 401
                assert set(r.json()) == {"detail"}


@pytest.mark.parametrize("commercial, factor", [({}, None), ({"markupPercent": 0}, 1), ({"markupPercent": 35}, 1.35)])
def test_authenticated_quote_aliases_match_commercial_not_legacy_cost(commercial, factor):
    cfg = {**BASE, **commercial}
    with patch("WEOS.factory.company_store.gst_for_session_token", return_value="36AAAPA0000A1ZA"), \
            patch("WEOS.factory.platform_usage.owner_gst", return_value=None):
        r = TestClient(app).post(PRIVATE_QUOTE, headers=AUTH, json=cfg)
    assert r.status_code == 200, r.text[:200]
    assert r.headers["cache-control"] == "private, no-store"
    q = r.json()["quote"]
    assert q["items"] and q["commercial"]["costTotal"] > 0
    assert q["sellingTotal"] == q["commercial"]["sellingAmount"]
    assert q["sellingPerUnit"] == q["commercial"]["sellingRate"]
    if factor is None:
        assert q["sellingTotal"] is None
        # Historical/factory algorithm remains intact; only the live response
        # was corrected so earlier stored quotations aren't silently repriced.
        legacy = compute_shower(cfg)
        assert legacy["sellingTotal"] == pytest.approx(legacy["costTotal"], abs=.01)
    else:
        assert q["sellingTotal"] == pytest.approx(q["commercial"]["costTotal"] * factor, abs=.01)


@pytest.mark.parametrize("product", ["shower16x45", "shower_frameless"])
@pytest.mark.parametrize("layout", ["hinged", "sliding"])
def test_public_rest_shower_selling_tariff_without_price_overrides(product, layout):
    c = TestClient(app)
    req = {"product": product, "width_mm": 1200, "height_mm": 2100, "layout": layout}
    r = c.post("/api/public/v1/estimate", json=req)
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "indicative" and out["total_before_gst"] > 0
    assert set(out) == {"product", "width_mm", "height_mm", "qty", "glass", "finish", "layout",
                        "area_sqft", "status", "currency", "scope", "unit_before_gst", "total_before_gst", "note", "panels_per_unit",
                        "name", "description", "product_url", "signup_url", "configuration_url", "design_preview_url",
                        "design_preview_note", "request_quotation_url", "request_site_measurement_url", "enquiry_note",
                        "assumptions", "confirmation_required", "estimate_mode", "assumption_note"}
    assert set(out["panels_per_unit"]) == {"fixCount", "slideCount", "openableCount"}
    for override in ({"markup": 0}, {"purchase_rate": 1}, {"customer": "not-public"}):
        assert c.post("/api/public/v1/estimate", json={**req, **override}).status_code == 422
