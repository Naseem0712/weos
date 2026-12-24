from unittest import TestCase
from WEOS.factory.fixed_glazing_catalogue import fixed_glazing_profiles
from WEOS.factory.structural_catalogue import list_structural_sections, get_structural_section
from WEOS.factory.design_cost import compute_design_cost, _connector_cut_for_fixed

class DedicatedFixedGlazingProfileTests(TestCase):
    def test_catalogue_is_separate_and_known_values_only(self):
        rows = fixed_glazing_profiles()
        self.assertEqual({r["origin"] for r in rows}, {"Indian", "Imported"})
        for r in rows:
            self.assertEqual(r["nominalSizeMm"], [25,50])
            self.assertEqual(r["maxGlassThicknessMm"], 12)
            self.assertFalse(r["separateProfileConnectorHardwareRequired"])
            self.assertFalse(r["geometryVerified"])
            self.assertFalse(r["costComplete"])
            for field in ("weightKgPerM", "stockLengthMm", "purchaseRate", "glassDeductionMm", "glassPocketMm"):
                self.assertIsNone(r[field])
            self.assertIsNone(get_structural_section(r["id"]))
            # Even supplying hypothetical rates cannot turn this profile into
            # the separate RHS joining tube.
            self.assertIsNone(_connector_cut_for_fixed({"connector":{
                "sectionId":r["id"],"faceMm":25,"depthMm":50,"lengthMm":1500,
                "ratePerM":100,"weightKgPerM":1,"stockLengthMm":3000}}, "black"))
        tubes=[s for s in list_structural_sections(material="aluminium")
               if sorted([s.get("widthMm",0),s.get("heightMm",0)])==[25,50]]
        self.assertTrue(tubes)
        self.assertTrue(all(s["shapeFamily"]=="hollow_rect" for s in tubes))
        self.assertTrue({1.5,3}.issubset({s["thicknessMm"] for s in tubes}))

    def line(self, series, glass="5mm_clear_toughened"):
        return dict(product="27mm_domal", sectionSeries="27mm_domal",system="sliding",
                    width=2425,height=1575,qty=1,trackCount=2,glassShutters=2,glass=glass,
                    colour="black_texture",mesh=False,sellingRate=1000,
                    partitions=[dict(side="left",sizeMm=825,profileSeries=series)])

    def test_w04_hold_without_inventing_profile_glass_join_or_hardware(self):
        for r in fixed_glazing_profiles():
            line=self.line(r["id"])
            q=compute_design_cost(line)
            self.assertFalse(q["costComplete"])
            self.assertFalse(q["geometryVerified"])
            self.assertTrue(q["ok"])  # evaluation ran; final cost remains blocked
            self.assertTrue(q["blockedFinalCost"])
            self.assertIsNone(q["suggestedSellRate"])
            self.assertEqual(q["total"],0)
            self.assertTrue(any(r["name"] in x and "HOLD" in x for x in q["costIssues"]))
            self.assertTrue(any("glass pocket and deduction" in x for x in q["costIssues"]))
            fixed=next(m for m in q["externalFixedModules"] if m["series"]==r["id"])
            self.assertFalse(fixed["geometryVerified"])
            self.assertIsNone(fixed["cost"])
            self.assertEqual(len(q["glass"]["panes"]),2) # main sliding only
            for field in ("cutSpecs","profiles","hardware"):
                self.assertTrue(all(x.get("module") != "Left fixed panel" for x in q[field]))
            self.assertFalse(any(x.get("use")=="fixed_connector" for x in q["profiles"]))
            from WEOS.factory.materials_list import build_quote_materials_list
            from WEOS.factory.workshop_export import supplier_order_data
            pack=build_quote_materials_list([line],customer="Synthetic")
            self.assertFalse(pack["lines"][0]["geometryVerified"])
            self.assertTrue(any("HOLD" in warning for warning in supplier_order_data(pack)["warnings"]))
            self.assertFalse(any(r["id"] in str(x.get("sectionName")) for x in pack["purchaseList"]))
        too_thick=compute_design_cost(self.line("fixed_glazing_25x50_indian","dgu_6_12_6"))
        self.assertTrue(any("exceeds the verified maximum 12 mm" in x for x in too_thick["costIssues"]))

    def test_api_exposes_glazing_profiles_without_changing_16x45(self):
        from fastapi.testclient import TestClient
        from WEOS.api.main import app
        client=TestClient(app)
        sections=client.get("/api/sections")
        self.assertEqual(sections.status_code,200)
        self.assertEqual(sections.json()["fixedGlazingProfiles"],fixed_glazing_profiles())
        self.assertFalse(any(s.get("id","").startswith("fixed_glazing_") for s in sections.json()["series"]))
        part=client.get("/api/shower/partition-glass").json()
        self.assertEqual(part["thicknessMm"],[4,5,6,8,10])
        self.assertEqual(part["fixedGlazingProfiles"],fixed_glazing_profiles())
        live = client.post("/api/quote/live", json=dict(
            self.line("fixed_glazing_25x50_indian"), editorPricingOnly=True, sellingRate=None))
        self.assertEqual(live.status_code, 200)
        actual = live.json()
        self.assertTrue(actual["designCost"]["blockedFinalCost"])
        self.assertFalse(actual["cost"]["costComplete"])
        self.assertIn("HOLD", " ".join(actual["cost"]["costIssues"]))
        self.assertIsNone(actual["selling"])
