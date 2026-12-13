"""Run: python -m WEOS.test_manual_customer_updates (never contacts a provider)."""
from base64 import b64decode
from io import BytesIO
import json
import os
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from PIL import Image
    from WEOS.api.server import app

    deliveries = []

    def send(req, **kw):
        deliveries.append(json.loads(req.data))
        return BytesIO(b'{"id":"test-customer-update"}')

    with patch.dict(os.environ, {"RESEND_API_KEY":"fake-test-key", "RESEND_FROM_EMAIL":"CutList <noreply@example.test>"}), \
         patch("WEOS.factory.company_mail.urlopen", side_effect=send), TestClient(app, base_url="https://testserver") as c:
        hs = []
        for gst, name in [("22BBBBB0000B1Z5","Window Workshop"),("22CCCCC0000C1Z5","Other vendor")]:
            opened = c.post("/api/company/workspace/open",json={"gstNo":gst,"create":True,"pin":"8671",
                "companyName":name,"email":"company@example.test"})
            assert opened.is_success, opened.text
            hs.append({"X-WEOS-Session":opened.json()["sessionToken"]})
        line={"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"displayName":"Sliding window","manualRate":850}
        p = c.post("/api/projects",headers=hs[0],json={"name":"Current quote","customer":"Test Buyer",
                    "customerEmail":"buyer@example.test","customerMobile":"9876500020","lines":[line]})
        assert p.is_success, p.text
        doc = p.json()
        qid = doc["quotationId"]
        pid = doc["projectId"]
        ver = doc.get("version") or 1
        route = f"/api/projects/{pid}/customer-update"
        assert c.post(route+"/preview",headers=hs[1],json={"kind":"progress","quoteId":qid,"quoteVersion":ver}).status_code == 404
        assert c.post(route+"/preview",headers=hs[0],json={"kind":"progress","quoteId":"older-version","quoteVersion":ver}).status_code == 409
        assert c.post(route+"/preview",headers=hs[0],json={"kind":"payment","quoteId":qid,"quoteVersion":ver}).status_code == 409
        assert c.post(route+"/preview",headers=hs[0],json={"kind":"progress","quoteId":qid,"quoteVersion":ver+1}).status_code == 409
        approved = c.post(f"/api/projects/{pid}/approve",headers=hs[0],
                          json={"orderTerms":{"approvedAmount":11800,"includedGst":1800}})
        assert approved.is_success, approved.text
        ver = c.get(f"/api/projects/{pid}",headers=hs[0]).json().get("version") or 1
        assert deliveries == []
        for typ in ("payment","amount","progress"):
            r = c.post(route+"/preview",headers=hs[0],json={"kind":typ,"quoteId":qid,"quoteVersion":ver})
            assert r.is_success, r.text
            draft=r.json()
            assert draft["recipient"]=="buyer@example.test"
            if typ!="progress":
                assert "INR 11,800.00" in draft["message"], draft
            assert not deliveries
            form={"kind":typ,"quoteId":qid,"quoteVersion":ver,"reviewedRevision":draft["revision"],"note":"From the workshop"}
            assert c.post(route+"/send", headers=hs[0], data={**form,"reviewedRevision":"outdated"}).status_code==409
            assert not deliveries
            files=[]
            if typ=="progress":
                invalid=c.post(route+"/send",headers=hs[0],data=form,files=[("files",("unsafe.pdf",b"invalid","application/pdf"))])
                assert invalid.status_code==400
                assert not deliveries
                buf=BytesIO()
                Image.new("RGB",(24,16),"green").save(buf,"PNG")
                files=[("files",("window.png",buf.getvalue(),"image/png"))]
            sent=c.post(route+"/send",headers=hs[0],data={**form,"recipient":"other@example.test"},files=files)
            assert sent.is_success, sent.text
            msg=deliveries.pop()
            assert msg["to"]==["buyer@example.test"] and msg["from"]=="Window Workshop via CutList <noreply@example.test>"
            assert "From the workshop" in msg["text"]
            assert "This mailbox does not accept replies" in msg["text"]
            assert "Email: company@example.test" in msg["text"]
            if files:
                image=next(a for a in msg["attachments"] if a["filename"]=="window.jpg")
                assert b64decode(image["content"]).startswith(b"\xff\xd8")
    print("PASS: exact current quote and registered buyer, manual send only, order balance and validated progress attachment.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="weos-customer-updates-test-") as root:
        os.environ["WEOS_DATA_DIR"] = root
        for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(key,None)
        run()
