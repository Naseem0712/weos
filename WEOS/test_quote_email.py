"""Run: python -m WEOS.test_quote_email (isolated database, no external mail)."""
from base64 import b64decode
from io import BytesIO
import json
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from pypdf import PdfReader
    from WEOS.api.server import app
    from WEOS.factory.company_mail import send_pin_changed_email

    deliveries = []

    def send(request, **_):
        deliveries.append(json.loads(request.data))
        return BytesIO(b'{"id":"test-delivery"}')

    cfg = {"RESEND_API_KEY": "fake-test-key", "RESEND_FROM_EMAIL": "CutList <noreply@example.test>",
           "WEOS_PLATFORM_OWNER_GST": "22BBBBB0000B1Z5"}
    line = {"product": "29mm_sliding", "width": 1500, "height": 1500, "qty": 1,
            "displayName": "Sliding Window", "customerAmount": 1000}
    with patch.dict(os.environ, cfg), patch("WEOS.factory.company_mail.urlopen", side_effect=send), \
         TestClient(app, base_url="https://testserver") as c:
        assert send_pin_changed_email({"email": "vendor@example.test", "companyName": "Test Vendor"})
        msg = deliveries.pop()
        logo = msg["attachments"][0]
        assert logo["content_id"] == "cutlist-logo"
        assert b64decode(logo["content"]).startswith(b"\x89PNG\r\n\x1a\n")
        assert "cid:cutlist-logo" in msg["html"]
        from WEOS.factory.company_store import save_company_by_gst
        owner = {"gstNo":"22BBBBB0000B1Z5","pin":"1234","create":True,
                 "companyName":"Test Vendor","email":"vendor@example.test","address":"Test Workshop Street"}
        assert c.post("/api/company/workspace/open", json=owner).status_code == 401
        save_company_by_gst(owner["gstNo"], {**owner, "loginPin":owner["pin"]}, create_only=True)
        h = []
        for gst, name, email in [
            ("22BBBBB0000B1Z5", "Test Vendor", "vendor@example.test"),
            ("22CCCCC0000C1Z5", "Other Vendor", "other@example.test"),
        ]:
            r = c.post("/api/company/workspace/open", json={
                "gstNo": gst, "pin": "1234", "create": True, "companyName": name, "email": email,
                "address": "Test Workshop Street",
            })
            assert r.is_success, r.text
            h.append({"X-WEOS-Session": r.json()["sessionToken"]})
        assert c.put("/api/company", headers=h[0], json={"email":"new@example.test"}).status_code == 403
        assert c.put("/api/company", headers=h[0], json={"email":"vendor@example.test"}).is_success
        assert c.get("/api/company", headers=h[0]).json()["email"] == "vendor@example.test"
        url = "/api/quote/email-copy"
        quote = {"customer": "Test Buyer", "name": "Test Yard", "lines": [line],
                 "confirmationEmail": "vendor@example.test", "customerEmail": "buyer@example.test"}
        assert c.post(url, json=quote).status_code == 401
        assert c.post(url, headers=h[0], json={**quote, "confirmationEmail": "buyer@example.test"}).status_code == 409
        assert c.post(url, headers=h[0], json={**quote, "lines": []}).status_code == 400
        assert len(deliveries) == 0
        response = c.post(url, headers=h[0], json=quote)
        assert response.is_success, response.text
        msg = deliveries.pop()
        assert msg["to"] == ["vendor@example.test"]
        assert msg["from"] == "Test Vendor via CutList <noreply@example.test>"
        assert "Test Workshop Street" in msg["text"]
        pdf = next(a for a in msg["attachments"] if a["filename"].endswith(".pdf"))
        doc = PdfReader(BytesIO(b64decode(pdf["content"])))
        first_page = doc.pages[0].extract_text()
        assert "TEST BUYER" in first_page.upper() and "TEST VENDOR" in first_page.upper(), first_page[:700]
        saved = c.post("/api/projects", headers=h[1], json={"customer":"Private customer", "lines":[line]}).json()
        assert saved.get("projectId"), saved
        path = "/api/projects/" + saved["projectId"]
        for endpoint in (path, path + "/customer-pdf", path + "/factory-pdf", path + "/order-account"):
            assert c.get(endpoint, headers=h[0]).status_code == 404
        assert c.post(path + "/approve", headers=h[0], json={}).status_code == 404
        assert c.post(path + "/share-token", headers=h[0], json={}).status_code == 404
        assert c.get(path, headers=h[1]).is_success
        stale = {**quote, "sourceProjectId":saved["projectId"], "sourceProjectRevision":"stale"}
        assert c.post(url, headers=h[0], json=stale).status_code == 404
        assert c.post(url, headers=h[1], json={**stale, "confirmationEmail":"other@example.test"}).status_code == 409
        assert len(deliveries) == 0
        find = "/api/platform/vendor-recovery/lookup"
        recover = "/api/platform/vendor-recovery/send"
        target = {"identifier": "22CCCCC0000C1Z5"}
        assert c.post(find, json=target).status_code == 404
        assert c.post(find, headers=h[1], json=target).status_code == 404
        assert c.post(find, headers=h[0], json={"identifier":"22BBBBB0000B1Z5"}).status_code == 404
        preview = c.post(find, headers=h[0], json=target).json()
        assert preview["companyName"] == "Other Vendor" and preview["registeredEmail"] != "other@example.test"
        reviewed = {**target, "reviewedRecipient":preview["reviewedRecipient"]}
        assert c.post(recover, headers=h[1], json={**reviewed, "ownerPin":"1234"}).status_code == 404
        assert c.post(recover, headers=h[0], json={**reviewed, "ownerPin":"1233"}).status_code == 403
        assert c.post(recover, headers=h[0], json={**target, "ownerPin":"1234"}).status_code == 409
        assert not deliveries
        sent = c.post(recover, headers=h[0], json={**reviewed, "ownerPin":"1234"})
        assert sent.is_success, sent.text
        assert "token=" not in sent.text and "1234" not in sent.text
        recovery = deliveries.pop()
        assert recovery["to"] == ["other@example.test"]
        token = re.search(r"token=([A-Za-z0-9_-]{43})", recovery["text"]).group(1)
        assert c.get("/api/company", headers=h[1]).json()["companyName"] == "Other Vendor"
        login = "/api/company/workspace/open"
        confirm = "/api/company/workspace/pin-reset/confirm"
        assert c.post(login, json={"gstNo":target["identifier"],"pin":"1234"}).is_success
        assert c.post(confirm, json={"token":token,"pin":"9871"}).is_success
        assert c.post(confirm, json={"token":token,"pin":"4567"}).status_code == 400
        assert c.post(login, json={"gstNo":target["identifier"],"pin":"1234"}).status_code == 401
        assert c.post(login, json={"gstNo":target["identifier"],"pin":"9871"}).is_success
        assert deliveries[-1]["to"] == ["other@example.test"]
        vendor_again = c.post(login, json={"gstNo":target["identifier"],"pin":"9871"}).json()
        vendor_headers = {"X-WEOS-Session": vendor_again["sessionToken"]}
        directory = "/api/platform/vendors"
        action = directory + "/action"
        assert c.get(directory, headers=vendor_headers).status_code == 404
        rows = c.get(directory, headers=h[0]).json()["vendors"]
        assert len(rows) == 1 and rows[0]["name"] == "Other Vendor"
        assert rows[0]["email"] != "other@example.test"
        workspace = rows[0]["workspaceId"]
        change = {"workspaceId":workspace, "action":"disable", "expectedStatus":"active", "ownerPin":"1234"}
        assert c.post(action, headers=vendor_headers, json=change).status_code == 404
        assert c.post(action, headers=h[0], json={**change, "ownerPin":"1111"}).status_code == 403
        # A link created before suspension must be unusable afterward.
        send_again = c.post(recover, headers=h[0], json={**reviewed, "ownerPin":"1234"})
        assert send_again.is_success
        pending = re.search(r"token=([A-Za-z0-9_-]{43})", deliveries[-1]["text"]).group(1)
        suspended = c.post(action, headers=h[0], json=change)
        assert suspended.json()["status"] == "disabled"
        assert c.get("/api/projects/"+saved["projectId"],headers=vendor_headers).status_code == 401
        assert c.post(confirm, json={"token":pending,"pin":"6193"}).status_code == 400
        assert c.post(login, json={"gstNo":target["identifier"],"pin":"9871"}).status_code == 401
        assert c.post(find,headers=h[0],json=target).status_code == 409
        assert c.post(action,headers=h[0],json={**change,"action":"request-delete"}).status_code == 409
        assert c.post(action,headers=h[0],json={**change,"expectedStatus":"disabled","action":"request-delete"}).json()["status"] == "delete-review"
        assert c.post(action,headers=h[0],json={**change,"expectedStatus":"delete-review","action":"enable"}).json()["status"] == "active"
        assert c.get("/api/projects/"+saved["projectId"],headers=vendor_headers).status_code == 401
        reopened = c.post(login, json={"gstNo":target["identifier"],"pin":"9871"}).json()
        assert c.get("/api/projects/"+saved["projectId"],headers={"X-WEOS-Session":reopened["sessionToken"]}).is_success

    print("PASS: quote attachment, inline logo, registered recipient, stale quote protection, owner-only recovery, suspension, and deletion review preserving vendor records.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="cutlist-quote-email-test-") as root:
        os.environ["WEOS_DATA_DIR"] = root
        for name in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
            os.environ.pop(name, None)
        run()
