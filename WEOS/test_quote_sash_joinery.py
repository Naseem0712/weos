from unittest import TestCase
from xml.etree import ElementTree as ET

from WEOS.factory.marqt_pdf import _line_canvas_svg
from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string
from WEOS.factory.window_specs import short_window_spec_rows


class QuoteSashJoineryTest(TestCase):
    def test_equal_closed_pair_and_independent_glass_play_behind_mesh(self):
        for side in ("left", "right"):
            job = generate_job(1200, 600, "29mm_premium", track_count=3,
                               glass_count=2, mesh=True, mesh_count=1, opening_side=side)
            model = job.drawing
            a, b = [s for s in model.metadata["shutters"] if s["role"] == "glass"]
            self.assertAlmostEqual(a["x1"]-a["x0"], b["x1"]-b["x0"], places=1)
            self.assertIn("balancedSlidingLap", model.metadata)
            self.assertFalse(any("rear_lap" in (s.name or "") for s in model.segments))
            svg = render_svg_string(model)
            root = ET.fromstring(svg)
            art = root.find(".//*[@data-window-full-art]")
            self.assertEqual(art.get("display"), "none")
            self.assertEqual(len(art.findall(".//*[@data-window-full-sash]")), 2)
            self.assertTrue(all(len(g.findall("{*}rect")) == 2 for g in art))
            self.assertIsNotNone(root.find(".//*[@data-mesh-plate]"))
            self.assertIsNotNone(root.find(".//*[@data-motion-part='m2']//*[@data-mesh-plate]"))
            self.assertNotIn("data-window-full-art", render_svg_string(model, style="pdf"))
            self.assertNotIn("data-window-full-art", _line_canvas_svg({"preview": {"svg": svg}}))

    def test_fixed_clip_butts_only_on_fixed_lite(self):
        job = generate_job(1800, 2200, "40mm_casement_standard", system="casement",
                           glass_count=2, casement_panels=[{"role":"openable"}, {"role":"fix"}])
        clips = [s for s in job.drawing.segments if "clip_butt" in s.name]
        self.assertEqual(len(clips), 4)
        self.assertTrue(all(s.name.startswith("fix_shutter_") and s.start.x==s.end.x for s in clips))

    def test_fixed_clip_verticals_reach_ends_and_horizontals_fit_between(self):
        job = generate_job(1085, 2200, "40mm_casement_standard", system="casement",
                           glass_count=1, casement_panels=[{"role":"fix"}],
                           section_sizes={"outerFrame": 50, "glassClip": 50})
        model = job.drawing
        segs = [s for s in model.segments if "_clip_butt_" in s.name]
        self.assertEqual(len(segs), 4)
        glass = next(p for p in model.polylines if p.name == "fix_shutter_0_glass")
        x0, x1 = min(p.x for p in glass.points), max(p.x for p in glass.points)
        y0, y1 = min(p.y for p in glass.points), max(p.y for p in glass.points)
        self.assertEqual({s.start.x for s in segs}, {x0, x1})
        self.assertTrue(all(s.start.x == s.end.x for s in segs))
        miter_ends = [s.end for s in model.segments if s.name.startswith("frame_miter")]
        lo, hi = min(e.y for e in miter_ends), max(e.y for e in miter_ends)
        self.assertEqual({(s.start.y, s.end.y) for s in segs}, {(lo, y0), (y1, hi)})
        self.assertTrue(all(s.start.x != s.end.x and s.start.y != s.end.y
                            for s in model.segments if s.name.startswith("frame_miter")))

    def test_customer_mesh_specs_distinguish_bundled_and_paid(self):
        line = dict(product="29mm_premium", width=1200, height=600, qty=40, system="sliding",
                    mesh=True, glassShutters=2, meshShutters=1, trackCount=3, meshRate=153.25,
                    layout={"panels":[{"role":"mesh","widthMm":549,"heightMm":500}]})
        mesh = dict(short_window_spec_rows(line))["MESH"]
        self.assertIn("1 mesh shutter · 549 × 500 mm · 2.95 sq ft/unit", mesh)
        self.assertIn("Included in window price", mesh)
        self.assertNotIn("153.25", mesh)
        rolling = dict(short_window_spec_rows(dict(line, meshType="rolling", meshRate=450)))["MESH"]
        self.assertIn("7.75 sq ft/unit", rolling)
        self.assertIn("450.00", rolling)
        self.assertIn("included", rolling)
