"""Customer PDF uses the designer's actual fit and commercial sale unit."""
from unittest import TestCase

from WEOS.factory.pdf_engine import build_customer_pdf_bytes
from WEOS.factory.project_engine import calculate_line


class FabricatedQuotePDFTest(TestCase):
    def test_custom_grill_per_kg_pdf_shows_sections_not_workshop_cuts(self):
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
        for txt in ("Rate / kg", "Custom spacing", "OUTER FRAME", "INNER INFILL", "MATERIAL WEIGHT", "Billable kg", "2 pc"):
            self.assertIn(txt,text)
        self.assertNotIn("ACTUAL CLEAR GAPS", text)
        self.assertNotIn("225 mm cut", text)
        self.assertNotIn("165.25 mm cut", text)
        self.assertIn("25x25", text.replace("×", "x"))
        self.assertNotIn("73,117.49", text)
        self.assertNotIn("20% allowance", text)

    def test_sliding_gate_quote_separates_customer_specs_and_fixing_detail(self):
        from io import BytesIO
        from pypdf import PdfReader
        for unit, label in (("opening", "unit"), ("sqft", "sq ft"), ("kg", "kg")):
            cfg = dict(bayType="sliding_gate", widthMm=3962, heightMm=2438, qty=2,
                       louverSpacingMode="fixed_gap", msRatePerKg=150, finishLabel="SDA53N Champagne",
                       msBrand="Tata Steel", primerType="red_oxide", quoteScope="supply_only",
                       coatingIncluded=True, trackChannelSectionId="ms_c_channel_38x100x5_5_0")
            line = calculate_line(dict(product="gates_privacy", productType="gate",
                                       width=3962, height=2438, qty=2, saleUnit=unit, sellingRate=250,
                                       commercialPricing=True, options={"gate": cfg}))
            pdf = build_customer_pdf_bytes({"quotationId": "QUOTE-TEST", "lines": [line]})
            text = " ".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
            for fragment in (f"Rate / {label}", "2 pc", "Track fixing section", "20 mm floor stone",
                             "C-channel 100 × 38 mm", "12 × 12 in", "Tata Steel", "Red oxide",
                             "Installation not included", "SDA53N Champagne", "UNIT WEIGHT", "AREA"):
                self.assertIn(fragment, text)
            self.assertNotIn(" mm cut", text)
            self.assertTrue(line["gate"]["cuts"])  # workshop data still exists
