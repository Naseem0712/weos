import unittest
from unittest.mock import patch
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

    def test_public_sale_is_exactly_cost_times_two_and_only_sale_leaves_server(self):
        data = telescopic_public_preview(self.body())
        base = compute_partition({
            "partitionConfig": "1+3", "widthMm": 2100, "heightMm": 2130, "qty": 3,
            "glassId": "fluted_8_clear", "glassThicknessMm": 8, "colour": "matt_black",
            "partitionSupplyOnly": True, "saleUnit": "opening",
        })
        self.assertEqual(data["priceBeforeGst"]["lineTotal"], round(base["costTotal"] * 2, 2))
        self.assertEqual(data["priceBeforeGst"]["unitPrice"], round(base["costTotal"] * 2 / 3, 2))
        self.assertEqual(set(data), {
            "status", "svg", "widthMm", "heightMm", "quantity", "configuration", "glass", "glassLabel",
            "finish", "stackSide", "areaSqft", "trackCount", "fixingDepthMm", "fixingNote", "priceBeforeGst",
            "serviceArea", "serviceScope", "totalAreaSqft", "unitWeightKg", "totalWeightKg",
            "apiVersion", "designPreset", "requiredTrackSpanMm", "trackVerified", "installationVerified", "quoteNote", "layoutDecision", "fabrication", "fittingPerSet", "fittingAmount", "supplyAmount", "serviceNote",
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
                    f = d["fabrication"]
                    self.assertEqual(d["apiVersion"], 2)
                    self.assertEqual(d["designPreset"], design)
                    self.assertTrue(f["surveyRequired"])
                    self.assertEqual(len(f["panels"]), n)
                    self.assertIn('fill="#b69557"', d["svg"])
                    self.assertEqual(d["svg"].count('data-custom-divider="1"'), cuts * n)
                    self.assertGreater(d["svg"].count('data-zone-texture="1"'), 0)
                    self.assertEqual(sum(v["templateRequired"] for v in f["profileCuts"]), cuts * n)
                    for p in f["panels"]:
                        self.assertEqual(len(p["zones"]), zones)
                        self.assertTrue(all(0 < z["widthMm"] < p["widthMm"] and 0 < z["heightMm"] < p["heightMm"]
                                            for z in p["zones"]))
                        if design == "double-divider":
                            self.assertIn("brown fluted", p["zones"][1]["glassLabel"])
                    if design == "mixed-fluted":
                        self.assertEqual(["toughened" in p["zones"][0]["glassLabel"] for p in f["panels"]],
                                         [i % 2 == 0 for i in range(n)])
                    # Raw cost, vendor setup, and rates are not nested in fabrication.
                    self.assertEqual(set(f), {"panels", "profileCuts", "surveyRequired"})
                    self.assertEqual(set(f["profileCuts"][0]),
                                     {"label", "panel", "lengthMm", "quantity", "angle", "templateRequired"})
            self.assertGreater(prices["double-divider"], prices["plain"])
            self.assertNotEqual(prices["mixed-fluted"], prices["plain"])

    def test_options_version_defaults_presets_and_deprecated_alias(self):
        opts = telescopic_public_options()
        self.assertEqual(opts["apiVersion"], 2)
        self.assertEqual((opts["defaults"]["glass"], opts["defaults"]["finish"]), ("fluted_8_clear", "brush_gold"))
        self.assertEqual([v["id"] for v in opts["serviceAreas"]], ["hyderabad", "telangana", "outside_telangana"])
        self.assertEqual([v["id"] for v in opts["designPresets"]], ["plain", "double-divider", "mixed-fluted"])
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
                self.assertTrue(all(p["widthMm"] == decision["panelWidthMm"] <= 1066.8
                                    for p in q["fabrication"]["panels"]))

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

    def test_wide_geometry_retains_glass_and_cad_but_never_exposes_unverified_hardware_price(self):
        for service in ("hyderabad", "telangana", "outside_telangana"):
            for design in ("plain", "double-divider", "mixed-fluted"):
                with self.subTest(service=service, design=design):
                    d = telescopic_public_preview(self.body(width=7000, height=2500, configuration="auto",
                                                          serviceArea=service, designPreset=design))
                    self.assertEqual((d["status"], d["configuration"], d["requiredTrackSpanMm"]),
                                     ("measured_quote", "1+5", 7000))
                    self.assertEqual(d["layoutDecision"]["panelWidthMm"], 1179)
                    self.assertTrue(d["layoutDecision"]["wideFallback"])
                    self.assertEqual(len(d["fabrication"]["panels"]), 6)
                    self.assertTrue(all(p["widthMm"] == 1179 and p["zones"] for p in d["fabrication"]["panels"]))
                    self.assertIn("Indicative depth", d["svg"])
                    self.assertIn("Track and fixing unverified", d["svg"])
                    self.assertFalse(any("Top track" in row["label"] for row in d["fabrication"]["profileCuts"]))
                    self.assertFalse(d["trackVerified"] or d["installationVerified"])
                    for field in ("priceBeforeGst", "supplyAmount", "fittingAmount", "fittingPerSet", "unitWeightKg", "totalWeightKg"):
                        self.assertIsNone(d[field])
        for width, status in [(4572, "budget"), (4572.01, "measured_quote")]:
            d = telescopic_public_preview(self.body(width=width, configuration="auto"))
            self.assertEqual(d["status"], status)
            self.assertEqual(d["trackVerified"], status == "budget")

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
            self.assertEqual(wide.json()["status"], "measured_quote")
            self.assertIsNone(wide.json()["priceBeforeGst"])
            self.assertEqual(client.post("/api/public/woodenmax/telescopic-preview", json={**data, "width": 7000.01, "configuration": "auto"}, headers=h).status_code, 422)


if __name__ == "__main__":
    unittest.main()
