import copy
import unittest

from WEOS.factory.pipeline import generate_job
from WEOS.factory.svg_export import render_svg_string
from WEOS.factory.c50_workshop import build_casement_workshop_plan
from WEOS.factory.design_cost import compute_design_cost


SLIDER = {
    "role": "sliding",
    "profileSeries": "35mm_gulf",
    "sliding": {
        "trackCount": 2, "glassShutters": 2,
        "connector": {"faceMm": 25, "depthMm": 75, "ratePerM": 400,
                      "weightKgPerM": 1.4, "stockLengthMm": 4876.8, "coatingPerM": 30},
    },
}


class CasementSlidingVisualTest(unittest.TestCase):
    def drawing(self, panels, **kw):
        return generate_job(1600, 2100, "50mm_casement_prestige",
                            section_series="50mm_casement_prestige", system="casement",
                            glass="10mm_toughened", glass_count=2,
                            casement_layout={"bands":[{"panels":panels}]},
                            drawing_only=True, **kw).drawing

    def test_legacy_fixed_mask_does_not_turn_slider_into_a_fixed_lite(self):
        d = self.drawing([{"role":"fix"}, SLIDER], fixed_shutters="1,2")
        bays = d.metadata.get("nestedSlidingBays") or []
        self.assertEqual(len(bays), 1)
        self.assertEqual(bays[0]["position"], "R1P2")
        self.assertIn(">SLIDING<", render_svg_string(d, annotations=True))
        self.assertNotIn(f"fix_shutter_{bays[0]['index']}_glass", [p.name for p in d.polylines])

    def test_local_lower_slider_uses_its_own_clear_dimensions_in_design_and_cost(self):
        panels = [{"role":"fix","widthMm":720}, {"role":"fix","widthMm":720,"subdivision":{
            "axis":"horizontal","children":[{"role":"door","handleSide":"right"}, copy.deepcopy(SLIDER)],
        }}]
        line = {"product":"50mm_casement_prestige","sectionSeries":"50mm_casement_prestige",
                "system":"casement","width":1600,"height":2100,
                "colour":"white","glass":"10mm_toughened",
                "casementLayout":{"bands":[{"panels":panels}]}}
        shop = build_casement_workshop_plan(line, mixed_host=True)
        d = self.drawing(panels, fixed_shutters="1,3")
        add = d.metadata["nestedSlidingBays"][0]
        child = shop["slidingBays"][0]
        self.assertEqual((add["position"],child["position"]),("R1P2.2","R1P2.2"))
        self.assertAlmostEqual(add["widthMm"],child["widthMm"]-50)
        self.assertAlmostEqual(add["heightMm"],child["heightMm"]-50)
        cost = compute_design_cost(line)
        self.assertEqual([(m["position"],m["widthMm"],m["heightMm"]) for m in cost["mixedModules"]],
                         [("R1P2.2",add["widthMm"],add["heightMm"])])
        self.assertEqual(sum("R1P2 local transom" == c["sides"] for c in shop["cuts"]),1)

    def test_public_calculator_entry_gets_valid_svg_for_legacy_mask(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        draft = {"product":"50mm_casement_prestige","sectionSeries":"50mm_casement_prestige",
                 "system":"casement","width":1600,"height":2100,"glass":"10mm_toughened",
                 "glassShutters":2,"fixShutters":"1,2",
                 "casementLayout":{"bands":[{"panels":[{"role":"fix"},SLIDER]}]}}
        with TestClient(app) as client:
            response = client.post("/api/preview",json=draft)
            self.assertEqual(response.status_code,200,response.text[:500])
            self.assertIn(">SLIDING<", response.json()["svg"])

    def test_fixed_side_has_no_sash_seat_line_but_edges_and_clip_stay(self):
        for panels in ([{"role":"fix"},{"role":"fix"}],
                       [{"role":"fix"},{"role":"openable"}]):
            with self.subTest(panels=panels):
                segments = {s.name for s in self.drawing(panels).segments}
                self.assertTrue(any(n.startswith("mullion_1_L_") for n in segments),segments)
                self.assertFalse(any(n.startswith("mullion_1_body_L") for n in segments),segments)
                self.assertTrue(any("clip_butt" in n for n in segments),segments)
        names = {s.name for s in self.drawing([{"role":"fix"},{"role":"fix"}]).segments}
        self.assertFalse(any("mullion_1_body" in n for n in names),names)
        self.assertTrue(any(n.startswith("mullion_1_R_") for n in names),names)


if __name__ == "__main__":
    unittest.main()
