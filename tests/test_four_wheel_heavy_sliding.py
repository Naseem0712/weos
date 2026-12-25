"""Workshop package pricing and four-wheel planning must never imply certified capacity."""
import pytest
from WEOS.factory.sliding_wheel_rates import quote_wheels, four_wheel_advisory

@pytest.mark.parametrize("kg,sets,pcs,pending", [(40,1,2,False),(80,1,2,False),(120,1,2,False),(180,1,2,False),(180.01,2,4,True),(270,2,4,True),(360,2,4,True)])
def test_load_boundaries(kg,sets,pcs,pending):
    lines,issues=quote_wheels(domal=False,moving=[0],loads={0:kg})
    assert len(lines)==1
    row=lines[0]
    assert row["qty"]==sets and row["physicalPieces"]==pcs
    assert row["fourWheelMountingPending"] is pending
    assert bool(issues)==pending
    if pending:
        assert row["requiresSsRail"] and row["weightCapacityKg"]==180
        assert row["unit"]=="SET" and row["unitRate"]>0
        assert four_wheel_advisory(issues[0])
        assert "4 pcs per shutter" in row["remarks"]

def test_mixed_shutter_groups_and_fixed_shutter_exclusion():
    lines,issues=quote_wheels(domal=False,moving=[0,1,3],loads={0:110,1:250,2:300,3:250})
    assert sum(r["physicalPieces"] for r in lines)==10
    four=next(r for r in lines if r["fourWheelMountingPending"])
    assert four["qty"]==4 and four["physicalPieces"]==8
    assert "S3" not in four["remarks"]
    assert len(issues)==2

def test_overload_beyond_nominal_and_domal():
    lines,issues=quote_wheels(domal=False,moving=[0],loads={0:360.01})
    assert not lines and "exceeds the nominal" in issues[0]
    lines,issues=quote_wheels(domal=True,moving=[0],loads={0:200})
    assert lines[0]["physicalPieces"]==2 and not lines[0]["fourWheelMountingPending"] and not issues

def test_native_gulf_heavy_shutter_bom():
    from WEOS.factory.design_cost import compute_design_cost
    from WEOS.factory.product_loader import load_product
    p="35mm_gulf"
    line=dict(product=p,sectionSeries=p,system="sliding",width=3500,height=2500,qty=1,trackCount=2,glassShutters=2,glass="dgu_10_8_10",colour="black",mesh=False)
    r=compute_design_cost(line,product=load_product(p))
    assert all(180<kg<=360 for kg in r["shutterLoadWeightsKg"].values())
    wheel=next(h for h in r["hardware"] if "four assemblies" in h["name"])
    assert wheel["qty"]==4 and wheel["physicalPieces"]==8
    assert wheel["amount"]==wheel["qty"]*wheel["unitRate"]
    assert r["trackRailRequiresSs"] and r["fourWheelMountingPending"]
    assert not r["geometryVerified"] and r["glazingFabricationHold"]

def test_owner_confirmed_gaskets_and_minimul_hardware_package():
    from WEOS.factory.glass_compatibility import glazing_review
    from WEOS.factory.design_cost import compute_design_cost
    from WEOS.factory.product_loader import load_product
    from WEOS.factory.glass_catalogue import get_glass
    review=glazing_review("minimul",get_glass("lam_6_152_6"),{"ok":True,"geometryVerified":True})
    assert review["status"]!="HOLD" and not review["checks"]
    assert review["gasketCompatibility"]=="owner_confirmed_for_compatible_glass"
    p="minimul"
    r=compute_design_cost(dict(product=p,sectionSeries=p,system="sliding",width=2400,height=2100,qty=1,trackCount=2,glassShutters=2,glass="lam_6_152_6",colour="black"),product=load_product(p))
    wheel=next(h for h in r["hardware"] if "bottom wheel" in h["name"])
    assert wheel["includedInHardwarePack"] and wheel["qty"]==4 and wheel["amount"]==0
    packages=[h for h in r["hardware"] if "hardware pack" in h["name"]]
    assert len(packages)==1 and packages[0]["qty"]==1
