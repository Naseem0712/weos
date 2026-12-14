"""Use dummy records to check attribution of advances and shared numbers."""
import unittest
import io
from unittest.mock import patch

from WEOS.factory import company_index, master_ledger


class MasterProjectAccountsTest(unittest.TestCase):
    def test_same_mobile_does_not_merge_distinct_billing_parties(self):
        left = {"projectId": "P1", "customer": "First house", "customerMobile": "98765 43210"}
        other = {"projectId": "P2", "customer": "Second house", "customerMobile": "+91 98765 43210"}
        same = {**other, "customer": " FIRST HOUSE "}
        self.assertFalse(master_ledger.same_customer(left, other))
        self.assertTrue(master_ledger.same_customer(left, same))
        self.assertFalse(master_ledger.same_customer(
            {**left, "customerMobile": ""}, {**same, "customerMobile": ""}))

    def test_advance_uses_exact_project_and_workspace(self):
        rows = [
            {"id": 1, "projectId": "P1", "quoteId": "any", "companyGst": "G1"},
            {"id": 2, "projectId": "P2", "quoteId": "any", "companyGst": "G1"},
            {"id": 3, "projectId": "", "quoteId": "any", "companyGst": "G1"},
            {"id": 4, "projectId": "P1", "quoteId": "cart:P1", "companyGst": "G2"},
            {"id": 5, "projectId": "", "quoteId": "cart:P1", "companyGst": "G1"},
            {"id": 6, "projectId": "", "quoteId": "cart:P1"},
        ]
        with patch("WEOS.factory.ledger_store.list_advances_for_projects", return_value=rows), \
             patch("WEOS.factory.ledger_store.list_advances_for_quote_ids", return_value=rows) as lookup:
            found = master_ledger._advances_for_job(["P1"], [
                {"projectId": "P1", "id": "cart:P1"}, {"projectId": "P1", "id": "old-package"}
            ], company_gst="G1")
        self.assertEqual([r["id"] for r in found], [1, 5])
        self.assertNotIn("old-package", lookup.call_args.args[0])

    def test_phone_lookup_supports_spaces_country_prefix_and_archive(self):
        rows = [
            {"projectId": "P1", "companyGst": "G1", "customerMobile": "+91 98765 43210", "status": "archived"},
            {"projectId": "P2", "companyGst": "G1", "customerMobile": "9876543210"},
            {"projectId": "P3", "companyGst": "G2", "customerMobile": "9876543210"},
            {"projectId": "P4", "companyGst": "G1", "customerMobile": "1239876543210"},
        ]
        with patch.object(company_index, "_ensure", return_value={"projects": rows}):
            found = company_index.query_projects("G1", mobile="9876543210", include_archived=True)
        self.assertEqual({r["projectId"] for r in found["items"]}, {"P1", "P2"})

    def test_save_title_allows_one_letter_but_not_default(self):
        from fastapi import HTTPException
        from WEOS.api.server import _named_quote_title

        self.assertEqual(_named_quote_title(" A "), "A")
        for val in ("", "   ", "CutList Project", "WEOS Project", "Untitled Project"):
            with self.subTest(val=val), self.assertRaises(HTTPException):
                _named_quote_title(val)

    def test_pdf_keeps_client_and_architect_separate(self):
        from pypdf import PdfReader
        from WEOS.factory.marqt_pdf import render_marqt_pdf
        from WEOS.factory.approved_quote_guard import ApprovedQuoteConflict, enforce_write

        doc = {"name": "Villa 1", "customer": "Direct Client", "architectContact": "Architect One"}
        preview = render_marqt_pdf({}, {**doc, "lines": []})
        cover = PdfReader(io.BytesIO(preview)).pages[0].extract_text()
        self.assertIn("DIRECT CLIENT", cover)
        self.assertIn("Architect / Contact person (CC): Architect One", cover)
        self.assertIn("Villa 1", cover)
        signed = {**doc, "status": "approved"}
        with self.assertRaises(ApprovedQuoteConflict):
            enforce_write(signed, {**signed, "architectContact": "Another Contact"})


if __name__ == "__main__":
    unittest.main()
