"""Customer PDF uses the designer's actual fit and commercial sale unit."""
from unittest import TestCase

from WEOS.factory.pdf_engine import build_customer_pdf_bytes
from WEOS.factory.project_engine import calculate_line


class FabricatedQuotePDFTest(TestCase):
    def test_custom_grill_per_kg_pdf_uses_exact_pieces_and_hides_supplier_cost(self):
        import fitz
        cfg = dict(
            bayType="fixed_grill", fillType="grill", widthMm=477, heightMm=477,
            frameSectionId="ms_shs_75x75_3_0", louverSpacingMode="custom_members", msRatePerKg=150,
            qty=2, saleUnit="kg", sellingRate=250, commercialPricing=True, coatingRate=73117.49,
            customMembers=[
                dict(sectionId="ms_shs_25x25_2_0", axis="vertical", offsetMm=70, startMm=0, endMm=225),
                dict(sectionId="ms_shs_25x25_2_0", axis="horizontal", offsetMm=70, startMm=95, endMm=260.25),
            ],
        )
        line = {"product":"gates_privacy","productType":"gate","width":477,"height":477,
                "qty":2,"saleUnit":"kg","sellingRate":250,"commercialPricing":True,"options":{"gate":cfg}}
        calc = calculate_line(line)
        self.assertTrue(calc["gate"]["patternFits"])
        self.assertEqual(calc["saleUnit"], "kg")
        self.assertAlmostEqual(calc["commercialTotal"], calc["commercial"]["billableQty"]*250, places=2)
        pdf = build_customer_pdf_bytes({"quotationId":"CUSTOM-GATE-TEST","pdfPriceDisplay":"unit","lines":[calc]})
        with fitz.open(stream=pdf,filetype="pdf") as document:
            text = "\n".join(p.get_text() for p in document)
        for txt in ("Rate / kg", "Custom spacing", "225 mm", "165.25 mm", "MATERIAL WEIGHT"):
            self.assertIn(txt,text)
        self.assertNotIn("ACTUAL CLEAR GAPS", text)
        self.assertNotIn("73,117.49", text)
        self.assertNotIn("20% allowance", text)
