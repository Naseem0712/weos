from unittest import TestCase

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import materials_rows_for_line
from WEOS.test_external_fixed_modules import GULF


class TrackRailRatesTests(TestCase):
    def test_material_switch_changes_only_rail_rate_and_workshop_names(self):
        for series, track in (("25mm_prestige", 2), ("29mm_premium", 2),
                              ("35mm_gulf", 3), ("40mm_prestige", 3)):
            with self.subTest(series=series):
                line = dict(GULF, product=series, sectionSeries=series, trackCount=track,
                            mesh=False, meshShutters=0, width=1600)
                results = []
                for material, rate in (("aluminium", 120), ("ss", 220)):
                    model = dict(line, options={"trackRailMaterial": material})
                    costs = compute_design_cost(model)
                    self.assertEqual(costs["trackRailMaterial"], material)
                    self.assertEqual({x["material"] for x in costs["trackRailOptions"]}, {"aluminium", "ss"})
                    row = next(h for h in costs["hardware"] if h["source"] == "track_rail")
                    self.assertIn(material, row["name"].lower())
                    self.assertEqual((row["unit"], row["unitRate"]), ("RFT", rate))
                    item = materials_rows_for_line(model, design=costs)
                    factory = next(h for h in item["hardware"] if h["source"] == "track_rail")
                    self.assertEqual((factory["qty"], factory["unit"], factory["amount"]),
                                     (row["qty"], row["unit"], row["amount"]))
                    results.append(row)
                self.assertEqual(results[0]["qty"], results[1]["qty"])
                self.assertAlmostEqual(results[1]["amount"] - results[0]["amount"],
                                       results[0]["qty"] * 100, delta=.011)

    def test_integral_track_ignores_explicit_ss(self):
        model = dict(GULF, product="27mm_domal", sectionSeries="27mm_domal", trackRailMaterial="ss")
        costs = compute_design_cost(model)
        self.assertEqual(costs["trackRailOptions"], [])
        self.assertFalse(any(h["source"] == "track_rail" for h in costs["hardware"]))

    def test_4x4_wheels_force_priced_ss_and_specs_follow_actual_rail(self):
        from unittest.mock import patch
        from WEOS.factory.track_rail_engine import track_rail_rate
        from WEOS.factory.window_specs import short_window_spec_rows

        light = dict(GULF, product="40mm_prestige", sectionSeries="40mm_prestige", trackCount=2,
                     mesh=False, meshShutters=0, width=1600, height=1300,
                     trackRailMaterial="aluminium", glass="12mm_toughened")
        for line, material, rate, wheel in [
            (light, "aluminium", 120, "2×2 nylon-coated SS wheel set"),
            (dict(light, width=3400, height=2350), "ss", 220, "4×4 SS wheel set (uncoated)"),
            (dict(light, width=3600, height=2600), "ss", 220, "4×4 SS wheel set (uncoated)"),
        ]:
            cost = compute_design_cost(line)
            self.assertEqual(cost["trackRailMaterial"], material)
            self.assertEqual(cost["trackRailRequiresSs"], material == "ss")
            rail_rows = [r for r in cost["hardware"] if r["source"] == "track_rail"]
            self.assertEqual(len(rail_rows), 1)
            self.assertEqual(rail_rows[0]["unitRate"], rate)
            takeoff = materials_rows_for_line(line, design=cost)
            self.assertEqual([r["unitRate"] for r in takeoff["hardware"] if r["source"] == "track_rail"], [rate])
            specs = dict(short_window_spec_rows(dict(line, designCost=cost)))
            self.assertEqual(specs["TRACK RAIL"], "Aluminium" if material == "aluminium" else "Stainless steel (SS)")
            self.assertEqual(specs["WHEELS"], wheel)
        with patch("WEOS.factory.track_rail_engine.track_rail_rate",
                   side_effect=lambda material: {**track_rail_rate(material), **({"ratePerFt": None} if material == "ss" else {})}):
            blocked = compute_design_cost(dict(light, width=3400, height=2350))
            self.assertTrue(blocked["blockedFinalCost"])
            self.assertEqual(blocked["reason"], "ss_track_rail_required")
            self.assertTrue(all(r["unitRate"] != 120 for r in blocked["hardware"] if r["source"] == "track_rail"))

    def test_gulf_rail_charged_once_per_track_at_full_width(self):
        from WEOS.factory.track_rail_engine import track_rail_rate
        for track, expected_qty in ((2, 20), (3, 30)):
            for material, rate in (("aluminium",120),("ss",220)):
                line=dict(GULF, product="35mm_gulf", sectionSeries="35mm_gulf",
                          width=3048,height=1200,trackCount=track,glassShutters=track,
                          mesh=False,meshShutters=0,trackRailMaterial=material,glass="6mm_toughened")
                cost=compute_design_cost(line)
                rails=[r for r in cost["hardware"] if r.get("source")=="track_rail"]
                self.assertEqual(len(rails),1)
                self.assertAlmostEqual(rails[0]["qty"],expected_qty,places=6)
                self.assertEqual(rails[0]["amount"],expected_qty*rate)
                self.assertEqual(track_rail_rate(material)["stockLengthMm"],4876.8)
                self.assertTrue(all(r["pcs"]==track for r in cost.get("separateRailCuts",[])))
