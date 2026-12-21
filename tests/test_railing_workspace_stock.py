"""Workspace rail stock must stay private and quote fittings must stay pinned."""
import unittest
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from WEOS.api import railing_workspace_stock as api
from WEOS.factory import railing_workspace_stock as stock
from WEOS.factory.railing_engine import compute_railing
from WEOS.factory.railing_materials import get_material
from WEOS.factory.tenant_catalogue import vendor_gst


@contextmanager
def scope(tenant=None, *, verified=True):
    catalog = vendor_gst.set(tenant)
    rail = stock.verified_stock_workspace.set(tenant if verified else None)
    try:
        yield
    finally:
        stock.verified_stock_workspace.reset(rail)
        vendor_gst.reset(catalog)


class TestRailWorkspaceStock(unittest.TestCase):
    def setUp(self):
        self.rows = {}
        self.reads = []
        self.addCleanup(patch.stopall)
        patch.object(stock, "get_json", self.get).start()
        patch.object(stock, "mutate_json", self.mutate).start()

    def get(self, key, *, strict):
        self.assertTrue(strict)
        self.reads.append(key)
        return deepcopy(self.rows.get(key))

    def mutate(self, key, kind, edit, *, create=False):
        if key not in self.rows and not create:
            raise FileNotFoundError()
        result = edit(deepcopy(self.rows.get(key)), None)
        self.rows[key] = deepcopy(result)
        return result

    def handrail(self, name="Slot rail", rate="256.5", material_id=None):
        return api.MaterialBody(id=material_id, name=name, rate=rate, unit="rft",
                                category="handrail", weightKgPerUnit="1.25", sizeMm="38×38")

    def test_private_stock_and_presets_read_create_edit(self):
        with scope("WORKSPACE_A"):
            self.assertEqual(api.get_workspace_stock(), {"materials": [], "presets": []})
            a = api.upsert_workspace_material(self.handrail())["material"]
            config = api.PresetConfig(
                rates={"glassPerSqft": "450", "blockPerPc": ""},
                materialSelections={"handrail": a["id"]},
                manualRatePerUnit="1350",
                glassThicknessMm="10",
            )
            preset = api.upsert_workspace_preset(api.PresetBody(name="Bespoke", config=config))["preset"]
            self.assertEqual(preset["config"]["manualRatePerUnit"], 1350)
            self.assertEqual(get_material(a["id"])["weightKgPerUnit"], 1.25)
            saved = api.upsert_workspace_material(self.handrail(name="Slot A", rate=280,
                                                                  material_id=a["id"]))["material"]
            self.assertEqual(saved["id"], a["id"])
            self.assertEqual(api.get_workspace_stock()["materials"][0]["rate"], 280)
            with self.assertRaises(HTTPException) as err:
                api.upsert_workspace_preset(api.PresetBody(name="bespoke", config=config))
            self.assertEqual(err.exception.status_code, 409)
            updated = api.upsert_workspace_preset(api.PresetBody(id=preset["id"],
                      name="Updated", config=config))["preset"]
            self.assertEqual(updated["id"], preset["id"])
        with scope("WORKSPACE_B"):
            self.assertEqual(api.get_workspace_stock(), {"materials": [], "presets": []})
            self.assertIsNone(get_material(a["id"]))
            with self.assertRaises(HTTPException) as err:
                api.upsert_workspace_material(self.handrail(material_id=a["id"]))
            self.assertEqual(err.exception.status_code, 404)
            with self.assertRaises(HTTPException) as err:
                api.upsert_workspace_preset(api.PresetBody(name="copy A", config=config))
            self.assertEqual(err.exception.status_code, 404)
            with self.assertRaises(HTTPException) as err:
                api.upsert_workspace_preset(api.PresetBody(id=preset["id"], name="edit A", config=config))
            self.assertEqual(err.exception.status_code, 404)

    def test_no_session_denies_stock_and_public_quote_scoping(self):
        with scope("WORKSPACE_A"):
            material = api.upsert_workspace_material(self.handrail())["material"]
        with scope("WORKSPACE_A", verified=False):
            count = len(self.reads)
            self.assertIsNone(get_material(material["id"]))
            with self.assertRaises(HTTPException) as err:
                api.get_workspace_stock()
            self.assertEqual(err.exception.status_code, 401)
            self.assertEqual(len(self.reads), count)
        with scope("WORKSPACE_B"):
            token = vendor_gst.set("WORKSPACE_A")
            try:
                self.assertIsNone(get_material(material["id"]))
                self.assertIsNone(stock.authenticated_workspace())
            finally:
                vendor_gst.reset(token)

    def test_saved_project_keeps_fitting_and_price_snapshot(self):
        with scope("WORKSPACE_A"):
            first = api.upsert_workspace_material(self.handrail(rate=250))["material"]
            line = {"lineId": "rail1", "options": {"railing": {
                "materialSelections": {"handrail": first["id"]},
                "shape": "straight", "lengthMm": 1800, "heightMm": 1000, "handrail": True,
            }}}
            cfg = line["options"]["railing"]
            first_quote = compute_railing(cfg)
            first_hand = next(item for item in first_quote["items"] if item["key"] == "handrail")
            self.assertEqual(first_hand["rate"], 250)
            self.assertEqual(first_hand["materialName"], "Slot rail")
            doc = {"companyGst": "WORKSPACE_A", "lines": [line],
                   "_railingStockByLine": {"bad client data": {"forged": {}}}}
            stock.freeze_project_stock(doc, None)
            self.assertNotIn("bad client data", doc["_railingStockByLine"])
            api.upsert_workspace_material(self.handrail(rate=400, name="Changed stock", material_id=first["id"]))
            self.assertEqual(get_material(first["id"])["rate"], 400)
            self.assertNotIn("availableQty", doc["_railingStockByLine"]["id:rail1"][first["id"]])
            with stock.project_line_stock(doc, line, 0):
                pinned = get_material(first["id"])
                self.assertEqual(pinned["rate"], 250)
                self.assertEqual(pinned["name"], "Slot rail")
                pinned_quote = compute_railing(cfg)
                self.assertEqual(pinned_quote["sellingTotal"], first_quote["sellingTotal"])
                hand = next(item for item in pinned_quote["items"] if item["key"] == "handrail")
                self.assertEqual((hand["materialName"], hand["rate"]), ("Slot rail", 250))
            saved_again = {"companyGst": "WORKSPACE_A", "lines": [line]}
            stock.freeze_project_stock(saved_again, doc)
            with stock.project_line_stock(saved_again, line, 0):
                self.assertEqual(get_material(first["id"])["rate"], 250)
        with scope("WORKSPACE_B"):
            with stock.project_line_stock(doc, line, 0):
                self.assertIsNone(get_material(first["id"]))
        with scope("WORKSPACE_A", verified=False):
            with stock.project_line_stock(doc, line, 0):
                self.assertIsNone(get_material(first["id"]))

    def test_validation_rejects_unexpected_identity_or_bad_amount(self):
        for values in ({"name": "Rail", "companyGst": "B"}, {"name": " "},
                       {"name": "Rail", "rate": "-1"}, {"name": "Rail", "rate": "NaN"},
                       {"name": "Rail", "rate": True}):
            with self.assertRaises(ValidationError):
                api.MaterialBody.model_validate(values)

    def test_storage_failure_not_presented_as_empty(self):
        with scope("WORKSPACE_A"), patch.object(stock, "get_json", side_effect=ConnectionError):
            with self.assertRaises(HTTPException) as err:
                api.get_workspace_stock()
            self.assertEqual(err.exception.status_code, 503)
