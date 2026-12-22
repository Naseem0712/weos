import unittest
from WEOS.factory.design_cost import compute_design_cost
from unittest.mock import patch

from WEOS.factory.woodenmax_window_preview import (
    FOUR_TRACK_BUDGET_MARKUP, customer_price, domal_preview, locked_window_preview,
)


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
            with self.subTest(page=page), patch(
                "WEOS.factory.woodenmax_window_preview.compute_design_cost",
                wraps=compute_design_cost,
            ) as price_calc:
                r = locked_window_preview(page, 1828.8, 1524, "6mm_toughened", "white", 2)
                self.assertEqual((r["product"], r["trackCount"], r["glassShutters"], r["meshShutters"]),
                                 (series, tracks, 2, tracks - 2))
                self.assertEqual(r["priceBasis"], "indicative")
                self.assertIn("<svg", r["previewSvg"])
                self.assertNotIn("perWindowCost", r)
                args, kw = price_calc.call_args
                cost = compute_design_cost(*args, **kw)
                self.assertEqual((cost["labourPerSft"], cost["installationPerSft"]),
                                 (80, 20) if series == "27mm_domal" else (120, 30))
                expected_cost = cost["perWindowCost"]
                self.assertEqual(r["priceBeforeGst"], customer_price(expected_cost, 2))
                if tracks == 3:
                    self.assertTrue(any("Mesh is included" in s for s in r["priceNotes"]))

    def test_four_track_budget_uses_unmarked_matching_three_track_cost_without_geometry(self):
        results = []
        for glass in ("6mm_toughened", "8mm_toughened"):
            with patch("WEOS.factory.woodenmax_window_preview.compute_design_cost", wraps=compute_design_cost) as calc:
                result = locked_window_preview("4-track-sliding-window-price", 1524, 1219.2, glass, "black", 2)
                args, kwargs = calc.call_args
                self.assertEqual(args[0]["trackCount"], 3)
                self.assertEqual(args[0]["glass"], glass)
                raw = compute_design_cost(*args, **kwargs)["perWindowCost"]
                self.assertEqual(result["priceBeforeGst"], customer_price(raw, 2, FOUR_TRACK_BUDGET_MARKUP))
                self.assertEqual((result["product"], result["trackCount"]), ("4track_budget", 4))
                self.assertEqual(result["estimateMethod"], "three_track_cost_reference")
                for key in ("previewSvg", "glassShutters", "meshShutters"):
                    self.assertIsNone(result[key])
                self.assertEqual(result["windowSpecs"], [])
                self.assertNotIn("perWindowCost", result)
                results.append(result["priceBeforeGst"]["unitPrice"])
        self.assertGreater(results[1], results[0])
        with self.assertRaises(ValueError):
            locked_window_preview("4-track-sliding-window-price", 1524, 1219.2, "dgu_5_8_5", "black")

    def test_four_track_cad_shares_three_shutter_renderer_and_left_right_price(self):
        from WEOS.factory.pipeline import generate_job
        from WEOS.factory.svg_export import render_svg_string
        from xml.etree import ElementTree as ET

        three = generate_job(1524, 1219.2, "27mm_domal", section_series="27mm_domal", glass_count=3,
                             track_count=3, mesh=False, opening="side", opening_explicit=True)
        ref = render_svg_string(three.drawing, colour="black", annotations=True, include_plan=True)
        self.assertEqual(ref.count(">SLIDING</text>"), 3)
        svgs = []
        prices = []
        for direction in ("left", "right"):
            result = locked_window_preview("4-track-sliding-window-price", 1524, 1219.2, "6mm_toughened", "black",
                                           stack_side=direction)
            svg = result["previewSvg"]
            self.assertEqual(ET.fromstring(svg).attrib["data-weos-dimension-style"],
                             ET.fromstring(ref).attrib["data-weos-dimension-style"])
            self.assertEqual(svg.count(">SLIDING</text>"), 4)
            self.assertIn(">PLAN</text>", svg)
            self.assertEqual((result["glassShutters"], result["meshShutters"], result["stackSide"]), (4, 0, direction))
            # The 3-track Domal budget basis has no separately charged rail.
            prices.append(result["priceBeforeGst"]["lineTotal"])
            self.assertGreater(prices[-1], 0)
            self.assertEqual(result["drawingBasis"], "layout_only")
            svgs.append(svg)
        self.assertNotEqual(*svgs)
        self.assertEqual(*prices)  # Direction must not change the corrected takeoff.

    def test_customer_specs_follow_actual_sliding_configuration(self):
        for page in ("domal-window-price", "3-track-sliding-window", "system-sliding-window-price"):
            res = locked_window_preview(page, 1524, 1219.2, "6mm_toughened", "black")
            specs = {r["label"]: r["value"] for r in res["windowSpecs"]}
            self.assertIn("Lock / handle", specs)
            self.assertIn("Rollers", specs)
            if page == "system-sliding-window-price":
                self.assertIn("Bottom rail", specs)
            else:
                self.assertNotIn("Bottom rail", specs)
            self.assertIn("Insect screen", specs) if res["trackCount"] == 3 else self.assertNotIn("Insect screen", specs)
            if page == "system-sliding-window-price":
                self.assertIn("100 × 32.8 mm", specs["Side tracks"])
                self.assertIn("95.3 × 31.2 mm", specs["Top / bottom track"])
            self.assertNotIn("perWindowCost", res)
            self.assertTrue(all("₹" not in r["value"] for r in res["windowSpecs"]))

    def test_glass_and_finish_reprice_one_configuration(self):
        def case(g, f):
            return locked_window_preview("system-sliding-window-price", 1524, 1219.2, g, f)["priceBeforeGst"]["unitPrice"]
        self.assertGreater(case("8mm_toughened", "black"), case("6mm_toughened", "black"))
        self.assertGreater(case("6mm_toughened", "oak"), case("6mm_toughened", "black"))
        self.assertGreater(case("dgu_5_8_5", "black"), case("8mm_toughened", "black"))

    def test_incomplete_required_costs_do_not_become_public_price(self):
        mock = dict(ok=True, costEngine="live", perWindowCost=100, aluminiumCost=60,
                    hardwareCost=20, glassCost=20, glass={"rateSource": "catalogue"},
                    costIssues=["Missing hardware rate: Roller"])
        with patch("WEOS.factory.woodenmax_window_preview.compute_design_cost", return_value=mock):
            r = locked_window_preview("system-sliding-window-price", 1524, 1219.2, "6mm_toughened", "white")
            self.assertIsNone(r["priceBeforeGst"])
            self.assertEqual(r["priceBasis"], "unavailable")

    def test_dgu_not_implicitly_substituted(self):
        with self.assertRaises(ValueError):
            domal_preview(1500, 1200, 2, "dgu_5_8_5", "black", 1)

    def test_exact_markup_ignores_engine_profit(self):
        self.assertEqual(customer_price(100.13, 3), {"unitPrice": 150.20, "lineTotal": 450.6})
        with patch("WEOS.factory.woodenmax_window_preview.load_product", return_value={
            "sectionSeries": "27mm_domal", "catalogue": {"trackOptions": [2]}, "woodenmaxVerifiedOptions": ["2:6mm_toughened:black"]
        }), patch("WEOS.factory.woodenmax_window_preview._render_preview", return_value={
            "svg": "<svg/>", "trackCount": 2, "glassShutters": 2, "meshShutters": 0,
        }), patch("WEOS.factory.woodenmax_window_preview.compute_design_cost", return_value={
            "costComplete": True, "geometryVerified": True, "perWindowCost": 100.13, "unitTotal": 250,
        }):
            self.assertEqual(domal_preview(1500, 1200, 2, "6mm_toughened", "black", 3)["priceBeforeGst"],
                             {"unitPrice": 150.20, "lineTotal": 450.6})

