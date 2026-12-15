"""Louver and grille fits share one physical layout with the factory list."""
import unittest

from WEOS.factory.gate_engine import _fit_repeating_pattern, compute_gate, gate_svg


def slot(face, gap):
    return {"sizeMm": face, "gapAfterMm": gap}


class GatePatternFitTest(unittest.TestCase):
    def test_uniform_adjustment_for_mixed_sequence(self):
        placements, fit = _fit_repeating_pattern(231, [slot(25, 13), slot(40, 21)])
        self.assertTrue(fit["fits"], fit)
        self.assertEqual([p["width"] for p in placements], [25, 40, 25, 40, 25])
        self.assertEqual([p["gap"] for p in placements], [15, 23, 15, 23, None])

    def test_exact_or_capped_correction_without_negative_gaps(self):
        placements, fit = _fit_repeating_pattern(156, [slot(30, 10)])
        self.assertTrue(fit["fits"])
        self.assertEqual([p["gap"] for p in placements], [12, 12, 12, None])
        self.assertAlmostEqual(placements[-1]["start"] + placements[-1]["width"], 156)
        placements, fit = _fit_repeating_pattern(95, [slot(30, 0)])
        self.assertFalse(fit["fits"])
        self.assertEqual(fit["edgeGapMm"], 2.5)
        self.assertEqual([p["gap"] for p in placements], [0, 0, None])
        self.assertIn("not ready to quote", fit["warning"])

    def test_shared_geometry_bom_and_svg_horizontal_and_vertical(self):
        for orientation in ("horizontal", "vertical"):
            cfg = dict(
                bayType="fixed_louvers", widthMm=477, heightMm=477,
                louverOrientation=orientation, louverSpacingMode="pattern_fit",
                frameSectionId="ms_shs_75x75_3_0",
                louverSectionId="ms_shs_25x25_2_0", louverGapMm=25, msRatePerKg=150, alRatePerBar=850,
            )
            # A 327 mm clear span: exact fit with 7 members and adjusted gap.
            result = compute_gate(cfg)
            self.assertTrue(result["patternFits"], result.get("warnings"))
            meta = result["fillMetas"][0]
            self.assertEqual(meta["orientation"], orientation)
            self.assertEqual(meta["clearWidthMm"], 327)
            blades = meta["layout"]["blades"]
            cuts = [c for c in result["cuts"] if c["memberRole"] == "louver_blade"]
            self.assertEqual(len(blades), len(cuts))
            self.assertEqual(sum(row["pieces"] for row in meta["profileUsage"]), len(cuts))
            self.assertEqual([b["sectionId"] for b in blades], [c["sectionId"] for c in cuts])
            self.assertEqual([b["lengthMm"] for b in blades], [c["cutLengthMm"] for c in cuts])
            self.assertAlmostEqual(blades[-1]["y1" if orientation == "horizontal" else "x1"], 327)
            self.assertTrue(all(abs(g["adjustmentMm"]) <= 2 for g in meta["layout"]["gaps"]))
            self.assertGreater(result["cost"]["breakdown"]["iron"], 0)
            self.assertEqual(result["cost"]["breakdown"]["aluminium"], 0)
            self.assertEqual(gate_svg(cfg, quote=result).count('data-role="louver_blade"'), len(cuts))

    def test_rejects_out_of_range_counts(self):
        for bay in ("sliding_gate", "folding_privacy"):
            for mode in ("fixed_gap", "pattern_fit"):
                with self.assertRaisesRegex(ValueError, "0 to 12"):
                    compute_gate(dict(bayType=bay, widthMm=1200, heightMm=1800,
                                      foldLeft=1, foldRight=1050, louverSpacingMode=mode))
        result = compute_gate(dict(bayType="sliding_gate", widthMm=1000, heightMm=1200,
                                   foldLeft=2, foldRight=2, louverSpacingMode="pattern_fit"))
        self.assertEqual(result["leafCount"], 1)

    def test_fixed_grill_and_bad_fit_do_not_claim_quote_readiness(self):
        cfg = dict(
            bayType="fixed_grill", widthMm=251, heightMm=500,
            louverSpacingMode="pattern_fit", grillStyle="straight",
            grillOrientation="vertical", frameSectionId="ms_shs_75x75_3_0",
            grillSectionId="ms_round_12", louverGapMm=100,
        )
        result = compute_gate(cfg)
        self.assertFalse(result["patternFits"])
        self.assertFalse(result["ok"])
        self.assertTrue(any("Pattern cannot fill" in msg for msg in result["incomplete"]))
        self.assertEqual(result["fillMetas"][0]["fillType"], "grill")
        legacy = compute_gate({**cfg, "louverSpacingMode": "fixed_gap"})
        self.assertNotIn("patternFits", legacy)


    def test_custom_members_exact_coordinates_and_bom(self):
        cfg = dict(bayType="fixed_grill", fillType="grill", widthMm=477, heightMm=477,
                   frameSectionId="ms_shs_75x75_3_0", louverSpacingMode="custom_members", msRatePerKg=150,
                   customMembers=[
                       dict(sectionId="ms_shs_25x25_2_0", axis="vertical", offsetMm=70, startMm=0, endMm=225),
                       dict(sectionId="ms_shs_25x25_2_0", axis="horizontal", offsetMm=70, startMm=95, endMm=260.25),
                       dict(sectionId="ms_shs_25x25_2_0", axis="horizontal", offsetMm=164, startMm=112, endMm=302),
                   ])
        got = compute_gate(cfg)
        self.assertTrue(got["patternFits"], got.get("warnings"))
        fill = got["fillMetas"][0]
        self.assertEqual(fill["orientation"], "mixed")
        self.assertEqual(fill["supportRodCount"], 0)
        cuts = [c for c in got["cuts"] if c["memberRole"] == "grill_bar"]
        blades = fill["layout"]["blades"]
        self.assertEqual([225, 165.25, 190], [c["cutLengthMm"] for c in cuts])
        self.assertEqual([b["cutLengthMm"] for b in blades], [c["cutLengthMm"] for c in cuts])
        self.assertEqual((70, 0, 25, 225, 102, 327), tuple(blades[0][k] for k in
                         ("xMm", "yMm", "widthMm", "heightMm", "y0", "y1")))
        self.assertEqual(gate_svg(cfg, got).count('data-role="grill_bar"'), 3)
        self.assertEqual(len(fill["profileUsage"]), 3)

    def test_custom_members_invalid_is_atomic(self):
        member = dict(sectionId="ms_shs_25x25_2_0", axis="vertical", offsetMm=70, startMm=0, endMm=225)
        invalid_cases = [
            [member, dict(member, axis="horizontal", offsetMm=70, startMm=50, endMm=280)],
            [member, dict(member, offsetMm=100, endMm=333)],
            [member, dict(member, offsetMm="NaN")],
            [member, dict(member, sectionId="missing-profile")],
            [member] * 101,
            [],
        ]
        for rows in invalid_cases:
            cfg = dict(bayType="fixed_louvers", widthMm=477, heightMm=477, louverSpacingMode="custom_members",
                       frameSectionId="ms_shs_75x75_3_0", customMembers=rows)
            result = compute_gate(cfg)
            self.assertFalse(result["patternFits"])
            self.assertFalse(result["cost"]["factoryReady"])
            self.assertFalse(result["ok"])
            self.assertTrue(result.get("warnings"))
            self.assertEqual(result["fillMetas"][0]["layout"]["blades"], [])
            self.assertFalse(any(c["memberRole"] in ("louver_blade", "support_rod") for c in result["cuts"]))
            self.assertNotIn('data-role="louver_blade"', gate_svg(cfg, result))


if __name__ == "__main__":
    unittest.main()
