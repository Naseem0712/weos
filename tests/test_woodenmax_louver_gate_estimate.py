import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from WEOS.factory.woodenmax_cnc_louver_estimate import CNCRatesUnavailable
from WEOS.factory.woodenmax_louver_gate_estimate import (
    LouverGeometryUnavailable,
    WoodenMaxLouverGateEstimateBody,
    woodenmax_louver_gate_estimate,
)


class TestWoodenMaxLouverGateEstimate(unittest.TestCase):
    def setUp(self):
        p = patch.dict(os.environ, {
            "WM_LOUVER_GATE_PER_KG": "180", "WM_LOUVER_HEAVY_HINGE_PER_LEAF": "2000",
            "WM_LOUVER_HEAVY_4X4_WHEEL_SET": "3500", "WM_CNC_HEAVY_2X2_WHEEL_SET": "", "WM_LOUVER_TOP_TRACK_PER_RFT": "200",
            "WM_LOUVER_TOP_WHEEL_PER_PIECE": "1450", "WM_LOUVER_FOLD_SLIDE_INSTALL_PER_LEAF": "1000", "WM_LOUVER_TOWER_BOLT_PER_PIECE": "1500", "WM_CNC_POWDER_PER_KG": "35",
            "WM_CNC_HINGE_SET_PER_LEAF": "1500", "WM_CNC_WHEEL_SET": "2500",
            "WM_CNC_CHANNEL_PER_KG": "220", "WM_CNC_RAIL_PER_KG": "320",
            "WM_CNC_INSTALL_HYDERABAD": "5000", "WM_CNC_INSTALL_TELANGANA": "10000",
        })
        p.start()
        self.addCleanup(p.stop)

    def estimate(self, movement, **settings):
        return woodenmax_louver_gate_estimate(WoodenMaxLouverGateEstimateBody(
            **({"widthMm": 3600, "heightMm": 2100, "movement": movement} | settings)
        ))

    def test_uniform_folding_has_real_section_mass_and_exact_centered_gap(self):
        d = self.estimate("folding", foldingLeft=3, foldingRight=3)
        leaves = d["geometry"]["leaves"]
        self.assertEqual(len(leaves), 6)
        self.assertEqual([leaf["xMm"] for leaf in leaves], [0, 600, 1200, 1800, 2400, 3000])
        self.assertEqual([leaf["widthMm"] for leaf in leaves], [600] * 6)
        self.assertEqual((leaves[0]["innerWidthMm"], leaves[0]["innerHeightMm"]), (450, 1950))
        self.assertEqual(leaves[0]["edgeGapMm"], 12.5)
        self.assertEqual(len(leaves[0]["bars"]), 9)
        self.assertEqual(leaves[0]["bars"][0], {"offsetMm": 12.5, "faceMm": 25, "depthMm": 50, "wallMm": 1.5, "lengthMm": 1950})
        # Catalogue 6.60 kg/m for the SHS frame; nominal bars and both handle faces.
        exact_weight = 6 * (5.1 * 6.6 + 9 * 1950 * 216 * .00000785 + 7.5)
        self.assertEqual(d["gateWeightKg"], round(exact_weight, 2))
        self.assertEqual((d["billableGateWeightKg"], d["gateAmount"], d["coatingAmount"]), (489.34, 88081.20, 14892.85))
        self.assertEqual((d["hingesAmount"], d["wheelsAmount"], d["trackRailAmount"]), (9000, 0, 0))
        self.assertTrue(d["foldingGuidesExcluded"])

    def test_combo_track_and_wheels_use_only_sliding_leaf(self):
        d = self.estimate("combo", slidingWidthMm=2400, coated=False, installationRegion="telangana")
        self.assertEqual([(v["kind"], v["widthMm"]) for v in d["geometry"]["leaves"]], [("swing", 1200), ("sliding", 2400)])
        self.assertEqual((d["trackLengthMm"], d["railBillableLengthFt"], d["hingesAmount"], d["wheelsAmount"]), (4800, 20, 1500, 5000))
        self.assertEqual(d["installationAmount"], 10000)
        self.assertEqual(d["coatingAmount"], 0)
        self.assertTrue(d["gstExtra"] and d["concreteByCustomer"] and d["lockExcluded"])
        self.assertFalse(any("rate" in key.lower() for key in d))

    def test_mixed_horizontal_follows_repeat_profiles_wall_depth_and_centering(self):
        d = self.estimate("sliding", orientation="horizontal", pattern="mixed", clearGapMm=63, outerWallMm=2.5)
        leaf = d["geometry"]["leaves"][0]
        bars = leaf["bars"]
        self.assertEqual([b["faceMm"] for b in bars[:6]], [25, 50, 100, 25, 50, 100])
        self.assertTrue(all(b["depthMm"] == 38 and b["wallMm"] == 1.6 and b["lengthMm"] == 3450 for b in bars))
        for a, b in zip(bars, bars[1:]):
            self.assertEqual(b["offsetMm"] - a["offsetMm"] - a["faceMm"], 63)
        self.assertAlmostEqual(leaf["innerHeightMm"] - bars[-1]["offsetMm"] - bars[-1]["faceMm"], leaf["edgeGapMm"])
        self.assertEqual(d["geometry"]["outerWallMm"], 2.5)

    def test_rejects_invalid_leaves_and_options(self):
        for movement, config in [
            ("combo", {}), ("combo", {"slidingWidthMm": 3000}), ("swing", {"clearGapMm": 60}),
            ("folding", {"foldingLeft": 1, "foldingRight": 1}), ("folding", {"foldingLeft": 2}),
            ("swing", {"foldingLeft": 2, "foldingRight": 2}),
        ]:
            with self.subTest(movement=movement, config=config), self.assertRaises(ValidationError):
                self.estimate(movement, **config)
        with self.assertRaises(LouverGeometryUnavailable):
            self.estimate("folding", widthMm=900, foldingLeft=3, foldingRight=3)

    def test_rate_safety_and_exclusions(self):
        with patch.dict(os.environ, {"WM_LOUVER_GATE_PER_KG": "NaN"}), self.assertRaises(CNCRatesUnavailable):
            self.estimate("swing")
        with patch.dict(os.environ, {"WM_CNC_CHANNEL_PER_KG": ""}):
            d = self.estimate("sliding", installationRegion="outside")
        self.assertIsNone(d["supplyTotal"])
        self.assertIsNone(d["installationAmount"])

    def test_folding_sliding_top_hardware_per_exact_split(self):
        for left, right, wheels in [(1, 1, 1), (1, 2, 1), (1, 3, 2), (1, 4, 2),
                                    (2, 2, 2), (2, 3, 2), (3, 2, 2), (3, 3, 2), (4, 1, 2)]:
            with self.subTest(left=left, right=right):
                d = self.estimate("folding-sliding", widthMm=3658, foldingLeft=left, foldingRight=right, installationRegion="hyderabad")
                leaves = left + right
                self.assertEqual(d["movement"], "folding-sliding")
                self.assertEqual((d["foldingLeft"], d["foldingRight"]), (left, right))
                self.assertEqual(d["geometry"]["outerFaceMm"], 50)
                self.assertEqual(len(d["geometry"]["leaves"]), leaves)
                self.assertAlmostEqual(d["geometry"]["leaves"][0]["innerWidthMm"], 3658 / leaves - 100)
                self.assertEqual((d["wheelCount"], d["wheelsAmount"]), (wheels, wheels * 1450))
                self.assertEqual((d["towerBoltCount"], d["towerBoltAmount"]), (leaves, leaves * 1500))
                self.assertEqual(d["hingeSetCount"], leaves)
                self.assertEqual((d["topTrackLengthMm"], d["topTrackBillableLengthFt"], d["topTrackAmount"]), (3658, 20, 4000))
                self.assertEqual(d["installationAmount"], leaves * 1000)
                self.assertEqual((d["trackLengthMm"], d["trackRailAmount"], d["wheelSetCount"]), (0, 0, 0))
                self.assertAlmostEqual(d["supplyTotal"], sum(d[k] for k in [
                    "gateAmount", "coatingAmount", "hingesAmount", "wheelsAmount", "topTrackAmount", "towerBoltAmount"]))
                self.assertTrue(d["foldingGuidesExcluded"])

    def test_fold_slide_frame_mass_uses_50_mm_profile(self):
        d = self.estimate("folding-sliding", widthMm=3600, heightMm=2100, foldingLeft=2, foldingRight=2)
        frame_weight = 2 * (2100 + 800) * 4.25 / 1000
        bar_volume = 16 * 2000 * (25 * 50 - 22 * 47)
        self.assertEqual(d["sectionWeightBasis"], "catalogue-and-nominal")
        self.assertAlmostEqual(d["gateWeightKg"], round(4 * (frame_weight + bar_volume * .00000785 + 7.5), 2))
        previous = self.estimate("folding")
        self.assertEqual(previous["geometry"]["outerFaceMm"], 75)
        self.assertNotIn("topTrackAmount", previous)

    def test_fold_slide_rejects_unsupported_wall_and_split(self):
        for params in [{"outerWallMm": 2.5}, {"outerWallMm": 4},
                       {"foldingLeft": 2, "foldingRight": 4}, {"foldingLeft": 3, "foldingRight": 4}]:
            with self.subTest(params=params), self.assertRaises(ValidationError):
                self.estimate("folding-sliding", **params)
        with self.assertRaises(ValidationError):
            self.estimate("folding", foldingLeft=1, foldingRight=4)

    def test_handles_fit_weight_both_faces_and_hide_internal_weight(self):
        standard = self.estimate("swing", handle="standard")
        full = self.estimate("swing", handle="full-height")
        self.assertEqual((standard["handleWeightKg"], standard["handleWeightPerLeafKg"]), (15, 7.5))
        self.assertEqual((standard["handleHeightMm"], standard["handleCentreFromBottomMm"]), (914.4, 1000))
        self.assertEqual((full["handleHeightMm"], full["handleCentreFromBottomMm"], full["handleWeightKg"]), (2100, 1050, 34.45))
        self.assertNotIn("billableGateWeightKg", standard)
        self.assertAlmostEqual(full["gateWeightKg"] - standard["gateWeightKg"], 19.45, delta=0.01)
        compact = self.estimate("swing", heightMm=900, handle="standard", outerWallMm=2.5)
        self.assertEqual((compact["handleHeightMm"], compact["handleCentreFromBottomMm"], compact["sectionWeightBasis"]), (900, 450, "nominal"))

    def test_fold_slide_stock_boundaries_and_non_installation_regions(self):
        for width, expected in [(3048, 10), (3049, 20), (6096, 20), (6097, 30)]:
            with self.subTest(width=width):
                d = self.estimate("folding-sliding", widthMm=width, installationRegion="outside")
                self.assertEqual((d["topTrackBillableLengthFt"], d["topTrackAmount"]), (expected, expected * 200))
                self.assertEqual(d["topTrackLengthMm"], width)
                self.assertIsNone(d["installationAmount"])
        self.assertIsNone(self.estimate("folding-sliding", installationRegion="none")["installationAmount"])
        self.assertEqual(self.estimate("folding-sliding", installationRegion="telangana")["installationAmount"], 4000)
        self.assertEqual(self.estimate("folding", installationRegion="telangana")["installationAmount"], 10000)

    def test_heavy_width_limits_only_apply_to_conventional_swing_and_combo(self):
        common = {"hardwarePolicy": "20261216-heavy", "handle": "standard"}
        swing = self.estimate("swing", widthMm=3048, **common)
        self.assertEqual((swing["hingeCount"], swing["hingesAmount"]), (8, 4000))
        combo = self.estimate("combo", widthMm=8524, slidingWidthMm=7000, **common)
        self.assertEqual((combo["hingeCount"], combo["hingesAmount"]), (4, 2000))
        for movement, inputs in [("swing", {"widthMm": 3049}),
                                 ("combo", {"widthMm": 8525, "slidingWidthMm": 7000}),
                                 ("sliding", {"widthMm": 20001}),
                                 ("folding", {"widthMm": 6501})]:
            with self.subTest(movement=movement, inputs=inputs), self.assertRaises(ValidationError):
                self.estimate(movement, **inputs, **common)
        with self.assertRaises(ValidationError):
            self.estimate("sliding", widthMm=6501)
        old = self.estimate("folding-sliding", foldingLeft=2, foldingRight=2)
        opted_in = self.estimate("folding-sliding", foldingLeft=2, foldingRight=2, hardwarePolicy="20261216-heavy")
        for field in ("gateWeightKg", "wheelsAmount", "hingesAmount", "towerBoltAmount", "topTrackAmount", "supplyTotal"):
            self.assertEqual(old[field], opted_in[field])

    def test_heavy_wheel_tier_uses_sliding_leaf_only_with_its_handle(self):
        from math import ceil
        common = {"hardwarePolicy": "20261216-heavy", "handle": "full-height"}
        combo = self.estimate("combo", widthMm=3900, slidingWidthMm=2400, **common)
        same_leaf = self.estimate("sliding", widthMm=2400, **common)
        self.assertEqual(combo["slidingLeafWeightKg"], same_leaf["gateWeightKg"])
        self.assertLess(combo["slidingLeafWeightKg"], combo["gateWeightKg"])
        self.assertEqual((combo["heavyWheelSetCount"], combo["extraWheelSetCount"], combo["wheelsAmount"]), (1, 0, 3500))
        wide = self.estimate("sliding", widthMm=20000, heightMm=3200, **common)
        self.assertGreater(wide["slidingLeafWeightKg"], 1000)
        extras = ceil((wide["slidingLeafWeightKg"] - 1000) / 200)
        self.assertEqual((wide["heavyWheelSetCount"], wide["extraWheelSetCount"], wide["heavyWheelsAmount"]), (2, extras, 7000))
        self.assertIsNone(wide["extraWheelsAmount"])
        self.assertIsNone(wide["wheelsAmount"])
        self.assertIsNone(wide["supplyTotal"])
        with patch.dict(os.environ, {"WM_CNC_HEAVY_2X2_WHEEL_SET": "900"}):
            priced = self.estimate("sliding", widthMm=20000, heightMm=3200, **common)
        self.assertEqual(priced["extraWheelsAmount"], extras * 900)
        self.assertEqual(priced["wheelsAmount"], 7000 + extras * 900)
        self.assertGreater(priced["supplyTotal"], 0)
