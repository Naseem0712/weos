import unittest
from copy import deepcopy
from unittest.mock import patch

from WEOS.factory.materials_list import build_quote_materials_list
from WEOS.test_shower_workshop import shower


def job(name, gst="36ABCDE1234F1Z9", status="approved"):
    line=shower(1)
    line.update(width=1600,height=2100)
    line["options"]["shower"].update(operation="hinged",outerChokhat=True,chokhatCutProfile="slim",
        showerRuns=[{"wallSide":"left","wallHeightMm":1050,"wallWidthMm":800,
                     "panels":[{"role":"fix","widthMm":800},{"role":"openable","widthMm":800}]}])
    return dict(quotationId=name,name=f"{name} sample",status=status,version=2,customer="Example",companyGst=gst,lines=[line])


class OffcutTest(unittest.TestCase):
    def test_plan_uses_exact_identity_and_preserves_quote_cost(self):
        doc=job("Q1")
        from WEOS.factory.project_engine import _shower_line_result
        before = _shower_line_result(doc["lines"][0],include_preview=False)["price"]
        seed=build_quote_materials_list(doc["lines"])
        plan=next(g for g in seed["showerPurchasePlan"] if g["spec"]=="Slim Chokhat")
        approved=dict(id="verified-old",identity=plan["identity"],lengthMm=2103,
                      sourceQuote="OLD-001",sourceProject="old",sourceName="Old shower")
        invalid=dict(approved,id="wrong-colour",identity="other-profile-or-colour")
        reused=build_quote_materials_list(doc["lines"],shower_warehouse=[invalid,approved])
        newplan=next(g for g in reused["showerPurchasePlan"] if g["spec"]=="Slim Chokhat")
        self.assertEqual((3,2),(plan["bars"],newplan["bars"]))
        self.assertEqual(["verified-old"],[b["offcut"]["id"] for b in newplan["allocations"] if b.get("offcut")])
        self.assertEqual(seed["lines"],reused["lines"])
        self.assertEqual(before,_shower_line_result(doc["lines"][0],include_preview=False)["price"])

    def test_owner_and_approval_checked_before_measured_stock_is_written(self):
        from fastapi.testclient import TestClient
        from WEOS.api import server
        docs=dict(approved=job("Q1"),draft=job("D1",status="draft"),
                  other=job("Q2",gst="36ZZZZZ9999Z1Z9"))
        c=TestClient(server.app)
        with patch("WEOS.factory.company_store.gst_for_session_token", return_value=docs["approved"]["companyGst"]), \
                patch("WEOS.api.server.load_project", side_effect=lambda key:deepcopy(docs[key])), \
                patch("WEOS.factory.shower_offcut_store.load",return_value=[]) as load, \
                patch("WEOS.factory.shower_offcut_store.mutate") as mutate:
            headers={"X-WEOS-Session":"example"}
            p=build_quote_materials_list(docs["approved"]["lines"])["showerPurchasePlan"][0]
            data={"action":"record","identity":p["identity"],"stockId":"TAG-1","lengthMm":950,"version":2}
            for key, ref, status in (("draft","D1",409),("other","Q2",404)):
                res=c.post(f"/api/projects/{key}/workshop/offcuts",headers=headers,json={**data,"quoteId":ref})
                self.assertEqual(status,res.status_code,res.text)
            load.assert_not_called()
            mutate.assert_not_called()
            good=c.post("/api/projects/approved/workshop/offcuts",headers=headers,json={**data,"quoteId":"Q1"})
            self.assertEqual(200,good.status_code,good.text)
            entry=mutate.call_args.kwargs["piece"]
            self.assertEqual(("Q1","Q1 sample",950), (entry["sourceQuote"],entry["sourceName"],entry["lengthMm"]))
            view=c.get("/api/projects/approved/workshop/order",headers=headers)
            self.assertIn("Save actual offcut",view.text)
            anonymous=c.post("/api/quote/materials-list",json={"lines":docs["approved"]["lines"]})
            self.assertNotIn("Save actual offcut",anonymous.text)
