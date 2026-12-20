from xml.etree.ElementTree import fromstring

import pytest

from WEOS.api.server import api_shower_quote
from WEOS.factory.marqt_pdf import _spec_rows
from WEOS.factory.project_engine import _shower_line_result


BASE = {
    "showerDesigner": True, "halfWall": True, "halfWallWidthMm": 900, "halfWallHeightMm": 1050,
    "widthMm": 1800, "heightMm": 2100, "frameKind": "frameless", "glassThicknessMm": 10,
    "glassKind": "plain", "glassColour": "clear", "operation": "sliding", "hardwareFinish": "rose_gold",
    "slidingKit": "a2", "handle": False, "includeInstallation": True, "commercialPricing": True,
    "qty": 2, "markupPercent": 25,
}


def test_half_wall_live_quote_and_pdf_model_share_design_and_total():
    cfg = {**BASE, "glassTreatment": "frosting"}
    response = api_shower_quote(cfg)
    q = response["quote"]
    fromstring(response["svg"])
    assert all(s in response["svg"] for s in ("Front elevation", "Top view", "Side elevation", "data-part=\"track-plane\""))
    assert [(p["role"], p["heightMm"]) for p in q["panels"]] == [("fix", 1050), ("sliding", 2100)]
    assert q["glassStockAreaSqft"] == 48
    assert q["glassWeightKg"] == pytest.approx(70.875)
    assert q["chokhat"] is None
    rows = {i["key"]: i for i in q["items"]}
    assert rows["slidingKit"]["amount"] == 4500
    assert rows["fixedConnector"]["amount"] == 800
    assert rows["glassTreatment"]["amount"] == 2400
    assert q["commercial"]["sellingAmount"] == pytest.approx(q["commercial"]["costTotal"] * 1.25, abs=.01)
    line = _shower_line_result({"lineId": "S1", "productType": "shower_partition", "width": 1800,
                                "height": 2100, "qty": 2, "options": {"shower": cfg}})
    assert line["selling"]["sellingAmount"] == q["commercial"]["sellingAmount"]
    specs = dict(_spec_rows(line))
    assert "900 × 1050 mm" in specs["HALF WALL"]
    assert "A2 sliding kit" in specs["HARDWARE"]
    assert "Frosted" in specs["EXTRA WORK / HARDWARE"]
    assert not any(k=="COST" for k, _ in _spec_rows(line))


def test_l_fixed_no_door_hardware_and_optional_chokhat():
    cfg = {**BASE, "shape": "L", "operation": "fixed", "outerChokhat": True, "returnSide": "right",
           "depthMm": 750, "includeInstallation": False, "saleUnit": "opening",
           "rates": {"chokhatPerBar": 3800, "hardwareKgPerSet": 2, "profileKgPerRft": .3}}
    result = api_shower_quote(cfg)
    q = result["quote"]
    assert "fixed return · right" in result["svg"]
    assert q["doorCount"] == 0
    assert q["saleUnit"] == "opening"
    assert q["assemblyWeightKg"] > q["glassWeightKg"]
    assert {r["key"] for r in q["items"]}.isdisjoint({"installation","slidingKit","lock","hinge"})
    assert "bottom" not in result["svg"].split('data-part="outer-frame"',1)[1][:120]


def test_hinged_profile_uses_three_flap_hinges_and_does_not_duplicate_extras():
    cfg = {**BASE,"operation":"hinged","frameKind":"profile","glassThicknessMm":8,"hingeType":"flap",
           "lock":True,"doorCloser":True,"rates":{"verticalPerRft":100,"horizontalPerRft":100,
           "chokhatPerBar":3500,"giConnectorPerPc":0,"hingePerPc":500,"lockPerDoor":1000,"doorCloserPerDoor":2500},
           "customHardware":[{"name":"Seal strips","basis":"set","qty":1,"rate":1500}]}
    q=api_shower_quote(cfg)["quote"]
    rows={r["key"]:r for r in q["items"]}
    assert all(rows[k]["amount"]==v for k,v in {"hinge":1500,"lock":1000,"doorCloser":2500,"customShowerHardware_0":1500}.items())
    assert q["commercial"]["costTotal"] == pytest.approx(sum(r["amount"] for r in q["items"])*2)


def test_imported_nano_and_unspecified_fluted_rates_not_faked():
    q=api_shower_quote({**BASE,"glassTreatment":"ready_nano"})["quote"]
    assert q["items"][0]["rate"]==250 and "Imported" in q["glassLabel"]
    q=api_shower_quote({**BASE,"glassKind":"fluted","glassThicknessMm":12})["quote"]
    assert "glass" in q["missingRateKeys"]
    assert q["commercial"]["costTotal"] is None and q["commercial"]["sellingAmount"] is None

