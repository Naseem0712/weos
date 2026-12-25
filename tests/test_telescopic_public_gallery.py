import asyncio
from fastapi.testclient import TestClient
from WEOS.api.main import app
from WEOS.api.public_mcp import Request,calculate_estimate,get_configurations
from WEOS.api.marketing_demo import Demo,build
from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody,telescopic_public_preview
from WEOS.api.workspace_boundary import is_public_api

def test_gallery_assets_anonymous_and_not_raw_directory():
    client=TestClient(app)
    options=client.get("/api/public/woodenmax/telescopic-options")
    assert options.status_code==200
    rows=options.json()["designPresets"]
    assert len(rows)==27
    for r in (rows[0], next(x for x in rows if x["id"]=="arch-alt-bottom-top"),next(x for x in rows if x["id"]=="geo-prairie")):
        asset=client.get(r["thumbnailUrl"].split("weos.allukraft.com")[1])
        assert asset.status_code==200 and asset.headers["content-type"].startswith("image/svg+xml")
        assert "data-draft-frame" not in asset.text or "svg" in asset.text
    assert not is_public_api("POST","/api/public/woodenmax/telescopic-gallery/plain")
    assert not is_public_api("GET","/api/public/woodenmax/telescopic-gallery/private/secret")

def test_mcp_rest_gallery_price_parity_and_selection_validation():
    rows=get_configurations("telescopic")["designPresets"]
    assert len(rows)==27
    args=dict(product="telescopic",width_mm=2700,height_mm=2130,qty=1,layout="1+2",glass="8mm_toughened",
              finish="brush_gold",design_preset="arch-alt-bottom-top",accent_glass="fluted_8_brown",service_area="outside_telangana")
    expected=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=2700,height=2130,qty=1,configuration="1+2",glass="8mm_toughened",finish="brush_gold",designPreset="arch-alt-bottom-top",accentGlass="fluted_8_brown",serviceArea="outside_telangana"))
    reply=asyncio.run(calculate_estimate(Request(**args,request_mode="confirmed")))
    assert reply["status"]=="indicative"
    assert reply["total_before_gst"]==expected["priceBeforeGst"]["lineTotal"]
    assert reply["design_preset"]=="arch-alt-bottom-top"
    assert "designPreset=arch-alt-bottom-top" in reply["design_preview_url"] and "accentGlass=fluted_8_brown" in reply["design_preview_url"]
    assert "woodenmax.in" in reply["design_preview_url"]
    assert not any(k in reply for k in ("unitCost","bendingRate","markupPercent","partitionSetup"))
    rest=TestClient(app).post("/api/public/v1/estimate",json={**args,"request_mode":"confirmed"})
    assert rest.status_code==200 and rest.json()["total_before_gst"]==reply["total_before_gst"]
    missing=dict(args);missing.pop("accent_glass")
    hold=asyncio.run(calculate_estimate(Request(**missing,request_mode="confirmed")))
    assert hold["reason"]=="clarification_required" and "accent_glass" in hold["missing_inputs"]
    invalid=asyncio.run(calculate_estimate(Request(**{**args,"design_preset":"not-a-design"},request_mode="confirmed")))
    assert invalid["status"]=="HOLD" and invalid["reason"]=="unsupported_design"
    demo=build(Demo(**args))
    assert demo["status"]=="indicative" and demo["total_before_gst"]==reply["total_before_gst"]
