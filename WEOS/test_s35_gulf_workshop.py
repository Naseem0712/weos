"""S35 Gulf: Naseem's measured split-track, male/female sash example."""
from unittest import TestCase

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
        self.assertIsNone(cost["suggestedSellRate"])
        g = cost["cutGeometry"]
        self.assertEqual((g["jambMm"], g["horizontalTrackMm"], g["sashVerticalMm"],
                          g["sashHorizontalMm"]), (1000, 953, 945.4, 441))
        self.assertEqual(cost["glass"]["panes"], [{"widthMm": 436, "heightMm": 861}] * 2)
        self.assertEqual(cost["glassPaneWeightsKg"], [7.5079] * 2)
        self.assertAlmostEqual(cost["glassCost"], 2 * 436 * 861 / 92903.04 * 120, places=1)
        self.assertEqual(sum(x["pcs"] for x in cost["profiles"] if x["use"] == "interlock_slim"), 2)
        self.assertFalse(any(x["use"] in ("meeting", "interlock_renf") for x in cost["profiles"]))
        horizontal = [x for x in cost["cutSpecs"] if x["use"] in ("shutter_top", "shutter_bottom")]
        self.assertEqual(len(horizontal), 4)
        self.assertTrue(all(x["lengthM"] == .441 and x["startAngle"] == x["endAngle"] == 90
                            for x in horizontal))

    def test_three_and_four_shutters_scale_and_meeting(self):
        for tracks, count, gap, rail, pane in ((3, 3, 0, 286, 281),
                (2, 4, 0, 202, 197), (3, 4, 0, 202, 197), (3, 4, 5, 201, 196)):
            with self.subTest(tracks=tracks, count=count, gap=gap):
                cost = compute_design_cost(dict(LINE, trackCount=tracks, glassShutters=count,
                                                 options={"closingGapMm": gap}))
                self.assertEqual(cost["cutGeometry"]["sashHorizontalMm"], rail)
                self.assertEqual(cost["glass"]["panes"], [{"widthMm": pane, "heightMm": 861}] * count)
                h = [x for x in cost["cutSpecs"] if x["use"] in {"shutter_top", "shutter_bottom"}]
                self.assertEqual(len(h), count * 2)
                self.assertEqual(sum(x["pcs"] for x in cost["profiles"] if x["use"] == "meeting"),
                                 int(count == 4))

    def test_mesh_copies_glass_frame_and_adds_50_total_to_fabric(self):
        line = dict(LINE, trackCount=3, meshShutters=2, meshRate=160)
        cost = compute_design_cost(line)
        self.assertTrue(cost["mesh"]["fabricVerified"])
        self.assertEqual(cost["mesh"]["fabricCutsMm"], [{"widthMm": 486, "heightMm": 911}] * 2)
        self.assertAlmostEqual(cost["meshCost"], 2 * 486 * 911 / 92903.04 * 160, places=1)
        horizontal = [x for x in cost["cutSpecs"] if x["use"] == "mesh_shutter_horizontal"]
        self.assertEqual([x["lengthM"] for x in horizontal], [.441] * 4)
        self.assertIn("486 × 911", render_workshop_export(build_quote_materials_list([line]), part="cutlist"))

    def test_fabrication_holds_and_quantity(self):
        dgu = compute_design_cost(dict(LINE, glass="dgu_5_12_5"))
        self.assertFalse(dgu["geometryVerified"])
        self.assertNotIn("glass_reducer", {x["use"] for x in dgu["profiles"]})
        self.assertFalse(compute_design_cost(dict(LINE, height=1524))["geometryVerified"])
        self.assertFalse(compute_design_cost(dict(LINE, trackCount=2, meshShutters=1))["geometryVerified"])
        pack = build_quote_materials_list([dict(LINE, qty=2)])
        self.assertAlmostEqual(pack["glassSummary"][0]["areaSft"], 4*436*861/92903.04, places=2)
        html = render_workshop_export(pack, part="cutlist")
        for found in ("DO NOT CUT", "436 × 861", "Bottom track rail", "945.4"):
            self.assertIn(found, html)


if __name__ == "__main__":
    import unittest
    unittest.main()
