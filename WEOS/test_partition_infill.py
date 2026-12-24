from __future__ import annotations

import copy
from xml.etree import ElementTree as ET

import pytest

from WEOS.factory.shower_engine import compute_shower, shower_svg


def example(layout=None, qty=1):
    return {"partitionConfig":"2+2","widthMm":3500,"heightMm":2250,"qty":qty,
            "glassThicknessMm":8,"glassId":"partition_fluted_clear",
            "partitionSetup":{"markupPercent":15},"partitionDesign":layout or {}}


def divider(zone="1", axis="horizontal", start=50, end=50, bow=0, mode="split", pieces=1):
    return dict(zone=zone,axis=axis,start=start,end=end,bow=bow,mode=mode,pieces=pieces)


def test_split_mixed_glass_manual_work_and_stock_billing():
    design = {"panels":{
        "P1":{"dividers":[divider(start=36,end=36),divider("1B","vertical",60,60)],
              "glass":{"1A":{"type":"fluted","thickness":6,"colour":"brown"},
                       "1BA":{"type":"custom","name":"Hammered","rate":290,"thickness":5},
                       "1BB":{"type":"ready_nano","thickness":10}}},
        "P2":{"glass":{"1":{"type":"plain","thickness":4,"rate":100}}},
        "P3":{"dividers":[divider(mode="trim",start=40,end=60,bow=6)]},
        "P4":{"dividers":[divider(start=30,end=60,bow=-12)]}},
        "extraWork":[{"name":"Divider bending","amount":550}]}
    cfg=example(design, qty=2)
    q=compute_shower(cfg)
    assert len(q["glassCuts"])==7
    p1={p["zone"]:p for p in q["glassCuts"] if p["panel"]=="P1"}
    assert {name:g["thicknessMm"] for name,g in p1.items()}=={"1A":6,"1BA":5,"1BB":10}
    assert all(p["billAreaSqft"] > 0 for p in q["glassCuts"])
    assert q["glassStockAreaSqft"] == pytest.approx(sum(p["billAreaSqft"] for p in q["glassCuts"]), abs=.00003)
    glass_rates=[r["rate"] for r in q["items"] if r["key"].startswith("glass_zone_")]
    assert sorted(glass_rates)==[100,180,190,250,290]
    assert next(r for r in q["items"] if r["key"]=="extra_work_1")["amount"]==550
    assert q["costTotal"]==q["unitCost"]*2
    assert q["costComplete"] and q["sellingTotal"]>q["costTotal"]
    assert any(p["templateRequired"] for p in q["glassCuts"])
    assert len(q["customLayoutChecks"])==3
    assert q["glassKg"]==pytest.approx(sum(p["cutAreaMm2"]*p["thicknessMm"]*.0000025 for p in q["glassCuts"]),abs=.001)
    draw=shower_svg(cfg,q)
    ET.fromstring(draw)
    assert draw.count('data-custom-divider="1"')==4
    assert 'data-glass-zone="1-1BA"' in draw
    hdr=copy.deepcopy(cfg)
    hdr["partitionSetup"]=q["partitionSetup"]
    assert compute_shower(hdr)==q


@pytest.mark.parametrize('mode',["oval","capsule","arch"])
def test_inserts_are_two_estimated_zones_not_false_rectangular_cuts(mode):
    cfg=example({"panels":{"P1":{"dividers":[divider(mode=mode,start=62,end=75,pieces=2)]}}})
    q=compute_shower(cfg)
    glass=[g for g in q["glassCuts"] if g["panel"]=="P1"]
    assert len(glass)==2
    assert all(g["templateRequired"] for g in glass)
    assert q["customLayoutChecks"]
    assert shower_svg(cfg,q).count('data-custom-divider="1"')==2
    assert sum(g["cutAreaMm2"] for g in glass)<max(g["widthMm"] for g in glass)*max(g["heightMm"] for g in glass)


