"""Exercise catalogue overrides, company ownership and PIN recovery over HTTP."""
import os
import re
from io import BytesIO
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

os.environ["WEOS_OTP_SECRET"] = "local-smoke-secret"
os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos_vendor_smoke_")
for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(key, None)

from WEOS.api.server import app


def main():
    a = TestClient(app, base_url="https://testserver")
    b = TestClient(app, base_url="https://testserver")
    public = TestClient(app)
    gst_a, gst_b = "22AAAAA0000A1Z5", "22BBBBB0000B1Z5"
    profile = {"phone": "9123456789", "email": "owner@example.com"}
    for client, gst in ((a, gst_a), (b, gst_b)):
        payload = {"gstNo": gst, "pin": "1234", "create": True, "companyName": gst, **profile}
        assert client.post("/api/company/workspace/open", json=payload).status_code == 403
        with patch("WEOS.factory.company_mail.send_email", return_value=True) as mail:
            sent = client.post("/api/company/workspace/signup-email-code", json={"gstNo": gst, **profile})
            assert sent.status_code == 200, sent.text
            code = re.search(r"\b[0-9]{6}\b", mail.call_args.args[2]).group()
        response = client.post("/api/company/workspace/open", json={**payload, "emailCode": code})
        assert response.status_code == 200, response.text
        assert response.json()["company"]["emailVerifiedAt"]
        client.headers.update({"X-WEOS-Session": response.json()["sessionToken"]})
    from unittest.mock import MagicMock
    from WEOS.factory.company_mail import send_email

    transport = MagicMock()
    with patch.dict(os.environ, {
        "SMTP_HOST": "smtp.example.test", "SMTP_PORT": "465", "SMTP_USER": "operator@example.test",
        "SMTP_PASS": "test-only", "SMTP_FROM_EMAIL": "alias@example.test",
        "SMTP_FROM_NAME": "AlluKraft CutList", "SMTP_SECURE": "true",
    }), patch("WEOS.factory.company_mail.smtplib.SMTP_SSL", return_value=transport) as tls:
        assert send_email("buyer@example.test", "Verification", "Hello <script>")
        assert tls.call_args.args == ("smtp.example.test", 465)
        smtp = transport.__enter__.return_value
        smtp.login.assert_called_once()
        msg = smtp.send_message.call_args.args[0]
        assert str(msg["From"]) == "AlluKraft CutList <alias@example.test>"
        assert "<script>" not in msg.get_body(("html",)).get_content()

    original = a.get("/api/admin/products/29mm_sliding").json()
    edit = a.put("/api/admin/products/29mm_sliding", json={"displayName": "A private name"})
    assert edit.status_code == 200, edit.text
    assert a.get("/api/admin/products/29mm_sliding").json()["displayName"] == "A private name"
    assert b.get("/api/admin/products/29mm_sliding").json()["displayName"] == original["displayName"]
    for client, name in ((a, "Product A"), (b, "Product B")):
        response = client.post("/api/admin/products", json={"id": "same_vendor_test", "displayName": name})
        assert response.status_code == 200, response.text
        assert client.get("/api/admin/products/same_vendor_test").json()["displayName"] == name
    assert public.get("/api/admin/products/29mm_sliding").status_code == 401

    url = "/api/customers/Same%20Name/profile"
    for client, phone in ((a, "9990000001"), (b, "9990000002")):
        response = client.put(url, json={"phone": phone})
        assert response.status_code == 200, response.text
    assert a.get(url).json()["phone"] == "9990000001"
    assert b.get(url).json()["phone"] == "9990000002"
    assert public.get(url).status_code == 401
    project = a.post("/api/projects", json={"name": "A secret", "customer": "Same Name"})
    assert project.status_code == 200, project.text
    path = "/api/projects/" + project.json()["projectId"]
    for suffix in ("", "/quotation", "/pack", "/history", "/customer-pdf"):
        assert a.get(path + suffix).status_code == 200 or suffix == "/quotation"
        assert b.get(path + suffix).status_code == 404
        assert public.get(path + suffix).status_code == 401

    series = public.get("/api/sections").json()["series"][0]["id"]
    series_path = f"/api/sections/{series}"
    unchanged = public.get(series_path).json()["title"]
    result = a.put(series_path, json={"title": "Private vendor title"})
    assert result.status_code == 200, result.text
    assert a.get(series_path).json()["title"] == "Private vendor title"
    assert b.get(series_path).json()["title"] == unchanged
    assert public.get(series_path).json()["title"] == unchanged
    material_path = "/api/structural/sections/tenant_test_section"
    result = a.put(material_path, json={"name": "Vendor A tube", "shape": "hollow_sq",
                                        "widthMm": 25, "heightMm": 25, "thicknessMm": 2})
    assert result.status_code == 200, result.text
    assert a.get(material_path).json()["name"] == "Vendor A tube"
    assert b.get(material_path).status_code == 404

    from openpyxl import Workbook

    book = Workbook()
    book.active.title = "Hardware"
    book.active.append(["Sliding system", "Vendor A special hinge", 1, None, 150, 30])
    upload = BytesIO()
    book.save(upload)
    path = "/api/profiles/import-hardware"
    files = {"file": ("vendor.xlsx", upload.getvalue())}
    assert public.post(path, files=files).status_code == 401
    result = a.post(path, files=files)
    assert result.status_code == 200, result.text
    assert result.json()["hardwareCount"] == 1
    assert "Vendor A special hinge" in a.get("/api/hardware/library").text
    assert "Vendor A special hinge" not in b.get("/api/hardware/library").text
    assert "Vendor A special hinge" not in public.get("/api/hardware/library").text

    old = a.headers["X-WEOS-Session"]
    assert a.put("/api/company", json={"loginPin": "2345", "oldLoginPin": "0000"}).status_code == 400
    result = a.put("/api/company", json={"loginPin": "2345", "oldLoginPin": "1234"})
    assert result.status_code == 200, result.text
    assert a.get(url, headers={"X-WEOS-Session": old}).status_code == 401
    login = "/api/company/workspace/open"
    assert public.post(login, json={"gstNo": gst_a, "pin": "1234"}).status_code == 401
    assert public.post(login, json={"gstNo": gst_a, "pin": "2345"}).status_code == 200
    assert public.post(login, json={"gstNo": gst_b, "pin": "1234"}).status_code == 200
    reset = "/api/company/workspace/pin-reset"
    with patch("WEOS.factory.company_mail.send_pin_reset_email", return_value=True) as mail:
        public.post(reset + "/request", json={"gstNo": gst_a, **profile, "phone": "9234567890"})
        public.post(reset + "/request", json={"gstNo": gst_a, **profile, "email": "wrong@example.com"})
        public.post(reset + "/request", json={"gstNo": "22CCCCC0000C1Z5", **profile})
        mail.assert_not_called()
        public.post(reset + "/request", json={"gstNo": gst_a, **profile})
        mail.assert_called_once()
        token = parse_qs(urlparse(mail.call_args.kwargs["reset_url"]).fragment)["token"][0]
    with patch("WEOS.factory.company_mail.send_email", return_value=True) as confirmation:
        assert public.post(reset + "/confirm", json={"token": token, "pin": "3456"}).status_code == 200
    assert confirmation.call_args.args[1] == "Your CutList PIN Has Been Updated"
    assert "3456" not in confirmation.call_args.args[2]
    assert public.post(reset + "/confirm", json={"token": token, "pin": "4567"}).status_code == 400
    assert public.post(login, json={"gstNo": gst_a, "pin": "2345"}).status_code == 401
    assert public.post(login, json={"gstNo": gst_a, "pin": "3456"}).status_code == 200
    print("OK vendor isolation, private catalogue, PIN rotation and verified recovery")


if __name__ == "__main__":
    main()
