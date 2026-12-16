from os import environ
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from WEOS.factory.woodenmax_cnc_louver_estimate import WoodenMaxCNCLouverEstimateBody, woodenmax_cnc_louver_estimate
from WEOS.factory.woodenmax_swing_estimate import WoodenMaxSwingEstimateBody, woodenmax_swing_estimate

_RATES = {
    "WM_SWING_FABRICATION_PER_KG": "100",
    "WM_SWING_POWDER_PER_KG": "20",
    "WM_SWING_HINGE_SET_PER_LEAF": "101",
    "WM_CNC_GATE_PER_KG": "200",
    "WM_CNC_POWDER_PER_KG": "30",
    "WM_CNC_HINGE_SET_PER_LEAF": "201",
    "WM_CNC_CHANNEL_PER_KG": "300",
    "WM_CNC_RAIL_PER_KG": "400",
    "WM_CNC_WHEEL_SET": "900",
}


class WoodenMaxPhotoGateHandleTests(unittest.TestCase):
    def setUp(self):
        fixture = patch.dict(environ, _RATES)
        fixture.start()
        self.addCleanup(fixture.stop)

    def test_swing_standard_opt_in_adds_one_allowance_per_leaf(self):
        for pattern, width, leaf_count in (("single-floral", 1219, 1), ("double-geometric", 2438, 2)):
            with self.subTest(pattern=pattern):
                body = dict(widthMm=width, heightMm=1829, pattern=pattern)
                legacy = woodenmax_swing_estimate(WoodenMaxSwingEstimateBody(**body))
                self.assertNotIn("handleWeightKg", legacy)
                standard = woodenmax_swing_estimate(WoodenMaxSwingEstimateBody(**body, handle="standard"))
                self.assertEqual(standard["handleHeightMm"], 914.4)
                self.assertEqual(standard["handleCentreFromBottomMm"], 1000)
                self.assertEqual(standard["handleWeightPerLeafKg"], 7.5)
                self.assertEqual(standard["handleWeightKg"], 7.5 * leaf_count)
                self.assertAlmostEqual(standard["weightKg"] - legacy["weightKg"], 7.5 * leaf_count)
                self.assertAlmostEqual(standard["supplyTotal"] - legacy["supplyTotal"], 900 * leaf_count)
                self.assertEqual(standard["hingesAmount"], legacy["hingesAmount"])

    def test_short_leaf_caps_and_centres_standard_handle(self):
        q = woodenmax_swing_estimate(WoodenMaxSwingEstimateBody(widthMm=1219, heightMm=900,
                                                              pattern="single-floral", handle="standard"))
        self.assertEqual(q["handleHeightMm"], 900)
        self.assertEqual(q["handleCentreFromBottomMm"], 450)
        self.assertEqual(q["handleWeightPerLeafKg"], 7.38)
        self.assertEqual(q["handleWeightKg"], 7.38)

    def test_cnc_handle_weight_is_not_deducted_for_cnc_wastage(self):
        for movement, split, leaf_count in (("swing", None, 2), ("sliding", None, 1), ("combo", 3000, 2)):
            with self.subTest(movement=movement):
                body = dict(widthMm=4877, heightMm=1829, movement=movement,
                            pattern="vertical-bands", slidingWidthMm=split)
                old = woodenmax_cnc_louver_estimate(WoodenMaxCNCLouverEstimateBody(**body))
                self.assertNotIn("handleWeightKg", old)
                q = woodenmax_cnc_louver_estimate(WoodenMaxCNCLouverEstimateBody(**body, handle="full-height"))
                self.assertEqual(q["handleHeightMm"], 1829)
                self.assertEqual(q["handleCentreFromBottomMm"], 914.5)
                self.assertEqual(q["handleWeightPerLeafKg"], 15.0)
                self.assertEqual(q["handleWeightKg"], 15.0 * leaf_count)
                self.assertAlmostEqual(q["gateWeightKg"] - old["gateWeightKg"], 15.0 * leaf_count)
                self.assertAlmostEqual(q["estimatedActualGateWeightKg"] - old["estimatedActualGateWeightKg"], 15.0 * leaf_count)
                self.assertAlmostEqual(q["supplyTotal"] - old["supplyTotal"], 3450 * leaf_count)
                for key in ("hingesAmount", "wheelsAmount", "trackRailAmount", "cncWastagePercent"):
                    self.assertEqual(q[key], old[key])

    def test_unrecognized_handle_is_rejected_by_both_models(self):
        with self.assertRaises(ValidationError):
            WoodenMaxSwingEstimateBody(widthMm=1219, heightMm=1829, pattern="single-floral", handle="custom")
        with self.assertRaises(ValidationError):
            WoodenMaxCNCLouverEstimateBody(widthMm=4877, heightMm=1829, movement="sliding", handle="custom")
