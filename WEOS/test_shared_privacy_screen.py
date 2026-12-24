from unittest import TestCase
from WEOS.factory.gate_engine import compute_gate, gate_svg, format_gate_description
from WEOS.factory.special_commercial import special_commercial
from WEOS.factory.materials_list import _materials_rows_for_gate

class SharedScreen(TestCase):
    def config(self):
        return {"widthMm":7620,"heightMm":1219.2,"qty":1,"bayType":"fixed_louvers","markupPercent":80,
                "sharedPrivacyScreen":{"bayCount":5,"postSectionId":"al_sil_150379_2_0","louverSectionId":"al_sil_150367_1_2","railSectionId":"al_sil_150020_1_5","targetGapMm":50,
                "baseAluminiumRatePerKg":410,"blackCoatingRatePerKg":70,"teakCoatingRatePerKg":150,
                "plateRatePerPc":100,"anchorRatePerPc":20,"labourRatePerSft":120,"installationRatePerSft":40}}
    def test_geometry_cost_and_exports(self):
        c=self.config(); q=compute_gate(c)
        self.assertTrue(q["ok"],q["incomplete"])
        self.assertEqual(q["wallPostCount"],6)
        self.assertAlmostEqual(q["areaSft"],100)
        self.assertEqual(q["screenLayout"]["clearBayWidthMm"],1404)
        self.assertEqual(q["screenLayout"]["gapMm"],50)
        self.assertEqual([x["pieces"] for x in q["cuts"]],[6,10,45])
        self.assertEqual([x["qty"] for x in q["hardware"]],[6,24])
        self.assertFalse(q["geometryVerified"])
        self.assertIn("partial",format_gate_description(q,c))
        self.assertEqual(q["cost"]["breakdown"]["labour"],12000)
        self.assertEqual(q["cost"]["breakdown"]["installation"],4000)
        commercial=special_commercial(q,c,"gate")
        self.assertEqual(commercial["sellingAmount"],round(q["cost"]["total"]*1.8,2))
        self.assertIn("<svg",gate_svg(c,q))
        m=_materials_rows_for_gate({"options":{"gate":c,"gateQuote":q},"qty":1},product=None)
        self.assertFalse(m["geometryVerified"])
        self.assertEqual({x["colour"] for x in m["materials"]},{"Black","Exterior Teak Wood"})
    def test_missing_price_blocks_sale(self):
        c=self.config(); c["sharedPrivacyScreen"].pop("plateRatePerPc")
        q=compute_gate(c)
        self.assertFalse(q["ok"])
        self.assertIsNone(special_commercial(q,c,"gate")["sellingAmount"])
    def test_variable_fixings_finishes_native_save_config(self):
        from WEOS.api.server import api_gate_quote
        from WEOS.factory.project_engine import _gate_line_result
        c=self.config()
        c["sharedPrivacyScreen"].update(frameworkFinish="White",louverFinish="Dark Grey",plateWidthMm=180,plateHeightMm=190,plateThicknessMm=10,anchorDiameterMm=12,anchorLengthMm=120,anchorsPerPost=5,frameworkCoatingRatePerKg=80,louverCoatingRatePerKg=90)
        q=api_gate_quote(c)["quote"]
        self.assertEqual([h["qty"] for h in q["hardware"]],[6,30])
        self.assertEqual(q["hardware"][0]["name"],"MS base plate 180×190×10 mm")
        self.assertEqual(q["hardware"][1]["name"],"Anchor Ø12 × 120 mm")
        self.assertEqual({x["finish"] for x in q["cuts"]},{"White","Dark Grey"})
        for v in ("100x50x2","75x25x1.2","50x25x1.5","180×190×10","Ø12 × 120","White","Dark Grey"):
            self.assertIn(v,format_gate_description(q,c))
        line={"product":"gates_privacy","productType":"gate","options":{"gate":c},"width":7620,"height":1219.2,"qty":1,"commercialPricing":True,"quoteMarkupPct":80}
        r=_gate_line_result(line)
        self.assertEqual(r["options"]["gate"]["sharedPrivacyScreen"],c["sharedPrivacyScreen"])
        self.assertEqual(r["commercialTotal"],q["commercial"]["sellingAmount"])
        c["sharedPrivacyScreen"].pop("plateRatePerPc")
        q=api_gate_quote(c)["quote"]
        self.assertIsNone(q["commercial"]["sellingAmount"])
    def test_rft_coating_and_same_sku_finish_separation(self):
        c=self.config()
        s=c["sharedPrivacyScreen"]
        s.update(railSectionId=s["louverSectionId"],frameworkCoatingUnit="rft",louverCoatingUnit="rft",frameworkCoatingRate=35,louverCoatingRate=35,plateRatePerPc=850,anchorRatePerPc=80)
        q=compute_gate(c)
        self.assertTrue(q["ok"],q["incomplete"])
        groups=[n for n in q["nests"].values() if n["sectionId"]==s["louverSectionId"]]
        self.assertEqual({n["finish"] for n in groups},{"Black","Exterior Teak Wood"})
        self.assertEqual(len(groups),2)
        for n in q["nests"].values():
            self.assertEqual(n["coatingBasisQty"],n["bars"]*n["stockLengthMm"]/304.8)
            self.assertEqual(n["coatingAmount"],round(n["coatingBasisQty"]*35,2))
        self.assertEqual(q["cost"]["breakdown"]["coating"],sum(n["coatingAmount"] for n in q["nests"].values()))
        m=_materials_rows_for_gate({"options":{"gate":c,"gateQuote":q},"qty":1},product=None)
        both=[n for n in m["materials"] if n["sectionId"]==s["louverSectionId"] and n["kind"]=="section_total"]
        self.assertEqual({n["colour"] for n in both},{"Black","Exterior Teak Wood"})
        self.assertTrue(all("rft" in n["remarks"] for n in both))
        s["includeRails"]=False
        s["railSectionId"]=""
        q=compute_gate(c)
        self.assertTrue(q["ok"],q["incomplete"])
        self.assertEqual(q["screenLayout"]["railFaceMm"],0)
        self.assertEqual(len(q["cuts"]),2)
        self.assertEqual(q["screenSpec"]["railProfile"],"No separate rails")
        self.assertNotIn("horizontal_rail",{row["memberRole"] for row in q["cuts"]})
    def test_kg_coating_old_inputs(self):
        c=self.config()
        q=compute_gate(c)
        self.assertTrue(q["ok"],q["incomplete"])
        for n in q["nests"].values():
            self.assertEqual(n["coatingUnit"],"kg")
            self.assertAlmostEqual(n["coatingAmount"],round(n["purchaseKg"]*n["coatingRate"],2),places=2)