class Euro50WindowTests(unittest.TestCase):
    def test_real_casement_drawing_and_package_for_each_opening(self):
        existing = {}
        for opening in ("side_hung_left", "side_hung_right", "top_hung", "fixed"):
            with self.subTest(opening=opening), patch(
                "WEOS.factory.woodenmax_window_preview.compute_design_cost", wraps=compute_design_cost,
            ) as cost:
                result = locked_window_preview("system-casement-window-price", 609.6, 1219.2,
                                               "6mm_toughened", "black", qty=2, opening=opening)
                self.assertEqual((result["product"], result["system"], result["opening"]),
                                 ("50mm_casement_prestige", "casement", opening))
                self.assertEqual((result["trackCount"], result["glassShutters"]), (None, 1))
                args, kw = cost.call_args
                d = compute_design_cost(*args, **kw)
                self.assertEqual((d["labourPerSft"], d["installationPerSft"]), (120, 30))
                self.assertEqual(result["priceBeforeGst"], customer_price(d["perWindowCost"], 2))
                self.assertEqual(result["priceBasis"], "indicative")
                self.assertNotIn("perWindowCost", result)
                existing[opening] = result["previewSvg"]
        self.assertEqual(len(set(existing.values())), 4)

    def test_casement_hardware_distinguishes_hinged_stay_and_fixed(self):
        for opening, expected in (("side_hung_left", "side-hung hinges"), ("top_hung", "friction stay"),
                                  ("fixed", "Fixed glazing")):
            result = locked_window_preview("system-casement-window-price", 609.6, 1219.2,
                                           "6mm_toughened", "black", opening=opening)
            specs = {r["label"]: r["value"] for r in result["windowSpecs"]}
            self.assertIn(expected, specs["Opening hardware"])
            if opening == "fixed":
                self.assertNotIn("Lock / handle", specs)
                self.assertNotIn("Sash section", specs)

    def test_unconfigured_glazing_does_not_get_an_sgu_price(self):
        with self.assertRaises(ValueError):
            locked_window_preview("system-casement-window-price", 609.6, 1219.2, "dgu_5_8_5", "black")


