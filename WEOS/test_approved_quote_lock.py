"""Temporary local data and mock mail only."""
import json
import os
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app
    from WEOS.factory.project_store import delete_project

    sent = []
    def provider(request, **_):
        sent.append(json.loads(request.data))
        return BytesIO(b'{"id":"fixture-email"}')

    with patch.dict(os.environ, {"RESEND_API_KEY":"fixture", "RESEND_FROM_EMAIL":"CutList <noreply@example.test>"}), \
         patch("WEOS.factory.company_mail.urlopen", side_effect=provider), TestClient(app, base_url="https://testserver") as c:
        signup=c.post("/api/company/workspace/open",json={"gstNo":"22BBBBB0000B1Z5","pin":"8671",
                       "create":True,"companyName":"Fixture Owner","email":"vendor@example.test"})
        assert signup.is_success,signup.text
        headers={"X-WEOS-Session":signup.json()["sessionToken"]}
        params={"customer":"Fixture Buyer","customerMobile":"9876500020","customerEmail":"buyer@example.test",
                "description":"Original description","lines":[{"product":"29mm_sliding","width":1500,
                "height":1200,"qty":1,"manualRate":850}]}
        created=c.post("/api/projects",headers=headers,json=params)
        assert created.is_success,created.text
        p=created.json()
        path="/api/projects/"+p["projectId"]
        approve=c.post(path+"/approve",headers=headers,json={"orderTerms":{"approvedAmount":11800,"includedGst":1800}})
        assert approve.is_success,approve.text
        saved=c.get(path,headers=headers).json()
        assert saved["approvedQuoteLocked"] is True
        for method,url,body in [
            ("PUT",path,{**params,"description":"Attempted revision"}),
            ("POST",path+"/status",{"status":"draft"}),
            ("POST",path+"/reject",{"confirm":True}),
            ("POST",path+"/archive",{}),
            ("POST",path+"/approve",{"orderTerms":{"approvedAmount":12000,"includedGst":1800}}),
        ]:
            r=c.request(method,url,headers=headers,json=body)
            assert r.status_code in {400,403,409},(url,r.status_code,r.text)
        try:
            delete_project(p["projectId"],hard=True)
        except ValueError:
            pass
        else:
            raise AssertionError("Approved quote was deleted")
        cur=c.get(path,headers=headers).json()
        assert cur["status"]=="approved" and cur["description"]==saved["description"]
        from uuid import uuid4
        from zipfile import ZipFile
        from reportlab.pdfgen import canvas
        pdf_buf = BytesIO()
        book = canvas.Canvas(pdf_buf)
        book.drawString(100, 700, "Supplemental fixture quote")
        book.save()
        xlsx_buf = BytesIO()
        with ZipFile(xlsx_buf, "w") as wb:
            wb.writestr("[Content_Types].xml","<Types/>")
            wb.writestr("xl/workbook.xml","<workbook/>")
        upload_path = path+"/order-quote-attachments"
        for name, data, amount in [("Extra.pdf",pdf_buf.getvalue(),"500.00"),("Revised.xlsx",xlsx_buf.getvalue(),"325.00")]:
            fields = {"quoteId":saved["quotationId"],"title":"Supplemental "+name,"amount":amount,"requestId":str(uuid4())}
            upload=c.post(upload_path,headers=headers,data=fields,files={"file":(name,data)})
            assert upload.is_success,upload.text
            row=upload.json()["additions"][-1]
            download=c.get(upload_path+"/"+row["id"],headers=headers)
            assert download.is_success and download.content==data
            assert download.headers["content-disposition"].startswith("attachment")
        account = upload.json()
        assert account["terms"]["approvedAmount"]==11800 and account["addedTotal"]==825 and account["total"]==12625
        assert c.post(upload_path,headers=headers,data={**fields,"requestId":str(uuid4())},
                      files={"file":("invalid.pdf",b"Not a PDF")}).status_code==400
        abort={"quoteId":saved["quotationId"],"updatedAt":cur["updatedAt"],"reason":"Fixture change requested","confirm":True}
        assert c.post(path+"/cancel-order",headers=headers,json={**abort,"updatedAt":"stale"}).status_code == 409
        cancelled=c.post(path+"/cancel-order",headers=headers,json=abort)
        assert cancelled.is_success,cancelled.text
        assert not sent and cancelled.json()["emailSent"] is False
        after=c.get(path,headers=headers).json()
        assert after["status"]=="cancelled" and after["approvedAt"]==saved["approvedAt"]
        assert after["orderTerms"]["approvedAmount"]==11800 and after["description"]==saved["description"]
        assert not c.post(path+"/approve",headers=headers,json={}).is_success
        assert not c.put(path,headers=headers,json={**params,"description":"Changed after cancellation"}).is_success
        payload={"kind":"cancellation","quoteId":saved["quotationId"],"quoteVersion":1}
        notice=c.post(path+"/customer-update/preview",headers=headers,json=payload)
        assert notice.is_success,notice.text
        assert notice.json()["recipient"] == "buyer@example.test"
        assert "Fixture change requested" in notice.json()["message"] and not sent
        sentnotice=c.post(path+"/customer-update/send",headers=headers,data={**payload,"reviewedRevision":notice.json()["revision"]})
        assert sentnotice.is_success,sentnotice.text
        assert sent[0]["to"]==["buyer@example.test"]
        duplicate=c.post(path+"/duplicate",headers=headers,json={})
        assert duplicate.is_success,duplicate.text
        new=duplicate.json()
        assert new["status"]=="draft" and new["quotationId"]!=saved["quotationId"]
        assert not new.get("approvedQuoteLocked") and new["shareToken"]!=saved["shareToken"]
    print("PASS: edits, reject/restore routes and deletion cannot bypass lock; cancel keeps signed quote; notice is manually sent; new quote starts fresh.")


if __name__=="__main__":
    with TemporaryDirectory(prefix="weos-approved-fixture-") as root:
        os.environ["WEOS_DATA_DIR"]=root
        for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(key,None)
        run()
