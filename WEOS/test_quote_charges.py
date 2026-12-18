from io import BytesIO
from unittest import TestCase

from pypdf import PdfReader
from WEOS.factory.quote_charges import normalize_quote_charges
from WEOS.factory.quote_commercial import quote_commercial_breakdown
from WEOS.factory.project_store import live_quote_money
from WEOS.factory.approved_quote_guard import enforce_write, ApprovedQuoteConflict


class QuoteChargesTest(TestCase):
    def test_quote_totals_saved_account_and_pdf(self):
        from WEOS.api.server import _render_project_pdf
        a = dict(product="29mm_premium", sectionSeries="29mm_premium", width=1000, height=2000,
                 qty=2, lineId="test-w1", system="sliding", trackCount=2, glassShutters=2,
                 glass="8mm_toughened", saleUnit="opening", sellingRate=10000)
        b = dict(a, qty=3, lineId="test-w2", sellingRate=5000)
        charges = {
            "transport":{"mode":"flat", "rate":1000, "qty":88, "amount":999999},
            "packing":{"mode":"rate", "qty":4, "rate":50},
        }
        doc = dict(customer="Test buyer", lines=[a,b], quoteCharges=charges)
        breakdown = quote_commercial_breakdown(doc["lines"], quote_charges=charges)
        self.assertEqual(breakdown["beforeGst"], 36200)
        self.assertEqual(breakdown["gstAmount"], 6516)
        self.assertEqual(breakdown["grandTotal"], 42716)
        self.assertEqual(live_quote_money(doc)["totalGrand"], 42716)
        doc["pdfLineUnits"] = {"test-w1":"sqm", "test-w2":"rft"}
        result = _render_project_pdf(doc,"draft","customer",read_only=True)
        text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(result.body)).pages)
        self.assertEqual(text.count("Transport:"),1)
        self.assertEqual(text.count("Packing ("),1)
        self.assertIn("200.00", text)
        self.assertIn("1,000.00",text)
        self.assertIn("42,716.00",text)
        self.assertNotIn("+ Transport",text)
        self.assertNotIn("+ Packing",text)
        # Frozen approval content may not be edited via the ordinary save path.
        approved = dict(doc,status="approved")
        with self.assertRaises(ApprovedQuoteConflict):
            enforce_write(approved,dict(approved,quoteCharges={}))
        self.assertEqual(normalize_quote_charges({"packing":{"rate":float("inf")}}), {})