class WoodenMaxWindowCatalogueTests(unittest.TestCase):
    def test_public_catalogue_advertises_only_live_series_and_matching_products(self):
        from WEOS.factory.woodenmax_window_preview import FINDER_PAGE, woodenmax_window_options
        from WEOS.factory.section_catalogue import list_series

        series = woodenmax_window_options(FINDER_PAGE)["series"]
        self.assertEqual({r["id"] for r in series}, {r["id"] for r in list_series()} - {"minimul"})
        self.assertEqual({r["family"] for r in series}, {"sliding", "casement"})
        page = "3-track-sliding-window"
        options = woodenmax_window_options(page)["series"]
        self.assertEqual([r["id"] for r in options], ["27mm_domal"])
        self.assertTrue(all(r["tracks"] == 3 and r["mesh_count"] > 0 for r in options[0]["configurations"]))
        self.assertEqual(options[0]["configurations"][0]["mesh_count"], 1)
        self.assertEqual(woodenmax_window_options("top-hung-casement-window")["series"][0]["openings"][0]["id"], "top_hung")
        self.assertEqual(len(woodenmax_window_options("top-hung-casement-window")["series"][0]["openings"]), 1)
        for page in ("2-track-aluminium-window-price", "aluminium-sliding-window-price-calculator"):
            [item] = woodenmax_window_options(page)["series"]
            self.assertEqual(item["id"], "29mm_premium")
            self.assertEqual({c["tracks"] for c in item["configurations"]}, {2})
        [four] = woodenmax_window_options("4-track-sliding-window-price")["series"]
        self.assertEqual([(c["tracks"], c["glass_count"], c["mesh_count"]) for c in four["configurations"]], [(4, 4, 0)])

    def test_real_layouts_and_wood_surcharge_with_glass_upgrade(self):
        from decimal import Decimal, ROUND_HALF_UP
        from WEOS.factory.woodenmax_window_preview import FINDER_PAGE

        opts = dict(page=FINDER_PAGE, width=1828.8, height=1219.2, qty=3, series="35mm_gulf")
        for tracks, glass_count, mesh_count in ((2, 2, 0), (2, 4, 0), (3, 2, 0), (3, 2, 1), (3, 4, 2)):
            with self.subTest(layout=(tracks, glass_count, mesh_count)):
                layout = dict(tracks=tracks, glass_count=glass_count, mesh_count=mesh_count)
                base = locked_window_preview(glass="6mm_toughened", finish="black", **opts, **layout)
                upgraded = locked_window_preview(glass="8mm_toughened", finish="black", **opts, **layout)
                wood = locked_window_preview(glass="8mm_toughened", finish="teak", **opts, **layout)
                self.assertEqual((wood["trackCount"], wood["glassShutters"], wood["meshShutters"]), (tracks, glass_count, mesh_count))
                self.assertTrue(wood["previewSvg"])
                self.assertGreater(upgraded["priceBeforeGst"]["unitPrice"], base["priceBeforeGst"]["unitPrice"])
                reference = Decimal(str(upgraded["priceBeforeGst"]["unitPrice"]))
                target = (reference * Decimal("1.05")).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
                self.assertEqual(wood["priceBeforeGst"], {"unitPrice": float(target), "lineTotal": float(target * 3)})

    def test_locked_page_cannot_accept_a_mismatched_series_track_or_mesh(self):
        for opts in (
            dict(series="35mm_gulf"), dict(tracks=3), dict(mesh_count=1),
        ):
            with self.assertRaises(ValueError):
                locked_window_preview("domal-window-price", 1500, 1200, "6mm_toughened", "black", **opts)
        with self.assertRaises(ValueError):
            locked_window_preview("3-track-sliding-window", 1500, 1200, "6mm_toughened", "black", mesh_count=0)
        with self.assertRaises(ValueError):
            locked_window_preview("top-hung-casement-window", 900, 900, "6mm_toughened", "black", opening="fixed")
        c40 = locked_window_preview("top-hung-casement-window", 900, 900, "6mm_toughened", "black")
        self.assertEqual((c40["product"], c40["opening"]), ("40mm_casement_standard", "top_hung"))
        self.assertIn("friction stay", str(c40["windowSpecs"]))
        self.assertGreater(c40["priceBeforeGst"]["unitPrice"], 0)


