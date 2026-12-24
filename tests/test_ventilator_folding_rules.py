from unittest.mock import patch
import pytest

from WEOS.factory.ventilator_engine import compute_ventilator
from WEOS.factory.ventilator_catalogue import DEFAULT_SERIES, enrich_config
from WEOS.factory.ventilator_public import estimate
from WEOS.factory.folding_policy import (
    MAX_LEAF_MM, resolve_fold_counts, folding_hardware_package, public_folding_price_hold,
)
from WEOS.factory.tenant_catalogue import vendor_gst


def test_ventilator_minimum_bills_per_opening_without_altering_geometry():
    req=dict(widthMm=600,heightMm=450,qty=3,manualRatePerUnit=100)
    q=compute_ventilator(req)
    assert q["sectionSeries"]==DEFAULT_SERIES
    assert q["outerProfile"]=="38.6×40 mm"
    assert (q["widthMm"],q["heightMm"])==(600,450)
    assert q["areaSqft"]==pytest.approx(600*450/92903.04,abs=.0001)
    assert q["billableQty"]==12 and q["sellingTotal"]==1200
    q2=compute_ventilator({**req,"minimumBillingSqft":6,"sectionSeries":"50mm_casement_prestige"})
    assert q2["outerProfile"]=="46×50 mm" and q2["billableQty"]==18
    assert q2["sellingTotal"]==1800 and q2["areaSqft"]==q["areaSqft"]
    assert q2["pricingConfig"]["minimumBillingSqft"]==6
    q3=compute_ventilator({**req,"saleUnit":"opening"})
    assert q3["billableQty"]==3 and q3["sellingTotal"]==300
    with pytest.raises(ValueError,match="minimum"):
        compute_ventilator({**req,"minimumBillingSqft":-1})


def test_actual_catalogue_fallback_and_missing_material_hold():
    req=dict(widthMm=600,heightMm=450,qty=2,mode="split",remainFill="glass",
             glassId="5mm_clear_toughened",glassColour="clear",glassThicknessMm=5,
             glassToughened=True,markupPercent=100,supplyOnly=True)
    q=compute_ventilator(req)
    assert q["minimumBillingSqft"]==4 and q["billableQty"]==8
    assert q["sellingTotal"]==pytest.approx(q["bomTotal"]*4,abs=.01)
    assert q["pricingConfig"]["rates"]["glassPerSqft"]>0
    assert q["pricingConfig"]["rates"]["outerPerRft"]>0
    with pytest.raises(ValueError,match="incomplete"):
        compute_ventilator({**req,"glassId":"5mm_frosted_tuff","glassColour":"frosted"})
    # Explicit vendor rate is retained rather than overwritten by shared defaults.
    q2=compute_ventilator({**req,"rates":{"glassPerSqft":222}})
    assert q2["pricingConfig"]["rates"]["glassPerSqft"]==222


def test_public_only_sell_price_and_default_glass_hold():
    with patch("WEOS.factory.ventilator_catalogue.read_defaults",
               return_value={"sectionSeries":DEFAULT_SERIES,"minimumBillingSqft":4,"rates":{}}):
        q=estimate(600,450,2,"fixed","5mm_clear_toughened","matt_black",include_svg=True)
        assert q["status"]=="indicative" and q["total_before_gst"]>0
        assert q["billable_sqft"]==8 and q["area_sqft"]<8
        private={"bomTotal","cost","rates","markup","items","profit","pricingConfig"}
        assert not private.intersection(q)
        assert "₹" not in q["svg"]
        hold=estimate(600,450,2,"split","5mm_frosted_tuff","matt_black")
        assert hold["status"]=="HOLD" and "total_before_gst" not in hold
        assert vendor_gst.get() is None


