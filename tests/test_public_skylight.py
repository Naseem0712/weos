"""Public roof estimation uses the native engine and exact seller catalogue."""
import json
from copy import deepcopy
from unittest.mock import patch
from xml.etree import ElementTree
from WEOS.factory import public_skylight as p
from WEOS.factory import tenant_catalogue as c


def test_default_options_and_no_silent_substitution():
    options=p.skylight_options()
    assert options["defaultGlass"]=="lam_6_152_6"
    assert options["glassOptions"][2]["thicknessMm"]==13.52
    assert options["glassOptions"][3]["thicknessMm"]==14.52
    with patch.object(p, "get_glass", side_effect=FileNotFoundError):
        r=p.skylight_public_preview(2400,2400,glass="lam_5_152_8")
    assert r["status"]=="HOLD" and r["priceBeforeGst"] is None
    assert r["design"]["glassThicknessMm"]==14.52
    assert "no substitution" in r["reason"]


def test_real_native_fixed_geometry_and_100_percent_markup_from_exact_rates():
    # Use test-only overrides to emulate exact active seller rates, not live
    # supplier quotations; no source or stored rate is modified.
    sections=[p.get_structural_section(p.FRAME),p.get_structural_section(p.GRID)]
    rows=[{"key":f"vendor-catalogue:{p.WOODENMAX_CATALOGUE_GST}:structural:{s['sectionId']}",
           "payload":dict(s,id=s["sectionId"],purchaseRate=100,purchaseRateUnit="kg")} for s in sections]
    original=p.compute_gate
    snapshot={}
    def capture(cfg):
        snapshot.update(original(cfg))
        return snapshot
    with patch.object(c,"list_payloads",side_effect=lambda *a,**kw: deepcopy(rows) if "structural:" in kw.get("prefix","") else []), \
         patch.object(c,"get_json_many",return_value={}), patch.object(c,"get_json",return_value=None), \
         patch.object(p,"compute_gate",side_effect=capture):
        r=p.skylight_public_preview(2400,2400,qty=2)
    assert r["status"]=="indicative",snapshot.get("cost",{})
    assert r["priceBeforeGst"]["lineTotal"]==round(snapshot["cost"]["total"]*2,2)
    assert snapshot["skylight"]["glassThicknessMm"]==13.52
    assert r["design"]["panelCount"]==4 and r["design"]["designReviewRequired"]
    ElementTree.fromstring(r["svg"])
    for private in ("costLines","costTotal","purchaseRate","glassRatePerSft","hardwareCost","profit","cutSpecs","breakdown"):
        assert private not in json.dumps(r)
    assert c.vendor_gst.get() is None


def test_native_access_allowances_counted_per_opening_but_complete_price_held():
    original=p.compute_gate
    snapshots=[]
    def capture(cfg):
        q=original(cfg)
        snapshots.append(q)
        return q
    with patch.object(p,"compute_gate",side_effect=capture):
        manual=p.skylight_public_preview(2400,2400,qty=2,layout="manual")
        motor=p.skylight_public_preview(2400,2400,qty=2,layout="motor")
    for result,q,expected in zip((manual,motor),snapshots,(10000,55000)):
        assert result["status"]=="HOLD" and result["priceBeforeGst"] is None
        assert result["design"]["accessCount"]==1 and result["design"]["accessGeometryProvisional"]
        assert q["skylight"]["operationReady"] is False
        assert q["cost"]["breakdown"]["skylight_access_1_1"]==expected*2
        assert expected not in list(result.values())
        ElementTree.fromstring(result["svg"])


def test_missing_exact_material_is_hold_not_default():
    with patch.object(p,"get_structural_section",return_value=None):
        r=p.skylight_public_preview(2400,2400)
    assert r["status"]=="HOLD" and r["priceBeforeGst"] is None
    assert "Exact standard MS" in r["reason"]


def test_approved_public_steel_policy_prices_real_default_without_catalogue_edits(monkeypatch):
    monkeypatch.delenv(p.MS_RATE_ENV, raising=False)
    snapshot={}
    original=p.compute_gate
    def capture(cfg):
        assert cfg["msRatePerKg"]==80
        snapshot.update(original(cfg))
        return snapshot
    before=p.get_structural_section(p.FRAME)
    with patch.object(p,"compute_gate",side_effect=capture):
        r=p.skylight_public_preview(2400,2400,qty=2)
    assert r["status"]=="indicative"
    assert r["priceBeforeGst"]["lineTotal"]==round(snapshot["cost"]["total"]*2,2)
    assert abs(snapshot["cost"]["breakdown"]["iron"]-snapshot["weight"]["ironKg"]*80)<.20
    assert p.get_structural_section(p.FRAME)==before
    assert "msRatePerKg" not in json.dumps(r)


def test_custom_laminated_layers_require_confirmed_policy(monkeypatch):
    monkeypatch.delenv(p.LAMINATION_RATE_ENV, raising=False)
    with patch.object(p,"_verified_glass",return_value=None):
        r=p.skylight_public_preview(2400,2400,glass="lam_5_152_8")
        assert r["status"]=="HOLD" and "confirmed lamination" in r["reason"]
        monkeypatch.setenv(p.LAMINATION_RATE_ENV,"220")
        snapshot={}
        original=p.compute_gate
        def capture(cfg):
            snapshot.update(original(cfg))
            assert cfg["skylight"]["glassRatePerSft"] == p._leaf_rate("5mm_clear_toughened",5)+p._leaf_rate("8mm_toughened",8)+220
            return snapshot
        with patch.object(p,"compute_gate",side_effect=capture):
            r=p.skylight_public_preview(2400,2400,glass="lam_5_152_8")
        assert r["status"]=="indicative"
        assert r["design"]["glassThicknessMm"]==14.52
        assert r["priceBeforeGst"]["lineTotal"]==round(snapshot["cost"]["total"]*2,2)
        assert "glassRatePerSft" not in json.dumps(r)
    monkeypatch.setenv(p.LAMINATION_RATE_ENV,"not-a-number")
    with patch.object(p,"_verified_glass",return_value=None):
        assert p.skylight_public_preview(2400,2400,glass="lam_5_152_8")["status"]=="HOLD"
