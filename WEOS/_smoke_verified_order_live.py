"""Verified scanner stays current without mixing customer quote accounts."""
import os
from datetime import date, timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from uuid import uuid4


def main():
    for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
        os.environ.pop(key, None)
    with TemporaryDirectory(prefix="weos-verified-live-") as tmp:
        os.environ["WEOS_DATA_DIR"] = tmp
        from fastapi.testclient import TestClient
        from pypdf import PdfReader
        from WEOS.api.server import app
        from WEOS.factory.project_store import load_project, save_project

        owner = TestClient(app, base_url="https://testserver")
        mobile = "9123456789"
        r = owner.post("/api/company/workspace/open", json={
            "gstNo": "22BBBBB0000B1Z5", "pin": "1234", "create": True,
            "companyName": "Synthetic Vendor", "phone": mobile,
        })
        assert r.status_code == 200, r.text
        owner.headers["X-WEOS-Session"] = r.json()["sessionToken"]
        public = TestClient(app, base_url="https://testserver")

        def make(number, name):
            r = owner.post("/api/projects", json={
                "name": name, "quotationId": number, "customer": "Synthetic Buyer", "customerMobile": mobile,
            })
            assert r.status_code == 200, r.text
            pid = r.json()["projectId"]
            d = load_project(pid)
            d["lines"] = [{"product": "29mm_premium", "width": 1200, "height": 1500,
                           "qty": 1, "sellingRate": 1000, "saleUnit": "sqft"}]
            save_project(d)
            token = owner.post(f"/api/projects/{pid}/share-token").json()["shareToken"]
            return pid, f"/q/{token}"

        a, qa = make("TEST/001/A1", "One")
        b, qb = make("TEST/002/A1", "Two")
        assert public.get(qa).status_code == 200
        verified = public.post(qa+"/order-account", data={"mobile":mobile})
        assert verified.status_code == 200 and "Quote status: Awaiting approval" in verified.text
        assert "cutlist_order_verified" in verified.headers["set-cookie"]
        approval = owner.post(f"/api/projects/{a}/approve", json={"orderTerms":{
           "approvedAmount":10000,"includedGst":0,"percentages":[50,25,25],
           "deliveryDays":[15,20],"installationDays":[3,5],
           "deliveryPaymentTiming":"before_delivery","deliveryAnchor":"approval",
           "manufacturingAt":"2026-12-30",
        }})
        assert approval.status_code == 200, approval.text
        advances = "/api/customers/Synthetic%20Buyer/advances"
        def pay(quote, pid, amount):
            r = owner.post(advances, json={"amount":amount,"paymentMode":"upi","date":"2026-12-13",
                "projectId":pid,"quoteId":quote,"approveQuote":False})
            assert r.status_code == 200, r.text
            out = r.json()
            return (out.get("advance") or out)["id"]

        one = pay("TEST/001/A1",a,5000)
        two = pay("TEST/002/A1",b,900)
        extra = owner.post(f"/api/projects/{a}/order-additions", json={
            "requestId":str(uuid4()),"productType":"Extra synthetic door","size":"900 × 1200 mm",
            "qty":1,"rate":1200,"date":"2026-12-13",
        })
        assert extra.status_code == 200, extra.text
        acc = extra.json()
        assert acc["delivery"][0] == (date.fromisoformat(acc["approvedAt"])+timedelta(days=15)).isoformat()
        assert (acc["total"],acc["paid"],acc["balance"]) == (11200,5000,6200)
        for path in (qa, qa+"/order-account"):
            shown = public.get(path)
            assert shown.status_code == 200 and "Quote status: Approved" in shown.text, shown.text[:2000]
            assert all(t in shown.text for t in ("Extra synthetic door","6,200.00","Before material delivery","2,500.00"))
            assert "900.00" not in shown.text
            assert shown.headers["cache-control"] == "private, no-store"
        locked = TestClient(app, base_url="https://testserver")
        assert "Extra synthetic door" not in locked.get(qa).text
        matching = f"/order-account/receipts/{one}.pdf"
        foreign = f"/order-account/receipts/{two}.pdf"
        assert locked.get(qa+matching).status_code == 403
        assert public.get(qb+foreign).status_code == 403
        assert public.get(qa+foreign).status_code == 404
        r = public.get(qa+matching)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"),r.text[:500]
        text = " ".join(p.extract_text() for p in PdfReader(BytesIO(r.content)).pages)
        assert "TEST/001/A1" in text and "5,000.00" in text and "TEST/002/A1" not in text
        print("PASS verified live status/refresh, exact receipt and quote scope, additions, and saved milestone timing")


if __name__ == "__main__":
    main()
