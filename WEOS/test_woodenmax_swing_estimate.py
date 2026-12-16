from decimal import Decimal
import unittest
from os import environ
from unittest.mock import patch

from pydantic import ValidationError

from WEOS.factory.woodenmax_swing_estimate import SwingRatesUnavailable, WoodenMaxSwingEstimateBody, woodenmax_swing_estimate


class WoodenMaxSwingEstimateTests(unittest.TestCase):
    def setUp(self):
        fixture = patch.dict(environ, {
            "WM_SWING_FABRICATION_PER_KG": "93",
            "WM_SWING_POWDER_PER_KG": "22",
            "WM_SWING_HINGE_SET_PER_LEAF": "555",
            "WM_SWING_INSTALL_HYDERABAD": "810",
            "WM_SWING_INSTALL_TELANGANA": "970",
        })
        fixture.start()
        self.addCleanup(fixture.stop)

    def test_unavailable_configuration_fails_closed(self):
        b = WoodenMaxSwingEstimateBody(widthMm=1219, heightMm=1829, pattern="single-floral")
        with patch.dict(environ, {"WM_SWING_FABRICATION_PER_KG": "nan"}), self.assertRaises(SwingRatesUnavailable):
            woodenmax_swing_estimate(b)

    def test_weight_and_price_follow_each_pattern(self):
        for pattern, leaves in (("single-floral", 1), ("single-floral-detail", 1),
                                ("double-floral", 2), ("double-geometric", 2),
                                ("double-open-vertical-louvers", 2)):
            with self.subTest(pattern=pattern):
                w = 1219 * leaves
                b = WoodenMaxSwingEstimateBody(widthMm=w, heightMm=1829, pattern=pattern,
                                              coated=True, installationRegion="hyderabad")
                q = woodenmax_swing_estimate(b)
                expected = 263.99 if pattern in ("double-geometric", "double-open-vertical-louvers") else (359.98 if leaves == 2 else 179.99)
                self.assertAlmostEqual(q["weightKg"], expected, delta=0.005)
                kg = Decimal(str(q["weightKg"]))
                self.assertEqual(q["fabricationAmount"], float(kg * 93))
                self.assertEqual(q["coatingAmount"], float(kg * 22))
                self.assertEqual(q["hingesAmount"], leaves * 555)
                self.assertEqual(q["supplyTotal"], float(kg * 115 + leaves * 555))
                self.assertEqual(q["installationAmount"], 810)
                self.assertTrue(q["gstExtra"])
                self.assertTrue(q["concreteByCustomer"])
                self.assertFalse(any("rate" in key.lower() for key in q))

    def test_coating_and_non_hyderabad_installation(self):
        for region, amount in (("none", None), ("outside", None), ("telangana", 970)):
            b = WoodenMaxSwingEstimateBody(widthMm=1219, heightMm=1829, pattern="single-floral",
                                          coated=False, installationRegion=region)
            q = woodenmax_swing_estimate(b)
            self.assertEqual(q["installationAmount"], amount)
            self.assertEqual(q["coatingAmount"], 0)
            self.assertAlmostEqual(q["supplyTotal"], q["fabricationAmount"] + 555)

    def test_rejects_unknown_fields_wrong_types_and_outside_bounds(self):
        fixed = {"widthMm": 1219, "heightMm": 1829, "pattern": "single-floral"}
        for invalid in ({"widthMm": -1}, {"heightMm": 4000}, {"widthMm": True},
                        {"pattern": "unknown"}, {"fabricationAmount": 1}, {"coated": "false"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                WoodenMaxSwingEstimateBody(**(fixed | invalid))

    def test_price_changes_with_pattern_and_dimensions(self):
        def q(w, p):
            return woodenmax_swing_estimate(WoodenMaxSwingEstimateBody(widthMm=w, heightMm=1829, pattern=p))
        self.assertEqual(q(2438, "double-geometric")["weightKg"], q(2438, "double-open-vertical-louvers")["weightKg"])
        self.assertLess(q(2438, "double-open-vertical-louvers")["weightKg"], q(2438, "double-floral")["weightKg"])
        self.assertLess(q(2438, "double-floral")["weightKg"], q(3000, "double-floral")["weightKg"])
