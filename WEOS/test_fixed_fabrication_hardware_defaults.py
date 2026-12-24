from WEOS.factory.gate_engine import compute_gate
from WEOS.factory.special_commercial import special_commercial

def test_a01_a02_fixed_profile_hardware_and_margin():
    common=dict(frameSectionId="al_sil_150369_1_4",louverSectionId="al_sil_150420_2_0",
                hardwareUsePackage=False,hardwarePackageAmount=0,omitSupportRods=True,
                msRatePerKg=150,fabRatePerSft=150,coatingRate=25,coatingRateUnit="rft",
                louverSpacingMode="pattern_fit",finish="matt_black",commercialPricing=True)
    cfg=dict(common,bayType="fixed_louvers",widthMm=3475,heightMm=1525,qty=1,
             louverOrientation="horizontal",louverGapMm=45,saleUnit="sqm",markupPercent=0)
    q=compute_gate(cfg)
    assert q["patternFits"] and not q["hardware"]
    assert not any(c["memberRole"]=="support_rod" for c in q["cuts"])
    assert q["rates"]["hardwarePackage"]==0
    assert q["cost"]["breakdown"]["iron"]==0
    result=special_commercial(q,cfg,"gate")
    assert result["sellingAmount"]==result["costTotal"]
    cfg=dict(common,bayType="fixed_grill",widthMm=2475,heightMm=1825,qty=2,
             grillOrientation="vertical",grillStyle="straight",finish="wood_oak",saleUnit="kg",markupPercent=30,
             louverPattern=[dict(sectionId="al_sil_150420_2_0",gapAfterMm=25),dict(sectionId="al_sil_170110_1_2",gapAfterMm=40)])
    q=compute_gate(cfg)
    assert q["patternFits"] and not q["hardware"]
    assert q["rates"]["hardwarePackage"]==0
    assert q["cost"]["breakdown"]["iron"]==0
