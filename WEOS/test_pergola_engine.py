"""Synthetic geometry, stock/kerf, cost, quote and API regressions."""
import unittest
from unittest.mock import patch

from WEOS.factory.pergola_engine import calculate, drawing


def section(key, w, h, material, kg, rate, stock=6000, unit="kg"):
    return dict(sectionId=key, name=key, widthMm=w, heightMm=h, thicknessMm=2,
                materialFamily=material, material="mild_steel" if material == "iron" else material,
                weightKgPerM=kg, purchaseRate=rate, purchaseRateUnit=unit, stockLengthMm=stock,
                shape="hollow_rect")


CAT = {r["sectionId"]: r for r in (
    section("MS100", 100, 100, "iron", 6, 100),
    section("MS50x100", 50, 100, "iron", 4, 100),
    section("AL40x80", 40, 80, "aluminium", 1, 400),
    section("AL60x25", 60, 25, "aluminium", .5, 200, 7000, "full_length"),
)}


def spec(roof="louvers"):
    return dict(product="pergola_stub", system="pergola", productType="pergolas",
                width=3000, height=2400, qty=1, options={"pergola": dict(
                    postHeightMm=2700, roof=roof, rafterMaxPitchMm=800, kerfMm=3, louverGapMm=40,
                    coverThicknessMm=8, coverSetbackMm=5, coverRate=100, labourRate=20, installRate=10,
                    extrasPerUnit=500, sections={
                        "post": {"id": "MS100"}, "front": {"id": "MS50x100"}, "side": {"id": "MS50x100"},
                        "rafter": {"id": "AL40x80"}, "louver": {"id": "AL60x25"},
                    },
                )})


