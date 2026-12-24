"""Regression tests for additive engineering-library layouts; no saved project writes."""
import copy
import json
import subprocess
from pathlib import Path
from unittest import TestCase

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.layout_options import flatten_casement_panels
from WEOS.factory.product_setup import assign_sliding_interlocks
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export

_SOURCE = Path(__file__).parent / "website/engineering-window-presets.js"
PRESETS = {p["id"]: p for p in json.loads(subprocess.check_output(
    ["node", "-e", "console.log(JSON.stringify(require(process.argv[1])))", str(_SOURCE.resolve())]))}

class EngineeringPresetTest(TestCase):
    def entry(self, key):
        return copy.deepcopy(PRESETS[key]["entry"])

    def test_prebuilt_library_does_not_create_quote_or_override_rates(self):
        self.assertEqual(list(PRESETS), [f"W{i:02}" for i in range(1,8)])
        self.assertNotIn("entry", PRESETS["W06"])
        self.assertIn("HOLD", PRESETS["W06"]["blocked"])
        for p in PRESETS.values():
            if "entry" in p:
                self.assertFalse({"sellingRate","customer","markup","qty","quoteId"} & p["entry"].keys())

    def test_native_casement_geometry_and_hardware(self):
        for key, count in [("W01",7),("W02",4),("W07",6)]:
            c = compute_design_cost(self.entry(key))
            self.assertEqual(len(c["glass"]["panes"]), count, key)
            self.assertTrue(c["profiles"], key)
        line = self.entry("W02")
        panels = flatten_casement_panels(line["casementLayout"]["bands"])
        self.assertEqual([p["role"] for p in panels], ["openable","fix","top_hung","openable"])
        self.assertEqual([p["heightMm"] for p in panels], [1575,1075,500,1575])
        c = compute_design_cost(line)
        self.assertTrue(any("Top-hung friction stay" in p["name"] for p in c["hardware"]))
        # Removing the optional ratio restores the established equal split.
        split = line["casementLayout"]["bands"][0]["panels"][1]["subdivision"]
        split.pop("firstRatio")
        panels = flatten_casement_panels(line["casementLayout"]["bands"])
        self.assertEqual([p["heightMm"] for p in panels[1:3]], [787.5,787.5])

    def test_domal_external_fixed_25x50_picker_and_native_export(self):
        line = self.entry("W04")
        incomplete = compute_design_cost(line)
        self.assertFalse(incomplete["costComplete"])
        # Fixture only: user must pick an actual profile and local supplier rate.
        line["partitions"][0].update(profileSeries="50mm_casement_prestige",
            connector=dict(faceMm=25,depthMm=50,weightKgPerM=.67275,stockLengthMm=4876.8,ratePerM=200))
        cost = compute_design_cost(line)
        self.assertTrue(cost["costComplete"])
        self.assertEqual(len(cost["glass"]["panes"]),3)
        tube = [p for p in cost["profiles"] if p.get("use")=="fixed_connector"]
        self.assertEqual(len(tube),1)
        self.assertEqual(tube[0]["lengthM"],1.487)
        self.assertIn("25 × 50", tube[0]["name"])
        pack = build_quote_materials_list([dict(line,lineId="W04",qty=1)], customer="Synthetic test")
        cut = render_workshop_export(pack,part="cutlist")
        self.assertIn("Left fixed panel",cut)

    def test_sliding_interlocks_and_unverified_mesh(self):
        c = compute_design_cost(self.entry("W03"))
        self.assertEqual(len(c["glass"]["panes"]),3)
        count=assign_sliding_interlocks(glass_count=3,track_count=3,section_series="29mm_premium")
        self.assertEqual((count["slim"],count["renf"],count["glassReducerPcs"]),(2,2,0))
        c=compute_design_cost(self.entry("W05"))
        self.assertEqual(len(c["glass"]["panes"]),2)
        self.assertFalse(c["costComplete"])
        self.assertTrue(any("Mesh fabric" in issue for issue in c["costIssues"]))
