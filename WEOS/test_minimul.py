"""MINIMUL only charges confirmed parts and doesn't borrow another series' cuts."""
from unittest import TestCase
from copy import deepcopy

from WEOS.api.calculate import _build_products_catalog
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.live_pricing import live_price
from WEOS.factory.pipeline import generate_job
from WEOS.factory.product_loader import load_product
from WEOS.factory.section_catalogue import get_series


LINE = dict(product="minimul", sectionSeries="minimul", system="sliding", width=1200, height=1400,
            qty=1, glass="5mm_clear_toughened", trackCount=2, glassShutters=2)


class MinimulTest(TestCase):
    def test_catalogue_and_ready_state(self):
        product = next(x for x in _build_products_catalog() if x["id"]=="minimul")
        self.assertEqual([x["id"] for x in product["trackOptions"]],["2"])
        self.assertFalse(any(x.get("airGapMm") for x in product["glassOptions"]))
        profiles = {p["sectionNo"]:p for p in get_series("minimul")["sections"]}
        self.assertEqual(profiles[10]["widthMm"],14)
        self.assertEqual(profiles[10]["sectionDepthMm"],39.3)
        self.assertAlmostEqual(profiles[6]["weightKgPerM"]*3.6576,5.842,places=5)
        data = live_price({**LINE, "sellingRate":1000})
        self.assertIsNone(data["selling"])
        d = data["designCost"]
        self.assertTrue(d["blockedFinalCost"])
        self.assertFalse(d["geometryVerified"])
        self.assertEqual(d["cutSpecs"],[])
        self.assertEqual(d["interlocks"]["renf"],0)
        self.assertEqual(d["materialsSubtotalKnown"],5300)
        self.assertEqual([p["pcs"] for p in d["profiles"] if p["use"] in ("track_adapter","track_cap")],[2,2])

    def test_config_guard_and_design_joint(self):
        for overrides in (dict(trackCount=3),dict(glassShutters=3),dict(height=3658),
                          dict(glass="dgu_5_12_5"),dict(mesh=True,meshType="standard")):
            self.assertEqual(compute_design_cost({**LINE, **overrides})["issueType"],"configuration")
        self.assertEqual(compute_design_cost({**LINE, "mesh":True, "meshType":"rolling"})["issueType"],"setup")
        j = generate_job(1200,1400,"minimul",glass_count=2)
        self.assertTrue(j.drawing.metadata["schematicOnly"])
        self.assertEqual(j.cut_list,[])
        self.assertEqual(j.glass,[])
        self.assertEqual(len([s for s in j.drawing.segments if s.name=="track_square_joint"]),4)

        # Regression for the 1200×1200 25mm screenshot, not only new series.
        j = generate_job(1200,1200,"25mm_prestige",glass_count=2)
        joints = [s for s in j.drawing.segments if "_slim_butt_" in s.name]
        self.assertEqual(len(joints),2)
        self.assertFalse(any("_slim_rail_" in s.name for s in j.drawing.segments))
        glass = next(p for p in j.drawing.polylines if p.name=="shutter_1_glass")
        each_left = min(pt.x for pt in glass.points)
        self.assertTrue(all(s.start.x == s.end.x == each_left for s in joints))

    def test_complete_dimensions_flow_without_stock_or_profile_substitutes(self):
        # Synthetic settings only, not supplier cut data.
        prod = deepcopy(load_product("minimul"))
        c = prod["minimulRules"]["cutInputs"]
        c.update({k: 5 for k in c if k.endswith("Mm")})
        c.update(topShutterSection=2,bottomShutterSection=2,meetingSection=9,stockLengthMm=4000)
        prod["minimulRules"]["rates"].update(aluminiumPerKg=400,coatingPerRft=15)
        for g in (2,4):
            d = compute_design_cost({**LINE,"glassShutters":g},product=prod)
            self.assertTrue(d["costComplete"],d["costIssues"])
            self.assertEqual(d["hardware"][2]["pieces"],2)
            self.assertEqual(d["hardware"][2]["unitRate"],220)
            self.assertEqual(sum(p["pcs"] for p in d["profiles"] if p["use"]=="meeting"),int(g==4))
            self.assertEqual(len(d["glass"]["panes"]),g)
            self.assertGreater(d["perWindowCost"],d["hardwareCost"])
