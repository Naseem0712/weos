"""Owner-confirmed regular Domal cuts, exercised via the production costing entry point."""
from unittest import TestCase
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.domal_cut_geometry import regular_domal_cuts
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import _is_cut_held
from WEOS.test_glass_reducer_isolation import line


class DomalGeometry(TestCase):
    def test_owner_example(self):
        actual = regular_domal_cuts(1000, 1000)
        self.assertEqual([actual[k] for k in ("horizontalTrackMm", "jambMm", "sashHorizontalMm", "sashVerticalMm", "glassWidthMm", "glassHeightMm")],
                         [995, 995, 494, 926, 384, 816])
        with self.assertRaises(ValueError):
            regular_domal_cuts(100, 100)

    def test_factory_cutlist(self):
        for w,h,q,tw,th,sw,sh,gw,gh in [
            (1425,1175,1,1420,1170,707,1101,597,991),
            (1465,1480,6,1460,1475,727,1406,617,1296),
            (1050,1250,2,1045,1245,519,1176,409,1066)]:
            x = compute_design_cost(line("27mm_domal", width=w, height=h, qty=q))
            self.assertTrue(x["geometryVerified"])
            self.assertEqual(sorted(c["lengthM"] for c in x["cutSpecs"] if c["use"]=="track"), sorted([tw/1000]*2+[th/1000]*2))
            self.assertEqual([c["lengthM"] for c in x["cutSpecs"] if c["use"]=="shutter_vertical"], [sh/1000]*4)
            self.assertEqual([c["lengthM"] for c in x["cutSpecs"] if c["use"]=="shutter_horizontal"], [sw/1000]*4)
            self.assertEqual([c["lengthM"] for c in x["cutSpecs"] if c["use"]=="interlock_slim"], [sh/1000]*2)
            self.assertEqual([(p["widthMm"],p["heightMm"]) for p in x["glass"]["panes"]],[(gw,gh)]*2)
            self.assertFalse(_is_cut_held({"geometryVerified":True,"costIssues":["Verify the wheel rating against the full sash weight"]}))
            pack=build_quote_materials_list([line("27mm_domal",width=w,height=h,qty=q)])
            self.assertTrue(pack["lines"])
            for row in pack["lines"]:
                self.assertTrue(row["geometryVerified"])
                self.assertFalse(_is_cut_held(row))

    def test_mesh_shutter_and_fabric(self):
        for n in (1,2):
            x=compute_design_cost(line("27mm_domal",width=1000,height=1000,trackCount=3,mesh=True,meshShutters=n))
            self.assertTrue(x["geometryVerified"])
            self.assertEqual([c["lengthM"] for c in x["cutSpecs"] if c["use"]=="mesh_shutter_vertical"],[.926]*(2*n))
            self.assertEqual([c["lengthM"] for c in x["cutSpecs"] if c["use"]=="mesh_shutter_horizontal"],[.494]*(2*n))
            self.assertEqual(x["mesh"]["fabricCutsMm"],[{"widthMm":544,"heightMm":976}]*n)

    def test_isolation(self):
        for s in ("27mm_high_end_domal","29mm_premium","35mm_gulf"):
            x=compute_design_cost(line(s,width=1000,height=1000))
            self.assertNotEqual((x.get("cutGeometry") or {}).get("rule"),"regular_domal_27mm_owner_2026_12_22")
        self.assertFalse(compute_design_cost(line("27mm_domal",width=1000,height=1000,glassShutters=3,trackCount=3))["geometryVerified"])
        self.assertFalse(compute_design_cost(line("27mm_domal",width=1000,height=1000),public_quote=True)["geometryVerified"])
