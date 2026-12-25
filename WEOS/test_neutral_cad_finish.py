"""Presentation-only CAD mode: exact geometry & commercial quote unchanged."""
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
import pytest
from WEOS.api.server import (PreviewRequest, api_preview, api_gate_quote,
    api_shower_quote, api_railing_quote, api_ventilator_quote)

SHADE="interpon_sda53n__s1"
HEX="#aca27d"
PRESETS=json.loads(subprocess.check_output(["node","-e",
    "console.log(JSON.stringify(require(process.argv[1])))",
    str(Path(__file__).parent/"website/engineering-window-presets.js")]))
def root(svg):
    return ET.fromstring(svg)

@pytest.mark.parametrize("idx,colour,n",[(1,"wood_oak",1),(6,SHADE,4)])
def test_screenshot_fixed_glazing_bead_matches_all_visible_metal(idx,colour,n):
    args={**PRESETS[idx]["entry"],"colour":colour}
    normal=api_preview(PreviewRequest(**args,cadPreview=True))
    painted=api_preview(PreviewRequest(**args,cadPreview=False))
    a,b=(root(r["svg"]) for r in (normal,painted))
    assert normal["layout"]==painted["layout"]
    assert a.get("viewBox")==b.get("viewBox")
    assert a.get("data-coat-applied") is None
    assert not a.findall(".//*[@data-powder-face]")
    clips=b.findall(".//*[@data-powder-face='glazing_bead']")
    assert len(clips)==n
    assert {x.get("fill") for x in clips}=={x.get("fill") for x in b.findall(".//*[@data-powder-face='sash']")}
    assert all(x.get("fill-rule")=="evenodd" and x.get("d").count("M")==2 for x in clips)
    assert a.get("data-shutters")==b.get("data-shutters")

@pytest.mark.parametrize("product,system,extra",[
    ("25mm_prestige","sliding",{"trackCount":2,"glassShutters":2}),
    ("29mm_premium","sliding",{"trackCount":3,"glassShutters":3}),
    ("40mm_casement_standard","casement",{}),
    ("50mm_casement_prestige","casement",{}),
    ("35mm_gulf","sliding",{"trackCount":3,"glassShutters":2,"mesh":True,"meshShutters":1}),
])
def test_preview_mode_no_layout_difference(product,system,extra):
    args=dict(product=product,system=system,width=1800,height=1500,colour=SHADE,**extra)
    a,b=[api_preview(PreviewRequest(**args,cadPreview=x)) for x in (True,False)]
    assert a["layout"]==b["layout"]
    assert root(a["svg"]).get("viewBox")==root(b["svg"]).get("viewBox")
    assert root(a["svg"]).get("data-coat-applied") is None
    assert root(b["svg"]).get("data-coat-applied")=="1"

@pytest.mark.parametrize("calculator,cfg",[
    (api_gate_quote,dict(bayType="folding_privacy",widthMm=3962,heightMm=2438,foldLeft=2,foldRight=2,finish=SHADE)),
    (api_shower_quote,dict(widthMm=1800,heightMm=2095,shape="straight",frameKind="profile",operation="hinged",handle=True,powderCoatId=SHADE)),
    (api_shower_quote,dict(widthMm=2400,heightMm=2100,partitionConfig="1+2",glassThicknessMm=8,powderCoatId=SHADE)),
    (api_railing_quote,dict(lengthMm=3000,heightMm=1100,powderCoatId=SHADE)),
    (api_ventilator_quote,dict(widthMm=900,heightMm=800,layoutPreset="split",sectionSeries="40mm_casement_standard",glassId="5mm_clear_toughened",glassThicknessMm=5,colour=SHADE)),
])
def test_specialty_cad_mode_never_changes_cost_or_materials(calculator,cfg):
    a,b=[calculator({**cfg,"cadPreview":x}) for x in (True,False)]
    assert a["quote"]==b["quote"]
    assert root(a["svg"]).get("viewBox")==root(b["svg"]).get("viewBox")
    assert root(a["svg"]).get("data-coat-applied") is None
    assert root(b["svg"]).get("data-coat-applied")=="1"
    assert a["svg"]!=b["svg"]
