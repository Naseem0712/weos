from unittest import TestCase

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.product_setup import derive_sliding_hardware_lines
from WEOS.test_external_fixed_modules import GULF


def parts(rows):
    return {row["source"].rsplit(".", 1)[-1]: (row["qty"], row["unitRate"])
            for row in rows if row.get("source")}


class SlidingWorkshopHardwareTests(TestCase):
    def test_live_mixed_glass_with_dedicated_mesh_and_fixed_leaf(self):
        line = dict(GULF, product="25mm_prestige", sectionSeries="25mm_prestige",
                    fixShutters=[1], lockType="mortise")
        result = parts(compute_design_cost(line)["hardware"])
        for key, expected in {"trackCleats": (8, 20), "shutterCleats": (8, 20),
                              "interlockConnectors": (4, 30), "interlockCaps": (4, 5),
                              "antiDustPads": (4, 80), "operableLock": (2, 2500)}.items():
            self.assertEqual(result[key], expected, key)

    def test_29mm_handle_miters_and_square_interlock_connectors(self):
        line = dict(GULF, product="29mm_premium", sectionSeries="29mm_premium",
                    trackCount=2, mesh=False, meshShutters=0, lockType="multipoint")
        rows = compute_design_cost(line)["hardware"]
        result = parts(rows)
        self.assertEqual(result["trackCleats"], (4, 20))
        self.assertEqual(result["shutterCleats"], (4, 20))
        self.assertEqual(result["interlockConnectors"], (4, 30))
        self.assertEqual(result["operableLock"], (2, 1500))
        self.assertEqual([(h["qty"], h["unitRate"]) for h in rows if "Wings" in h["name"]], [(8, 5)])

    def test_mixed_mesh_and_no_lock_for_fixed_only(self):
        setup = {"sliding": {"jointAngle": 45, "shutters": {"mode": "split"},
                              "mesh": {"sameAsShutter": True},
                              "hardwarePack": {"lock": {"rate": 450}, "wings": {"configuredRate": 5}}}}
        common = dict(width_mm=1500, height_mm=1200, shutter_count=2, track_count=3, operable_glass_count=0)
        rows = derive_sliding_hardware_lines(setup, mesh_count=1, **common)
        result = parts(rows)
        self.assertEqual(result["interlockConnectors"], (6, 0))
        self.assertEqual(result["shutterCleats"], (6, 20))
        self.assertEqual(result["interlockCaps"], (6, 5))
        self.assertEqual(result["operableLock"], (1, 500))
        self.assertNotIn("operableLock", parts(derive_sliding_hardware_lines(setup, **common)))

    def test_known_square_gulf_stays_on_original_pack(self):
        result = parts(compute_design_cost(GULF)["hardware"])
        self.assertNotIn("trackCleats", result)
        self.assertNotIn("operableLock", result)
        self.assertEqual(result["antiDustPads"], (4, 10))


    def test_domal_integral_rail_and_other_sliding_rail_price(self):
        from WEOS.factory.pipeline import generate_job

        for series, tracks in (("27mm_domal", 3), ("27mm_high_end_domal", 2)):
            line = dict(GULF, product=series, sectionSeries=series, trackCount=tracks, mesh=False, meshShutters=0)
            result = compute_design_cost(line)
            self.assertTrue(result["ok"], result.get("costIssues"))
            self.assertNotIn("track_rail", parts(result["hardware"]))
            self.assertFalse(generate_job(1600, 1300, series, track_count=tracks).track_rail)
        result = compute_design_cost(dict(GULF, product="25mm_prestige", sectionSeries="25mm_prestige",
                                          width=1600, mesh=False, meshShutters=0))
        qty, rate = parts(result["hardware"])["track_rail"]
        self.assertEqual(rate, 100)
        self.assertAlmostEqual(qty * rate, 1574.80, 2)

    def test_drawing_mortice_glyph_does_not_replace_configured_lock(self):
        line = dict(GULF, product="29mm_premium", sectionSeries="29mm_premium",
                    trackCount=2, mesh=False, meshShutters=0)
        before = parts(compute_design_cost(line)["hardware"])["operableLock"]
        self.assertEqual(parts(compute_design_cost(dict(line, handleStyle="mortice"))["hardware"])["operableLock"], before)
