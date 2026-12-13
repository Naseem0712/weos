"""End-to-end protected QR, one OTP, supplemental files and pending requests.
Run with an isolated database and a mocked mail transport only.
"""
from io import BytesIO
import json
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4


def run():
    from fastapi.testclient import TestClient
    from pypdf import PdfReader
    from WEOS.api.server import app

    emails = []
    def mail(req, **_):
        emails.append(json.loads(req.data))
        return BytesIO(b'{"id":"test-customer-session-mail"}')

    config={"WEOS_PUBLIC_BASE_URL":"https://testserver","RESEND_API_KEY":"fake",
            "RESEND_FROM_EMAIL":"CutList <noreply@example.test>"}
    with patch.dict(os.environ,config), patch("WEOS.factory.company_mail.urlopen",side_effect=mail), \
         TestClient(app,base_url="https://testserver") as c:
        login = c.post("/api/company/workspace/open",json={"gstNo":"22BBBBB0000B1Z5","create":True,
                       "pin":"8671","companyName":"Test Workshop","email":"vendor@example.test"})
        assert login.is_success,login.text
        vendor = {"X-WEOS-Session":login.json()["sessionToken"]}
        origin={"Origin":"https://testserver"}

        def make(title,email):
            line={"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"manualRate":850}
            p=c.post("/api/projects",headers=vendor,json={"customer":title,"customerEmail":email,
                     "customerAddress":"Private Fixture Address 123","customerMobile":"9876500020","lines":[line]})
            assert p.is_success,p.text
            return p.json()

        def unlock(doc):
            api="/api/public/quote/"+doc["shareToken"]
            issued=c.post(api+"/session-code",json={"verifyLast6":"500020","recipient":"not-used@example.test"})
            assert issued.is_success,issued.text
            packet=emails[-1]
            assert packet["to"]==[doc["customerEmail"]]
            code=re.search(r"code is ([0-9]{6})",packet["text"]).group(1)
            assert code not in issued.text
            form={"verifyLast6":"500020","otp":code}
            done=c.post(api+"/customer-session",json=form)
            assert done.is_success,done.text
            assert all(t in done.headers["set-cookie"].lower() for t in ("__host-cutlist","secure","httponly","samesite=strict"))
            assert c.post(api+"/customer-session",json=form).status_code==403

        doc=make("Private Test Buyer","buyer@example.test")
        other=make("Another Buyer","another@example.test")
        legacy=make("Missing Email","")
        path="/api/projects/"+doc["projectId"]
        qr="/q/"+doc["shareToken"]
        scan="/api/public/quote/"+doc["shareToken"]
        lock=c.get(qr)
        assert "Open your quote" in lock.text and "Private Fixture Address" not in lock.text
        assert "Private Test Buyer" not in lock.text
        for alias in (scan,scan+"/all.pdf",qr+"?format=pdf",qr+"/order-account"):
            res=c.get(alias)
            assert res.status_code==403 or ("Open your quote" in res.text and "Private Test Buyer" not in res.text)
        assert c.post(scan+"/approve",json={"verifyLast6":"500020"}).status_code==403
        assert c.post(scan+"/session-code",json={"verifyLast6":"000000"}).status_code==403
        assert c.post("/api/public/quote/"+legacy["shareToken"]+"/session-code",json={"verifyLast6":"500020"}).status_code==400
        assert not emails

        for _ in range(2):
            pdf=c.post("/api/quote/cart-pdf/customer",headers=vendor,json={"sourceProjectId":doc["projectId"],"lines":doc["lines"]})
            assert pdf.is_success and pdf.headers["X-Quote-Scan-Status"]=="ready"
            refs=[str(a.get_object().get("/A",{}).get("/URI","")) for p in PdfReader(BytesIO(pdf.content)).pages
                  for a in p.get("/Annots",[])]
            assert any(link.endswith(qr) for link in refs),refs

        unlock(doc)
        assert "Private Fixture Address" in c.get(qr).text
        assert "Verify and open quote" in c.get("/q/"+other["shareToken"]).text
        assert c.post(scan+"/approve",headers={"Origin":"https://wrong.example"},json={}).status_code==403
        yes=c.post(scan+"/approve",headers=origin,json={})
        assert yes.is_success and yes.json()["status"]=="approved",yes.text
        assert "Approved" in c.get(qr).text
        assert c.get(scan+"/all.pdf").is_success
        requests=c.get(scan+"/customer-requests").json()
        pay={"kind":"missing-payment","reviewedRevision":requests["revision"],
             "amount":"1500.00","paidOn":"2025-01-01","mode":"upi","reference":"Fixture payment"}
        balance=c.get(path+"/order-account",headers=vendor).json()
        req=c.post(scan+"/customer-requests",headers=origin,json=pay)
        assert req.is_success and req.json()["request"]["status"]=="pending",req.text
        assert c.get(path+"/order-account",headers=vendor).json()==balance

        from reportlab.pdfgen import canvas
        buf=BytesIO(); page=canvas.Canvas(buf); page.drawString(50,700,"Test extra"); page.save()
        data={"requestId":str(uuid4()),"quoteId":doc["quotationId"],"title":"Extra fitting","amount":"500.00"}
        extra=c.post(path+"/order-quote-attachments",headers=vendor,data=data,files={"file":("fitting.pdf",buf.getvalue())})
        assert extra.is_success,extra.text
        assert extra.json()["terms"]["approvedAmount"]==balance["terms"]["approvedAmount"]
        link=qr+"/order-quote-attachments/"+extra.json()["additions"][0]["id"]
        with TestClient(app,base_url="https://testserver") as stranger:
            assert stranger.get(link).status_code==403
        download=c.get(link)
        assert download.is_success and download.content==buf.getvalue()
        assert download.headers["content-disposition"].startswith("attachment")
        assert "fitting.pdf" in c.get(qr).text
        from base64 import b64decode
        clip = b64decode("AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAN2bW9vdgAAAGxtdmhkAAAAAAAAAAAAAAAAAAAD6AAAA+gAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAqF0cmFrAAAAXHRraGQAAAADAAAAAAAAAAAAAAABAAAAAAAAA+gAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAABgAAAAYAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAAPoAAAQAAABAAAAAAIZbWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAAAoAAAAKABVxAAAAAAALWhkbHIAAAAAAAAAAHZpZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAABxG1pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAAYRzdGJsAAAAwHN0c2QAAAAAAAAAAQAAALBhdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAABgAGABIAAAASAAAAAAAAAABFUxhdmM2MS4xOS4xMDEgbGlieDI2NAAAAAAAAAAAAAAAGP//AAAANmF2Y0MBZAAK/+EAGWdkAAqs2Ul5ZcBEAAADAAQAAAMAKDxIllgBAAZo6+PLIsD9+PgAAAAAEHBhc3AAAAABAAAAAQAAABRidHJ0AAAAAAAAF9gAAAAAAAAAGHN0dHMAAAAAAAAAAQAAAAUAAAgAAAAAFHN0c3MAAAAAAAAAAQAAAAEAAAA4Y3R0cwAAAAAAAAAFAAAAAQAAEAAAAAABAAAoAAAAAAEAABAAAAAAAQAAAAAAAAABAAAIAAAAABxzdHNjAAAAAAAAAAEAAAABAAAABQAAAAEAAAAoc3RzegAAAAAAAAAAAAAABQAAAsoAAAANAAAADAAAAAwAAAAMAAAAFHN0Y28AAAAAAAAAAQAAA6YAAABhdWR0YQAAAFltZXRhAAAAAAAAACFoZGxyAAAAAAAAAABtZGlyYXBwbAAAAAAAAAAAAAAAACxpbHN0AAAAJKl0b28AAAAcZGF0YQAAAAEAAAAATGF2ZjYxLjcuMTAzAAAACGZyZWUAAAMDbWRhdAAAAq0GBf//qdxF6b3m2Ui3lizYINkj7u94MjY0IC0gY29yZSAxNjQgcjMxMDggMzFlMTlmOSAtIEguMjY0L01QRUctNCBBVkMgY29kZWMgLSBDb3B5bGVmdCAyMDAzLTIwMjMgLSBodHRwOi8vd3d3LnZpZGVvbGFuLm9yZy94MjY0Lmh0bWwgLSBvcHRpb25zOiBjYWJhYz0xIHJlZj0zIGRlYmxvY2s9MTowOjAgYW5hbHlzZT0weDM6MHgxMTMgbWU9aGV4IHN1Ym1lPTcgcHN5PTEgcHN5X3JkPTEuMDA6MC4wMCBtaXhlZF9yZWY9MSBtZV9yYW5nZT0xNiBjaHJvbWFfbWU9MSB0cmVsbGlzPTEgOHg4ZGN0PTEgY3FtPTAgZGVhZHpvbmU9MjEsMTEgZmFzdF9wc2tpcD0xIGNocm9tYV9xcF9vZmZzZXQ9LTIgdGhyZWFkcz0xIGxvb2thaGVhZF90aHJlYWRzPTEgc2xpY2VkX3RocmVhZHM9MCBucj0wIGRlY2ltYXRlPTEgaW50ZXJsYWNlZD0wIGJsdXJheV9jb21wYXQ9MCBjb25zdHJhaW5lZF9pbnRyYT0wIGJmcmFtZXM9MyBiX3B5cmFtaWQ9MiBiX2FkYXB0PTEgYl9iaWFzPTAgZGlyZWN0PTEgd2VpZ2h0Yj0xIG9wZW5fZ29wPTAgd2VpZ2h0cD0yIGtleWludD0yNTAga2V5aW50X21pbj01IHNjZW5lY3V0PTQwIGludHJhX3JlZnJlc2g9MCByY19sb29rYWhlYWQ9NDAgcmM9Y3JmIG1idHJlZT0xIGNyZj0yMy4wIHFjb21wPTAuNjAgcXBtaW49MCBxcG1heD02OSBxcHN0ZXA9NCBpcF9yYXRpbz0xLjQwIGFxPTE6MS4wMACAAAAAFWWIhAAS//73rd+BTcMrNWu33bdPwQAAAAlBmiRsQ//+q4AAAAAIQZ5CeIIfNSEAAAAIAZ5hdEP/REAAAAAIAZ5jakP/REE=")
        packfile = path+"/pack/files"
        video = c.post(packfile,headers=vendor,params={"kind":"video"},
                       files={"file":("shop.mp4",clip,"video/mp4")})
        assert video.is_success,video.text
        asset = scan+"/pack/files/"+video.json()["item"]["id"]
        assert "Process photos and videos" in c.get(qr).text and "shop.mp4" in c.get(qr).text
        assert c.get(asset).content == clip
        with TestClient(app,base_url="https://testserver") as visitor:
            assert visitor.get(asset).status_code == 403

        upload_total=extra.json()["total"]
        read={"kind":"amount-read","reviewedRevision":requests["revision"],"reviewedTotal":str(upload_total),
              "reviewedAdjustmentCount":1}
        seen=c.post(scan+"/customer-requests",headers=origin,json=read)
        assert seen.is_success and seen.json()["request"]["status"]=="seen",seen.text
        ask=c.post(scan+"/customer-requests",headers=origin,json={**read,"kind":"amount-question","question":"What was added?"})
        assert ask.is_success and ask.json()["request"]["status"]=="pending",ask.text
        inbox=path+"/customer-requests"
        assert c.get(inbox,headers=vendor,params={"quote_id":"different"}).status_code==409
        reply=c.post(inbox+"/"+req.json()["request"]["id"],headers=vendor,params={"quote_id":doc["quotationId"]},
                     json={"status":"resolved","reply":"Checked, thank you."})
        assert reply.is_success,reply.text
        assert c.get(path+"/order-account",headers=vendor).json()["paid"]==balance["paid"]

        unlock(other)
        reject=c.post("/api/public/quote/"+other["shareToken"]+"/reject",headers=origin,json={"confirm":True})
        assert reject.is_success and reject.json()["status"]=="rejected",reject.text
    print("PASS: private QR aliases and PDF; one verified session; approve/reject; uploaded file access; pending requests and immutable ledger.")


if __name__=="__main__":
    with TemporaryDirectory(prefix="cutlist-portal-trial-") as root:
        os.environ["WEOS_DATA_DIR"]=root
        for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(key,None)
        run()
