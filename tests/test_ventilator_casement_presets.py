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
    ("split",1,2,None),("full_cutout",0,1,1),("side_louver",2,1,1),("top_hung_fan_bottom_fixed",2,3,None)])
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

@pytest.mark.parametrize("series",[DEFAULT_SERIES,"50mm_casement_prestige"])
@pytest.mark.parametrize("placement",["above_louvers","below_louvers","left_of_louvers","right_of_louvers"])
def test_fan_bay_disjoint_and_exact_mullion_bom(seller,series,placement):
    req=cfg("side_louver",series,exhaust=True,fanPlacement=placement,fanBayMm=250,louversSide="right")
    # Give the adjacent split enough clear width for two separate bays.
    req["widthMm"]=1200
    q=compute_ventilator(req); plan=q["presetPlan"]
    fan=next(p for p in plan["panels"] if p["role"]=="fan_bay")
    louver=next(p for p in plan["panels"] if p["role"]=="louvers")
    assert min(fan["widthMm"],fan["heightMm"])>200
    assert not (fan["x"]<louver["x"]+louver["widthMm"] and louver["x"]<fan["x"]+fan["widthMm"]
                and fan["y"]<louver["y"]+louver["heightMm"] and louver["y"]<fan["y"]+fan["heightMm"])
    assert len(plan["dividers"])==2 and sum(c["qty"] for c in plan["cuts"] if c["use"]=="mullion")==2
    assert sum(r["qty"] for r in q["items"] if r["key"]=="mullion_connector")==4
    assert len(plan["panes"])==1 and not any(p.get("cutout") for p in plan["panes"])
    assert not any(c["use"]=="glass_clip" and c["sides"].startswith(fan["id"]+" ") for c in plan["cuts"])
    assert next(r for r in q["items"] if r["key"]=="louvers")["qty"]==pytest.approx(louver["widthMm"]*louver["heightMm"]/92903.04,abs=.0001)
    assert next(r for r in q["items"] if r["key"]=="fan_mount")["rate"]==0 and q["geometryStatus"]=="HOLD"
    doc=ET.fromstring(ventilator_svg(req,q))
    for g in [e for e in doc.iter() if e.get("data-panel-id")]:
        assert not(any(e.get("data-louver") for e in g.iter()) and any(e.get("data-fan-housing") for e in g.iter()))
    assert any(e.get("data-fan-bay") for e in doc.iter())

def test_screenshot_dimensions_and_direct_glass_cut(seller):
    req=cfg("side_louver",exhaust=True,louversSide="right")
    req.update(widthMm=600,heightMm=450,qty=1,sectionSeries=DEFAULT_SERIES)
    q=compute_ventilator(req);plan=q["presetPlan"]
    assert [(p["role"],p["widthMm"],p["heightMm"]) for p in plan["panels"]]==[
        ("glass",262.9,401.0),("louvers",262.9,131.85),("fan_bay",262.9,243.95)]
    assert q["geometryStatus"]=="HOLD" and len(plan["panes"])==1
    direct=compute_ventilator({**req,"fanPlacement":"glass_cutout"})
    assert len(direct["presetPlan"]["dividers"])==1 and len(direct["presetPlan"]["panes"])==1
    assert direct["presetPlan"]["panes"][0]["cutout"]["diameterMm"]==200
    assert not any(r["key"]=="fan_mount" for r in direct["items"])
    with pytest.raises(ValueError,match="Fan opening"):
        compute_ventilator({**req,"fanDiameterMm":263})
    with pytest.raises(ValueError,match="Fan opening"):
        compute_ventilator({**req,"fanBayMm":190})
    with pytest.raises(ValueError,match="does not use"):
        compute_ventilator({**req,"fanPlacement":"glass_cutout","fanBayMm":230})

def test_historical_overlay_not_procured_or_repriced(seller):
    from WEOS.factory.materials_list import materials_rows_for_line
    from WEOS.factory.project_engine import calculate_line
    req=cfg("side_louver",exhaust=True)
    q=compute_ventilator(req)
    q["presetPlan"]["panels"][0].update(role="louvers_fan",fan={"diameterMm":200})
    q["sellingTotal"]=12345.67
    q["manualRatePerUnit"]=100
    q["sellingPerUnit"]=100
    q["qty"]=2
    line={"product":"bathroom_ventilator","productType":"bathroom_ventilator","width":900,"height":800,"qty":2,
          "options":{"ventilator":req,"ventilatorQuote":q}}
    out=materials_rows_for_line(line)
    assert not out["materials"] and "historical fan/louver overlap" in " ".join(out["procurementWarnings"])
    assert "historical fan/louver overlap" in ventilator_svg(req,q)
    assert calculate_line(line,include_preview=False)["selling"]["sellingAmount"]==12345.67

def test_public_placement_metadata_and_rates(seller):
    result=estimate(600,450,1,"side_louver",exhaust=True,orientation="right",include_svg=True)
    assert result["selected_dimensions"]["fan_placement"]=="below_louvers"
    assert result["status"]=="HOLD" and result["fan_bay_clear_mm"]==243.95
    assert [p["role"] for p in result["clear_bays"]]==["glass","louvers","fan_bay"]
    assert "data-fan-bay" in result["svg"] and "total_before_gst" not in result
    direct=estimate(600,450,1,"side_louver",exhaust=True,orientation="right",fan_placement="glass_cutout",include_svg=True)
    assert direct["selected_dimensions"]["fan_placement"]=="glass_cutout"
    assert [p["role"] for p in direct["clear_bays"]]==["fan_glass","louvers"]
    reject=estimate(600,450,1,"side_louver",exhaust=True,orientation="right",fan_diameter_mm=263)
    assert reject["status"]=="HOLD" and reject["hold_code"]=="unsupported_dimensions" and "does not fit" in reject["reason"]

@pytest.mark.parametrize("placement",["below_louvers","glass_cutout"])
def test_fan_dimensions_legible_outside_native_panel(seller,placement):
    req=cfg("side_louver",exhaust=True,louversSide="right",fanPlacement=placement)
    req.update(widthMm=600,heightMm=450,qty=1,sectionSeries=DEFAULT_SERIES)
    q=compute_ventilator(req);r=ET.fromstring(ventilator_svg(req,q))
    groups=[e for e in r.iter() if e.get("data-panel-role") in {"fan_bay","fan_glass"}]
    assert len(groups)==1 and not any(e.tag.rsplit("}",1)[-1]=="text" for e in groups[0].iter())
    labels=[e for e in r.iter() if e.get("data-fan-spec")=="1"]
    assert len(labels)==1 and "Ø200 mm" in labels[0].text and float(labels[0].get("y"))>238
    assert float(labels[0].get("y"))+8<float(r.get("height"))
