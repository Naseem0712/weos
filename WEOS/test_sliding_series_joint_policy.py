from unittest import TestCase
from collections import Counter
from WEOS.factory.pipeline import generate_job
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.glass_catalogue import seed_default_glass

def item(series, *, count=2, tracks=2, opening="side"):
    return dict(product=series, sectionSeries=series, system="sliding", width=2050, height=1970,
                glass="5mm_clear_toughened", qty=1, glassShutters=count,
                trackCount=tracks, opening=opening, serial="TEST")

class SeriesJointPolicy(TestCase):
    @classmethod
    def setUpClass(cls):
        seed_default_glass(sync_products=False)

    def test_square_drawings_and_cut_angles(self):
        for series in ("35mm_gulf","35mm_prestige"):
            with self.subTest(series=series):
                d=generate_job(2050,1970,series,track_count=2,glass_count=2).drawing
                self.assertTrue(d.metadata["motionSquareJoinery"])
                self.assertEqual(sum(s.name=="track_square_joint" for s in d.segments),4)
                self.assertFalse(any("track_miter" in s.name or "shutter_" in s.name and "_miter_" in s.name for s in d.segments))
                c=compute_design_cost(item(series))
                for p in c["profiles"]:
                    if p["use"]=="track" or p["use"].startswith(("shutter_","interlock_")):
                        self.assertEqual(p["ends"],"90° / 90°")
                for row in c["cutSpecs"]:
                    if row["use"]=="track" or row["use"].startswith(("shutter_","interlock_")):
                        self.assertEqual((row["startAngle"],row["endAngle"]),(90,90))
                self.assertFalse(any("corner cleat" in h["name"].lower() for h in c["hardware"]))
                pack=build_quote_materials_list([item(series)],customer="Test")
                self.assertTrue(all(p["joint"]=="90° / 90°" for p in pack["lines"][0]["materials"]
                    if p["use"]=="track" or p["use"].startswith(("shutter_","interlock_"))))
    
    def test_domal_all_side_miter_separate_l_patti(self):
        for count,opening in ((2,"side"),(4,"center")):
            d=generate_job(2050,1970,"27mm_domal",track_count=2,glass_count=count,opening=opening).drawing
            self.assertTrue(d.metadata["motionAllMiterJoinery"])
            self.assertFalse(d.metadata["motionSquareJoinery"])
            self.assertEqual(sum(s.name.startswith("track_miter") for s in d.segments),4)
            self.assertFalse(any("_slim_butt_" in s.name for s in d.segments if "shutter_" in s.name))
            c=compute_design_cost(item("27mm_domal",count=count,opening=opening))
            for p in c.get("profiles",[]):
                if p["use"]=="track" or p["use"].startswith("shutter_"):
                    self.assertEqual(p["ends"],"45° / 45°")
                if p["use"].startswith("interlock_"):
                    self.assertEqual(p["ends"],"90° / 90°")
            if count == 2:
                self.assertTrue(c["geometryVerified"])
                self.assertTrue(any("corner cleat" in h["name"].lower() for h in c["hardware"]))
    
    def test_29mm_mixed_corner_angles_and_connector_quantities(self):
        for count,tracks,opening in ((2,2,"side"),(3,3,"side"),(4,2,"center")):
            with self.subTest(count=count):
                d=generate_job(2050,1970,"29mm_premium",track_count=tracks,glass_count=count,opening=opening).drawing
                self.assertTrue(d.metadata["motionInterlockSquareJoinery"])
                self.assertFalse(d.metadata["motionSquareJoinery"])
                self.assertTrue(any("_miter_" in s.name and s.name.startswith("shutter_") for s in d.segments))
                c=compute_design_cost(item("29mm_premium",count=count,tracks=tracks,opening=opening))
                v=[r for r in c["cutSpecs"] if r["use"]=="shutter_vertical"]
                self.assertTrue(all((x["startAngle"],x["endAngle"])==(45,45) for x in v))
                i=[r for r in c["cutSpecs"] if r["use"].startswith("interlock_")]
                self.assertTrue(all((x["startAngle"],x["endAngle"])==(90,90) for x in i))
                h=Counter((x["startAngle"],x["endAngle"]) for x in c["cutSpecs"] if x["use"]=="shutter_horizontal")
                self.assertEqual(h, Counter({(45,90):2,(90,45):2,(90,90):2}) if count==3 else
                                 Counter({(45,90):count,(90,45):count}))
                cleats=sum(x["qty"] for x in c["hardware"] if "Shutter corner cleat" in x["name"])
                butt=sum(x["qty"] for x in c["hardware"] if "Interlock connector" in x["name"])
                expected=(4,8) if count==3 else (2*count,2*count)
                self.assertEqual((cleats,butt),expected)

    def test_other_series_and_public_preview_unchanged(self):
        d=generate_job(2050,1970,"40mm_prestige",track_count=2,glass_count=2).drawing
        self.assertFalse(d.metadata["motionSquareJoinery"])
        self.assertFalse(d.metadata["motionInterlockSquareJoinery"])
        public=generate_job(2050,1970,"27mm_domal",track_count=2,glass_count=2,public_quote=True).drawing
        self.assertFalse(public.metadata["motionSquareJoinery"])
        c=compute_design_cost(item("29mm_premium"),public_quote=True)
        self.assertFalse(any(x.get("use")=="shutter_vertical" and x.get("startAngle")==45 for x in c["cutSpecs"]))
