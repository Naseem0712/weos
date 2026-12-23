"""Regression against the quote pricing endpoint and printable window weights."""
from unittest import TestCase
from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory.design_cost import _window_unit_weight
from WEOS.factory.marqt_pdf import render_marqt_pdf


class WindowQuotePricingTest(TestCase):
    def test_25mm_service_rates_change_actual_cost_and_zero_install_is_honoured(self):
        client = TestClient(app)
        payload = dict(product="25mm_prestige", sectionSeries="25mm_prestige",
                       width=1500, height=1200, qty=2, system="sliding", trackCount=2,
                       glassShutters=2, glass="5mm_clear")
        def price(labour, install):
            response = client.post("/api/quote/live", json={
                **payload, "windowServiceRates":{"labourPerSft":labour, "installationPerSft":install}
            })
            self.assertEqual(response.status_code, 200)
            return response.json()
        supply = price(80, 0)
        installed = price(100, 30)
        area = 1.5 * 1.2 * 10.7639 * 2
        self.assertEqual(supply["designCost"]["installationAmount"], 0)
        self.assertAlmostEqual(installed["cost"]["total"] - supply["cost"]["total"], 50 * area, delta=.03)
        self.assertEqual(supply["designCost"]["windowUnitWeight"], installed["designCost"]["windowUnitWeight"])
        self.assertIsNone(supply["designCost"]["windowUnitWeight"]["hardwareKg"])

    def test_missing_verified_hardware_keeps_known_weight_usable_and_does_not_fake_total(self):
        client = TestClient(app)
        payload = dict(product="25mm_prestige", sectionSeries="25mm_prestige",
                       width=1200, height=1200, system="sliding", trackCount=2,
                       glassShutters=2, glass="5mm_clear")
        def calc(qty):
            response = client.post("/api/quote/live", json={**payload, "qty":qty})
            self.assertEqual(response.status_code, 200)
            return response.json()["designCost"]
        design = calc(1)
        weight = design["windowUnitWeight"]
        self.assertTrue(weight["missingComponents"])
        self.assertIsNone(weight["hardwareKg"])
        self.assertIsNone(weight["totalKg"])
        self.assertGreater(weight["knownAluminiumKg"], 0)
        self.assertAlmostEqual(weight["knownSubtotalKg"], weight["knownAluminiumKg"] + weight["glassKg"], places=2)
        self.assertEqual(calc(3)["windowUnitWeight"], weight)
        import fitz
        pdf = render_marqt_pdf({}, {"customer": "Fixture", "lines": [{**payload, "sellingRate":800, "designCost":design}]})
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            printed = "".join(p.get_text() for p in doc)
            self.assertIn("Unit weight: ≈", printed)
            self.assertIn("(partial estimate)", printed)

    def test_per_unit_mass_uses_cut_panes_and_used_profile_and_not_stock(self):
        panes = [{"widthMm":1000, "heightMm":1000}, {"widthMm":500, "heightMm":1000}]
        cuts = [{"lengthM":2, "weightKgPerM":0.8, "stdM":4.8768}]
        weight = _window_unit_weight(cuts, panes, "5mm_clear", estimated=True,
                                     hardware=[dict(name="Fixture fittings", unit="PC", qty=4, weightKg=.5)])
        self.assertEqual(weight, dict(aluminiumKg=1.6, glassKg=18.75, hardwareKg=2.,
                                      totalKg=22.35, estimatedGeometry=True))
        partial = _window_unit_weight(cuts + [{"lengthM":.8, "weightKgPerM":None}], panes,
                                      "5mm_clear", estimated=True, hardware=[dict(name="Fixture fittings", unit="PC", qty=4, weightKg=.5)])
        self.assertIsNone(partial["totalKg"])
        self.assertEqual(partial["glassKg"], 18.75)
        self.assertEqual(partial["knownSubtotalKg"], 22.35)
        import fitz
        payload = {"customer":"Synthetic fixture", "lines":[{
            "system":"sliding","product":"25mm_prestige","sectionSeries":"25mm_prestige",
            "width":1500,"height":1200,"qty":3,"sellingRate":800,"glass":"5mm_clear",
            "designCost":{"windowUnitWeight":weight}
        }]}
        pdf = render_marqt_pdf({}, payload)
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            self.assertIn("Unit weight: ≈22.35 kg · Total weight: ≈67.05 kg", "".join(p.get_text() for p in doc))

    def test_quote_pdf_print_modes_and_quantity_weight(self):
        import fitz
        import re
        from WEOS.factory.customer_line_view import customer_line_amount

        base = dict(system="sliding", product="25mm_prestige", sectionSeries="25mm_prestige",
                    width=1500, height=1200, sellingRate=800, saleUnit="sqft", glass="5mm_clear")
        line = dict(base, qty=36, windowUnitWeight={"totalKg": 28.27})
        partial = dict(base, qty=10, windowUnitWeight={"knownSubtotalKg": 10.91})
        cancelled = dict(base, qty=500, cancelled=True, windowUnitWeight={"totalKg": 30})
        payload = dict(customer="Synthetic quote", lines=[line, partial, cancelled])

        def print_text(**mode):
            pdf = render_marqt_pdf({}, {**payload, **mode})
            with fitz.open(stream=pdf, filetype="pdf") as doc:
                return "".join(p.get_text() for p in doc)

        rates = print_text()
        units = print_text(pdfPriceDisplay="unit")
        self.assertIn("Rate / sq ft", rates)
        self.assertNotIn("Price / unit", rates)
        self.assertIn("Price / unit", units)
        self.assertNotIn("Rate / sq ft", units)
        self.assertIn(f"{customer_line_amount(line) / 36:,.2f}".replace(",", ""), units.replace(",", ""))
        self.assertEqual(re.search(r"Grand Total\s*[^\n]+", rates).group(0), re.search(r"Grand Total\s*[^\n]+", units).group(0))
        for printed in (rates, units):
            self.assertIn("Unit weight: 28.27 kg · Total weight: 1,017.72 kg", printed)
            self.assertIn("Unit weight: ≥10.91 kg · Total weight: ≥109.10 kg", printed)
            self.assertNotIn("Total weight: 15,000.00 kg", printed)
            self.assertIn("Total weight (unpacked):\n≥1,126.82 kg (known partial)", printed)
            self.assertNotIn("Weight data incomplete", printed)


    def test_weight_caption_requires_valid_qty_and_does_not_round_up_partial(self):
        from WEOS.factory.window_weight import window_weight_caption
        line = {"qty": 2, "windowUnitWeight": {"knownSubtotalKg": 52.066}}
        self.assertEqual(window_weight_caption(line), "Unit weight: ≥52.06 kg · Total weight: ≥104.13 kg")
        estimated = {"qty":2, "windowUnitWeight":{"knownSubtotalKg":52.066, "estimatedGeometry":True}}
        self.assertEqual(window_weight_caption(estimated),
                         "Unit weight: ≈52.07 kg · Total weight: ≈104.13 kg (partial estimate)")
        self.assertEqual(window_weight_caption({**line, "qty": 0}), "")
        self.assertEqual(window_weight_caption({**line, "cancelled": True}), "")
