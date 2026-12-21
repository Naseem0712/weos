"""Synthetic jobs only: list identity, no-price output, reuse and actual PDF routes."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export


def opening(i):
    return {"lineId": f"demo-{i}", "serial": f"W{i}", "locationName": f"Demo Room {i}",
            "system": "sliding", "product": "35mm_gulf", "sectionSeries": "35mm_gulf",
            "width": 1000 + i * 15, "height": 1200 + i * 10, "qty": 2 if i == 8 else 1,
            "glass": "8mm_toughened", "trackCount": 2, "glassShutters": 2,
            "colour": "white", "sellingRate": 1111, "saleUnit": "sqft"}


class WorkshopExportTest(TestCase):
    def test_list_reuses_quote_calculation_and_groups_by_item(self):
        from WEOS.factory import design_cost
        lines = [opening(4), opening(8), dict(opening(9), cancelled=True)]
        with patch.object(design_cost, "compute_design_cost", wraps=design_cost.compute_design_cost) as calls:
            pack = build_quote_materials_list(lines, project_name="Synthetic workshop")
        self.assertEqual(calls.call_count, 2)
        self.assertEqual(pack["lineCount"], 2)
        output = render_workshop_export(pack)
        for part in ("Purchase estimate", "Buy bars", "What to cut / for whom", "W4", "Demo Room 8",
                     "Each cut (mm)", "ESTIMATE ONLY", "Pieces for this item"):
            self.assertIn(part, output)
        self.assertNotIn("Demo Room 9", output)
        self.assertNotIn("₹", output)

    def test_order_and_cut_prints_both_show_design_size_and_finish(self):
        line = dict(opening(1), colour="brushed_gold", powderCoatName="Old name not selected")
        pack = build_quote_materials_list([line], customer="Sample", include_elevations=True)
        for part in ("order", "cuts"):
            with self.subTest(part=part):
                html = render_workshop_export(pack, part=part)
                self.assertIn("Dimensioned quote design", html)
                self.assertIn("1015 W × 1210 H mm", html)
                self.assertIn("Finish / colour:", html)
                self.assertIn("Brushed Gold", html)
                self.assertNotIn("Old name not selected",html)
                self.assertIn(f'body class="print-{part}"',html)
                self.assertNotIn("₹", html)
        order = render_workshop_export(pack, part="order")
        self.assertIn("What to order", order)
        self.assertIn("Designs and finishes by item", order)
        self.assertNotIn("Profile cuts</h3>", order)
        cuts = render_workshop_export(pack, part="cuts")
        self.assertIn("What to cut", cuts)
        self.assertIn("Profile cuts</h3>", cuts)
        self.assertIn("Do not cut anything marked HOLD.", cuts)

    def test_long_track_cannot_be_ordered_as_a_short_bar(self):
        from WEOS.factory.design_cost import _purchase_list_from_nest, nest_cuts_by_section

        specs = [
            {"lineId":"long", "lengthM":12.2, "stdM":4.8768, "sectionName":"3 track",
             "key":"40mm_prestige|track|black_texture", "weightKgPerM":2.0},
            {"lineId":"long", "lengthM":3.05, "stdM":4.8768, "sectionName":"3 track",
             "key":"40mm_prestige|track|black_texture", "weightKgPerM":2.0},
        ]
        purchase = _purchase_list_from_nest(nest_cuts_by_section(specs, reuse=True))
        self.assertEqual(purchase[0]["overlengthCuts"], [{"lineId":"long","cutLengthMm":12200.0,"pieces":1}])
        pack = build_quote_materials_list([
            dict(opening(1), lineId="long", width=12200, height=3050, trackCount=3,
                 product="40mm_prestige", sectionSeries="40mm_prestige", glassShutters=4,
                 fixShutters="1,4", serialIndex=0, description="2-track sliding, 12 mm glass")
        ])
        holds = [p for p in pack["purchaseList"] if p.get("buyBlocked")]
        self.assertTrue(holds, pack["purchaseList"])
        self.assertTrue(all(p["bars"] is None for p in holds))
        self.assertEqual(pack["lines"][0]["serial"], "W1")
        output = render_workshop_export(pack)
        self.assertIn("HOLD — cut too long", output)
        self.assertIn("12200", output)
        self.assertIn("No purchase quantity is issued", output)
        self.assertIn("selected design is 3-track", output)

    def test_spec_conflict_and_pane_breakdown(self):
        line = dict(opening(8), serial="W7", serialIndex=5, product="27mm_domal",
                    sectionSeries="27mm_domal", description="2 Track Sliding Windows, 12MM Glass",
                    glass="5mm_clear_toughened")
        pack = build_quote_materials_list([line], customer="Synthetic Prateek")
        self.assertEqual(pack["lines"][0]["serial"], "W6")
        html = render_workshop_export(pack)
        self.assertIn("Line note says 12 mm glass; selected glass is 5 mm.", html)
        self.assertTrue(pack["glassPanes"])
        self.assertEqual(sum(p["pieces"] for p in pack["glassPanes"]), 4)
        self.assertIn("Glass panes by size (estimate)", html)

    def test_minimul_lap_keeps_equal_panes_without_releasing_cut_sizes(self):
        from WEOS.factory.pipeline import generate_job
        for count in (2,4):
            line = dict(opening(1), product="minimul", sectionSeries="minimul",
                        width=3000, height=2400, glassShutters=count, glass="10mm_toughened",
                        opening="center" if count == 4 else "side")
            job = generate_job(3000,2400,"minimul",track_count=2,glass_count=count,opening=line["opening"])
            spans = job.drawing.metadata["shutters"]
            self.assertTrue(job.drawing.metadata["schematicOnly"])
            self.assertEqual(count, len(spans))
            self.assertEqual(1, len({p["glassWidthMm"] for p in spans}))
            self.assertLess(max(p["x1"]-p["x0"] for p in spans)-min(p["x1"]-p["x0"] for p in spans),.05)
            pack = build_quote_materials_list([line], customer="Demo", include_elevations=True)
            self.assertEqual([], pack["glassPanes"])
            self.assertIn("Dimensioned quote design", render_workshop_export(pack))

    def test_factory_pane_square_foot_each_and_item_total(self):
        from io import BytesIO
        from pypdf import PdfReader
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes

        line = dict(opening(8), designCost={"geometryVerified":True, "glass":{"name":"Safety glass",
                     "panes":[{"widthMm":609.6,"heightMm":304.8},{"widthMm":304.8,"heightMm":304.8}]}})
        pdf = build_factory_pdf_bytes(dict(lines=[line],customer="Demo"))
        content = " ".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
        for value in ("2.000 sq ft/pc", "4.000 sq ft", "Glass total for this item: 6.000 sq ft"):
            self.assertIn(value, content)
        line.update(product="minimul",sectionSeries="minimul")
        line["designCost"]["geometryVerified"] = False
        pdf = build_factory_pdf_bytes(dict(lines=[line],customer="Demo"))
        content = " ".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
        self.assertIn("HOLD - MINIMUL glass cut sizes are not verified", content)
        self.assertNotIn("sq ft/pc", content)

    def test_materials_http_and_customer_pdf(self):
        from fastapi.testclient import TestClient
        from WEOS.api import server

        line = opening(1)
        client = TestClient(server.app)
        m = client.post("/api/quote/materials-list", json={"lines":[line]})
        self.assertEqual(m.status_code, 200, m.text[:120])
        self.assertIn("W1",m.text)
        self.assertIn("Dimensioned quote design",m.text)
        self.assertIn("Sq ft / piece",m.text)
        doc = {"projectId":"test-workshop", "companyGst":"36ABCDE1234F1Z9",
               "quotationId":"TEST-WORKSHOP", "customer":"Demo", "version":1,"status":"approved","lines":[line]}
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=doc["companyGst"]), \
                patch("WEOS.api.server.load_project", side_effect=lambda _: deepcopy(doc)), \
                patch("WEOS.api.server.save_project"), \
                patch("WEOS.factory.quote_share.ensure_project_share_token", return_value="synthetic"):
            pdf = client.post("/api/projects/test-workshop/customer-pdf",
                              headers={"X-WEOS-Session":"synthetic"},
                              json={"lines":[line],"persist":False})
            workshop = client.get("/api/projects/test-workshop/workshop/cuts",
                                  headers={"X-WEOS-Session":"synthetic"},
                                  params={"quoteId":"TEST-WORKSHOP","version":1})
            self.assertEqual(200, workshop.status_code, workshop.text[:150])
            self.assertIn("Dimensioned quote design", workshop.text)
            factory = client.get("/api/projects/test-workshop/factory-pdf",
                                 headers={"X-WEOS-Session":"synthetic"})
            self.assertEqual(200, factory.status_code, factory.text[:150])
            self.assertTrue(factory.content.startswith(b"%PDF"))
        self.assertEqual(pdf.status_code, 200, pdf.text[:150])
        self.assertTrue(pdf.content.startswith(b"%PDF"))