class PergolaTest(unittest.TestCase):
    def test_late_glazing_error_keeps_preview_without_factory_release(self):
        line = spec("glass")
        line["options"]["pergola"]["coverThicknessMm"] = None
        plan = calculate(line,CAT.get)
        self.assertTrue(plan["errors"])
        self.assertIsNone(plan["total"])
        self.assertFalse(plan["cuts"])
        self.assertIn("DRAFT", drawing(plan))
        self.assertIsNone(drawing(plan, allow_draft=False))

    def test_louvers_and_stock(self):
        result = calculate(spec(), CAT.get)
        self.assertEqual([], result["errors"])
        self.assertEqual([], result["missing"])
        self.assertEqual(
            {"post": (4, 2700), "front": (2, 3000), "side": (2, 2300), "rafter": (3, 2300),
             "louver": (23, 2900)},
            {c["role"]: (c["pcs"], c["lengthMm"]) for c in result["cuts"]},
        )
        self.assertEqual(725, result["rafterPitch"])
        for group in result["stock"]:
            for bar in group["bars"]:
                self.assertAlmostEqual(group["stockLengthMm"], bar["remainingMm"] + sum(
                    c["lengthMm"] + group["kerfMm"] for c in bar["cuts"]))
        groups = {g["sectionId"]: g for g in result["stock"]}
        # Two 3000 cuts cannot share a 6000 bar with 3 mm kerf.
        self.assertEqual(2, groups["MS50x100"]["barCount"])
        self.assertEqual(12, groups["AL60x25"]["barCount"])
        self.assertAlmostEqual(107.2, result["weights"]["ironKg"])
        self.assertAlmostEqual(40.25, result["weights"]["aluminiumKg"])
        self.assertEqual(19200, result["costs"]["Metal stock"])
        self.assertAlmostEqual(22025.00, result["total"], places=2)
        svg = drawing(result)
        self.assertEqual(3, svg.count('data-role="rafter"'))
        self.assertEqual(23, svg.count('data-role="louver"'))

    def test_cad_dimensions_measure_real_edges_on_each_view(self):
        from xml.etree import ElementTree
        doc = ElementTree.fromstring(drawing(calculate(spec("open"), CAT.get)))
        ns = {"svg": "http://www.w3.org/2000/svg"}
        dimensions = {g.attrib["data-measure"]: g for g in doc.findall("svg:g", ns)
                      if g.get("data-role") == "dimension"}
        self.assertEqual({
            "plan-width": "3000", "plan-projection": "2400",
            "post-frame-width": "3000", "post-frame-depth": "2400",
            "post-centres-width": "2900", "post-centres-depth": "2300",
            "front-width": "3000", "back-width": "3000", "left-width": "2400", "right-width": "2400",
            **{f"{side}-overall-height": "2800" for side in ("left", "right", "front", "back")},
        }, {k: g.find("svg:text", ns).text for k, g in dimensions.items()})
        for g in dimensions.values():
            self.assertEqual(2, len(g.findall("svg:polyline", ns)))
            self.assertEqual(3, len(g.findall("svg:line", ns)))

    def test_covered_qty_and_incomplete_inputs(self):
        for kind in ("glass", "polycarbonate"):
            line = spec(kind)
            line["qty"] = 2
            cfg = line["options"]["pergola"]
            cfg["sections"]["side"]["rotate"] = True
            result = calculate(line, CAT.get)
            self.assertEqual([], result["errors"])
            cover, = result["covers"]
            self.assertEqual((8, 690, 2290), (cover["pcs"], cover["widthMm"], cover["heightMm"]))
            self.assertEqual(4, drawing(result).count('data-role="roof-panel"'))
            self.assertNotIn("louver", [c["role"] for c in result["cuts"]])
            cfg["coverRate"] = None
            self.assertIsNone(calculate(line, CAT.get)["total"])
            cfg["coverSetbackMm"] = 500
            self.assertIsNone(drawing(calculate(line, CAT.get), allow_draft=False))
        old = dict(spec(), options={})
        self.assertIsNone(drawing(calculate(old, CAT.get)))

    def test_four_sides_grid_and_inset_takeoff(self):
        line = spec("open")
        line["qty"] = 2
        cfg = line["options"]["pergola"]
        cfg.update(rafterClearGapMm=760,
                   posts=dict(xCount=3, zCount=2, insetLeftMm=50, insetRightMm=100,
                              insetFrontMm=50, insetBackMm=50),
                   roofGrid=dict(crossEnabled=True, crossSectionId="AL40x80", crossGapMm=460),
                   sides={
                       "front": dict(mode="louvers", direction="vertical", sectionId="AL60x25", gapMm=200),
                       "back": dict(mode="wall"),
                       "left": dict(mode="rafters", direction="horizontal", sectionId="AL40x80", gapMm=460),
                       "right": dict(mode="open"),
                   })
        plan = calculate(line, CAT.get)
        self.assertEqual([], plan["errors"])
        self.assertEqual([], plan["missing"])
        self.assertEqual(6, plan["postCount"])
        self.assertEqual({"xMm": 50, "zMm": 50}, plan["postPositions"][0])
        self.assertEqual(20, len(plan["roofCrossMembers"]))
        self.assertEqual(10, len(plan["sideWork"]["front"]["members"]))
        self.assertEqual(6, len(plan["sideWork"]["left"]["members"]))
        self.assertEqual([], plan["sideWork"]["back"]["members"])
        rows = {x["role"]: x for x in plan["cuts"]}
        self.assertEqual((20, 2700, "front"), (rows["front_infill"]["pcs"], rows["front_infill"]["lengthMm"], rows["front_infill"]["side"]))
        self.assertEqual((12, 2100), (rows["left_infill"]["pcs"], rows["left_infill"]["lengthMm"]))
        self.assertEqual([(685,20),(705,20)], sorted((x["lengthMm"],x["pcs"]) for x in plan["cuts"] if x["role"] == "roof_cross"))
        self.assertGreater(plan["total"], calculate(spec("open"), CAT.get)["total"] * 2)
        for group in plan["stock"]:
            self.assertIn("purchaseRate", group)
            self.assertIn("purchaseRateUnit", group)
        svg = drawing(plan)
        self.assertEqual(20, svg.count('data-role="roof-cross"'))
        self.assertEqual(16, svg.count('data-role="side-infill"'))
        self.assertIn('data-role="wall"', svg)
        self.assertIn("Right · open", svg)

    def test_additions_reject_invalid_geometry(self):
        line = spec("open")
        cfg = line["options"]["pergola"]
        cfg["posts"] = {"xCount": 5, "insetLeftMm": 2900}
        self.assertIn("Post footprints overlap", calculate(line, CAT.get)["errors"][0])
        cfg.pop("posts")
        cfg["sides"] = {"right": {"mode": "louvers", "sectionId": "AL40x80", "gapMm": -1}}
        self.assertIn("non-negative clear gap", calculate(line, CAT.get)["errors"][0])

    def test_size_only_draft_has_no_price_or_bill_of_materials(self):
        line = dict(product="pergola_stub", width=3000, height=2400, options={"pergola":{"postHeightMm":2700}})
        plan = calculate(line, CAT.get)
        self.assertIsNone(plan["total"])
        for key in ("cuts", "covers", "stock", "weights", "costs"):
            self.assertFalse(plan[key], key)
        svg = drawing(plan)
        self.assertIn("DRAFT", svg)
        self.assertIn('data-measure="front-post-height"', svg)
        self.assertNotIn('data-role="post"', svg)
        self.assertIsNone(drawing(plan, allow_draft=False))
        line["options"]["pergola"].update(sections={"post":{"id":"MS100"}}, posts={"xCount":3})
        self.assertIn("Selected perimeter posts: 6", drawing(calculate(line, CAT.get)))

    def test_roof_count_spacing_and_perpendicular_rotation(self):
        line = spec("open")
        cfg = line["options"]["pergola"]
        cfg.update(rafterDirection="width", rafterLayoutMode="count", rafterCount=2,
                   roofGridLayoutMode="count", roofGridCount=3,
                   roofGrid={"crossEnabled":True,"crossSectionId":"AL40x80"})
        plan = calculate(line, CAT.get)
        self.assertFalse(plan["errors"])
        self.assertEqual((2,3), (plan["rafterCount"],plan["roofGridCount"]))
        self.assertEqual((2900,40), (plan["roofRafters"][0]["widthMm"],plan["roofRafters"][0]["depthMm"]))
        self.assertEqual(9, len(plan["roofCrossMembers"]))
        self.assertEqual(40, plan["roofCrossMembers"][0]["widthMm"])
        lengths = {c["role"]: c["lengthMm"] for c in plan["cuts"] if c["role"] == "rafter"}
        self.assertEqual(2900, lengths["rafter"])
        cfg.update(rafterLayoutMode="spacing", rafterSpacingMm=900, roofGridSpacingMm=750, roofGridLayoutMode="spacing")
        plan = calculate(line, CAT.get)
        self.assertEqual((2,3), (plan["rafterCount"],plan["roofGridCount"]))
        self.assertLessEqual(plan["roofGridPitch"], 750)
        cfg.update(rafterLayoutMode="count", rafterCount=0, roofGridLayoutMode="count", roofGridCount=0)
        cfg["sections"].pop("rafter")
        cfg["roofGrid"].pop("crossSectionId")
        plan = calculate(line, CAT.get)
        self.assertFalse(plan["errors"])
        self.assertIsNotNone(plan["total"])
        self.assertEqual([], plan["roofRafters"] + plan["roofCrossMembers"])

    def test_reference_roof_envelope_six_post_centres_and_cost_allowances(self):
        catalogue = {key: {**value, "stockLengthMm": max(value["stockLengthMm"], 7500)} for key,value in CAT.items()}
        line = spec("open")
        line.update(width=3962.4, height=7010.4, qty=2)
        cfg = line["options"]["pergola"]
        cfg.update(posts={"xCount": 2, "zCount": 3, "centerSpanWidthMm": 3048, "centerSpanDepthMm": 6096,
                          "insetLeftMm": 1, "insetRightMm": 2},
                   roofGrid={"crossEnabled":True,"crossSectionId":"AL40x80","crossGapMm":500})
        baseline = calculate(line, catalogue.get)
        cfg.update(floor={"enabled":True,"scope":"post_frame","spec":"Deck finish","ratePerSqft":32},
                   fixings={"enabled":True,"baseSpec":"Base plate","basesPerPost":1,"baseRate":100,
                            "anchorSpec":"Specified anchor","anchorsPerBase":4,"anchorRate":20})
        plan = calculate(line, catalogue.get)
        self.assertFalse(plan["errors"])
        self.assertFalse(plan["missing"])
        self.assertEqual(6, plan["postCount"])
        self.assertEqual((3962.4,7010.4), (plan["width"],plan["depth"]))
        frame = plan["postFrame"]
        self.assertEqual((3048,6096), (frame["width"]["centerSpanMm"],frame["depth"]["centerSpanMm"]))
        self.assertEqual((3148,6196), (frame["width"]["outsideMm"],frame["depth"]["outsideMm"]))
        self.assertEqual((2948,5996), (frame["width"]["overallClearMm"],frame["depth"]["overallClearMm"]))
        self.assertEqual([3048,3048], frame["depth"]["bayCentresMm"])
        self.assertTrue(all(abs(x-407.2)<1e-6 for x in frame["insetsMm"].values()))
        self.assertEqual([12,48], [row["qty"] for row in plan["fixings"]])
        self.assertEqual(2160, sum(row["amount"] for row in plan["fixings"]))
        self.assertAlmostEqual(round(3148*6196*2/304.8**2*32,2)+2160, plan["total"]-baseline["total"], places=2)
        self.assertEqual(baseline["cuts"], plan["cuts"])
        self.assertAlmostEqual(plan["rafterPitch"], plan["rafterCentresMm"][1]-plan["rafterCentresMm"][0], places=3)
        self.assertIn("Overall post centres: 3048 × 6096", drawing(plan))
        self.assertIn("Floor (post frame): 3148 × 6196", drawing(plan))
        cfg["floor"]["ratePerSqft"] = None
        self.assertIsNone(calculate(line,catalogue.get)["total"])
        cfg["posts"]["centerSpanDepthMm"] = None
        self.assertIn("Enter both overall post-centre spans", " ".join(calculate(line,catalogue.get)["errors"]))

    def test_real_api_quote_and_factory_pdf(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes
        from WEOS.factory.project_engine import calculate_project

        client = TestClient(app)
        line = spec("glass")
        line["qty"] = 2
        line["options"]["pergola"].update(
            sides={"back":{"mode":"wall"}, "left":{"mode":"louvers", "sectionId":"AL60x25", "gapMm":250}},
            roofGrid={"crossEnabled":True, "crossSectionId":"AL40x80", "crossGapMm":400})
        with patch("WEOS.factory.pergola_engine.list_structural_sections", return_value=list(CAT.values())):
            draft_line = dict(line, options={"pergola":{"postHeightMm":2700}})
            draft = client.post("/api/preview", json=draft_line)
            self.assertEqual(200, draft.status_code)
            self.assertIn("DRAFT", draft.json()["svg"])
            self.assertIsNone(draft.json()["pergola"]["total"])
            self.assertEqual([], draft.json()["pergola"]["cuts"])
            draft_result = calculate_project({"lines":[draft_line]})
            self.assertEqual([], draft_result["lines"][0]["cutList"])
            self.assertIsNone(draft_result["lines"][0]["price"]["total"])
            preview = client.post("/api/preview", json=line)
            self.assertEqual(200, preview.status_code, preview.text[:200])
            plan = preview.json()["pergola"]
            self.assertEqual(8, plan["covers"][0]["pcs"])
            self.assertEqual("wall", plan["sideWork"]["back"]["mode"])
            self.assertTrue(plan["roofCrossMembers"])
            self.assertIn("left_infill", {row["role"] for row in plan["cuts"]})
            price = client.post("/api/quote/live", json=line)
            self.assertEqual(200, price.status_code, price.text[:200])
            self.assertEqual(plan["total"], price.json()["cost"]["total"])
            result = calculate_project({"lines": [line]})
            row, = result["lines"]
            self.assertEqual(plan["cuts"], row["cutList"])
            self.assertEqual(0, row["commercialTotal"])
            self.assertEqual(0, result["combined"]["commercialGrandTotal"])
            # A missing roof rate must not block saving or exporting the rest of a quote.
            line["options"]["pergola"]["coverRate"] = None
            partial = calculate_project({"lines": [line]})
            self.assertIsNone(partial["lines"][0]["price"]["total"])
            self.assertEqual(0, partial["combined"]["commercialGrandTotal"])
            pdf = build_factory_pdf_bytes(result)
            self.assertTrue(pdf.startswith(b"%PDF"))
            # Optional PDF extraction checks the actual printed rate-free contents.
            import shutil
            if shutil.which("pdftotext"):
                import subprocess
                text = subprocess.run(["pdftotext", "-", "-"], input=pdf, check=True, capture_output=True).stdout.decode()
                self.assertIn("Roof panel cuts", text)
                self.assertIn("Metal cuts", text)
                self.assertNotIn(str(plan["total"]), text)


if __name__ == "__main__":
    unittest.main()
