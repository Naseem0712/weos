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
from WEOS.factory.railing_materials import (
    bom_stock_weight_kg, get_material, rates_from_selections, stock_anchor_spacing_mm,
)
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

    def test_independent_unit_conversion_and_billable_width(self):
        with scope("WORKSPACE_A"):
            rail = api.upsert_workspace_material(api.MaterialBody(
                name="Area priced rail", category="handrail", unit="rft",
                rate=100, rateUnit="sqft", billableWidthMm=50.8,
                weightKgPerUnit=10, weightUnit="rmt",
            ))["material"]
            selected = {"handrail": rail["id"]}
            converted = rates_from_selections(selected, rail_unit="rft")
            self.assertAlmostEqual(converted["handrailPerUnit"], 100 / 6)
            self.assertAlmostEqual(converted["handrailWeightPerUnit"], 3.048)
            self.assertAlmostEqual(rates_from_selections(selected, rail_unit="rmt")["handrailWeightPerUnit"], 10)
            self.assertAlmostEqual(bom_stock_weight_kg(rail, 10, "rft"), 30.48)
        for fields in ({"rateUnit": "sqft", "widthMm": 50}, {"weightUnit": "sqm"}, {"weightUnit": "piece"}):
            with self.assertRaises(ValidationError):
                api.MaterialBody(name="Invalid rail", category="handrail", **fields)
        with self.assertRaises(ValidationError):
            api.MaterialBody(name="Invalid bracket", category="wall_connector", rateUnit="rmt")

    def test_anchor_spacing_override_and_fitting_snapshot(self):
        with scope("WORKSPACE_A"):
            body = api.MaterialBody(name="Anchor bolt", category="anchor", anchorSpacingMm=450)
            anchor = api.upsert_workspace_material(body)["material"]
            bracket = api.upsert_workspace_material(api.MaterialBody(
                name="GI bracket", category="wall_connector", model="L-100",
                widthMm=100, heightMm=75, depthMm=75, thicknessMm=10,
                unit="piece", rate=100, weightKgPerUnit=.7,
            ))["material"]
            selections = {"anchor": anchor["id"], "wall_connector": bracket["id"]}
            line = {"lineId": "fittings", "options": {"railing": {"materialSelections": selections}}}
            doc = {"companyGst": "WORKSPACE_A", "lines": [line]}
            stock.freeze_project_stock(doc, None)
            api.upsert_workspace_material(body.model_copy(update={"id": anchor["id"], "anchorSpacingMm": 850}))
            with stock.project_line_stock(doc, line, 0):
                saved = get_material(anchor["id"])
                self.assertEqual(stock_anchor_spacing_mm({}, {"anchor": saved}), 450)
                self.assertIsNone(stock_anchor_spacing_mm({"anchorSpacingFt": 1}, {"anchor": saved}))
                self.assertIsNone(stock_anchor_spacing_mm({"anchorSpacingMm": 700}, {"anchor": saved}))
                fitting = get_material(bracket["id"])
                self.assertEqual((fitting["model"], fitting["depthMm"], fitting["rateUnit"]), ("L-100", 75, "pc"))
                self.assertAlmostEqual(bom_stock_weight_kg(fitting, 3, "pc"), 2.1)
            self.assertEqual(get_material(anchor["id"])["anchorSpacingMm"], 850)
        with scope("WORKSPACE_B"):
            with stock.project_line_stock(doc, line, 0):
                self.assertIsNone(get_material(anchor["id"]))
                self.assertIsNone(get_material(bracket["id"]))

    def test_native_bom_uses_stock_terms_and_anchor_override(self):
        with scope("WORKSPACE_A"):
            rail = api.upsert_workspace_material(api.MaterialBody(
                name="Measured top rail", category="handrail", unit="RMT", rate=100,
                rateUnit="RMT", weightKgPerUnit=10, weightUnit="RMT",
            ))["material"]
            anchor = api.upsert_workspace_material(api.MaterialBody(
                name="Spaced anchor", category="anchor", rate=50, rateUnit="pc",
                weightKgPerUnit=.2, weightUnit="pc", anchorSpacingMm=450,
            ))["material"]
            cfg = {"shape": "straight", "lengthMm": 2000, "heightMm": 1000,
                   "bottomKind": "continuous", "handrail": True,
                   "materialSelections": {"handrail": rail["id"], "anchor": anchor["id"]}}
            q = compute_railing(cfg)
            hand = next(item for item in q["items"] if item["key"] == "handrail")
            self.assertEqual((hand["unit"], hand["stockUnit"], hand["rate"]), ("rft", "RMT", 30.48))
            self.assertAlmostEqual(hand["weightKg"], 20, delta=.025)
            self.assertEqual((q["anchorSpacingMm"],q["anchorCount"]), (450,5))
            explicit=compute_railing({**cfg,"anchorSpacingMm":700})
            self.assertEqual((explicit["anchorSpacingMm"],explicit["anchorCount"]), (700,3))
            anc=next(item for item in q["items"] if item["key"]=="anchors")
            self.assertAlmostEqual(anc["weightKg"],1.0)

    def test_quote_rate_edit_does_not_change_company_stock(self):
        with scope("WORKSPACE_A"):
            stock_rail = api.upsert_workspace_material(api.MaterialBody(
                name="Top rail", category="handrail", rate=100, rateUnit="RMT",
                weightKgPerUnit=2, weightUnit="RMT",
            ))["material"]
            cfg = {"shape": "straight", "lengthMm": 3000, "heightMm": 1000,
                   "bottomKind": "continuous", "handrail": True,
                   "materialSelections": {"handrail": stock_rail["id"]}}
            base = compute_railing(cfg)
            cfg["quoteRateOverrides"] = {"handrail": {"rate": 200, "unit": "RMT"},
                                          "glass": {"rate": 400, "unit": "sqft"}}
            edited = compute_railing(cfg)
            items = {row["key"]: row for row in edited["items"]}
            self.assertEqual(items["handrail"]["rate"], 60.96)
            self.assertEqual(items["glass"]["rate"], 400)
            self.assertAlmostEqual(edited["internal"]["glassMaterialCost"],
                                   edited["internal"]["purchasedGlassAreaSqFt"] * 400, delta=.05)
            self.assertGreater(edited["sellingTotal"], base["sellingTotal"])
            self.assertEqual(get_material(stock_rail["id"])["rate"], 100)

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

    def test_design_fittings_and_wide_supports_use_private_stock(self):
        with scope("WORKSPACE_A"):
            block = api.upsert_workspace_material(api.MaterialBody(
                name="Saved bracket", category="ss_pillar", rate=90, anchorsPerPiece=3,
            ))["material"]
            anchor = api.upsert_workspace_material(api.MaterialBody(
                name="Saved anchor", category="anchor", rate=11,
            ))["material"]
            cfg = dict(shape="straight", lengthMm=3000, heightMm=1000, panels=2, handrail=True,
                       wallStart=False, wallEnd=False,
                       supportSystem="bracket", extraBlocksAbove4Ft=1, blocksPerGlass=2,
                       includeBaseAnchors=True, anchorsPerRft=2,
                       fittingQuantities={"endCap": 2, "connector90": 1, "connector180": 0},
                       rates={"endCapPerPc": 25, "modularBendPerPc": 60},
                       materialSelections={"ss_pillar": block["id"], "anchor": anchor["id"]})
            q = compute_railing(cfg)
            rows = {i["key"]:i for i in q["items"]}
            self.assertEqual(rows["blocks"]["qty"], 6)
            self.assertTrue(rows["blocks"]["label"].startswith("Brackets"))
            self.assertEqual(q["segments"][0]["blockCountsPerPane"], [3, 3])
            from WEOS.factory.railing_engine import railing_quote_matches_cfg, railing_svg
            self.assertEqual(railing_svg(cfg, quote=q).count('data-spigot="1"'), 6)
            self.assertTrue(railing_quote_matches_cfg(q, cfg))
            self.assertFalse(railing_quote_matches_cfg(q, {**cfg, "extraBlocksAbove4Ft": 2}))
            self.assertEqual(rows["anchors"]["qty"], 18)
            self.assertEqual(rows["anchors"]["amount"], 198)
            self.assertEqual(rows["endCap"]["amount"], 50)
            self.assertEqual(rows["modularBend"]["amount"], 60)
            self.assertFalse({"bottomRail", "connector180"} & rows.keys())
            self.assertEqual(get_material(block["id"])["anchorsPerPiece"], 3)
            continuous = compute_railing({**cfg, "bottomKind": "block", "supportSystem": "continuous", "handrail": False})
            parts = {i["key"]:i for i in continuous["items"]}
            self.assertIn("bottomRail", parts)
            self.assertFalse({"blocks", "handrail"} & parts.keys())
            self.assertEqual(parts["bottomRail"]["lengthMm"], 3000)

    def test_independent_rail_bars_and_new_continuous_anchor_default(self):
        with scope("WORKSPACE_A"):
            bottom = api.upsert_workspace_material(api.MaterialBody(
                name="Bottom stock", category="bottom_rail", rate=60, stockLengthMm=2100,
            ))["material"]
            hand = api.upsert_workspace_material(api.MaterialBody(
                name="Top stock", category="handrail", rate=90, stockLengthMm=3658,
            ))["material"]
            cfg = dict(shape="straight", lengthMm=3048, heightMm=1000, handrail=True,
                       supportSystem="continuous", railingLengthMm=4000,
                       materialSelections={"bottom_rail": bottom["id"], "handrail": hand["id"]})
            q = compute_railing(cfg)
            rows = {row["key"]: row for row in q["items"]}
            self.assertEqual((rows["anchors"]["qty"], rows["anchors"]["rate"]), (10, 40))
            self.assertEqual(q["bottomRailAnchorCount"], 10)
            self.assertAlmostEqual(q["anchorSpacingMm"], 304.8)
            self.assertEqual(rows["bottomRail"]["lengthMm"], 3048)
            self.assertEqual(rows["handrail"]["lengthMm"], 3048)
            self.assertEqual(rows["bottomRail"]["stockPieces"], 2)
            self.assertTrue(rows["bottomRail"]["stockPlanning"]["requiresSpliceReview"])
            self.assertEqual(rows["handrail"]["stockPieces"], 1)
            self.assertFalse(rows["handrail"]["stockPlanning"]["requiresSpliceReview"])
            manual = compute_railing({**cfg, "bottomRailStockLengthMm": 4000, "anchorSpacingFt": 2,
                                      "rates": {"anchorPerPc": 0}})
            rows = {row["key"]: row for row in manual["items"]}
            self.assertEqual(rows["bottomRail"]["stockPieces"], 1)
            self.assertEqual(rows["anchors"]["rate"], 0)
            legacy = dict(cfg, bottomKind="continuous")
            del legacy["supportSystem"]
            rows = {row["key"]: row for row in compute_railing(legacy)["items"]}
            self.assertEqual(rows["anchors"]["rate"], 50)

    def test_handrail_end_choices_and_stock_join_do_not_double_count_corners(self):
        cfg = dict(shape="polyline", segments=[{"lengthMm": 5000, "turnDeg": 90}, {"lengthMm": 2000}],
                   heightMm=1000, handrail=True, supportSystem="continuous",
                   handrailStockLengthMm=3000, handrailEnds={"start": "end_cap", "end": "wall_connector"},
                   fittingQuantities={"endCap": 10})
        q = compute_railing(cfg)
        self.assertEqual(q["handrailEnds"], {"start": "end_cap", "end": "wall_connector"})
        self.assertEqual((q["endCapCount"], q["wallConnectors"]), (1, 1))
        self.assertEqual((q["connector90Count"], q["connector180Count"], q["handrailStockJoinCount"]), (1, 1, 1))
        handrail = next(i for i in q["items"] if i["key"] == "handrail")
        self.assertEqual(handrail["stockPlanning"]["spanLengthsMm"], [5000, 2000])
        disabled = compute_railing({**cfg, "handrail": False})
        self.assertFalse({"endCap", "wallConnector", "modularBend", "connector180"} &
                         {i["key"] for i in disabled["items"]})
