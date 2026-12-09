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
            self.assertIsNone(drawing(calculate(line, CAT.get)))
        old = dict(spec(), options={})
        self.assertIsNone(drawing(calculate(old, CAT.get)))

    def test_real_api_quote_and_factory_pdf(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes
        from WEOS.factory.project_engine import calculate_project

        client = TestClient(app)
        line = spec("glass")
        line["qty"] = 2
        with patch("WEOS.factory.pergola_engine.list_structural_sections", return_value=list(CAT.values())):
            preview = client.post("/api/preview", json=line)
            self.assertEqual(200, preview.status_code, preview.text[:200])
            plan = preview.json()["pergola"]
            self.assertEqual(8, plan["covers"][0]["pcs"])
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
