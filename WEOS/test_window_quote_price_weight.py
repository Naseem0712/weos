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
        self.assertEqual(supply["designCost"]["windowUnitWeight"]["hardwareKg"], 2)

    def test_per_unit_mass_uses_cut_panes_and_used_profile_and_not_stock(self):
        panes = [{"widthMm":1000, "heightMm":1000}, {"widthMm":500, "heightMm":1000}]
        cuts = [{"lengthM":2, "weightKgPerM":0.8, "stdM":4.8768}]
        weight = _window_unit_weight(cuts, panes, "5mm_clear", estimated=True)
        self.assertEqual(weight, dict(aluminiumKg=1.6, glassKg=18.75, hardwareKg=2.,
                                      totalKg=22.35, estimatedGeometry=True))
        partial = _window_unit_weight(cuts + [{"lengthM":.8, "weightKgPerM":None}], panes,
                                      "5mm_clear", estimated=True)
        self.assertIsNone(partial["totalKg"])
        self.assertEqual(partial["glassKg"], 18.75)
        import fitz
        payload = {"customer":"Synthetic fixture", "lines":[{
            "system":"sliding","product":"25mm_prestige","sectionSeries":"25mm_prestige",
            "width":1500,"height":1200,"qty":3,"sellingRate":800,"glass":"5mm_clear",
            "designCost":{"windowUnitWeight":weight}
        }]}
        pdf = render_marqt_pdf({}, payload)
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            self.assertIn("Est. weight per window: 22.35 kg", "".join(p.get_text() for p in doc))
