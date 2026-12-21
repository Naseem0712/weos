import unittest

from WEOS.factory.railing_engine import compute_stair_glass_panels, nest_railing_glass


class RailingSlopeNestingTests(unittest.TestCase):
    def slopes(self):
        return compute_stair_glass_panels(
            {"glassHeightMm": 500, "stairMountType": "step", "gapMm": 0, "glassEdgeInsetMm": 0, "panels": 2},
            geo={"totalHorizontalRunMm": 1000, "stairAngleDeg": 45},
        )

    def test_slope_envelope_uses_rise_not_just_edge_height(self):
        p = self.slopes()[0]
        self.assertEqual(p["bboxHeightMm"], 1000)
        self.assertEqual(p["netGlassAreaSqMm"], 250000)
        r = nest_railing_glass([p], sheet_w=700, sheet_h=700)
        self.assertEqual(r["method"], "estimated_pct")
        self.assertFalse(r["nestingAvailable"])

    def test_two_identical_slopes_share_sheet_when_rectangles_cannot(self):
        r = nest_railing_glass(self.slopes(), sheet_w=650, sheet_h=1700)
        self.assertEqual(r["method"], "sheet_nesting")
        self.assertEqual(r["sheetsNeeded"], 1)
        self.assertEqual(r["purchasedGlassAreaSqMm"], 1105000)
        self.assertEqual(r["wastageAreaSqMm"], 605000)
        pair, = r["nesting"]["pairedPaneEnvelopes"]
        self.assertAlmostEqual((pair["verticalOffsetMm"] - 500) / (2 ** .5), 5)
        self.assertEqual(pair["paneLabels"], ["G1", "G2"])

    def test_different_slopes_do_not_pair(self):
        panels = self.slopes()
        panels[1]["bottomCutAngleVsHorizontal"] = 40
        panels[1]["topCutAngleVsHorizontal"] = 40
        r = nest_railing_glass(panels, sheet_w=650, sheet_h=1700)
        self.assertEqual(r["method"], "sheet_nesting")
        self.assertEqual(r["sheetsNeeded"], 2)

    def test_side_mount_uses_actual_cut_height_for_nesting_and_step_stays_visible(self):
        from WEOS.factory.railing_engine import compute_railing, railing_svg
        cfg = {"shape": "staircase", "stairSteps": 6, "stairRiseMm": 180, "stairRunMm": 300,
               "panels": 2, "glassHeightMm": 900, "stairMountType": "side"}
        side = compute_railing(cfg)
        self.assertEqual(side["visibleGlassHeightMm"], 900)
        self.assertEqual(side["cutGlassHeightMm"], 1100)
        self.assertIn("×1100", railing_svg(cfg, quote=side))
        changed = compute_railing({**cfg, "beamOverlapMm": 250})
        self.assertEqual(changed["cutGlassHeightMm"], 1150)
        step = compute_railing({**cfg, "stairMountType": "step", "beamOverlapMm": 250})
        self.assertEqual(step["cutGlassHeightMm"], 900)
        self.assertAlmostEqual(side["glassNesting"]["netGlassAreaSqMm"] / step["glassNesting"]["netGlassAreaSqMm"], 1100 / 900)
