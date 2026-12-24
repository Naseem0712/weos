from WEOS.factory.structural_catalogue import get_structural_section, amount_for_purchase
from WEOS.factory.mesh_addon import mesh_fabric_for_line
from WEOS.factory.shower_engine import compute_shower
import pytest

def test_aluminium_rate_and_rail_catalogue():
    from WEOS.factory.structural_catalogue import list_structural_sections
    al=list_structural_sections(material="aluminium")
    assert al and all(r["purchaseRate"] == 410 and r["purchaseRateUnit"] == "kg" for r in al)
    r=get_structural_section("al_sil_150020_1_5")
    assert amount_for_purchase(used_m=1,used_kg=r["weightKgPerM"],bars=1,section=r)["amount"] == round(r["weightKgPerM"]*410,2)
    from WEOS.factory.mesh_addon import default_mesh_rate
    assert default_mesh_rate("regular")==25 and default_mesh_rate("premium")==110

def test_mesh_explicit_rate_snapshot_overrides_default():
    raw=dict(width=2675,height=2150,qty=2,glassShutters=2,meshShutters=1,mesh=True,meshType="premium",meshName="Premium safety mesh, 0.7 mm wire · Matt Black")
    result=mesh_fabric_for_line(raw)
    assert result["rate"]==110 and "Matt Black" in result["label"] and "0.7 mm" in result["label"]
    assert mesh_fabric_for_line({**raw,"meshRate":132})["rate"]==132

@pytest.mark.parametrize("finish,bar,handle",[("matt_black",1950,750),("brush_gold",2250,1250),("rose_gold",2250,1250)])
def test_slim_chokhat_and_towel_set_rate(finish,bar,handle):
    cfg=dict(widthMm=1875,heightMm=2130,qty=1,shape="straight",operation="hinged",doorWidthMm=780,frameKind="profile",showerDesigner=True,outerChokhat=True,chokhatCutProfile="slim",chokhat="22×50 mm",colour=finish,glassThicknessMm=8,glassKind="fluted",glassColour="clear",handle=True,handleType="towel",handleName="Towel handle")
    q=compute_shower(cfg)
    rows={r["key"]:r for r in q["items"]}
    assert q["chokhat"]=="Slim Chokhat"
    assert q["glassLabel"]=="8 mm clear fluted toughened"
    assert rows["chokhat"]["rate"]==bar and rows["chokhat"]["stockLengthMm"]==3000
    assert rows["handle"]["rate"]==handle and rows["handle"]["qty"]==1
    q=compute_shower({**cfg,"handleType":"pull","handleName":"D-type","rates":{"chokhatPerBar":2500}})
    rows={r["key"]:r for r in q["items"]}
    assert rows["chokhat"]["rate"]==2500 and rows["handle"]["rate"]==850
    q=compute_shower({**cfg,"rates":{"handlePerPc":0}})
    assert next(r for r in q["items"] if r["key"]=="handle")["rate"]==0
