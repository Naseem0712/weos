"""Offline scanner approval integration test, with a fake email provider."""
from io import BytesIO
import json
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from WEOS.api.server import app

    emails = []
    def mail(req, **_):
        emails.append(json.loads(req.data))
        return BytesIO(b'{"id":"test-approval-mail"}')

    with patch.dict(os.environ, {"WEOS_PUBLIC_BASE_URL":"https://testserver","RESEND_API_KEY":"fake", "RESEND_FROM_EMAIL":"CutList <noreply@example.test>"}), \
         patch("WEOS.factory.company_mail.urlopen", side_effect=mail), TestClient(app, base_url="https://testserver") as c:
        auth = c.post("/api/company/workspace/open", json={"gstNo":"22BBBBB0000B1Z5","create":True,
                    "pin":"8671","companyName":"Test Workshop","email":"vendor@example.test"})
        assert auth.is_success, auth.text
        headers = {"X-WEOS-Session":auth.json()["sessionToken"]}

        def create(title, recipient):
            line = {"product":"29mm_sliding","width":1500,"height":1200,"qty":1,
                    "displayName":"Sliding window","manualRate":850}
            p = c.post("/api/projects",headers=headers,json={"name":title,"customer":title,
                       "customerEmail":recipient,"customerMobile":"9876500020","lines":[line]})
            assert p.is_success,p.text
            return p.json()

        doc = create("Test Buyer", "buyer@example.test")
        other = create("Different buyer", "buyer2@example.test")
        no_mail = create("Legacy no email", "")
        route = "/api/public/quote/" + doc["shareToken"]
        from pypdf import PdfReader
        export_body = {"sourceProjectId":doc["projectId"], "lines":doc["lines"]}
        for i in range(2):
            pdf = c.post("/api/quote/cart-pdf/customer", headers=headers, json=export_body)
            assert pdf.is_success and pdf.headers.get("X-Quote-Scan-Status") == "ready"
            pages = PdfReader(BytesIO(pdf.content)).pages
            urls = [str(a.get_object().get("/A", {}).get("/URI", ""))
                    for page in pages for a in page.get("/Annots", [])]
            assert any(url.endswith("/q/" + doc["shareToken"]) for url in urls), urls
            assert any("Scan to view" in (p.extract_text() or "") for p in pages)
        draft = c.post("/api/quote/cart-pdf/customer", headers=headers, json={"lines":doc["lines"]})
        assert draft.is_success and draft.headers.get("X-Quote-Scan-Status")=="unsaved-cart"
        page = c.get("/q/" + doc["shareToken"])
        assert page.is_success and "Verify and open quote" in page.text and "Test Buyer" not in page.text
        body = {"verifyLast6":"500020"}
        assert c.post(route+"/approve",json={}).status_code == 403
        assert c.post(route+"/session-code",json={"verifyLast6":"000000"}).status_code == 403
        assert c.post("/api/public/quote/"+no_mail["shareToken"]+"/session-code",json=body).status_code == 400
        assert not emails
        issued = c.post(route+"/session-code",json={**body,"recipient":"override@example.test"})
        assert issued.is_success,issued.text
        assert len(emails)==1 and emails[0]["to"]==["buyer@example.test"],emails
        code = re.search(r"code is ([0-9]{6})",emails[0]["text"]).group(1)
        assert code not in issued.text
        assert c.post(route+"/session-code",json=body).status_code == 429
        assert len(emails)==1
        wrong = "000000" if code != "000000" else "000001"
        assert c.post(route+"/customer-session",json={**body,"otp":wrong}).status_code == 403
        assert c.post("/api/public/quote/"+other["shareToken"]+"/customer-session",json={**body,"otp":code}).status_code == 403
        assert c.post(route+"/customer-session",json={**body,"otp":code}).is_success
        assert c.post(route+"/customer-session",json={**body,"otp":code}).status_code == 403
        approved = c.post(route+"/approve",headers={"Origin":"https://testserver"},json={})
        assert approved.is_success,approved.text
        assert approved.json()["status"]=="approved"
        assert c.post("/api/projects/"+no_mail["projectId"]+"/approve",headers=headers,
                      json={"orderTerms":{"approvedAmount":11800,"includedGst":1800}}).is_success
        assert len(emails)==1
    print("PASS: old QR retained; last six + emailed code required; no recipient override; code is scoped and single-use; vendor approval unchanged.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="weos-quote-approval-otp-") as root:
        os.environ["WEOS_DATA_DIR"] = root
        for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(key,None)
        run()
