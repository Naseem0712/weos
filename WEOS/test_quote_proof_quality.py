"""Regression checks for quote audit corrections; synthetic data only."""
from io import BytesIO
import unittest

from pypdf import PdfReader

from WEOS.factory.customer_pdf_specs import _window_note_conflicts
from WEOS.factory.marqt_pdf import _bank_details_for_print
from WEOS.factory.pdf_engine import build_customer_pdf_bytes
from WEOS.factory.window_weight import project_known_weight


class QuoteProofTest(unittest.TestCase):
    def test_mixed_known_weight_and_qty(self):
        lines = [
            {"product":"29mm_sliding","system":"sliding","qty":2,"windowUnitWeight":{"totalKg":50}},
            {"product":"gates_privacy","productType":"gate","qty":3,
             "gate":{"qty":2,"weight":{"totalKg":60}}},
            {"product":"railing","productType":"railing","qty":1},
            {"product":"29mm_sliding","system":"sliding","qty":1,"cancelled":True,"windowUnitWeight":{"totalKg":299}},
        ]
        result = project_known_weight(lines)
        self.assertEqual(result["knownKg"],190)
        self.assertEqual(result["incompleteQty"],4)

    def test_note_conflicts_only_against_explicit_spec_rows(self):
        specs = [("GLASS","6 mm Toughened"),("TRACK COUNT","3.0")]
        self.assertTrue(_window_note_conflicts("2 Track Sliding Windows, 12MM Glass With Exterior Grade finish",specs))
        self.assertFalse(_window_note_conflicts("Coordinate 12 mm fixing hole and glass delivery with architect",specs))
        self.assertFalse(_window_note_conflicts("6 mm glass as discussed",specs))

    def test_wrong_ifsc_is_replaced_with_warning_not_guess(self):
        self.assertIn("Verify with the company before payment",_bank_details_for_print("Bank: Sample\nIFSC: ABCD1234"))
        self.assertEqual(_bank_details_for_print("IFSC: ABCD0123456"),"IFSC: ABCD0123456")

    def test_pdf_keeps_weight_tax_and_grand_total_together(self):
        line = {"product":"29mm_sliding","system":"sliding","width":1500,"height":1200,"qty":1,
                "selling":{"sellingRate":900,"sellingAmount":10500},"windowUnitWeight":{"totalKg":12}}
        pdf = build_customer_pdf_bytes({"quotationId":"SYNTHETIC", "lines":[dict(line) for _ in range(14)]})
        pages = [p.extract_text() or "" for p in PdfReader(BytesIO(pdf)).pages]
        total = next(p for p in pages if "Grand Total" in p)
        self.assertIn("TOTALS",total)
        self.assertIn("GST",total)
        self.assertIn("Total weight (unpacked)",total)
