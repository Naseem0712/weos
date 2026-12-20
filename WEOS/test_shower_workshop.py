"""Validate site and purchasing reports through both paths without writing inventory."""
from unittest import TestCase
from unittest.mock import patch
from base64 import b64decode
import re

from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.factory.workshop_export import render_workshop_export


def shower(i, finish="matt_black", origin="indian"):
    cfg = dict(widthMm=700,heightMm=700,operation="fixed",shape="straight",
               frameKind="profile",showerDesigner=True,profileOrigin=origin,
               outerChokhat=False,colour=finish)
    return dict(lineId=f"shower-test-{i}",product="shower_partition",width=700,height=700,
                qty=1,options={"shower":cfg},amount=123456.78)


class ShowerWorkshopTest(TestCase):
    def test_offcuts_reduce_purchase_and_do_not_cross_finish_or_origin(self):
        lines = [shower(1), shower(2), shower(3, "brush_gold"), shower(4, origin="imported")]
        pack = build_quote_materials_list(lines, customer="Synthetic")
        self.assertEqual(3, len(pack["showerPurchasePlan"]))
        shared, *others = pack["showerPurchasePlan"]
        self.assertEqual(2, shared["bars"])
        self.assertEqual(8, sum(len(b["cuts"]) for b in shared["allocations"]))
        # 700 mm stock pieces fit 4/bar; use a smaller cut to show real saved bars
        self.assertTrue(all(p["standalone"]==p["bars"]==1 for p in others))
        lines = [shower(1),shower(2),shower(3)]
        for l in lines:
            l.update(width=300,height=600)
        plan = build_quote_materials_list(lines,customer="Synthetic")["showerPurchasePlan"][0]
        self.assertLess(plan["bars"],plan["standalone"])
        self.assertTrue(any(len({c[0] for c in b["cuts"]})>1 for b in plan["allocations"]))
        self.assertTrue(all(b["left"]>=0 for b in plan["allocations"]))

    def test_generated_workshop_has_drawing_and_hardware_without_prices(self):
        line = shower(1)
        line.update(width=1600,height=2100)
        line["options"]["shower"].update(operation="hinged",halfWall=True,halfWallWidthMm=800,
                                          halfWallHeightMm=1050,hingesPerDoor=5,hingeType="flap")
        pack=build_quote_materials_list([line],customer="Synthetic",include_elevations=True)
        self.assertTrue(pack["lines"][0]["glass"]["panes"][0]["templateRequired"])
        self.assertFalse(pack["lines"][0]["geometryVerified"])
        pages=[render_workshop_export(pack,part=p) for p in (None,"cuts","order")]
        for body in pages:
            self.assertNotIn("123456.78",body)
            self.assertNotIn("₹",body)
            self.assertIn("Flap hinge",body)
        self.assertIn("<td>5</td>",pages[1])
        self.assertIn("Nominal span",pages[1])
        self.assertIn("sill 1050 mm",pages[1])
        self.assertIn("Shower bar reuse plan",pages[2])
        diagram=b64decode(re.search(r'data:image/svg\+xml;base64,([^"]+)',pages[1])[1]).decode()
        self.assertIn('data-quote-view="plan"',diagram)
        self.assertIn('data-quote-view="side"',diagram)

    def test_saved_workshop_keeps_owner_revision_and_approval_checks(self):
        from fastapi.testclient import TestClient
        from WEOS.api import server
        doc = dict(companyGst="36ABCDE1234F1Z9", quotationId="DEMO", customer="Synthetic",
                   status="approved", version=3, lines=[shower(1)])
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=doc["companyGst"]), \
                patch("WEOS.api.server.load_project", return_value=doc):
            client=TestClient(server.app)
            headers={"X-WEOS-Session":"synthetic"}
            base="/api/projects/synthetic/workshop/"
            self.assertEqual(409,client.get(base+"order",headers=headers,params={"version":2}).status_code)
            material=client.post("/api/quote/materials-list",json={"lines":doc["lines"],"customer":"Synthetic"})
            self.assertEqual(200,material.status_code,material.text[:150])
            self.assertIn("Shower profile purchase estimate",material.text)
            self.assertIn("Dimensioned quote design",material.text)
            good=client.get(base+"order",headers=headers,params={"version":3})
            self.assertEqual(200,good.status_code,good.text[:150])
            self.assertIn("Shower profile purchase estimate",good.text)
            self.assertEqual("private, no-store",good.headers["cache-control"])
            doc["status"]="draft"
            self.assertEqual(409,client.get(base+"order",headers=headers).status_code)
