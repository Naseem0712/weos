from copy import deepcopy
from unittest import TestCase

from WEOS.api.server import LivePriceRequest, api_quote_live
from WEOS.factory.c50_workshop import SERIES, build_c50_workshop_plan
from WEOS.factory.design_cost import _resolve_casement_clip_section, _section_rate_per_m


def quote(panels, *, glass="6mm_toughened", qty=1, **kw):
    payload = dict(product="casement_stub", sectionSeries=SERIES, system="casement",
                   width=3050, height=2940, qty=qty, glass=glass, lookupSavedRate=False,
                   mullionSize="slim", doorSize="slim",
                   casementLayout={"bands": [{"panels": panels}]})
    payload.update(kw)
    return payload, api_quote_live(LivePriceRequest(**payload))


class C50LiveCostTests(TestCase):
    def test_live_divisions_add_material_and_connectors_and_doors_add_sash_and_hardware(self):
        fixed, door = {"role": "fix"}, {"role": "door"}
        designs = [[fixed], [fixed, fixed], [fixed, door], [door, {
            "subdivision": {"axis": "horizontal", "children": [fixed, door]}
        }]]
        totals = []
        for panels, dividers, doors in zip(designs, (0, 1, 1, 2), (0, 0, 1, 2)):
            payload, response = quote(panels, qty=2, sellingRate=1200)
            design = response["designCost"]
            totals.append(response["cost"]["total"])
            self.assertEqual(design["counts"]["mullionCount"], dividers)
            self.assertEqual(design["counts"]["operable"], doors)
            self.assertEqual(design["glass"]["areaBasis"], "verified C50 cut geometry")
            plan = build_c50_workshop_plan(payload)
            for usage in ("door", "mullion", "glass_clip"):
                self.assertAlmostEqual(sum(x["lengthM"] for x in design["cutSpecs"] if x["use"] == usage),
                                       sum(x["lengthM"] * x["qty"] for x in plan["cuts"] if x["use"] == usage))
            hardware = {row["name"]: row for row in design["hardware"]}
            if dividers:
                self.assertEqual(hardware["Mullion connectors"]["qty"], 2 * dividers)
                self.assertGreater(hardware["Mullion connectors"]["amount"], 0)
            self.assertEqual(hardware["Casement corner cleat"]["qty"], 4 + 4 * doors)
            self.assertEqual(hardware["Casement corner cleat"]["unitRate"], 45)
            self.assertEqual(hardware["Casement wings angle"]["qty"], 4 + 8 * doors)
            handles = [row for name, row in hardware.items() if name.startswith("Casement handle / lock")]
            self.assertEqual(sum(row["qty"] for row in handles), doors)
            self.assertFalse({"Door connectors", "Frame connectors", "Window angles"} & hardware.keys())
        self.assertTrue(all(a < b for a, b in zip(totals, totals[1:])), totals)

    def test_mixed_bay_does_not_inflate_casement_sash_hardware(self):
        child = {
            "role": "sliding", "profileSeries": "35mm_gulf",
            "sliding": {"trackCount": 2, "glassShutters": 2, "connector": {
                "faceMm": 12, "depthMm": 75, "stockLengthMm": 4000,
                "weightKgPerM": 1.2, "ratePerM": 400,
            }},
        }
        for host in ("40mm_casement_standard", "50mm_casement_prestige"):
            for lock, rate in (("single_point", 500), ("multipoint", 1500), ("mortise", 2500)):
                with self.subTest(host=host, lock=lock):
                    _, response = quote([{"role": "door"}, child], sectionSeries=host,
                                        width=2100, height=1550, lockType=lock)
                    design = response["designCost"]
                    self.assertEqual(design["counts"]["operable"], 1)
                    self.assertEqual(design["mixedModules"][0]["series"], "35mm_gulf")
                    hardware = {row["name"]: row for row in design["hardware"] if not row.get("module")}
                    self.assertEqual(hardware["Casement corner cleat"]["qty"], 8)
                    self.assertEqual(hardware["Casement wings angle"]["qty"], 12)
                    handles = [row for name, row in hardware.items() if name.startswith("Casement handle / lock")]
                    self.assertEqual([(row["qty"], row["unitRate"]) for row in handles], [(1, rate)])
                    child_rows = [row for row in design["hardware"] if row.get("module") == "R1P2"]
                    self.assertTrue(child_rows)
                    self.assertFalse(any(row["name"].startswith("Casement ") for row in child_rows))

    def test_standard_fixed_clip_cost_uses_full_vertical_and_clear_horizontal(self):
        _, response = quote([{"role": "fix"}], sectionSeries="40mm_casement_standard",
                            width=1085, height=2200)
        cuts = [r["lengthM"] for r in response["designCost"]["cutSpecs"] if r["use"] == "glass_clip"]
        # For the standard catalogue geometry, verticals span the rebate;
        # horizontal lengths are already reduced by both bead faces.
        self.assertEqual([round(v * 1000, 2) for v in cuts], [2122.8, 2122.8, 930.69, 930.69])

    def test_length_rates_and_quantity(self):
        lengths = []
        for glass, price in (("6mm_toughened", 650), ("dgu_6_12_6", 550)):
            _, response = quote([{"role": "fix"}, {"role": "door"}], qty=3, glass=glass)
            design = response["designCost"]
            rows = [r for r in design["cutSpecs"] if r["use"] == "glass_clip"]
            run_m = sum(r["lengthM"] for r in rows)
            lengths.append(run_m)
            self.assertTrue(rows)
            self.assertTrue(all(abs(r["aluminiumPerM"] * 3.6576 - price) < .005 for r in rows))
            self.assertAlmostEqual(design["glassClipCost"], run_m * 3 * price / 3.6576, delta=.07)
        self.assertAlmostEqual(*lengths)

    def test_saved_kg_default_is_replaced_but_editable_linear_rate_is_retained(self):
        setup = {"glassClips": {"sg": {"section": {"name": "clip sg", "weightKgPerM": .3,
                 "rate": 450, "rateUnit": "kg", "stdLength": "12, 16"}}}}
        section = _resolve_casement_clip_section(setup, series_id=SERIES, glass_kind="6mm_toughened")
        self.assertAlmostEqual(_section_rate_per_m(section) * 3.6576, 650, delta=.005)
        custom = deepcopy(setup)
        custom["glassClips"]["sg"]["section"].update(rate=60, rateUnit="rft")
        section = _resolve_casement_clip_section(custom, series_id=SERIES, glass_kind="6mm_toughened")
        self.assertAlmostEqual(_section_rate_per_m(section) * 4.8768, 960)
