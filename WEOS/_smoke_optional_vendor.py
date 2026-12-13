"""Run in an isolated test DB: python -m WEOS._smoke_optional_vendor."""
from io import BytesIO
import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run():
    from fastapi.testclient import TestClient
    from pypdf import PdfReader
    from WEOS.api.server import app
    from WEOS.factory.company_store import is_independent_workspace, verify_login_pin
    from WEOS.factory.project_store import live_quote_money
    from WEOS.factory.vendor_registration import companies_for_email

    emails = []

    def send(to, subject, body, **kw):
        emails.append((to, body, kw.get("purpose")))
        return True

    def token():
        return re.search(r"token=([A-Za-z0-9_-]{43})", emails[-1][1]).group(1)

    activate = "/api/company/workspace/signup/confirm"
    request = "/api/company/workspace/signup/request"
    recovery = "/api/company/workspace/pin-reset/request"
    reset = "/api/company/workspace/pin-reset/confirm"
    login = "/api/company/workspace/open"

    with TestClient(app, base_url="https://testserver") as c, \
            patch("WEOS.factory.company_mail.mail_configured", return_value=True), \
            patch("WEOS.factory.company_mail.send_email", side_effect=send):
        missing_pin = c.post(login, json={"create": True, "gstNo": "22BBBBB0000B1Z5",
                                         "companyName": "Incomplete registration", "email": "legacy@example.test"})
        assert missing_pin.status_code == 401
        assert not companies_for_email("legacy@example.test")
        for label, email, mobile, code in (
            ("Vendor One", "one@example.test", "9876500010", "TAX-55"),
            ("Vendor Two", "one@example.test", "9876500011", ""),
        ):
            r = c.post(request, json={"name": label, "email": email, "phone": mobile, "taxId": code})
            assert r.is_success, r.text
            assert len(companies_for_email(email)) == (label == "Vendor Two")
            assert ("already registered for another CutList company" in emails[-1][1]) == (label == "Vendor Two")
            invitation = token()
            assert c.post(activate, json={"token": invitation, "pin": ""}).status_code == 400
            assert len(companies_for_email(email)) == (label == "Vendor Two")
            assert c.post(activate, json={"token": invitation, "pin": "1462"}).is_success
            assert c.post(activate, json={"token": invitation, "pin": "4455"}).status_code == 400
            assert emails[-1][0] == email

        ambiguous = c.post(login, json={"login": "one@example.test", "pin": "1462"}).json()
        assert ambiguous.get("needPick") and "matches" not in ambiguous
        first = c.post(login, json={"login": "9876500010", "pin": "1462"}).json()
        second = c.post(login, json={"login": "9876500011", "pin": "1462"}).json()
        assert is_independent_workspace(first["gstNo"]) and is_independent_workspace(second["gstNo"])
        assert len(companies_for_email("one@example.test")) == 2
        n = len(emails)
        assert c.post(request, json={"name": "Duplicate", "email": "one@example.test", "phone": "+91 9876500010"}).is_success
        assert len(emails) == n
        assert first["company"]["withoutGst"] and second["company"]["withoutGst"]
        assert first["gstNo"] != second["gstNo"]
        h1 = {"X-WEOS-Session": first["sessionToken"]}
        h2 = {"X-WEOS-Session": second["sessionToken"]}
        # Company Settings do not move ownership or change the verified login email.
        r = c.put("/api/company", headers=h1,
                  json={"companyName": "Small Vendor", "bankDetails": "TEST BANK", "address": "Test address"})
        assert r.is_success, r.text
        assert c.put("/api/company", headers=h1, json={"email": "other@example.test"}).status_code == 400
        doc = c.post("/api/projects", headers=h1, json={"name": "Test window", "customer": "Test Buyer",
                    "lines": [{"product": "29mm_sliding", "width": 1500, "height": 1500, "qty": 1,
                               "displayName": "Sliding Window", "sellingRate": 1000, "customerAmount": 1000}]} )
        assert doc.is_success, doc.text
        d = doc.json()
        assert c.get("/api/projects/" + d["projectId"], headers=h2).status_code in (401, 403, 404)
        assert live_quote_money(d)["totalGst"] == 0
        exported = c.get("/api/projects/" + d["projectId"] + "/customer-pdf", headers=h1)
        assert exported.is_success, exported.text[:160]
        txt = " ".join(p.extract_text() for p in PdfReader(BytesIO(exported.content)).pages)
        assert first["gstNo"] not in txt and "TAX-55" in txt and "GST @ 18%" not in txt
        assert c.post(login, json={"login": "+91 9876500010", "pin": "1462"}).is_success
        n = len(emails)
        no_match = c.post(recovery, json={"identifier": "9876500010", "email": "wrong@example.test"})
        assert no_match.is_success and len(emails) == n
        match = c.post(recovery, json={"identifier": "+91 98765 00010", "email": "one@example.test"})
        assert match.json() == no_match.json() and len(emails) == n + 1
        recovered = token()
        res = c.post(reset, json={"token": recovered, "pin": "8899"})
        assert res.is_success and res.json()["notificationSent"]
        assert emails[-1][0] == "one@example.test" and emails[-1][-1] == "company-pin-changed"
        assert c.post(reset, json={"token": recovered, "pin": "1234"}).status_code == 400
        assert c.post(login, json={"login": "9876500010", "pin": "1462"}).status_code == 401
        assert verify_login_pin(second["gstNo"], "1462")
        assert c.get("/api/projects/" + d["projectId"], headers=h1).status_code == 401
        assert c.post(login, json={"login": "9876500010", "pin": "8899"}).is_success
        assert c.get("/api/projects/" + d["projectId"], headers=h2).status_code in (401, 403, 404)
    print("PASS: verified signup, isolated workspaces, practical quote/PDF, mobile recovery, PIN-change notice")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="weos-vendor-test-") as d:
        os.environ["WEOS_DATA_DIR"] = d
        for env in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
            os.environ.pop(env, None)
        run()
