from unittest import TestCase

from WEOS.api.server import LivePriceRequest, api_quote_live


class SlidingBudgetTests(TestCase):
    def test_workshop_checks_do_not_block_commercial_estimate(self):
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
                self.assertFalse(design.get("blockedFinalCost", False))
                self.assertFalse(design["costComplete"])
                self.assertTrue(design["commercialEstimateOnly"])
                self.assertGreater(cost["total"], 0)
                self.assertAlmostEqual(cost["total"], cost["perWindowCost"] * 2, delta=.02)
                self.assertGreater(result["selling"]["sellingAmount"], 0)
                self.assertTrue(result["margin"]["costEstimateOnly"])
                if series == "35mm_gulf":
                    self.assertTrue(design["geometryVerified"])
                    self.assertIn("bottom rail run length", " ".join(design["costIssues"]))
                    self.assertNotIn("Glass reducer", design.get("missingMaterialRates", []))
                else:
                    self.assertIn("S35 cut geometry is not configured.", design["costIssues"])
                    self.assertFalse(design["pricingIssues"])

    def test_tall_gulf_prices_reducer_but_keeps_workshop_hold(self):
        from WEOS.factory.design_cost import compute_design_cost
        from WEOS.factory.materials_list import build_quote_materials_list
        from WEOS.factory.workshop_export import render_workshop_export
        line = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding",
                    width=2000, height=2000, qty=1, glass="6mm_toughened",
                    trackCount=2, glassShutters=2, sellingRate=1100, saleUnit="sqft")
        d = compute_design_cost(line)
        self.assertFalse(d["geometryVerified"])
        self.assertFalse(d["costComplete"])
        self.assertFalse(d.get("blockedFinalCost", False))
        self.assertGreater(d["suggestedSellRate"], 0)
        self.assertTrue(all(row["amount"] > 0 for row in d["profiles"] if row["use"] == "glass_reducer"))
        self.assertEqual(sum(row["pcs"] for row in d["profiles"] if row["use"] == "glass_reducer"),8)
        self.assertIn("DO NOT CUT", render_workshop_export(build_quote_materials_list([line]),part="cutlist"))
