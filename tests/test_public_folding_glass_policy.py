from decimal import Decimal, ROUND_HALF_UP
from unittest.mock import patch
import pytest

from WEOS.factory import folding_public, ventilator_catalogue, ventilator_public
from WEOS.factory.gate_engine import _resolve_frame_section, compute_gate
from WEOS.factory.tenant_catalogue import vendor_gst
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST as SELLER


def test_exact_scoped_frosted_record_editable_without_global_write(monkeypatch):
    store={}
    monkeypatch.setattr("WEOS.db.durable_store.get_json",lambda k:store.get(k))
    monkeypatch.setattr("WEOS.db.durable_store.put_json",
                        lambda k,_kind,v:(store.__setitem__(k,v) or True))
    gid="5mm_frosted_tuff"
    assert ventilator_catalogue.scoped_frosted_glass_item(gid, SELLER)["rate"]==110
    assert ventilator_catalogue.scoped_frosted_glass_item(gid, "other-company") is None
    assert ventilator_catalogue.scoped_frosted_glass_item(gid, None) is None
    assert ventilator_catalogue.scoped_frosted_glass_item("6mm_frosted",SELLER) is None
    hid=ventilator_catalogue.VENT_D_HANDLE_ID
    assert ventilator_catalogue.scoped_d_handle_item("D-type",SELLER)["rate"]==550
    assert ventilator_catalogue.scoped_d_handle_item("D-type","other-company") is None
    assert ventilator_catalogue.scoped_d_handle_item("SS Handle",SELLER) is None
    cfg={"sectionSeries":"40mm_casement_standard","minimumBillingSqft":4,"rates":{},
         "glassRates":{gid:120},"handleRates":{hid:600}}
    ventilator_catalogue.save_defaults(SELLER,cfg)
    assert ventilator_catalogue.scoped_frosted_glass_item(gid,SELLER)["rate"]==120
    assert ventilator_catalogue.scoped_frosted_glass_item(gid,"other-company") is None
    assert ventilator_catalogue.scoped_d_handle_item("D-type",SELLER)["rate"]==600
    # Older settings clients that omit the new field preserve the approved edit.
    ventilator_catalogue.save_defaults(SELLER,{k:v for k,v in cfg.items() if k not in {"glassRates","handleRates"}})
    assert ventilator_catalogue.scoped_frosted_glass_item(gid,SELLER)["rate"]==120
    assert ventilator_catalogue.scoped_d_handle_item("D-type",SELLER)["rate"]==600
    assert len(store)==1 and next(iter(store)).endswith(SELLER)


def test_frosted_vent_native_fixed_and_exact_top_hung_handle_seller_prices(monkeypatch):
    monkeypatch.setattr("WEOS.db.durable_store.get_json",lambda k:None)
    q=ventilator_public.estimate(600,450,2,"fixed","5mm_frosted_tuff",include_svg=True)
    assert q["status"]=="indicative" and q["billable_sqft"]==8
    assert q["total_before_gst"]>0 and q["glass"]=="5mm_frosted_tuff"
    assert "₹" not in q["svg"]
    assert not {"rate","cost","markup","items","pricingConfig","glassRates"}.intersection(q)
    split=ventilator_public.estimate(600,450,2,"split","5mm_frosted_tuff")
    assert split["status"]=="indicative" and split["billable_sqft"]==8
    assert not {"rate","cost","markup","items","pricingConfig","glassRates","handleRates"}.intersection(split)
    from WEOS.factory.ventilator_engine import compute_ventilator
    token=vendor_gst.set(SELLER)
    try:
        raw=compute_ventilator(dict(widthMm=600,heightMm=450,qty=2,mode="split",layoutPreset="split",
                  louversSide="left",louversFill="glass",remainFill="top_hung",colour="matt_black",
                  sectionSeries="40mm_casement_standard",minimumBillingSqft=4,glassId="5mm_frosted_tuff",
                  glassColour="frosted",glassLabel="5 mm frosted toughened",glassThicknessMm=5,
                  glassToughened=True,handleName="D-type",saleUnit="sqft",supplyOnly=True,_publicPricing=True))
    finally:
        vendor_gst.reset(token)
    assert next(x for x in raw["items"] if x["key"]=="glass")["rate"]==110
    handle=next(x for x in raw["items"] if x["key"]=="handle")
    assert handle["rate"]==550 and handle["qty"]==1
    assert split["total_before_gst"]==round(raw["bomTotal"]*2*2,2)
    with patch("WEOS.factory.ventilator_catalogue.scoped_d_handle_item",return_value=None), \
         patch("WEOS.factory.hardware_catalogue.list_hardware",return_value=[]):
        hold=ventilator_public.estimate(600,450,2,"split","5mm_frosted_tuff")
        assert hold["status"]=="HOLD" and "total_before_gst" not in hold
        assert "handle" in hold["reason"].lower()
    assert vendor_gst.get() is None


