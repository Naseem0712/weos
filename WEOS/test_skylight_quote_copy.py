from io import BytesIO
from unittest import TestCase

from pypdf import PdfReader

from WEOS.factory.gate_engine import compute_gate
from WEOS.factory.marqt_pdf import render_marqt_pdf
from WEOS.test_iron_skylight_release import CFG


class SkylightQuoteCopyTests(TestCase):
    def test_named_skylight_quote_keeps_price_and_specs(self):
        quote = compute_gate(CFG)
        quote["skylight"]["designName"] = "Custom Terrace Skylight"
        line = dict(product="gates_privacy", system="gate", width=3048, height=3048, qty=2,
                    sellingRate=750, gate=quote, locationName="Older fallback",
                    options={"gate": CFG, "gateQuote": quote})
        data = render_marqt_pdf({}, {"customer": "Example Customer", "lines": [line]})
        pages = [" ".join((p.extract_text() or "").split()) for p in PdfReader(BytesIO(data)).pages]
        all_text = " ".join(pages)
        for label in ("Custom Terrace Skylight", "75 face × 75 depth mm, 3 mm wall",
                      "50 face × 50 depth mm, 2 mm wall", "Saint-Gobain",
                      "100.00 sq ft / pc", "₹ 750.00", "₹ 1,50,000.00", "811.95 kg"):
            self.assertIn(label, all_text)
        for label in ("our windows and doors", "Pergola / skylight glazing", "Older fallback",
                      "GLASS THICKNESS:", "OUTER FRAME:", "GLASS OVERHANG:", "MATERIAL WEIGHT:"):
            self.assertNotIn(label, all_text)
        self.assertEqual(sum("DESIGN W1" in page for page in pages), 1)
        for page in pages:
            if "TOTALS" in page and "W1" not in page:
                self.assertNotIn(" DESIGN ", page)
