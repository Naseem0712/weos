from unittest import TestCase
from xml.etree import ElementTree as ET
from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string, is_stale_sliding_joint_svg
from WEOS.factory.design_cost import compute_design_cost

class EqualFrameTest(TestCase):
    def test_domal_visible_and_open_miters_have_equal_face(self):
        for count,mesh,tracks,opening in [(2,0,2,"side"),(2,1,3,"side"),(4,0,2,"center"),(3,0,3,"side")]:
            d=generate_job(2050,1970,"27mm_domal",track_count=tracks,glass_count=count,mesh_count=mesh,opening=opening).drawing
            for seg in d.segments:
                if "miter" in seg.name and seg.name.startswith(("shutter_", "track_")):
                    self.assertAlmostEqual(abs(seg.start.x-seg.end.x),abs(seg.start.y-seg.end.y),places=2,msg=seg.name)
            if count==2 and not mesh:
                for sh in d.metadata["shutters"]:
                    face=d.metadata["motionFullGlass"][sh["index"]]
                    self.assertAlmostEqual(face[0]-sh["x0"],face[1]-sh["y0"],places=1)
                    self.assertAlmostEqual(sh["x1"]-face[2],sh["y1"]-face[3],places=1)
            root=ET.fromstring(render_svg_string(d))
            for sash in root.findall(".//*[@data-window-full-sash]"):
                for line in sash.findall("{*}line")[:4]:
                    self.assertAlmostEqual(abs(float(line.get("x1"))-float(line.get("x2"))),
                                           abs(float(line.get("y1"))-float(line.get("y2"))),places=1)

    def test_29_mesh_exposed_slim_joint_retains_native_section(self):
        d=generate_job(2050,1970,"29mm_premium",track_count=3,glass_count=2,mesh_count=1).drawing
        idx=d.metadata["balancedSlidingLap"]["frontIndex"]
        joints=[s for s in d.segments if s.name.startswith(f"shutter_{idx}_slim_butt_")]
        self.assertEqual(len(joints),2)
        self.assertTrue(all(j.start.x==j.end.x for j in joints))
        c=compute_design_cost(dict(product="29mm_premium",sectionSeries="29mm_premium",system="sliding",
            width=2050,height=1970,glass="5mm_clear_toughened",qty=1,trackCount=3,glassShutters=2,meshShutters=1))
        self.assertEqual(sum(p["pcs"] for p in c["profiles"] if p["use"]=="interlock_slim"),1)
        self.assertTrue(any(p["use"]=="interlock_renf" for p in c["profiles"]))
        self.assertTrue(all("29mm_premium" in row.get("sectionId","") for row in c["cutSpecs"] if row["use"].startswith("interlock_")))

    def test_full_art_consistent_fill_and_corner_policy(self):
        for series in ("25mm_prestige","27mm_domal","29mm_premium","35mm_gulf","35mm_prestige","40mm_prestige","minimul"):
            for n,m,t in [(2,0,2),(2,1,3),(4,0,2)]:
                d=generate_job(2050,1970,series,track_count=t,glass_count=n,mesh_count=m,opening="center" if n==4 else "side").drawing
                svg=render_svg_string(d)
                root=ET.fromstring(svg)
                art=root.find(".//*[@data-window-full-art]")
                if art is None: continue
                self.assertEqual(root.get("data-weos-motion-linework"),"v1")
                self.assertTrue(is_stale_sliding_joint_svg({"sectionSeries":series},svg.replace('data-weos-motion-linework="v1" ','')))
                for sh in art:
                    self.assertEqual(sh.findall("{*}rect")[1].get("fill"),"#ecf4f9")
                    if series in ("35mm_gulf","35mm_prestige"):
                        self.assertTrue(all(j.get("x1")==j.get("x2") for j in sh.findall("{*}line")[:4]))