def test_failed_split_never_turns_into_a_sale_price():
    with pytest.raises(ValueError,match="must cross"):
        compute_shower(example({"panels":{"P1":{"dividers":[divider(start=40,end=40,bow=78)]}}}))


def test_custom_glass_factory_held_and_quote_keeps_breakdown():
    from WEOS.factory.materials_list import build_quote_materials_list
    from WEOS.factory.marqt_pdf import _spec_rows
    from WEOS.factory.project_engine import calculate_line
    from WEOS.factory.workshop_export import render_workshop_export

    cfg=example({"panels":{"P1":{"dividers":[divider(mode="arch",start=55,end=68,pieces=2)],
                                "glass":{"1A":{"type":"fluted","thickness":6,"colour":"grey"}}}},
                 "extraWork":[{"name":"Arch bending","amount":500}]},qty=2)
    saved={"product":"shower_partition","productType":"shower_partition",
           "width":3500,"height":2250,"qty":2,"options":{"shower":cfg}}
    job=calculate_line(saved)
    assert job["commercialTotal"]==job["options"]["showerQuote"]["sellingTotal"]
    specs=_spec_rows(job)
    assert any("Arch bending" in v for _,v in specs)
    assert any("6 mm grey fluted" in v for _,v in specs)
    assert not any("P1/1A" in v or k == "FABRICATION" for k,v in specs)
    assert any("P1/1A" in v for _,v in _spec_rows(job, audience="factory"))
    pack=build_quote_materials_list([saved],include_elevations=True)
    assert not pack["lines"][0]["geometryVerified"]
    assert len(pack["glassPanes"])==1   # only the untouched full-height leaves are cut-ready
    assert len(pack["glassSummary"])==2
    html=render_workshop_export(pack)
    assert "blank / template required" in html and "Bent divider (estimate)" in html


def test_short_straight_dividers_and_trim_reuse_stock():
    cfg=example({"panels":{"P1":{"dividers":[divider(start=25,end=25),divider("1B",start=48,end=48),
                                           divider("1BB",start=42,end=42,mode="trim")]}}})
    q=compute_shower(cfg)
    div=next(r for r in q["items"] if r["key"]=="custom_divider")
    assert div["qty"]==1 and div["amount"]==1550
    assert len([g for g in q["glassCuts"] if g["panel"]=="P1"])==3


@pytest.mark.parametrize("qty",[1,3,7])
def test_design_and_bending_package_charged_once(qty):
    design = {"extraWork":[{"name":"Design charge","amount":1200,"billing":"package"},
                           {"name":"Bending charge","amount":550,"billing":"package"},
                           {"name":"Polishing","amount":75,"billing":"opening"}]}
    base = compute_shower(example(qty=qty))
    cfg = example(design,qty=qty)
    q = compute_shower(cfg)
    assert q["packageCost"] == 1750
    assert q["costTotal"] == round(base["costTotal"] + 1750 + 75*qty,2)
    work = [r for r in q["items"] if r["key"].startswith("extra_work_")]
    assert [r["totalAmount"] for r in work] == [1200,550,75*qty]
    assert compute_shower({**cfg,"partitionDesign":q["partitionDesignSnapshot"]}) == q
    assert compute_shower({**cfg,"partitionSupplyOnly":True})["packageCost"] == 1750
    base_manual = compute_shower({**example(qty=qty),"manualRatePerUnit":600,"saleUnit":"opening"})
    manual = compute_shower({**cfg,"manualRatePerUnit":600,"saleUnit":"opening"})
    assert manual["sellingTotal"] == base_manual["sellingTotal"] + 1750
    assert manual["sellingPerUnit"] == round((600*qty+1750)/qty,6)
    assert compute_shower({**cfg,"partitionSetup":{}})["sellingPerUnit"] is None


