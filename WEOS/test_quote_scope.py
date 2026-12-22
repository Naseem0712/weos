"""Quote identity, archived cart inputs and manufacturing release regressions."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api import server
from WEOS.factory.customer_line_view import customer_line_product_amount
from WEOS.factory.customer_store import customer_quotes
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export
from WEOS.test_workshop_export import opening


class QuoteScopeTest(TestCase):
    def test_named_owners_are_not_joined_by_shared_phone(self):
        data = [
            {"projectId": "A", "customer": "Demo A", "customerMobile": "9876543210"},
            {"projectId": "B", "customer": "Demo B", "customerMobile": "9876543210"},
            {"projectId": "C", "customer": "", "customerMobile": "+91 98765 43210"},
            {"projectId": "D", "customer": "", "customerMobile": ""},
            {"projectId": "E", "customer": "", "customerMobile": "876543210"},
        ]
        with patch("WEOS.factory.project_store.list_projects", return_value=data), \
                patch("WEOS.factory.customer_store._project_versions", return_value=[]), \
                patch("WEOS.factory.customer_store.load_customer_profile", return_value={"phone": "9876543210"}):
            self.assertEqual({q["projectId"] for q in customer_quotes("Demo A")["quotes"]}, {"A", "C"})
            self.assertEqual({q["projectId"] for q in customer_quotes("9876543210")["quotes"]}, {"C"})

    def test_approval_and_rejection_refuse_wrong_customer_quote_and_revision(self):
        gst = "36ABCDE1234F1Z9"
        doc = {"projectId":"A", "customer":"Demo A", "quotationId":"QA-1",
               "companyGst":gst, "updatedAt":"revision-2", "version":2, "lines":[opening(1)]}
        correct = {"expectedCustomer":"Demo A", "expectedQuoteId":"QA-1", "expectedUpdatedAt":"revision-2"}
        client = TestClient(server.app)
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=gst), \
                patch("WEOS.api.server.load_project", side_effect=lambda _: deepcopy(doc)), \
                patch("WEOS.factory.project_store.load_project", side_effect=lambda _: deepcopy(doc)), \
                patch("WEOS.factory.project_store.set_project_status", return_value={"status":"approved"}) as setter, \
                patch("WEOS.factory.design_cost.compute_quote_design_costs", return_value={}):
            for action in ("approve", "reject"):
                for key, value in (("expectedCustomer","Other"),("expectedQuoteId","QB-1"),("expectedUpdatedAt","old")):
                    res = client.post("/api/projects/A/"+action,
                                      headers={"X-WEOS-Session":"demo"}, json={**correct, "confirm":True, key:value})
                    self.assertEqual(res.status_code, 409, res.text)
            setter.assert_not_called()
            res = client.post("/api/projects/A/approve", headers={"X-WEOS-Session":"demo"},
                              json={**correct, "orderTerms":{"approvedAmount":2200,"includedGst":300}})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(setter.call_args.args, ("A", "approved"))
            self.assertEqual(setter.call_args.kwargs["approved_version"], 2)
            self.assertEqual(setter.call_args.kwargs["order_terms"]["approvedAmount"], 2200)

    def test_legacy_calculation_cannot_replace_saved_quote_inputs(self):
        src = dict(opening(1), system="casement", trackCount=4, sectionSeries="saved_series",
                   width=1000, height=1000, sellingRate=1850, options={"casementLayout":{"panels":[[{"type":"fixed"}]]}})
        calculated = dict(src, sellingRate=0, sectionSeries="wrong", trackCount=3, options={})
        result, = server._merge_calc_lines([src], [calculated], customer_pdf=True)
        self.assertEqual(result["trackCount"], 4)
        self.assertEqual(result["options"], src["options"])
        self.assertEqual(result["sectionSeries"], "saved_series")
        self.assertAlmostEqual(customer_line_product_amount(result), 19913.4, delta=1)

    def test_unpriced_and_wrong_tracks_are_exposed_in_job_specific_report(self):
        unsupported_track = dict(opening(1), trackCount=7, sellingRate=0)
        pack = build_quote_materials_list([unsupported_track], customer="Example", project_name="Site",
                                          quote_id="Q-Demo", project_id="P-Demo")
        row, = pack["lines"]
        self.assertFalse([p for p in row["materials"] if p.get("kind") == "profile"])
        self.assertTrue(any("7-track" in message for message in row["costIssues"]))
        html = render_workshop_export(pack)
        for expected in ("Customer: Example", "Project: Site", "Quote: Q-Demo", "Project ID: P-Demo",
                         "No section cuts generated", "No priced product amount", "DO NOT CUT"):
            self.assertIn(expected, html)

    def test_workshop_exports_use_the_exact_approved_saved_quote(self):
        gst = "36ABCDE1234F1Z9"
        doc = {"customer":"Sample Buyer", "name":"Sample site", "companyGst":gst,
               "projectId":"X", "quotationId":"Q-X", "version":3, "status":"approved",
               "lines":[dict(opening(1), trackCount=7, sellingRate=0)]}
        client = TestClient(server.app)
        headers = {"X-WEOS-Session":"demo"}
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=gst), \
                patch("WEOS.api.server.load_project", side_effect=lambda _: deepcopy(doc)), \
                patch("WEOS.api.server.save_project") as save:
            base = "/api/projects/X/workshop/"
            # The supplier is given only the customer, date and verified material
            # list, not internal quote metadata or workshop cuts. The factory
            # copy retains exact order identity/version. Neither is allowed to
            # expose a different quote or accept an unapproved version.
            for part in ("order", "cuts"):
                report = client.get(base+part+"?quoteId=Q-X&version=3", headers=headers)
                self.assertEqual(report.status_code, 200, report.text)
                if part == "order":
                    self.assertIn("Supplier Order List", report.text)
                    self.assertIn("Sample Buyer", report.text)
                    self.assertIn("Print date (IST)", report.text)
                    self.assertIn("HOLD: Do not order", report.text)
                    self.assertNotIn("Q-X", report.text)
                    self.assertNotIn("Version: 3", report.text)
                    self.assertNotIn("id='cuts'", report.text)
                else:
                    self.assertIn("Quote: Q-X", report.text)
                    self.assertIn("Version: 3", report.text)
                    self.assertIn("DO NOT CUT", report.text)
                    self.assertNotIn("id='order'", report.text)
                self.assertIn("Print / Save as PDF", report.text)
                self.assertEqual(report.headers["cache-control"], "private, no-store")
                self.assertEqual(client.get(base+part+"?quoteId=OTHER", headers=headers).status_code, 409)
                self.assertEqual(client.get(base+part+"?version=2", headers=headers).status_code, 409)
            self.assertEqual(client.get(base+"cuts?quoteId=OTHER", headers=headers).status_code, 409)
            self.assertEqual(client.get(base+"cuts?version=2", headers=headers).status_code, 409)
            self.assertEqual(client.get(base+"cuts").status_code, 401)
            doc["status"] = "draft"
            self.assertEqual(client.get(base+"cuts", headers=headers).status_code, 409)
            doc["status"] = "approved"
            doc["companyGst"] = "27ABCDE1234F1Z9"
            self.assertEqual(client.get(base+"cuts", headers=headers).status_code, 404)
            save.assert_not_called()
