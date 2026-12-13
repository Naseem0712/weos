"""Local signed quote adjustments; never contacts a provider."""
import os
from tempfile import TemporaryDirectory
from uuid import uuid4

def run():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app
    with TestClient(app, base_url="https://testserver") as c:
        def workspace(gst):
            r=c.post("/api/company/workspace/open",json={"gstNo":gst,"pin":"8671",
                     "create":True,"companyName":"Fixture workshop","email":"fixture@example.test"})
            assert r.is_success,r.text
            return {"X-WEOS-Session":r.json()["sessionToken"]}
        h=workspace("22BBBBB0000B1Z5")
        other=workspace("22CCCCC0000C1Z5")
        r=c.post("/api/projects",headers=h,json={"customer":"Test buyer","customerMobile":"9876500020",
            "lines":[{"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"manualRate":850}]})
        assert r.is_success,r.text
        doc=r.json()
        path="/api/projects/"+doc["projectId"]
        body={"requestId":str(uuid4()),"quoteId":doc["quotationId"],"kind":"charge",
              "reason":"Extra fitting","amount":"202.50"}
        assert c.post(path+"/order-adjustments",headers=h,json=body).status_code==409
        approved=c.post(path+"/approve",headers=h,json={"orderTerms":{"approvedAmount":11800,"includedGst":1800}})
        assert approved.is_success,approved.text
        before=c.get(path+"/order-account",headers=h).json()
        assert c.post(path+"/order-adjustments",headers=other,json=body).status_code==404
        assert c.post(path+"/order-adjustments",headers=h,json={**body,"quoteId":"old-quote"}).status_code==409
        added=c.post(path+"/order-adjustments",headers=h,json=body)
        assert added.is_success,added.text
        assert added.json()["total"]==12002.50
        assert c.post(path+"/order-adjustments",headers=h,json=body).json()["total"]==12002.50
        deducted=c.post(path+"/order-adjustments",headers=h,json={**body,"requestId":str(uuid4()),
                         "kind":"deduction","reason":"Fitting removed","amount":"302.50"})
        assert deducted.is_success,deducted.text
        account=deducted.json()
        assert account["total"]==11700 and account["terms"]["approvedAmount"]==11800 and account["paid"]==before["paid"]
        assert [item["amount"] for item in account["additions"]]==[202.50,-302.50]
        assert sum(stage["amount"] for stage in account["milestones"])==11700
        assert all(stage["due"]>=0 for stage in account["milestones"])
        assert c.post(path+"/order-adjustments",headers=h,json={**body,"requestId":str(uuid4()),
                      "kind":"deduction","amount":"99999.99"}).status_code==409
    print("PASS: only the selected approved quote can be adjusted; separate rows, deduped retries and unchanged payments.")

if __name__=="__main__":
    with TemporaryDirectory(prefix="cutlist-order-adjustments-") as tmp:
        os.environ["WEOS_DATA_DIR"]=tmp
        for k in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(k,None)
        run()
