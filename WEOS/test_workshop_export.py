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

    def test_materials_http_and_customer_pdf(self):
        from fastapi.testclient import TestClient
        from WEOS.api import server

        line = opening(1)
        client = TestClient(server.app)
        m = client.post("/api/quote/materials-list", json={"lines":[line]})
        self.assertEqual(m.status_code, 200, m.text[:120])
        self.assertIn("W1",m.text)
        doc = {"projectId":"test-workshop", "companyGst":"36ABCDE1234F1Z9",
               "quotationId":"TEST-WORKSHOP", "customer":"Demo", "version":1,"lines":[line]}
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=doc["companyGst"]), \
                patch("WEOS.api.server.load_project", side_effect=lambda _: deepcopy(doc)), \
                patch("WEOS.api.server.save_project"), \
                patch("WEOS.factory.quote_share.ensure_project_share_token", return_value="synthetic"):
            pdf = client.post("/api/projects/test-workshop/customer-pdf",
                              headers={"X-WEOS-Session":"synthetic"},
                              json={"lines":[line],"persist":False})
        self.assertEqual(pdf.status_code, 200, pdf.text[:150])
        self.assertTrue(pdf.content.startswith(b"%PDF"))
