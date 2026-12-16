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
            "WM_LOUVER_GATE_PER_KG": "180", "WM_CNC_POWDER_PER_KG": "35",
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
        # Frame 2*(2100+450)*864 mm³; bars 9*1950*216 mm³; 6 identical leaves.
        exact_weight = ((2 * (2100 + 450) * 864) + (9 * 1950 * 216)) * 6 * .00000785
        self.assertEqual(d["gateWeightKg"], round(exact_weight, 2))
        self.assertEqual((d["billableGateWeightKg"], d["gateAmount"], d["coatingAmount"]), (444.00, 79920.00, 13513.15))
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
