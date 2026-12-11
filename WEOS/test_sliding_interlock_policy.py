"""Regression for WEOS fabrication interlocks, meeting stile and customer print."""
from unittest import TestCase

from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory.customer_pdf_specs import selected_profile_rows
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.pipeline import generate_job
from WEOS.factory.marqt_pdf import render_marqt_pdf


def item(series="25mm_prestige", height=1200, tracks=2, glass=2, opening=None):
    return dict(product=series, sectionSeries=series, system="sliding",
                width=1600, height=height, qty=1, trackCount=tracks,
                glass="5mm_clear_toughened", glassShutters=glass,
                opening=opening or ("center" if glass == 4 and tracks < 4 else "side"))


class SlidingInterlockPolicy(TestCase):
    def test_live_quote_replaces_actual_profile_weight_coating_and_cost(self):
        line = item()
        reply = TestClient(app).post("/api/quote/live", json=line)
        self.assertEqual(reply.status_code, 200)
        cost = reply.json()["designCost"]
        profiles = [p for p in cost["profiles"] if p["use"].startswith("interlock")]
        self.assertEqual([(p["use"], p["pcs"], p["ends"]) for p in profiles],
                         [("interlock_slim", 2, "90° / 90°")])
        for cut in [c for c in cost["cutSpecs"] if c["use"].startswith("interlock")]:
            self.assertEqual((cut["startAngle"], cut["endAngle"]), (90, 90))
        same_dimensions_public = compute_design_cost(line, public_quote=True)
        self.assertEqual(same_dimensions_public["interlocks"]["renf"], 1)
        self.assertGreater(same_dimensions_public["aluminiumCost"], cost["aluminiumCost"])
        boundary = compute_design_cost(item(height=1524))
        self.assertEqual(boundary["interlocks"]["renf"], 1)

    def test_policy_is_not_series_specific(self):
        for series in ("27mm_domal", "29mm_premium", "35mm_gulf", "40mm_prestige"):
            with self.subTest(series=series):
                cost = compute_design_cost(item(series=series))
                self.assertEqual(cost["interlocks"]["slim"], 2)
                self.assertFalse(any(p["use"] == "interlock_renf" for p in cost["profiles"]))

    def test_four_glass_meeting_requires_two_or_three_tracks_and_center_closing(self):
        for tracks, glasses, opening, expected in ((2, 4, "center", 1), (3, 4, "center", 1),
                (4, 4, "center", 0), (3, 3, "side", 0), (2, 2, "center", 0),
                (3, 4, "side", 0)):
            with self.subTest(tracks=tracks, glasses=glasses, opening=opening):
                cost = compute_design_cost(item("40mm_prestige", tracks=tracks, glass=glasses, opening=opening))
                parts = [p for p in cost["profiles"] if p["use"] == "meeting"]
                self.assertEqual(len(parts), expected)
                if parts:
                    self.assertEqual(parts[0]["pcs"], 1)
                    self.assertGreater(parts[0]["amount"], 0)
        missing = compute_design_cost(item(glass=4))
        self.assertFalse(missing["costComplete"])
        self.assertTrue(any("Missing centre meeting profile" in e for e in missing["costIssues"]))
        self.assertFalse(any(p["use"] == "meeting" for p in missing["profiles"]))

    def test_drawing_and_customer_pdf_agree_on_shallow_interlocks(self):
        small = generate_job(1200, 1200, "25mm_prestige", glass_count=2, track_count=2).drawing
        tall = generate_job(1200, 1524, "25mm_prestige", glass_count=2, track_count=2).drawing
        self.assertEqual([i["depthMm"] for i in small.metadata["slidingInterlockEnds"]], [35.9, 35.9])
        self.assertEqual([i["depthMm"] for i in tall.metadata["slidingInterlockEnds"]], [85.9, 35.9])
        square = [s for s in small.segments if "_slim_butt_" in s.name]
        self.assertEqual(len(square), 2)
        self.assertTrue(all(s.start.x == s.end.x for s in square))

        import fitz
        line = item("40mm_prestige", tracks=3, glass=3)
        cost = compute_design_cost(line)
        profiles = selected_profile_rows(dict(line, designCost=cost), fixed=False, customer_only=True)
        frame = [(role, spec) for role, spec, _ in profiles if role == "Outer track"]
        self.assertEqual(len(frame), 1)
        with fitz.open(stream=render_marqt_pdf({}, {"customer":"Synthetic fixture",
                "lines":[dict(line, designCost=cost, sellingRate=1000)]}), filetype="pdf") as doc:
            printed = " ".join(page.get_text() for page in doc)
        self.assertIn("Outer track", printed)
        self.assertIn("Slim interlock", printed)
        for phrase in ("Reinforced interlock", "Meeting section", "Left and right vertical tracks"):
            self.assertNotIn(phrase, printed)
