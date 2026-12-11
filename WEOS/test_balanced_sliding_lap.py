from unittest import TestCase
from xml.etree import ElementTree

from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string


class BalancedSlidingLapTest(TestCase):
    def test_weos_equal_sashes_and_visible_behind_edge(self):
        for series in ("25mm_prestige", "minimul", "29mm_premium", "40mm_prestige"):
            with self.subTest(series=series):
                job = generate_job(1200, 1200, series, track_count=2, glass_count=2)
                model = job.drawing
                left, right = model.metadata["shutters"]
                self.assertAlmostEqual(left["x1"]-left["x0"], right["x1"]-right["x0"], places=1)
                self.assertEqual(left["widthMm"], right["widthMm"])
                self.assertEqual(left["glassWidthMm"], right["glassWidthMm"])
                self.assertGreater(left["x1"], right["x0"])
                self.assertNotEqual(left["depth"], right["depth"])
                self.assertTrue(any(s.name == "sliding_rear_lap" for s in model.segments))
                lap = model.metadata["balancedSlidingLap"]
                front = next(s for s in model.segments if s.name == "sliding_front_lap")
                self.assertAlmostEqual(front.start.x, lap["frontEdge"])
                self.assertLess(front.end.y-front.start.y, left["y1"]-left["y0"])
                # No extra vertical line on the head/sill at the drawn leading
                # edge (the two red marks in the supplied screenshot).
                self.assertEqual([s for s in model.segments
                                  if abs(s.start.x-lap["frontEdge"]) < .01
                                  and abs(s.end.x-lap["frontEdge"]) < .01],[front])
                self.assertFalse(any(p.name == f'shutter_{lap["frontIndex"]}_outer' for p in model.polylines))
                svg = render_svg_string(model, annotations=True, include_plan=True)
                self.assertIn('data-weos-hidden-lap="true"', svg)
                ElementTree.fromstring(svg)

    def test_drawing_only_does_not_touch_engineering_placement_or_public_quote(self):
        params = dict(width=1200,height=1200,product_id="25mm_prestige",track_count=2,glass_count=2,
                      glass="5mm_clear_toughened")
        a = generate_job(**params)
        b = generate_job(**params, public_quote=True)
        self.assertEqual(a.layout_meta, b.layout_meta)
        self.assertEqual(a.glass, b.glass)
        self.assertEqual(a.cut_list, b.cut_list)
        self.assertIn("balancedSlidingLap", a.drawing.metadata)
        self.assertNotIn("balancedSlidingLap", b.drawing.metadata)

    def test_four_shutter_layout_keeps_existing_geometry(self):
        job = generate_job(2400, 1500, "40mm_prestige", track_count=4, glass_count=4, opening="side")
        self.assertEqual(len(job.drawing.metadata["shutters"]), 4)
        self.assertNotIn("balancedSlidingLap", job.drawing.metadata)
