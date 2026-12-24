from io import BytesIO
from xml.etree import ElementTree as ET
from unittest.mock import patch

import pytest

from WEOS.factory.ventilator_engine import compute_ventilator, ventilator_svg, format_ventilator_description
from WEOS.factory.ventilator_public import estimate
from WEOS.factory.ventilator_catalogue import DEFAULT_SERIES
from WEOS.factory.tenant_catalogue import vendor_gst
from WEOS.factory.woodenmax_rate_source import WOODENMAX_CATALOGUE_GST

@pytest.fixture
def seller(monkeypatch):
    monkeypatch.setattr("WEOS.db.durable_store.get_json",lambda k:None)
    token=vendor_gst.set(WOODENMAX_CATALOGUE_GST)
    yield
    vendor_gst.reset(token)

def cfg(preset,series=DEFAULT_SERIES,**kw):
    return dict(widthMm=900,heightMm=800,qty=2,sectionSeries=series,layoutPreset=preset,
                glassId="5mm_frosted_tuff",glassThicknessMm=5,glassColour="frosted",
                glassToughened=True,colour="matt_black",**kw)

@pytest.mark.parametrize("series",[DEFAULT_SERIES,"50mm_casement_prestige"])
@pytest.mark.parametrize("preset,count,panes,clips",[("fixed_full",0,1,1),("fixed",1,2,2),
    ("split",1,2,None),("full_cutout",0,1,1),("side_louver",1,1,1),("top_hung_fan_bottom_fixed",2,3,None)])
def test_native_preset_bom_preview_and_connector_parity(seller,series,preset,count,panes,clips):
    q=compute_ventilator(cfg(preset,series,exhaust=True)); plan=q["presetPlan"]
    assert len(plan["dividers"])==count and len(plan["panes"])==panes
    assert sum(x["qty"] for x in q["items"] if x["key"]=="mullion_connector")==2*count
    assert sum(c["qty"] for c in plan["cuts"] if c["use"]=="mullion")==count
    clip_count=sum(c["qty"] for c in plan["cuts"] if c["use"]=="glass_clip")/4
    if clips is None: clips=panes-(1 if series==DEFAULT_SERIES else 0)
    assert clip_count==clips
    assert all(c["sectionId"]==("20509" if series==DEFAULT_SERIES else "20704") for c in plan["cuts"] if c["use"]=="glass_clip")
    doc=ET.fromstring(ventilator_svg(cfg(preset,series,exhaust=True),q))
    assert len([e for e in doc.iter() if e.get("data-panel-id")])==len(plan["panels"])
    assert len([e for e in doc.iter() if e.get("data-mullion")=="1"])==count
    assert preset.replace("_"," ") in format_ventilator_description(q)
    assert q["billableQty"]==pytest.approx(max(4,900*800/92903.04)*2,abs=.0001)

def test_fan_explicit_hold_no_louver_glazing(seller):
    q=compute_ventilator(cfg("top_hung_fan_bottom_fixed"))
    holes=[p["cutout"] for p in q["presetPlan"]["panes"] if "cutout" in p]
    assert len(holes)==1 and holes[0]["diameterMm"]==200 and holes[0]["verifyBeforeToughening"]
    assert q["geometryStatus"]=="HOLD"
    with pytest.raises(ValueError,match="Fan opening"):
        compute_ventilator(cfg("full_cutout",fanDiameterMm=999))
    with pytest.raises(ValueError,match="incomplete"):
        compute_ventilator(cfg("side_louver",exhaust=True,markupPercent=100))
    hold=estimate(900,800,1,"side_louver",exhaust=True,include_svg=True)
    assert hold["status"]=="HOLD" and hold["geometry_status"]=="HOLD" and "louver" in hold["reason"]
    assert "total_before_gst" not in hold

def test_legacy_unchanged_and_public_100_markup(seller):
    old=cfg("split")
    del old["layoutPreset"]
    q=compute_ventilator(old)
    assert "presetPlan" not in q and not any(x["key"]=="mullion_connector" for x in q["items"])
    public=estimate(900,800,2,"split",include_svg=True)
    raw=compute_ventilator(cfg("split",supplyOnly=True,_publicPricing=True))
    assert public["total_before_gst"]==round(raw["bomTotal"]*4,2)
    assert not {"cost","bomTotal","items","rates","markup","pricingConfig"}.intersection(public)

def test_pdf_new_preset_native_svg_or_explicit_hold(seller):
    from reportlab.pdfgen.canvas import Canvas
    from WEOS.factory.ventilator_pdf import draw_ventilator_elevation
    req=cfg("top_hung_fan_bottom_fixed"); q=compute_ventilator(req)
    line={"options":{"ventilator":req,"ventilatorQuote":q}}
    buf=BytesIO(); c=Canvas(buf)
    with patch.object(c,"drawCentredString",wraps=c.drawCentredString) as label:
        assert draw_ventilator_elevation(c,line,10,10,300,300)
        labels=[x.args[-1] for x in label.call_args_list]
        assert "fan glass" in labels and "top hung" in labels and "glass" in labels
        assert any("Ø200" in x for x in labels)
    c.showPage();c.save(); assert buf.getvalue().startswith(b"%PDF-")
    c=Canvas(BytesIO())
    bad={"options":{"ventilator":req,"ventilatorQuote":{**q,"presetPlan":None}}}
    with patch.object(c,"drawString") as msg:
        assert draw_ventilator_elevation(c,bad,10,10,300,300)
        assert "HOLD" in msg.call_args.args[-1]

def test_public_editable_dimensions_and_reject_conflicts(seller):
    q=estimate(900,800,1,"top_hung_fan_bottom_fixed",series="50mm_casement_prestige",
               divider_width_mm=400,top_height_mm=450,fan_diameter_mm=150,orientation="right")
    assert q["series"]=="50mm_casement_prestige"
    assert q["selected_dimensions"]=={"left_divider_nominal_mm":400,"top_nominal_height_mm":450,
                                      "fan_diameter_mm":150,"orientation":"right"}
    assert [x["role"] for x in q["clear_bays"]]==["fan_glass","top_hung","glass"]
    for kwargs in ({"fan_diameter_mm":200},{"top_height_mm":400},{"orientation":"right"},{"exhaust":True}):
        with pytest.raises(ValueError):
            estimate(900,800,1,"fixed_full",**kwargs)


def test_factory_export_has_exact_preset_hold_without_generic_stock(seller):
    from WEOS.factory.materials_list import materials_rows_for_line
    req=cfg("top_hung_fan_bottom_fixed")
    q=compute_ventilator(req)
    line={"qty":2,"product":"bathroom_ventilator","width":900,"height":800,
          "options":{"ventilator":req,"ventilatorQuote":q}}
    row=materials_rows_for_line(line,include_elevations=True)
    assert row["geometryVerified"] is False and row["stockPlanPending"]
    assert sum(x["qty"] for x in row["hardware"] if x["name"]=="Mullion connectors")==4
    assert len(row["materials"])==len(q["presetPlan"]["cuts"])
    assert any("Ø200" in p["position"] and p["templateRequired"] for p in row["glass"]["panes"] if p.get("cutout"))
    assert row["elevationData"].startswith("data:image/svg+xml;base64,")
