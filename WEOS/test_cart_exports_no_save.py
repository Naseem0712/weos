"""Draft and saved-cart exports must never create, save or publish a quote."""
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api import server


class CartExportsNoSaveTest(TestCase):
    gst = "36ABCDE1234F1Z9"
    headers = {"X-WEOS-Session": "synthetic-cart-session"}
    line = {
        "product": "29mm_sliding", "width": 1500, "height": 1200, "qty": 1,
        "sellingRate": 900, "locationName": "Study window", "glass": "6mm_toughened",
    }

    def test_draft_cart_exports_real_pdf_and_materials_without_project_or_share(self):
        draft = {"customer": "Synthetic customer", "name": "Synthetic study", "lines": [self.line],
                 "persist": True, "companyGst": "17ZZZZZ1234Z1Z1"}
        client = TestClient(server.app)
        self.assertEqual(client.post("/api/quote/cart-pdf/customer", json=draft).status_code, 401)
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=self.gst),                 patch.object(server, "load_project", side_effect=AssertionError("unexpected project read")) as load,                 patch.object(server, "save_project", side_effect=AssertionError("unexpected project write")) as save,                 patch("WEOS.factory.quote_share.ensure_project_share_token",
                      side_effect=AssertionError("unexpected publication")) as publish,                 patch("WEOS.factory.project_engine.new_quotation_id",
                      side_effect=AssertionError("unexpected quote number allocation")) as allocate,                 patch("WEOS.factory.pdf_qr.qr_png", side_effect=AssertionError("draft QR")) as qr:
            for kind in ("customer", "factory"):
                with self.subTest(kind=kind):
                    result = client.post("/api/quote/cart-pdf/" + kind, json=draft, headers=self.headers)
                    self.assertEqual(result.status_code, 200)
                    self.assertEqual(result.headers["content-type"], "application/pdf")
                    self.assertIn("no-store", result.headers["cache-control"])
                    self.assertTrue(result.content.startswith(b"%PDF"))
                    self.assertGreater(len(result.content), 1200)
            materials = client.post("/api/quote/materials-list", json={
                "customer": draft["customer"], "projectName": draft["name"], "lines": [self.line],
            }, headers=self.headers)
            self.assertEqual(materials.status_code, 200)
            self.assertIn("Study window", materials.text)
            self.assertIn("Purchase estimate", materials.text)
            for forbidden in (load, save, publish, allocate, qr):
                forbidden.assert_not_called()

    def test_saved_reference_owned_by_session_and_not_updated(self):
        token = "ABCDEFGHIJKLMNOPQRSTUVWX"
        project = {"companyGst": self.gst, "projectId": "fixture-saved", "shareToken": token,
                   "quotationId": "FIX-201", "customer": "Saved buyer", "updatedAt": "rev-1", "lines": [self.line]}
        body = {"sourceProjectId": "fixture-saved", "sourceProjectRevision": "rev-1", "quotationId": "fake",
                "customer": "Wrong buyer", "lines": [dict(self.line, qty=20)], "persist": True}
        client = TestClient(server.app)
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=self.gst), \
             patch.object(server, "load_project", return_value=project), \
             patch.object(server, "save_project") as save, \
             patch("WEOS.factory.quote_share.ensure_project_share_token") as mint, \
             patch("WEOS.factory.quote_share.find_project_by_share_token", return_value=project) as lookup, \
             patch.object(server, "build_customer_pdf_bytes", return_value=b"%PDF-fixture") as pdf:
            reply = client.post("/api/quote/cart-pdf/customer", json={**body, "lines": []}, headers=self.headers)
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.headers["X-Quote-Scan-Status"], "ready")
            payload = pdf.call_args.args[0]
            self.assertEqual(payload["quotationId"], "FIX-201")
            self.assertEqual(payload["shareToken"], token)
            self.assertEqual(payload["customer"], "Saved buyer")
            self.assertEqual(payload["lines"][0]["qty"], 1)
            self.assertFalse(payload["unpublishedQuote"])
            lookup.reset_mock()
            omitted = client.post("/api/quote/cart-pdf/customer", json={**body, "includeQuoteQr": False},
                                  headers=self.headers)
            self.assertEqual(omitted.headers["X-Quote-Scan-Status"], "omitted")
            self.assertTrue(pdf.call_args.args[0]["unpublishedQuote"])
            self.assertEqual(pdf.call_args.args[0]["quotationId"], "FIX-201")
            lookup.assert_not_called()
            save.assert_not_called()
            mint.assert_not_called()
            self.assertEqual(client.post("/api/quote/cart-pdf/customer", json=dict(body, sourceProjectRevision="old"),
                                         headers=self.headers).status_code, 409)
            lookup.return_value = None
            reply = client.post("/api/quote/cart-pdf/customer", json={**body, "lines": []}, headers=self.headers)
            self.assertEqual(reply.headers["X-Quote-Scan-Status"], "qr-unavailable")
            self.assertTrue(pdf.call_args.args[0]["unpublishedQuote"])
            project["companyGst"] = "27ABCDE1234F1Z9"
            self.assertEqual(client.post("/api/quote/cart-pdf/customer", json=body,
                                         headers=self.headers).status_code, 404)

    def test_customer_pdf_rate_choice_changes_display_only(self):
        import fitz

        def extract(response):
            self.assertEqual(response.status_code, 200, response.text if response.status_code != 200 else "")
            with fitz.open(stream=response.content, filetype="pdf") as doc:
                return "\n".join(p.get_text() for p in doc)

        draft = {"customer": "Synthetic customer", "lines": [{**self.line, "qty": 3}]}
        client = TestClient(server.app)
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=self.gst), \
             patch.object(server, "save_project", side_effect=AssertionError("unexpected project write")) as save:
            original = extract(client.post("/api/quote/cart-pdf/customer", json=draft, headers=self.headers))
            by_unit = extract(client.post("/api/quote/cart-pdf/customer",
                                          json={**draft, "pdfPriceDisplay": "unit"}, headers=self.headers))
            self.assertIn("Rate / sq ft", original)
            self.assertNotIn("Rate / sq ft", by_unit)
            self.assertIn("Price / unit", by_unit)
            self.assertIn("Unit weight:", by_unit)
            self.assertIn("Total weight (unpacked)", by_unit)
            self.assertEqual(original.split("Grand Total", 1)[1], by_unit.split("Grand Total", 1)[1])
            save.assert_not_called()
