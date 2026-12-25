from collections import Counter
from unittest import TestCase
from WEOS.factory.s35_cut_geometry import S35_TRACK_V2_DEFAULTS, S35_PRESTIGE_V3_DEFAULTS, GULF_HEIGHT_DEFAULTS, s35_track_rule
from WEOS.factory.design_cost import compute_design_cost
from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export

BASE=dict(width=4871,height=2332,system="sliding",colour="white",glass="dgu_5_12_5",qty=1,trackCount=3,glassShutters=3,opening="side")


def line(series,**extra):
    return dict(BASE,product=series,sectionSeries=series,gulfHeightSetup=S35_TRACK_V2_DEFAULTS[series],**extra)


class S35FrameRule(TestCase):
    def test_both_series_deductions_and_installation(self):
        for series,sh,d in [("35mm_gulf",2277,50),("35mm_prestige",2248,79)]:
            rule=s35_track_rule(4871,2332,S35_TRACK_V2_DEFAULTS[series],series)
            self.assertEqual((rule["outerWidthMm"],rule["outerHeightMm"],rule["horizontalTrackMm"],
                              rule["shutterVerticalMm"],rule["shutterDeductionMm"]),(4866,2327,4830,sh,d))
            self.assertEqual((rule["actualRailMm"],rule["railClearanceMm"]),(3,2))
            custom=dict(S35_TRACK_V2_DEFAULTS[series],outerMarginWidthMm=10,outerMarginMm=0,topTrackMm=55)
            override=s35_track_rule(4871,2332,custom,series)
            self.assertEqual(override["horizontalTrackMm"],4825)
            self.assertEqual(override["shutterVerticalMm"],2332-(55-custom["topInsertionMm"]+custom["bottomTrackMm"]+5))
    def test_actual_cut_bom_for_each_configuration(self):
        for series,cut in [("35mm_gulf",2.277),("35mm_prestige",2.248)]:
            for tr,ct in [(2,2),(3,2),(3,3),(2,4),(3,4)]:
                with self.subTest(series=series,tracks=tr,count=ct):
                    item=dict(line(series),trackCount=tr,glassShutters=ct,opening="center" if ct==4 else "side")
                    legacy=compute_design_cost({k:v for k,v in item.items() if k!="gulfHeightSetup"})
                    q=compute_design_cost(item)
                    frame=Counter(round(x["lengthM"],3) for x in q["cutSpecs"] if x["use"]=="track")
                    self.assertEqual(frame,Counter({2.327:2,4.83:2}))
                    self.assertTrue(all(x["lengthM"]==cut for x in q["cutSpecs"] if x.get("verticalRuleConfirmed")))
                    hr=lambda obj:Counter((x["use"],x["lengthM"]) for x in obj["cutSpecs"] if x["use"] in {"shutter_top","shutter_bottom"})
                    self.assertEqual(hr(legacy),hr(q))
                    self.assertFalse(q["geometryVerified"])
    def test_v1_preserved_and_rejected_wrong_series(self):
        old=s35_track_rule(4871,2332,GULF_HEIGHT_DEFAULTS,"35mm_gulf")
        self.assertEqual(old["shutterVerticalMm"],2279)
        self.assertNotIn("horizontalTrackMm",old)
        with self.assertRaises(ValueError):
            s35_track_rule(4871,2332,S35_TRACK_V2_DEFAULTS["35mm_gulf"],"35mm_prestige")
    def test_cut_export_preserves_confirmed_track_but_holds_glass(self):
        for series in S35_TRACK_V2_DEFAULTS:
            html=render_workshop_export(build_quote_materials_list([line(series)]),part="cutlist")
            self.assertIn("4830",html)
            self.assertIn("Confirmed horizontal outer track rule",html)
            self.assertIn("GEOMETRY HOLD",html)
    def test_live_pricing_and_saved_options(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.project_engine import calculate_line
        with patch("WEOS.factory.company_store.gst_for_session_token",return_value="SYNTHETIC-S35"), \
             patch("WEOS.factory.company_workspace.gst_for_session_token",return_value="SYNTHETIC-S35"):
            for series, expected in [("35mm_gulf",2277),("35mm_prestige",2248)]:
                q=line(series,editorPricingOnly=True,lookupSavedRate=False)
                r=TestClient(app).post("/api/quote/live",headers={"X-WEOS-Session":"synthetic-s35"},json=q)
                self.assertEqual(r.status_code,200,r.text[:600])
                self.assertEqual(r.json()["designCost"]["gulfHeightSetup"]["shutterVerticalMm"],expected)
                self.assertEqual(calculate_line(q,include_preview=False)["options"]["gulfHeightSetup"],S35_TRACK_V2_DEFAULTS[series])


class Prestige70Rule(TestCase):
    def test_standard_and_track_override(self):
        cfg = S35_PRESTIGE_V3_DEFAULTS
        rule = s35_track_rule(4871, 2332, cfg, "35mm_prestige")
        self.assertEqual((rule["version"], rule["outerHeightMm"], rule["shutterDeductionMm"], rule["shutterVerticalMm"], rule["horizontalTrackMm"]), (3,2327,70,2257,4830))
        override = s35_track_rule(4871,2332,dict(cfg,outerMarginMm=0,topTrackMm=50,bottomTrackMm=49),"35mm_prestige")
        self.assertEqual((override["shutterDeductionMm"],override["shutterVerticalMm"]),(73,2259))
        with self.assertRaises(ValueError):
            s35_track_rule(4871,2332,dict(cfg,series="35mm_gulf"),"35mm_gulf")
        with self.assertRaises(ValueError):
            s35_track_rule(4871,2332,dict(cfg,topTrackMm=22,bottomTrackMm=1),"35mm_prestige")

    def test_cut_bom_and_historical(self):
        for tracks, count in [(2,2),(3,2),(3,3),(2,4),(3,4)]:
            item = dict(line("35mm_prestige"),trackCount=tracks,glassShutters=count,opening="center" if count==4 else "side")
            previous=compute_design_cost(item)
            corrected=compute_design_cost(dict(item,gulfHeightSetup=S35_PRESTIGE_V3_DEFAULTS))
            self.assertEqual(previous["gulfHeightSetup"]["shutterVerticalMm"],2248)
            self.assertEqual(corrected["gulfHeightSetup"]["shutterVerticalMm"],2257)
            verticals = [c for c in corrected["cutSpecs"] if c.get("verticalRuleConfirmed") and c["use"]!="track"]
            self.assertTrue(verticals)
            self.assertTrue(all(c["lengthM"]==2.257 for c in verticals))
            frames=Counter(round(c["lengthM"],3) for c in corrected["cutSpecs"] if c["use"]=="track")
            self.assertEqual(frames,Counter({2.327:2,4.83:2}))
            self.assertFalse(corrected["geometryVerified"])
            self.assertEqual(previous["gulfHeightSetup"]["version"],2)

    def test_workshop_report(self):
        html=render_workshop_export(build_quote_materials_list([dict(line("35mm_prestige"),gulfHeightSetup=S35_PRESTIGE_V3_DEFAULTS)]),part="cutlist")
        self.assertIn("Total deduction 70 mm",html)
        self.assertIn("shutter vertical 2257 mm",html)
        self.assertIn("4830",html)
        self.assertIn("GEOMETRY HOLD",html)

    def test_api_and_snapshot(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.project_engine import calculate_line
        q=dict(line("35mm_prestige"),gulfHeightSetup=S35_PRESTIGE_V3_DEFAULTS,editorPricingOnly=True,lookupSavedRate=False)
        with patch("WEOS.factory.company_store.gst_for_session_token",return_value="SYNTHETIC-S35"), patch("WEOS.factory.company_workspace.gst_for_session_token",return_value="SYNTHETIC-S35"):
            r=TestClient(app).post("/api/quote/live",headers={"X-WEOS-Session":"synthetic-s35"},json=q)
            self.assertEqual(r.status_code,200,r.text[:600])
            self.assertEqual(r.json()["designCost"]["gulfHeightSetup"]["shutterVerticalMm"],2257)
            self.assertEqual(calculate_line(q,include_preview=False)["options"]["gulfHeightSetup"],S35_PRESTIGE_V3_DEFAULTS)
