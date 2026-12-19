"""Geometry, glass and cost tests using actual generated fabrication members."""
import math
import unittest

from WEOS.factory.gate_engine import compute_gate
from WEOS.factory.iron_skylight import MM2_PER_SFT, compute_iron_skylight


GATE = {
    "bayType":"fixed_grill", "grillStyle":"straight", "grillOrientation":"vertical",
    "widthMm":3048, "heightMm":3048, "frameSectionId":"ms_shs_75x75_3_0",
    "grillSectionId":"ms_shs_25x25_2_0", "crossSectionId":"ms_shs_25x25_2_0",
    "louverSpacingMode":"cross_grid", "bladeCount":1, "crossBladeCount":1, "msRatePerKg":150,
}


class IronSkylightTest(unittest.TestCase):
    def test_actual_grid_joint_geometry_and_pressures(self):
        gate = compute_gate(GATE)
        q = compute_iron_skylight(gate, {"skylight": {"glassType":"13.52L", "grooveMm":6,
            "overhangMm": {"top":300,"right":200,"left":100}, "fixing":"pressure_plate",
            "glassRatePerSft":450}})
        self.assertTrue(q["costReady"])
        self.assertEqual((2,2), (q["rows"],q["cols"]))
        self.assertEqual(([1524.0],[1524.0]), (q["xDividersMm"],q["yDividersMm"]))
        self.assertEqual((3348,3348), (q["glassWidthMm"],q["glassHeightMm"]))
        p1,p2,p3,p4 = q["panes"]
        self.assertEqual((-100,-300,1621,1821), tuple(p1.get(k) for k in ("xMm","yMm","widthMm","heightMm")))
        self.assertEqual(6,p2["xMm"]-p1["xMm"]-p1["widthMm"])
        self.assertEqual(6,p3["yMm"]-p1["yMm"]-p1["heightMm"])
        self.assertEqual(3248,p4["xMm"]+p4["widthMm"])
        self.assertEqual(3048,p4["yMm"]+p4["heightMm"])
        self.assertAlmostEqual(3342**2/MM2_PER_SFT,q["glassAreaSft"],places=5)
        self.assertAlmostEqual(3342**2/1e6*(12*2.5+1.52*1.07),q["glassWeightKg"],places=3)
        self.assertEqual(6096,q["grooveLengthMm"])
        self.assertEqual(3600,q["pressurePlate"]["pressurePlateCost"])
        self.assertEqual(1400,q["pressurePlate"]["coverPlateCost"])
        self.assertEqual(195.07,q["pressurePlate"]["epdmCost"])
        self.assertFalse(q["operationReady"])

    def test_horizontal_main_and_access_cell_hardware(self):
        gate = compute_gate({**GATE,"grillOrientation":"horizontal","bladeCount":2})
        options = {"glassType":"11.52L","glassRatePerSft":"475","fixing":"mechanical",
                   "fixingExtraCost":0,"panels":[{"row":2,"col":1,"kind":"access",
                                                "hardwareLabel":"Hinges & latch","hardwareCost":550}]}
        q = compute_iron_skylight(gate, {"skylight": options})
        self.assertEqual((3,2,1),(q["rows"],q["cols"],q["accessCount"]))
        self.assertEqual(1,sum(p["kind"]=="access" for p in q["panes"]))
        self.assertTrue(q["panes"][2]["requiresDoorDetail"])
        self.assertTrue(q["costReady"])
        self.assertIn(550,[r["amount"] for r in q["costLines"]])
        options["panels"][0].update(widthMm=1000)
        with self.assertRaisesRegex(ValueError,"clear opening"):
            compute_iron_skylight(gate,{"skylight": options})

    def test_counted_single_direction_and_missing_rates(self):
        gate = compute_gate({**GATE,"louverSpacingMode":"blade_count_fit","bladeCount":2})
        q = compute_iron_skylight(gate, {"skylight": {"glassType":"12T",
            "panels": [{"row":1,"col":2,"kind":"access"}]}})
        self.assertEqual((1,3),(q["rows"],q["cols"]))
        self.assertEqual(3,len(q["missingRates"]))
        self.assertFalse(q["costReady"])
        self.assertEqual(0,q["pricedCost"])
        self.assertAlmostEqual(q["glassAreaSqm"]*30,q["glassWeightKg"],places=3)

    def test_one_pane_and_perimeter_never_a_groove(self):
        gate = compute_gate(GATE)
        q = compute_iron_skylight(gate, {"skylight": {"glassRatePerSft":380,"singlePane":True,
                              "overhangMm":{"bottom":500},"fixing":"pressure_plate"}})
        self.assertEqual(1,q["panelCount"])
        self.assertEqual(0,q["grooveLengthMm"])
        self.assertEqual(3548,q["panes"][0]["heightMm"])
        self.assertEqual(([],[]),(q["xDividersMm"],q["yDividersMm"]))

    def test_bad_config_and_unsupported_grid(self):
        gate = compute_gate(GATE)
        for bad in ({"overhangMm":{"left":99}}, {"overhangMm":{"top":math.inf}}, {"grooveMm":50},
                    {"glassRatePerSft":None,"panels":[{"row":4,"col":2,"kind":"access"}]},
                    {"glassType":"bad"}, {"fixing":"tape"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compute_iron_skylight(gate,{"skylight":bad})
        diagonal = compute_gate({**GATE,"grillStyle":"diagonal","louverSpacingMode":"fixed_gap"})
        with self.assertRaisesRegex(ValueError,"straight"):
            compute_iron_skylight(diagonal,{"skylight":{}})
        with self.assertRaisesRegex(ValueError,"does not fit"):
            compute_iron_skylight({**gate,"patternFits":False},{"skylight":{}})


if __name__ == "__main__":
    unittest.main()
