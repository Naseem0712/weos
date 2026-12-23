"""Verify independent glass/metal/installed accessory weight and line quantity."""
from unittest import TestCase
from unittest.mock import patch

from WEOS.api.server import LivePriceRequest, api_quote_live
from WEOS.factory.design_cost import _window_unit_weight
from WEOS.factory.window_weight import project_window_weight
from WEOS.factory.track_rail_engine import track_rail_rate


class NativeWindowMassComponents(TestCase):
    def test_native_dgu_fixtures(self):
        for p, system, leaves, mesh_n, tracks in [
            ("35mm_gulf", "sliding", 4, 2, 3), ("27mm_domal", "sliding", 2, 0, 2),
            ("29mm_premium", "sliding", 2, 0, 2), ("50mm_casement_prestige", "casement", 1, 0, None),
        ]:
            with self.subTest(product=p):
                line = dict(product=p, sectionSeries=p, system=system, width=2050, height=1970,
                            trackCount=tracks, glassShutters=leaves, meshShutters=mesh_n, glass="dgu_5_12_5",
                            editorPricingOnly=True, lookupSavedRate=False)
                d = api_quote_live(LivePriceRequest(**line))
                w = d["windowUnitWeight"]
                panes = d["designCost"]["glass"]["panes"]
                # 5 mm solid + 12 mm air gap + 5 mm solid ⇒ 25 kg / sqm.
                expected = sum(x["widthMm"] * x["heightMm"] * x.get("qty",1) for x in panes) / 1e6 * 25
                self.assertAlmostEqual(w["glassKg"], expected, delta=.001)
                cuts = d["designCost"]["cutSpecs"]
                self.assertAlmostEqual(w["knownAluminiumKg"], sum(c["lengthM"] * c["weightKgPerM"] for c in cuts), delta=.001)
                self.assertEqual(api_quote_live(LivePriceRequest(**line, qty=3))["windowUnitWeight"], w)
                self.assertIsNone(w["totalKg"])
                self.assertIsNone(w["hardwareKg"])
                self.assertAlmostEqual(w["knownSubtotalKg"], w["glassKg"] + w["knownAluminiumKg"], delta=.002)
                rollup = project_window_weight([{**line, "qty":3, "windowUnitWeight":w}])
                self.assertAlmostEqual(rollup["knownKg"], 3 * w["knownSubtotalKg"], delta=.002)
                self.assertEqual(rollup["incompleteQty"], 3)
                if p == "35mm_gulf":
                    self.assertEqual(w["glassKg"], 78.164)
                    self.assertIn("Mesh fabric", w["missingComponents"])
                    self.assertIn("Gulf mesh adapter quantity pending workshop verification", w["missingComponents"])
                    self.assertTrue(any("rail" in name for name in w["missingComponents"]))

    def test_verified_component_mass_not_wheel_capacity_and_grouped_panes(self):
        w = _window_unit_weight(
            [{"lengthM":2, "weightKgPerM":1.5}],
            [{"widthMm":1000, "heightMm":1000, "qty":3}], "dgu_5_12_5", estimated=False,
            hardware=[{"name":"Wheel set","unit":"SET","qty":2,"weightKgPerUnit":.21,"weightCapacityKg":80}],
            rails=[{"lengthM":1.2,"pcs":2,"weightKgPerM":.14}],
            mesh=[{"areaSft":12,"weightKgPerSqft":.02}])
        self.assertEqual(w["glassKg"], 75)
        self.assertEqual(w["hardwareKg"], .42)
        self.assertEqual(w["knownAdditionalMaterialKg"], .576)
        self.assertEqual(w["totalKg"], 78.996)
        with patch("WEOS.factory.hardware_catalogue.get_hardware",
                   return_value={"unit":"RFT","rate":None,"weightKg":.061,"status":"active"}):
            rail = track_rail_rate("aluminium")
        self.assertIsNone(rail["ratePerFt"])
        self.assertAlmostEqual(rail["weightKgPerM"], .2, places=3)

    def test_mesh_per_square_metre_and_window_local_lookup_cache(self):
        hardware = [{"id":"fixture", "name":"Verified hinge", "unit":"PC", "qty":2}] * 2
        with patch("WEOS.factory.hardware_catalogue.get_hardware",
                   return_value={"unit":"PC","weightKg":.25,"status":"active"}) as lookup:
            w = _window_unit_weight([{"lengthM":1,"weightKgPerM":1}],
                                    [{"widthMm":1000,"heightMm":1000}], "5mm_clear",
                                    estimated=False, hardware=hardware,
                                    mesh=[{"areaSft":1/.09290304,"weightKgPerSqm":.5}])
        self.assertEqual(w["hardwareKg"], 1)
        self.assertEqual(w["knownAdditionalMaterialKg"], .5)
        self.assertEqual(w["totalKg"], 15)
        lookup.assert_called_once_with("fixture")
