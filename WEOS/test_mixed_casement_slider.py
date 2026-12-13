import unittest

from WEOS.factory.c50_workshop import build_casement_workshop_plan
from WEOS.factory.design_cost import compute_design_cost


class MixedCasementSlidingTest(unittest.TestCase):
    def line(self, host="50mm_casement_prestige"):
        return {
            "product":host,"sectionSeries":host,"system":"casement",
            "width":2200,"height":1600,"qty":2,"glass":"10mm_toughened","colour":"black",
            "windowServiceRates":{"labourPerSft":123,"installationPerSft":25},
            "casementLayout":{"bands":[{"panels":[
                {"role":"fix","widthMm":1000},
                {"role":"sliding","widthMm":1200,"profileSeries":"35mm_gulf","sliding":{
                    "trackCount":2,"glassShutters":2,
                    "connector":{"faceMm":25,"depthMm":75,"weightKgPerM":1.4,"ratePerM":400,
                                 "stockLengthMm":4876.8,"coatingPerM":30},
                }},
            ]}]},
        }

    def test_clear_bay_and_quote(self):
        for host in ("50mm_casement_prestige","40mm_casement_standard"):
            with self.subTest(host=host):
                line = self.line(host)
                workshop = build_casement_workshop_plan(line,mixed_host=True)
                bay = workshop["slidingBays"][0]
                cost = compute_design_cost(line)
                self.assertTrue(cost["ok"], cost)
                self.assertTrue(cost["mixedCasementBay"])
                self.assertEqual(len(cost["mixedModules"]),1,cost["costIssues"])
                module = cost["mixedModules"][0]
                self.assertAlmostEqual(module["heightMm"],bay["heightMm"] - 50)
                self.assertAlmostEqual(module["widthMm"],bay["widthMm"] - 50)
                self.assertEqual(len(cost["glass"]["panes"]), 3)
                self.assertEqual(len([p for p in cost["glass"]["panes"] if p.get("module")=="R1P2"]),2)
                self.assertEqual(sum(s["qty"] for s in cost["profiles"] if s.get("use")=="outer_frame"),4)
                self.assertEqual(sum(s["qty"] for s in cost["profiles"] if s.get("use")=="mullion"),1)
                self.assertEqual(len([s for s in cost["cutSpecs"] if s.get("use")=="fixed_connector"]),4)
                self.assertTrue(any(s.get("use")=="track" or str(s.get("use")).startswith("track_") for s in cost["cutSpecs"]),cost["cutSpecs"])
                self.assertTrue(any(h.get("module")=="R1P2" and "wheel" in h["name"].lower() for h in cost["hardware"]))
                self.assertFalse(any("hinge" in h["name"].lower() and h["qty"] for h in cost["hardware"]))
                self.assertAlmostEqual(cost["labourAmount"],2200*1600/1_000_000*10.7639*123*2,2)
                self.assertAlmostEqual(cost["installationAmount"],2200*1600/1_000_000*10.7639*25*2,2)
                self.assertAlmostEqual(cost["perWindowCost"],
                     cost["breakdown"]["aluminium"]+cost["breakdown"]["coating"]+cost["hardwareCost"]/2+
                     cost["breakdown"]["glass"]+cost["breakdown"]["labour"]+cost["breakdown"]["installation"],delta=.04)

    def test_live_pricing_and_workshop_use_same_mixed_bom(self):
        from fastapi.testclient import TestClient
        from WEOS.api.server import app
        from WEOS.factory.materials_list import materials_rows_for_line
        from WEOS.factory.pdf_engine import build_factory_pdf_bytes
        from pypdf import PdfReader
        from io import BytesIO

        line = self.line()
        with TestClient(app) as client:
            response = client.post("/api/quote/live", json=line)
            self.assertEqual(response.status_code, 200, response.text[:1000])
            design = response.json()["designCost"]
            self.assertEqual(len(design["mixedModules"]), 1, design.get("costIssues"))
            response = client.post("/api/quote/materials-list", json={"lines":[line]})
            self.assertEqual(response.status_code, 200, response.text[:1000])
            self.assertIn("Rectangular joining tube".lower(), response.text.lower())
        materials = materials_rows_for_line(line)
        self.assertEqual(len(materials["glass"]["panes"]), 3)
        self.assertIsNone(materials["c50CutPlan"])
        pdf = build_factory_pdf_bytes({"lines":[{**line,"designCost":design}]})
        pdf_text = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
        self.assertIn("R1P2 adapter top", pdf_text)
        self.assertIn("R1P2 slider 1", pdf_text)

    def test_missing_adapter_and_invalid_track_get_no_slider_cuts(self):
        for missing in ("connector","trackCount"):
            with self.subTest(missing=missing):
                line=self.line()
                del line["casementLayout"]["bands"][0]["panels"][1]["sliding"][missing]
                cost=compute_design_cost(line)
                self.assertFalse(cost["costComplete"])
                self.assertFalse(cost["geometryVerified"])
                self.assertTrue(cost["costIssues"])
                self.assertIsNone(cost["suggestedSellRate"])
                self.assertFalse(any(s.get("module")=="R1P2" for s in cost["cutSpecs"]))
                self.assertEqual(len(cost["glass"]["panes"]),1)
        line=self.line()
        line["casementLayout"]["bands"][0]["panels"][1]["sliding"]["trackCount"]=4
        cost=compute_design_cost(line)
        self.assertFalse(cost["costComplete"])
        self.assertIn("configured track", " ".join(cost["costIssues"]))


if __name__ == "__main__":
    unittest.main()
