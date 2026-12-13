"""Exterior fixed banks do not extend the main track in canvas or CAD."""
import unittest

from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string


class ExternalFrameDrawing(unittest.TestCase):
    def test_gulf_bottom_fixed_with_intrack_mesh(self):
        j = generate_job(1425, 1175, "35mm_gulf", track_count=3, mesh=True,
                         fixed_shutters=[1],
                         partitions=[dict(side="bottom", sizeMm=330, profileSeries="50mm_casement_prestige")])
        d = j.drawing
        self.assertEqual(d.metadata["mainModule"]["heightMm"], 845)
        self.assertEqual(d.metadata["partitions"][0]["widthMm"], 1425)
        self.assertAlmostEqual(d.metadata["partitions"][0]["glassWidthMm"], 1425 - 2 * 25.56, 1)
        rows = {p.name: p for p in d.polylines}
        self.assertEqual(min(point.y for point in rows["outer_frame"].points), 330)
        self.assertGreater(min(point.y for point in rows["track_inner"].points), 330)
        self.assertEqual(max(point.y for point in rows["fix_bottom_outer"].points), 330)
        shutters = d.metadata["shutters"]
        self.assertFalse(shutters[0]["operable"])
        self.assertTrue(shutters[1]["operable"])
        self.assertTrue(any(p["role"] == "mesh" for p in shutters))
        svg = render_svg_string(d)
        self.assertIn('data-weos-external-modules="v1"', svg)
        self.assertIn('>FIX 330<', svg)

    def test_left_and_top_modules_with_tube(self):
        j = generate_job(2000, 1400, "35mm_gulf", track_count=3, glass_count=3, partitions=[
            dict(side="left", sizeMm=400, profileSeries="50mm_casement_prestige",
                 connector=dict(faceMm=12, depthMm=75)),
            dict(side="top", sizeMm=300, profileSeries="40mm_casement_standard"),
        ])
        d = j.drawing
        self.assertEqual(d.metadata["mainModule"]["x0"], 400)
        self.assertEqual(d.metadata["mainModule"]["heightMm"], 1100)
        left = d.metadata["partitions"][0]
        self.assertEqual((left["widthMm"], left["heightMm"]), (388, 1100))
        self.assertEqual(d.metadata["partitions"][1]["widthMm"], 2000)
        rows = {p.name: p for p in d.polylines}
        self.assertEqual(min(point.x for point in rows["outer_frame"].points), 400)
        self.assertIn("fixed_interface_1", rows)
        svg = render_svg_string(d)
        self.assertIn('data-plan-module="main"', svg)
        self.assertIn('data-plan-module="fixed"', svg)


    def test_sliding_bay_contains_own_elevation(self):
        case_setup = {
            "bands": [{"panels": [
                {"role": "fix"},
                {"role": "sliding", "profileSeries": "35mm_gulf", "sliding": {
                    "trackCount": 3, "glassShutters": 2,
                    "connector": {"faceMm": 12, "depthMm": 75},
                }},
            ]}]
        }
        for host in ("40mm_casement_standard", "50mm_casement_prestige"):
            j = generate_job(2100, 1550, host, section_series=host, glass="5mm_clear_toughened",
                             system="casement", casement_layout=case_setup, glass_count=2)
            d = j.drawing
            bays = d.metadata.get("nestedSlidingBays") or []
            self.assertEqual(len(bays), 1, d.metadata)
            inner = bays[0]
            self.assertEqual(inner["adapterFaceMm"], 12)
            names = {p.name for p in d.polylines}
            self.assertIn(f'nested_slider_{inner["index"]}_outer_frame', names)
            self.assertIn(f'nested_slider_{inner["index"]}_track_inner', names)
            self.assertNotIn(f'fix_shutter_{inner["index"]}_glass', names)
            svg = render_svg_string(d)
            self.assertIn(">SLIDING<", svg)


if __name__ == "__main__":
    unittest.main()
