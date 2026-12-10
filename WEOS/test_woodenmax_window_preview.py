import unittest
from unittest.mock import patch

from WEOS.factory.woodenmax_window_preview import customer_price, domal_preview, locked_window_preview


class WindowPreviewTests(unittest.TestCase):
    def test_sizes_and_track_layouts_do_not_publish_incomplete_prices(self):
        for tracks, width, height in [(2, 1524, 1219.2), (3, 1828.8, 1524)]:
            with self.subTest(tracks=tracks):
                r = domal_preview(width, height, tracks, "6mm_toughened", "black", 2)
                self.assertEqual((r["trackCount"], r["glassShutters"], r["meshShutters"]), (tracks, 2, tracks - 2))
                self.assertEqual((r["widthMm"], r["heightMm"]), (width, height))
                self.assertIn("<svg", r["previewSvg"])
                self.assertIsNone(r["priceBeforeGst"])
                self.assertNotIn("costIssues", r)

    def test_page_binding_runs_real_engine(self):
        for page, series, tracks in (
            ("domal-window-price", "27mm_domal", 2),
            ("3-track-sliding-window", "27mm_domal", 3),
            ("aluminium-sliding-window", "29mm_premium", 2),
            ("system-sliding-window-price", "35mm_gulf", 2),
        ):
            with self.subTest(page=page):
                r = locked_window_preview(page, 1828.8, 1524, "6mm_toughened", "white")
                self.assertEqual((r["product"], r["trackCount"], r["glassShutters"], r["meshShutters"]),
                                 (series, tracks, 2, tracks - 2))
                self.assertIsNone(r["priceBeforeGst"])
                self.assertIn("<svg", r["previewSvg"])
        with self.assertRaises(ValueError):
            locked_window_preview("4-track-sliding-window-price", 1800, 1200, "6mm_toughened", "black")

    def test_dgu_not_implicitly_substituted(self):
        with self.assertRaises(ValueError):
            domal_preview(1500, 1200, 2, "dgu_5_8_5", "black", 1)

    def test_exact_markup_ignores_engine_profit(self):
        self.assertEqual(customer_price(100.13, 3), {"unitPrice": 200.26, "lineTotal": 600.78})
        with patch("WEOS.factory.woodenmax_window_preview.load_product", return_value={
            "sectionSeries": "27mm_domal", "catalogue": {"trackOptions": [2]}, "woodenmaxVerifiedOptions": ["2:6mm_toughened:black"]
        }), patch("WEOS.factory.woodenmax_window_preview._render_preview", return_value={
            "svg": "<svg/>", "trackCount": 2, "glassShutters": 2, "meshShutters": 0,
        }), patch("WEOS.factory.woodenmax_window_preview.compute_design_cost", return_value={
            "costComplete": True, "geometryVerified": True, "perWindowCost": 100.13, "unitTotal": 250,
        }):
            self.assertEqual(domal_preview(1500, 1200, 2, "6mm_toughened", "black", 3)["priceBeforeGst"],
                             {"unitPrice": 200.26, "lineTotal": 600.78})
