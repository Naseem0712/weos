import unittest

from WEOS.factory.woodenmax_minimul import minimul_public_preview
from WEOS.factory.woodenmax_window_preview import locked_window_preview, woodenmax_window_options


class TestCoatedPublicEstimates(unittest.TestCase):
    def test_standard_and_texture_share_real_geometry_and_sell_rate(self):
        for page in ("domal-window-price", "3-track-sliding-window", "2-track-aluminium-window-price",
                     "4-track-sliding-window-price", "system-sliding-window-price",
                     "system-casement-window-price", "top-hung-casement-window"):
            with self.subTest(page=page):
                opts = {"stack_side": "left"} if page.startswith("4-track") else {}
                plain, textured = (locked_window_preview(page, 1828.8, 1524, "6mm_toughened", finish, qty=2, **opts)
                                   for finish in ("black", "black_texture"))
                self.assertGreater(textured["priceBeforeGst"]["lineTotal"], plain["priceBeforeGst"]["lineTotal"])
                self.assertEqual(textured["priceBeforeGst"]["lineTotal"], textured["priceBeforeGst"]["unitPrice"] * 2)
                self.assertIn("<svg", textured["previewSvg"])
                self.assertNotIn("coatingCost", textured)
                self.assertNotIn("perWindowCost", textured)

    def test_casement_window_hub_lists_only_real_casement_series(self):
        page = "aluminium-casement-window-price"
        self.assertEqual({x["id"] for x in woodenmax_window_options(page)["series"]},
                         {"50mm_casement_prestige", "40mm_casement_standard"})
        for series in ("50mm_casement_prestige", "40mm_casement_standard"):
            for opening in ("fixed", "side_hung_right", "top_hung"):
                res = locked_window_preview(page, 914.4, 1219.2, "6mm_toughened", "black_texture",
                                            series=series, opening=opening)
                self.assertEqual(res["opening"], opening)
                self.assertGreater(res["priceBeforeGst"]["lineTotal"], 0)
        with self.assertRaises(ValueError):
            locked_window_preview(page, 914.4, 1219.2, "6mm_toughened", "black", series="65mm")

    def test_minimul_echoes_configuration_and_charges_coating(self):
        plain, textured = (minimul_public_preview(width=2438.4, height=2438.4, qty=2, colour=finish)
                           for finish in ("black", "black_texture"))
        self.assertEqual(textured["finish"], "black_texture")
        self.assertEqual(textured["glass"], "10mm_toughened")
        self.assertEqual(textured["rollingMesh"], False)
        self.assertGreater(textured["priceBeforeGst"]["lineTotal"], plain["priceBeforeGst"]["lineTotal"])
        self.assertIn("<svg", textured["svg"])
        self.assertNotIn("perWindowCost", textured)
