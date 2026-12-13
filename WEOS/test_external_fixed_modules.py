from unittest import TestCase

from WEOS.factory.design_cost import compute_design_cost, compute_quote_design_costs
from WEOS.factory.layout_options import external_fixed_modules, line_layout_options
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export

GULF = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding",
            width=1425, height=1175, trackCount=3, glassShutters=2, mesh=True,
            meshShutters=1, glass="5mm_clear_toughened", qty=1)
FIXED = {"side": "bottom", "sizeMm": 330, "profileSeries": "50mm_casement_prestige"}
TUBE = {"faceMm": 12, "depthMm": 75, "weightKgPerM": .85,
        "stockLengthMm": 3600, "ratePerM": 250}


class ExternalFixedModules(TestCase):
    def test_dimensions_and_selected_series_round_trip(self):
        line = dict(GULF, options={"partitions": [FIXED]})
        parts = line_layout_options(line)["partitions"]
        self.assertEqual(parts[0]["profileSeries"], "50mm_casement_prestige")
        plan = external_fixed_modules(1425, 1175, parts + [
            {"side": "right", "sizeMm": 300, "profileSeries": "40mm_casement_standard"}])
        self.assertEqual((plan["main"]["widthMm"], plan["main"]["heightMm"]), (1125, 845))
        self.assertEqual((plan["fixed"][0]["widthMm"], plan["fixed"][1]["heightMm"]), (1425, 845))

    def test_live_item_matches_independent_gulf_and_c50(self):
        cost = compute_design_cost(dict(GULF, partitions=[FIXED]))
        alone = compute_design_cost(dict(GULF, height=845))
        self.assertEqual(cost["cutGeometry"], alone["cutGeometry"])
        self.assertEqual(cost["cutGeometry"]["jambMm"], 840)
        self.assertEqual(cost["cutGeometry"]["sashVerticalMm"], 785.4)
        self.assertEqual([(p["widthMm"], p["heightMm"]) for p in cost["glass"]["panes"]],
                         [(643, 701), (643, 701), (1369, 274)])
        self.assertGreater(cost["perWindowCost"], alone["perWindowCost"])
        self.assertFalse(cost["costComplete"])
        self.assertTrue(any("joining tube" in r for r in cost["costIssues"]))
        self.assertFalse(any(p.get("use") == "fixed_partition" for p in cost["profiles"]))
        self.assertTrue(any(p.get("module") == "Bottom fixed panel" and p["seriesId"] ==
                            "50mm_casement_prestige" and p["lengthM"] == .330
                            for p in cost["profiles"]))
        self.assertFalse(any(p.get("module") == "Bottom fixed panel" and
                             p.get("source") == "wheels" for p in cost["hardware"]))

    def test_real_live_api_and_workshop_export_include_both_modules(self):
        from fastapi.testclient import TestClient
        from WEOS.api.main import app

        line = dict(GULF, lineId="W1", partitions=[FIXED], sellingRate=1200)
        result = TestClient(app).post("/api/quote/live", json=line)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["designCost"]["cutGeometry"]["horizontalTrackMm"], 1373)
        pack = build_quote_materials_list([line], customer="Synthetic workshop")
        items = pack["lines"][0]
        self.assertEqual({p.get("seriesId") for p in items["materials"] if p.get("kind") == "profile"},
                         {"35mm_gulf", "50mm_casement_prestige"})
        self.assertEqual(len(items["glass"]["panes"]), 3)
        self.assertTrue({"sliding", "casement"}.issubset({x["profileFamily"] for x in pack["purchaseList"]}))
        output = render_workshop_export(pack, part="cutlist")
        self.assertIn("Bottom fixed panel", output)
        self.assertIn("DO NOT CUT", output)

    def test_configured_tube_charges_once_and_reduces_only_fixed_bay(self):
        cost = compute_design_cost(dict(GULF, qty=2, partitions=[dict(FIXED, connector=TUBE)]))
        self.assertEqual(cost["externalFixedModules"][0]["bounds"]["heightMm"], 845)
        self.assertEqual(cost["externalFixedModules"][1]["bounds"]["heightMm"], 318)
        self.assertEqual(cost["glass"]["panes"][-1]["heightMm"], 262)
        c = [p for p in cost["profiles"] if p.get("use") == "fixed_connector"]
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["lengthM"], 1.425)
        self.assertEqual(c[0]["amount"], 356.25)
        self.assertNotIn("joining tube", " ".join(cost["costIssues"]))

    def test_casement_with_different_external_fixed_series_remains_separate(self):
        line = dict(product="50mm_casement_prestige", sectionSeries="50mm_casement_prestige",
                    system="casement", width=1400, height=1500, glass="5mm_clear_toughened",
                    glassShutters=1, qty=1, lineId="W2", partitions=[
                    {"side": "left", "sizeMm": 350, "profileSeries": "40mm_casement_standard",
                     "connector": TUBE}])
        fixed_only = compute_design_cost(line)
        self.assertEqual(fixed_only["externalFixedModules"][0]["bounds"]["widthMm"], 1050)
        self.assertEqual(fixed_only["externalFixedModules"][1]["bounds"]["widthMm"], 338)
        self.assertTrue(any(p.get("seriesId") == "40mm_casement_standard" for p in fixed_only["profiles"]))
        pack = build_quote_materials_list([line], customer="Synthetic workshop")
        self.assertIsNone(pack["lines"][0]["c50CutPlan"])
        self.assertTrue(any(p.get("seriesId") == "40mm_casement_standard" for p in pack["lines"][0]["materials"]))

    def test_bad_fixed_geometry_fails_closed_and_fixed_shutter_is_not_a_partition(self):
        for bad in ([{**FIXED, "sizeMm": 1175}], [FIXED, FIXED]):
            cost = compute_design_cost(dict(GULF, partitions=bad))
            self.assertFalse(cost["ok"])
            self.assertFalse(cost["costComplete"])
            self.assertFalse(cost.get("cutSpecs"))
        within_track = compute_design_cost(dict(GULF, fixShutters=[1]))
        self.assertNotIn("externalFixedModules", within_track)
        self.assertEqual(within_track["cutGeometry"]["jambMm"], 1170)
        unbound = compute_design_cost(dict(GULF, partitions=[{"side": "bottom", "sizeMm": 330}]))
        self.assertFalse(unbound["costComplete"])
        self.assertFalse(unbound["ok"])