def test_vendor_scoped_defaults_and_saved_legacy_billing():
    from WEOS.factory.project_engine import calculate_line
    from WEOS.factory.live_pricing import line_sell_amount
    base=dict(product="bathroom_ventilator",productType="bathroom_ventilator",
              width=600,height=450,qty=2,sellingRate=100,saleUnit="sqft")
    cfg={"mode":"split","widthMm":600,"heightMm":450,"manualRatePerUnit":100}
    new=calculate_line({**base,"ventilator":cfg},include_preview=False)
    assert new["selling"]["billableQty"]==8
    assert new["selling"]["sellingAmount"]==800
    saved={**base,"options":new["options"]}
    assert line_sell_amount(saved)["sellingAmount"]==800
    old={**base,"options":{"ventilator":cfg,"ventilatorQuote":{"sellingTotal":581.26}}}
    old_result=calculate_line(old,include_preview=False)
    assert old_result["ventilator"]["minimumBillingSqft"]==0
    assert old_result["ventilator"]["sectionSeries"]=="50mm_casement_prestige"
    assert old_result["selling"]["sellingAmount"]==pytest.approx(581.25,abs=.03)


def test_folding_counts_auto_and_hard_limit():
    assert resolve_fold_counts(4500)==(3,2)
    l,r=resolve_fold_counts(3000)
    assert 762 <= 3000/(l+r) <= 1066.8
    assert resolve_fold_counts(MAX_LEAF_MM*2,2,0)==(2,0)
    with pytest.raises(ValueError,match="4 ft"):
        resolve_fold_counts(MAX_LEAF_MM*2+.1,2,0)
    with pytest.raises(ValueError,match="both"):
        resolve_fold_counts(2000,left=2)
    with pytest.raises(ValueError,match="32"):
        resolve_fold_counts(1e12)
    q=folding_hardware_package(4)
    assert q["qty"]==4 and q["amount"]==6000 and q["includesTrack"]
    assert folding_hardware_package(4,rate_per_leaf=1800)["amount"]==7200
    assert public_folding_price_hold()["status"]=="HOLD"


def test_actual_native_folding_geometry_and_no_sliding_impact():
    from WEOS.factory.geometry_engine import compute_two_track_layout
    geom=dict(trackWidth=40,frameWidth=40,interlockWidth=20,overlap=20,glassClip=10)
    l=compute_two_track_layout(4000,2100,geom,system="bifold")
    assert all(x.outer.width<=MAX_LEAF_MM for x in l.shutters)
    assert 762<=l.shutters[0].outer.width<=1066.8
    with pytest.raises(ValueError,match="4 ft"):
        compute_two_track_layout(4000,2100,geom,system="bifold",fold_left=2,fold_right=1)
    sliding=compute_two_track_layout(4000,2100,geom,system="sliding",track_count=2,glass_count=2)
    assert sliding.system=="sliding" and len(sliding.shutters)==2


def test_scoped_editable_vendor_defaults_never_share_other_workspace(monkeypatch):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from WEOS.api.ventilator_settings import router
    stores={}
    def auth(request):
        key=request.headers.get("X-WEOS-Session")
        if key not in {"fixture-a","fixture-b"}:
            raise HTTPException(401,"Sign in")
        return key
    monkeypatch.setattr("WEOS.factory.company_workspace.require_company_gst", auth)
    monkeypatch.setattr("WEOS.db.durable_store.get_json", lambda key: stores.get(key))
    monkeypatch.setattr("WEOS.db.durable_store.put_json",
                        lambda k,_kind,data: (stores.__setitem__(k,data) or True))
    app=FastAPI();app.include_router(router);client=TestClient(app)
    a={"X-WEOS-Session":"fixture-a"};b={"X-WEOS-Session":"fixture-b"}
    path="/api/company/ventilator-defaults"
    assert client.get(path).status_code==401
    assert client.get(path,headers=b).json()["minimumBillingSqft"]==4
    data={"sectionSeries":"50mm_casement_prestige","minimumBillingSqft":6,"rates":{"glassPerSqft":100}}
    assert client.put(path,json=data,headers=a).status_code==200
    assert client.get(path,headers=a).json()==data
    assert client.get(path,headers=b).json()["sectionSeries"]==DEFAULT_SERIES
    f="/api/company/folding-defaults"
    assert client.put(f,json={"hardwarePackagePerLeaf":1900}).status_code==401
    assert client.put(f,headers=a,json={"hardwarePackagePerLeaf":1900}).status_code==200
    assert client.get(f,headers=a).json()["hardwarePackagePerLeaf"]==1900
    assert client.get(f,headers=b).json()["hardwarePackagePerLeaf"]==1500
