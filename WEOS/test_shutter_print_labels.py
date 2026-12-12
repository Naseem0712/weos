"""Printed shutter IDs must remain within their own panel and off the plan rails."""
from unittest import TestCase

import fitz

from WEOS.factory.marqt_pdf import render_marqt_pdf


class ShutterPrintLabelsTest(TestCase):
    def test_quote_pdf_ids_clear_of_each_other_and_track_lines(self):
        for width, tracks, shutters, mesh, mode in (
            (2050, 3, 4, 2, "center"),
            (2050, 2, 4, 0, "center"),
            (1800, 2, 2, 0, "side"),
            (1200, 3, 4, 2, "center"),
        ):
            with self.subTest(width=width, tracks=tracks, shutters=shutters, mesh=mesh):
                line = dict(
                    product="25mm_prestige", sectionSeries="25mm_prestige",
                    system="sliding", width=width, height=1970, qty=2,
                    trackCount=tracks, glassShutters=shutters, meshShutters=mesh,
                    opening=mode, glass="6mm_clear_toughened", sellingRate=1000,
                )
                data = render_marqt_pdf({}, {"customer": "Test Customer", "lines": [line]})
                with fitz.open(stream=data, filetype="pdf") as doc:
                    page = next(p for p in doc if p.search_for(f"S{shutters}"))
                    plan_boxes = [
                        draw["rect"] for draw in page.get_drawings()
                        if abs(draw["rect"].height - 16) < 0.02 and draw["rect"].width > 25
                        and any(item[0] == "re" for item in draw["items"])
                    ]
                    self.assertTrue(plan_boxes)
                    for idx in range(1, shutters + 1):
                        above, below = sorted(page.search_for(f"S{idx}"), key=lambda rect: rect.y0)
                        self.assertLess(above.y1, below.y0)
                        self.assertFalse(page.search_for(f"A{idx}"))
                        self.assertTrue(any(
                            rect.y1 < below.y0 and rect.x0 < below.x0 < below.x1 < rect.x1
                            for rect in plan_boxes
                        ))
                    for idx in range(shutters, 1, -1):
                        for a, b in zip(page.search_for(f"S{idx}"), page.search_for(f"S{idx-1}")):
                            self.assertLess(a.x1, b.x0)
                    self.assertEqual(bool(page.search_for("M1")), bool(mesh))
                    self.assertFalse(page.search_for("M1 MESH"))
                    # Keep the category label in the text schedule, not inside any lite.
                    plan_top = min(rect.y0 for rect in plan_boxes)
                    self.assertTrue(all(rect.y0 > plan_top for rect in page.search_for("SLIDING")))
