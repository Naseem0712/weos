"""No live records: verify the negotiated order and unrelated job stay separate."""
from unittest import TestCase, main
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from WEOS.api import server
from WEOS.factory import master_ledger, order_account, quote_share


class MasterBalanceTest(TestCase):
    doc = {
        "companyGst": "CLWTEST", "projectId": "P1", "customer": "First household",
        "customerMobile": "9876543210", "quotationId": "Q1", "status": "approved",
        "lastCalculation": {"commercialBreakdown": {"grandTotal": 227846.70, "gstAmount": 34756.28}},
        "orderTerms": {"approvedAmount": 185000, "includedGst": 0},
    }
    payments = [
        {"id": 1, "projectId": "P1", "quoteId": "Q1", "companyGst": "CLWTEST", "amount": 10000},
        {"id": 2, "projectId": "P2", "quoteId": "Q2", "companyGst": "CLWTEST", "amount": 60000},
    ]
    adjustments = [
        {"quoteId": "Q1", "amount": 5000, "adjustmentKind": "charge", "productType": "Site change", "date": "2026-12-14"},
        {"quoteId": "Q1", "amount": -2000, "adjustmentKind": "deduction", "productType": "Credit", "date": "2026-12-14"},
        {"quoteId": "different-quote", "amount": 50000},
    ]

    def test_same_due_in_master_vendor_and_verified_qr(self):
        req = Request({"type": "http", "scheme": "https", "server": ("cutlist.example", 443),
                       "method": "GET", "path": "/q/dummy", "headers": []})
        with patch.object(order_account, "additions", return_value=self.adjustments), \
             patch("WEOS.factory.ledger_store.list_advances_for_projects", return_value=self.payments[:1]), \
             patch("WEOS.factory.ledger_store.list_advances_for_quote_ids", return_value=[]), \
             patch.object(server, "_require_owned_project", return_value=("CLWTEST", self.doc)), \
             patch.object(server, "_panel_quote", return_value=self.doc), \
             patch.object(server, "_panel_customer", return_value=True), \
             patch.object(quote_share, "build_public_quote_record", return_value={"quoteNumber": "Q1", "status": "approved", "value": {"totalGrand": 227846.70}}):
            master = master_ledger.ledger_from_docs([self.doc], company_gst="CLWTEST")
            exact = server._project_order_account(self.doc, strict_quote=True)
            customer_html = server.public_verified_customer_panel("dummy", req).body.decode()
        self.assertIn("178,000.00", customer_html)
        self.assertEqual(exact["balance"], 178000)
        self.assertEqual(master["totals"]["balance"], exact["balance"])
        self.assertEqual(master["totals"]["approvedAmount"], 185000)
        self.assertEqual(master["totals"]["netAdjustments"], 3000)
        self.assertEqual(master["totals"]["totalAdvances"], 10000)
        self.assertEqual(master["quotes"][0]["projectValue"], 188000)
        self.assertEqual(master["quotes"][0]["originalQuote"], 227846.70)
        self.assertFalse(master_ledger.same_customer(self.doc, {
            **self.doc, "projectId": "P2", "customer": "Second household",
        }))

    def test_old_outside_quote_marked_for_review_instead_of_reassigned(self):
        with patch.object(order_account, "additions", return_value=[]), \
             patch.object(master_ledger, "package_money_for_doc", return_value={"quoteCount": 1}), \
             patch.object(master_ledger, "_advances_for_job", return_value=[]):
            result = master_ledger.ledger_from_docs([self.doc], company_gst="CLWTEST")
        self.assertEqual(result["legacyBalanceReview"], ["P1"])

    def test_advance_write_from_master_uses_the_same_exact_quote_reference(self):
        request = Request({"type": "http", "method": "POST", "path": "/", "headers": []})
        ledger = {"customer": "First household", "quotes": [
            {"kind": "weos", "id": "cart:P1", "projectId": "P1", "quotationId": "Q1"}
        ]}
        with patch("WEOS.factory.company_workspace.require_company_gst", return_value="CLWTEST"), \
             patch.object(master_ledger, "build_master_ledger", return_value={"ledger": ledger}), \
             patch("WEOS.factory.ledger_store.add_advance", return_value={}) as saved:
            server.api_master_advance("P1", server.AdvanceBody(amount=10000, quoteId="cart:P1"), request)
            payload = saved.call_args.args[1]
            self.assertEqual((payload["projectId"], payload["quoteId"], payload["companyGst"]),
                             ("P1", "Q1", "CLWTEST"))

    def test_outside_documents_require_owned_project_before_reads(self):
        request = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
        with patch.object(server, "_require_owned_project", side_effect=HTTPException(404)), \
             patch("WEOS.factory.package_quote.load_package_file") as blob:
            with self.assertRaises(HTTPException):
                server.api_get_package_quote_file("P1", "outside1", request)
            blob.assert_not_called()
        profile = {"packageQuotes": [{"id": "outside1", "attachmentName": "file.pdf",
                                      "attachments": [{"id": "a1"}]}]}
        with patch.object(server, "_require_owned_project", return_value=("CLWTEST", profile)), \
             patch("WEOS.factory.package_quote.load_package_file",
                   return_value=(b"sample", "application/pdf", "file.pdf")):
            response = server.api_get_package_quote_file_id("P1", "outside1", "a1", request)
            self.assertEqual(response.body, b"sample")
            self.assertIn("attachment", response.headers["content-disposition"])
            self.assertEqual(response.headers["cache-control"], "private, no-store")


if __name__ == "__main__":
    main()
