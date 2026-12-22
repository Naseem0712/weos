"""Regression for series-scoped glazing reducers and the regular Domal L-patti."""
from copy import deepcopy
from unittest import TestCase
from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.product_loader import load_product
from WEOS.factory.workshop_export import render_workshop_export

BASE = dict(system="sliding", width=1425, height=1175, trackCount=2,
            glassShutters=2, glass="5mm_clear_toughened", qty=1, colour="black_matt")

def line(series, **changes):
    return {**BASE, "product":series, "sectionSeries":series, **changes}

class GlassReducerIsolation(TestCase):
    def test_all_non_gulf_series_no_reducer_sgu_or_dgu(self):
        series = ("27mm_domal", "27mm_high_end_domal", "25mm_prestige", "29mm_premium",
                  "31mm_gulf_lux_slim", "32mm_dual_euro", "35mm_prestige", "40mm_prestige")
        for s in series:
            for glass in ("5mm_clear_toughened", "dgu_5_12_5"):
                for public in (False, True):
                    with self.subTest(s=s, glass=glass, public=public):
                        cost = compute_design_cost(line(s, glass=glass), public_quote=public)
                        self.assertTrue(cost["ok"])
                        for key in ("profiles", "cutSpecs"):
                            self.assertFalse(any("reducer" in str(r).lower() for r in cost[key]))
                        self.assertEqual(cost["interlocks"]["glassReducerPcs"], 0)
                        self.assertFalse(any("reducer" in issue.lower() for issue in cost["costIssues"]))

    def test_stale_foreign_reducer_card_cannot_leak(self):
        product = deepcopy(load_product("27mm_domal"))
        gulf = load_product("35mm_gulf")
        product["setup"]["sliding"]["shutters"]["glassReducer"] = gulf["setup"]["sliding"]["shutters"]["glassReducer"]
        result = compute_design_cost(line("27mm_domal"), product=product)
        self.assertTrue(result["ok"])
        self.assertNotIn("glass_reducer", {p["use"] for p in result["profiles"]})

    def test_gulf_selected_single_glass_only(self):
        for public in (False, True):
            cost = compute_design_cost(line("35mm_gulf"), public_quote=public)
            self.assertEqual(cost["interlocks"]["glassReducerPcs"], 8)
            self.assertEqual(sum(p["pcs"] for p in cost["profiles"] if p["use"] == "glass_reducer"), 8)
            dgu = compute_design_cost(line("35mm_gulf", glass="dgu_5_12_5"), public_quote=public)
            self.assertEqual(dgu["interlocks"]["glassReducerPcs"], 0)

    def test_exact_prateek_dimensions_all_matt_black_stock_and_hardware(self):
        sizes = [(1425,1175,1), (1465,1480,6), (1050,1250,2)]
        lines = [line("27mm_domal", width=w, height=h, qty=q) for w,h,q in sizes]
        client = TestClient(app)
        for item in lines:
            response = client.post("/api/quote/live", json=item)
            self.assertEqual(response.status_code, 200)
            cost = response.json()["designCost"]
            self.assertEqual(cost["glass"]["glassId"], "5mm_clear_toughened")
            cuts = cost["cutSpecs"]
            vertical = [c["lengthM"] for c in cuts if c["use"] == "shutter_vertical"]
            patti = [c["lengthM"] for c in cuts if c["use"] == "interlock_slim"]
            self.assertEqual(len(vertical), 4)
            self.assertEqual(len(patti), 2)
            self.assertEqual(patti, vertical[:2])
            self.assertEqual(cost["interlocks"]["glassReducerPcs"], 0)
        pack = build_quote_materials_list(lines)
        self.assertEqual({r["sectionName"]: r["bars"] for r in pack["purchaseList"]},
                         {"2 track":12, "shutter all side":16, "interlock":6})
        self.assertEqual(pack["glassSummary"][0]["name"], "5mm Clear Toughened")
        self.assertAlmostEqual(pack["glassSummary"][0]["areaSft"], 134.79, places=2)
        self.assertEqual(sum(h["qty"] for h in pack["hardwareSummary"] if "wheel" in h["name"].lower()), 36)
        self.assertEqual(sum(h["qty"] for h in pack["hardwareSummary"] if "single-point concealed" in h["name"].lower()), 18)
        for part in ("order", "cutlist"):
            rendered = render_workshop_export(pack, part=part)
            self.assertNotIn("glass reducer", rendered.lower())
