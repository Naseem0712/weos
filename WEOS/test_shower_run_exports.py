"""Run-based shower API, customer drawing and shop schedule agree."""
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from WEOS.api.server import app
from WEOS.factory.marqt_pdf import _spec_rows
from WEOS.factory.shower_cad_pdf import draw_shower_cad_board
from WEOS.factory.shower_engine import shower_svg
from WEOS.factory.shower_workshop import shower_workshop_row


class ShowerRunExportsTest(TestCase):
    def test_api_customer_and_workshop_agree_on_independent_sides(self):
        cfg = {
            "showerDesigner": True, "shape": "L", "frameKind": "profile",
            "heightMm": 2100, "returnSide": "right", "handle": False,
            "showerRuns": [
                {"panels": [{"role": "fix", "widthMm": 850}], "wallHeightMm": 950, "wallWidthMm": 850},
                {"panels": [{"role": "sliding", "widthMm": 700}], "bottomGapMm": 20},
            ],
        }
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value="36AAAPA0000A1ZA"), \
                patch("WEOS.factory.platform_usage.owner_gst", return_value=None):
            response = TestClient(app).post("/api/shower/quote", json=cfg,
                                            headers={"X-WEOS-Session": "shower-fixture"})
        self.assertEqual(response.status_code, 200, response.text[:350])
        q = response.json()["quote"]
        self.assertEqual(q["widthMm"], 850)
        self.assertEqual(q["depthMm"], 700)
        self.assertEqual(q["showerRuns"][1]["trackLengthMm"], 1400)
        line = dict(product="shower_partition", system="shower", width=q["widthMm"],
                    height=q["heightMm"], qty=1, options=dict(shower=cfg, showerQuote=q))
        specs = dict(_spec_rows(line))
        self.assertIn("existing wall 850 × 950 mm", specs["SIDE A"])
        self.assertIn("Sliding 700", specs["SIDE B"])
        self.assertIn("track 1400 mm", specs["SIDE B"].replace(",", ""))
        self.assertIn("700 mm extension", specs["SIDE B"])
        board = shower_svg(cfg, quote=q, for_pdf=True)
        output = BytesIO()
        canvas = Canvas(output)
        self.assertTrue(draw_shower_cad_board(canvas, board, 20, 350, 550, 400))
        canvas.save()
        self.assertTrue(output.getvalue().startswith(b"%PDF"))
        workshop = shower_workshop_row(line, cfg, include_elevations=True)
        self.assertEqual([("Return", 1400)], [(r["position"], r["lengthMm"])
                         for r in workshop["materials"] if r["key"] == "track"])
        self.assertTrue(any("existing wall" in note for note in workshop["showerSiteNotes"]))
