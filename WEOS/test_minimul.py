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
        self.assertEqual(d["materialsSubtotalKnown"],6000)
        self.assertEqual([(p["sectionId"],p["pcs"],p["sides"]) for p in d["profiles"] if p["use"]=="track"],
                         [("minimul__p06",2,"vertical"),("minimul__p05",1,"top"),("minimul__p06",1,"bottom")])
        counts = {p["use"]: (p["sectionId"],p["pcs"]) for p in d["profiles"]}
        self.assertEqual(counts["track_centre_cap"], ("minimul__p02",1))
        self.assertEqual(counts["track_corner_patti"], ("minimul__p09",1))
        self.assertEqual(counts["shutter_bottom"], ("minimul__p07",2))
        self.assertEqual(sum(h["amount"] for h in d["hardware"]),6000)
        self.assertEqual(d["labourPerSft"],120)
        d4 = live_price({**LINE,"glassShutters":4})["designCost"]
        self.assertTrue(d4["blockedFinalCost"])
        self.assertTrue(any("hardware pack" in x for x in d4["costIssues"]))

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
        c.update(topShutterSection=8,meetingSection=8)
        prod["minimulRules"]["rates"].update(aluminiumPerKg=400,coatingPerRft=15,hardwarePack4=11000)
        for g in (2,4):
            d = compute_design_cost({**LINE,"glassShutters":g},product=prod)
            self.assertTrue(d["costComplete"],d["costIssues"])
            rail = next(h for h in d["hardware"] if h["name"].startswith("SS304"))
            self.assertEqual(rail["pieces"],2)
            self.assertEqual(rail["unitRate"],220)
            self.assertTrue(all(p["stdM"]==3.6576 for p in d["cutSpecs"]))
            if g == 2:
                long = compute_design_cost({**LINE,"width":4000},product=prod)
                self.assertTrue(long["costComplete"])
                self.assertIn(4.8768,{p["stdM"] for p in long["cutSpecs"]})
            self.assertEqual(sum(p["pcs"] for p in d["profiles"] if p["use"]=="meeting"),int(g==4))
            self.assertEqual(len(d["glass"]["panes"]),g)
            self.assertGreater(d["perWindowCost"],d["hardwareCost"])

    def test_user_editable_inputs_and_workspace_isolation(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import shutil
        from WEOS.factory.product_admin import _update_product_files
        from WEOS.factory.product_loader import product_dir
        prod = load_product("minimul")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/"product"
            shutil.copytree(product_dir("minimul"), folder)
            _update_product_files("minimul",folder,{"fabricationInputs":{"rates":{
                "aluminiumPerKg":475,"labourPerSft":145,"hardwarePack2":6200},"cutInputs":{"topShutterSection":8}},
                "syncHardware":False})
            import json
            edited = json.loads((folder/"product.json").read_text())
            d = compute_design_cost(LINE,product=edited)
            self.assertEqual(d["materialsSubtotalKnown"],6200)
            self.assertEqual(d["labourPerSft"],145)
            self.assertEqual(edited["minimulRules"]["rates"]["aluminiumPerKg"],475)
            self.assertTrue(d["blockedFinalCost"])
            with self.assertRaises(ValueError):
                _update_product_files("minimul",folder,{"fabricationInputs":{"cutInputs":{"topShutterSection":99}}})
        self.assertEqual(load_product("minimul")["minimulRules"],prod["minimulRules"])
