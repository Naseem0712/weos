from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from WEOS.api.server import LivePriceRequest, api_quote_live
from WEOS.factory.design_cost import _try_load_setup, compute_design_cost, resolve_costing_setup
from WEOS.factory.product_setup import derive_sliding_meeting_cuts


class GulfMeetingPricingTest(TestCase):
    def setUp(self):
        self.setup = deepcopy(_try_load_setup("35mm_gulf"))
        for member in self.setup["sliding"]["shutters"].values():
            if isinstance(member, dict) and member.get("rateUnit") == "kg" and member.get("rate"):
                member["rate"] = 480

    def meeting(self):
        return derive_sliding_meeting_cuts(
            self.setup, height_mm=1970, glass_count=4, track_count=3)["lines"][0]["section"]

    def test_blank_rate_uses_consistent_configured_gulf_kg_rate(self):
        self.assertEqual(self.meeting()["rate"], 480)
        self.assertEqual(self.meeting()["rateUnit"], "kg")
        self.assertAlmostEqual(self.meeting()["weightKgPerM"], .465, places=3)

    def test_dedicated_override_wins_and_mixed_rates_are_not_guessed(self):
        self.setup["sliding"]["shutters"]["handleSide"]["rate"] = 492
        self.assertFalse(self.meeting()["rate"])
        self.setup["sliding"]["meeting"]["section"]["rate"] = 525
        self.assertEqual(self.meeting()["rate"], 525)

    def test_conflicting_rates_on_same_profile_id_are_not_discarded(self):
        self.setup["sliding"]["shutters"]["top"]["rate"] = 492
        self.assertFalse(self.meeting()["rate"])

    def test_live_four_glass_mesh_dgu_keeps_workshop_hold(self):
        fixture = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding",
                       width=2050, height=1970, trackCount=3, glassShutters=4, meshShutters=2,
                       glass="dgu_5_12_5", colour="black", qty=1, editorPricingOnly=True,
                       lookupSavedRate=False)

        def working_rates(material):
            return {"material": material, "label": material,
                    "ratePerFt": 120 if material == "aluminium" else 220}

        def configured(*a, **kw):
            active = resolve_costing_setup(*a, **kw)
            if active and isinstance(active.get("sliding"), dict):
                for member in active["sliding"]["shutters"].values():
                    if (isinstance(member, dict) and member.get("rateUnit") == "kg"
                            and member.get("rate")):
                        member["rate"] = 480
            return active

        with patch("WEOS.factory.track_rail_engine.track_rail_rate", side_effect=working_rates), \
             patch("WEOS.factory.design_cost.resolve_costing_setup", side_effect=configured):
            result = api_quote_live(LivePriceRequest(**fixture))["designCost"]
        rows = [x for x in result["profiles"] if x["use"] == "meeting"]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["aluminiumPerM"], 223.2, places=2)
        self.assertAlmostEqual(rows[0]["amount"], 439.70, places=2)
        self.assertEqual(result["pricingIssues"], ["Gulf mesh adapter quantity pending workshop verification."])
        self.assertTrue(result["blockedFinalCost"])
        self.assertFalse(result["geometryVerified"])
