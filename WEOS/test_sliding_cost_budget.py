from unittest import TestCase

from WEOS.api.server import LivePriceRequest, api_quote_live


class SlidingBudgetTests(TestCase):
    def test_live_costs_show_known_components_without_creating_verified_sell(self):
        for series in ("35mm_gulf", "35mm_prestige", "40mm_prestige"):
            with self.subTest(series=series):
                result = api_quote_live(LivePriceRequest(
                    product=series, sectionSeries=series, system="sliding",
                    width=1828.8, height=1219.2, qty=2, glass="6mm_toughened",
                    trackCount=2, glassShutters=2, lookupSavedRate=False, sellingRate=1250,
                ))
                design, cost = result["designCost"], result["cost"]
                self.assertNotIn("Glass reducer", design.get("missingMaterialRates", []))
                if series == "40mm_prestige":
                    # An absent (inapplicable) reducer cannot block the estimate.
                    self.assertTrue(design["costComplete"])
                    self.assertFalse(design["geometryVerified"])
                    continue
                self.assertTrue(design["blockedFinalCost"])
                self.assertFalse(design["costComplete"])
                self.assertGreater(cost["budgetEstimateTotal"], 0)
                self.assertAlmostEqual(cost["budgetEstimateTotal"], cost["budgetEstimatePerWindow"] * 2, delta=.02)
                self.assertFalse(result.get("selling"))
                if series == "35mm_gulf":
                    self.assertTrue(design["geometryVerified"])
                    self.assertIn("bottom rail run length", " ".join(design["costIssues"]))
                    self.assertNotIn("Glass reducer", design.get("missingMaterialRates", []))
                else:
                    self.assertIn("S35 cut geometry is not configured.", design["costIssues"])
                    self.assertIn("pending", cost["budgetBasis"])
