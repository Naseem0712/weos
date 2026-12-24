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
            self.assertEqual(n["coatingBasisQty"],n["purchaseM"]/0.3048)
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
    def test_multi_side_plot_native_quote(self):
        from WEOS.api.server import api_gate_quote
        from WEOS.factory.project_engine import _gate_line_result
        c=self.config()
        s=c["sharedPrivacyScreen"]
        s["runs"]=[
            {"lengthMm":3000,"turnDeg":90,"panels":[{"heightMm":1200,"gapMm":50},{"heightMm":1000,"gapMm":45}]},
            {"lengthMm":1800,"turnDeg":-30,"panels":[{"heightMm":1250,"type":"sliding","slidingScopeConfirmed":True,"hardware":[{"name":"Test verified track package","qty":1,"rate":1200}],"charges":[{"name":"Site handling","qty":1,"rate":500}]}]},
            {"lengthMm":1900,"panels":[{"heightMm":1250,"louverSectionId":"al_sil_150367_1_2","includeRails":False}]},
        ]
        r=api_gate_quote(c);q=r["quote"]
        self.assertTrue(q["ok"],q["incomplete"])
        self.assertFalse(q["geometryVerified"])
        self.assertEqual(q["wallPostCount"],5)
        self.assertEqual(q["sharedBayCount"],4)
        self.assertEqual(q["cost"]["breakdown"]["additionalCharges"],500)
        self.assertEqual(q["screenLayout"]["runs"][0]["panels"][0]["widthMm"],1350)
        self.assertAlmostEqual(q["screenLayout"]["runs"][1]["end"][1],1800)
        self.assertIn("PLAN",r["svg"])
        self.assertIn("R2-P1",format_gate_description(q,c))
        self.assertIn("sliding",format_gate_description(q,c).lower())
        line={"product":"gates_privacy","productType":"gate","options":{"gate":c},"width":6700,"height":1250,"qty":1,"commercialPricing":True,"quoteMarkupPct":80}
        result=_gate_line_result(line)
        self.assertEqual(result["options"]["gate"]["sharedPrivacyScreen"]["runs"],s["runs"])
        self.assertEqual(result["commercialTotal"],q["commercial"]["sellingAmount"])
        s["runs"][1]["panels"][0]["slidingScopeConfirmed"]=False
        blocked=api_gate_quote(c)["quote"]
        self.assertFalse(blocked["ok"])
        self.assertIsNone(blocked["commercial"]["sellingAmount"])
    def test_exact_repeat_stock_12_16(self):
        from WEOS.factory.shared_screen_stock import mixed_screen_nest
        from WEOS.factory.structural_catalogue import get_structural_section
        from WEOS.factory.gate_engine import _cut_row
        p=get_structural_section("al_sil_150367_1_2")
        p.update(purchaseRate=410,purchaseRateUnit="kg")
        for qty,rft in [(55,296),(10,56)]:
            cut=_cut_row(design_id="blade",bay_id=None,leaf_id=None,role="horizontal_louver",section=p,cut_mm=1404,pcs=qty)
            n=mixed_screen_nest([cut],p,1)
            self.assertAlmostEqual(n["purchaseM"]/0.3048,rft)
            self.assertEqual(sum(len(b["cuts"]) for b in n["nest"]["bars"]),qty)
            self.assertTrue(all(b["remainingMm"]>=0 for b in n["nest"]["bars"]))
    def test_native_plot_pdf_and_supplier(self):
        from io import BytesIO
        from pypdf import PdfReader
        from WEOS.factory.project_engine import _gate_line_result
        from WEOS.factory.marqt_pdf import render_marqt_pdf
        from WEOS.factory.materials_list import build_quote_materials_list
        from WEOS.factory.workshop_export import supplier_order_data, render_workshop_export
        c=self.config()
        c["sharedPrivacyScreen"]["runs"]=[{"lengthMm":3000,"turnDeg":90,"panels":[{"heightMm":1200},{"heightMm":1000}]},{"lengthMm":2000,"panels":[{"heightMm":1200,"gapMm":45}]}]
        line={"product":"gates_privacy","productType":"gate","options":{"gate":c},"width":5000,"height":1200,"qty":1,"commercialPricing":True,"quoteMarkupPct":80}
        result=_gate_line_result(line)
        blob=render_marqt_pdf({},{"customer":"Synthetic plot test","quoteNumber":"TEST-PLOT","lines":[result]})
        text="\n".join(p.extract_text() for p in PdfReader(BytesIO(blob)).pages)
        self.assertIn("PLAN",text)
        self.assertIn("ELEVATION",text)
        self.assertIn("R1-P1",text)
        self.assertIn("R2-P1",text)
        self.assertIn("FIXING",text)
        self.assertIn("1350",text)
        self.assertNotIn("costAmount",text)
        pack=build_quote_materials_list([result],include_elevations=True)
        data=supplier_order_data(pack)
        self.assertTrue(any("Tentative" in section[0] for section in data["sections"]))
        html=render_workshop_export(pack,part="factory")
        self.assertIn("DO NOT CUT",html)
        self.assertIn("R1-P1",html)
        self.assertIn("R2-P1",html)

    def test_closed_plot_shared_corner(self):
        c=self.config()
        c["sharedPrivacyScreen"]["runs"]=[{"lengthMm":2000,"turnDeg":90,"panels":[{"heightMm":1200}]} for _ in range(4)]
        q=compute_gate(c)
        self.assertTrue(q["screenLayout"]["closedPlot"])
        self.assertEqual(q["wallPostCount"],4)
        self.assertEqual([h["qty"] for h in q["hardware"]],[4,16])

    def test_shared_screen_pdf_partial_weight(self):
        from io import BytesIO
        from pypdf import PdfReader
        from WEOS.factory.project_engine import _gate_line_result
        from WEOS.factory.marqt_pdf import render_marqt_pdf
        for plot in (False,True):
            c=self.config()
            c["qty"]=2
            if plot: c["sharedPrivacyScreen"]["runs"]=[{"lengthMm":3000,"turnDeg":90,"panels":[{"heightMm":1200}]},{"lengthMm":2000,"panels":[{"heightMm":1200}]}]
            line={"product":"gates_privacy","productType":"gate","options":{"gate":c},"width":5000 if plot else 7620,"height":1200 if plot else 1219.2,"qty":2,"commercialPricing":True,"quoteMarkupPct":80}
            result=_gate_line_result(line)
            blob=render_marqt_pdf({},{"customer":"Synthetic weight test","quoteNumber":"TEST-WEIGHT","lines":[result]})
            text=" ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(blob)).pages).split())
            kg=result["gate"]["weight"]["aluminiumKg"]/2
            self.assertIn(f"Estimated known aluminium profiles: {kg:.2f} kg / unit",text)
            self.assertIn("excludes base plates, anchors and other hardware",text)
            self.assertNotIn("kg actual",text)
    def test_cad_vector_svg_native_drawing_and_quote(self):
        from io import BytesIO
        from pypdf import PdfReader
        from xml.etree import ElementTree
        from WEOS.api.server import api_gate_quote,api_gate_drawing_pdf
        from WEOS.factory.project_engine import _gate_line_result
        from WEOS.factory.marqt_pdf import render_marqt_pdf
        from WEOS.factory.materials_list import build_quote_materials_list
        from WEOS.factory.workshop_export import render_workshop_export
        for plot in (False,True):
            c=self.config()
            if plot:c["sharedPrivacyScreen"]["runs"]=[{"lengthMm":3000,"turnDeg":90,"panels":[{"heightMm":1200}]},{"lengthMm":2000,"panels":[{"heightMm":1100,"gapMm":45}]}]
            result=api_gate_quote(c)
            roots=[ElementTree.fromstring(sheet["svg"]) for sheet in result["cadSheets"]]
            root=ElementTree.fromstring(result["svg"])
            self.assertEqual(result["svg"],result["cadSheets"][0]["svg"])
            self.assertEqual(root.attrib["viewBox"],"0 0 1000 720")
            svg_text=" ".join(t.text or "" for r in roots for t in r.iter() if t.tag.endswith("text"))
            for label in ("Clear W","Face 75","Gap 50","Edge clearance","200×200×12","Ø10 × 100","HOLD","100 face × 50 depth × 2 wall mm","75 face × 25 depth × 1.2 wall mm"):
                self.assertIn(label,svg_text)
            self.assertIn("+90°" if plot else "Overall 7620",svg_text)
            self.assertGreater(sum(len(list(r.iter("{http://www.w3.org/2000/svg}line"))) for r in roots),10)
            # Production drawing endpoint, not a reconstructed customer document.
            response=api_gate_drawing_pdf(c)
            pages=PdfReader(BytesIO(response.body)).pages
            text=" ".join(" ".join(p.extract_text() for p in pages).split())
            for label in ("Clear W","Face 75","Gap 50","Edge clearance","HOLD","100 face","50 depth","2 wall"):
                self.assertIn(label,text)
            self.assertNotIn("sellingAmount",text)
            for page in pages:
                pt=page.extract_text()
                self.assertIn("PRODUCT / SECTION DETAILS",pt)
                self.assertIn("Area (total)",pt)
                self.assertNotIn("Rate / ",pt)
            self.assertGreater(len(pages),1)
            # Direct vector output: no bitmap drawing XObjects.
            for page in pages:
                x=page["/Resources"].get("/XObject")
                if x:self.assertFalse(any(obj.get_object().get("/Subtype")=="/Image" for obj in x.get_object().values()))
            line={"product":"gates_privacy","productType":"gate","options":{"gate":c},"width":5000 if plot else 7620,"height":1200 if plot else 1219.2,"qty":1,"commercialPricing":True,"quoteMarkupPct":80}
            native=_gate_line_result(line)
            pdf=PdfReader(BytesIO(render_marqt_pdf({},{"customer":"Synthetic CAD QA","quoteNumber":"TEST-CAD","lines":[native]})))
            t=" ".join(" ".join(p.extract_text() for p in pdf.pages).split())
            self.assertIn("CAD DESIGN ANNEXURE",t);self.assertIn("Gap 50",t);self.assertIn("FIXING SECTION",t)
            annexures=[p for p in pdf.pages if "CAD DESIGN ANNEXURE" in p.extract_text()]
            self.assertGreater(len(annexures),1)
            for page in annexures:
                pt=page.extract_text()
                for expected in ("PRODUCT / SECTION DETAILS","Qty", "Area (total)", "Rate /", "Amount"):
                    self.assertIn(expected,pt)
                coords={}
                def visitor(txt,cm,tm,font,size):
                    if txt.strip()=="PRODUCT / SECTION DETAILS":
                        coords["details"]=tm[5]*cm[3]+cm[5]
                page.extract_text(visitor_text=visitor)
                self.assertLess(coords["details"],float(page.mediabox.height)*.2)
            pack=build_quote_materials_list([native],include_elevations=True)
            self.assertTrue(len(pack["lines"][0]["elevationSheets"])>1)
            self.assertIn("Nominal CAD drawing 1",render_workshop_export(pack,part="factory"))
