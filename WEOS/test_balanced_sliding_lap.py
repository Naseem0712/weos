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
                self.assertFalse(any(s.name in ("sliding_rear_lap","sliding_front_lap") for s in model.segments))
                self.assertFalse(any(p.name == f'shutter_{model.metadata["balancedSlidingLap"]["frontIndex"]}_outer'
                                     for p in model.polylines))
                svg = render_svg_string(model, annotations=True, include_plan=True)
                self.assertNotIn('data-weos-hidden-lap="true"', svg)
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

    def test_two_sliding_panes_share_lap_in_cost_and_factory_pdf(self):
        from io import BytesIO

        from pypdf import PdfReader

        from WEOS.api.server import _render_project_pdf
        from WEOS.factory.design_cost import compute_design_cost
        from WEOS.factory.materials_list import build_quote_materials_list

        line = dict(product="25mm_prestige", sectionSeries="25mm_prestige",
                    width=2050, height=1970, trackCount=2, glassShutters=2,
                    glass="8mm_toughened", system="sliding", qty=1, serial="W1")
        job = generate_job(2050, 1970, line["product"], track_count=2, glass_count=2)
        leaves = [row for row in job.drawing.metadata["shutters"] if row["role"] == "glass"]
        self.assertEqual(leaves[0]["widthMm"], leaves[1]["widthMm"])
        self.assertEqual(job.layout_meta["left_shutter_width"], 1016.5)
        self.assertEqual(job.layout_meta["right_shutter_width"], 1016.5)
        for settings in ({}, {"trackCount": 3, "meshShutters": 1, "mesh": True}):
            cost = compute_design_cost(dict(line, **settings))
            self.assertFalse(cost["geometryVerified"])
            self.assertEqual(cost["glass"]["panes"],
                             [{"widthMm": 910.5, "heightMm": 1778.0}] * 2)
            self.assertEqual(cost["glass"]["areaSft"], 34.851)

        # The actual factory PDF route must replace the old glass geometry,
        # including when the item being re-exported still has an older cost.
        old_line = dict(line, designCost={"glass": {"panes": [
            {"widthMm": 879, "heightMm": 1778}, {"widthMm": 942, "heightMm": 1778},
        ]}})
        pdf = _render_project_pdf({"lines": [old_line], "customer": "Workshop test"},
                                  "DEMO", "factory", read_only=True)
        content = " ".join(p.extract_text() for p in PdfReader(BytesIO(pdf.body)).pages)
        self.assertIn("Pane 1: 910.5 x 1778 mm", content)
        self.assertIn("Pane 2: 910.5 x 1778 mm", content)
        self.assertIn("34.851 sq ft", content)
        self.assertIn("Verify against the actual profile", content)
        self.assertNotIn("879 x 1778", content)
        pack = build_quote_materials_list([old_line], customer="Workshop test")
        self.assertEqual([(x["widthMm"], x["heightMm"], x["pieces"]) for x in pack["glassPanes"]],
                         [(910.5, 1778, 2)])

    def test_four_shutter_layout_keeps_existing_geometry(self):
        job = generate_job(2400, 1500, "40mm_prestige", track_count=4, glass_count=4, opening="side")
        self.assertEqual(len(job.drawing.metadata["shutters"]), 4)
        self.assertNotIn("balancedSlidingLap", job.drawing.metadata)

    def test_four_shutters_only_draw_front_butt_at_each_staggered_joint(self):
        for tracks, opening, side, expected in (
            (2, "center", "right", 2),
            (3, "center", "right", 2),
            (4, "side", "right", 3),
            (4, "side", "left", 3),
        ):
            with self.subTest(tracks=tracks, opening=opening, side=side):
                model = generate_job(2050, 1970, "40mm_prestige", track_count=tracks,
                                     glass_count=4, opening=opening, opening_side=side).drawing
                laps = model.metadata["fourShutterLaps"]
                self.assertEqual(len(laps), expected)
                names = {s.name: s for s in model.segments}
                self.assertEqual("interlock_center" in names, tracks < 4)
                for lap in laps:
                    front = f'shutter_{lap["frontIndex"]}'
                    back = f'shutter_{lap["rearIndex"]}'
                    corners = {"left": ("bl", "tl"), "right": ("br", "tr")}
                    for corner in corners[lap["frontSide"]]:
                        joint = names[f"{front}_slim_butt_{corner}"]
                        self.assertEqual(joint.start.x, joint.end.x)
                        self.assertNotIn(f"{front}_miter_{corner}", names)
                    for corner in corners[lap["rearSide"]]:
                        self.assertNotIn(f"{back}_miter_{corner}", names)
                        self.assertNotIn(f"{back}_slim_butt_{corner}", names)
                    for prefix in (front, back):
                        rail = names[f"{prefix}_outer_top"]
                        self.assertIn(lap["frontEdge"], (rail.start.x, rail.end.x))

    def test_four_shutter_render_is_only_presentation(self):
        from unittest.mock import patch

        for mesh in (0, 2):
            args = dict(width=2050, height=1970, product_id="25mm_prestige", track_count=2 + bool(mesh),
                        glass_count=4, mesh_count=mesh, opening="center")
            new = generate_job(**args)
            with patch("WEOS.factory.geometry_engine._four_shutter_elevation",
                       side_effect=lambda layout, cards: (layout, [])):
                old = generate_job(**args)
            self.assertEqual(new.layout_meta, old.layout_meta)
            self.assertEqual(new.glass, old.glass)
            self.assertEqual(new.cut_list, old.cut_list)
            self.assertEqual(len(new.drawing.metadata["shutters"]), 4 + mesh)

    def test_preview_and_fresh_pdf_refresh_an_old_four_shutter_drawing(self):
        from fastapi.testclient import TestClient
        from WEOS.api.main import app
        from WEOS.factory.marqt_pdf import _line_canvas_svg
        from WEOS.factory.svg_export import is_stale_four_shutter_svg

        line = dict(product="25mm_prestige", sectionSeries="25mm_prestige",
                    width=2050, height=1970, trackCount=2, glassShutters=4,
                    system="sliding", opening="center", glass="5mm_clear_toughened")
        reply = TestClient(app).post("/api/preview", json=line)
        self.assertEqual(reply.status_code, 200)
        svg = reply.json()["svg"]
        self.assertEqual(ElementTree.fromstring(svg).get("data-weos-four-lap"), "v1")
        old_svg = svg.replace('data-weos-four-lap="v1" ', "", 1)
        self.assertTrue(is_stale_four_shutter_svg(old_svg))
        self.assertIn('data-weos-four-lap="v1"', _line_canvas_svg(dict(line, preview={"svg": old_svg})))
