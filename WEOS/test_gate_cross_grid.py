import unittest
from WEOS.api.server import api_gate_quote
from WEOS.factory.marqt_pdf import _gate_customer_pdf_rows

BASE = dict(bayType="fixed_grill", grillStyle="straight", widthMm=600, heightMm=500,
            frameSectionId="ms_shs_75x75_3_0", grillSectionId="ms_shs_25x25_2_0",
            louverSectionId="ms_shs_25x25_2_0", crossSectionId="ms_round_12",
            louverSpacingMode="cross_grid", bladeCount=3, crossBladeCount=2, msRatePerKg=150)

class CrossGridTest(unittest.TestCase):
    def test_grid_same_geometry_bom_and_customer_specs(self):
        for axis in ("vertical", "horizontal"):
            cfg = {**BASE, "grillOrientation": axis}
            res = api_gate_quote(cfg)
            q = res["quote"]
            self.assertTrue(q["patternFits"], q.get("warnings"))
            fill = q["fillMetas"][0]
            self.assertEqual(fill["orientation"], "mixed")
            main = [b for b in fill["layout"]["blades"] if b["axis"] == axis]
            cross = [b for b in fill["layout"]["blades"] if b["axis"] != axis]
            self.assertEqual((len(main), len(cross)), (3, 8))
            cuts = [c for c in q["cuts"] if c["memberRole"] == "grill_bar"]
            self.assertEqual([c["cutLengthMm"] for c in cuts], [b["lengthMm"] for b in main+cross])
            spacing = fill["gridSpacing"]
            self.assertEqual(spacing["mainGapMm"], spacing["mainEdgeMm"])
            self.assertEqual(spacing["crossGapMm"], spacing["crossEdgeMm"])
            self.assertEqual(res["svg"].count('data-role="grill_bar"'), 11)
            self.assertGreater(q["weight"]["unitKg"], 0)
            rows = dict(_gate_customer_pdf_rows(q, {}, cfg))
            self.assertEqual(rows["PATTERN"], "Vertical + horizontal grid")
            self.assertIn("Cross", rows["CLEAR GAP"])

    def test_manual_gap_impossible_fit_and_autocount(self):
        manual = {**BASE, "bladeGapStyle": "manual", "louverGapMm": 40, "crossGapMm": 55}
        q = api_gate_quote(manual)["quote"]
        self.assertTrue(q["patternFits"])
        spacing = q["fillMetas"][0]["gridSpacing"]
        self.assertEqual((spacing["mainGapMm"], spacing["crossGapMm"]), (40, 55))
        invalid = api_gate_quote({**manual, "crossGapMm": 999})["quote"]
        self.assertFalse(invalid["patternFits"])
        self.assertFalse(invalid["ok"])
        auto = api_gate_quote({**BASE, "widthMm": 3000, "heightMm": 2000,
                              "bladeCount": None, "crossBladeCount": None})["quote"]
        self.assertTrue(auto["patternFits"], auto.get("warnings"))

    def test_single_blade_count_preserves_requested_count_and_equal_edges(self):
        cfg = {**BASE, "louverSpacingMode": "blade_count_fit", "bladeCount": 4}
        q = api_gate_quote(cfg)["quote"]
        self.assertTrue(q["patternFits"], q.get("warnings"))
        fill = q["fillMetas"][0]
        self.assertEqual(fill["bladeCount"], 4)
        self.assertEqual(fill["patternFit"]["actualGapMm"], 70)
        self.assertEqual(fill["patternFit"]["edgeGapMm"], 70)
        cfg.update(bladeGapStyle="manual", louverGapMm=30)
        manual = api_gate_quote(cfg)["quote"]["fillMetas"][0]
        self.assertEqual(manual["bladeCount"], 4)
        self.assertEqual(manual["patternFit"]["actualGapMm"], 30)

if __name__ == "__main__":
    unittest.main()
