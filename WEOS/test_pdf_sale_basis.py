from io import BytesIO
from unittest import TestCase

from pypdf import PdfReader

from WEOS.factory.pdf_sale_basis import pdf_billable, pdf_unit


class PdfSaleBasisTest(TestCase):
    def test_quantities_and_partial_weight(self):
        geom = dict(width=1000, height=2000, qty=3)
        partial = {"windowUnitWeight": {"knownSubtotalKg": 19.2}}
        self.assertEqual(pdf_billable(partial, "kg", **geom), 0)
        self.assertEqual(pdf_billable({"windowUnitWeight": {"totalKg": 25}}, "kg", **geom), 75)
        self.assertEqual(pdf_billable({}, "opening", **geom), 3)
        self.assertEqual(pdf_billable({}, pdf_unit("sqmt"), **geom), 6)
        self.assertEqual(pdf_billable({}, "rmt", **geom), 18)

    def test_customer_pdf_converts_each_line_without_touching_totals_or_saved_inputs(self):
        from WEOS.api.server import _render_project_pdf
        line = dict(product="29mm_premium", sectionSeries="29mm_premium", width=1000,
                    height=2000, qty=2, serial="W1", lineId="test-w1", system="sliding",
                    trackCount=2, glassShutters=2, glass="8mm_toughened",
                    saleUnit="opening", sellingRate=10000.125)
        doc = {"customer":"Test buyer", "lines":[line], "quotationId":"TEST-PDF"}
        def get_text(doc):
            pdf = _render_project_pdf(doc, "draft", "customer", read_only=True)
            return "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf.body)).pages)
        baseline = get_text(doc)
        revised = get_text(dict(doc, pdfLineUnits={"test-w1":"sqm"}))
        self.assertIn("Rate / unit", baseline)
        self.assertIn("Rate / sq m", revised)
        self.assertIn("5,000.06", revised)
        for total in ("20,000.25", "3,600.04", "23,600.28"):
            self.assertIn(total, baseline)
            self.assertIn(total, revised)
        charged = dict(line, addons=[
            {"id":"svc-transport","name":"Transport","qty":1,"rate":1000},
            {"id":"svc-packing","name":"Packing","qty":4,"rate":50,"note":"Rate × quantity"},
        ])
        with_charges = get_text(dict(doc, lines=[charged], pdfLineUnits={"test-w1":"sqm"}))
        self.assertIn("+ Transport:", with_charges)
        self.assertIn("+ Packing:", with_charges)
        self.assertIn("4 × ₹ 50.00 = ₹ 200.00", with_charges)
        self.assertIn("₹ 1,200.00", with_charges)
        self.assertIn("5,000.06", with_charges)
        self.assertIn("₹ 25,016.28", with_charges)
        self.assertEqual(line["saleUnit"], "opening")
        self.assertEqual(line["sellingRate"], 10000.125)
