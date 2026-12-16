import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from WEOS.factory.woodenmax_cnc_louver_estimate import (
    CNCRatesUnavailable,
    WoodenMaxCNCLouverEstimateBody,
    woodenmax_cnc_louver_estimate,
)

_TEST_AMOUNTS = {
    "WM_CNC_GATE_PER_KG": "220",
    "WM_CNC_POWDER_PER_KG": "35",
    "WM_CNC_HINGE_SET_PER_LEAF": "1500",
    "WM_CNC_WHEEL_SET": "2500",
    "WM_CNC_RAIL_PER_KG": "320",
    "WM_CNC_INSTALL_HYDERABAD": "5000",
    "WM_CNC_INSTALL_TELANGANA": "10000",
    "WM_CNC_CHANNEL_PER_KG": "",
}


class TestCNCLouverEstimate(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, _TEST_AMOUNTS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def estimate(self, movement, **overrides):
        return woodenmax_cnc_louver_estimate(WoodenMaxCNCLouverEstimateBody(
            **dict({"widthMm": 2438, "heightMm": 1829, "movement": movement}, **overrides)
        ))

    def test_swing_excludes_track_and_wheels(self):
        d = self.estimate("swing", installationRegion="hyderabad")
        self.assertEqual((d["gateWeightKg"], d["supplyTotal"], d["installationAmount"]), (167.99, 45837.45, 5000))
        self.assertEqual((d["swingLeafCount"], d["trackLengthMm"], d["wheelSetCount"]), (2, 0, 0))

    def test_sliding_track_bills_stock_rail_and_missing_channel_holds_total(self):
        d = self.estimate("sliding", installationRegion="outside")
        self.assertEqual((d["trackLengthMm"], d["railBillableLengthFt"]), (4876, 20))
        self.assertEqual((d["channelWeightKg"], d["railInstalledWeightKg"], d["railBillableWeightKg"]), (32.54, 12.15, 15.19))
        self.assertEqual((d["wheelsAmount"], d["railAmount"]), (5000, 4860.80))
        self.assertIsNone(d["installationAmount"])
        self.assertIsNone(d["trackRailAmount"])
        self.assertIsNone(d["supplyTotal"])

    def test_combo_prices_only_its_sliding_portion(self):
        with patch.dict(os.environ, {"WM_CNC_CHANNEL_PER_KG": "110"}):
            d = self.estimate("combo", slidingWidthMm=1688, coated=False, installationRegion="telangana")
        self.assertEqual((d["trackLengthMm"], d["swingLeafCount"], d["coatingAmount"], d["installationAmount"]), (3376, 1, 0, 10000))
        self.assertEqual(d["trackRailAmount"], 7339.10)
        self.assertEqual(d["supplyTotal"], 50796.90)
        self.assertFalse(any("rate" in key.lower() for key in d))

    def test_validation_and_bad_configuration(self):
        for mode, params in [("combo", {}), ("combo", {"slidingWidthMm": 1689}), ("sliding", {"slidingWidthMm": 901}), ("swing", {"widthMm": 6097})]:
            with self.subTest(mode=mode, params=params), self.assertRaises(ValidationError):
                self.estimate(mode, **params)
        with patch.dict(os.environ, {"WM_CNC_GATE_PER_KG": "NaN"}), self.assertRaises(CNCRatesUnavailable):
            self.estimate("swing")

    def test_legacy_sliding_uses_distinct_nominal_weight(self):
        d = self.estimate("sliding", pattern="legacy-sliding-reference")
        self.assertEqual((d["pattern"], d["gateWeightKg"]), ("legacy-sliding-reference", 143.99))
        self.assertIsNone(self.estimate("sliding")["pattern"])
        with self.assertRaises(ValidationError):
            self.estimate("sliding", pattern="unspecified")
        with self.assertRaises(ValidationError):
            self.estimate("swing", pattern="legacy-sliding-reference")

    def test_heavy_cnc_patterns_weight_each_leaf_area_and_price_the_result(self):
        with patch.dict(os.environ, {"WM_CNC_CHANNEL_PER_KG": "110"}):
            for pattern in ("vertical-bands", "horizontal-scroll", "privacy-board", "geometric-panels"):
                for movement, weight, fabrication, config in [
                    ("swing", 359.98, 79195.60, {}),
                    ("sliding", 335.98, 73915.60, {}),
                    ("combo", 343.36, 75539.20, {"slidingWidthMm": 1688}),
                ]:
                    with self.subTest(pattern=pattern, movement=movement):
                        result = self.estimate(movement, pattern=pattern, **config)
                        self.assertEqual(result["pattern"], pattern)
                        self.assertEqual(result["gateWeightKg"], weight)
                        self.assertEqual(result["gateAmount"], fabrication)

    def test_open_vertical_louvers_use_lighter_leaf_factors(self):
        w = "open-vertical-louvers"
        for movement, weight, config in [
            ("swing", 263.99, {}),
            ("sliding", 239.99, {}),
            ("combo", 247.37, {"slidingWidthMm": 1688}),
        ]:
            with self.subTest(movement=movement):
                result = self.estimate(movement, pattern=w, **config)
                self.assertEqual((result["pattern"], result["gateWeightKg"]), (w, weight))

    def test_floral_vertical_bands_add_actual_weight_without_repricing(self):
        prices = ("gateAmount", "coatingAmount", "hingesAmount", "wheelsAmount", "railAmount", "trackRailAmount", "supplyTotal", "installationAmount")
        with patch.dict(os.environ, {"WM_CNC_CHANNEL_PER_KG": "220"}):
            for movement, billable, physical, settings in [
                ("swing", 359.98, 251.99, {}),
                ("sliding", 335.98, 235.19, {}),
                ("combo", 343.36, 240.35, {"slidingWidthMm": 1688}),
            ]:
                with self.subTest(movement=movement):
                    inputs = {"installationRegion": "hyderabad", **settings}
                    result = self.estimate(movement, pattern="vertical-bands", **inputs)
                    control = self.estimate(movement, pattern="horizontal-scroll", **inputs)
                    self.assertEqual(result["gateWeightKg"], billable)
                    self.assertEqual((result["estimatedActualGateWeightKg"], result["cncWastagePercent"]), (physical, 30))
                    self.assertEqual({key: result[key] for key in prices}, {key: control[key] for key in prices})
                    self.assertFalse({"estimatedActualGateWeightKg", "cncWastagePercent"} & control.keys())
