"""Regression fixtures from the factory's dimensioned 16×45 example."""
import unittest
from xml.etree import ElementTree

from WEOS.factory.shower_engine import compute_shower, shower_svg


class GlassPartitionTest(unittest.TestCase):
    def fixture(self, key="1+1", setup=None, **params):
        return dict(partitionConfig=key, widthMm=1500, heightMm=2130, glassThicknessMm=10,
                    partitionSetup=setup or {}, **params)

    def test_example_and_all_layouts(self):
        expected = {"1+1": (756, 2, 4500), "1+2": (509, 3, 7500), "1+3": (386, 4, 9500),
                    "1+4": (312, 5, 12000), "1+5": (262, 6, 14500), "2+2": (382, 4, 12000)}
        for key, (width, count, rate) in expected.items():
            with self.subTest(key=key):
                cfg = self.fixture(key)
                q = compute_shower(cfg)
                self.assertEqual(len(q["panels"]), count)
                self.assertTrue(all(p["widthMm"] == width and p["heightMm"] == 2036 for p in q["panels"]))
                self.assertEqual([g["heightMm"] for g in q["glassCuts"]], [1988]*count)
                self.assertEqual(next(i for i in q["items"] if i["key"] == "sliding_kit")["amount"], rate)
                drawing = shower_svg(cfg, q)
                ElementTree.fromstring(drawing)
                self.assertEqual(drawing.count('data-miter="45"'), count * 4)
                self.assertEqual(drawing.count('data-collar-angle="90"'), count * 2)
                self.assertIn('data-shower-header="1"', drawing)
                self.assertIn('data-shower-pull="back-to-back"', drawing)
                moving = 2 if key == "2+2" else count - 1
                self.assertEqual(drawing.count('data-roller="1"'), moving * 2)
                self.assertEqual(drawing.count('data-hanger="1"'), moving * 2)
                self.assertEqual(drawing.count('data-floor-connector='), (count - moving) * 2)
                self.assertEqual(drawing.count('data-fixed-top-connector='), (count - moving) * 2)
                tracks = 2 if key == "2+2" else count
                self.assertEqual(drawing.count('data-plan-track='), tracks)
                self.assertEqual(q["fixingDepthMm"], tracks * 50)
                self.assertEqual(q["fixingPlyMm"], [18, 18])
                self.assertEqual((q["cuts"][-1]["length_mm"], q["cuts"][-1]["quantity"]), (1500, tracks))
                track = next(r for r in q["items"] if r["key"] == "track")
                self.assertEqual((track["qty"], track["amount"]), (8 * tracks, 8 * tracks * 130))
                self.assertEqual({c["cut_angle"] for c in q["cuts"] if c["panel"] != "Opening"}, {45})
                self.assertEqual(q["cuts"][-1]["cut_angle"], 90)
        q = compute_shower(self.fixture())
        self.assertEqual([(g["widthMm"], g["billingWidthMm"], g["billingHeightMm"]) for g in q["glassCuts"]],
                         [(736, 762, 2440)]*2)
        self.assertAlmostEqual(q["glassStockAreaSqft"], 40.02625, places=3)
        self.assertEqual(q["missingRates"], ["10 mm glass – rate per billed sq ft"])
        self.assertIsNone(q["sellingPerUnit"])

    def test_drawing_overlap_keeps_floor_gap_and_arrows_point_to_fixed(self):
        tags = {"s": "http://www.w3.org/2000/svg"}
        examples = (("1+4", "right", [0,10,20,30,40], ["left"]*4),
                    ("1+4", "left", [40,30,20,10,0], ["right"]*4),
                    ("2+2", "right", [0,10,10,0], ["left","right"]))
        for key, side, steps, arrows in examples:
            cfg = self.fixture(key, doorSide=side)
            q = compute_shower(cfg)
            svg = ElementTree.fromstring(shower_svg(cfg, q))
            panels = sorted(svg.findall('.//s:g[@data-partition-panel]', tags),
                            key=lambda n:int(n.attrib["data-partition-panel"]))
            self.assertEqual([int(n.get("data-overlap-step-mm")) for n in panels], steps)
            self.assertEqual({n.get("data-floor-gap-mm") for n in panels}, {"12"})
            self.assertEqual([a.get("data-arrow-dir") for n in panels
                              for a in n.findall('.//s:line[@data-arrow]', tags)], arrows)
            pulls = svg.findall('.//s:g[@data-d-handle-size-mm]', tags)
            self.assertEqual(len(pulls), 2 if key == "2+2" else 1)
            self.assertTrue(all(p.get("data-d-handle-size-mm") == "65×200" and
                                p.get("data-handle-from-floor-mm") == "1000" for p in pulls))
            self.assertTrue(all(p["heightMm"] == 2036 for p in q["panels"]))
            self.assertTrue(all(g["heightMm"] == 1988 for g in q["glassCuts"]))

    def test_site_example_uses_installed_kg_not_purchase_stock(self):
        from WEOS.factory.window_weight import window_weight_caption, project_window_weight

        cfg = {**self.fixture("2+2"), "widthMm": 2200, "heightMm": 2000, "qty": 2}
        q = compute_shower(cfg)
        self.assertEqual(q["panelWidthMm"], 557)
        alu = 4 * (2 * 1906 * 1.8 + 2 * 557 * 2.8) / 3048 + 2 * 2200 / 304.8 * 0.7
        glass = 4 * 1858 * 537 * 10 * 2.5e-6
        expected = alu + glass + 16 * .15 + 2
        self.assertAlmostEqual(q["windowUnitWeight"]["totalKg"], expected, places=3)
        # Even old bad UI snapshots must not leak through the PDF weight caption.
        line = {"width": 2200, "height": 2000, "qty": 2, "options": {"shower": cfg},
                "windowUnitWeight": {"knownSubtotalKg": 1188.78}}
        self.assertIn(f"Unit weight: {expected:.2f} kg", window_weight_caption(line))
        self.assertIn(f"Total weight: {2*expected:.2f} kg", window_weight_caption(line))
        self.assertAlmostEqual(project_window_weight([line])["knownKg"], 2*expected, places=3)

    def test_fluted_matrix_and_extra_clear(self):
        for mm, clear, tint in ((6, 150, 190), (8, 180, 250)):
            for colour in ("clear", "grey", "black", "brown"):
                cfg = {**self.fixture(), "glassThicknessMm": mm, "glassId": "partition_fluted_" + colour}
                q = compute_shower(cfg)
                self.assertEqual(next(r for r in q["items"] if r["key"] == "glass")["rate"],
                                 clear if colour == "clear" else tint)
                self.assertIn(colour + " fluted", q["glassLabel"])
                self.assertTrue(q["costComplete"])
        q = compute_shower(self.fixture(setup={"glassRate": 100}, partitionGlassFinish="extra_clear"))
        self.assertEqual(next(r for r in q["items"] if r["key"] == "glass_finish")["rate"], 80)
        with self.assertRaisesRegex(ValueError, "6 mm or 8 mm"):
            compute_shower(self.fixture(glassId="partition_fluted_grey"))

    def test_editable_and_qty(self):
        cfg = self.fixture(setup={"fixedBottomGapMm": 0, "glassRate": 87, "kitRate": 4321,
                                  "markupPercent": 15, "labourPerSqft": 0, "verticalRate": 1600},
                           qty=3, partitionSupplyOnly=True)
        q = compute_shower(cfg)
        rows = {r["key"]: r for r in q["items"]}
        self.assertEqual([p["heightMm"] for p in q["panels"]], [2048, 2036])
        self.assertEqual(rows["vertical"]["amount"], 6400)
        self.assertEqual(rows["sliding_kit"]["amount"], 4321)
        self.assertEqual(rows["labour"]["amount"], 0)
        self.assertNotIn("installation", rows)
        self.assertEqual(q["costTotal"], round(q["unitCost"] * 3, 2))
        self.assertEqual(q["sellingTotal"], round(q["unitCost"] * 1.15, 2) * 3)
        self.assertEqual(compute_shower({**cfg, "partitionSetup": q["partitionSetup"]}), q)

    def test_divider_uses_one_edge_at_7(self):
        # Lower the configured max sheet width to exercise divider on normal stock.
        q = compute_shower(self.fixture(setup={"glassWidthStockMm": [304.8, 457.2]}))
        self.assertEqual([g["qty"] for g in q["glassCuts"]], [2, 2])
        self.assertEqual([g["widthMm"] for g in q["glassCuts"]], [367, 367])
        self.assertEqual(next(r for r in q["items"] if r["key"] == "divider_connector")["qty"], 8)

    def test_nano_no_added_finish_charge(self):
        q = compute_shower(self.fixture(partitionGlassFinish="ready_nano"))
        rows = {r["key"]: r for r in q["items"]}
        self.assertEqual(rows["glass"]["rate"], 250)
        self.assertNotIn("glass_finish", rows)

    def test_conditional_stock_and_legacy(self):
        with self.assertRaisesRegex(ValueError, "largest configured stock"):
            compute_shower(self.fixture(setup={"trackStockFt": [1]}))
        q = compute_shower(dict(widthMm=1500, heightMm=2130, operation="hinged"))
        self.assertNotIn("partitionConfig", q)

    def test_glass_thickness_public_metadata_matches_the_calculator(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app

        client = TestClient(app)
        response = client.get("/api/shower/partition-glass")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["thicknessMm"], [4, 5, 6, 8, 10])
        self.assertEqual(response.json()["readyNanoThicknessMm"], 10)
        self.assertEqual(set(response.json()["flutedColours"]), {"6", "8"})
        from unittest.mock import patch
        headers = {"X-WEOS-Session": "shower-fixture"}
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value="36AAAPA0000A1ZA"), \
                patch("WEOS.factory.platform_usage.owner_gst", return_value=None):
            bad = {**self.fixture(), "glassThicknessMm": 12}
            self.assertEqual(client.post("/api/shower/quote", json=bad, headers=headers).status_code, 400)
            bad["glassThicknessMm"] = 8
            bad["partitionGlassFinish"] = "ready_nano"
            self.assertEqual(client.post("/api/shower/quote", json=bad, headers=headers).status_code, 400)
            self.assertEqual(client.post("/api/shower/quote", json=self.fixture(), headers=headers).status_code, 200)

    def test_cart_and_workshop(self):
        from WEOS.factory.materials_list import build_quote_materials_list
        from WEOS.factory.project_engine import calculate_line
        from WEOS.factory.workshop_export import render_workshop_export

        cfg = self.fixture(setup={"glassRate": 80, "markupPercent": 20}, qty=2)
        expected = compute_shower(cfg)
        saved = {"lineId":"part-1", "product":"shower_partition", "productType":"shower_partition",
                 "width":1500, "height":2130, "qty":2, "commercialTotal":expected["sellingTotal"],
                 "options":{"shower": cfg}}
        job = calculate_line(saved)
        from WEOS.factory.customer_line_view import customer_line_amount
        self.assertEqual(job["commercialTotal"], expected["sellingTotal"])
        self.assertEqual(customer_line_amount(job), expected["sellingTotal"])
        self.assertEqual(job["glass"][0]["qty"], 2)
        self.assertEqual(job["cutList"][0]["quantity"], 4)
        self.assertEqual(job["cutList"][-1]["quantity"], 4)
        self.assertAlmostEqual(job["weight"]["totalKg"], expected["windowUnitWeight"]["totalKg"]*2, places=3)
        pack = build_quote_materials_list([saved], customer="Test workshop", include_elevations=True)
        self.assertTrue(pack["lines"][0]["geometryVerified"])
        self.assertEqual(pack["glassPanes"][0]["pieces"], 4)
        html = render_workshop_export(pack)
        for label in ("1988", "2036", "Sliding hardware kit 1+1", "Glass billing stock", "45° / 45°", "collar square"):
            self.assertIn(label, html)


if __name__ == "__main__":
    unittest.main()
