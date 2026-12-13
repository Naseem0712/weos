from unittest import TestCase
from unittest.mock import patch

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import materials_rows_for_line
from WEOS.factory.sliding_wheel_rates import SOURCE, quote_wheels, sash_loads
from WEOS.test_external_fixed_modules import GULF


class SlidingWheelRatesTests(TestCase):
    def test_all_capacity_edges_each_set_contains_two_pieces(self):
        kg = [1, 40, 40.01, 60, 80, 80.01, 120, 120.01, 180, 180.01]
        rows, issues = quote_wheels(domal=False, moving=list(range(len(kg))), loads=dict(enumerate(kg)))
        self.assertEqual([(r["weightCapacityKg"], r["qty"], r["unitRate"], r["unit"], r["physicalPieces"])
                          for r in rows], [(40, 2, 80, "SET", 4), (80, 3, 120, "SET", 6),
                                           (120, 2, 450, "SET", 4), (180, 2, 750, "SET", 4)])
        self.assertIn("exceeds", issues[0])
        self.assertEqual(quote_wheels(domal=False, moving=[0], loads={})[0], [])

    def test_sash_load_excludes_tracks_and_mesh_and_uses_actual_interlocks(self):
        cuts = [{"use": use, "lengthM": 1, "weightKgPerM": kg} for use, kg in (
            ("track", 100), ("mesh_shutter_vertical", 100),
            ("shutter_vertical", 1), ("shutter_vertical", 1),
            ("shutter_top", 1), ("shutter_top", 1),
            ("shutter_bottom", 1), ("shutter_bottom", 1),
            ("interlock_slim", 1), ("interlock_renf", 5))]
        loads, verified = sash_loads(cuts, [35, 35], [{"trackDepth": 1}, {"trackDepth": 0}], 2)
        self.assertTrue(verified)
        self.assertEqual(loads, {0: 43, 1: 39})
        wheels, _ = quote_wheels(domal=False, moving=[1], loads=loads)
        self.assertEqual((wheels[0]["qty"], wheels[0]["unitRate"]), (1, 80))

    def test_domal_defaults_and_manual_handle_through_factory_takeoff(self):
        for series, track in (("27mm_domal", 3), ("27mm_high_end_domal", 2)):
            line = dict(GULF, product=series, sectionSeries=series, trackCount=track,
                        mesh=False, meshShutters=0, fixShutters=[1])
            for choice, rate in ((None, 500), ("multipoint", 1500), ("mortice", 2500)):
                model = dict(line, lockType=choice)
                report = compute_design_cost(model)
                wheels = [p for p in report["hardware"] if "wheel" in p["name"].lower() or "roller" in p["name"].lower()]
                self.assertEqual([(p["name"], p["qty"], p["unit"], p["amount"]) for p in wheels],
                                 [("Domal wheel", 2, "PC", 50)])
                self.assertEqual([(p["qty"], p["amount"]) for p in report["hardware"] if p["source"].endswith(".operableLock")],
                                 [(1, rate)])
                materials = materials_rows_for_line(model, design=report)
                self.assertEqual([(r["qty"], r["pcs"], r["unit"], r["amount"]) for r in materials["hardware"] if r["source"] == SOURCE],
                                 [(2, 2, "PC", 50)])

    def test_system_cost_uses_set_and_keeps_mesh_and_rail(self):
        result = compute_design_cost(GULF)
        wheel = next(p for p in result["hardware"] if p["source"] == SOURCE)
        self.assertEqual((wheel["qty"], wheel["unit"], wheel["physicalPieces"], wheel["amount"]), (2, "SET", 4, 160))
        for key, payload in result["shutterLoadWeightsKg"].items():
            self.assertGreater(payload, result["glassPaneWeightsKg"][int(key[1:]) - 1])
        self.assertEqual(len([p for p in result["hardware"] if p["source"].endswith(".meshWheels")]), 1)
        self.assertEqual(next(p["unitRate"] for p in result["hardware"] if p["source"] == "track_rail"), 100)

    def test_rate_is_catalogue_driven(self):
        with patch("WEOS.factory.sliding_wheel_rates.workshop_rate", return_value=91) as rate:
            rows, _ = quote_wheels(domal=False, moving=[0], loads={0: 40})
        rate.assert_called_once_with("system_wheel_40")
        self.assertEqual(rows[0]["unitRate"], 91)
