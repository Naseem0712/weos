"""Fresh quote from the current canvas does not alter or inherit the old quote."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from WEOS.api.server import app


class CanvasQuoteReuseTest(TestCase):
    def setUp(self):
        self.workspace = "36ABCDE1234F1Z9"
        self.source = dict(projectId="PRJ-OLD", customer="Previous",
                           companyGst=self.workspace, status="approved",
                           quotationId="AK-OLD", shareToken="old-token", approval={"status": "approved"},
                           masterJobId="PRJ-MASTER", lines=[{"lineId": "old-line", "width": 500}])
        self.docs = {"PRJ-OLD": deepcopy(self.source)}
        self.writes = []
        self.client = TestClient(app, headers={"X-WEOS-Session":"synthetic-test-session"})
        for path, cb in (("WEOS.api.server.load_project", self.load),
                         ("WEOS.api.server.save_project", self.save),
                         ("WEOS.factory.company_store.gst_for_session_token", lambda *a, **kw: self.workspace),
                         ("WEOS.factory.company_workspace.require_company_gst", lambda *a: self.workspace)):
            patcher = patch(path, side_effect=cb)
            patcher.start()
            self.addCleanup(patcher.stop)

    def load(self, project_id):
        if project_id not in self.docs:
            raise FileNotFoundError()
        return deepcopy(self.docs[project_id])

    def save(self, doc, **kwargs):
        saved = deepcopy(doc)
        self.writes.append(saved["projectId"])
        saved["quotationId"] = f"FRESH-{len(self.writes)}"
        self.docs[saved["projectId"]] = saved
        return saved

    def payload(self, customer="New customer"):
        return dict(sourceProjectId="PRJ-OLD", requestId=str(uuid4()), name="Bathroom revision",
                    customer=customer, customerMobile="9000000000", cartQuoteGroups=["Main", "Shower"],
                    lines=[dict(lineId="old-line", system="shower", width=950, height=2100,
                                sellingRate=1200, designPhoto={"key":"old-home"},
                                options={"shower":{"showerDesigner":True,"widthMm":950}, "designPhoto":{"key":"old-home"}}),
                           dict(lineId="cancelled-line",cancelled=True)])

    def test_same_or_new_bill_to_in_separate_draft_with_current_items(self):
        for name in ("Previous","New customer"):
            body = self.payload(name)
            res = self.client.post("/api/projects/reuse-canvas",json=body)
            self.assertEqual(res.status_code,200,res.text[:600])
            doc = res.json()
            self.assertEqual((doc["customer"],doc["status"]),(name,"draft"))
            self.assertNotEqual(doc["projectId"],"PRJ-OLD")
            self.assertNotEqual(doc["quotationId"],"AK-OLD")
            self.assertNotIn("approval",doc)
            self.assertNotIn("masterJobId",doc)
            line, = doc["lines"]
            self.assertEqual((line["width"],line["sellingRate"]),(950,1200))
            self.assertEqual(line["options"]["shower"]["widthMm"],950)
            self.assertNotEqual(line["lineId"],"old-line")
            self.assertNotIn("designPhoto",line)
            self.assertNotIn("designPhoto",line["options"])
            retry = self.client.post("/api/projects/reuse-canvas",json=body)
            self.assertEqual(retry.json()["projectId"],doc["projectId"])
            self.assertEqual(self.client.post("/api/projects/reuse-canvas",json={**body,"name":"Other"}).status_code,409)
        self.assertEqual(len(self.writes),2)
        self.assertEqual(self.docs["PRJ-OLD"],self.source)

    def test_different_workspace_cannot_reuse_saved_source(self):
        self.workspace = "29ABCDE1234F1Z9"
        res = self.client.post("/api/projects/reuse-canvas",json=self.payload())
        self.assertEqual(res.status_code,404,res.text)
        self.assertEqual(self.writes,[])