class WoodenMaxWindowMarketsTests(unittest.TestCase):
    def test_export_pricing_removes_only_installation_and_extends_qty(self):
        from decimal import Decimal, ROUND_HALF_UP

        for page, unit_install, markup, more in (
            ("domal-window-price", 20, "1.50", {}),
            ("system-sliding-window-price", 30, "1.50", {}),
            ("system-casement-window-price", 30, "1.50", {"opening": "fixed"}),
            ("4-track-sliding-window-price", 20, "2.10", {"stack_side": "right"}),
        ):
            with self.subTest(page=page):
                args = (page, 1219.2, 1219.2, "6mm_toughened", "black", 3)
                old = locked_window_preview(*args, **more)
                domestic = locked_window_preview(*args, market="IN", **more)
                export = locked_window_preview(*args, market="ae", **more)
                self.assertEqual(old, domestic)
                self.assertEqual(export["market"], "AE")
                self.assertEqual(domestic["serviceScope"], "supply_installation")
                self.assertEqual(export["serviceScope"], "supply_only")
                self.assertEqual(export["currency"], "INR")
                self.assertEqual(export["priceBasis"], domestic["priceBasis"])
                p = Decimal(str(export["priceBeforeGst"]["unitPrice"]))
                # Each market rounds fabrication before markup, then rounds
                # independently to display currency precision.
                self.assertAlmostEqual(Decimal(str(domestic["priceBeforeGst"]["unitPrice"])) - p,
                                       Decimal(16 * unit_install) * Decimal(markup), delta=Decimal("0.02"))
                self.assertEqual(Decimal(str(export["priceBeforeGst"]["lineTotal"])), p * 3)
                if page != "4-track-sliding-window-price":
                    self.assertEqual(export["previewSvg"], domestic["previewSvg"])
                with_wood = locked_window_preview(*args[:4], "oak", args[5], market="AE", **more)
                self.assertEqual(Decimal(str(with_wood["priceBeforeGst"]["unitPrice"])),
                                 (p * Decimal("1.05")).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
        for invalid in ("ZZ", "USD", "India", "1"):
            with self.assertRaises(ValueError):
                locked_window_preview("domal-window-price", 1219.2, 1219.2, "6mm_toughened", "black", market=invalid)
