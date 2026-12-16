"""Iron work can be sold uncoated without losing its calculated metal weight."""
from io import BytesIO
from unittest import TestCase

from pypdf import PdfReader

from WEOS.api.server import api_gate_quote, api_gate_drawing_pdf
from WEOS.factory.pdf_engine import build_customer_pdf_bytes
from WEOS.factory.powder_finishes import palette
from WEOS.factory.project_engine import calculate_line


class IronworkCoatingWeightTest(TestCase):
    section = "ms_shs_75x75_3_0"
    finish = palette()[0]["id"] + "__t1"

    def cfg(self, **kwargs):
        return dict(widthMm=3000, heightMm=2250, qty=2, foldLeft=1, foldRight=1,
                    frameSectionId=self.section, leafFrameSectionId=self.section, louverSpacingMode="fixed_gap",
                    msRatePerKg=150, sellingRate=250, finish=self.finish, coatingRate=25,
                    **kwargs)

    def test_no_coating_is_not_a_missing_rate_and_sale_unit_does_not_change_weight(self):
        for shape in ("sliding_gate", "sliding_swing_gate", "folding_privacy", "folding_door",
                      "swing_gate", "fixed_grill", "fixed_louvers"):
            cfg = self.cfg(bayType=shape)
            coated = api_gate_quote(cfg)["quote"]
            self.assertGreater(coated["coating"]["amount"], 0)
            for unit in ("kg", "opening", "sqft"):
                with self.subTest(shape=shape, unit=unit):
                    result = api_gate_quote({**cfg, "coatingMode": "none", "saleUnit": unit})
                    q = result["quote"]
                    self.assertEqual(q["coating"]["finish"], "none")
                    self.assertEqual(q["coating"]["rate"], 0)
                    self.assertEqual(q["coating"]["amount"], 0)
                    self.assertAlmostEqual(q["cost"]["total"], coated["cost"]["total"] - coated["coating"]["amount"], places=2)
                    self.assertEqual(q["weight"], coated["weight"])
                    self.assertGreater(q["weight"]["unitKg"], 0)
                    self.assertNotIn("coating rate missing", q["incomplete"])
                    self.assertIsNotNone(q["commercial"]["sellingAmount"])
                    self.assertNotIn("data-powder-coat", result["svg"])

    def test_zero_rate_keeps_finish_without_charging_and_qty_counts_current_line(self):
        cfg = self.cfg(bayType="fixed_grill")
        q = api_gate_quote({**cfg, "coatingRate": 0, "powderRate": 25})["quote"]
        self.assertTrue(q["coating"]["enabled"])
        self.assertEqual(q["cost"]["coating"], 0)
        result = calculate_line({"product":"gates_privacy", "productType":"gate", "qty":3, "width":3000,
                                 "height":2250, "options":{"gate":cfg}})
        self.assertEqual(result["gate"]["qty"], 3)
        self.assertAlmostEqual(result["gate"]["weight"]["totalKg"],
                               q["weight"]["totalKg"] / 2 * 3, places=2)

    def test_pdf_prints_coat_once_and_keeps_weight_for_uncoated(self):
        cfg = self.cfg(bayType="fixed_grill")
        def pdf_text(printed):
            return "\n".join(page.extract_text() for page in PdfReader(BytesIO(printed)).pages)
        def quote(config):
            line = calculate_line({"product":"gates_privacy", "productType":"gate", "qty":2, "width":3000,
                                   "height":2250, "colour": self.finish, "options":{"gate":config}})
            return pdf_text(build_customer_pdf_bytes({"quotationId":"TEST", "lines":[line]}))
        coated = quote(cfg)
        self.assertEqual(coated.count("COATING INCLUDED:"), 1)
        self.assertEqual(coated.count("Texture Matt"), 1)
        self.assertNotIn("FINISH:", coated)
        uncoated = {**cfg, "finish":"none"}
        printed = quote(uncoated)
        self.assertIn("UNIT WEIGHT:", printed)
        self.assertIn("kg total", printed)
        self.assertNotIn("COATING INCLUDED", printed)
        self.assertNotIn("Texture Matt", printed)
        drawing = pdf_text(api_gate_drawing_pdf(uncoated).body)
        self.assertIn("Calculated metal weight:", drawing)
        self.assertNotIn("Finish:", drawing)
