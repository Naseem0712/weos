import unittest
from unittest.mock import patch
from decimal import Decimal, ROUND_HALF_UP
from xml.etree import ElementTree

from pydantic import ValidationError

from WEOS.factory.glass_partition_engine import compute_partition
from WEOS.factory.woodenmax_telescopic import (
    TelescopicPricingUnavailable,
    WoodenMaxTelescopicPreviewBody,
    _validate_svg,
    telescopic_public_options,
    telescopic_public_preview,
)


class TestWoodenMaxTelescopic(unittest.TestCase):
    def body(self, **opts):
        return WoodenMaxTelescopicPreviewBody(**({
            "width": 2100,
            "height": 2130,
            "configuration": "1+3",
            "glass": "fluted_8_clear",
            "finish": "matt_black",
            "qty": 3,
            "serviceArea": "outside_hyderabad",
        } | opts))

    def test_public_sale_is_exactly_cost_plus_sixty_percent_and_only_sale_leaves_server(self):
        data = telescopic_public_preview(self.body())
        base = compute_partition({
            "partitionConfig": "1+3", "widthMm": 2100, "heightMm": 2130, "qty": 3,
            "glassId": "fluted_8_clear", "glassThicknessMm": 8, "colour": "matt_black",
            "partitionSupplyOnly": True, "saleUnit": "opening",
        })
        expected_per_opening = round(base["unitCost"] * 1.6, 2)
        self.assertEqual(data["priceBeforeGst"]["lineTotal"], round(expected_per_opening * 3, 2))
        self.assertEqual(data["priceBeforeGst"]["unitPrice"], expected_per_opening)
        self.assertEqual(set(data), {
            "status", "svg", "widthMm", "heightMm", "quantity", "configuration", "glass", "glassLabel", "glazingValidation",
            "finish", "stackSide", "areaSqft", "trackCount", "fixingDepthMm", "fixingNote", "priceBeforeGst",
            "serviceArea", "serviceScope", "totalAreaSqft", "unitWeightKg", "totalWeightKg", "knownUnitWeightKg", "knownTotalWeightKg",
            "apiVersion", "designPreset", "designThumbnailUrl", "profile", "hardwareSummary", "requiredTrackSpanMm", "trackVerified", "installationVerified", "quoteNote", "layoutDecision", "accentGlass", "accentGlassLabel", "fabricMode", "fabricPanel", "fabricZone", "fabricZones", "decorativeAmount", "fabricGlassAreaSqft", "fabricGlassAmount", "fittingPerSet", "fittingAmount", "supplyAmount", "serviceNote",
        })
        self.assertEqual(data["serviceScope"], "supply_only")
        self.assertEqual((data["trackCount"], data["fixingDepthMm"]), (4, 200))
        self.assertEqual(data["totalAreaSqft"], round(2100 * 2130 * 3 / (304.8 ** 2), 5))
        self.assertAlmostEqual(data["unitWeightKg"], base["windowUnitWeight"]["totalKg"], delta=0.005)
        self.assertAlmostEqual(data["totalWeightKg"], base["windowUnitWeight"]["totalKg"] * 3, delta=0.005)
        with patch("WEOS.factory.woodenmax_telescopic.compute_partition", return_value={
            **base, "sellingTotal": 1, "windowUnitWeight": {"totalKg": None},
        }), patch("WEOS.factory.woodenmax_telescopic.partition_svg", return_value='<svg xmlns="http://www.w3.org/2000/svg"/>'):
            unknown = telescopic_public_preview(self.body())
            self.assertIsNone(unknown["unitWeightKg"])
            self.assertIsNone(unknown["totalWeightKg"])
        self.assertIn("data-partition-plan", data["svg"])
        self.assertNotIn("₹", data["svg"])

    def test_reference_photo_defaults_have_live_estimates(self):
        cases = [
            ("1+3", 3200, "plain", "fluted_8_clear", "brush_gold", 200),
            ("2+2", 3000, "fluted-cross-band", "fluted_8_clear", "brush_gold", 100),
            ("1+5", 5200, "plain", "fluted_8_clear", "brush_gold", 300),
            ("1+2", 2400, "georgian-transom", "8mm_toughened", "matt_black", 150),
            ("1+1", 1650, "low-contrast-band", "8mm_toughened", "brush_gold", 100),
            ("1+2", 1900, "plain", "8mm_toughened", "brush_gold", 150),
            ("1+1", 1650, "nr-privacy", "8mm_toughened", "matt_black", 100),
        ]
        presets = {p["id"] for p in telescopic_public_options()["designPresets"]}
        for config, w, pattern, glass, finish, depth in cases:
            with self.subTest(layout=config):
                self.assertIn(pattern, presets)
                data = telescopic_public_preview(self.body(
                    configuration=config, width=w, height=2438.4,
                    designPreset=pattern, glass=glass, finish=finish, qty=1,
                ))
                self.assertEqual(data["status"], "budget")
                self.assertEqual(data["fixingDepthMm"], depth)
                self.assertGreater(data["supplyAmount"], 0)
                self.assertGreater(data["unitWeightKg"], 0)
                self.assertEqual(data["designPreset"], pattern)
                if pattern == "fluted-cross-band":
                    self.assertIn("horizontal fluted band", data["glassLabel"])
                    self.assertEqual(len(data["fabricZones"]), 12)
                    self.assertGreater(data["supplyAmount"],
                        telescopic_public_preview(self.body(
                            configuration=config, width=w, height=2438.4, qty=1,
                            glass=glass, finish=finish))["supplyAmount"])
                elif pattern == "georgian-transom":
                    self.assertEqual(len(data["fabricZones"]), 6)
                    self.assertGreater(data["decorativeAmount"], 0)
                elif pattern == "low-contrast-band":
                    self.assertEqual(len(data["fabricZones"]), 6)
                    self.assertIn("brown fluted lower bands", data["glassLabel"])
                elif pattern == "nr-privacy":
                    self.assertIn("NR privacy job work", data["glassLabel"])
                    self.assertGreater(data["supplyAmount"], telescopic_public_preview(self.body(
                        configuration=config, width=w, height=2438.4, qty=1,
                        glass=glass, finish=finish))["supplyAmount"])

    def test_horizontal_texture_strokes_do_not_rotate_vertical_flutes(self):
        from WEOS.factory.partition_infill import texture_strokes
        rings = [[(0, 0), (400, 0), (400, 200), (0, 200)]]
        vertical = texture_strokes(rings, fluted=True)
        horizontal = texture_strokes(rings, fluted=True, horizontal=True)
        self.assertTrue(vertical and horizontal)
        self.assertTrue(all(seg[0][0] == seg[-1][0] for seg in vertical))
        self.assertTrue(all(seg[0][1] == seg[-1][1] for seg in horizontal))

    def test_catalogue_fabrics_change_only_the_selected_panes_not_the_price(self):
        options = telescopic_public_options()
        self.assertEqual(options["fabricGlassRatePerSqft"], 1000)
        self.assertEqual(len(options["fabricPatterns"]), 11)
        base = telescopic_public_preview(self.body(fabricMode="one-panel", fabricPanel=2))
        images = set()
        for choice in options["fabricPatterns"]:
            d = telescopic_public_preview(self.body(fabricMode="one-panel", fabricPanel=2, fabricPattern=choice["id"]))
            self.assertEqual(d["priceBeforeGst"], base["priceBeforeGst"])
            self.assertEqual(d["fabricGlassAmount"], base["fabricGlassAmount"])
            self.assertEqual(d["fabricPatternLabel"], choice["label"])
            self.assertIn('fill="url(#wmFabricTile)"',d["svg"])
            root = ElementTree.fromstring(d["svg"])
            marked = [node.attrib["data-glass-zone"] for node in root.iter() if node.attrib.get("data-fabric-glass")]
            self.assertEqual(marked, ["2-1"])
            images.add(d["svg"])
        self.assertEqual(len(images), 11)
        with self.assertRaises(ValueError):
            telescopic_public_preview(self.body(fabricMode="all", fabricPattern="no-such-swatch"))
        with self.assertRaises(ValueError):
            telescopic_public_preview(self.body(fabricPattern="metalam-black"))

    def test_capsule_panel_has_two_real_frame_ties_and_no_holes_in_glass(self):
        from WEOS.factory.partition_infill import design_zones
        for axis in ("horizontal", "vertical"):
            polygons, guides, clear_opening = design_zones(
                {"dividers":[{"zone":"1","mode":"capsule","frameTie":axis,
                              "start":55,"end":50}],"glass":{}},
                900, 2200, 16, 30, 6, 16, 7,
                lambda v, label, lo, hi: float(v), "Panel"
            )
            self.assertEqual(set(polygons), {"1A","1BA","1BB"})
            self.assertTrue(not any(p.interiors for p in polygons.values()))
            ties = [g["segments"][0]["path"] for g in guides if g["mode"]=="frame-tie"]
            self.assertEqual(len(ties),2)
            v = 0 if axis=="horizontal" else 1
            self.assertAlmostEqual(ties[0][0][v],clear_opening.bounds[v])
            self.assertAlmostEqual(ties[1][-1][v],clear_opening.bounds[2+v])
        for layout,w in (("1+1",1500),("1+3",3200),("1+5",6705.6),("1+5",7000),("2+2",3000)):
            for pattern in ("capsule","alternating-capsule"):
                d = telescopic_public_preview(self.body(width=w,height=2438.4,configuration=layout,designPreset=pattern))
                self.assertEqual(d["status"],"budget")
                self.assertEqual(len(d["fabricZones"]),sum(map(int,layout.split("+")))*3)
                self.assertEqual(d["svg"].count('data-custom-divider="1"'),sum(map(int,layout.split("+")))*4)
                self.assertGreater(d["priceBeforeGst"]["lineTotal"],0)

    def test_ten_foot_opening_keeps_profile_and_hardware_billing(self):
        options = telescopic_public_options()
        self.assertEqual(options["defaults"]["heightMm"], 2438.4)
        self.assertEqual(options["limits"]["heightMaxMm"], 3048)
        quotes = []

        def record(*args, **kwargs):
            quotes.append(compute_partition(*args, **kwargs))
            return quotes[-1]

        with patch("WEOS.factory.woodenmax_telescopic.compute_partition", side_effect=record):
            standard, tall = [
                telescopic_public_preview(self.body(height=height, qty=1))
                for height in (2438.4, 3048)
            ]
        self.assertEqual(tall["status"], "budget")
        self.assertGreater(tall["unitWeightKg"], standard["unitWeightKg"])
        self.assertGreater(tall["supplyAmount"], standard["supplyAmount"])
        rows = [{row["key"]: row for row in q["items"]} for q in quotes]
        for key in ("vertical", "horizontal", "sliding_kit", "track", "gi"):
            self.assertEqual(rows[0][key]["amount"], rows[1][key]["amount"])
        self.assertEqual([{pane["billingHeightMm"] for pane in q["glassCuts"]} for q in quotes],
                         [{2440}, {3048}])
        self.assertGreater(sum(row["amount"] for key, row in rows[1].items() if key.startswith("glass")),
                           sum(row["amount"] for key, row in rows[0].items() if key.startswith("glass")))
        self.assertNotIn("fabrication", tall)
        with self.assertRaises(ValidationError):
            self.body(height=3048.01)
        self.assertEqual(telescopic_public_preview(
            self.body(width=7000, height=3048, configuration="auto")
        )["status"], "budget")

    def test_regions_add_final_per_set_fitting_without_marking_it_up(self):
        supply = telescopic_public_preview(self.body(serviceArea="outside_telangana"))
        legacy = telescopic_public_preview(self.body(serviceArea="outside_hyderabad"))
        self.assertEqual(supply["priceBeforeGst"], legacy["priceBeforeGst"])
        self.assertEqual(supply["serviceScope"], "supply_only")
        self.assertIn("No on-site fitting", supply["serviceNote"])
        for service, fitting in (("hyderabad", 4000), ("telangana", 6000)):
            for qty in (1, 3, 20):
                with self.subTest(service=service, qty=qty):
                    d = telescopic_public_preview(self.body(serviceArea=service, qty=qty))
                    self.assertEqual(d["serviceScope"], "supply_and_installation")
                    self.assertEqual(d["serviceArea"], service)
                    self.assertEqual(d["fittingPerSet"], fitting)
                    self.assertEqual(d["fittingAmount"], fitting * qty)
                    self.assertAlmostEqual(d["priceBeforeGst"]["lineTotal"],
                                           d["supplyAmount"] + fitting * qty)

    def test_native_presets_change_glass_dividers_prices_and_public_dims(self):
        cases = {"plain": (1, 0), "double-divider": (3, 2), "mixed-fluted": (1, 0)}
        for config, n in (("1+1", 2), ("1+2", 3), ("1+3", 4), ("1+4", 5), ("1+5", 6), ("2+2", 4)):
            prices = {}
            for design, (zones, cuts) in cases.items():
                with self.subTest(config=config, design=design):
                    d = telescopic_public_preview(self.body(configuration=config, width=1828.8 if config == "1+1" else 2100, designPreset=design, finish="brush_gold"))
                    prices[design] = d["supplyAmount"]
                    self.assertEqual(d["apiVersion"], 2)
                    self.assertEqual(d["designPreset"], design)
                    self.assertNotIn("fabrication", d)
                    self.assertEqual(d["layoutDecision"]["panelCount"], n)
                    self.assertIn('fill="#b69557"', d["svg"])
                    self.assertEqual(d["svg"].count('data-custom-divider="1"'), cuts * n)
                    self.assertGreater(d["svg"].count('data-zone-texture="1"'), 0)
                    self.assertEqual(len(d["fabricZones"]), zones * n)
                    self.assertEqual(set(d["fabricZones"][0]), {"panel", "zone", "label"})
            self.assertGreater(prices["double-divider"], prices["plain"])
            self.assertNotEqual(prices["mixed-fluted"], prices["plain"])

    def test_options_version_defaults_presets_and_deprecated_alias(self):
        opts = telescopic_public_options()
        self.assertEqual(opts["apiVersion"], 2)
        self.assertEqual((opts["defaults"]["glass"], opts["defaults"]["finish"]), ("fluted_8_clear", "brush_gold"))
        self.assertEqual([v["id"] for v in opts["serviceAreas"]], ["hyderabad", "telangana", "outside_telangana"])
        from WEOS.factory.partition_gallery_patterns import VENDOR_LAYOUT_PRESETS
        self.assertEqual({v["id"] for v in opts["designPresets"]}, {"plain", "double-divider", "mixed-fluted", "fluted-cross-band", "georgian-transom", "low-contrast-band", "nr-privacy", "capsule", "alternating-capsule", "arch", "georgian-bars"} | set(VENDOR_LAYOUT_PRESETS))
        self.assertNotIn("10mm_toughened", opts["designPresets"][1]["allowedGlasses"])
        with self.assertRaises(ValueError):
            telescopic_public_preview(self.body(designPreset="double-divider", glass="10mm_toughened"))

    def test_all_layouts_and_both_directions_are_renderable(self):
        for config, tracks in [("1+1", 2), ("1+2", 3), ("1+3", 4), ("1+4", 5), ("1+5", 6), ("2+2", 2)]:
            for side in ["left", "right"]:
                with self.subTest(config=config, side=side):
                    d = telescopic_public_preview(self.body(configuration=config, width=1828.8 if config == "1+1" else 2100, stackSide=side))
                    self.assertEqual((d["configuration"], d["trackCount"], d["fixingDepthMm"]), (config, tracks, tracks * 50))
                    self.assertGreater(d["priceBeforeGst"]["lineTotal"], 0)
        left = telescopic_public_preview(self.body(configuration="1+2", stackSide="left"))
        right = telescopic_public_preview(self.body(configuration="1+2", stackSide="right"))
        self.assertNotEqual(left["svg"], right["svg"])
        self.assertEqual(left["priceBeforeGst"], right["priceBeforeGst"])

    def test_public_stack_side_matches_cad_fixed_bank(self):
        def panels(config, side):
            d = telescopic_public_preview(self.body(configuration=config, width=1828.8 if config == "1+1" else 2100, stackSide=side))
            self.assertEqual(d["stackSide"], side)
            return sorted((float(e.attrib["data-draft-panel"].split()[0]), e.attrib["data-role"])
                          for e in ElementTree.fromstring(d["svg"]).iter() if "data-draft-panel" in e.attrib)

        for config in ("1+1", "1+2", "1+3", "1+4", "1+5"):
            with self.subTest(configuration=config):
                left = panels(config, "left")
                right = panels(config, "right")
                self.assertEqual([role for _, role in left], ["fixed"] + ["sliding"] * (len(left)-1))
                self.assertEqual([role for _, role in right], ["sliding"] * (len(right)-1) + ["fixed"])
        centre = panels("2+2", "left")
        self.assertEqual(centre, panels("2+2", "right"))
        self.assertEqual([role for _, role in centre], ["fixed", "sliding", "sliding", "fixed"])

    def test_contract_rejects_price_vendor_and_unbounded_configuration(self):
        for overrides in [
            {"manualRatePerUnit": 1}, {"partitionSetup": {"markupPercent": 0}},
            {"customerName": "test"}, {"configuration": "9+9"}, {"qty": 20.5},
            {"qty": 21}, {"width": 1}, {"height": float("nan")}, {"finish": "#000"},
            {"glass": "../../private"}, {"stackSide": "other"},
            {"serviceArea": "unknown"}, {"installationRate": 1},
            {"designPreset": "unlisted"}, {"partitionDesign": {"panels": {}}},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                self.body(**overrides)
        with self.assertRaises(ValueError):
            telescopic_public_preview(self.body(glass="dgu_5_8_5"))
        with self.assertRaises(ValueError):
            telescopic_public_preview(self.body(width=4572, configuration="1+1"))

    def test_auto_chooses_smallest_fit_using_actual_partition_geometry(self):
        for ft, expected in [(5, "1+1"), (6, "1+1"), (6.01, "1+2"), (8, "1+2"), (10, "1+2"),
                             (11, "1+3"), (13.5, "1+3"), (14, "1+4"), (15, "1+4")]:
            with self.subTest(ft=ft):
                q = telescopic_public_preview(self.body(width=ft * 304.8, configuration="auto"))
                self.assertEqual(q["configuration"], expected)
                decision = q["layoutDecision"]
                self.assertEqual((decision["requested"], decision["resolved"]), ("auto", expected))
                self.assertFalse(decision["wideFallback"])
                self.assertLessEqual(decision["panelWidthMm"], 1066.8)
                self.assertEqual(len(q["fabricZones"]), decision["panelCount"])

    def test_manual_caps_and_stock_limit_dont_quote_wider_openings(self):
        centre = telescopic_public_preview(self.body(width=12 * 304.8, configuration="2+2"))
        self.assertEqual(centre["layoutDecision"]["panelCount"], 4)
        self.assertEqual(centre["layoutDecision"]["resolved"], "2+2")
        with self.assertRaises(ValueError):
            telescopic_public_preview(self.body(width=14 * 304.8, configuration="2+2"))
        opts = telescopic_public_options()["layoutSizing"]
        self.assertEqual(opts["maxStockOpeningWidthMm"], 15 * 304.8)
        self.assertEqual(opts["maxOpeningWidthMm"], 7000)
        for width in (7000.01, 24 * 304.8):
            with self.assertRaises(ValidationError):
                self.body(configuration="auto", width=width)

    def test_wide_stock_allowance_is_23_ft_per_lane_at_seven_metres(self):
        quote = telescopic_public_preview(self.body(width=7000, height=3048, qty=2,
                                                    configuration="auto"))
        bare = compute_partition({
            "partitionConfig": "1+5", "widthMm": 7000, "heightMm": 3048, "qty": 2,
            "glassId": "fluted_8_clear", "glassThicknessMm": 8, "colour": "matt_black",
            "partitionSupplyOnly": True, "saleUnit": "opening",
            "partitionSetup": {"glassHeightStockMm": [1828.8,2440,3048]},
        }, geometry_only=True)
        per_opening = Decimal(str(bare["unitCost"])) + Decimal(23 * 6 * 130)
        expected = (per_opening * Decimal("1.6")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 2
        self.assertEqual(quote["supplyAmount"], float(expected))
        self.assertFalse(quote["trackVerified"])

    def test_wide_geometry_returns_budget_without_claiming_track_verified(self):
        for service in ("hyderabad", "telangana", "outside_telangana"):
            for design in ("plain", "double-divider", "mixed-fluted"):
                with self.subTest(service=service, design=design):
                    d = telescopic_public_preview(self.body(width=7000, height=2500, configuration="auto",
                                                          serviceArea=service, designPreset=design))
                    self.assertEqual((d["status"], d["configuration"], d["requiredTrackSpanMm"]),
                                     ("budget", "1+5", 7000))
                    self.assertEqual(d["layoutDecision"]["panelWidthMm"], 1179)
                    self.assertTrue(d["layoutDecision"]["wideFallback"])
                    self.assertEqual(d["layoutDecision"]["panelCount"], 6)
                    self.assertGreaterEqual(len(d["fabricZones"]), 6)
                    self.assertIn("Indicative depth", d["svg"])
                    self.assertIn("track material allowance", d["quoteNote"])
                    self.assertGreater(d["priceBeforeGst"]["lineTotal"], 0)
                    self.assertNotIn("fabrication", d)
                    self.assertFalse(d["trackVerified"] or d["installationVerified"])
                    for field in ("supplyAmount", "unitWeightKg", "totalWeightKg"):
                        self.assertGreater(d[field], 0)
                    self.assertEqual(d["fittingPerSet"], {"hyderabad": 4000, "telangana": 6000, "outside_telangana": 0}[service])
        for width, verified in [(4572, True), (4572.01, False)]:
            d = telescopic_public_preview(self.body(width=width, configuration="auto"))
            self.assertEqual(d["status"], "budget")
            self.assertEqual(d["trackVerified"], verified)

    def test_decorative_presets_use_native_bounded_glass_in_supported_layouts(self):
        for design, zones in [("capsule", 3), ("alternating-capsule", 3), ("arch", 2), ("georgian-bars", 6)]:
            for conf, n in [("1+1", 2), ("1+2", 3), ("1+3", 4), ("1+4", 5), ("1+5", 6), ("2+2", 4)]:
                with self.subTest(design=design, conf=conf):
                    d = telescopic_public_preview(self.body(width=1800 if conf == "1+1" else 2100,
                        configuration=conf, designPreset=design, accentGlass="fluted_8_grey"))
                    self.assertEqual(len(d["fabricZones"]), n*zones)
                    self.assertIn("data-custom-divider", d["svg"])
                    self.assertIn('fill="#aebcc8"', d["svg"])
                    self.assertEqual(d["accentGlass"], "fluted_8_grey")
                    self.assertNotIn("fabrication", d)
                    self.assertGreater(d["decorativeAmount"], 0)
        d = telescopic_public_preview(self.body(designPreset="capsule", glass="fluted_8_brown"))
        self.assertEqual(d["accentGlass"], "fluted_8_clear")

    def test_public_fabric_area_is_actual_native_geometry_and_surcharges_are_added_once(self):
        received = []
        def native(*args, **kwargs):
            quote = compute_partition(*args, **kwargs)
            received.append(quote)
            return quote
        with patch("WEOS.factory.woodenmax_telescopic.compute_partition", side_effect=native):
            for preset, opts, select in (
                ("arch", {"fabricMode": "inside"}, lambda p: [x for x in p if x["zone"] == "1A"]),
                ("georgian-bars", {"fabricMode": "one-zone", "fabricPanel": 2, "fabricZone": "1BBA"},
                 lambda p: [x for x in p if x["panel"] == "P2" and x["zone"] == "1BBA"]),
                ("capsule", {"fabricMode": "alternate-zones"}, lambda p: p[::2]),
                ("capsule", {"fabricMode": "one-panel", "fabricPanel": 2}, lambda p: [x for x in p if x["panel"] == "P2"]),
                ("capsule", {"fabricMode": "alternate-panels"}, lambda p: [x for x in p if int(x["panel"][1:]) % 2]),
                ("plain", {"fabricMode": "all"}, lambda p: p),
            ):
                for qty in (1, 2):
                    with self.subTest(preset=preset, mode=opts["fabricMode"], qty=qty):
                        d = telescopic_public_preview(self.body(designPreset=preset, qty=qty, serviceArea="hyderabad", **opts))
                        native_q = received[-1]
                        actual = sum(p["cutAreaMm2"] * p["qty"] for p in select(native_q["glassCuts"])) * qty / 304.8**2
                        self.assertAlmostEqual(d["fabricGlassAreaSqft"], actual, places=4)
                        self.assertAlmostEqual(d["fabricGlassAmount"], actual * 1000, delta=.005001)
                        expected_decor = 0 if preset == "plain" else 2100 * 2130 / 304.8**2 * qty * 200
                        self.assertAlmostEqual(d["decorativeAmount"], expected_decor, delta=.005001)
                        self.assertEqual(d["fittingAmount"], 4000 * qty)
                        self.assertAlmostEqual(d["supplyAmount"], native_q["sellingTotal"] + d["decorativeAmount"] + d["fabricGlassAmount"])
                        self.assertAlmostEqual(d["priceBeforeGst"]["lineTotal"], d["supplyAmount"] + d["fittingAmount"])
                        self.assertIn('data-fabric-glass="1"', d["svg"])
                        self.assertIsNone(d["unitWeightKg"])
                        base_kg = native_q["windowUnitWeight"]["totalKg"]
                        self.assertAlmostEqual(d["knownUnitWeightKg"], base_kg, delta=.005001)
                        self.assertAlmostEqual(d["knownTotalWeightKg"], base_kg * qty, delta=.005001)

    def test_wide_decorative_concept_and_stale_fabric_or_accent_validation(self):
        for preset in ("capsule", "alternating-capsule", "arch", "georgian-bars"):
            with self.subTest(preset=preset):
                d = telescopic_public_preview(self.body(width=7000, height=2500, configuration="auto",
                    designPreset=preset, fabricMode="one-zone", fabricPanel=2, fabricZone="1A" if preset!="georgian-bars" else "1AA"))
                self.assertEqual(d["status"], "budget")
                self.assertGreater(d["decorativeAmount"], 0)
                self.assertGreater(d["fabricGlassAmount"], 0)
                self.assertGreater(d["priceBeforeGst"]["lineTotal"], 0)
                self.assertGreater(d["knownUnitWeightKg"], 0)
                self.assertGreater(d["knownTotalWeightKg"], 0)
                self.assertGreater(d["fabricGlassAreaSqft"], 0)
        for opts in (
            {"designPreset":"plain","accentGlass":"fluted_8_brown"},
            {"designPreset":"capsule","accentGlass":"fluted_8_clear"},
            {"designPreset":"arch","accentGlass":"fluted_6_brown"},
            {"designPreset":"plain","fabricMode":"inside"},
            {"designPreset":"capsule","fabricMode":"one-zone","fabricPanel":1,"fabricZone":"1AAAA"},
            {"designPreset":"capsule","fabricMode":"one-zone","fabricPanel":6,"fabricZone":"1A"},
        ):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                telescopic_public_preview(self.body(**opts))

    def test_options_do_not_offer_unpriced_glass(self):
        with patch("WEOS.factory.woodenmax_telescopic.partition_glass_library_item", return_value={}):
            opts = telescopic_public_options()
            self.assertTrue(all(x["id"].startswith("fluted_") for x in opts["glasses"]))
            self.assertEqual(len(opts["configurations"]), 6)
            self.assertEqual(set(opts["finishes"][0]), {"id", "label"})
            with self.assertRaises(TelescopicPricingUnavailable):
                telescopic_public_preview(self.body(glass="8mm_toughened"))
        with patch("WEOS.factory.woodenmax_telescopic.compute_partition", return_value={"costComplete": False, "sellingTotal": 0}):
            with self.assertRaises(TelescopicPricingUnavailable):
                telescopic_public_preview(self.body())

    def test_svg_rejects_active_or_external_content(self):
        normal = '<svg xmlns="http://www.w3.org/2000/svg"><path marker-end="url(#arr)"/></svg>'
        self.assertEqual(_validate_svg(normal), normal)
        for claim in [
            '<script>alert(1)</script>', '<foreignObject/>', '<path onload="x"/>',
            '<path fill="url(https://example.com/paint)"/>', '<path href="https://example.com/"/>',
            '<path style="fill:#000"/>',
        ]:
            with self.subTest(claim=claim), self.assertRaises(TelescopicPricingUnavailable):
                _validate_svg('<svg xmlns="http://www.w3.org/2000/svg">' + claim + "</svg>")

    def test_anonymous_routes_ignore_workspace_header_and_return_no_store(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app

        client = TestClient(app)
        h = {"Origin": "https://woodenmax.in", "X-WEOS-Session": "forbidden-from-public-preview"}
        with patch("WEOS.factory.company_store.gst_for_session_token", side_effect=AssertionError("session looked up")):
            options = client.get("/api/public/woodenmax/telescopic-options", headers=h)
            self.assertEqual(options.status_code, 200, options.text)
            self.assertEqual(options.headers["cache-control"], "no-store")
            self.assertEqual(options.json()["apiVersion"], 2)
            data = self.body().model_dump()
            r = client.post("/api/public/woodenmax/telescopic-preview", json=data, headers=h)
            self.assertEqual(r.status_code, 200, r.text[:300])
            self.assertEqual(r.headers["cache-control"], "no-store")
            self.assertIn(r.headers["access-control-allow-origin"], ("*", h["Origin"]))
            self.assertEqual(client.post("/api/public/woodenmax/telescopic-preview", json={**data, "partitionSetup": {}}).status_code, 422)
            wide = client.post("/api/public/woodenmax/telescopic-preview", json={**data, "width": 7000, "configuration": "auto"}, headers=h)
            self.assertEqual(wide.status_code, 200, wide.text[:300])
            self.assertEqual(wide.json()["status"], "budget")
            self.assertGreater(wide.json()["priceBeforeGst"]["lineTotal"], 0)
            self.assertEqual(client.post("/api/public/woodenmax/telescopic-preview", json={**data, "width": 7000.01, "configuration": "auto"}, headers=h).status_code, 422)
            ornate = client.post("/api/public/woodenmax/telescopic-preview", json={**data, "designPreset": "georgian-bars", "accentGlass": "fluted_8_grey", "fabricMode": "one-zone", "fabricPanel": 2, "fabricZone": "1BBA"}, headers=h)
            self.assertEqual(ornate.status_code, 200, ornate.text[:300])
            self.assertGreater(ornate.json()["fabricGlassAmount"], 0)
            self.assertNotIn("fabrication", ornate.json())


if __name__ == "__main__":
    unittest.main()

def test_actual_sample_appearance_metadata_keeps_native_rate_editable():
    from WEOS.factory.glass_partition_engine import compute_partition, partition_svg
    from xml.etree import ElementTree
    spec=dict(type="custom",thickness=8,colour="brown",fabricPattern="metalam-gold",name="Metalam Gold",rate=780)
    cfg=dict(widthMm=3200,heightMm=2130,qty=1,partitionConfig="2+2",glassThicknessMm=8,
             glassId="8mm_toughened",colour="matt_black",partitionDesign={"panels":{"P1":{"dividers":[],"glass":{"1":spec}}}})
    q=compute_partition(cfg,geometry_only=True)
    assert q["glassCuts"][0]["name"]=="8 mm Metalam Gold"
    assert next(r for r in q["items"] if r["key"]=="glass_zone_1")["rate"]==780
    assert any(n.attrib.get("data-fabric-pattern")=="metalam-gold" for n in ElementTree.fromstring(partition_svg(q)).iter())
    spec["rate"]=""
    assert "8 mm Metalam Gold – billed stock" in compute_partition(cfg,geometry_only=True)["missingRates"]

def test_public_fabric_patterns_are_exact_and_private_costs_not_released():
    from WEOS.api.public_mcp import Request,compute
    from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody,telescopic_public_preview
    args=dict(product="telescopic",width_mm=3200,height_mm=2130,qty=1,layout="2+2",finish="brush_gold",
              glass="8mm_toughened",design_preset="arch-full-opening",accent_glass="fluted_8_clear",
              fabric_mode="one-panel",fabric_panel=2,fabric_pattern="black-rain-fgw09",service_area="hyderabad")
    r=compute(Request(**args))
    exact=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=3200,height=2130,qty=1,configuration="2+2",
      finish="brush_gold",glass="8mm_toughened",designPreset="arch-full-opening",accentGlass="fluted_8_clear",
      fabricMode="one-panel",fabricPanel=2,fabricPattern="black-rain-fgw09",serviceArea="hyderabad"))
    assert r["fabric_pattern"]=="black-rain-fgw09" and r["total_before_gst"]==exact["priceBeforeGst"]["lineTotal"]
    assert not any(k in r for k in ("unitCost","profit","markup","partitionSetup"))

def test_cloud_glass_is_not_fabric_and_needs_actual_custom_rate():
    from WEOS.factory.glass_partition_engine import compute_partition,partition_svg
    from xml.etree import ElementTree
    selection={"type":"custom","name":"Cloud / hammered glass","glassAppearance":"cloud","colour":"grey","thickness":8,"rate":329}
    cfg=dict(widthMm=1600,heightMm=2100,qty=1,partitionConfig="1+1",glassThicknessMm=8,
        glassId="8mm_toughened",colour="matt_black",partitionDesign={"panels":{"P1":{"dividers":[],"glass":{"1":selection}}}})
    q=compute_partition(cfg,geometry_only=True)
    zone=next(x for x in ElementTree.fromstring(partition_svg(q)).iter() if x.get("data-glass-style")=="cloud")
    assert zone.get("data-glass-colour")=="grey" and zone.get("data-fabric-glass") is None
    assert next(r for r in q["items"] if "Cloud / hammered" in r["label"])["rate"]==329
    selection["rate"]=""
    q=compute_partition(cfg,geometry_only=True)
    assert "8 mm Cloud / hammered glass – billed stock" in q["missingRates"]