def test_hinged_and_fixed_use_same_profile_and_one_connector_per_mitre():
    cfg={**BASE,"operation":"hinged","frameKind":"profile","glassThicknessMm":8,
         "outerChokhat":True,"colour":"brush_gold","hardwareFinish":"gold",
         "verticalProfile":"30×45 mm","horizontalProfile":"Do not use",
         "rates":{"verticalPerRft":82,"horizontalPerRft":500,"giConnectorPerPc":35}}
    result=api_shower_quote(cfg)
    q=result["quote"]; r={row["key"]:row for row in q["items"]}
    assert q["horizontalProfile"]==q["verticalProfile"]=="30×45 mm"
    assert r["vertical"]["rate"]==820 and r["vertical"]["qty"]==4
    assert r["vertical"]["amount"]==3280 and "horizontalSliding" not in r
    assert "30×45 mm" in r["vertical"]["label"] and "Do not use" not in r["vertical"]["label"]
    assert r["chokhat"]["qty"]==3 and r["chokhat"]["rate"]==3800 and r["chokhat"]["amount"]==11400
    assert r["mitreConnector"]["qty"]==10 and r["mitreConnector"]["amount"]==350
    svg=result["svg"]
    assert svg.count('data-shower-mitre="45"')==8 and svg.count('data-chokhat-mitre="45"')==2


def test_chokhat_reuses_stock_and_respects_finish_and_overrides():
    from WEOS.factory.shower_design import shower_chokhat_stock_count
    assert shower_chokhat_stock_count([2100,2100,800])==2
    assert shower_chokhat_stock_count([2100,2100,1800])==3
    with pytest.raises(ValueError, match="exceeds the 10 ft"):
        shower_chokhat_stock_count([3200,2100,2100])
    for colour,rate in [("matt_black",3500),("rose_gold",3800),("grey",None)]:
        q=api_shower_quote({**BASE,"outerChokhat":True,"colour":colour})["quote"]
        assert next(row for row in q["items"] if row["key"]=="chokhat")["rate"]==rate
        assert next(row for row in q["items"] if row["key"]=="mitreConnector")["qty"]==2
    q=api_shower_quote({**BASE,"outerChokhat":True,"rates":{"chokhatPerBar":3900}})["quote"]
    assert next(row for row in q["items"] if row["key"]=="chokhat")["amount"]==11700

@pytest.mark.parametrize("width,height,depth", [(700,2100,320), (2200,2100,1750)])
def test_quote_elevation_has_more_space_than_either_fitted_detail(width,height,depth):
    from WEOS.factory.shower_engine import compute_shower, shower_svg
    cfg={**BASE,"widthMm":width,"heightMm":height,"shape":"L","depthMm":depth,
         "halfWall":False,"operation":"hinged","doorWidthMm":width*.5}
    q=compute_shower(cfg)
    svg=fromstring(shower_svg(cfg,q,for_pdf=True))
    views={e.get("data-quote-view"):e for e in svg if e.get("data-quote-view")}
    assert set(views)=={"elevation","plan","side"}
    assert float(views["elevation"].attrib["width"])>2*float(views["plan"].attrib["width"])
    for view in views.values():
        assert view.attrib["preserveAspectRatio"]=="xMidYMid meet"
        assert float(view.attrib["x"])+float(view.attrib["width"])<=1100
        assert float(view.attrib["y"])+float(view.attrib["height"])<=520
    assert "data-quote-view" not in shower_svg(cfg,q)

def test_frame_bills_full_stock_and_separates_sliding_horizontal():
    common={**BASE,"halfWall":False,"frameKind":"profile","glassThicknessMm":8,
            "outerChokhat":False,"rates":{"verticalPerRft":180,"horizontalPerRft":160,"trackPerRft":100}}
    q=api_shower_quote(common)["quote"]
    rows={r["key"]:r for r in q["items"]}
    assert rows["vertical"]["qty"]==4 and rows["vertical"]["amount"]==7200
    assert rows["horizontalSliding"]["qty"]==1 and rows["horizontalSliding"]["amount"]==1600
    assert rows["vertical"]["installedRft"] < 40 and rows["horizontalSliding"]["installedRft"] < 10
    q=api_shower_quote({**common,"operation":"hinged","doorWidthMm":900})["quote"]
    frame=next(r for r in q["items"] if r["key"]=="vertical")
    assert frame["qty"]==4 and frame["amount"]==7200
    assert frame["installedRft"]==pytest.approx(39.37,abs=.001)
