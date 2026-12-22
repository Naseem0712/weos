"""Company-scoped exact-layer custom DGU save and costing regressions."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.main import app
from WEOS.factory import tenant_catalogue
from WEOS.factory.design_cost import _glass_cost
from WEOS.factory.glass_catalogue import build_glass_spec, get_glass
from WEOS.factory.quote_item_snapshot import build_glass_snapshot, glass_display_label


OWNER = "36AAAPA0000A1ZA"
OTHER = "27AAAPA0000A1ZA"


class CustomDGUCatalogueTest(TestCase):
    def setUp(self):
        records = {}
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.enterContext(patch.object(tenant_catalogue, "data_dir", return_value=Path(scratch.name)))
        self.enterContext(patch.object(tenant_catalogue, "get_json", side_effect=records.get))
        self.enterContext(patch.object(tenant_catalogue, "list_payloads", side_effect=lambda kind, prefix: [
            {"key": key, "payload": v} for key, v in records.items() if key.startswith(prefix)
        ]))

        def write(key, kind, data):
            records[key] = data
            return True

        self.enterContext(patch.object(tenant_catalogue, "put_json", side_effect=write))
        self.enterContext(patch("WEOS.factory.company_store.gst_for_session_token",
                                side_effect=lambda token: {"owner-fixture": OWNER, "other-fixture": OTHER}.get(token)))
        self.client = TestClient(app)
        self.headers = {"X-WEOS-Session": "owner-fixture"}
        self.other = {"X-WEOS-Session": "other-fixture"}

    def test_new_dgu_options_preserve_pane_gap_gas_rate_and_tenant_scope(self):
        fixtures = [(5, 20, 5, "air", 340), (5, 18, 5, "air", 380),
                    (6, 16, 6, "air", 380), (5, 18, 5, "argon", 410),
                    (6, 16, 6, "argon", 410)]
        ids = set()
        for g1, gap, g2, gas, price in fixtures:
            overall = g1 + gap + g2
            response = self.client.post("/api/glass/library", json={
                "name": f"DGU {g1}+{gap}A+{g2} clear toughened · {gas.title()}",
                "makeup": "dgu", "thicknessMm": overall, "overallMm": overall,
                "glass1Mm": g1, "glass2Mm": g2, "airGapMm": gap, "colour": "clear",
                "toughened": True, "fillGas": gas, "argon": gas == "argon", "rate": price
            }, headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            spec = response.json()["glass"]
            ids.add(spec["id"])
            self.assertEqual(spec["fillGas"], gas)
            self.assertEqual(spec["argon"], gas == "argon")
            self.assertEqual(spec["thicknessMm"], overall)
            self.assertEqual(spec["layersMm"], [g1, g2])
            self.assertEqual(spec["airGapMm"], gap)
            self.assertEqual(spec["rate"], price)
            self.assertEqual(spec["rateUnit"], "sqft")
            self.assertIs(spec["usesSavedRate"], True)
            self.assertNotIn("rateBreakdown", spec)
            self.assertTrue(spec["name"].endswith(gas.title()))
            self.assertEqual(spec["name"].count(gas.title()), 1)
            self.assertIn(f"₹{price}/sqft", spec["specLine"])

            # The quote/material exporter gets the selected gas identity; its
            # actual cost engine uses the tenant purchase rate, not base formula.
            token = tenant_catalogue.vendor_gst.set(OWNER)
            try:
                persisted = get_glass(spec["id"])
                self.assertEqual(persisted, spec)
                snap = build_glass_snapshot({"glass": spec["id"]})
                self.assertEqual(snap["fillGas"], gas)
                self.assertIn(gas.title(), glass_display_label(snap))
                cost = _glass_cost({"glass": spec["id"]}, width_mm=1000, height_mm=1000, qty=2,
                                   order={"areaSft": 10, "panes": [{"widthMm":1000, "heightMm":1000}]})
                self.assertEqual(cost["unitRate"], price)
                self.assertEqual(cost["amount"], 20 * price)
                self.assertEqual(cost["rateSource"], "catalogue")
            finally:
                tenant_catalogue.vendor_gst.reset(token)
        self.assertEqual(len(ids), len(fixtures))
        for route, key in [("/api/glass/library","glass"),("/api/glass/cart-options","options")]:
            rows = self.client.get(route, headers=self.headers).json()[key]
            self.assertTrue(ids.issubset({row["id"] for row in rows}))
            rows = self.client.get(route, headers=self.other).json()[key]
            self.assertTrue(ids.isdisjoint({row["id"] for row in rows}))
            rows = self.client.get(route).json()[key]
            self.assertTrue(ids.isdisjoint({row["id"] for row in rows}))

    def test_blank_rate_uses_defaults_and_shared_rates_unchanged(self):
        body = {
            "makeup":"dgu", "overallMm":28, "glass1Mm":5, "glass2Mm":5,
            "airGapMm":18, "fillGas":"argon", "toughened":True
        }
        self.assertEqual(self.client.post("/api/glass/library", json=body).status_code, 401)
        response = self.client.post("/api/glass/library", json=body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        spec = response.json()["glass"]
        self.assertEqual(spec["rate"], 360)
        self.assertNotIn("usesSavedRate", spec)
        self.assertEqual(spec["rateBreakdown"]["argonCharge"], 50)
        self.assertEqual(build_glass_spec(makeup="dgu", glass1_mm=5, glass2_mm=5,
                                          air_gap_mm=18, rate=410, argon=True)["rate"],360)
        response = self.client.post("/api/glass/library", json={**body,"rate":0}, headers=self.headers)
        self.assertEqual(response.status_code,422)
        self.assertEqual(glass_display_label({"glass_construction":"dgu",
                          "glass1Mm":5,"airGapMm":18,"glass2Mm":5}), "5+18A+5 mm DGU")
