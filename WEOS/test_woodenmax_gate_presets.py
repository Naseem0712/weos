from unittest import TestCase

from WEOS.factory.special_commercial import special_commercial
from WEOS.factory.woodenmax_gate_presets import hide_unverified_preset_prices, prepare_fixed_preset


class WoodenMaxPresetTests(TestCase):
    frame = {"sectionId": "frame", "material": "mild_steel", "shape": "hollow_sq", "purchaseRate": 17}
    blade = {"sectionId": "blade", "material": "mild_steel", "shape": "hollow_rect", "purchaseRate": 29}
    cfg = {
        "woodenmaxPreset": "woodenmax-fixed-vertical-louvers", "bayType": "fixed_louvers",
        "louverOrientation": "vertical", "frameSectionId": "frame", "louverSectionId": "blade",
        "msRatePerKg": 999, "alRatePerBar": 888, "msBarWeightKg": 777, "msStockFt": 666,
        "hardwarePackageAmount": 555, "fabRatePerSft": 53, "coatingRate": 11,
        "woodenmaxRatesConfirmed": True, "qty": 1, "widthMm": 1829, "heightMm": 2134,
    }

    def section(self, k):
        rod = {"sectionId": "ms_round_12", "material": "mild_steel", "shape": "solid_round", "widthMm": 12, "purchaseRate": 23}
        return {"frame": self.frame, "blade": self.blade, "ms_round_12": rod}.get(k)

    def test_confirmed_workspace_prices_never_take_legacy_overrides(self):
        cfg, issues = prepare_fixed_preset(self.cfg, self.section, lambda _,k: self.section(k),
                                           "workspace-a", coating_enabled=True)
        self.assertFalse(issues)
        self.assertNotIn("msRatePerKg", cfg)
        self.assertNotIn("alRatePerBar", cfg)
        self.assertNotIn("msBarWeightKg", cfg)
        self.assertNotIn("msStockFt", cfg)
        self.assertFalse(cfg["hardwareUsePackage"])
        self.assertEqual(cfg["hardwarePackageAmount"], 0)
        self.assertEqual(cfg["fabRatePerSft"], 53)
        self.assertEqual(cfg["coatingRate"], 11)
        self.assertIn("installation excluded", cfg["quoteScope"])

    def test_missing_or_unverified_costs_fail_closed_with_real_geometry_remaining(self):
        cfg, issues = prepare_fixed_preset(self.cfg | {"woodenmaxRatesConfirmed": False, "fabRatePerSft": None},
                                           self.section, lambda _,key: None, "workspace-b", coating_enabled=True)
        self.assertGreaterEqual(len(issues), 4)
        self.assertEqual(cfg["fabRatePerSft"], -1)
        quote = {"qty": 1, "areaSft": 42, "incomplete": issues, "cuts": [{"pieces": 1, "usedKg": 12}],
                 "cost": {"factoryReady": False, "total": 2900}, "nests": {"frame": {"costAmount": 1900}},
                 "weight": {"complete": True, "totalKg": 12}, "coating": {"amount": 1000}}
        hide_unverified_preset_prices(quote, self.cfg["woodenmaxPreset"], issues)
        self.assertFalse(quote["woodenmaxPreset"]["ready"])
        self.assertIsNone(quote["nests"]["frame"]["costAmount"])
        self.assertIsNone(quote["cost"]["total"])
        self.assertEqual(quote["weight"]["totalKg"], 12)
        c = special_commercial(quote, self.cfg | {"sellingRate": 10000}, "gate")
        self.assertIsNone(c["sellingAmount"])
        self.assertTrue(c["errors"])

    def test_reference_only_and_wrong_profile_rejected_without_substitution(self):
        for variant in ({"woodenmaxPreset": "woodenmax-cnc-reference"}, {"bayType": "sliding_gate"},
                        {"frameSectionId": "does-not-exist"}, {"louverOrientation": "horizontal"},
                        {"louverPattern": [{"sectionId": "frame"}]}):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                prepare_fixed_preset(self.cfg | variant, self.section, lambda _,k: self.section(k),
                                     "workspace-a", coating_enabled=True)

    def test_collapsible_geometry_uses_exact_structural_sections_but_never_prices(self):
        frame = self.frame | {"widthMm": 75, "heightMm": 75, "thicknessMm": 3}
        bar = {"sectionId": "round", "material": "mild_steel", "shape": "solid_round", "widthMm": 12}
        sections = {"frame": frame, "round": bar}
        raw = self.cfg | {"woodenmaxPreset": "woodenmax-collapsible-3-plus-1", "bayType": "folding_door",
                          "foldLeft": 3, "foldRight": 1, "fillType": "grill", "grillOrientation": "vertical",
                          "grillSectionId": "round"}
        cfg, issues = prepare_fixed_preset(raw, sections.get, lambda _, k: sections.get(k), "owner-a",
                                           coating_enabled=True)
        self.assertEqual(cfg["leafFrameSectionId"], "frame")
        self.assertEqual(cfg["grillSectionId"], "round")
        self.assertIn("Geometry draft only", issues[0])
        with self.assertRaises(ValueError):
            prepare_fixed_preset(raw | {"foldLeft": 2}, sections.get, lambda _,k: sections.get(k),
                                 "owner-a", coating_enabled=True)

    def test_complete_workspace_costs_quote_using_normal_sale_unit_math(self):
        quote = {"qty": 2, "areaSft": 42, "incomplete": [], "nests": {},
                 "cost": {"factoryReady": True, "total": 2000}, "weight": {"complete": True},
                 "coating": {}}
        hide_unverified_preset_prices(quote, self.cfg["woodenmaxPreset"], [])
        self.assertTrue(quote["woodenmaxPreset"]["ready"])
        c = special_commercial(quote, self.cfg | {"markupPercent": 20}, "gate")
        self.assertEqual(c["sellingAmount"], 2400)
        self.assertFalse(c["errors"])

    def test_engine_prices_only_the_current_workspace_including_support_rods(self):
        from unittest.mock import patch

        from WEOS.factory import tenant_catalogue as tc
        from WEOS.factory.gate_engine import compute_gate, gate_svg
        from WEOS.factory.structural_catalogue import get_structural_section

        frame, blade, rod = "ms_shs_75x75_3_0", "ms_rhs_50x25_1_6", "ms_round_12"
        base = {sid: get_structural_section(sid) for sid in (frame, blade, rod)}
        cfg = self.cfg | {"frameSectionId": frame, "louverSectionId": blade, "louverGapMm": 28,
                          "finish": "none", "coatingMode": "none"}

        @tc.memoize_export_catalogue_reads
        def run(current):
            q = compute_gate(current)
            return q, gate_svg(current, quote=q)

        costs = []
        for workspace, rate, missing in (("dummy-a", 61, False), ("dummy-b", 101, False),
                                         ("dummy-missing-rod", 61, True)):
            token = tc.vendor_gst.set(workspace)
            try:
                rows = {sid: {**row, "id": sid, "purchaseRate": rate, "purchaseRateUnit": "kg"}
                        for sid, row in base.items() if sid != rod or not missing}
                with patch.object(tc, "get_json", side_effect=lambda key: next(
                    (r for sid, r in rows.items() if key.endswith(sid)), None
                )), patch.object(tc, "list_payloads", return_value=[{"payload": row} for row in rows.values()]):
                    for kind, orientation, gap in (("vertical", "vertical", 28), ("horizontal", "horizontal", 30)):
                        q, svg = run(cfg | {"woodenmaxPreset": f"woodenmax-fixed-{kind}-louvers",
                                            "louverOrientation": orientation, "louverGapMm": gap})
                        self.assertIn('data-model-system="gate"', svg)
                        self.assertEqual(q["woodenmaxPreset"]["ready"], not missing)
                        costs.append(q["cost"]["total"])
                        if missing:
                            self.assertTrue(any("support rod" in err for err in q["incomplete"]))
            finally:
                tc.vendor_gst.reset(token)
        self.assertGreater(costs[2], costs[0])
        self.assertGreater(costs[3], costs[1])
        self.assertEqual(costs[4:], [None, None])
