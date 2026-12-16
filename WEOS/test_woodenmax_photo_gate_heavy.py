from decimal import Decimal
from os import environ
from unittest import TestCase
from unittest.mock import patch

from pydantic import ValidationError

from WEOS.factory.woodenmax_cnc_louver_estimate import WoodenMaxCNCLouverEstimateBody, woodenmax_cnc_louver_estimate
from WEOS.factory.woodenmax_gate_handles import photo_heavy_wheel_sets
from WEOS.factory.woodenmax_swing_estimate import WoodenMaxSwingEstimateBody, woodenmax_swing_estimate


class PhotoHeavyHardwareTests(TestCase):
    def setUp(self):
        rates = patch.dict(environ, {
            "WM_SWING_FABRICATION_PER_KG": "91",
            "WM_SWING_POWDER_PER_KG": "22",
            "WM_SWING_HEAVY_HINGE_SET_PER_LEAF": "999",
            "WM_SWING_HINGE_SET_PER_LEAF": "444",
            "WM_CNC_GATE_PER_KG": "121",
            "WM_CNC_POWDER_PER_KG": "30",
            "WM_CNC_HEAVY_HINGE_SET_PER_LEAF": "999",
            "WM_CNC_HINGE_SET_PER_LEAF": "444",
            "WM_CNC_HEAVY_4X4_WHEEL_SET": "1777",
            "WM_CNC_HEAVY_2X2_WHEEL_SET": "",
            "WM_CNC_CHANNEL_PER_KG": "315",
            "WM_CNC_RAIL_PER_KG": "410",
            "WM_CNC_WHEEL_SET": "811",
        })
        rates.start()
        self.addCleanup(rates.stop)

    def test_wheel_bands(self):
        for weight, expect in (("0", (0, 0)), ("1", (1, 0)), ("500", (1, 0)), ("500.01", (2, 0)), ("1000", (2, 0)),
                               ("1000.01", (2, 1)), ("1200", (2, 1)), ("1200.01", (2, 2))):
            with self.subTest(weight=weight):
                self.assertEqual(photo_heavy_wheel_sets(Decimal(weight)), expect)

    def test_photo_swing_each_leaf_max_and_four_hinges_per_leaf(self):
        for pattern,w,hinges in (("single-floral",1524,4),("double-geometric",3048,8)):
            b = dict(widthMm=w, heightMm=1829, pattern=pattern, handle="standard", hardwarePolicy="20261216-heavy")
            q = woodenmax_swing_estimate(WoodenMaxSwingEstimateBody(**b))
            self.assertEqual(q["hingeCount"], hinges)
            self.assertEqual(q["hingesAmount"], hinges // 4 * 999)
            with self.assertRaises(ValidationError):
                WoodenMaxSwingEstimateBody(**(b | {"widthMm": w+1}))
            b.pop("hardwarePolicy")
            legacy = woodenmax_swing_estimate(WoodenMaxSwingEstimateBody(**(b | {"widthMm": w+1})))
            self.assertEqual(legacy["hingesAmount"], hinges // 4 * 444)
            self.assertNotIn("hingeCount", legacy)

    def test_cnc_width_policies_keep_legacy(self):
        b = dict(heightMm=1829, pattern="horizontal-scroll", hardwarePolicy="20261216-heavy")
        for movement,w,split in (("sliding",20000,None),("swing",3048,None),("combo",12000,10476)):
            WoodenMaxCNCLouverEstimateBody(**b, movement=movement, widthMm=w, slidingWidthMm=split)
            with self.assertRaises(ValidationError):
                WoodenMaxCNCLouverEstimateBody(**b, movement=movement, widthMm=w+1, slidingWidthMm=split)
        with self.assertRaises(ValidationError):
            WoodenMaxCNCLouverEstimateBody(heightMm=1829, movement="sliding", widthMm=6097)

    def test_excess_wheel_rate_absent_returns_partial_not_zero(self):
        b = WoodenMaxCNCLouverEstimateBody(widthMm=9000,heightMm=1829,movement="sliding",pattern="horizontal-scroll",
                                         handle="standard",hardwarePolicy="20261216-heavy")
        q = woodenmax_cnc_louver_estimate(b)
        self.assertGreater(q["slidingLeafWeightKg"],1000)
        self.assertEqual(q["heavyWheelSetCount"],2)
        self.assertEqual(q["heavyWheelsAmount"],3554)
        self.assertGreater(q["extraWheelSetCount"],0)
        self.assertIsNone(q["extraWheelsAmount"])
        self.assertIsNone(q["wheelsAmount"])
        self.assertIsNone(q["supplyTotal"])
        with patch.dict(environ,{"WM_CNC_HEAVY_2X2_WHEEL_SET":"333"}):
            priced = woodenmax_cnc_louver_estimate(b)
        self.assertEqual(priced["extraWheelsAmount"],333*q["extraWheelSetCount"])
        self.assertEqual(priced["wheelsAmount"],3554+333*q["extraWheelSetCount"])
        self.assertIsNotNone(priced["supplyTotal"])

    def test_combo_uses_finished_sliding_leaf_and_one_handle_only(self):
        b = WoodenMaxCNCLouverEstimateBody(widthMm=3658,heightMm=1829,movement="combo",slidingWidthMm=2300,
                                         pattern="vertical-bands",handle="standard",hardwarePolicy="20261216-heavy")
        q = woodenmax_cnc_louver_estimate(b)
        self.assertEqual(q["hingeCount"],4)
        self.assertEqual(q["hingesAmount"],999)
        self.assertEqual(q["handleWeightKg"],15)
        rough = round(2300*1829*7/(304.8**2),2)
        self.assertAlmostEqual(q["slidingLeafWeightKg"],round(rough*.7,2)+7.5,places=2)
        self.assertEqual(q["heavyWheelSetCount"],1)
        self.assertEqual(q["extraWheelsAmount"],0)
