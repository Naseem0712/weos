"""Native drawing regression: shared meeting seam is interactive artwork, not a mullion."""
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET

from WEOS.factory.geometry_engine import build_drawing
from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string


def rows(root):
    return {
        key: tuple(map(float, vals))
        for key, *vals in (r.split() for r in root.get("data-motion-layout", "").split("|") if r)
    }


class FourShutterMotionTest(TestCase):
    def test_actual_two_track_centre_windows_do_not_keep_shared_seam_in_opening(self):
        for series, tracks in (("minimul", 2), ("40mm_prestige", 2), ("40mm_prestige", 3),
                               ("29mm_premium", 2), ("25mm_prestige", 2)):
            with self.subTest(series=series, tracks=tracks):
                job = generate_job(4100, 2400, series, track_count=tracks, glass_count=4, opening="center")
                root = ET.fromstring(render_svg_string(job.drawing, annotations=True, include_plan=True))
                self.assertEqual(root.get("data-weos-four-motion"), "v2")
                seams = [n for n in root.iter() if n.get("data-motion-slide-meeting")]
                self.assertEqual(len(seams), 1)
                seam = seams[0]
                self.assertEqual(seam.get("data-motion-slide-meeting"), "w1 w2")
                self.assertIsNone(seam.get("visibility"))  # closed by default
                self.assertEqual(seam.get("x1"), seam.get("x2"))
                self.assertNotEqual(seam.get("y1"), seam.get("y2"))
                motion = rows(root)
                a,b,travel,_ = motion["w1"]
                c,d,right_travel,_ = motion["w2"]
                self.assertLess(travel, 0)
                self.assertGreater(right_travel, 0)
                # actual centre clearance after both physical sash offsets
                clear=(c+right_travel)-(b+travel)
                self.assertGreater(clear, 0)
                self.assertGreater(sum(n.get("data-motion-part")=="w1" for n in root.iter()),1)
                self.assertGreater(sum(n.get("data-motion-part")=="w2" for n in root.iter()),1)
                pdf=ET.fromstring(render_svg_string(job.drawing, style="pdf", annotations=True, include_plan=True))
                self.assertFalse(any(n.get("data-motion-slide-meeting") for n in pdf.iter()))
                self.assertNotIn("data-weos-four-motion",pdf.attrib)
                self.assertEqual(sum(s.name=="interlock_center" for s in job.drawing.segments),1)

    def test_unique_track_and_non_four_window_not_marked_as_shared_meeting(self):
        for tracks,count,opening in ((4,4,"center"),(4,4,"side"),(2,2,"center"),(3,3,"side")):
            with self.subTest(tracks=tracks,count=count,opening=opening):
                job=generate_job(4100,2400,"40mm_prestige",track_count=tracks,glass_count=count,opening=opening)
                root=ET.fromstring(render_svg_string(job.drawing, annotations=True, include_plan=True))
                self.assertFalse(any(n.get("data-motion-slide-meeting") for n in root.iter()))
                self.assertEqual(root.get("data-weos-four-motion"),"v2" if count==4 else None)

    def test_four_independent_tracks_assign_paired_reinforced_outside_and_slim_inside(self):
        # Inject the corrected six-member selection into *drawing only*; the
        # production BOM/costing change is separately owned by the cost engine.
        # The native pipeline and layouts still run without alteration.
        for opening in ("side","center"):
            with self.subTest(opening=opening):
                args=dict(width=4100,height=2400,product_id="40mm_prestige",
                          track_count=4,glass_count=4,opening=opening)
                base=generate_job(**args)
                def corrected_drawing(*args,**kwargs):
                    cards={k: dict(v,qty=3) for k,v in kwargs["interlock_cards"].items()}
                    self.assertTrue(all(card.get("section") for card in cards.values()))
                    return build_drawing(*args,**dict(kwargs,interlock_cards=cards))
                with patch("WEOS.factory.pipeline.build_drawing",side_effect=corrected_drawing):
                    job=generate_job(**args)
                ends={(e["index"],e["side"]):e for e in job.drawing.metadata["slidingInterlockEnds"]}
                self.assertEqual(len(ends),6)
                self.assertEqual(sum(e["kind"]=="slim" for e in ends.values()),3)
                self.assertEqual(sum(e["kind"]=="renf" for e in ends.values()),3)
                glass=sorted(job.drawing.metadata["shutters"],key=lambda p:p["nomX0"])
                for left,right in zip(glass,glass[1:]):
                    for p,side,other in ((left,"right",right),(right,"left",left)):
                        self.assertEqual(ends[p["index"],side]["kind"],"renf" if p["depth"]>other["depth"] else "slim")
                self.assertEqual(base.layout_meta,job.layout_meta)
                self.assertEqual(base.glass,job.glass)
                self.assertEqual(base.cut_list,job.cut_list)
                self.assertEqual(base.bom,job.bom)

    def test_four_track_side_stack_has_full_physical_travel_both_directions(self):
        for direction in ("left","right"):
            job=generate_job(4100,2400,"40mm_prestige",track_count=4,glass_count=4,
                             opening="side",opening_explicit=True,opening_side=direction)
            root=ET.fromstring(render_svg_string(job.drawing,annotations=True,include_plan=True))
            self.assertEqual(root.get("data-motion-stack"),"four-track")
            motion=rows(root)
            self.assertEqual(sum(abs(v[2])>1 for v in motion.values()),3)
            shifted=[(a+travel,b+travel) for a,b,travel,_ in motion.values()]
            span=max(b for _,b in shifted)-min(a for a,_ in shifted)
            self.assertLess(span,1100)
        for track,opening in ((2,"center"),(3,"side"),(4,"center")):
            root=ET.fromstring(render_svg_string(generate_job(4100,2400,"40mm_prestige",
                track_count=track,glass_count=4,opening=opening).drawing,annotations=True,include_plan=True))
            self.assertNotEqual(root.get("data-motion-stack"),"four-track")
