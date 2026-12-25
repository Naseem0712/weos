"""Owner-confirmed partial Gulf workshop height; no width or master changes."""
from collections import Counter
from unittest import TestCase

from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.s35_cut_geometry import GULF_HEIGHT_DEFAULTS, gulf_height_rule
from WEOS.factory.workshop_export import render_workshop_export

LINE = dict(product="35mm_gulf", sectionSeries="35mm_gulf", system="sliding",
            width=4871, height=2332, trackCount=3, glassShutters=3,
            glass="dgu_5_12_5", colour="white", qty=1, opening="side")


def cuts(q, tags):
    return Counter((v["use"], v["lengthM"]) for v in q["cutSpecs"] if v["use"] in tags)


class GulfItemHeight(TestCase):
    def test_outer_margin_precedes_track_deduction(self):
        rule = gulf_height_rule(2332, GULF_HEIGHT_DEFAULTS)
        self.assertEqual((rule["outerHeightMm"], rule["shutterDeductionMm"], rule["shutterVerticalMm"]),
                         (2327, 48, 2279))
        self.assertEqual(gulf_height_rule(2332, dict(GULF_HEIGHT_DEFAULTS, outerMarginMm=0))["shutterVerticalMm"], 2284)
        self.assertEqual(gulf_height_rule(2332, dict(GULF_HEIGHT_DEFAULTS, topTrackMm=35))["shutterVerticalMm"], 2274)

    def test_native_height_adjusts_weight_cost_glass_and_no_width_changes(self):
        before = compute_design_cost(LINE)
        new_line = dict(LINE, gulfHeightSetup=dict(GULF_HEIGHT_DEFAULTS))
        new = compute_design_cost(new_line)
        self.assertEqual(cuts(new, {"shutter_handle","interlock_slim","interlock_renf"}),
                         Counter({("shutter_handle", 2.279):2,("interlock_slim",2.279):2,("interlock_renf",2.279):2}))
        self.assertEqual(cuts(before, {"shutter_top","shutter_bottom"}),cuts(new, {"shutter_top","shutter_bottom"}))
        self.assertEqual([x["widthMm"] for x in before["glass"]["panes"]],[x["widthMm"] for x in new["glass"]["panes"]])
        self.assertNotEqual(before["glass"]["heightMm"],new["glass"]["heightMm"])
        self.assertNotEqual(before["aluminiumCost"],new["aluminiumCost"])
        self.assertNotEqual(before["glassCost"],new["glassCost"])
        self.assertFalse(new["geometryVerified"])
        self.assertTrue(new.get("gulfHeightSetup"))
        self.assertNotIn("gulfHeightSetup",before)
        self.assertEqual(compute_design_cost(LINE),before)
        html = render_workshop_export(build_quote_materials_list([new_line]),part="cutlist")
        self.assertIn("2279",html)
        self.assertIn("Confirmed Gulf vertical rule",html)
        self.assertIn("GEOMETRY HOLD",html)

    def test_same_height_across_configurations_and_override_is_local(self):
        for count,tracks in [(2,2),(2,3),(3,3),(4,2),(4,3)]:
            with self.subTest(count=count,tracks=tracks):
                item=dict(LINE,glassShutters=count,trackCount=tracks,opening="center" if count==4 else "side",
                          gulfHeightSetup=dict(GULF_HEIGHT_DEFAULTS, bottomTrackMm=40))
                q=compute_design_cost(item)
                self.assertEqual(q["gulfHeightSetup"]["shutterVerticalMm"],2269)
                self.assertTrue(all(r["lengthM"]==2.269 for r in q["cutSpecs"] if r.get("verticalRuleConfirmed")))
        q=compute_design_cost(dict(LINE,gulfHeightSetup=GULF_HEIGHT_DEFAULTS))
        self.assertEqual(q["gulfHeightSetup"]["shutterVerticalMm"],2279)
        domal=dict(LINE, product="27mm_domal",sectionSeries="27mm_domal",
                   trackCount=2,glassShutters=2,glass="5mm_clear_toughened")
        self.assertEqual(compute_design_cost(domal),
                         compute_design_cost(dict(domal,gulfHeightSetup=GULF_HEIGHT_DEFAULTS)))

    def test_invalid_and_existing_historical_setting(self):
        with self.assertRaises(ValueError):
            gulf_height_rule(2332,dict(GULF_HEIGHT_DEFAULTS,topTrackMm=10))
        q=compute_design_cost(dict(LINE,gulfHeightSetup=dict(GULF_HEIGHT_DEFAULTS,topTrackMm=10)))
        self.assertNotIn("gulfHeightSetup",q)
        self.assertFalse(q["geometryVerified"])
        old=compute_design_cost(LINE)
        self.assertEqual(old,compute_design_cost(dict(LINE,gulfHeightSetup=None)))
        self.assertEqual(old,compute_design_cost(dict(LINE,gulfHeightSetup=None,options={"gulfHeightSetup":GULF_HEIGHT_DEFAULTS})))

    def test_authenticated_live_endpoint_and_line_options(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.project_engine import calculate_line
        cfg=dict(GULF_HEIGHT_DEFAULTS,outerMarginMm=0)
        line=dict(LINE,gulfHeightSetup=cfg,editorPricingOnly=True,lookupSavedRate=False)
        with patch("WEOS.factory.company_store.gst_for_session_token",return_value="SYNTHETIC-GULF"), \
             patch("WEOS.factory.company_workspace.gst_for_session_token",return_value="SYNTHETIC-GULF"):
            response=TestClient(app).post("/api/quote/live",headers={"X-WEOS-Session":"synthetic-gulf"},json=line)
            self.assertEqual(response.status_code,200,response.text[:600])
            self.assertEqual(response.json()["designCost"]["gulfHeightSetup"]["shutterVerticalMm"],2284)
        calc=calculate_line(line,include_preview=False)
        self.assertEqual(calc["options"]["gulfHeightSetup"],cfg)