def test_canvas_path_full_span_arch_stock_snapshot_extra_rate_and_profit():
    import math
    from WEOS.factory.glass_partition_engine import compute_partition
    design = {"assemblyPaths":[{"points":[[0,750],[1200,750]]},
                                {"points":[[226,0], *[[600-374*math.cos(i*math.pi/40),420+420*math.sin(i*math.pi/40)] for i in range(41)],[974,0]]}],
              "panels":{"P2":{"glass":{"1":{"type":"inherit","surchargeName":"Art etching","surchargeRate":30}}}}}
    cfg = {**example(design,qty=2),"partitionConfig":"1+2","widthMm":1200,"heightMm":2000}
    q = compute_partition(cfg)
    assert q["fixingDepthMm"]==150
    assert all(p.get("customDividers") for p in q["panels"])
    assert all(len(p["zoneShapes"])>=2 for p in q["panels"])
    assert any(g["templateRequired"] for g in q["glassCuts"])
    special=[r for r in q["items"] if r["key"].startswith("glass_special_zone_")]
    assert sum(r["totalAmount"] for r in special)==pytest.approx(
        sum(g["billAreaSqft"]*2*30 for g in q["glassCuts"] if g.get("specialWork")=="Art etching"),abs=.02)
    assert q["profitTotal"]==pytest.approx(q["sellingTotal"]-q["costTotal"],abs=.01)
    assert compute_partition({**cfg,"partitionDesign":q["partitionDesignSnapshot"]})==q
    draw=shower_svg(cfg,q)
    assert 'Fixing depth 150 mm' in draw and 'data-fixing-depth-dimension="1"' in draw
    assert len(ET.fromstring(draw).findall('.//{http://www.w3.org/2000/svg}g[@data-partition-panel]'))==3


def test_precise_capsule_local_bent_path_and_mirror_preserve_zone_glass():
    row={"mode":"capsule","zone":"1","widthMm":160,"heightMm":680,"xMm":175,"yMm":440}
    line={"mode":"path","points":[[16,1000],[116,1000],[180,1100],[192,1142]]}
    local={"dividers":[row,line],"glass":{"1A":{"type":"fluted","thickness":6,"colour":"brown"}}}
    cfg=example({"panels":{"P1":local,"P2":{**copy.deepcopy(local),"mirrored":True}}})
    q=compute_shower(cfg)
    a,b=q["panels"][:2]
    for ag,bg in zip(a["customDividers"],b["customDividers"]):
        for sa,sb in zip(ag["segments"],bg["segments"]):
            assert sa["lengthMm"]==sb["lengthMm"]
            for (ax,ay),(bx,by) in zip(sa["path"],sb["path"],strict=True):
                assert ax+bx==pytest.approx(q["panelWidthMm"])
                assert ay==by
    zones={p["panel"]:p for p in q["glassCuts"] if p["zone"]=="1A"}
    assert zones["P1"]["name"]==zones["P2"]["name"]=="6 mm brown fluted glass"


