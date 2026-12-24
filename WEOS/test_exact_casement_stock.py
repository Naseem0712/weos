from decimal import Decimal
from unittest import TestCase
from WEOS.factory.c50_workshop import _fit_workshop_bars, WORKSHOP_KERF_MM
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import supplier_order_data
from WEOS.test_c50_workshop import job

class ExactCasementStockTests(TestCase):
    def test_mixed_stock_and_explicit_preference(self):
        def cut(length):
            return {"lengthMm":Decimal(str(length)), "lineId":"T"}
        bars=_fit_workshop_bars([cut(x) for x in (2100,2100,3500)],(12,16))
        self.assertEqual(sorted(b["stockMm"] for b in bars),[Decimal("3657.6"),Decimal("4876.8")])
        self.assertEqual(sum(len(b["cuts"]) for b in bars),3)
        for b in bars:
            self.assertEqual(b["stockMm"], b["remainingMm"] + sum(x["lengthMm"] + WORKSHOP_KERF_MM for x in b["cuts"]))
        self.assertIsNone(_fit_workshop_bars([cut(4500)],(12,)))
        self.assertTrue(all(b["stockMm"]==Decimal("4876.8") for b in _fit_workshop_bars([cut(2100),cut(2100)],(16,))))
        # Auto piece can share a user's explicitly chosen 12ft stock; one
        # actual bar, not two duplicate quote/SKU purchase entries.
        both=_fit_workshop_bars([{**cut(2000),"allowedStockFt":(12,)},cut(1000)],(12,16))
        self.assertEqual(len(both),1)
        self.assertEqual(both[0]["stockMm"],Decimal("3657.6"))

    def test_exact_sku_and_finish_plan_quantity(self):
        lines=[job(lineId="C50A",qty=2,colour="black_texture",workshopStockLengthFt=12),
               job(lineId="C50B",qty=1,colour="white",workshopStockLengthFt=16),
               job(lineId="C40A",product="40mm_casement_standard",sectionSeries="40mm_casement_standard",qty=1,colour="white")]
        pack=build_quote_materials_list(lines,customer="Synthetic")
        stock=pack["purchaseList"]
        self.assertTrue(stock)
        self.assertTrue(all(r["source"]=="exact-workshop" for r in stock))
        self.assertTrue(all(r["sectionId"] in {"20700","20701","20702","20704","20519","52 mm clipless","20518","20509"} for r in stock))
        self.assertTrue(all(r["stdLengthFt"]==12 for r in stock if r["colour"]=="black_texture"))
        self.assertTrue(all(r["stdLengthFt"]==16 for r in stock if r["colour"]=="white" and r["seriesId"]=="50mm_casement_prestige"))
        for row in pack["lines"]:
            self.assertFalse(row["stockPlanPending"],row.get("procurementIssues"))
            expected=sum(c["pcs"] for c in row["c50CutPlan"]["cuts"])*row["qty"]
            actual=sum(1 for r in stock for b in r["barCuts"] for c in b["cuts"] if c["lineId"]==row["lineId"])
            self.assertEqual(actual,expected)
        self.assertEqual(len({(r["seriesId"],r["sectionId"],r["colour"],r["stdLengthFt"]) for r in stock}),len(stock))
        self.assertIsNone(pack["purchaseSummary"])
        self.assertIsNotNone(pack["commercialPurchaseSummary"])

    def test_review_is_tentative_in_native_supplier_projection(self):
        pack=build_quote_materials_list([job(doorSize="slim")],customer="Synthetic")
        self.assertTrue(pack["purchaseList"])
        self.assertTrue(all(r["bars"] is None and r["proposedBars"] and r["buyBlocked"] for r in pack["purchaseList"]))
        self.assertTrue(pack["lines"][0]["stockPlanPending"])
        projection=supplier_order_data(pack)
        sections={title:rows for title,_,rows in projection["sections"]}
        self.assertNotIn("Profiles / full stock",sections)
        self.assertTrue(all("HOLD" in row[-1] for row in sections["Tentative workshop stock — HOLD / not orderable"]))
        from WEOS.factory.supplier_order_pdf import build_supplier_order_pdf
        import fitz
        with fitz.open(stream=build_supplier_order_pdf(pack),filetype="pdf") as doc:
            text=" ".join(page.get_text() for page in doc)
        self.assertIn("Tentative workshop stock",text)
        self.assertIn("HOLD",text)
