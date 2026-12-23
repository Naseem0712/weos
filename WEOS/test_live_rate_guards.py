from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.live_pricing import live_price

WINDOW = dict(width=1200, height=1400, qty=2, glass="6mm_toughened",
              system="sliding", trackCount=2, glassShutters=2)


class LiveRateGuards(TestCase):
    def test_minimul_manual_sale_does_not_verify_budget(self):
        for count in (2, 4):
            result = live_price(dict(WINDOW, product="minimul", sectionSeries="minimul",
                                     glassShutters=count, sellingRate=1700))
            d = result["designCost"]
            self.assertEqual((d["issueType"], d["blockedFinalCost"]), ("setup", True))
            self.assertEqual(result["cost"]["total"], 0)
            self.assertGreater(result["selling"]["sellingAmount"], 0)
            self.assertTrue(result["margin"]["costEstimateOnly"])
            self.assertGreater(d["budgetEstimateTotal"], 0)
            self.assertTrue(any("top shutter section" in issue for issue in d["costIssues"]))
            self.assertEqual(any("meeting section" in issue for issue in d["costIssues"]), count == 4)

    def test_rejected_track_does_not_substitute_old_cost_but_keeps_explicit_sale(self):
        line = dict(WINDOW, product="25mm_prestige", sectionSeries="25mm_prestige",
                    trackCount=4, sellingRate=900)
        def assert_block(result):
            self.assertGreater(result["selling"]["sellingAmount"], 0)
            self.assertTrue(result["margin"]["costEstimateOnly"])
            self.assertEqual(result["cost"]["total"], 0)
            self.assertIsNone(live_price(dict(line, sellingRate=None))["selling"])
            self.assertEqual(result["cost"]["issueType"], "configuration")
            self.assertTrue(result["cost"]["blockedFinalCost"])
            self.assertIn("4-track", " ".join(result["cost"]["costIssues"]))
        assert_block(live_price(line))
        with patch("WEOS.factory.project_engine.calculate_line", return_value={"price": {"total": 23900}}):
            assert_block(live_price(line))

    def test_match_keeps_live_cost_and_selling(self):
        result = live_price(dict(WINDOW, product="25mm_prestige", sectionSeries="25mm_prestige",
                                 sellingRate=900))
        self.assertGreater(result["cost"]["total"], 0)
        self.assertTrue(result["selling"])
        self.assertNotIn("blockedFinalCost", result["cost"])