def test_partition_quote_page_is_dedicated_with_red_site_requirements(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    from WEOS.factory.marqt_pdf import render_marqt_pdf
    from WEOS.factory.project_engine import calculate_line
    cfg={**example({"assemblyPaths":[{"points":[[0,700],[1200,900]]}]}),
         "partitionConfig":"1+2","widthMm":1200,"heightMm":2000}
    part=calculate_line({"product":"shower_partition","productType":"shower_partition","width":1200,
                         "height":2000,"qty":1,"locationName":"Reception partition","options":{"shower":cfg}})
    dummy={"product":"fixed_window","productType":"fixed","width":1000,"height":800,"qty":1,
           "locationName":"Other room dummy","commercialTotal":999}
    data=render_marqt_pdf({},{"lines":[dummy,part,dummy],"customer":"Test customer","projectName":"Canvas QA",
                             "quoteNumber":"TEST-CANVAS"})
    (tmp_path/"quote.pdf").write_bytes(data)
    doc=fitz.open(stream=data,filetype="pdf")
    sheets=[p for p in doc if "SITE REQUIREMENT" in p.get_text()]
    assert len(sheets)==1
    page=sheets[0]
    raw=page.get_text()
    assert "150 mm clear depth" in raw and "Other room dummy" not in raw and "Grand Total" not in raw
    spans=[s for b in page.get_text("dict")["blocks"] for l in b.get("lines",[]) for s in l["spans"]]
    assert next(s["color"] for s in spans if "SITE REQUIREMENT" in s["text"]) == 0xB01717
    assert page.get_drawings()


def test_unlimited_annotations_measure_real_sizes_and_do_not_change_cost_or_cuts():
    cfg = {**example(),"partitionConfig":"1+2","widthMm":1200,"heightMm":2000}
    before=compute_shower(cfg)
    marked = [{"a":{"x":60,"y":100,"panel":"P1"},"b":{"x":360,"y":500,"panel":"P1"},
               "offset":offset,"axis":axis}
              for axis,offset in [("aligned",120),("horizontal",750),("vertical",-670)]]
    extra=[{**marked[0],"offset":i*5} for i in range(35)]
    cfg["partitionDesign"]={"dimensions":marked+extra}
    q=compute_shower(cfg)
    assert q["costTotal"]==before["costTotal"] and q["cuts"]==before["cuts"]
    assert len(q["markedDimensions"])==38
    svg=ET.fromstring(shower_svg(cfg,q))
    ns="{http://www.w3.org/2000/svg}"
    dims=svg.findall(f'.//{ns}g[@data-cad-dimension]')
    assert len(dims)==38
    assert [d.find(f'.//{ns}text').text for d in dims[:3]]==["500 mm","300 mm","400 mm"]
    assert [d.get("data-dim-offset") for d in dims[:3]]==['120','750','-670']
    assert float(svg.get("viewBox").split()[0])<0
    assert compute_shower({**cfg,"partitionDesign":q["partitionDesignSnapshot"]})==q
    cfg["partitionDesign"]=copy.deepcopy(q["partitionDesignSnapshot"])
    del cfg["partitionDesign"]["dimensions"][1]
    smaller=compute_shower(cfg)
    assert len(smaller["markedDimensions"])==37
    assert 'data-cad-dimension="0"' in shower_svg(cfg,smaller)
    resized={**cfg,"widthMm":1350}
    assert 'data-cad-dimension=' not in shower_svg(resized,compute_shower(resized))


def test_custom_dimension_prints_on_dedicated_pdf(tmp_path):
    fitz=pytest.importorskip("pymupdf")
    from WEOS.factory.marqt_pdf import render_marqt_pdf
    from WEOS.factory.project_engine import calculate_line
    cfg={**example({"dimensions":[{"a":{"x":110,"y":210,"panel":"P1"},
                                  "b":{"x":410,"y":610,"panel":"P2"},"offset":160},
                                 {"a":{"x":30,"y":980},"b":{"x":750,"y":980},"offset":-1160}]}),
         "partitionConfig":"1+2","widthMm":1200,"heightMm":2000}
    part=calculate_line({"product":"shower_partition","productType":"shower_partition","width":1200,
                         "height":2000,"qty":1,"locationName":"Reception partition","options":{"shower":cfg}})
    raw=render_marqt_pdf({},{"lines":[part],"customer":"Test customer","projectName":"CAD test","quoteNumber":"CAD-01"})
    (tmp_path/"marked.pdf").write_bytes(raw)
    doc=fitz.open(stream=raw,filetype="pdf")
    page=next(p for p in doc if "SITE REQUIREMENT" in p.get_text())
    out=page.get_text()
    assert ("500 mm" in out or "500 mm" in ''.join(out.splitlines())) and "720 mm" in out and "150 mm" in out


def test_draggable_profile_and_mirrored_arch_pass_through_cost_and_saved_design():
    import math
    cfg = {**example(), "partitionConfig": "1+2", "widthMm": 2700, "heightMm": 2200}
    base = compute_shower(cfg)
    points = [[290, 130], *[[round(1350-1060*math.cos(i*math.pi/60), 1),
                            round(1080+700*math.sin(i*math.pi/60), 1)] for i in range(61)], [2410, 130]]
    arch = {"mode": "path", "cadKind": "mirrorArch", "points": points, "pieces": 1}
    straight = {"mode": "path", "points": [[300, 800], [860, 1115]], "pieces": 1}
    cfg["partitionDesign"] = {"assemblyPaths": [straight, arch]}
    q = compute_shower(cfg)
    assert q["partitionDesignSnapshot"]["assemblyPaths"] == [straight, arch]
    assert q["costTotal"] > base["costTotal"]
    assert all(p.get("customDividers") for p in q["panels"])
    assert compute_shower({**cfg, "partitionDesign": q["partitionDesignSnapshot"]}) == q
    svg = shower_svg(cfg, q)
    assert svg.count('data-custom-divider="1"') >= 4
    assert 'data-profile-overlay' not in svg  # editor-only handles never print
    moved = copy.deepcopy(cfg)
    moved["partitionDesign"]["assemblyPaths"][0]["points"] = [[300, 800], [880, 1300]]
    changed = compute_shower(moved)
    assert changed["partitionDesignSnapshot"]["assemblyPaths"][1] == arch
    assert shower_svg(moved, changed) != svg
    assert any(p["templateRequired"] for p in changed["glassCuts"])


def test_tinted_main_glass_cost_and_manual_or_markup_price():
    cfg = {**example(), "partitionConfig":"1+1", "widthMm":1200, "heightMm":2000,
           "glassId":"6mm_grey_toughened", "glassThicknessMm":6, "partitionSupplyOnly":True,
           "partitionSetup":{"labourPerSqft":120, "installationPerSet":1000, "markupPercent":50}}
    q = compute_shower(cfg)
    rate = next(r for r in q["items"] if r["key"]=="glass")
    assert rate["rate"] == 90
    assert q["glassColour"] == "grey" and q["costComplete"]
    assert q["sellingTotal"] == pytest.approx(q["costTotal"] * 1.5, abs=.01)
    assert q["sellingPerSqft"] == pytest.approx(q["sellingTotal"] / q["areaSqft"], abs=.01)
    assert q["costPerSqft"] == pytest.approx(q["costTotal"] / q["areaSqft"], abs=.01)
    assert not any(r["key"]=="installation" for r in q["items"])
    cfg["partitionSupplyOnly"] = False
    cfg["partitionSetup"]["labourPerSqft"] = 150
    cfg["partitionSetup"]["markupPercent"] = 0
    full = compute_shower(cfg)
    assert full["costTotal"] - q["costTotal"] == pytest.approx(1000 + q["glassStockAreaSqft"] * 30, abs=.01)
    assert full["sellingPerUnit"] is None
    manual = compute_shower({**cfg,"manualRatePerUnit":1580})
    assert manual["sellingPerUnit"] == 1580
    assert manual["sellingTotal"] == pytest.approx(1580 * q["areaSqft"], abs=.02)
    unknown = compute_shower({**cfg,"glassId":"4mm_brown_toughened","glassThicknessMm":4})
    assert not unknown["costComplete"] and unknown["sellingPerSqft"] is None
    assert compute_shower({**cfg,"glassId":"4mm_brown_toughened","glassThicknessMm":4,
                           "partitionSetup":{"glassRate":88}})["costComplete"]


def test_partition_library_preserves_per_zone_rates_and_uses_only_compatible_glass(monkeypatch):
    from WEOS.factory import glass_catalogue
    lookup = glass_catalogue.get_glass
    def custom(glass_id):
        if glass_id == "designer":
            return {"name":"Hammered designer", "thicknessMm":6,"makeup":"single","colour":"brown",
                    "rate":200,"rateUnit":"sqft"}
        return lookup(glass_id)
    monkeypatch.setattr(glass_catalogue,"get_glass",custom)
    cfg = {**example({"panels":{"P1":{"glass":{"1":{"type":"catalogue","glassId":"designer","thickness":6}}},
                              "P2":{"glass":{"1":{"type":"plain","colour":"grey","thickness":10}}}}}),
           "glassId":"6mm_toughened","glassThicknessMm":6}
    q = compute_shower(cfg)
    assert q["costComplete"]
    assert any(r["rate"]==200 and "Hammered designer" in r["label"] for r in q["items"])
    assert any(r["rate"]==165 and "grey toughened" in r["label"] for r in q["items"])
    assert q["partitionDesignSnapshot"]["panels"]["P1"]["glass"]["1"]["effectiveRate"]==200
    assert compute_shower({**cfg,"partitionDesign":q["partitionDesignSnapshot"]})==q
    with pytest.raises(ValueError,match="does not match"):
        compute_shower({**cfg,"glassId":"8mm_toughened"})


def test_member_dimensions_check_drag_delete_reopen_and_pdf():
    fitz=pytest.importorskip("pymupdf")
    from WEOS.factory.marqt_pdf import render_marqt_pdf
    from WEOS.factory.project_engine import calculate_line
    def dim(x, y, member_anchor=None):
        d={"a":{"x":0,"y":y}, "b":{"x":x,"y":y,"panel":"P1"},
           "axis":"horizontal","offset":-90,"opening":[1200,2000],"configuration":"1+1"}
        if member_anchor is not None:
            d["b"]["memberAnchor"]=member_anchor
        return d
    cfg={**example({"assemblyPaths":[{"points":[[400,12],[400,1900]]}],
                    "dimensions":[dim(400,540),dim(340,800,False)]}),
         "partitionConfig":"1+1","widthMm":1200,"heightMm":2000}
    original=compute_shower(cfg)
    assert original["markedDimensions"][0]["b"]["memberAnchor"] is True  # existing PDF mark
    assert original["markedDimensions"][1]["b"]["memberAnchor"] is False
    assert original["outdatedMemberDimensions"]==[]
    assert '400 mm' in shower_svg(cfg,original)
    cfg["partitionDesign"]=copy.deepcopy(original["partitionDesignSnapshot"])
    cfg["partitionSetup"]["labourPerSqft"]=97
    assert compute_shower(cfg)["outdatedMemberDimensions"]==[]
    cfg["partitionDesign"]["assemblyPaths"][0]["points"]=[[500,12],[500,1900]]
    moved=compute_shower(cfg)
    assert moved["outdatedMemberDimensions"]==[0]
    assert '400 mm' not in shower_svg(cfg,moved)
    assert '340 mm' in shower_svg(cfg,moved)
    cfg["partitionDesign"]=copy.deepcopy(moved["partitionDesignSnapshot"])
    assert compute_shower(cfg)["outdatedMemberDimensions"]==[0]
    cfg["partitionDesign"]["dimensions"].append(dim(500,540,True))
    part=calculate_line({"product":"shower_partition","productType":"shower_partition","width":1200,"height":2000,
                         "qty":1,"options":{"shower":cfg}})
    pdf=render_marqt_pdf({},{"lines":[part],"customer":"Test customer","quoteNumber":"CAD-REVIEW"})
    pages="\n".join(p.get_text() for p in fitz.open(stream=pdf,filetype="pdf"))
    assert '500 mm' in pages and '340 mm' in pages and '400 mm' not in pages
    cfg["partitionDesign"]["assemblyPaths"]=[]
    deleted=compute_shower(cfg)
    assert deleted["outdatedMemberDimensions"]==[0,2]
    assert '340 mm' in shower_svg(cfg,deleted)
    assert 'data-cad-dimension=' not in shower_svg({**cfg,"widthMm":1220},compute_shower({**cfg,"widthMm":1220}))


@pytest.mark.parametrize("weight,required", [(69.99, False), (70, False), (70.0001, True)])
def test_partition_ply_threshold_is_strict_and_customer_scope(weight, required):
    from WEOS.factory.glass_partition_engine import partition_fixing_requirements

    layers, note = partition_fixing_requirements("1+1", weight)
    assert layers == ([18, 18] if required else [])
    assert "not included in this quote" in note
    assert "Customer to provide" in note if required else "properly levelled and aligned beam" in note
    assert partition_fixing_requirements("1+2", 40)[0] == [18, 18]


@pytest.mark.parametrize("mode", ["markup", "manual", "none"])
def test_partition_pdf_special_charges_adopt_customer_amount_not_internal_cost(tmp_path, mode):
    fitz = pytest.importorskip("pymupdf")
    from WEOS.factory.marqt_pdf import render_marqt_pdf
    from WEOS.factory.project_engine import calculate_line

    design = {"panels":{"P1":{"glass":{"1":{"type":"inherit","surchargeName":"Art etching","surchargeRate":10}}}},
              "extraWork":[{"name":"Design package","amount":1000,"billing":"package"},
                           {"name":"Bending","amount":200}]}
    cfg = {**example(design,qty=2), "partitionConfig":"1+1","widthMm":1200,"heightMm":2000,
           "partitionSetup":{"markupPercent":50 if mode == "markup" else 0}}
    if mode == "manual":
        cfg["manualRatePerUnit"] = 25000
        cfg["saleUnit"] = "opening"

    line = calculate_line({"product":"shower_partition","width":1200,"height":2000,"qty":2,
                           "options":{"shower":cfg}})
    q = line["options"]["showerQuote"]
    draw = render_marqt_pdf({}, {"lines":[line], "quoteNumber":"TEST-SPECIAL", "customer":"Test"})
    (tmp_path/"charges.pdf").write_bytes(draw)
    doc = fitz.open(stream=draw, filetype="pdf")
    page = next(p for p in doc if "SITE REQUIREMENT" in p.get_text())
    raw = " ".join(page.get_text().split())
    assert "Price / unit (avg.)" in raw and "Rate / sq ft" not in raw
    assert "not included in this quote" in raw
    assert "properly levelled and aligned beam" in raw  # Qty 2 does not make backing mandatory
    assert "Art etching" in raw and raw.count("SPECIAL CHARGE:") == 3
    if mode == "markup":
        assert "Design package · ₹ 1,500.00 (one-time; included in total)" in raw
        assert "Bending · ₹ 600.00" in raw
        baseline = compute_shower({**cfg,"partitionDesign":{}})
        surcharge = next(r["totalAmount"] for r in q["items"] if r["key"].startswith("glass_special_zone_"))
        assert q["sellingTotal"] - baseline["sellingTotal"] == pytest.approx(2100 + surcharge*1.5, abs=.03)
    elif mode == "manual":
        assert "Design package · ₹ 1,000.00 (one-time; included in total)" in raw
        assert "Bending · ₹ 400.00" in raw and "included in manual price" in raw
        assert q["sellingTotal"] == 51000
    else:
        assert raw.count("Not priced") == 3 and q["sellingTotal"] == 0
    assert f"{q['sellingTotal']:,.2f}" in raw


def test_partition_quote_heavy_opening_and_legacy_snapshot_backing():
    from WEOS.factory.marqt_pdf import _spec_rows
    cfg = {**example(qty=1),"partitionConfig":"1+1","widthMm":1600,"heightMm":2200,"glassThicknessMm":8}
    q = compute_shower(cfg)
    assert q["windowUnitWeight"]["totalKg"] > 70
    assert q["fixingPlyMm"] == [18,18]
    assert "18 + 18 mm" in q["fixingNote"]
    q.pop("fixingNoteVersion")
    q["fixingNote"] = "Old note without a requirement"
    line = {"product":"shower_partition","options":{"shower":cfg,"showerQuote":q}}
    assert dict(_spec_rows(line))["SITE REQUIREMENT"].startswith("Customer to provide")