def money(n):
    return n.quantize(Decimal(".01"),rounding=ROUND_HALF_UP)


@pytest.mark.parametrize("w,h,qty",[(1800,1800,2),(3000,1800,1),(1800,3000,1),(3000,3000,3)])
def test_folding_independent_minimums_actual_gross_glass_and_exact_reference(w,h,qty,monkeypatch):
    monkeypatch.setattr("WEOS.db.durable_store.get_json",lambda k:None)
    q=folding_public.estimate(w,h,qty,"auto","5mm_frosted_tuff")
    sq=Decimal("92903.04")
    area=Decimal(w)*Decimal(h)/sq
    billed=max(Decimal(w),Decimal("2438.4"))*max(Decimal(h),Decimal("2438.4"))/sq
    expect=money(billed*1850+area*110)
    assert q["status"]=="indicative" and q["geometry_status"]=="HOLD"
    assert q["unit_before_gst"]==float(expect)
    assert q["total_before_gst"]==float(expect*qty)
    assert q["billable_sqft"]==pytest.approx(float(billed*qty),abs=.0001)
    assert q["glass_allowance_sqft"]==pytest.approx(float(area*qty),abs=.0001)
    assert (q["width_mm"],q["height_mm"])==(w,h)
    assert q["nominal_leaf_width_mm"]<=1219.2
    assert not {"cost","markup","rate","hardwareCost","glassRate","cuts","svg"}.intersection(q)
    assert vendor_gst.get() is None


def test_exact_selectable_folding_glass_bounds_and_hold(monkeypatch):
    monkeypatch.setattr("WEOS.db.durable_store.get_json",lambda k:None)
    opts=folding_public.options()
    assert "5mm_clear_toughened" in opts["glass"] and "5mm_frosted_tuff" in opts["glass"]
    assert all(set(x)=={"id","label"} for x in opts["glassOptions"])
    clear=folding_public.estimate(1800,1800,1,"auto","5mm_clear_toughened")
    frost=folding_public.estimate(1800,1800,1,"auto","5mm_frosted_tuff")
    assert clear["status"]==frost["status"]=="indicative"
    assert frost["total_before_gst"]>clear["total_before_gst"]
    with pytest.raises(ValueError,match="4 ft"):
        folding_public.estimate(4000,2000,1,"2+1")
    with pytest.raises(ValueError,match="exact"):
        folding_public.estimate(2000,2000,1,"auto","unknown")
    with patch("WEOS.factory.folding_public._glass_rate",return_value=None):
        hold=folding_public.estimate(2000,2000,1)
        assert hold["status"]=="HOLD" and "total_before_gst" not in hold
    # A label match is not a substitute for exact thickness/colour/toughening.
    with patch("WEOS.factory.glass_catalogue.get_glass",return_value={
        "id":"5mm_clear_toughened","makeup":"single","thicknessMm":8,"colour":"clear",
        "toughened":True,"rate":80,"rateUnit":"sqft"}):
        assert folding_public.estimate(2000,2000,1)["status"]=="HOLD"


def test_iron_default_only_new_folding_preserves_old_explicit_and_nonfold():
    q=_resolve_frame_section({"bayType":"folding_door"})
    assert (q["material"],q["widthMm"],q["heightMm"],q["thicknessMm"])==("mild_steel",50,50,3)
    old=_resolve_frame_section({"bayType":"folding_privacy","frameSectionId":"ms_shs_75x75_3_0"})
    assert old["sectionId"]=="ms_shs_75x75_3_0"
    other=_resolve_frame_section({"bayType":"sliding_gate"})
    assert other["sectionId"]=="ms_shs_75x75_3_0"
    with patch("WEOS.factory.gate_engine.find_section_by_size",return_value={
            **q,"thicknessMm":2}):
        with pytest.raises(ValueError, match="50×50×3"):
            _resolve_frame_section({"bayType":"folding_door"})
