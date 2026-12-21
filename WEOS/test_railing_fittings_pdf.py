"""PDF and estimate agree on mixed-width support counts."""
from io import BytesIO
import unittest
from unittest.mock import patch

from reportlab.pdfgen.canvas import Canvas

from WEOS.factory.railing_engine import compute_railing
from WEOS.factory.railing_pdf import draw_railing_elevation


class TestRailingFittingsPdf(unittest.TestCase):
    def test_pdf_supports_match_the_selected_system_and_pane_width(self):
        for support, expected in (("block", 5), ("bracket", 5), ("continuous", 0)):
            with self.subTest(support=support):
                cfg = {
                    "shape": "straight", "lengthMm": 2612, "heightMm": 1100,
                    "panels": 2, "panelSizesMm": [1100, 1500],
                    "wallStart": False, "wallEnd": False, "handrail": False,
                    "blocksPerGlass": 2, "extraBlocksAbove4Ft": 1,
                    "supportSystem": support,
                }
                quote = compute_railing(cfg)
                self.assertEqual(quote["pillarCount"], expected)
                sink = BytesIO()
                canvas = Canvas(sink)
                line = {"options": {"railing": cfg, "railingQuote": quote}}
                with patch("WEOS.factory.railing_pdf._draw_spigot_pdf") as hardware:
                    self.assertTrue(draw_railing_elevation(canvas, line, 0, 0, 330, 180))
                    self.assertEqual(hardware.call_count, expected)
                canvas.save()
                self.assertTrue(sink.getvalue().startswith(b"%PDF"))
