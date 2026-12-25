from xml.etree import ElementTree as ET
from pathlib import Path
import pytest
from WEOS.factory.partition_gallery_patterns import VENDOR_LAYOUT_PRESETS, ARCH_LAYOUTS
from WEOS.factory.woodenmax_telescopic import (WoodenMaxTelescopicDesignBody, WoodenMaxTelescopicPreviewBody,
                                               telescopic_design_template, PRESET_LABELS, DECORATIVE_PRESETS)
from WEOS.factory.glass_partition_engine import compute_partition, partition_svg
from pydantic import ValidationError

def compute(pattern, w, h, config):
    template=telescopic_design_template(WoodenMaxTelescopicDesignBody(width=w,height=h,configuration=config,preset=pattern))
    quote=compute_partition(dict(widthMm=w,heightMm=h,qty=1,partitionConfig=config,glassThicknessMm=8,
                                 glassId="8mm_toughened",colour="matt_black",partitionDesign=template),
                            geometry_only=True)
    return template,quote

@pytest.mark.parametrize("pattern", VENDOR_LAYOUT_PRESETS)
@pytest.mark.parametrize("size", [(1200,2000,"1+2"),(3200,2130,"1+3"),(3000,2400,"2+2")])
def test_native_geometry_and_materials(pattern,size):
    template,q=compute(pattern,*size)
    count=sum(map(int,size[2].split("+")))
    assert len(q["panels"])==count
    assert len(q["glassCuts"])>=count*2
    assert q["trackCount"]==count if size[2]!="2+2" else q["trackCount"]>0
    for panel in q["panels"]:
        assert panel["customDividers"]
        for zone in panel["zoneShapes"]:
            assert zone["rings"]
    assert all(p["cutAreaMm2"]>0 and p["widthMm"]>0 and p["heightMm"]>0 for p in q["glassCuts"])
    assert not any(k in str(template).lower() for k in ("sellingrate","markup","customer"))
    assert ET.fromstring(partition_svg(q,rose_gloss=False)).get("data-model-system")=="shower"
    if pattern in ARCH_LAYOUTS or pattern in ("geo-diagonal","geo-chevron"):
        assert any(g["templateRequired"] for g in q["glassCuts"])

@pytest.mark.parametrize("pattern,expected",[
    ("arch-alt-bottom-top",["bottom","top","bottom"]),
    ("arch-alt-top-bottom",["top","bottom","top"]),
])
def test_alternating_arches_connect_to_correct_frame_and_keep_inner_accent(pattern,expected):
    t,q=compute(pattern,1200,2000,"1+2")
    for panel,anchor in zip(q["panels"],expected):
        assert t["panels"][panel["label"]]["dividers"][0]["archAnchor"]==anchor
        accent=next(x for x in panel["zoneShapes"] if x["id"]=="1A")
        outside=next(x for x in panel["zoneShapes"] if x["id"]=="1B")
        def bounds(z):
            ps=[pt[1] for ring in z["rings"] for curve in ring for pt in curve]
            return min(ps),max(ps)
        a,b=bounds(accent),bounds(outside)
        # Native coordinates are top-down: the accent touches the requested edge.
        if anchor=="bottom": assert a[1]==pytest.approx(b[1],abs=.01) and a[0]>b[0]
        else: assert a[0]==pytest.approx(b[0],abs=.01) and a[1]<b[1]
        assert t["panels"][panel["label"]]["glass"]["1A"]["colour"]=="brown"

def test_new_gallery_public_pricing_uses_same_native_patterns():
    from WEOS.factory.woodenmax_telescopic import telescopic_public_options,telescopic_public_preview,telescopic_gallery_thumbnail
    options=telescopic_public_options()
    assert len(options["designPresets"])==27
    assert set(VENDOR_LAYOUT_PRESETS).issubset({x["id"] for x in options["designPresets"]})
    for pattern in VENDOR_LAYOUT_PRESETS:
        data=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=2700,height=2130,configuration="1+2",
            glass="8mm_toughened",finish="matt_black",designPreset=pattern))
        assert data["designPreset"]==pattern and data["priceBeforeGst"]["lineTotal"]>0
        assert "bendingRate" not in data and "unitCost" not in data and "partitionSetup" not in data
        assert ET.fromstring(telescopic_gallery_thumbnail(pattern)).tag.endswith("svg")

def test_vendor_template_not_bound_to_public_opening_limits():
    body=WoodenMaxTelescopicDesignBody(width=9000,height=3500,configuration="1+5",preset="geo-cross")
    assert len(telescopic_design_template(body)["panels"])==6
    with pytest.raises(ValidationError):
        WoodenMaxTelescopicPreviewBody(width=9000,height=3500,configuration="1+5")

def test_gallery_one_click_not_an_implicit_update():
    html=(Path(__file__).resolve().parents[1]/"WEOS/website/index.html").read_text()
    block=html.split("$('wmTelescopicUse').onclick = async () => {",1)[1].split("$('shPartition').addEventListener('change'",1)[0]
    assert "window.confirm" not in block and "clearLineEdit()" in block
    assert "state.selectedLine=null" in block and "archAnchor:$('infillArchAnchor').value" in html
