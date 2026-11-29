"""Integration smoke for approved terms, verified scan, original PDF and balances."""
from datetime import date
from io import BytesIO
import os
import re
import time
from unittest.mock import patch
import tempfile
from uuid import uuid4

from fastapi.testclient import TestClient
from pypdf import PdfReader

os.environ["WEOS_OTP_SECRET"] = "local-smoke-secret"
os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos_order_account_")
for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(key, None)

from WEOS.api.server import app
from WEOS.factory.company_workspace import open_workspace
from WEOS.factory.order_account import build_account
from WEOS.factory.project_store import empty_project, load_project, save_project


def main():
    gst = "22BBBBB0000B1Z5"
    workspace = open_workspace(gst, profile={"companyName": "Account Smoke"}, pin="1234", create=True)
    headers = {"X-WEOS-Session": workspace["sessionToken"], "X-WEOS-GST": gst}
    doc = empty_project(name="Order smoke", customer="Order Customer")
    doc.update(companyGst=gst, customerMobile="9123456789", quotationId="ORDER/001/A1", status="draft")
    doc["lines"] = [{"product": "29mm_sliding", "width": 1200, "height": 1500, "qty": 1,
                     "locationName": "Living room", "sellingRate": 1000, "saleUnit": "sqft"}]
    doc = save_project(doc)
    pid, token = doc["projectId"], doc["shareToken"]
    project = f"/api/projects/{pid}"
    scan = f"/q/{token}"
    client = TestClient(app, base_url="https://testserver")
    saved = client.post(project + "/approve", headers=headers, json={"orderTerms": {
        "approvedAmount": 9500, "includedGst": 500, "percentages": [50, 40, 10],
        "deliveryDays": [30, 45], "installationDays": [5, 10],
    }})
    assert saved.status_code == 200, saved.text
    movement = client.post("/api/customers/Order%20Customer/advances", headers=headers, json={
        "amount": 4750, "paymentMode": "upi", "date": "2026-11-28", "projectId": pid, "quoteId": doc["quotationId"],
        "approveQuote": False,
    })
    assert movement.status_code == 200, movement.text
    body = {"requestId": str(uuid4()), "productType": "Extra window", "size": "900 × 1200 mm",
            "qty": 2, "rate": 800, "date": "2026-11-29"}
    for _ in range(2):
        added = client.post(project + "/order-additions", headers=headers, json=body)
        assert added.status_code == 200, added.text
    a = added.json()
    assert (a["total"], a["paid"], a["balance"]) == (11100, 4750, 6350), a
    assert a["nextPayment"]["due"] == 3800 and len(a["additions"]) == 1
    assert client.get(project + "/order-account").status_code != 200
    public = client.get(f"/api/public/quote/{token}").json()
    assert public["advances"] == [] and public["balanceWithGst"] is None
    assert "Extra window" not in client.get(scan).text
    assert client.post(f"/api/public/quote/{token}/email-code").status_code == 409
    result = client.put("/api/customers/Order%20Customer/profile", headers=headers,
                        json={"email": "buyer@example.com"})
    assert result.status_code == 200, result.text

    def send_code():
        with patch("WEOS.factory.company_mail.send_email", return_value=True) as mail:
            result = client.post(f"/api/public/quote/{token}/email-code")
            assert result.status_code == 200, result.text
            assert mail.call_args.args[0] == "buyer@example.com"
            return re.search(r"\b[0-9]{6}\b", mail.call_args.args[2]).group()

    code = send_code()
    stranger = TestClient(app, base_url="https://testserver")
    assert stranger.post(scan + "/order-account", data={"emailCode": code}).status_code == 403
    assert "b***@example.com" in client.get(scan).text
    assert "buyer@example.com" not in client.get(scan).text
    wrong = "000000" if code != "000000" else "111111"
    response = client.post(scan + "/order-account", data={"emailCode": wrong, "action": "view"})
    assert response.status_code == 403
    response = client.post(scan + "/order-account", data={"emailCode": code, "action": "view"})
    assert response.status_code == 200, response.text
    assert "Extra window" in response.text and "Next payment" in response.text and "6,350.00" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert client.post(scan + "/order-account", data={"emailCode": code}).status_code == 403
    assert client.post(f"/api/public/quote/{token}/email-code").status_code == 429

    from sqlalchemy import update
    from WEOS.db.engine import session_scope
    from WEOS.db.models import EmailChallenge

    with session_scope() as session:
        session.execute(update(EmailChallenge).values(expires=int(time.time()) + 230))
    scan_pdf = client.get(scan + "/all.pdf")
    editor_pdf = client.get(project + "/customer-pdf", headers=headers)
    verified = client.post(scan + "/order-account", data={"emailCode": send_code(), "action": "pdf"})
    assert all(r.status_code == 200 for r in (scan_pdf, editor_pdf, verified)), verified.text[:200]

    def pages(response):
        return [page.extract_text() for page in PdfReader(BytesIO(response.content)).pages]

    original, scanned, with_account = pages(editor_pdf), pages(scan_pdf), pages(verified)
    assert scanned[:2] == original[:2]
    assert with_account[:len(scanned)] == scanned
    assert "6,350.00" in " ".join(with_account[len(scanned):])
    assert "Extra window" not in " ".join(scanned)
    assert "Agreed payment and delivery schedule" in " ".join(scanned)
    loaded = load_project(pid)
    on_date = date.fromisoformat(a["delivery"][0])
    snapshot = build_account(loaded, a["payments"], today=on_date)
    assert snapshot["nextPayment"]["status"] == "Expected now" and snapshot["deliveryDaysLeft"] == 15
    vendor_ledger = client.get("/api/customers/Order%20Customer/ledger", headers=headers).json()
    assert vendor_ledger["totals"]["totalGrand"] == 11100
    assert vendor_ledger["totals"]["balanceWithGst"] == 6350
    print("OK order approval, scoped payments, idempotent additions, email OTP verification and PDF parity")


if __name__ == "__main__":
    main()
