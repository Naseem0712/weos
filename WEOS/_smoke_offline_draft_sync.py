"""Offline sync protocol: real API, synthetic tenants and revision/receipt guards."""
from __future__ import annotations

import os
from tempfile import TemporaryDirectory
from uuid import uuid4


def main():
    for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
        os.environ.pop(key,None)
    with TemporaryDirectory(prefix="weos-offline-sync-") as work:
        os.environ["WEOS_DATA_DIR"]=work
        from fastapi.testclient import TestClient
        from WEOS.api.server import app

        a,b,guest=[TestClient(app) for _ in range(3)]
        for i,client in enumerate((a,b)):
            gst=("36AAAAA0000A1Z5","36BBBBB0000B1Z5")[i]
            opened=client.post("/api/company/workspace/open",json={
                "gstNo":gst,"companyName":"Offline test company","pin":"1234","create":True,
            })
            assert opened.status_code==200, opened.text
            client.headers["X-WEOS-Session"]=opened.json()["sessionToken"]

        def quote(client, status="draft"):
            r=client.post("/api/projects",json={"customer":"Demo buyer","customerMobile":"9555501234","name":"Offline test",
                "status":status,"lines":[{"lineId":"test-line","product":"35mm_gulf","system":"sliding","width":1000,
                    "height":1200,"qty":1,"sellingRate":1800,"glass":"8mm_toughened","colour":"white"}]})
            assert r.status_code==200, r.text
            d=r.json()
            return d,"/api/projects/"+d["projectId"]

        def payload(doc, **overrides):
            old={"width":1000,"height":1200,"qty":1,"glass":"8mm_toughened","colour":"white"}
            return {"operationId":str(uuid4()),"baseRevision":doc["updatedAt"],"changes":[
                {"lineId":"test-line","product":"35mm_gulf","isNew":False,"base":old,
                 "values":{**old,"width":1500,"qty":2}},
                {"lineId":"offline-"+str(uuid4()),"product":"35mm_gulf","isNew":True,"base":None,
                 "values":{**old,"width":1150,"qty":2}},
            ],**overrides}
        d,path=quote(a)
        body=payload(d)
        suffix="/offline-draft-sync"
        assert guest.post(path+suffix,json=body).status_code==401
        assert b.post(path+suffix,json=body).status_code==404
        remote_a=a.post(path+suffix,json=body)
        assert remote_a.status_code==200,remote_a.text
        assert remote_a.json()["replayed"] is False
        # Simulate a committed response lost to network by reusing identical operation.
        replay=a.post(path+suffix,json=body)
        assert replay.status_code==200 and replay.json()["replayed"] is True,replay.text
        assert replay.json()["updatedAt"]==remote_a.json()["updatedAt"]
        got=a.get(path).json()
        assert len(got["lines"])==2 and got["lines"][0]["width"]==1500 and got["lines"][0]["qty"]==2
        assert got["status"]=="draft" and got["customer"]==d["customer"]
        assert "sellingRate" not in got["lines"][0] and "lastCalculation" not in got
        linked="/api/public/quote/"+got["shareToken"]
        scan=guest.get(linked).json()["scanner"]
        assert scan["needsPricing"] is True and scan["canApprove"] is False
        qr=guest.post(linked+"/approve",json={"name":"Demo buyer","verifyLast6":"501234"})
        assert qr.status_code==403 and "update its prices" in qr.text
        assert a.get(path).json()["status"]=="draft"
        body["changes"][0]["values"]["width"]=1800
        assert a.post(path+suffix,json=body).status_code==409
        assert a.put(path,json={"lines":d["lines"]}).status_code==409
        assert a.put(path,json={"lines":d["lines"]},headers={"X-WEOS-Project-Revision":d["updatedAt"]}).status_code==409
        assert a.post(path+suffix,json=payload(d)).status_code==409
        newly_priced=[{**line,"sellingRate":1490} for line in got["lines"]]
        corrected=a.put(path,json={"lines":newly_priced},headers={"X-WEOS-Project-Revision":got["updatedAt"]})
        assert corrected.status_code==200, corrected.text
        scan=guest.get(linked).json()["scanner"]
        assert scan["needsPricing"] is False and scan["canApprove"] is True
        for closed in ("approved","rejected"):
            c,cp=quote(a,closed)
            assert a.post(cp+suffix,json=payload(c)).status_code==409
        operation=str(uuid4())
        base={"width":1150,"height":1300,"qty":2,"glass":"8mm_toughened","colour":"white"}
        route="/api/offline-drafts/create"
        new_body={"offlineDraftId":operation,"projectName":"New site east wing","changes":[
            {"lineId":"offline-"+str(uuid4()),"product":"35mm_gulf","isNew":True,"base":None,"values":base}
        ]}
        assert guest.post(route,json=new_body).status_code==401
        created=a.post(route,json=new_body)
        assert created.status_code==200,created.text
        own=created.json()
        retry=a.post(route,json=new_body)
        assert retry.json()["replayed"] and retry.json()["projectId"]==own["projectId"]
        assert a.post(route,json={**new_body,"projectName":"Different draft content"}).status_code==409
        theirs=b.post(route,json=new_body).json()
        assert theirs["projectId"]!=own["projectId"]
        new_path="/api/projects/"+own["projectId"]
        assert b.get(new_path).status_code==404
        shown=a.get(new_path).json()
        assert shown["status"]=="draft" and not shown["customer"] and not shown.get("customerMobile")
        assert not shown.get("quotationId") and not shown.get("shareToken")
        assert a.get(new_path+"/customer-pdf").status_code==409
        assert a.post("/api/quote/cart-pdf/customer",json={"sourceProjectId":own["projectId"],"lines":shown["lines"]}).status_code==409
        assert a.post(new_path+"/share-token").status_code==409
        assert a.post(new_path+"/approve",json={}).status_code!=200
        assert a.put(new_path,json={"issueOfflineDraft":True}).status_code==409
        priced=[{**line,"sellingRate":1490} for line in shown["lines"]]
        issue=a.put(new_path,json={"issueOfflineDraft":True,"customer":"Real Bill To",
            "lines":priced},headers={"X-WEOS-Project-Revision":shown["updatedAt"]})
        assert issue.status_code==200,issue.text
        issued=issue.json()
        assert issued["quotationId"].startswith("OFF-") and issued["shareToken"] and not issued["offlineUnissued"]
        assert issued["status"]=="draft" and issued["customer"]=="Real Bill To"
        assert a.post("/api/projects",json={"name":"different","customer":"Real Bill To",
            "quotationId":issued["quotationId"]}).status_code==400
        from WEOS.factory.project_store import delete_project
        delete_project(theirs["projectId"],hard=True)
        assert b.post(route,json=new_body).status_code==409
        print("PASS: unique atomic offline draft sync, tenant/closed/stale guards, lost replay, and refusal to overwrite stale PUT.")

if __name__=="__main__":
    main()
