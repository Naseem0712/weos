"""Payments and stamp export with two dummy vendors; never sends actual email."""
import os
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import re


def run():
    from fastapi.testclient import TestClient
    from PIL import Image
    from pypdf import PdfReader
    from zipfile import ZipFile
    from WEOS.api.server import app

    def photo(color):
        output = BytesIO()
        Image.new("RGBA", (40, 25), color).save(output, format="PNG")
        return output.getvalue()

    def images(response):
        assert response.is_success, response.text[:250]
        page = PdfReader(BytesIO(response.content)).pages[0]
        assert "Company Acceptance" in page.extract_text()
        return [im.image.convert("RGB").getpixel((4, 4)) for im in page.images]

    def spreadsheet(response):
        assert response.is_success
        with ZipFile(BytesIO(response.content)) as xls:
            assert b"Company Acceptance" in xls.read("xl/worksheets/sheet1.xml")
            return [Image.open(BytesIO(xls.read(path))).convert("RGB").getpixel((4, 4))
                    for path in xls.namelist() if path.startswith("xl/media/")]

    mails = []
    def fake_mail(req, **_):
        mails.append(json.loads(req.data))
        return BytesIO(b'{"id":"dummy-mail"}')

    with patch.dict(os.environ, {"RESEND_API_KEY":"dummy","RESEND_FROM_EMAIL":"CutList <noreply@example.test>"}), \
         patch("WEOS.factory.company_mail.urlopen", side_effect=fake_mail):
        clients = []
        for gst in ("22BBBBB0000B1Z5","22CCCCC0000C1Z5"):
            c=TestClient(app,base_url="https://testserver")
            opened=c.post("/api/company/workspace/open",json={"gstNo":gst,"create":True,
                          "pin":"1234","companyName":"Fixture "+gst[2],"email":"vendor@example.test"})
            assert opened.is_success,opened.text
            c.headers["X-WEOS-Session"]=opened.json()["sessionToken"]
            clients.append(c)
        seller, other = clients
        buyer = TestClient(app,base_url="https://testserver")
        stamp = "/api/company/stamp"
        red, green, blue = (255,0,0), (0,255,0), (0,0,255)
        for client,color in ((seller,red),(other,blue)):
            saved=client.post(stamp,files={"file":("stamp.png",photo(color),"image/png")})
            assert saved.is_success,saved.text
        assert buyer.get(stamp).status_code == 401
        assert buyer.delete(stamp).status_code == 401
        assert seller.post(stamp,files={"file":("bad.png",b"wrong","image/png")}).status_code == 400
        p=seller.post("/api/projects",json={"name":"Stamped job","customer":"Buyer fixture",
            "customerMobile":"9876500020","customerEmail":"buyer@example.test",
            "lines":[{"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"manualRate":850}]})
        assert p.is_success,p.text
        doc=p.json()
        pid=doc["projectId"]
        root=f"/api/projects/{pid}"
        approved=seller.post(root+"/approve",json={"orderTerms":{"approvedAmount":11800,"includedGst":1800}})
        assert approved.is_success,approved.text
        payment=seller.post(root+"/master-advances",json={"amount":1000,"paymentMode":"upi","quoteId":"cart:"+pid})
        assert payment.is_success,payment.text
        row=seller.get("/api/ledger/master",params={"projectId":pid}).json()["ledger"]["advances"][0]
        path=f"/api/customers/Buyer%20fixture/advances/{row['id']}/slip"
        assert red in images(seller.get(path+".pdf")) and blue not in images(seller.get(path+".pdf"))
        assert red in spreadsheet(seller.get(path+".xlsx"))
        assert other.get(path+".pdf").status_code == 404
        qid=doc["shareToken"]
        assert buyer.post(f"/api/public/quote/{qid}/session-code",json={"verifyLast6":"500020"}).is_success
        otp=re.search(r"code is ([0-9]{6})",mails[-1]["text"]).group(1)
        assert buyer.post(f"/api/public/quote/{qid}/customer-session",json={"verifyLast6":"500020","otp":otp}).is_success
        qr_receipt=f"/q/{qid}/order-account/receipts/{row['id']}.pdf"
        assert red in images(buyer.get(qr_receipt))
        assert seller.post(stamp,files={"file":("new.png",photo(green),"image/png")}).is_success
        assert green in images(seller.get(path+".pdf")) and red not in images(seller.get(path+".pdf"))
        assert green in images(buyer.get(qr_receipt))
        assert seller.delete(stamp).is_success
        assert seller.get(stamp).status_code == 404
        assert green not in images(seller.get(path+".pdf")) and green not in spreadsheet(seller.get(path+".xlsx"))
        assert green not in images(buyer.get(qr_receipt))
        assert Image.open(BytesIO(other.get(stamp).content)).convert("RGB").getpixel((4,4)) == blue
        assert len(mails) == 1
    print("PASS: save, replace, delete; stamp under Company Acceptance in PDF, Excel and verified QR receipts; exact tenant and no live email.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="cutlist-stamp-") as data:
        for k in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(k,None)
        os.environ["WEOS_DATA_DIR"]=data
        run()
