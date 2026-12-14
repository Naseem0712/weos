"""Local signed quote adjustments; never contacts a provider."""
import os
from tempfile import TemporaryDirectory
from io import BytesIO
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
        r=c.post("/api/projects",headers=h,json={"name":"Test order","customer":"Test buyer","customerMobile":"9876500020",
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
        approved_lines=c.get(path,headers=h).json()["lines"]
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
        extra_path = path + "/order-quote-attachments"
        extra = {"quoteId":doc["quotationId"],"requestId":str(uuid4()),"title":"Two extra windows",
                 "amount":"55809","qty":"2","size":"900 x 1000","taxMode":"off","note":"Kitchen"}
        assert c.post(extra_path,headers=other,data=extra).status_code==404
        assert c.post(extra_path,headers=h,data={**extra,"quoteId":"wrong"}).status_code==409
        assert c.post(extra_path,headers=h,data={**extra,"qty":"0"}).status_code==400
        result=c.post(extra_path,headers=h,data=extra)
        assert result.is_success,result.text
        account=result.json()
        assert account["total"]==67509 and account["terms"]["approvedAmount"]==11800
        assert account["paid"]==before["paid"] and account["additions"][-1]["qty"]==2
        assert c.post(extra_path,headers=h,data=extra).json()["total"]==67509
        assert c.get(path,headers=h).json()["lines"]==approved_lines
        master=c.get("/api/ledger/master",params={"projectId":doc["projectId"]},headers=h).json()["ledger"]
        assert master["totals"]["projectValue"]==67509,master["totals"]
        taxed=c.post(extra_path,headers=h,data={**extra,"requestId":str(uuid4()),
                       "amount":"100","taxMode":"exclude","taxPercent":"18"}).json()
        assert taxed["total"]==67627 and taxed["additions"][-1]["gstAmount"]==18
        from PIL import Image
        photo=BytesIO()
        Image.new("RGB",(30,30),"blue").save(photo,format="PNG")
        pdf=b"%PDF-1.4\n%%EOF"
        form={**extra,"amount":"50","requestId":str(uuid4())}
        files=[("file",("quote.pdf",pdf,"application/pdf")),
               ("photos",("wrong.png",b"not an image","image/png"))]
        assert c.post(extra_path,headers=h,data=form,files=files).status_code==400
        assert c.get(path+"/order-account",headers=h).json()["total"]==67627
        files[1]=("photos",("finished.png",photo.getvalue(),"image/png"))
        uploaded=c.post(extra_path,headers=h,data=form,files=files)
        assert uploaded.is_success,uploaded.text
        entry=uploaded.json()["additions"][-1]
        assert entry["attachment"]["filename"]=="quote.pdf" and len(entry["photos"])==1
        url=extra_path+"/"+entry["id"]
        assert c.get(url,headers=h).content==pdf
        assert c.get(url+"?photo=1",headers=h).headers["content-type"]=="image/jpeg"
        assert c.get(url+"?photo=1",headers=other).status_code==404
        assert c.get("/q/"+doc["shareToken"]+"/order-quote-attachments/"+entry["id"]+"?photo=1").status_code==403
    print("PASS: only the selected approved quote can be adjusted; separate rows, deduped retries and unchanged payments.")

if __name__=="__main__":
    with TemporaryDirectory(prefix="cutlist-order-adjustments-") as tmp:
        os.environ["WEOS_DATA_DIR"]=tmp
        for k in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(k,None)
        run()
