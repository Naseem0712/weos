from collections import Counter
from unittest import TestCase
from WEOS.factory.gate_engine import compute_gate, gate_svg
from WEOS.factory.special_commercial import special_commercial
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.structural_catalogue import get_structural_section
from WEOS.factory.workshop_export import _is_cut_held, render_workshop_export

class FixedLouverFit(TestCase):
    def test_nominal_section_no_invented_supplier_weight(self):
        s = get_structural_section("al_rect_63x38x1_2")
        self.assertEqual((s["widthMm"],s["heightMm"],s["thicknessMm"]),(63,38,1.2))
        self.assertIsNone(s["weightKgPerM"])
        self.assertEqual((s["purchaseRate"],s["purchaseRateUnit"]),(410,"kg"))

    def test_lalit_exact_cuts_and_sales(self):
        lines=[]
        for w,h,n,qty,price,gap in [(2050,1335,15,8,114297.55,60.88),(2810,1335,21,3,58751.73,61.64)]:
            cfg=dict(bayType="fixed_louvers",fixedFrameThrough=True,fixedFitDeductionMm=5,widthMm=w,heightMm=h,qty=qty,
                  frameSectionId="al_rect_63x38x1_2",louverSectionId="al_rect_63x38x1_2",
                  louverOrientation="vertical",louverSpacingMode="blade_count_fit",bladeCount=n,bladeGapStyle="equal",
                  finish="grey",sellingRate=485,saleUnit="sqft",sideWallWidthMm=0)
            q=compute_gate(cfg)
            self.assertTrue(q["geometryVerified"])
            self.assertEqual((q["widthMm"],q["heightMm"]),(w-5,h-5))
            self.assertEqual(Counter((r["memberRole"],r["cutLengthMm"]) for r in q["cuts"]),
                             Counter({("outer_head",w-5):1,("outer_sill",w-5):1,("outer_jamb",1204):2,("louver_blade",1204):n}))
            self.assertEqual(q["louverGapMm"],gap)
            self.assertEqual({r["sectionId"] for r in q["cuts"]},{"al_rect_63x38x1_2"})
            self.assertEqual(special_commercial(q,cfg,"gate")["sellingAmount"],price)
            self.assertFalse(special_commercial(q,cfg,"gate")["costComplete"])
            self.assertIn("<svg",gate_svg(cfg,q))
            lines.append(dict(product="gates_privacy",productType="gate",width=w,height=h,qty=qty,
                              colour="grey",options=dict(gate=cfg,gateQuote=q),gate=q))
        pack=build_quote_materials_list(lines, include_elevations=True)
        pack["customer"]="Fixture Lalit"
        self.assertEqual(len(pack["lines"]),2)
        for row in pack["lines"]:
            self.assertFalse(_is_cut_held(row),row.get("incomplete"))
            self.assertTrue(row["elevationData"])
        self.assertEqual(sum(m["pcs"] for row in pack["lines"] for m in row["materials"]
                             if m["kind"]=="profile" and m["cutLengthM"]==1.204),205)
        report=render_workshop_export(pack,part="cutlist")
        self.assertNotIn("GEOMETRY HOLD",report)
        for dim in ("2045","2805","1204"):self.assertIn(dim,report)

    def test_legacy_unchanged(self):
        cfg=dict(bayType="fixed_louvers",widthMm=2050,heightMm=1335,qty=1,
                 frameSectionId="al_rect_63x38x1_2",louverSectionId="al_rect_63x38x1_2",
                 louverOrientation="vertical",louverSpacingMode="blade_count_fit",bladeCount=15)
        q=compute_gate(cfg)
        self.assertEqual((q["widthMm"],q["heightMm"]),(2050,1335))
        self.assertIn(1335,[r["cutLengthMm"] for r in q["cuts"] if r["memberRole"]=="outer_jamb"])
