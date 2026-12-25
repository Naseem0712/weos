"""Cloud glass verified purchase rates, geometry, price isolation and snapshots."""
import copy
import json
from xml.etree import ElementTree as ET
import pytest
from WEOS.factory.glass_partition_engine import compute_partition, partition_svg, partition_catalogue
from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody, telescopic_public_options, telescopic_public_preview

# Synthetic prices deliberately differ from private production purchase rates.
RATES={6:{"clear":102,"brown":113,"grey":113,"extra_clear":108},
       8:{"clear":128,"brown":139,"grey":139,"extra_clear":136}}

@pytest.fixture(autouse=True)
def cloud_rates(monkeypatch):
    monkeypatch.setenv("WEOS_PARTITION_CLOUD_RATES",json.dumps(RATES))
    partition_catalogue.cache_clear()
    yield
    partition_catalogue.cache_clear()

def fixture(mm=8,shade="clear"):
    return dict(partitionConfig="1+1",widthMm=1600,heightMm=2100,qty=1,
                glassId=f"cloud_{mm}_{shade}",glassThicknessMm=mm,colour="matt_black",
                partitionSupplyOnly=True,saleUnit="opening")

@pytest.mark.parametrize("mm,shade,rate", [(mm,s,r) for mm,shades in RATES.items() for s,r in shades.items()])
def test_cloud_catalogue_prices_and_public_parity(mm,shade,rate):
    config=fixture(mm,shade)
    q=compute_partition(config)
    row=next(r for r in q["items"] if r["key"]=="glass")
    assert row["rate"]==rate and q["costComplete"]
    assert q["glassStockAreaSqft"]>0
    assert "cloud glass" in q["glassLabel"]
    assert "glass_finish" not in {r["key"] for r in q["items"]}
    def nodes(svg): return [node for node in ET.fromstring(svg).iter() if node.get("data-glass-zone")]
    expected_colour="clear" if shade=="extra_clear" else shade
    assert all(n.get("data-glass-style")=="cloud" and n.get("data-glass-colour")==expected_colour and n.get("data-fabric-glass") is None for n in nodes(partition_svg(q)))
    if shade=="extra_clear":
        assert all(n.get("data-glass-finish")=="extra_clear" for n in nodes(partition_svg(q)))
    options=telescopic_public_options()
    spec=next(g for g in options["glasses"] if g["id"]==config["glassId"])
    assert set(spec)=={"id","thicknessMm","label"}
    result=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=1600,height=2100,configuration="1+1",qty=1,glass=config["glassId"],finish="matt_black",serviceArea="outside_telangana"))
    assert result["priceBeforeGst"]["lineTotal"]==pytest.approx(round(q["unitCost"]*1.6,2),abs=.01)
    assert result["glass"]==config["glassId"]
    assert all(n.get("data-glass-style")=="cloud" for n in nodes(result["svg"]))
    assert not any(k in result for k in ("unitCost","costTotal","items","profitTotal","partitionSetup"))
    assert compute_partition({**config,"partitionSetup":q["partitionSetup"]})==q

def test_cloud_zone_and_historical_override():
    cfg=fixture()
    cfg["partitionDesign"]={"panels":{"P1":{"dividers":[],"glass":{"1":{"type":"cloud","thickness":8,"colour":"extra_clear"}}}}}
    q=compute_partition(cfg)
    assert any(r["rate"]==RATES[8]["extra_clear"] for r in q["items"] if r["key"].startswith("glass_zone_"))
    assert any(n.get("data-glass-finish")=="extra_clear" for n in ET.fromstring(partition_svg(q)).iter())
    frozen=copy.deepcopy(cfg)
    frozen["partitionDesign"]=q["partitionDesignSnapshot"]
    frozen["partitionSetup"]=q["partitionSetup"]
    assert compute_partition(frozen)==q
    old=compute_partition({**fixture(),"partitionSetup":{"glassRate":299}})
    assert next(r for r in old["items"] if r["key"]=="glass")["rate"]==299

@pytest.mark.parametrize("mm,shade",[(5,"clear"),(10,"clear"),(8,"black"),(6,"red")])
def test_cloud_unsupported_never_substituted(mm,shade):
    with pytest.raises(ValueError,match="Cloud glass|cloud glass"):
        compute_partition(fixture(mm,shade))

def test_cloud_different_thickness_and_double_extra_clear_rejected():
    with pytest.raises(ValueError,match="does not match"):
        compute_partition({**fixture(),"glassThicknessMm":6})
    with pytest.raises(ValueError,match="extra clear"):
        compute_partition({**fixture(shade="extra_clear"),"partitionGlassFinish":"extra_clear"})

def test_cloud_accent_uses_native_catalogue_and_optics():
    r=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=3200,height=2130,configuration="2+2",glass="cloud_6_grey",accentGlass="cloud_6_extra_clear",designPreset="arch-full-opening",finish="brush_gold",qty=1))
    assert r["status"]=="budget"
    zones=[n for n in ET.fromstring(r["svg"]).iter() if n.get("data-glass-style")=="cloud"]
    assert any(n.get("data-glass-colour")=="grey" for n in zones)
    assert any(n.get("data-glass-finish")=="extra_clear" for n in zones)
