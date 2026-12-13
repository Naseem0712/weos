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
                for material, rate in (("aluminium", 100), ("ss", 220)):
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
                                       results[0]["qty"] * 120, delta=.011)

    def test_integral_track_ignores_explicit_ss(self):
        model = dict(GULF, product="27mm_domal", sectionSeries="27mm_domal", trackRailMaterial="ss")
        costs = compute_design_cost(model)
        self.assertEqual(costs["trackRailOptions"], [])
        self.assertFalse(any(h["source"] == "track_rail" for h in costs["hardware"]))
