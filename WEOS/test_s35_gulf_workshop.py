"""S35 Gulf: Naseem's measured split-track, male/female sash example."""
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export

LINE = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding",
            width=1000, height=1000, trackCount=2, glassShutters=2,
            glass="8mm_toughened", qty=1)


class GulfWorkshop(TestCase):
    def test_live_item_measured_two_glass(self):
        reply = TestClient(app).post("/api/quote/live", json=LINE)
        self.assertEqual(reply.status_code, 200)
        cost = reply.json()["designCost"]
        self.assertTrue(cost["geometryVerified"])
        self.assertFalse(cost["costComplete"])  # Unverified rail/reducer, not an exact sell rate.
        self.assertGreater(cost["suggestedSellRate"], 0)
        self.assertTrue(cost["commercialEstimateOnly"])
        g = cost["cutGeometry"]
        self.assertEqual((g["jambMm"], g["horizontalTrackMm"], g["sashVerticalMm"],
                          g["sashHorizontalMm"]), (995, 948, 940.4, 436))
        self.assertEqual(cost["glass"]["panes"], [{"widthMm": 431, "heightMm": 856}] * 2)
        self.assertEqual(cost["glassPaneWeightsKg"], [7.3787] * 2)
        self.assertAlmostEqual(cost["glassCost"], 2 * 431 * 856 / 92903.04 * 120, places=1)
        self.assertEqual(sum(x["pcs"] for x in cost["profiles"] if x["use"] == "interlock_slim"), 2)
        self.assertFalse(any(x["use"] in ("meeting", "interlock_renf") for x in cost["profiles"]))
        horizontal = [x for x in cost["cutSpecs"] if x["use"] in ("shutter_top", "shutter_bottom")]
        self.assertEqual(len(horizontal), 4)
        self.assertTrue(all(x["lengthM"] == .436 and x["startAngle"] == x["endAngle"] == 90
                            for x in horizontal))

    def test_training_dimensions_only_when_zero_margins_are_explicit(self):
        options = {"openingMarginWidthMm": 0, "openingMarginHeightMm": 0, "closingGapMm": 0}
        cost = compute_design_cost(dict(LINE, options=options))
        g = cost["cutGeometry"]
        self.assertEqual((g["jambMm"], g["horizontalTrackMm"], g["sashVerticalMm"],
                          g["sashHorizontalMm"]), (1000, 953, 945.4, 441))
        self.assertEqual(cost["glass"]["panes"], [{"widthMm": 436, "heightMm": 861}] * 2)

    def test_three_and_four_shutters_scale_and_meeting(self):
        for tracks, count, gap, rail, pane in ((3, 3, 5, 283, 278),
                (2, 4, 5, 200, 195), (3, 4, 5, 200, 195), (3, 4, 0, 201, 196)):
            with self.subTest(tracks=tracks, count=count, gap=gap):
                cost = compute_design_cost(dict(LINE, trackCount=tracks, glassShutters=count,
                                                 options={"closingGapMm": gap}))
                self.assertEqual(cost["cutGeometry"]["sashHorizontalMm"], rail)
                self.assertEqual(cost["glass"]["panes"], [{"widthMm": pane, "heightMm": 856}] * count)
                h = [x for x in cost["cutSpecs"] if x["use"] in {"shutter_top", "shutter_bottom"}]
                self.assertEqual(len(h), count * 2)
                self.assertEqual(sum(x["pcs"] for x in cost["profiles"] if x["use"] == "meeting"),
                                 int(count == 4))

    def test_mesh_copies_glass_frame_and_adds_50_total_to_fabric(self):
        line = dict(LINE, trackCount=3, meshShutters=2, meshRate=160)
        cost = compute_design_cost(line)
        self.assertTrue(cost["mesh"]["fabricVerified"])
        self.assertEqual(cost["mesh"]["fabricCutsMm"], [{"widthMm": 481, "heightMm": 906}] * 2)
        self.assertAlmostEqual(cost["meshCost"], 2 * 481 * 906 / 92903.04 * 160, places=1)
        horizontal = [x for x in cost["cutSpecs"] if x["use"] == "mesh_shutter_horizontal"]
        self.assertEqual([x["lengthM"] for x in horizontal], [.436] * 4)
        clips = [x for x in cost["cutSpecs"] if x["use"] == "mesh_adapter"]
        self.assertCountEqual([x["lengthM"] for x in clips], [.856] * 4 + [.399] * 4)
        html = render_workshop_export(build_quote_materials_list([line]), part="cutlist")
        for label in ("481 × 906", "399", "856"):
            self.assertIn(label, html)

    def test_sgu_reducer_on_all_sides_up_to_and_including_12mm(self):
        cost = compute_design_cost(dict(LINE, glass="12mm_toughened", trackCount=3,
                                        glassShutters=4, meshShutters=1))
        self.assertTrue(cost["geometryVerified"])
        cuts = [x for x in cost["cutSpecs"] if x["use"] == "glass_reducer"]
        self.assertCountEqual([x["lengthM"] for x in cuts], [.8244] * 8 + [.163] * 8)
        rows = [r for r in cost["profiles"] if r["use"] == "glass_reducer"]
        self.assertEqual({r["sides"] for r in rows}, {"vertical", "horizontal"})
        self.assertTrue(all(r["amount"] > 0 and r["weightKg"] > 0 for r in rows))
        self.assertFalse(any("reducer placement" in x for x in cost["costIssues"]))

    def test_over_12mm_single_and_multi_pane_do_not_get_glass_reducer(self):
        from WEOS.factory.glass_catalogue import get_glass

        def catalogue(glass_id):
            if glass_id == "test_thick_sgu":
                return dict(get_glass("12mm_toughened"), thicknessMm=12.1, overallMm=12.1)
            return get_glass(glass_id)

        with patch("WEOS.factory.glass_catalogue.get_glass", side_effect=catalogue):
            for glass in ("test_thick_sgu", "dgu_5_12_5"):
                cost = compute_design_cost(dict(LINE, glass=glass, trackCount=3, meshShutters=1))
                self.assertFalse(cost["geometryVerified"])
                self.assertNotIn("glass_reducer", {x["use"] for x in cost["profiles"]})
                self.assertNotIn("mesh_adapter", {x["use"] for x in cost["cutSpecs"]})
                if glass == "test_thick_sgu":
                    self.assertTrue(any("above 12 mm" in x for x in cost["costIssues"]))

    def test_fabrication_holds_and_quantity(self):
        dgu = compute_design_cost(dict(LINE, glass="dgu_5_12_5"))
        self.assertFalse(dgu["geometryVerified"])
        self.assertNotIn("glass_reducer", {x["use"] for x in dgu["profiles"]})
        self.assertFalse(compute_design_cost(dict(LINE, height=1524))["geometryVerified"])
        self.assertFalse(compute_design_cost(dict(LINE, trackCount=2, meshShutters=1))["geometryVerified"])
        pack = build_quote_materials_list([dict(LINE, qty=2)])
        self.assertAlmostEqual(pack["glassSummary"][0]["areaSft"], 4*431*856/92903.04, places=2)
        html = render_workshop_export(pack, part="cutlist")
        for found in ("DO NOT CUT", "431 × 856", "Bottom track rail", "940.4"):
            self.assertIn(found, html)


if __name__ == "__main__":
    import unittest
    unittest.main()
