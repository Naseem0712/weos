import copy,json
from pathlib import Path
from unittest.mock import patch
import pytest
from WEOS.factory.design_cost import compute_design_cost,c40_gallery_preset_marker
from WEOS.factory.c50_workshop import build_casement_workshop_plan
from WEOS.factory.project_engine import calculate_line
from WEOS.api.server import LivePriceRequest
from WEOS.factory.live_pricing import live_price
from WEOS.factory.materials_list import build_quote_materials_list

# Data file is delivered as a standalone verified gallery artifact. Use copied
# data in the test directory, then native code runs independent of live storage.
data=Path(__file__).resolve().parents[1]/"WEOS/website/window-design-presets.json"
PRESETS=[r for r in json.loads(data.read_text()) if r["family"]=="casement" and "40mm_casement_standard" in r["series"]]
assert len(PRESETS)==63
def job(r,series="40mm_casement_standard",marker=True,**kw):
    return dict(product=series,sectionSeries=series,system="casement",width=r["width"],height=r["height"],
        glass="6mm_toughened",colour="matt_black",qty=2,casementLayout=copy.deepcopy(r["layout"]),
        mullionSize="slim",doorSize="slim",**({"nativeWindowPresetId":r["id"]} if marker else {}),**kw)
@pytest.mark.parametrize("r",PRESETS,ids=lambda r:r["id"])
def test_every_marked_c40_matches_exact_workshop(r):
    q=job(r);c=compute_design_cost(q);p=build_casement_workshop_plan(q)
    assert c.get("nativeWindowPresetId")==r["id"] and c["geometryVerified"]
    assert c["glass"]["areaBasis"]=="verified C40 cut geometry"
    assert [(g["widthMm"],g["heightMm"]) for g in c["glass"]["panes"]]==[(g["widthMm"],g["heightMm"]) for g in p["panes"]]
    for use in ("outer_frame","door","mullion","glass_clip"):
        assert sum(x["lengthM"] for x in c["cutSpecs"] if x["use"]==use)==pytest.approx(sum(x["lengthM"]*x["qty"] for x in p["cuts"] if x["use"]==use))
    assert sum(x["qty"] for x in c["hardware"] if x["name"]=="Mullion connectors")==2*c["counts"]["mullionCount"]
    # Native quote/store no mutation. Historical unmarked C40 keeps its exact prior linked geometry.
    old=compute_design_cost(job(r,marker=False))
    if not any(p.get("subdivision") for b in r["layout"]["bands"] for p in b["panels"]):
        assert old["glass"]["areaBasis"]=="linked profile geometry"
    assert "nativeWindowPresetId" not in old

def test_marker_survives_request_options_reload():
    r=PRESETS[0];q=job(r)
    req=LivePriceRequest(**q).model_dump()
    assert req["nativeWindowPresetId"]==r["id"]
    out=calculate_line(q,include_preview=False)
    assert out["options"]["nativeWindowPresetId"]==r["id"]
    saved={k:v for k,v in q.items() if k!="nativeWindowPresetId"}
    saved["options"]=out["options"]
    assert compute_design_cost(saved)["glass"]["areaBasis"]=="verified C40 cut geometry"
    assert live_price(req)["designCost"]["nativeWindowPresetId"]==r["id"]

def test_dgu_hold_missing_exact_clip_no_stock_or_auto_price():
    q=job(PRESETS[0]);q["glass"]="dgu_5_12_5"
    c=compute_design_cost(q)
    assert c["blockedFinalCost"] and not c["geometryVerified"] and c["total"]==0
    assert "DGU exact clip" in c["costIssues"][0]
    pack=build_quote_materials_list([q],customer="Synthetic test")
    row=pack["lines"][0]
    assert not row["geometryVerified"] and row["stockPlanPending"] and not row["materials"]
    assert not pack.get("purchaseList")
    assert any("DGU exact clip" in x for x in row["procurementIssues"])

def test_invalid_marker_variant_five_columns_remain_hold_and_c50_unaffected():
    base=job(PRESETS[0])
    for change in ({"nativeWindowPresetId":"CX004"},{"nativeWindowPresetId":"fake"},{"mullionSize":"big"},{"frameMaterial":"upvc"},
                   {"topShape":"arch"},{"options":{"nativeWindowPresetId":"CX002"}},
                   {"casementLayout":{"bands":[{"heightMm":1300,"panels":[{"role":"fix","widthMm":420}]*5}]}}):
        c=compute_design_cost({**base,**change})
        assert c["blockedFinalCost"] and c["reason"]=="c40_gallery_workshop_hold",change
    c50=job(PRESETS[0],"50mm_casement_prestige")
    assert compute_design_cost(c50)==compute_design_cost(job(PRESETS[0],"50mm_casement_prestige",marker=False))

def test_missing_actual_sg_clip_rate_holds_marked_cost():
    from WEOS.factory import design_cost
    original=design_cost._resolve_casement_clip_section
    def missing(*args,**kw):
        sec=original(*args,**kw)
        sec.update(rate=0,rateUnit="rmt",weightKgPerM=0)
        return sec
    with patch.object(design_cost,"_resolve_casement_clip_section",side_effect=missing):
        c=compute_design_cost(job(PRESETS[0]))
        assert c["blockedFinalCost"] and any("clip catalogue rate" in x for x in c["costIssues"])
